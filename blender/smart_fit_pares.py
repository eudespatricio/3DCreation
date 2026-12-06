"""Separacao de ponte L/R, poda de sombra de chao e push rigido para pares (camada L1)."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

_pr: Any = None
if __package__:
    from .smart_fit_contato import HAS_BPY, BVHTree, Vector, _bvh_mundo, _exigir_bpy, _ilha_indices_bmesh, bmesh
    from .smart_fit_elmo import _percentil
    if HAS_BPY:
        from . import postprocess_repair as _pr
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_contato import HAS_BPY, BVHTree, Vector, _bvh_mundo, _exigir_bpy, _ilha_indices_bmesh, bmesh  # type: ignore[import-not-found]
    from smart_fit_elmo import _percentil  # type: ignore[import-not-found]
    if HAS_BPY:
        import postprocess_repair as _pr  # type: ignore[import-not-found]

__all__ = [
    "HAS_BPY", "separar_ponte_e_sombra_lr", "empurrar_lados_rigido_bvh", "limitar_teto_z_ombreiras",
    "compactar_aba_tornozelo_calcas", "suavizar_delta_1ring", "acoplar_casca_kdtree",
    "medir_colisoes_corpo_bvh", "resolver_colisoes_malha_bvh",
]


def _uv_area_2d(f, uv_lay) -> float:
    u = [lp[uv_lay].uv for lp in f.loops[:3]]
    return 0.5 * abs((u[1].x - u[0].x) * (u[2].y - u[0].y) - (u[2].x - u[0].x) * (u[1].y - u[0].y))


def _achar_celula_livre(occ: set[tuple[int, int]], w3d: float, h3d: float, s_uv: float) -> tuple[int, int, int, int, float] | None:
    for mult in (1.0, 0.75, 0.5, 0.35, 0.25):
        sc = s_uv * mult
        cw, ch = max(1, math.ceil(w3d * sc * 64.0)), max(1, math.ceil(h3d * sc * 64.0))
        if cw > 62 or ch > 62:
            continue
        for gx0 in range(1, 64 - cw):
            for gy0 in range(1, 64 - ch):
                if all((gx, gy) not in occ for gx in range(gx0, gx0 + cw) for gy in range(gy0, gy0 + ch)):
                    return gx0, gy0, cw, ch, sc
    return None


def _face_sig(f) -> frozenset[tuple[int, int, int]]:
    return frozenset((round(v.co.x * 1e4), round(v.co.y * 1e4), round(v.co.z * 1e4)) for v in f.verts)


def _coletar_uv_stats(bm, uv_lay, excluir: set[Any] | None = None) -> tuple[list[float], set[tuple[int, int]]]:
    ratios: list[float] = []
    occ: set[tuple[int, int]] = set()
    skip = excluir or set()
    for f in bm.faces:
        if len(f.verts) < 3 or f in skip:
            continue
        if (au := _uv_area_2d(f, uv_lay)) > 1e-10 and (a3 := f.calc_area()) > 1e-6:
            ratios.append(math.sqrt(au / a3))
        uvs = [lp[uv_lay].uv for lp in f.loops]
        gx0, gx1 = max(0, min(63, int(math.floor(min(u.x for u in uvs) * 64.0)))), max(0, min(63, int(math.floor(max(u.x for u in uvs) * 64.0))))
        gy0, gy1 = max(0, min(63, int(math.floor(min(u.y for u in uvs) * 64.0)))), max(0, min(63, int(math.floor(max(u.y for u in uvs) * 64.0))))
        occ.update((gx, gy) for gx in range(gx0, gx1 + 1) for gy in range(gy0, gy1 + 1))
    return ratios, occ


def _empacotar_faces_uv(bm, cap_set: set[Any], uv_lay, ratios: list[float], occ: set[tuple[int, int]]) -> None:
    if uv_lay is None or not cap_set:
        return
    bm.normal_update()
    s_uv = max(0.2, min(4.0, _percentil(sorted(ratios), 0.5) if ratios else 0.7))
    for f in sorted(cap_set, key=lambda x: x.calc_area(), reverse=True):
        if not f.is_valid or len(f.verts) < 3:
            continue
        n = f.normal.normalized() if f.normal.length > 1e-8 else Vector((1.0, 0.0, 0.0))
        ref = Vector((0.0, 0.0, 1.0)) if abs(n.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        t1 = n.cross(ref).normalized()
        t2 = n.cross(t1).normalized()
        pts = [(lp.vert.co.dot(t1), lp.vert.co.dot(t2)) for lp in f.loops]
        min_x, min_y = min(p[0] for p in pts), min(p[1] for p in pts)
        w3d, h3d = max(max(p[0] for p in pts) - min_x, 1e-4), max(max(p[1] for p in pts) - min_y, 1e-4)
        slot = _achar_celula_livre(occ, w3d, h3d, s_uv)
        if slot is None:
            gx0, gy0 = next(((gx, gy) for gx in range(1, 63) for gy in range(1, 63) if (gx, gy) not in occ), (1, 1))
            cw, ch, sc = 1, 1, s_uv * 0.25
        else:
            gx0, gy0, cw, ch, sc = slot
        sc_box = min(sc, max(((cw / 64.0) - 2e-4) / w3d, 1e-4), max(((ch / 64.0) - 2e-4) / h3d, 1e-4))
        u0, v0 = (gx0 / 64.0) + 1e-4, (gy0 / 64.0) + 1e-4
        for lp, (px, py) in zip(f.loops, pts):
            lp[uv_lay].uv = (max(0.005, min(0.995, u0 + (px - min_x) * sc_box)), max(0.005, min(0.995, v0 + (py - min_y) * sc_box)))
        occ.update((gx, gy) for gx in range(gx0, min(64, gx0 + cw)) for gy in range(gy0, min(64, gy0 + ch)))


def _tampar_com_uv(bm) -> None:
    uv_lay = bm.loops.layers.uv.active
    ratios, occ = _coletar_uv_stats(bm, uv_lay) if uv_lay is not None else ([], set())
    if not (open_e := [e for e in bm.edges if len(e.link_faces) == 1]):
        return
    ret = bmesh.ops.holes_fill(bm, edges=open_e, sides=0)
    cap_set = {f for f in ret.get("faces", []) if f.is_valid}
    if (cap_ngons := [f for f in cap_set if len(f.verts) > 3]):
        t_ret = bmesh.ops.triangulate(bm, faces=cap_ngons)
        cap_set = {f for f in cap_set if f.is_valid} | {f for f in t_ret.get("faces", []) if f.is_valid}
    if (other_ngons := [f for f in bm.faces if len(f.verts) > 3]):
        bmesh.ops.triangulate(bm, faces=other_ngons)
    if uv_lay is not None:
        cap_set |= {f for f in bm.faces if f.is_valid and len(f.verts) >= 3 and _uv_area_2d(f, uv_lay) <= 1e-10}
    _empacotar_faces_uv(bm, cap_set, uv_lay, ratios, occ)


def _reempacotar_uvs_anomalos(peca_obj, *, sigs_antes: set[frozenset[tuple[int, int, int]]] | None = None) -> int:
    bm = bmesh.new()
    bm.from_mesh(peca_obj.data)
    uv_lay = bm.loops.layers.uv.active
    if uv_lay is None or not bm.faces:
        bm.free()
        return 0
    ratios = [math.sqrt(au / a3) for f in bm.faces if len(f.verts) >= 3 and (au := _uv_area_2d(f, uv_lay)) > 1e-10 and (a3 := f.calc_area()) > 1e-6]
    s_uv = max(0.2, min(4.0, _percentil(sorted(ratios), 0.5) if ratios else 0.7))
    r_med = s_uv * s_uv
    bad_set = {
        f for f in bm.faces if len(f.verts) >= 3 and (
            _uv_area_2d(f, uv_lay) <= 1e-10
            or (f.calc_area() > 1e-6 and (_uv_area_2d(f, uv_lay) / f.calc_area()) > 6.0 * r_med)
            or any((lp[uv_lay].uv - lp.link_loop_next[uv_lay].uv).length > 0.14 and (lp.vert.co - lp.link_loop_next.vert.co).length < 0.15 for lp in f.loops)
        )
    }
    if sigs_antes is not None and 0 < len(novas := {f for f in bm.faces if len(f.verts) >= 3 and _face_sig(f) not in sigs_antes}) <= 250:
        bad_set |= novas
    if not bad_set:
        bm.free()
        return 0
    ratios_ok, occ = _coletar_uv_stats(bm, uv_lay, excluir=bad_set)
    _empacotar_faces_uv(bm, bad_set, uv_lay, ratios_ok or ratios, occ)
    _gravar_bm(peca_obj, bm)
    return len(bad_set)


def _gravar_bm(peca_obj, bm) -> None:
    bm.to_mesh(peca_obj.data)
    bm.free()
    peca_obj.data.update()


def _sig_ilhas(peca_obj) -> tuple[list[list[int]], list[list[int]]]:
    ilhas = _ilha_indices_bmesh(peca_obj)
    return ilhas, [i for i in ilhas if len(i) >= max(12, int(0.02 * len(peca_obj.data.vertices)))]


def _aplicar_corte_e_podar(peca_obj, bm, lixo_faces: list[Any]) -> list[list[int]]:
    if lixo_faces and len(lixo_faces) < len(bm.faces):
        bmesh.ops.delete(bm, geom=lixo_faces, context="FACES")
    _pr._limpar_soltos_bm(bm)
    _tampar_com_uv(bm)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    _pr._garantir_orientacao_externa_bm(bm)
    sigs_antes = {_face_sig(f) for f in bm.faces}
    _gravar_bm(peca_obj, bm)
    _pr.reparar_malha(peca_obj, permitir_bordas_abertas=False)
    _reempacotar_uvs_anomalos(peca_obj, sigs_antes=sigs_antes)
    ilhas, sig = _sig_ilhas(peca_obj)
    if 2 <= len(sig) < len(ilhas):
        drop = {idx for ilh in ilhas if ilh not in sig for idx in ilh}
        bm2 = bmesh.new()
        bm2.from_mesh(peca_obj.data)
        if (lixo := [f for f in bm2.faces if any(v.index in drop for v in f.verts)]) and len(lixo) < len(bm2.faces):
            bmesh.ops.delete(bm2, geom=lixo, context="FACES")
            _pr._limpar_soltos_bm(bm2)
            _gravar_bm(peca_obj, bm2)
        else:
            bm2.free()
        _ilhas, sig = _sig_ilhas(peca_obj)
    return sorted(sig, key=len, reverse=True)


def separar_ponte_e_sombra_lr(peca_obj, *, cortar_sombra_chao: bool = False) -> dict[str, Any]:
    """Corta ponte no vale central de X e poda eventual aba de sombra de chao em L/R."""
    _exigir_bpy()
    if peca_obj is None or not peca_obj.data.vertices:
        return {"aplicado": False, "motivo": "malha_vazia"}
    bm = bmesh.new()
    bm.from_mesh(peca_obj.data)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
    mw = peca_obj.matrix_world
    xs = sorted((mw @ v.co).x for v in bm.verts)
    lo, hi = _percentil(xs, 0.05), _percentil(xs, 0.95)
    counts = [sum(1 for x in xs if lo + i * (hi - lo) / 20 <= x < lo + (i + 1) * (hi - lo) / 20) for i in range(20)]
    x_val = lo + (min(range(6, 14), key=lambda i: counts[i]) + 0.5) * max(hi - lo, 1e-4) / 20.0
    half_gap = max(0.006, 0.02 * (hi - lo))
    bridge_f = [f for f in bm.faces if any(abs((mw @ v.co).x - x_val) < half_gap for v in f.verts) or (min((mw @ v.co).x for v in f.verts) < x_val < max((mw @ v.co).x for v in f.verts))]
    sig_pos = _aplicar_corte_e_podar(peca_obj, bm, bridge_f)
    if cortar_sombra_chao and len(sig_pos) >= 2:
        verts, fora_idx = peca_obj.data.vertices, set()
        for ilh in sig_pos:
            pts = [mw @ verts[i].co for i in ilh]
            z0, z1 = min(p.z for p in pts), max(p.z for p in pts)
            h = max(z1 - z0, 1e-4)
            if (shaft := [p.x for p in pts if p.z >= z0 + 0.15 * h]):
                sx0, sx1 = min(shaft), max(shaft)
                pad = 0.20 * max(sx1 - sx0, 1e-4)
                fora_idx |= {i for i, p in zip(ilh, pts) if p.z <= z0 + 0.10 * h and (p.x < sx0 - pad or p.x > sx1 + pad)}
        if fora_idx:
            bm2 = bmesh.new()
            bm2.from_mesh(peca_obj.data)
            sig_pos = _aplicar_corte_e_podar(peca_obj, bm2, [f for f in bm2.faces if any(v.index in fora_idx for v in f.verts)])
    return {"aplicado": True, "x_corte": round(x_val, 5), "ilhas": len(sig_pos)}


def empurrar_lados_rigido_bvh(
    peca_obj, corpo_obj, lados_idxs: Sequence[Sequence[int]], folga_eff: float, *,
    max_iters: int = 4, max_step: float = 0.025, peso_z: float = 1.0, cx: float = 0.0, tol_pen_frac: float = 0.05,
) -> int:
    """Empurra cada lado como corpo rigido via normal media BVH preservando espessura e UVs."""
    _exigir_bpy()
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices:
        return 0
    mw, mw_inv = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe()
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    empurrados = 0
    try:
        for idxs in lados_idxs:
            for _ in range(max_iters if idxs else 0):
                acc, wtot, pen = Vector((0.0, 0.0, 0.0)), 0.0, 0
                for idx in idxs:
                    pw = mw @ verts[idx].co
                    loc, norm, _f, _d = bvh_c.find_nearest(pw)
                    if loc is not None and norm is not None and (sd := float((pw - loc).dot(norm))) < folga_eff:
                        w = folga_eff - sd
                        acc, wtot, pen = acc + norm * w, wtot + w, pen + 1
                if (pen / float(len(idxs))) <= tol_pen_frac or wtot <= 1e-9:
                    break
                raw = acc / wtot
                if peso_z < 1.0:
                    s_x = -1.0 if (sum((mw @ verts[i].co).x for i in idxs) / len(idxs)) < cx else 1.0
                    x_n = raw.x + (s_x * raw.z * (1.0 - peso_z) * 0.85 if raw.z > 0.0 else 0.0)
                    step = Vector((x_n, raw.y, raw.z * peso_z))
                else:
                    step = raw
                delta = step.normalized() * max_step if step.length > max_step else step
                for idx in idxs:
                    verts[idx].co = mw_inv @ ((mw @ verts[idx].co) + delta)
                empurrados += len(idxs)
        if empurrados > 0:
            peca_obj.data.update()
        return empurrados
    finally:
        bm_c.free()


def limitar_teto_z_ombreiras(peca_obj, corpo_obj, cx: float, folga_eff: float, z_teto_max: float, z_piso_min: float) -> int:
    """Garante teto Z maximo das ombreiras e restaura folga lateral BVH sem subir Z."""
    _exigir_bpy()
    verts, movidos = peca_obj.data.vertices, 0
    if not verts or not corpo_obj.data.vertices:
        return 0
    for idxs in ([v.index for v in verts if v.co.x < cx], [v.index for v in verts if v.co.x >= cx]):
        if not idxs:
            continue
        s_min_z, s_max_z = min(verts[i].co.z for i in idxs), max(verts[i].co.z for i in idxs)
        if s_max_z <= z_teto_max:
            continue
        dz_down = s_max_z - z_teto_max
        if s_min_z - dz_down >= z_piso_min:
            for i in idxs:
                verts[i].co.z -= dz_down
        elif z_teto_max > z_piso_min + 1e-4 and s_max_z > s_min_z + 1e-4:
            sc_z = (z_teto_max - z_piso_min) / (s_max_z - s_min_z)
            for i in idxs:
                verts[i].co.z = z_piso_min + (verts[i].co.z - s_min_z) * sc_z
        peca_obj.data.update()
        movidos += len(idxs) + empurrar_lados_rigido_bvh(
            peca_obj, corpo_obj, [idxs], folga_eff, max_iters=6, max_step=0.025, peso_z=0.0, cx=cx, tol_pen_frac=0.0,
        )
    return movidos


def compactar_aba_tornozelo_calcas(peca_obj, c_verts: Sequence[Any], foot_z: float, knee_z: float, folga_eff: float, s_corpo: float) -> int:
    """Encolhe suavemente abas de calcado na barra inferior da calca para caber sob as botas."""
    shin_vs = [v for v in c_verts if foot_z <= v.z <= knee_z]
    if len(shin_vs) < 4:
        return 0
    shin_ys = sorted(float(v.y) for v in shin_vs)
    y_lo, y_hi = _percentil(shin_ys, 0.02) - folga_eff - 0.008 * s_corpo, _percentil(shin_ys, 0.98) + folga_eff + 0.006 * s_corpo
    z_lim, fade_span, movidos = min(knee_z - 0.06 * s_corpo, foot_z + 0.14 * s_corpo), max(0.05 * s_corpo, 1e-4), 0
    for v in peca_obj.data.vertices:
        if (vz := float(v.co.z)) <= z_lim:
            t = max(0.0, min(1.0, (z_lim - vz) / fade_span))
            w = t * t * (3.0 - 2.0 * t)
            if v.co.y > y_hi:
                v.co.y, movidos = float(v.co.y) + w * (y_hi - float(v.co.y)), movidos + 1
            elif v.co.y < y_lo:
                v.co.y, movidos = float(v.co.y) + w * (y_lo - float(v.co.y)), movidos + 1
    if movidos > 0:
        peca_obj.data.update()
    return movidos


def suavizar_delta_1ring(
    delta: dict[int, Any], adj: dict[int, list[int]], req_n: dict[int, tuple[Any, float]], alvo_set: set[int],
) -> dict[int, Any]:
    """Suaviza deslocamento em 1-ring preservando clearance minimo nos vertices restritos."""
    cur, zero = dict(delta), Vector((0.0, 0.0, 0.0))
    for _ in range(2):
        nxt: dict[int, Any] = {}
        for idx in (set(cur) | {nb for i in cur for nb in adj.get(i, ())}) & alvo_set:
            nbs, d0 = [nb for nb in adj.get(idx, ()) if nb in alvo_set], cur.get(idx, zero)
            dn = (d0 * 0.65 + (sum((cur.get(nb, zero) for nb in nbs), zero) / float(len(nbs))) * 0.35) if nbs else d0
            if idx in req_n and (proj := float(dn.dot((rn := req_n[idx])[0]))) < rn[1]:
                dn = dn + rn[0] * (rn[1] - proj)
            if dn.length > 1e-8:
                nxt[idx] = dn
        cur = nxt
    return cur


def acoplar_casca_kdtree(
    pws: dict[int, Any], delta: dict[int, Any], req_n: dict[int, tuple[Any, float]], *, radius: float = 0.030,
) -> dict[int, tuple[Any, float]]:
    """Propaga folga minima para a parede externa de cascas duplas sem inversao de volume."""
    if not delta:
        return dict(req_n)
    from mathutils.kdtree import KDTree
    kd = KDTree(len(delta))
    for pid in delta:
        kd.insert(pws[pid], pid)
    kd.balance()
    extra_req, zero = dict(req_n), Vector((0.0, 0.0, 0.0))
    for idx, pw in pws.items():
        best_dv, changed = delta.get(idx, zero), False
        for co_p, pid, dist_p in kd.find_range(pw, radius):
            if pid == idx or dist_p < 1e-5:
                continue
            nrm, req_pid = req_n[pid]
            if float((pw - co_p).dot(nrm)) > max(0.0015, (0.45 if dist_p <= 0.012 else 0.78) * dist_p) and (proj := float(best_dv.dot(nrm))) < req_pid:
                best_dv, changed = best_dv + nrm * (req_pid - proj), True
        if changed and best_dv.length > 1e-8:
            delta[idx], extra_req[idx] = best_dv, (best_dv.normalized(), best_dv.length)
    return extra_req


def _bvh_tri_mundo(obj, *, soldar: bool = False) -> tuple[Any, Any]:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
    if soldar:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    if soldar:
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return BVHTree.FromBMesh(bm), bm


def _eh_solido_g0(peca_obj) -> bool:
    bm_w = bmesh.new()
    try:
        bm_w.from_mesh(peca_obj.data)
        bmesh.ops.remove_doubles(bm_w, verts=list(bm_w.verts), dist=1e-5)
        if not bm_w.faces or any(len(e.link_faces) == 1 for e in bm_w.edges):
            return False
        vis, comp = set(), 0
        for f0 in bm_w.faces:
            if f0 not in vis:
                comp, st = comp + 1, [f0]
                vis.add(f0)
                while st:
                    novos = {f2 for v in st.pop().verts for f2 in v.link_faces if f2 not in vis}
                    vis |= novos
                    st.extend(novos)
        return (len(bm_w.verts) - len(bm_w.edges) + len(bm_w.faces)) == 2 * comp
    finally:
        bm_w.free()


def _filtrar_tampas_solidas(bm_p, overlaps: Sequence[tuple[int, int]], floor_z: float | None, solido_g0: bool) -> list[tuple[int, int]]:
    if not overlaps or (floor_z is None and not solido_g0):
        return list(overlaps)
    zs = [v.co.z for v in bm_p.verts]
    z_min, z_max = min(zs, default=0.0), max(zs, default=0.0)
    lim_t = z_min + 0.72 * max(z_max - z_min, 1e-4)
    bm_p.normal_update()
    skip: set[int] = set()
    for fa in {a for a, _ in overlaps}:
        cz, nz = (f := bm_p.faces[fa]).calc_center_median().z, f.normal.z
        if (floor_z is not None and cz <= float(floor_z) + 0.008 and nz < -0.65) or (solido_g0 and cz >= lim_t and nz > 0.65):
            skip.add(fa)
    return [(fa, fb) for fa, fb in overlaps if fa not in skip] if skip else list(overlaps)


def medir_colisoes_corpo_bvh(
    peca_obj, corpo_obj, *, pen_tol: float = -0.0005, floor_z: float | None = None,
) -> tuple[int, int, float, float]:
    """Mede sobreposicoes triangulo-triangulo e penetracoes de vertices da peca contra o corpo."""
    _exigir_bpy()
    if not peca_obj.data.vertices or not corpo_obj.data.vertices or not peca_obj.data.polygons or not corpo_obj.data.polygons:
        return 0, 0, 0.0, 0.0
    solido_g0, (bvh_p, bm_p), (bvh_c, bm_c) = _eh_solido_g0(peca_obj), _bvh_tri_mundo(peca_obj, soldar=False), _bvh_tri_mundo(corpo_obj, soldar=True)
    try:
        col_tri, mw = len(_filtrar_tampas_solidas(bm_p, bvh_p.overlap(bvh_c), floor_z, solido_g0)), peca_obj.matrix_world
        res_v = [(float((pw - loc).dot(norm)), float(dist)) for v in peca_obj.data.vertices for pw in (mw @ v.co,) for loc, norm, _f, dist in (bvh_c.find_nearest(pw),) if loc is not None and norm is not None]
        sds, dists = [r[0] for r in res_v], [r[1] for r in res_v]
        return col_tri, sum(1 for s in sds if s < pen_tol), min(sds, default=0.0), min(dists, default=0.0)
    finally:
        bm_p.free()
        bm_c.free()


def _acumular_sobreposicao_tri(
    bm_p, bm_c, bvh_c, overlaps: Sequence[tuple[int, int]], alvo_set: set[int],
    folga_eff: float, step_lim: float, delta: dict[int, Any], req_n: dict[int, tuple[Any, float]],
) -> None:
    from mathutils.geometry import closest_point_on_tri
    by_fa: dict[int, list[int]] = {}
    for fa, fb in overlaps:
        by_fa.setdefault(fa, []).append(fb)
    zero = Vector((0.0, 0.0, 0.0))
    for fa_idx, fbs in by_fa.items():
        if len((f := bm_p.faces[fa_idx]).verts) < 3 or not (f_vids := [v.index for v in f.verts if v.index in alvo_set]):
            continue
        v0, v1, v2 = f.verts[0].co, f.verts[1].co, f.verts[2].co
        best_req, best_norm, seen_bv = 0.0, None, set()
        for sp in [f.calc_center_median()] + [a.lerp(b, t) for a, b in ((v0, v1), (v1, v2), (v2, v0)) for t in (0.25, 0.5, 0.75)]:
            loc, norm, _f, _d = bvh_c.find_nearest(sp)
            if loc is not None and norm is not None and (sd := float((sp - loc).dot(norm))) < folga_eff and (folga_eff - sd) > best_req:
                best_req, best_norm = folga_eff - sd, norm
        for fb in (bm_c.faces[i] for i in fbs if bm_c.faces[i].normal.length > 1e-8):
            nb = fb.normal.normalized()
            for bv in fb.verts:
                if bv.index not in seen_bv and (seen_bv.add(bv.index) or True):
                    if (sd_b := float((closest_point_on_tri(bv.co, v0, v1, v2) - bv.co).dot(nb))) < folga_eff and (folga_eff - sd_b) > best_req:
                        best_req, best_norm = folga_eff - sd_b, nb
        if best_norm is not None and best_req > 1e-5:
            step_r = min(step_lim, best_req + 0.0005)
            for vid in f_vids:
                if (proj := float((cur_dv := delta.get(vid, zero)).dot(best_norm))) < step_r:
                    ndv = cur_dv + best_norm * (step_r - proj)
                    delta[vid], req_n[vid] = ndv, (ndv.normalized(), ndv.length)


def resolver_colisoes_malha_bvh(
    peca_obj, corpo_obj, folga_eff: float, *, max_step: float = 0.022,
    floor_z: float | None = None, vert_indices: Sequence[int] | None = None,
    max_iters: int = 10, warmup_iters: int = 0,
) -> int:
    """Resolve penetracoes de vertices e colisoes triangulo-triangulo contra o corpo via BVH."""
    _exigir_bpy()
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices or not peca_obj.data.polygons or not corpo_obj.data.polygons:
        return 0
    alvo_set, adj = set(range(len(verts))) if vert_indices is None else set(vert_indices), {}
    for edge in getattr(peca_obj.data, "edges", ()):
        adj.setdefault(edge.vertices[0], []).append(edge.vertices[1])
        adj.setdefault(edge.vertices[1], []).append(edge.vertices[0])
    folga_lim, step_lim, solido_g0 = max(float(folga_eff), 0.0), max(float(max_step), 1e-4), _eh_solido_g0(peca_obj)
    mw, mw_inv, (bvh_c, bm_c), empurrados, skip_warmup = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe(), _bvh_tri_mundo(corpo_obj, soldar=True), 0, False
    try:
        for checar_tris in [False] * max(0, int(warmup_iters)) + [True] * max(1, int(max_iters)):
            if skip_warmup and not checar_tris:
                continue
            overlaps, bm_p = (), None
            if checar_tris:
                bvh_p, bm_p = _bvh_tri_mundo(peca_obj, soldar=False)
                overlaps = _filtrar_tampas_solidas(bm_p, bvh_p.overlap(bvh_c), floor_z, solido_g0)
            pws, delta, req_n = {idx: mw @ verts[idx].co for idx in alvo_set}, {}, {}
            for idx, pw in pws.items():
                loc, norm, _f, _d = bvh_c.find_nearest(pw)
                if loc is None or norm is None or (sd := float((pw - loc).dot(norm))) >= folga_lim:
                    continue
                if floor_z is not None and pw.z <= float(floor_z) + 0.004 and norm.z < -0.5:
                    if (nh := Vector((norm.x, norm.y, 0.0))).length <= 1e-4:
                        continue
                    norm = nh.normalized()
                delta[idx], req_n[idx] = norm * (req := min(step_lim, folga_lim - sd)), (norm, req)
            if bm_p is not None:
                if overlaps:
                    _acumular_sobreposicao_tri(bm_p, bm_c, bvh_c, overlaps, alvo_set, folga_lim, step_lim, delta, req_n)
                bm_p.free()
            if not delta:
                if checar_tris:
                    break
                skip_warmup = True
                continue
            extra_req = acoplar_casca_kdtree(pws, delta, req_n)
            for idx, dv in suavizar_delta_1ring(delta, adj, extra_req, alvo_set).items():
                pw_new = pws[idx] + dv
                verts[idx].co = mw_inv @ Vector((pw_new.x, pw_new.y, max(pw_new.z, float(floor_z)) if floor_z is not None else pw_new.z))
                empurrados += 1
            peca_obj.data.update()
        return empurrados
    finally:
        bm_c.free()
