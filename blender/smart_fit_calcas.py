"""Posicionamento anatomico de calcas com alinhamento por faixas, contorno sob peitoral e preservacao UV."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_armadura import (
        _bone_world_pos, _clamp, _finalizar_armadura, _garantir_zero_colisao_bvh,
        _get_bone, _limites_banda_xy, _medir_peca_pctl, _normalizar_densidade_uv_armadura, _preparar_armadura, _suavizar_curva,
    )
    from .smart_fit_casca import desencruzar_casca_dupla
    from .smart_fit_contato import bmesh, bpy
    from .smart_fit_ombreiras import _importar_sobre_glbs, _limpar_temp_sobre, _medir_colisao_sobre
    from .smart_fit_pares import (
        _bvh_tri_mundo, compactar_aba_tornozelo_calcas, medir_colisoes_corpo_bvh, resolver_colisoes_malha_bvh,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_armadura import (  # type: ignore[import-not-found]
        _bone_world_pos, _clamp, _finalizar_armadura, _garantir_zero_colisao_bvh,
        _get_bone, _limites_banda_xy, _medir_peca_pctl, _normalizar_densidade_uv_armadura, _preparar_armadura, _suavizar_curva,
    )
    from smart_fit_casca import desencruzar_casca_dupla  # type: ignore[import-not-found]
    from smart_fit_contato import bmesh, bpy  # type: ignore[import-not-found]
    from smart_fit_ombreiras import _importar_sobre_glbs, _limpar_temp_sobre, _medir_colisao_sobre  # type: ignore[import-not-found]
    from smart_fit_pares import (  # type: ignore[import-not-found]
        _bvh_tri_mundo, compactar_aba_tornozelo_calcas, medir_colisoes_corpo_bvh, resolver_colisoes_malha_bvh,
    )

__all__ = ["posicionar_calcas_anatomico"]


def _sstep(t: float) -> float:
    x = _clamp(t, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _lerp_curva(curva: Sequence[float], pos: float) -> float:
    i0 = int(_clamp(pos, 0.0, float(max(len(curva) - 1, 0)) - 1e-4))
    i1 = min(i0 + 1, len(curva) - 1)
    return float(curva[i0]) + (float(curva[i1]) - float(curva[i0])) * _clamp(pos - i0, 0.0, 1.0)


def _sample_circ(bins: Sequence[float], ang: float) -> float:
    n = len(bins)
    pos = ((ang + math.pi) / (2.0 * math.pi)) * n - 0.5
    i0 = int(math.floor(pos)) % n
    return float(bins[i0]) + (float(bins[(i0 + 1) % n]) - float(bins[i0])) * (pos - math.floor(pos))


def _azimute_bin(x: float, y: float, cx: float, cy: float, n_bins: int) -> tuple[int, float]:
    ang = math.atan2(y - cy, x - cx)
    return int(((ang + math.pi) / (2.0 * math.pi)) * n_bins) % n_bins, ang


def _curvas_bandas_xy(
    pts_b: Sequence[Any], pts_p: Sequence[Any], z0: float, z1: float, nb: int,
    qlo_b: float, qhi_b: float, qlo_p: float, qhi_p: float,
) -> tuple[tuple[list[float], ...], tuple[list[float], ...]]:
    b_all = _limites_banda_xy(pts_b, qlo_b, qhi_b)
    p_all = _limites_banda_xy(pts_p, qlo_p, qhi_p)
    b_raw, p_raw = [], []
    span = max(z1 - z0, 1e-4)
    for i in range(nb):
        bz0, bz1 = z0 + i * span / nb, z0 + (i + 1) * span / nb
        bp = [p for p in pts_b if bz0 <= p.z <= bz1]
        pp = [p for p in pts_p if bz0 <= p.z <= bz1]
        b_raw.append(_limites_banda_xy(bp, qlo_b, qhi_b) if len(bp) >= 4 else b_all)
        p_raw.append(_limites_banda_xy(pp, qlo_p, qhi_p) if len(pp) >= 4 else p_all)
    return tuple(_suavizar_curva([b[k] for b in b_raw]) for k in range(4)), tuple(_suavizar_curva([p[k] for p in p_raw]) for k in range(4))


def _mapear_xy_banda(
    vx: float, vy: float, pad: float, bx0: float, bx1: float, by0: float, by1: float,
    px0: float, px1: float, py0: float, py1: float,
) -> tuple[float, float]:
    bcx, bcy = 0.5 * (bx0 + bx1), 0.5 * (by0 + by1)
    pcx, pcy = 0.5 * (px0 + px1), 0.5 * (py0 + py1)
    sx = _clamp((max(bx1 - bx0, 0.04) + pad) / max(px1 - px0, 0.04), 0.65, 1.75)
    sy = _clamp((max(by1 - by0, 0.04) + pad) / max(py1 - py0, 0.04), 0.65, 1.75)
    sy_f = _clamp(((by1 - bcy) + 0.5 * pad) / max(py1 - pcy, 0.02), 0.80 * sy, 1.25 * sy)
    sy_b = _clamp(((bcy - by0) + 0.5 * pad) / max(pcy - py0, 0.02), 0.80 * sy, 1.25 * sy)
    return bcx + (vx - pcx) * sx, bcy + (vy - pcy) * (sy_f if vy >= pcy else sy_b)


def _avaliar_curva(curves: tuple[list[float], ...], pos: float) -> tuple[float, float, float, float]:
    return _lerp_curva(curves[0], pos), _lerp_curva(curves[1], pos), _lerp_curva(curves[2], pos), _lerp_curva(curves[3], pos)


def _hem_peitoral_bins(sob_list: Sequence[Any], wcx: float, wcy: float, n_ang: int = 36) -> list[float]:
    bins: list[float | None] = [None] * n_ang
    for obj in sob_list:
        mw = obj.matrix_world
        pts = [mw @ v.co for v in obj.data.vertices]
        edges = getattr(obj.data, "edges", ())
        for e in edges:
            p0, p1 = pts[e.vertices[0]], pts[e.vertices[1]]
            for t in (0.0, 0.25, 0.5, 0.75):
                pw = p0.lerp(p1, t)
                bi, _ang = _azimute_bin(float(pw.x), float(pw.y), wcx, wcy, n_ang)
                if bins[bi] is None or float(pw.z) < bins[bi]:
                    bins[bi] = float(pw.z)
        if not edges:
            for pw in pts:
                bi, _ang = _azimute_bin(float(pw.x), float(pw.y), wcx, wcy, n_ang)
                if bins[bi] is None or float(pw.z) < bins[bi]:
                    bins[bi] = float(pw.z)
    valid = sorted(z for z in bins if z is not None)
    med = valid[len(valid) // 2] if valid else 1.0
    raw = [float(z) if z is not None else med for z in bins]
    no_spike = [min(raw[i], max(raw[(i - 1) % n_ang], raw[(i + 1) % n_ang]) + 0.012) for i in range(n_ang)]
    return [min(no_spike[i], 0.20 * no_spike[(i - 1) % n_ang] + 0.60 * no_spike[i] + 0.20 * no_spike[(i + 1) % n_ang]) for i in range(n_ang)]


def _contornar_cintura_sob(
    peca_obj, hem_bins: Sequence[float], target_crotch_z: float, spine_t: float,
    wcx: float, wcy: float, z_top_nom: float, s_corpo: float, margin: float,
) -> None:
    p_verts, n_ang = peca_obj.data.vertices, len(hem_bins)
    init_top: list[float | None] = [None] * n_ang
    for v in p_verts:
        if float(v.co.z) > target_crotch_z:
            bi, _ang = _azimute_bin(float(v.co.x), float(v.co.y), wcx, wcy, n_ang)
            if init_top[bi] is None or float(v.co.z) > init_top[bi]:
                init_top[bi] = float(v.co.z)
    raw_t = [float(z) if z is not None else z_top_nom for z in init_top]
    sm_t = [0.25 * raw_t[(i - 1) % n_ang] + 0.50 * raw_t[i] + 0.25 * raw_t[(i + 1) % n_ang] for i in range(n_ang)]
    for v in p_verts:
        if (vz := float(v.co.z)) <= target_crotch_z:
            continue
        _bi, ang = _azimute_bin(float(v.co.x), float(v.co.y), wcx, wcy, n_ang)
        z_hem = _clamp(_sample_circ(hem_bins, ang) - margin, target_crotch_z + 0.08 * s_corpo, max(target_crotch_z + 0.08 * s_corpo, spine_t - 0.01 * s_corpo))
        z_cur = max(_sample_circ(sm_t, ang), target_crotch_z + 0.06 * s_corpo)
        t = _clamp((vz - target_crotch_z) / max(z_cur - target_crotch_z, 1e-4), 0.0, 1.0)
        v.co.z = target_crotch_z + t * (z_hem - target_crotch_z)
    peca_obj.data.update()


def _bvh_combinado_sob(sob_list: Sequence[Any]):
    bm = bmesh.new()
    for obj in sob_list:
        if obj is None or getattr(obj, "type", None) != "MESH" or not obj.data.vertices:
            continue
        tmp = bmesh.new()
        try:
            tmp.from_mesh(obj.data)
            tmp.transform(obj.matrix_world)
            vmap = {v.index: bm.verts.new(v.co) for v in tmp.verts}
            for f in tmp.faces:
                try:
                    bm.faces.new([vmap[v.index] for v in f.verts])
                except ValueError:
                    continue
        finally:
            tmp.free()
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.faces.ensure_lookup_table()
    from mathutils.bvhtree import BVHTree  # type: ignore[import-not-found]
    return BVHTree.FromBMesh(bm), bm


def _aparar_excesso_cintura_sob(
    peca_obj, corpo_obj, sob_list: Sequence[Any], hem_bins: Sequence[float],
    target_crotch_z: float, wcx: float, wcy: float, s_corpo: float, folga_eff: float,
    c_min_z: float, margin_base: float,
) -> int:
    bvh_sob, bm_sob = _bvh_combinado_sob(sob_list)
    n_ang, movidos = len(hem_bins), 0
    try:
        sob_tri_min_z = [min(float(v.co.z) for v in f.verts) for f in bm_sob.faces]
        for step in (0.0, 0.001, 0.0025, 0.004, 0.006, 0.008):
            margin_k = margin_base + step
            bvh_p, bm_p = _bvh_tri_mundo(peca_obj, soldar=False)
            try:
                ov_pairs = bvh_p.overlap(bvh_sob)
                if not ov_pairs:
                    break
                bm_p.faces.ensure_lookup_table()
                v_limit: dict[int, float] = {}
                for fp_i, fs_i in ov_pairs:
                    if fp_i < len(bm_p.faces) and fs_i < len(sob_tri_min_z):
                        lim = sob_tri_min_z[fs_i] - margin_k
                        for v in bm_p.faces[fp_i].verts:
                            if v.index not in v_limit or lim < v_limit[v.index]:
                                v_limit[v.index] = lim
            finally:
                bm_p.free()
            ex_bins, span_bins = [0.0] * n_ang, [0.10 * s_corpo] * n_ang
            p_verts = peca_obj.data.vertices
            for v in p_verts:
                if (vz := float(v.co.z)) <= target_crotch_z:
                    continue
                bi, ang = _azimute_bin(float(v.co.x), float(v.co.y), wcx, wcy, n_ang)
                z_lim = _sample_circ(hem_bins, ang) - margin_k
                if v.index in v_limit and v_limit[v.index] < z_lim:
                    z_lim = v_limit[v.index]
                if vz > z_lim and (vz - z_lim) > ex_bins[bi]:
                    ex_bins[bi], span_bins[bi] = vz - z_lim, max(vz - target_crotch_z, 0.06 * s_corpo)
            if max(ex_bins) <= 1e-5:
                break
            sc_raw = [_clamp((span_bins[i] - ex_bins[i]) / span_bins[i], 0.35, 1.0) for i in range(n_ang)]
            sc_sm = [min(sc_raw[i], 0.20 * sc_raw[(i - 1) % n_ang] + 0.60 * sc_raw[i] + 0.20 * sc_raw[(i + 1) % n_ang]) for i in range(n_ang)]
            for v in p_verts:
                if (vz := float(v.co.z)) <= target_crotch_z:
                    continue
                _bi, ang = _azimute_bin(float(v.co.x), float(v.co.y), wcx, wcy, n_ang)
                if (sc := _sample_circ(sc_sm, ang)) < 0.9999:
                    v.co.z = target_crotch_z + (vz - target_crotch_z) * sc
            peca_obj.data.update()
            col_t, pen_v, min_sd, _ = medir_colisoes_corpo_bvh(peca_obj, corpo_obj, floor_z=c_min_z)
            if col_t > 0 or pen_v > 0 or min_sd < folga_eff - 0.00005:
                movidos += resolver_colisoes_malha_bvh(peca_obj, corpo_obj, folga_eff, max_step=0.020, floor_z=c_min_z)
    finally:
        bm_sob.free()
    return movidos


def _importar_sob_seguro(peca_obj, sob_glbs: Sequence[str]):
    arms_prev = {o for o in bpy.data.objects if o.type == "ARMATURE"}
    objs, snap = _importar_sobre_glbs(peca_obj, sob_glbs)
    rest_changed = False
    for o in bpy.data.objects:
        if o.type == "ARMATURE" and o not in arms_prev and getattr(o.data, "pose_position", None) != "REST":
            o.data.pose_position = "REST"
            rest_changed = True
    if rest_changed:
        bpy.context.view_layer.update()
    return objs, snap


def posicionar_calcas_anatomico(
    peca_obj, corpo_obj, rig_obj=None, *,
    folga_m: float = 0.009, sob_objs: Sequence[Any] | None = None,
    sob_glbs: Sequence[str] | None = None, folga_sob_m: float = 0.0025,
) -> dict[str, Any]:
    """Ajusta calcas por faixas (tornozelo->joelho->cavalo->cintura) preservando UVs e zero colisao."""
    if (prep := _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m)) is None:
        return {"aplicado": False, "motivo": "malha_vazia"}
    info, sign_l, folga_eff = prep
    c_verts, s_corpo, c_min_z, cx, hip_z = info["c_verts"], info["s_corpo"], info["c_min_z"], info["cx"], info["hip_z"]
    foot_zs = [float(_bone_world_pos(rig_obj, b).z) for bn in ("Foot.L", "Foot.R", "LeftFoot", "RightFoot") if (b := _get_bone(rig_obj, bn)) is not None]
    knee_zs = [float(_bone_world_pos(rig_obj, b).z) for bn in ("LowerLeg.L", "LowerLeg.R", "LeftLowerLeg", "RightLowerLeg") if (b := _get_bone(rig_obj, bn)) is not None]
    foot_z = (sum(foot_zs) / len(foot_zs)) if foot_zs else (c_min_z + 0.05 * s_corpo)
    knee_z = (sum(knee_zs) / len(knee_zs)) if knee_zs else (foot_z + 0.28 * s_corpo)
    spine_b = _get_bone(rig_obj, "Spine", "LowerTorso")
    spine_z = float(_bone_world_pos(rig_obj, spine_b).z) if spine_b is not None else (hip_z + 0.05 * s_corpo)
    spine_t = float(_bone_world_pos(rig_obj, spine_b, tail=True).z) if spine_b is not None else (spine_z + 0.20 * s_corpo)
    z_bot = max(c_min_z + 0.020 * s_corpo, foot_z + 0.015 * s_corpo)
    mid_b = [v.z for v in c_verts if abs(v.x - cx) < 0.02 * s_corpo and v.z > knee_z + 0.05 * s_corpo]
    body_crotch_z = min(mid_b) if mid_b else (hip_z - 0.02 * s_corpo)
    target_crotch_z = body_crotch_z - 0.012 * s_corpo
    z_top_nom = _clamp(max(hip_z + 0.14 * s_corpo, spine_z + 0.55 * (spine_t - spine_z)), hip_z + 0.08 * s_corpo, max(hip_z + 0.08 * s_corpo, spine_t - 0.03 * s_corpo))

    p_verts = peca_obj.data.vertices
    pw, _pd, ph, p_cx, _p_cy, pz0, pz1 = _medir_peca_pctl(p_verts, 0.02, 0.98)
    mid_p = [float(v.co.z) for v in p_verts if abs(float(v.co.x) - p_cx) < 0.03 * pw and float(v.co.z) > pz0 + 0.30 * ph]
    p_crotch_z = min(mid_p) if mid_p else None
    piecewise = (
        p_crotch_z is not None and 0.35 <= (p_crotch_z - pz0) / max(ph, 1e-4) <= 0.85
        and (z_bot + 0.25 * (z_top_nom - z_bot)) < target_crotch_z < (z_top_nom - 0.10 * (z_top_nom - z_bot))
    )
    if not piecewise:
        target_crotch_z = hip_z - 0.05 * s_corpo
    for v in p_verts:
        vz = float(v.co.z)
        if piecewise and p_crotch_z is not None:
            t = _clamp((vz - pz0) / max(p_crotch_z - pz0, 1e-4), 0.0, 1.0) if vz <= p_crotch_z else _clamp((vz - p_crotch_z) / max(pz1 - p_crotch_z, 1e-4), 0.0, 1.0)
            v.co.z = (z_bot + t * (target_crotch_z - z_bot)) if vz <= p_crotch_z else (target_crotch_z + t * (z_top_nom - target_crotch_z))
        else:
            v.co.z = z_bot + _clamp((vz - pz0) / max(pz1 - pz0, 1e-4), 0.0, 1.0) * (z_top_nom - z_bot)
    peca_obj.data.update()

    leg_bone_xs = [abs(float(_bone_world_pos(rig_obj, b, tail=t).x) - cx) for bn in ("UpperLeg.L", "UpperLeg.R", "Foot.L", "Foot.R", "LeftUpperLeg", "RightUpperLeg", "LeftFoot", "RightFoot") if (b := _get_bone(rig_obj, bn)) is not None for t in (False, True)]
    leg_x_lim = max(0.30 * s_corpo, (max(leg_bone_xs) + 0.16 * s_corpo) if leg_bone_xs else 0.0)
    body_all = [v for v in c_verts if (z_bot - 0.02 * s_corpo) <= v.z <= (z_top_nom + 0.05 * s_corpo) and abs(v.x - cx) <= leg_x_lim] or c_verts
    qlo_b, qhi_b, qlo_p, qhi_p = (0.01, 0.99, 0.045, 0.955) if len(p_verts) >= 400 else (0.02, 0.98, 0.02, 0.98)
    nb_p, nb_l = 6, 8
    pz_p0, pz_p1 = target_crotch_z, max(z_top_nom, target_crotch_z + 0.10 * s_corpo)
    bp_all = [v for v in body_all if v.z >= pz_p0] or body_all
    pp_all = [v.co for v in p_verts if float(v.co.z) >= pz_p0] or [v.co for v in p_verts]
    bp_c, pp_c = _curvas_bandas_xy(bp_all, pp_all, pz_p0, pz_p1, nb_p, qlo_b, qhi_b, qlo_p, qhi_p)
    leg_c = {}
    for side, s_dir in (("L", sign_l), ("R", -sign_l)):
        bs = [v for v in body_all if v.z <= target_crotch_z and (v.x - cx) * s_dir > 0.005] or [v for v in body_all if v.z <= target_crotch_z] or body_all
        ps = [v.co for v in p_verts if float(v.co.z) <= target_crotch_z and (float(v.co.x) - p_cx) * s_dir > 0.005] or [v.co for v in p_verts if float(v.co.z) <= target_crotch_z] or pp_all
        leg_c[side] = _curvas_bandas_xy(bs, ps, z_bot, max(target_crotch_z, z_bot + 0.10 * s_corpo), nb_l, qlo_b, qhi_b, qlo_p, qhi_p)

    pad = 2.0 * folga_eff + 0.014 * s_corpo
    for v in p_verts:
        vx, vy, vz = float(v.co.x), float(v.co.y), float(v.co.z)
        pos_p = _clamp((vz - pz_p0) / max(pz_p1 - pz_p0, 1e-4), 0.0, 1.0) * (nb_p - 1)
        px_u, py_u = _mapear_xy_banda(vx, vy, pad, *_avaliar_curva(bp_c, pos_p), *_avaliar_curva(pp_c, pos_p))
        w_leg = _sstep((target_crotch_z + 0.03 * s_corpo - vz) / max(0.07 * s_corpo, 1e-4)) * _sstep(abs(vx - p_cx) / max(0.025 * s_corpo, 1e-4))
        if w_leg > 1e-5:
            (lb_c, lp_c) = leg_c["L" if (vx - p_cx) * sign_l >= 0.0 else "R"]
            pos_l = _clamp((vz - z_bot) / max(target_crotch_z - z_bot, 1e-4), 0.0, 1.0) * (nb_l - 1)
            lx_u, ly_u = _mapear_xy_banda(vx, vy, pad, *_avaliar_curva(lb_c, pos_l), *_avaliar_curva(lp_c, pos_l))
            v.co.x, v.co.y = px_u + w_leg * (lx_u - px_u), py_u + w_leg * (ly_u - py_u)
        else:
            v.co.x, v.co.y = px_u, py_u
    peca_obj.data.update()
    compactar_aba_tornozelo_calcas(peca_obj, c_verts, foot_z, knee_z, folga_eff, s_corpo)

    snap_sob = None
    try:
        sob_list = [o for o in (sob_objs or ()) if o is not None and getattr(o, "type", None) == "MESH" and o.data.vertices]
        if sob_glbs:
            imp_objs, snap_sob = _importar_sob_seguro(peca_obj, sob_glbs)
            sob_list.extend(imp_objs)
        wcx = 0.5 * (bp_c[0][-1] + bp_c[1][-1])
        wcy = 0.5 * (bp_c[2][-1] + bp_c[3][-1])
        margin = max(float(folga_sob_m), 0.002)
        hem_bins = _hem_peitoral_bins(sob_list, wcx, wcy) if sob_list else []
        if sob_list:
            _contornar_cintura_sob(peca_obj, hem_bins, target_crotch_z, spine_t, wcx, wcy, z_top_nom, s_corpo, margin)

        sx_med = (max(bp_c[1][-1] - bp_c[0][-1], 0.04) + pad) / max(pp_c[1][-1] - pp_c[0][-1], 0.04)
        sy_med = (max(bp_c[3][-1] - bp_c[2][-1], 0.04) + pad) / max(pp_c[3][-1] - pp_c[2][-1], 0.04)
        res = _finalizar_armadura(
            peca_obj, corpo_obj, folga_eff, "calcas_anatomico", floor_z=c_min_z, desencruzar=False,
            escala=[round(sx_med, 4), round(sy_med, 4), round((z_top_nom - z_bot) / max(ph, 1e-4), 4)],
        )
        col_t, pen_v, min_sd, dist_final = int(res["colisoes_tri"]), int(res["penetracoes_verts"]), float(res["signed_dist_min_m"]), float(res["distancia_min_m"])
        if col_t == 0 and pen_v == 0 and (mv_dc := desencruzar_casca_dupla(peca_obj, corpo_obj, max_step=0.005, iters=2, floor_z=c_min_z)) > 0:
            emp_dc, col_t, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff, floor_z=c_min_z)
            res["empurrados"] = int(res["empurrados"]) + int(mv_dc) + int(emp_dc)
        if col_t == 0 and pen_v == 0 and min_sd < folga_eff - 0.00005:
            emp_b = resolver_colisoes_malha_bvh(peca_obj, corpo_obj, folga_eff, max_step=0.022, floor_z=c_min_z)
            col_t, pen_v, min_sd, dist_final = medir_colisoes_corpo_bvh(peca_obj, corpo_obj, floor_z=c_min_z)
            res["empurrados"] = int(res["empurrados"]) + int(emp_b)
        if sob_list:
            mv_sob = _aparar_excesso_cintura_sob(peca_obj, corpo_obj, sob_list, hem_bins, target_crotch_z, wcx, wcy, s_corpo, folga_eff, c_min_z, margin)
            if mv_sob > 0 or col_t == 0:
                emp_s, col_t, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff, floor_z=c_min_z)
                res["empurrados"] = int(res["empurrados"]) + int(mv_sob) + int(emp_s)
            col_s, dist_s = _medir_colisao_sobre(peca_obj, sob_list)
            res["colisoes_sob_tri"] = int(col_s)
            res["distancia_min_sob_m"] = round(float(dist_s), 6)
        res.update({
            "colisoes_tri": int(col_t), "penetracoes_verts": int(pen_v),
            "signed_dist_min_m": round(float(min_sd), 6), "distancia_min_m": round(float(dist_final), 6),
        })
        _normalizar_densidade_uv_armadura(peca_obj)
        return res
    finally:
        _limpar_temp_sobre(peca_obj, None, snap_sob)
