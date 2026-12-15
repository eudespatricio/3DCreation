"""Refinamento pos-ajuste para casca dupla: fechamento dorsal BVH, conformacao de ombreiras e desencruzamento."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_contato import HAS_BPY, Matrix, Vector, _exigir_bpy, bmesh, bpy
    from .smart_fit_pares import (
        _bvh_tri_mundo, _percentil, resolver_colisoes_malha_bvh, suavizar_delta_1ring,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_contato import HAS_BPY, Matrix, Vector, _exigir_bpy, bmesh, bpy  # type: ignore[import-not-found]
    from smart_fit_pares import (  # type: ignore[import-not-found]
        _bvh_tri_mundo, _percentil, resolver_colisoes_malha_bvh, suavizar_delta_1ring,
    )

__all__ = [
    "HAS_BPY",
    "fechar_cava_dorsal_bvh",
    "desencruzar_casca_dupla",
    "conformar_ombreira_deltoide_bvh",
    "construir_alvo_sobre_externo",
    "medir_sobre_ombro",
    "assentar_par_deltoide_bvh",
]


def _adjacencia_1ring(peca_obj) -> dict[int, list[int]]:
    adj: dict[int, list[int]] = {}
    for edge in getattr(peca_obj.data, "edges", ()):
        adj.setdefault(edge.vertices[0], []).append(edge.vertices[1])
        adj.setdefault(edge.vertices[1], []).append(edge.vertices[0])
    return adj


def fechar_cava_dorsal_bvh(
    peca_obj, corpo_obj, cx: float, bcy_med: float, z_bot: float, span_z: float, arm_lim_hi: float, folga_eff: float,
) -> int:
    """Aproxima cavas dorsais laterais via ray-cast +Y preservando espessura externa."""
    _exigir_bpy()
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices:
        return 0
    from mathutils.kdtree import KDTree

    mw, mw_inv, rot3 = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe(), peca_obj.matrix_world.to_3x3()
    adj, y_dir, moved = _adjacencia_1ring(peca_obj), Vector((0.0, 1.0, 0.0)), 0
    bvh_c, bm_c = _bvh_tri_mundo(corpo_obj, soldar=True)
    try:
        for _ in range(2):
            pws = [mw @ v.co for v in verts]
            vns = [(rot3 @ v.normal).normalized() for v in verts]
            seeds: dict[int, float] = {}
            for idx, (pw, vn) in enumerate(zip(pws, vns)):
                if pw.y >= bcy_med or pw.z < z_bot + 0.30 * span_z or abs(pw.x - cx) < 0.40 * arm_lim_hi:
                    continue
                loc, norm, _f, _d = bvh_c.find_nearest(pw)
                if loc is None or norm is None:
                    continue
                sd = float((pw - loc).dot(norm))
                if sd <= folga_eff + 0.005 or float(vn.dot(norm)) >= 0.25:
                    continue
                hit, _hl, _hn, rdist = bvh_c.ray_cast(pw, y_dir, 0.09)
                gap_y = (rdist - (folga_eff + 0.0015)) if (hit is not None and rdist > folga_eff + 0.002) else 0.0
                pull = min(sd - folga_eff - 0.0015, gap_y) if gap_y > 0.0 else (sd - folga_eff - 0.002)
                if pull > 0.0015:
                    t_lat = max(0.0, min(1.0, (abs(pw.x - cx) - 0.40 * arm_lim_hi) / max(0.26 * arm_lim_hi, 1e-4)))
                    w_lat = t_lat * t_lat * (3.0 - 2.0 * t_lat)
                    seeds[idx] = min(0.036, pull) * w_lat
            if not seeds:
                break
            kd = KDTree(len(seeds))
            for pid in seeds:
                kd.insert(pws[pid], pid)
            kd.balance()
            field = dict(seeds)
            for idx, pw in enumerate(pws):
                if idx in field or pw.y >= bcy_med + 0.015:
                    continue
                acc, wsum = 0.0, 0.0
                for _co, pid, dist_p in kd.find_range(pw, 0.024):
                    w = max(0.0, 1.0 - dist_p / 0.024)
                    acc += seeds[pid] * w
                    wsum += w
                if wsum > 1e-6:
                    field[idx] = acc / wsum
            cur = field
            for _sm in range(3):
                nxt: dict[int, float] = {}
                for idx in set(cur) | {nb for i in cur for nb in adj.get(i, ())}:
                    nbs, v0 = adj.get(idx, ()), cur.get(idx, 0.0)
                    val = (0.55 * v0 + 0.45 * (sum(cur.get(nb, 0.0) for nb in nbs) / float(len(nbs)))) if nbs else v0
                    if idx in seeds:
                        val = max(val, 0.80 * seeds[idx])
                    if val > 1e-5:
                        nxt[idx] = val
                cur = nxt
            for idx, dy_s in cur.items():
                pw = pws[idx]
                verts[idx].co = mw_inv @ Vector((pw.x, pw.y + dy_s, pw.z))
                moved += 1
            peca_obj.data.update()
            moved += resolver_colisoes_malha_bvh(peca_obj, corpo_obj, folga_eff, max_step=0.022, warmup_iters=3)
        return moved
    finally:
        bm_c.free()


def desencruzar_casca_dupla(
    peca_obj, corpo_obj, *, margin: float = 0.002, max_step: float = 0.008, iters: int = 3, floor_z: float | None = None,
) -> int:
    """Empurra somente faces externas cruzadas com a parede interna ao longo da normal do corpo."""
    _exigir_bpy()
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices or not peca_obj.data.polygons:
        return 0
    mw, mw_inv = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe()
    adj, alvo_set, zero = _adjacencia_1ring(peca_obj), set(range(len(verts))), Vector((0.0, 0.0, 0.0))
    bvh_c, bm_c = _bvh_tri_mundo(corpo_obj, soldar=True)
    moved = 0
    try:
        for _ in range(iters):
            bvh_p, bm_p = _bvh_tri_mundo(peca_obj, soldar=False)
            try:
                adj_f = [{v.index for v in f.verts} for f in bm_p.faces]
                pairs = [(a, b) for a, b in bvh_p.overlap(bvh_p) if a < b and not (adj_f[a] & adj_f[b])]
                if not pairs:
                    break
                push, req_n = {}, {}
                for fa_i, fb_i in pairs:
                    fa, fb = bm_p.faces[fa_i], bm_p.faces[fb_i]
                    if fa.normal.length < 1e-6 or fb.normal.length < 1e-6 or float(fa.normal.dot(fb.normal)) > -0.25:
                        continue
                    la, na, _fi, _di = bvh_c.find_nearest(fa.calc_center_median())
                    if la is None or na is None or na.length < 1e-6:
                        continue
                    da_n, db_n = float(fa.normal.dot(na)), float(fb.normal.dot(na))
                    if da_n > 0.25 and db_n < -0.25:
                        f_out, f_in = fa, fb
                    elif db_n > 0.25 and da_n < -0.25:
                        f_out, f_in = fb, fa
                    else:
                        continue
                    out_n = na.normalized()
                    in_max = max(float(v.co.dot(out_n)) for v in f_in.verts)
                    for v in f_out.verts:
                        if (need := (in_max + margin) - float(v.co.dot(out_n))) > 1e-5:
                            req = min(max_step, need)
                            cur = push.get(v.index, zero)
                            if (proj := float(cur.dot(out_n))) < req:
                                ndv = cur + out_n * (req - proj)
                                if ndv.length > max_step:
                                    ndv = ndv.normalized() * max_step
                                push[v.index], req_n[v.index] = ndv, (ndv.normalized(), ndv.length)
                if not push:
                    break
                for idx, dv in suavizar_delta_1ring(push, adj, req_n, alvo_set).items():
                    pw_new = (mw @ verts[idx].co) + dv
                    if floor_z is not None:
                        pw_new = Vector((pw_new.x, pw_new.y, max(pw_new.z, float(floor_z))))
                    verts[idx].co = mw_inv @ pw_new
                    moved += 1
                peca_obj.data.update()
            finally:
                bm_p.free()
        return moved
    finally:
        bm_c.free()


def _smoothstep_01(t: float) -> float:
    t_c = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return t_c * t_c * (3.0 - 2.0 * t_c)


def _segmento_braco_ombreira(
    rig_obj, s_dir: float, cx: float, sh_half: float, sh_y: float, sh_z: float, elbow_z: float, sh_x_l: float, s_corpo: float,
    a_x_frac: float = 0.78,
) -> tuple[Vector, Vector]:
    if rig_obj is not None and getattr(rig_obj, "type", None) == "ARMATURE":
        l_is_neg = sh_x_l < cx
        is_left = (s_dir < 0.0 and l_is_neg) or (s_dir > 0.0 and not l_is_neg)
        names = ("UpperArm.L", "LeftUpperArm") if is_left else ("UpperArm.R", "RightUpperArm")
        bone = next((rig_obj.data.bones.get(n) for n in names if rig_obj.data.bones.get(n) is not None), None)
        if bone is not None:
            rmw = rig_obj.matrix_world
            a, seg_b = rmw @ bone.head_local, rmw @ bone.tail_local
            return Vector((cx + s_dir * a_x_frac * sh_half, a.y, a.z - 0.015 * s_corpo)), seg_b
    return (
        Vector((cx + s_dir * a_x_frac * sh_half, sh_y, sh_z - 0.015 * s_corpo)),
        Vector((cx + s_dir * (sh_half + 0.16 * s_corpo), sh_y, elbow_z)),
    )


def _atenuar_deslocamento_ombreira(
    pw: Vector, dv: Vector, s_dir: float, cx: float, min_abs_x: float, z_piso_min: float, z_teto_max: float,
) -> Vector:
    out = dv.copy()
    if out.z < 0.0:
        room_z = max(0.0, pw.z - (z_piso_min + 0.002))
        if room_z < abs(out.z):
            out.z *= _smoothstep_01(room_z / max(abs(out.z) + 0.010, 1e-4))
    elif out.z > 0.0:
        room_hi = max(0.0, (z_teto_max - 0.002) - pw.z)
        if room_hi < out.z:
            out.z *= _smoothstep_01(room_hi / max(out.z + 0.010, 1e-4))
    if (s_dir * out.x) < 0.0:
        room_x = max(0.0, (pw.x - cx) * s_dir - min_abs_x)
        if room_x < abs(out.x):
            out.x *= _smoothstep_01(room_x / max(abs(out.x) + 0.008, 1e-4))
    return out


def _conformar_lado_capsula(
    verts, pws: list[Vector], mw_inv, bvh_c, seg_a: Vector, seg_b: Vector, *,
    s_dir: float, cx: float, sh_half: float, s_corpo: float, folga_eff: float,
    z_teto_max: float, z_piso_min: float, med_x_frac: float,
    sigma_ang: float = 0.38, sigma_t_base: float = 0.038, max_shift_base: float = 0.048, r_clamp_frac: float = 0.42,
) -> int:
    idxs = [i for i, pw in enumerate(pws) if (pw.x >= cx if s_dir > 0.0 else pw.x < cx)]
    if not idxs:
        return 0
    ab = seg_b - seg_a
    ab_len2 = max(ab.length_squared, 1e-8)
    ab_len = math.sqrt(ab_len2)
    coords: list[tuple[int, float, Vector]] = []
    bins: dict[tuple[int, int, int], tuple[float, float, Vector, float]] = {}
    t_step = max(0.018 * s_corpo, 1e-4)
    for i in idxs:
        pw = pws[i]
        t = max(0.0, min(1.0, float((pw - seg_a).dot(ab)) / ab_len2))
        diff = pw - (seg_a + ab * t)
        r = diff.length
        if r < 1e-5:
            continue
        u = diff / r
        s_pos = t * ab_len
        loc, norm, _fi, _di = bvh_c.find_nearest(pw)
        sd = float((pw - loc).dot(norm)) if (loc is not None and norm is not None) else 0.0
        coords.append((i, s_pos, u))
        key = (int(s_pos / t_step), int((math.atan2(u.y, u.z) + math.pi) / (2.0 * math.pi) * 20.0), int((u.x * s_dir + 1.0) * 6.0))
        prev = bins.get(key)
        if prev is None or sd < prev[0]:
            bins[key] = (sd, s_pos, u, r)
    samples = [
        (s_pos, u, max(0.0, min(max_shift_base * s_corpo, r_clamp_frac * r_in, sd_min - (folga_eff + 0.0015))))
        for sd_min, s_pos, u, r_in in bins.values()
    ]
    if not any(req > 1e-4 for _sp, _uk, req in samples):
        return 0
    sigma_t = max(sigma_t_base * s_corpo, 1e-4)
    inv_2sa2, inv_2st2 = 1.0 / (2.0 * sigma_ang * sigma_ang), 1.0 / (2.0 * sigma_t * sigma_t)
    lim_ang, lim_t, min_abs_x, moved = 3.0 * sigma_ang, 3.0 * sigma_t, med_x_frac * sh_half, 0
    for i, s_pos, u in coords:
        num, den = 0.0, 0.0
        for sk, uk, req_k in samples:
            dt = s_pos - sk
            if abs(dt) > lim_t:
                continue
            ang = math.acos(max(-1.0, min(1.0, float(u.dot(uk)))))
            if ang > lim_ang:
                continue
            w = math.exp(-(ang * ang) * inv_2sa2 - (dt * dt) * inv_2st2)
            num += w * req_k
            den += w
        if den <= 1e-8 or (sh := num / den) <= 1e-4:
            continue
        pw = pws[i]
        dv = _atenuar_deslocamento_ombreira(pw, -u * sh, s_dir, cx, min_abs_x, z_piso_min, z_teto_max)
        if dv.length > 1e-5:
            verts[i].co = mw_inv @ (pw + dv)
            moved += 1
    return moved


def conformar_ombreira_deltoide_bvh(
    peca_obj, corpo_obj, rig_obj, *,
    cx: float, sh_half_neg: float, sh_half_pos: float,
    sh_y: float, sh_z: float, elbow_z: float, sh_x_l: float,
    s_corpo: float, folga_eff: float, z_teto_max: float, z_piso_min: float,
    passes: int = 3, med_x_frac: float = 0.795,
    a_x_frac: float = 0.78, sigma_ang: float = 0.38, sigma_t_base: float = 0.038,
    max_shift_base: float = 0.048, r_clamp_frac: float = 0.42,
    max_step_push: float = 0.012, soldar_alvo: bool = True,
) -> int:
    """Conforma ombreiras ao arco do deltoide via deslocamento capsula-radial preservador de espessura."""
    _exigir_bpy()
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices:
        return 0
    mw, mw_inv = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe()
    segs = {
        -1.0: _segmento_braco_ombreira(rig_obj, -1.0, cx, sh_half_neg, sh_y, sh_z, elbow_z, sh_x_l, s_corpo, a_x_frac=a_x_frac),
        1.0: _segmento_braco_ombreira(rig_obj, 1.0, cx, sh_half_pos, sh_y, sh_z, elbow_z, sh_x_l, s_corpo, a_x_frac=a_x_frac),
    }
    bvh_c, bm_c = _bvh_tri_mundo(corpo_obj, soldar=soldar_alvo)
    moved = 0
    try:
        for _pass in range(max(1, passes)):
            pws = [mw @ v.co for v in verts]
            pass_mv = 0
            for s_dir in (-1.0, 1.0):
                sh_half = sh_half_neg if s_dir < 0.0 else sh_half_pos
                seg_a, seg_b = segs[s_dir]
                pass_mv += _conformar_lado_capsula(
                    verts, pws, mw_inv, bvh_c, seg_a, seg_b,
                    s_dir=s_dir, cx=cx, sh_half=sh_half, s_corpo=s_corpo, folga_eff=folga_eff,
                    z_teto_max=z_teto_max, z_piso_min=z_piso_min, med_x_frac=med_x_frac,
                    sigma_ang=sigma_ang, sigma_t_base=sigma_t_base, max_shift_base=max_shift_base, r_clamp_frac=r_clamp_frac,
                )
            if pass_mv == 0:
                break
            peca_obj.data.update()
            moved += pass_mv + resolver_colisoes_malha_bvh(
                peca_obj, corpo_obj, folga_eff, max_step=max_step_push, warmup_iters=2,
            )
        return moved
    finally:
        bm_c.free()


def construir_alvo_sobre_externo(corpo_obj, sobre_objs: Sequence[Any]):
    """Uniao mundo de corpo + faces externas de sobre_objs (sem recalc na uniao)."""
    _exigir_bpy()
    bvh_body, bm_body = _bvh_tri_mundo(corpo_obj, soldar=True)
    bm_m = bmesh.new()
    try:
        for src in (corpo_obj, *sobre_objs):
            if src is None or getattr(src, "type", None) != "MESH" or not src.data.vertices:
                continue
            bm_tmp = bmesh.new()
            try:
                bm_tmp.from_mesh(src.data)
                bmesh.ops.transform(bm_tmp, matrix=src.matrix_world, verts=bm_tmp.verts)
                bmesh.ops.triangulate(bm_tmp, faces=list(bm_tmp.faces))
                bm_tmp.normal_update()
                is_sobre = src is not corpo_obj
                vmap: dict[int, Any] = {}
                for f in bm_tmp.faces:
                    if is_sobre:
                        _loc, bn, _fi, _d = bvh_body.find_nearest(f.calc_center_median())
                        if bn is None or float(f.normal.dot(bn)) <= 0.05:
                            continue
                    fvs = [vmap.setdefault(v.index, bm_m.verts.new(v.co.copy())) for v in f.verts]
                    try:
                        bm_m.faces.new(fvs)
                    except ValueError:
                        continue
            finally:
                bm_tmp.free()
        bm_m.normal_update()
        me = bpy.data.meshes.new("_alvo_sobre_ext")
        bm_m.to_mesh(me)
        return bpy.data.objects.new("_alvo_sobre_ext", me)
    finally:
        bm_m.free()
        bm_body.free()


def medir_sobre_ombro(
    sobre_objs: Sequence[Any], cx: float, sh_z: float, sh_half: float, neck_tail_z: float, s_corpo: float,
) -> tuple[float, float]:
    """Mede simetricamente borda externa e topo Z das alcas de ombro dos objetos subjacentes."""
    pts = [
        o.matrix_world @ v.co
        for o in sobre_objs
        if o is not None and getattr(o, "type", None) == "MESH"
        for v in o.data.vertices
    ]
    z_thr = sh_z + 0.04 * s_corpo
    strap_out_l = max((-(p.x - cx) for p in pts if p.z >= z_thr and p.x < cx - 0.60 * sh_half), default=0.76 * sh_half)
    strap_out_r = max(((p.x - cx) for p in pts if p.z >= z_thr and p.x > cx + 0.60 * sh_half), default=0.76 * sh_half)
    strap_top_z = max(
        (p.z for p in pts if abs(p.x - cx) >= 0.68 * sh_half and p.z <= neck_tail_z + 0.01),
        default=sh_z + 0.08 * s_corpo,
    )
    return 0.5 * (strap_out_l + strap_out_r), strap_top_z


def assentar_par_deltoide_bvh(
    verts, idx_neg: Sequence[int], idx_pos: Sequence[int], bvh_alvo, sh_half: float, *,
    cx: float, folga_tol: float, s_corpo: float, z_teto_max: float, z_piso_min: float,
    med_x_lim: float, abs_x_in_tgt: float, w_med: float,
    degs: Sequence[int], dz_range: Sequence[int], dx_in_range: Sequence[int],
    grupos: Sequence[tuple[float, Sequence[int]]] | None = None,
) -> bool:
    """Assenta conjuntamente par L/R (ou subconjunto) mantendo simetria de angulo, recuo e altura."""
    itens = [(s_d, idxs) for s_d, idxs in (grupos if grupos is not None else ((-1.0, idx_neg), (1.0, idx_pos))) if idxs]
    if not itens:
        return False
    pares: list[tuple[float, Sequence[int], Vector, list[Vector]]] = []
    for s_dir, idxs in itens:
        xs = [verts[i].co.x for i in idxs]
        ys = [verts[i].co.y for i in idxs]
        zs = [verts[i].co.z for i in idxs]
        piv = Vector((0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys)), 0.5 * (min(zs) + max(zs))))
        pares.append((s_dir, idxs, piv, [verts[i].co.copy() for i in idxs[::max(1, len(idxs) // 300)]]))

    best: tuple[float, int, float, float] | None = None
    for deg in degs:
        rpts_pair: list[tuple[float, list[Vector]]] = []
        z_lo_all, z_hi_all, up_in_all = float("inf"), float("-inf"), float("inf")
        for s_dir, _idxs, piv, sub in pares:
            rot_m = Matrix.Rotation(-s_dir * math.radians(deg), 3, "Y") if deg != 0 else None
            rp = [piv + rot_m @ (p - piv) for p in sub] if rot_m is not None else sub
            rpts_pair.append((s_dir, rp))
            zl, zh = min(p.z for p in rp), max(p.z for p in rp)
            z_lo_all, z_hi_all = min(z_lo_all, zl), max(z_hi_all, zh)
            up_in_all = min(up_in_all, min(((p.x - cx) * s_dir for p in rp if p.z >= zl + 0.55 * max(zh - zl, 1e-4)), default=sh_half))
        for dz_mm in dz_range:
            dz = (dz_mm / 1000.0) * s_corpo
            if (z_hi_all + dz) > z_teto_max or (z_lo_all + dz) < (z_piso_min - 0.003):
                continue
            for dx_in_mm in dx_in_range:
                dx_out_s = -(dx_in_mm / 1000.0) * s_corpo
                if (up_in_all + dx_out_s) < med_x_lim:
                    continue
                sds, aborted = [], False
                for s_dir, rp in rpts_pair:
                    dx = s_dir * dx_out_s
                    for p in rp:
                        tp = Vector((p.x + dx, p.y, p.z + dz))
                        loc, norm, _f, _d = bvh_alvo.find_nearest(tp)
                        if loc is None or norm is None:
                            continue
                        if (sd := float((tp - loc).dot(norm))) < folga_tol:
                            aborted = True
                            break
                        sds.append(sd)
                    if aborted:
                        break
                if not aborted and sds:
                    score = _percentil(sorted(sds), 0.5) + w_med * max(0.0, (up_in_all + dx_out_s) - abs_x_in_tgt)
                    if best is None or score < best[0]:
                        best = (score, deg, dx_out_s, dz)
    if best is None:
        return False
    _, w_deg, w_dx_out, w_dz = best
    for s_dir, idxs, piv, _sub in pares:
        rot_w = Matrix.Rotation(-s_dir * math.radians(w_deg), 3, "Y") if w_deg != 0 else None
        dv = Vector((s_dir * w_dx_out, 0.0, w_dz))
        for i in idxs:
            verts[i].co = ((piv + rot_w @ (verts[i].co - piv)) if rot_w is not None else verts[i].co) + dv
    return True


def empurrar_par_ombreiras_simetrico_bvh(
    verts, idx_neg: Sequence[int], idx_pos: Sequence[int], bvh_alvo, *,
    cx: float, folga_eff: float, s_corpo: float, z_teto_max: float, z_piso_min: float,
    max_iters: int = 8, max_step: float = 0.015, tol_pen_frac: float = 0.02,
) -> int:
    """Empurra par L/R de ombreiras simetricamente fora do BVH mantendo alinhamento X/Y."""
    lados = [(-1.0, idx_neg), (1.0, idx_pos)]
    total_v = sum(len(idxs) for _, idxs in lados)
    if total_v == 0:
        return 0
    movidos, cum_dy, max_dy = 0, 0.0, 0.015 * s_corpo
    for _ in range(max_iters):
        ax = ay = az = wtot = 0.0
        pen, z_lo, z_hi = 0, float("inf"), float("-inf")
        for s_dir, idxs in lados:
            for i in idxs:
                p = verts[i].co
                z_lo, z_hi = min(z_lo, float(p.z)), max(z_hi, float(p.z))
                loc, norm, _f, _d = bvh_alvo.find_nearest(p)
                if loc is not None and norm is not None and (sd := float((p - loc).dot(norm))) < folga_eff:
                    w = folga_eff - sd
                    ax += w * (s_dir * float(norm.x))
                    ay += w * float(norm.y)
                    az += w * float(norm.z)
                    wtot += w
                    pen += 1
        if (pen / float(total_v)) <= tol_pen_frac or wtot <= 1e-9:
            break
        dx_out = max(0.0, ax / wtot)
        dy = max(-max_dy - cum_dy, min(max_dy - cum_dy, ay / wtot))
        dz = max((z_piso_min + 0.001) - z_lo, min((z_teto_max - 0.001) - z_hi, az / wtot))
        step_v = Vector((dx_out, dy, dz))
        if step_v.length > max_step:
            step_v *= max_step / step_v.length
        cum_dy += float(step_v.y)
        for s_dir, idxs in lados:
            dv = Vector((s_dir * float(step_v.x), float(step_v.y), float(step_v.z)))
            for i in idxs:
                verts[i].co += dv
            movidos += len(idxs)
    return movidos
