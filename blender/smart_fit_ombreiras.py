"""Posicionamento anatomico e fechamento BVH em deltoides para ombreiras (camada L1/L2)."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_armadura import _garantir_zero_colisao_bvh, _normalizar_densidade_uv_armadura
    from .smart_fit_casca import (
        assentar_par_deltoide_bvh, conformar_ombreira_deltoide_bvh, construir_alvo_sobre_externo,
        desencruzar_casca_dupla, empurrar_par_ombreiras_simetrico_bvh, medir_sobre_ombro,
    )
    from .smart_fit_contato import (
        HAS_BPY, Matrix, Vector, _aplicar_identidade_peca, _exigir_bpy,
        _ilha_indices_bmesh, _limites_corpo_e_rig, _limpar_topologia_smart_fit, bmesh, bpy,
    )
    from .smart_fit_elmo import _percentil
    from .smart_fit_pares import (
        _bvh_tri_mundo, empurrar_lados_rigido_bvh, limitar_teto_z_ombreiras, medir_colisoes_corpo_bvh,
        resolver_colisoes_malha_bvh, separar_ponte_e_sombra_lr,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_armadura import _garantir_zero_colisao_bvh, _normalizar_densidade_uv_armadura  # type: ignore[import-not-found]
    from smart_fit_casca import (  # type: ignore[import-not-found]
        assentar_par_deltoide_bvh, conformar_ombreira_deltoide_bvh, construir_alvo_sobre_externo,
        desencruzar_casca_dupla, empurrar_par_ombreiras_simetrico_bvh, medir_sobre_ombro,
    )
    from smart_fit_contato import (  # type: ignore[import-not-found]
        HAS_BPY, Matrix, Vector, _aplicar_identidade_peca, _exigir_bpy,
        _ilha_indices_bmesh, _limites_corpo_e_rig, _limpar_topologia_smart_fit, bmesh, bpy,
    )
    from smart_fit_elmo import _percentil  # type: ignore[import-not-found]
    from smart_fit_pares import (  # type: ignore[import-not-found]
        _bvh_tri_mundo, empurrar_lados_rigido_bvh, limitar_teto_z_ombreiras, medir_colisoes_corpo_bvh,
        resolver_colisoes_malha_bvh, separar_ponte_e_sombra_lr,
    )

__all__ = ["HAS_BPY", "posicionar_ombreiras_anatomico"]


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _arm_angle_rad(rig_obj, side_is_left: bool) -> float:
    """Estima angulo do braco (UpperArm) relativo a vertical em radianos."""
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return math.radians(35.0)
    names = ("UpperArm.L", "LeftUpperArm") if side_is_left else ("UpperArm.R", "RightUpperArm")
    bone = next((rig_obj.data.bones.get(n) for n in names if rig_obj.data.bones.get(n) is not None), None)
    if bone is None:
        return math.radians(35.0)
    mw = rig_obj.matrix_world
    dv = (mw @ bone.tail_local) - (mw @ bone.head_local)
    return math.atan2(abs(float(dv.x)), max(-float(dv.z), 1e-4))


def _medir_deltoide_lado(
    c_verts: Sequence[Any], cx: float, sh_x: float, sh_y: float, sh_z: float,
    z_teto_max: float, neck_tail_z: float, mid_biceps_z: float, s_corpo: float, folga_eff: float,
) -> dict[str, float]:
    """Mede superficie real do acromio e deltoide no corpo alvo."""
    s_dir = 1.0 if sh_x >= cx else -1.0
    sh_half = max(abs(sh_x - cx), 0.12 * s_corpo)
    z_top_lim = min(neck_tail_z, z_teto_max)
    delt_vs = [
        v for v in c_verts
        if 0.78 * sh_half <= (v.x - cx) * s_dir <= sh_half + 0.08 * s_corpo
        and mid_biceps_z <= v.z <= z_top_lim and abs(v.y - sh_y) <= 0.12 * s_corpo
    ]
    ridge_zs = sorted(v.z for v in delt_vs if (v.x - cx) * s_dir <= 1.08 * sh_half)
    top_raw = _percentil(ridge_zs, 0.98) if ridge_zs else (sh_z + 0.04 * s_corpo)
    top_z = _clamp(top_raw, sh_z + 0.02 * s_corpo, max(sh_z + 0.02 * s_corpo, z_teto_max - folga_eff))
    ys = sorted(v.y for v in delt_vs)
    y_lo = _percentil(ys, 0.02) if ys else (sh_y - 0.045 * s_corpo)
    y_hi = _percentil(ys, 0.98) if ys else (sh_y + 0.045 * s_corpo)
    xs_out = sorted((v.x - cx) * s_dir for v in delt_vs)
    x_out = _percentil(xs_out, 0.95) if xs_out else (sh_half + 0.06 * s_corpo)
    return {
        "s_dir": s_dir, "sh_x": sh_x, "sh_half": sh_half, "top_z": top_z,
        "y_mid": 0.5 * (y_lo + y_hi), "y_depth": max(y_hi - y_lo, 0.055 * s_corpo),
        "x_in": cx + s_dir * (0.78 * sh_half), "x_out": max(x_out, sh_half + 0.02 * s_corpo),
    }


def _espelhar_ombreira_unica(peca_obj, cx: float, neg_sh_x: float, pos_sh_x: float) -> tuple[list[int], list[int]]:
    """Espelha ombreira unica entre lados -X e +X preservando UVs, materiais e normais."""
    bm = bmesh.new()
    try:
        bm.from_mesh(peca_obj.data)
        bm.verts.ensure_lookup_table()
        orig_verts, orig_faces = list(bm.verts), list(bm.faces)
        v_xs = [v.co.x for v in orig_verts]
        c_x = 0.5 * (min(v_xs) + max(v_xs))
        src_is_pos = c_x > (cx + 0.02)
        src_x = pos_sh_x if src_is_pos else neg_sh_x
        mir_x = neg_sh_x if src_is_pos else pos_sh_x
        mapa_mir: dict[int, Any] = {}
        for v in orig_verts:
            dx_v = v.co.x - c_x
            v.co.x = src_x + dx_v
            mapa_mir[v.index] = bm.verts.new(Vector((mir_x - dx_v, v.co.y, v.co.z)))
        bm.verts.ensure_lookup_table()
        uv_lay = bm.loops.layers.uv.active
        for f in orig_faces:
            try:
                nf = bm.faces.new([mapa_mir[v.index] for v in reversed(f.verts)])
                nf.material_index = f.material_index
                if uv_lay is not None:
                    for lp, uv_val in zip(nf.loops, [lp[uv_lay].uv.copy() for lp in reversed(f.loops)]):
                        lp[uv_lay].uv = uv_val
            except ValueError:
                continue
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(peca_obj.data)
    finally:
        bm.free()
    peca_obj.data.update()
    idx_orig = list(range(len(orig_verts)))
    idx_mir = list(range(len(orig_verts), len(peca_obj.data.vertices)))
    return (idx_mir, idx_orig) if src_is_pos else (idx_orig, idx_mir)


def _dividir_grupos_lr_ombreiras(verts, ilhas: Sequence[Sequence[int]]) -> tuple[list[int], list[int]]:
    """Agrupa ilhas em conjuntos coesos de ombreira -X e +X sem fatiar placas inclinadas."""
    c_xs = [sum(float(verts[i].co.x) for i in ilh) / max(len(ilh), 1) for ilh in ilhas]
    mid_x = 0.5 * (min(c_xs) + max(c_xs))
    sig_min = max(12, int(0.03 * len(verts)))
    sig = [(cx_i, ilh) for cx_i, ilh in zip(c_xs, ilhas) if len(ilh) >= sig_min] or list(zip(c_xs, ilhas))
    neg = [i for cx_i, ilh in sig if cx_i < mid_x for i in ilh]
    pos = [i for cx_i, ilh in sig if cx_i >= mid_x for i in ilh]
    if not neg or not pos:
        ord_sig = sorted(sig, key=lambda item: item[0])
        meio = max(1, len(ord_sig) // 2)
        neg = [i for _, ilh in ord_sig[:meio] for i in ilh]
        pos = [i for _, ilh in ord_sig[meio:] for i in ilh]
    c_neg = sum(float(verts[i].co.x) for i in neg) / max(len(neg), 1)
    c_pos = sum(float(verts[i].co.x) for i in pos) / max(len(pos), 1)
    for cx_i, ilh in zip(c_xs, ilhas):
        if len(ilh) < sig_min:
            (neg if abs(cx_i - c_neg) <= abs(cx_i - c_pos) else pos).extend(ilh)
    return neg, pos


def _encaixar_grupo_deltoide(
    verts, idxs: Sequence[int], delt: dict[str, float], *,
    cx: float, folga_eff: float, s_corpo: float, arm_angle_rad: float,
    z_teto_max: float, mid_biceps_z: float,
) -> None:
    """Ajusta inclinacao adaptativa, proporcoes e ancora anatomica no deltoide de um lado."""
    if not idxs:
        return
    s_dir, sh_half = delt["s_dir"], delt["sh_half"]
    xs0, ys0, zs0 = [verts[i].co.x for i in idxs], [verts[i].co.y for i in idxs], [verts[i].co.z for i in idxs]
    icx0, icy0, icz0 = 0.5 * (min(xs0) + max(xs0)), 0.5 * (min(ys0) + max(ys0)), 0.5 * (min(zs0) + max(zs0))
    iz0 = max(max(zs0) - min(zs0), 1e-4)
    bot_pts = [verts[i].co for i in idxs if verts[i].co.z <= min(zs0) + 0.30 * iz0]
    top_pts = [verts[i].co for i in idxs if verts[i].co.z >= min(zs0) + 0.70 * iz0]
    if bot_pts and top_pts:
        x_bot = _percentil(sorted((p.x - icx0) * s_dir for p in bot_pts), 0.5)
        x_top = _percentil(sorted((p.x - icx0) * s_dir for p in top_pts), 0.5)
        dz_t = max(_percentil(sorted(p.z for p in top_pts), 0.5) - _percentil(sorted(p.z for p in bot_pts), 0.5), 1e-4)
        ang_in = math.atan2(x_bot - x_top, dz_t)
    else:
        ang_in = 0.0
    ang_tgt = _clamp(0.75 * arm_angle_rad, math.radians(20.0), math.radians(34.0))
    d_ang = _clamp(ang_tgt - ang_in, -math.radians(10.0), math.radians(16.0))
    if abs(d_ang) > 1e-3:
        piv, rot_m = Vector((icx0, icy0, icz0)), Matrix.Rotation(-s_dir * d_ang, 3, "Y")
        for i in idxs:
            verts[i].co = piv + rot_m @ (verts[i].co - piv)

    xs1, ys1, zs1 = [verts[i].co.x for i in idxs], [verts[i].co.y for i in idxs], [verts[i].co.z for i in idxs]
    ix_span, iy_span, iz_span = max(max(xs1) - min(xs1), 1e-4), max(max(ys1) - min(ys1), 1e-4), max(max(zs1) - min(zs1), 1e-4)
    icx, icy, icz = 0.5 * (min(xs1) + max(xs1)), 0.5 * (min(ys1) + max(ys1)), 0.5 * (min(zs1) + max(zs1))
    target_h_max = max(z_teto_max - (mid_biceps_z + 0.008), 0.10 * s_corpo)
    target_h_min = max(0.09 * s_corpo, 0.55 * target_h_max)
    s_z = (target_h_max / iz_span) if iz_span > target_h_max else (min(1.85, target_h_min / iz_span) if iz_span < target_h_min else 1.0)
    y_req_lo = delt["y_depth"] + 2.0 * folga_eff + 0.012 * s_corpo
    y_req_hi = delt["y_depth"] + 2.0 * folga_eff + 0.028 * s_corpo
    s_y = _clamp(_clamp(s_z, y_req_lo / iy_span, y_req_hi / iy_span), 0.62 * s_z, 1.30 * s_z)
    x_req_hi = (delt["x_out"] - abs(delt["x_in"] - cx)) + folga_eff + 0.055 * s_corpo
    s_x = max(0.78 * s_z, x_req_hi / ix_span) if (ix_span * s_z) > x_req_hi else s_z
    for i in idxs:
        p = verts[i].co
        verts[i].co = Vector((icx + (p.x - icx) * s_x, icy + (p.y - icy) * s_y, icz + (p.z - icz) * s_z))

    xs2, ys2, zs2 = [verts[i].co.x for i in idxs], [verts[i].co.y for i in idxs], [verts[i].co.z for i in idxs]
    icx2, icy2, z_lo2, z_hi2 = 0.5 * (min(xs2) + max(xs2)), 0.5 * (min(ys2) + max(ys2)), min(zs2), max(zs2)
    h2 = max(z_hi2 - z_lo2, 1e-4)
    z_top_tgt = min(z_teto_max - 0.002, delt["top_z"] + folga_eff + 0.014 * s_corpo)
    if z_top_tgt - h2 < mid_biceps_z + 0.005:
        z_top_tgt = min(z_teto_max - 0.002, mid_biceps_z + 0.005 + h2)
    dz, dy = z_top_tgt - z_hi2, delt["y_mid"] - icy2
    upper_xs = [verts[i].co.x for i in idxs if verts[i].co.z >= z_lo2 + 0.55 * h2]
    x_in_cur = (min(upper_xs) if s_dir > 0.0 else max(upper_xs)) if upper_xs else icx2
    dx = delt["x_in"] - x_in_cur
    if ((icx2 + dx) - cx) * s_dir < 0.90 * sh_half:
        dx = (cx + s_dir * 0.90 * sh_half) - icx2
    for i in idxs:
        verts[i].co.x += dx
        verts[i].co.y += dy
        verts[i].co.z += dz


def _encaixar_jugo_unico(
    verts, cx: float, sh_span: float, delt_neg: dict[str, float], delt_pos: dict[str, float],
    *, folga_eff: float, s_corpo: float, z_teto_max: float,
) -> None:
    """Ajusta ombreiras conectadas em jugo unico sobre ambos os deltoides."""
    xs, ys, zs = [v.co.x for v in verts], [v.co.y for v in verts], [v.co.z for v in verts]
    span_x, span_y = max(max(xs) - min(xs), 1e-4), max(max(ys) - min(ys), 1e-4)
    mcx, mcy, z_hi = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys)), max(zs)
    sx_scale = _clamp((sh_span / max(span_x * 0.72, 1e-4)) if span_x < 0.75 * sh_span else 1.0, 0.85, 1.35)
    y_tgt = 0.5 * (delt_neg["y_depth"] + delt_pos["y_depth"]) + 2.0 * folga_eff + 0.025 * s_corpo
    sy_scale = _clamp(y_tgt / span_y, 0.80, 1.25)
    target_y = 0.5 * (delt_neg["y_mid"] + delt_pos["y_mid"])
    target_top = min(z_teto_max - 0.002, max(delt_neg["top_z"], delt_pos["top_z"]) + folga_eff + 0.018 * s_corpo)
    for v in verts:
        v.co.x = cx + (v.co.x - mcx) * sx_scale
        v.co.y = target_y + (v.co.y - mcy) * sy_scale
        v.co.z = target_top + (v.co.z - z_hi)


def _conter_faixa_z_e_revalidar(
    peca_obj, corpo_obj, cx: float, folga_eff: float, z_teto_max: float, z_piso_min: float,
) -> int:
    """Garante teto Z maximo e piso Z acima do meio do biceps com folga lateral BVH."""
    verts = peca_obj.data.vertices
    movidos = limitar_teto_z_ombreiras(peca_obj, corpo_obj, cx, folga_eff, z_teto_max, z_piso_min)
    for idxs in ([v.index for v in verts if v.co.x < cx], [v.index for v in verts if v.co.x >= cx]):
        if not idxs:
            continue
        s_min_z, s_max_z = min(verts[i].co.z for i in idxs), max(verts[i].co.z for i in idxs)
        if s_min_z <= z_piso_min:
            dz_up = (z_piso_min + 0.002) - s_min_z
            if s_max_z + dz_up <= z_teto_max:
                for i in idxs:
                    verts[i].co.z += dz_up
            elif z_teto_max > z_piso_min + 0.01 and s_max_z > s_min_z + 1e-4:
                z_lo_t = z_piso_min + 0.002
                sc_z = (min(s_max_z, z_teto_max) - z_lo_t) / (s_max_z - s_min_z)
                for i in idxs:
                    verts[i].co.z = z_lo_t + (verts[i].co.z - s_min_z) * sc_z
            peca_obj.data.update()
            movidos += len(idxs) + empurrar_lados_rigido_bvh(
                peca_obj, corpo_obj, [idxs], folga_eff, max_iters=6, max_step=0.025, peso_z=0.0, cx=cx, tol_pen_frac=0.0,
            )
    return movidos


def _importar_sobre_glbs(peca_obj, paths: Sequence[str]):
    """Importa GLBs subjacentes (filtrando Icosphere) e retorna objetos + snapshot para limpeza."""
    snap = tuple(set(c) for c in (bpy.data.objects, bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.images))
    objs: list[Any] = []
    seen = set(snap[0])
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        bpy.ops.import_scene.gltf(filepath=str(path))
        novos = [o for o in bpy.data.objects if o not in seen]
        seen.update(novos)
        cands = [o for o in novos if o.type == "MESH" and "Icosphere" not in o.name and o.data.vertices]
        if cands:
            objs.append(max(cands, key=lambda o: len(o.data.vertices)))
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    peca_obj.select_set(True)
    bpy.context.view_layer.objects.active = peca_obj
    return objs, snap


def _limpar_temp_sobre(peca_obj, alvo_comb, snap) -> None:
    me = getattr(alvo_comb, "data", None) if alvo_comb is not None else None
    if alvo_comb is not None and alvo_comb.name in bpy.data.objects:
        bpy.data.objects.remove(alvo_comb, do_unlink=True)
    if me is not None and me.name in bpy.data.meshes:
        bpy.data.meshes.remove(me, do_unlink=True)
    if snap is not None:
        cols = (bpy.data.objects, bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.images)
        for col, keep in zip(cols, snap):
            for item in [x for x in col if x not in keep]:
                col.remove(item, do_unlink=True)
    if peca_obj is not None and peca_obj.name in bpy.data.objects:
        bpy.ops.object.select_all(action="DESELECT")
        peca_obj.select_set(True)
        bpy.context.view_layer.objects.active = peca_obj


def _garantir_colisao_dupla(
    peca_obj, alvo_eff, corpo_obj, folga_alvo: float, folga_corpo: float, layered: bool, *, floor_z: float | None = None,
) -> tuple[int, int, int, float, float]:
    emp, col_tri, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, alvo_eff, folga_alvo, floor_z=floor_z)
    if layered:
        emp_b, col_tri, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_corpo, floor_z=floor_z)
        emp += emp_b
    return emp, col_tri, pen_v, min_sd, dist_final


def _medir_colisao_sobre(peca_obj, sobre_objs: Sequence[Any]) -> tuple[int, float]:
    bvh_p, bm_p = _bvh_tri_mundo(peca_obj, soldar=False)
    mw_p = peca_obj.matrix_world
    col_s, min_d = 0, float("inf")
    try:
        pws = [mw_p @ v.co for v in peca_obj.data.vertices]
        for sobj in sobre_objs:
            if sobj is None or getattr(sobj, "type", None) != "MESH" or not sobj.data.vertices:
                continue
            bvh_s, bm_s = _bvh_tri_mundo(sobj, soldar=False)
            try:
                col_s += len(bvh_p.overlap(bvh_s))
                for pw in pws:
                    _l, _n, _f, dist = bvh_s.find_nearest(pw)
                    if dist is not None and dist < min_d:
                        min_d = float(dist)
            finally:
                bm_s.free()
        return col_s, (0.0 if min_d == float("inf") else min_d)
    finally:
        bm_p.free()


def posicionar_ombreiras_anatomico(
    peca_obj, corpo_obj, rig_obj=None, *,
    folga_m: float = 0.010, sobre_objs: Sequence[Any] | None = None,
    sobre_glbs: Sequence[str] | None = None, folga_sobre_m: float = 0.002,
) -> dict[str, Any]:
    """Posiciona/espelha ombreiras simetricas sobre o acromio e deltoides com zero colisao BVH."""
    _exigir_bpy()
    if peca_obj is None or corpo_obj is None or not peca_obj.data.vertices or not corpo_obj.data.vertices:
        return {"aplicado": False, "motivo": "malha_vazia"}

    _aplicar_identidade_peca(peca_obj)
    info = _limites_corpo_e_rig(corpo_obj, rig_obj=rig_obj)
    c_verts, s_corpo = info["c_verts"], info["s_corpo"]
    cx, sh_z, sh_y, sh_x_l, sh_x_r, elbow_z = info["cx"], info["sh_z"], info["sh_y"], info["sh_x_l"], info["sh_x_r"], info["elbow_z"]
    folga_eff = max(float(folga_m), 0.003)
    sh_span = max(abs(sh_x_r - sh_x_l), 0.25 * s_corpo)
    neck_b = rig_obj.data.bones.get("Neck") if (rig_obj is not None and getattr(rig_obj, "type", None) == "ARMATURE") else None
    neck_head_z = float((rig_obj.matrix_world @ neck_b.head_local).z) if neck_b is not None else (sh_z + 0.04 * s_corpo)
    neck_tail_z = float((rig_obj.matrix_world @ neck_b.tail_local).z) if neck_b is not None else (neck_head_z + 0.11 * s_corpo)
    z_teto_base = min(neck_head_z + 0.095 * s_corpo, neck_head_z + 0.105)
    mid_biceps_z = max(sh_z - 0.14 * s_corpo, 0.5 * (sh_z + elbow_z) + 0.03 * s_corpo)

    imp_objs, snap_sobre, alvo_comb = [], None, None
    try:
        sobre_list = [o for o in (sobre_objs or ()) if o is not None and getattr(o, "type", None) == "MESH" and o.data.vertices]
        if sobre_glbs:
            imp_objs, snap_sobre = _importar_sobre_glbs(peca_obj, sobre_glbs)
            sobre_list.extend(imp_objs)

        layered = bool(sobre_list)
        folga_sobre_eff = max(float(folga_sobre_m), 0.0018)
        folga_alvo = folga_sobre_eff if layered else folga_eff
        l_is_neg = sh_x_l < cx
        neg_sh_x, pos_sh_x = (sh_x_l, sh_x_r) if l_is_neg else (sh_x_r, sh_x_l)
        sh_half = max(abs(neg_sh_x - cx), abs(pos_sh_x - cx), 0.12 * s_corpo)
        if layered:
            alvo_comb = construir_alvo_sobre_externo(corpo_obj, sobre_list)
            strap_out, strap_top_z = medir_sobre_ombro(sobre_list, cx, sh_z, sh_half, neck_tail_z, s_corpo)
            z_teto_max = min(neck_tail_z + 0.016 * s_corpo, max(min(neck_head_z + 0.103 * s_corpo, neck_head_z + 0.104), strap_top_z + 0.032 * s_corpo))
            abs_x_in = max(0.65 * sh_half, strap_out - 0.018 * s_corpo)
            med_x_frac = max(0.65, (abs_x_in - 0.008 * s_corpo) / max(sh_half, 1e-4))
        else:
            z_teto_max, med_x_frac, abs_x_in = z_teto_base, 0.795, 0.78 * sh_half
        alvo_eff = alvo_comb if alvo_comb is not None else corpo_obj

        delt_neg = _medir_deltoide_lado(c_verts, cx, neg_sh_x, sh_y, sh_z, z_teto_max, neck_tail_z, mid_biceps_z, s_corpo, folga_eff)
        delt_pos = _medir_deltoide_lado(c_verts, cx, pos_sh_x, sh_y, sh_z, z_teto_max, neck_tail_z, mid_biceps_z, s_corpo, folga_eff)
        if layered:
            for d in (delt_neg, delt_pos):
                d["x_in"] = cx + d["s_dir"] * abs_x_in
                d["top_z"] = max(d["top_z"], strap_top_z + 0.012 * s_corpo)
        ang_neg, ang_pos = _arm_angle_rad(rig_obj, l_is_neg), _arm_angle_rad(rig_obj, not l_is_neg)

        ilhas, p_verts = _ilha_indices_bmesh(peca_obj), peca_obj.data.vertices
        xs_all = [v.co.x for v in p_verts]
        span_x, mid_x = max(xs_all) - min(xs_all), 0.5 * (min(xs_all) + max(xs_all))
        if len(ilhas) == 1 and span_x >= 0.55 * sh_span:
            if (sum(1 for x in xs_all if abs(x - mid_x) < 0.12 * span_x) / float(len(xs_all))) < 0.04:
                separar_ponte_e_sombra_lr(peca_obj, cortar_sombra_chao=False)
                ilhas, p_verts = _ilha_indices_bmesh(peca_obj), peca_obj.data.vertices
                xs_all = [v.co.x for v in p_verts]
                span_x = max(xs_all) - min(xs_all)

        espelhado, lr_idxs = False, None
        if len(ilhas) == 1 and span_x < 0.55 * sh_span:
            espelhado = True
            lr_idxs = _espelhar_ombreira_unica(peca_obj, cx, neg_sh_x, pos_sh_x)
            p_verts = peca_obj.data.vertices
        elif len(ilhas) >= 2:
            lr_idxs = _dividir_grupos_lr_ombreiras(p_verts, ilhas)
        else:
            _encaixar_jugo_unico(p_verts, cx, sh_span, delt_neg, delt_pos, folga_eff=folga_eff, s_corpo=s_corpo, z_teto_max=z_teto_max)
        if lr_idxs is not None:
            for idxs, delt, ang in ((lr_idxs[0], delt_neg, ang_neg), (lr_idxs[1], delt_pos, ang_pos)):
                _encaixar_grupo_deltoide(p_verts, idxs, delt, cx=cx, folga_eff=folga_eff, s_corpo=s_corpo, arm_angle_rad=ang, z_teto_max=z_teto_max, mid_biceps_z=mid_biceps_z)
                if layered:
                    ys_l, zs_l = [p_verts[i].co.y for i in idxs], [p_verts[i].co.z for i in idxs]
                    piv = Vector((delt["x_in"], 0.5 * (min(ys_l) + max(ys_l)), max(zs_l)))
                    for i in idxs:
                        p = p_verts[i].co
                        p_verts[i].co = Vector((piv.x + (p.x - piv.x) * 1.12, piv.y + (p.y - piv.y) * 1.12, piv.z + (p.z - piv.z) * 1.04))
        peca_obj.data.update()

        z_piso_min, empurrados = mid_biceps_z + 0.005, 0
        if lr_idxs is not None:
            bvh_a, bm_a = _bvh_tri_mundo(alvo_eff, soldar=not layered)
            try:
                ok_par = assentar_par_deltoide_bvh(
                    p_verts, lr_idxs[0], lr_idxs[1], bvh_a, sh_half,
                    cx=cx, folga_tol=folga_alvo - 0.0002, s_corpo=s_corpo, z_teto_max=z_teto_max, z_piso_min=z_piso_min,
                    med_x_lim=(0.65 if layered else 0.74) * sh_half, abs_x_in_tgt=abs_x_in, w_med=(3.5 if layered else 0.0),
                    degs=((-10, -6, 0, 4, 8, 12, 16, 20, 24) if layered else (-6, 0, 4, 8, 12, 16, 20, 24)),
                    dz_range=(range(-20, 46, 5) if layered else range(-35, 21, 5)),
                    dx_in_range=(range(-45, 31, 5) if layered else range(-15, 41, 5)),
                )
                if ok_par:
                    ok_neg = ok_pos = True
                elif layered:
                    empurrados += empurrar_par_ombreiras_simetrico_bvh(
                        p_verts, lr_idxs[0], lr_idxs[1], bvh_a,
                        cx=cx, folga_eff=folga_alvo, s_corpo=s_corpo, z_teto_max=z_teto_max, z_piso_min=z_piso_min,
                    )
                    ok_neg = ok_pos = True
                else:
                    fb_kw = dict(cx=cx, folga_tol=folga_eff - 0.0002, s_corpo=s_corpo, z_teto_max=z_teto_max, z_piso_min=z_piso_min, med_x_lim=0.74 * sh_half, abs_x_in_tgt=abs_x_in, w_med=0.0, degs=(-6, 0, 4, 8, 12, 16, 20, 24), dz_range=range(-35, 21, 5), dx_in_range=range(-15, 41, 5))
                    ok_neg = assentar_par_deltoide_bvh(p_verts, (), (), bvh_a, delt_neg["sh_half"], grupos=((-1.0, lr_idxs[0]),), **fb_kw)
                    ok_pos = assentar_par_deltoide_bvh(p_verts, (), (), bvh_a, delt_pos["sh_half"], grupos=((1.0, lr_idxs[1]),), **fb_kw)
            finally:
                bm_a.free()
            peca_obj.data.update()
            push_lados = [grp for grp, ok in ((lr_idxs[0], ok_neg), (lr_idxs[1], ok_pos)) if not ok]
        else:
            push_lados = [[v.index for v in peca_obj.data.vertices if v.co.x < cx], [v.index for v in peca_obj.data.vertices if v.co.x >= cx]]

        if push_lados:
            empurrados += _conter_faixa_z_e_revalidar(peca_obj, alvo_eff, cx, folga_alvo, z_teto_max, z_piso_min)
            empurrados += empurrar_lados_rigido_bvh(peca_obj, alvo_eff, push_lados, folga_alvo, peso_z=0.25, cx=cx)
        empurrados += resolver_colisoes_malha_bvh(peca_obj, alvo_eff, folga_alvo, max_step=(0.008 if layered else 0.012))
        zs_pre = [v.co.z for v in peca_obj.data.vertices]
        if max(zs_pre) > z_teto_max or min(zs_pre) <= mid_biceps_z + 0.002:
            empurrados += _conter_faixa_z_e_revalidar(peca_obj, alvo_eff, cx, folga_alvo, z_teto_max, z_piso_min)
        nao_manifold = _limpar_topologia_smart_fit(peca_obj)
        emp1, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered)
        empurrados += emp1
        if lr_idxs is not None and col_tri == 0 and pen_v == 0:
            mv_conf = conformar_ombreira_deltoide_bvh(
                peca_obj, alvo_eff, rig_obj, cx=cx, sh_half_neg=delt_neg["sh_half"], sh_half_pos=delt_pos["sh_half"],
                sh_y=sh_y, sh_z=sh_z, elbow_z=elbow_z, sh_x_l=sh_x_l, s_corpo=s_corpo, folga_eff=folga_alvo,
                z_teto_max=z_teto_max, z_piso_min=z_piso_min, passes=(2 if layered else 3), med_x_frac=med_x_frac,
                a_x_frac=(0.65 if layered else 0.78), sigma_ang=(0.45 if layered else 0.38),
                sigma_t_base=(0.045 if layered else 0.038), max_shift_base=(0.028 if layered else 0.048),
                r_clamp_frac=(0.28 if layered else 0.42), max_step_push=(0.008 if layered else 0.012), soldar_alvo=not layered,
            )
            if mv_conf > 0:
                emp_c, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered)
                empurrados += mv_conf + emp_c
        if col_tri == 0 and pen_v == 0 and (mv := desencruzar_casca_dupla(peca_obj, corpo_obj)) > 0:
            emp2, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered)
            empurrados += mv + emp2
        for _ in range(2):
            zs_f = [v.co.z for v in peca_obj.data.vertices]
            if max(zs_f) <= z_teto_max and min(zs_f) > mid_biceps_z + 0.002:
                break
            empurrados += _conter_faixa_z_e_revalidar(peca_obj, alvo_eff, cx, folga_alvo, z_teto_max - 0.002, z_piso_min)
            emp3, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered)
            empurrados += emp3
        col_s, dist_s = _medir_colisao_sobre(peca_obj, sobre_list) if layered else (0, 0.0)
        if layered and col_s > 0:
            empurrados += _garantir_zero_colisao_bvh(peca_obj, alvo_eff, folga_alvo)[0]
            col_s, dist_s = _medir_colisao_sobre(peca_obj, sobre_list)
        col_tri, pen_v, min_sd, dist_final = medir_colisoes_corpo_bvh(peca_obj, corpo_obj)
        out: dict[str, Any] = {
            "aplicado": True, "metodo": "ombreiras_deltoide_outside_surface", "espelhado": espelhado,
            "folga_m": float(folga_eff), "empurrados": int(empurrados), "nao_manifold": int(nao_manifold),
            "distancia_min_m": round(float(dist_final), 6), "signed_dist_min_m": round(float(min_sd), 6),
            "colisoes_tri": int(col_tri), "penetracoes_verts": int(pen_v),
        }
        neg_v, pos_v = [v.co for v in peca_obj.data.vertices if v.co.x < cx], [v.co for v in peca_obj.data.vertices if v.co.x >= cx]
        if neg_v and pos_v:
            nx_c, ny_c = 0.5 * (min(p.x for p in neg_v) + max(p.x for p in neg_v)), 0.5 * (min(p.y for p in neg_v) + max(p.y for p in neg_v))
            px_c, py_c = 0.5 * (min(p.x for p in pos_v) + max(p.x for p in pos_v)), 0.5 * (min(p.y for p in pos_v) + max(p.y for p in pos_v))
            out.update({"lr_asym_x_m": round(abs((px_c - cx) - (cx - nx_c)), 6), "lr_asym_y_m": round(abs(py_c - ny_c), 6)})
        if layered:
            out.update({"colisoes_sobre_tri": int(col_s), "distancia_min_sobre_m": round(float(dist_s), 6)})
        _normalizar_densidade_uv_armadura(peca_obj)
        return out
    finally:
        _limpar_temp_sobre(peca_obj, alvo_comb, snap_sobre)
