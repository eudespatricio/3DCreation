"""Posicionamento anatomico 5-dedos, push BVH suave e anti-pico para luvas (camada L1/L2)."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_luvas_refino import _ajustar_folga_luvas
    from .smart_fit_armadura import _bone_world_pos, _clamp, _dividir_ilhas_lr, _finalizar_armadura, _get_bone, _preparar_armadura, _segmento_braco_luva
    from .smart_fit_contato import HAS_BPY, BVHTree, Vector, _bvh_mundo, _limpar_topologia_smart_fit, bmesh
    from .smart_fit_luvas_casca import _garantir_densidade_uv_limpa, _pctl, _solidificar_para_fora_com_uv, _sstep, _subdividir_arestas_longas_mao, _tentar_extrair_casca_externa
    from .smart_fit_pares import _gravar_bm, medir_colisoes_corpo_bvh
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_luvas_refino import _ajustar_folga_luvas
    from smart_fit_armadura import _bone_world_pos, _clamp, _dividir_ilhas_lr, _finalizar_armadura, _get_bone, _preparar_armadura, _segmento_braco_luva  # type: ignore[import-not-found]
    from smart_fit_contato import HAS_BPY, BVHTree, Vector, _bvh_mundo, _limpar_topologia_smart_fit, bmesh  # type: ignore[import-not-found]
    from smart_fit_luvas_casca import _garantir_densidade_uv_limpa, _pctl, _solidificar_para_fora_com_uv, _sstep, _subdividir_arestas_longas_mao, _tentar_extrair_casca_externa  # type: ignore[import-not-found]
    from smart_fit_pares import _gravar_bm, medir_colisoes_corpo_bvh  # type: ignore[import-not-found]

__all__ = ["HAS_BPY", "posicionar_luvas_anatomico"]


def _interp1(x: float, xp: Sequence[float], fp: Sequence[float]) -> float:
    if x <= xp[0]:
        return float(fp[0])
    for i in range(len(xp) - 1):
        if x <= xp[i + 1]:
            d = xp[i + 1] - xp[i]
            return float(fp[i]) + (float(fp[i + 1]) - float(fp[i])) * (((x - xp[i]) / d) if abs(d) > 1e-12 else 0.0)
    return float(fp[-1])


def _detectar_5_dedos(s_arr: Sequence[float], w_arr: Sequence[float], s_orig: float, w_orig: float, *, min_r: float, ang_split_thumb: float = 35.0):
    n_bins, a0, step = 112, -80.0, 1.5
    bins: list[list[float]] = [[] for _ in range(n_bins)]
    ok_angs: list[float] = []
    for s, w in zip(s_arr, w_arr):
        if (ds := float(s) - s_orig) <= 0.005:
            continue
        r, ang = math.hypot(ds, dw := float(w) - w_orig), math.degrees(math.atan2(dw, ds))
        if r > 0.030:
            ok_angs.append(ang)
        if 0 <= (bi := int((ang - a0) / step)) < n_bins:
            bins[bi].append(r)
    rmax = [_pctl(b, 0.98, 0.0) for b in bins]
    sm = [0.2 * rmax[max(0, i - 1)] + 0.6 * rmax[i] + 0.2 * rmax[min(n_bins - 1, i + 1)] for i in range(n_bins)]
    peaks = [(rmax[i], a0 + (i + 0.5) * step) for i in range(1, n_bins - 1) if sm[i] >= min_r and sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1]]
    kept: list[tuple[float, float]] = []
    if (thumb_c := [(rv, a) for rv, a in peaks if ang_split_thumb <= a <= 82.0]):
        four: list[tuple[float, float]] = []
        for rv, ang in sorted([(rv, a) for rv, a in peaks if -60.0 <= a < ang_split_thumb], reverse=True):
            if all(abs(ang - ka) >= 7.5 for ka, _ in four) and len(four) < 4:
                four.append((ang, rv))
        tb = max(thumb_c)
        if len(four) == 4 and all(abs(tb[1] - ka) >= 12.0 for ka, _ in four):
            kept = sorted(four + [(tb[1], tb[0])], key=lambda x: x[0])
    if not kept:
        for rv, ang in sorted(peaks, reverse=True):
            if all(abs(ang - ka) >= 7.5 for ka, _ in kept) and len(kept) < 5:
                kept.append((ang, rv))
        kept.sort(key=lambda x: x[0])
    if len(kept) < 5:
        return [], -60.0, 60.0, rmax
    return kept, min(_pctl(ok_angs, 0.01, kept[0][0] - 12.0), kept[0][0] - 6.0), max(_pctl(ok_angs, 0.99, kept[-1][0] + 12.0), kept[-1][0] + 6.0), rmax


def _pca_hand_frame(pts: Sequence[Any], u_arm, side: str):
    if len(pts) >= 12:
        ctr, uz = sum(pts, Vector()) / float(len(pts)), Vector((0.0, 0.0, 1.0)) - u_arm * u_arm.z
        hp = [p - ctr - u_arm * float((p - ctr).dot(u_arm)) for p in pts]
        v = uz.normalized() if uz.length > 1e-4 else Vector((1.0, 0.0, 0.0))
        for _ in range(18):
            mv = sum((p * float(p.dot(v)) for p in hp), Vector())
            if (nxt := mv - u_arm * float(mv.dot(u_arm))).length < 1e-10:
                break
            v = nxt.normalized()
        ew = v if v.z >= 0.0 else -v
    else:
        yh = Vector((0.0, 1.0, 0.0)) if abs(u_arm.y) <= 0.95 else Vector((1.0, 0.0, 0.0))
        et_t = (yh - u_arm * float(yh.dot(u_arm))).normalized()
        ew = (et_t.cross(u_arm) if side == "L" else u_arm.cross(et_t)).normalized()
    et = (u_arm.cross(ew) if side == "L" else ew.cross(u_arm)).normalized()
    return (-ew, -et) if et.y < 0.0 else (ew, et)


def _eixos_braco_mao(rig_obj, side: str, pfx: str, s_dir: float, c_verts: Sequence[Any], info: dict[str, Any]):
    p_cuff, p_tip = _segmento_braco_luva(rig_obj, side, pfx, s_dir, c_verts, info["cx"], info["cy"], info["hip_z"], info["sh_z"], info["s_corpo"])
    la_b = _get_bone(rig_obj, f"LowerArm.{side}", f"{pfx}LowerArm", f"Forearm.{side}", f"{pfx}ForeArm", f"ForeArm.{side}")
    h_b = _get_bone(rig_obj, f"Hand.{side}", f"{pfx}Hand")
    if la_b is not None and h_b is not None:
        la_h, la_t = _bone_world_pos(rig_obj, la_b), _bone_world_pos(rig_obj, la_b, tail=True)
        p_cuff = la_h.lerp(la_t, 0.10)
        u_arm = (la_t - la_h).normalized() if (la_t - la_h).length > 1e-6 else (p_tip - p_cuff).normalized()
        wrist_s_bone = float((la_t - p_cuff).dot(u_arm))
    else:
        u_arm = (p_tip - p_cuff).normalized() if (p_tip - p_cuff).length > 1e-6 else Vector((s_dir, 0.0, -0.5)).normalized()
        wrist_s_bone = 0.58 * max((p_tip - p_cuff).length, 0.12 * info["s_corpo"])
    seg_len0 = max((p_tip - p_cuff).dot(u_arm), (p_tip - p_cuff).length, 0.12 * info["s_corpo"])
    s_cap = max(seg_len0 + 0.18, wrist_s_bone + 0.35)
    arm_pts = [cv for cv in c_verts if -0.02 <= (pr := float((cv - p_cuff).dot(u_arm))) <= s_cap and (cv - p_cuff - u_arm * pr).length < 0.13]
    seg_len = max([seg_len0] + [float((cv - p_cuff).dot(u_arm)) for cv in arm_pts])
    ew0, _ = _pca_hand_frame([cv for cv in arm_pts if float((cv - p_cuff).dot(u_arm)) > wrist_s_bone - 0.04], u_arm, side)
    as_all = [(float((p - p_cuff).dot(u_arm)), float((p - p_cuff).dot(ew0))) for p in arm_pts]
    s_min, w_min, s_c = wrist_s_bone, 1e9, 0.25 * seg_len
    while s_c <= min(wrist_s_bone + 0.005, 0.62 * seg_len) + 1e-6:
        if len(ws := [w for s, w in as_all if abs(s - s_c) <= 0.010]) >= 10 and (sp := _pctl(ws, 0.98) - _pctl(ws, 0.02)) < w_min:
            w_min, s_min = sp, s_c
        s_c += 0.005
    w_palm, sp_c = 0.0, s_min + 0.03
    while sp_c <= min(seg_len - 0.04, s_min + 0.11) + 1e-6:
        if len(ws := [w for s, w in as_all if abs(s - sp_c) <= 0.012]) >= 8:
            w_palm = max(w_palm, _pctl(ws, 0.98) - _pctl(ws, 0.02))
        sp_c += 0.008
    wrist_s = s_min if (w_min < 1e8 and w_palm >= 1.25 * w_min) else wrist_s_bone
    hand_pts = [cv for cv in arm_pts if float((cv - p_cuff).dot(u_arm)) > wrist_s + 0.008]
    ew, et = _pca_hand_frame(hand_pts, u_arm, side)
    return p_cuff, u_arm, ew, et, wrist_s, seg_len, arm_pts, hand_pts


def _construir_tabela_leque(
    b_peaks,
    ba_lo: float,
    ba_hi: float,
    b_rmax,
    g_peaks,
    ga_lo: float,
    ga_hi: float,
    g_rmax,
    folga_eff: float,
):
    def _min_vale_ang(rm: Sequence[float], a0: float, a1: float, *, pad_nbr: bool = False) -> tuple[float, float]:
        n = len(rm)
        vs = []
        for i in range(n):
            ang = -80.0 + (i + 0.5) * 1.5
            if a0 + 1.5 <= ang <= a1 - 1.5 and rm[i] > 0.02:
                r_eval = max(rm[max(0, i - 1)], rm[i], rm[min(n - 1, i + 1)]) if pad_nbr else rm[i]
                vs.append((r_eval, ang))
        return min(vs, key=lambda t: t[0]) if vs else (0.0, 0.5 * (a0 + a1))

    g_vals = [_min_vale_ang(g_rmax, g_peaks[k][0], g_peaks[k + 1][0], pad_nbr=False) for k in range(4)]
    b_vals = [_min_vale_ang(b_rmax, b_peaks[k][0], b_peaks[k + 1][0], pad_nbr=True) for k in range(4)]
    rs_5 = [(br + folga_eff + 0.0025) / max(gr, 0.03) for (_, br), (_, gr) in zip(b_peaks, g_peaks)]
    g_k, b_k, rs_k = [], [], []
    for k, ((ga, _), (ba, _br), rsc) in enumerate(zip(g_peaks, b_peaks, rs_5)):
        g_l = g_vals[k - 1][1] if k > 0 else min(ga_lo - 4.0, ga - 14.0)
        g_r = g_vals[k][1] if k < 4 else max(ga_hi + 4.0, ga + 14.0)
        b_l = b_vals[k - 1][1] if k > 0 else min(ba_lo - 4.0, ba - 14.0)
        b_r = b_vals[k][1] if k < 4 else max(ba_hi + 4.0, ba + 14.0)
        cap_hw = 5.0 if k == 4 else 3.2
        hw_l, hw_r = min(0.75 * max(ga - g_l, 1.0), cap_hw), min(0.75 * max(g_r - ga, 1.0), cap_hw)
        bw_l, bw_r = min(hw_l * 1.05, 0.75 * max(ba - b_l, 1.0)), min(hw_r * 1.05, 0.75 * max(b_r - ba, 1.0))
        g_k.extend((ga - hw_l, ga, ga + hw_r))
        b_k.extend((ba - bw_l, ba, ba + bw_r))
        rs_k.extend((rsc, rsc, rsc))
        if k < 4:
            r_gv, ang_gv = g_vals[k]
            r_bv, ang_bv = b_vals[k]
            base_v = 0.5 * (rsc + rs_5[k + 1])
            r_tgt = (r_bv + folga_eff + 0.0028) if r_bv > 0.02 else 0.0
            rs_v = min(1.32 * max(rsc, rs_5[k + 1]), max(base_v, r_tgt / max(r_gv, 0.03))) if (r_tgt > 0.02 and r_gv > 0.02) else base_v
            g_k.append(ang_gv)
            b_k.append(ang_bv)
            rs_k.append(rs_v)
    return (
        [-88.0, max(-87.5, min(ga_lo, g_k[0] - 0.5))] + g_k + [min(87.5, max(ga_hi, g_k[-1] + 0.5)), 88.0],
        [-88.0, max(-87.5, min(ba_lo - 4.0, b_k[0] - 0.5))] + b_k + [min(87.5, max(ba_hi + 4.0, b_k[-1] + 0.5)), 88.0],
        [rs_5[0], rs_5[0]] + rs_k + [rs_5[-1], rs_5[-1]],
    )


def _coletar_t_vizinhos(grid: dict[tuple[int, int], list[float]], s: float, w: float, cell: float = 0.005) -> list[float]:
    is0, iw0 = int(math.floor(s / cell)), int(math.floor(w / cell))
    for rad in (1, 2, 3, 5, 8):
        vals = [t for di in range(-rad, rad + 1) for dj in range(-rad, rad + 1) for t in grid.get((is0 + di, iw0 + dj), ())]
        if (len(vals) >= 5 and (max(vals) - min(vals)) >= 0.008) or rad == 8:
            return vals
    return []


def _mapear_lado_luva(verts, idxs: Sequence[int], corpo_rig, side: str, pfx: str, s_dir: float, c_verts: Sequence[Any], info: dict[str, Any], folga_eff: float):
    p_cuff, u, ew, et, wrist_s, seg_len, arm_pts, hand_pts = _eixos_braco_mao(corpo_rig, side, pfx, s_dir, c_verts, info)
    as_arr, aw_arr, at_arr = [float((p - p_cuff).dot(u)) for p in arm_pts], [float((p - p_cuff).dot(ew)) for p in arm_pts], [float((p - p_cuff).dot(et)) for p in arm_pts]
    bw_wrist = _pctl([aw_arr[i] for i, s in enumerate(as_arr) if abs(s - wrist_s) <= 0.015], 0.5, 0.0)
    sub = [verts[i].co.copy() for i in idxs]
    z0, z1 = min(float(p.z) for p in sub), max(float(p.z) for p in sub)
    zh = max(z1 - z0, 1e-4)
    cuff_xs = [float(p.x) for p in sub if float(p.z) <= z0 + max(0.020, 0.10 * zh)]
    w_cuff = (_pctl(cuff_xs, 0.98) - _pctl(cuff_xs, 0.02)) if len(cuff_xs) >= 8 else 0.0
    slices = [
        (zc, _pctl(xs, 0.98) - _pctl(xs, 0.02))
        for k in range(36)
        for zc in (z0 + (0.10 + k * 0.02) * zh,)
        for xs in ([float(p.x) for p in sub if abs(float(p.z) - zc) <= 0.014],)
        if len(xs) >= 8
    ]
    g_wrist = z0 + 0.50 * zh
    if slices:
        upper = [t for t in slices if t[0] >= z0 + 0.45 * zh]
        z_palm, w_palm = max(upper or slices, key=lambda t: t[1])
        below = [t for t in slices if z_palm - 0.42 * zh <= t[0] < z_palm - 0.06 * zh and t[1] >= 0.50 * w_cuff]
        if below:
            cand_z, cand_w = min(below, key=lambda t: t[1])
            if w_palm >= 1.25 * cand_w:
                g_wrist = cand_z
    g_wm = [p for p in sub if abs(float(p.z) - g_wrist) <= 0.016] or sub
    gx_w, gy_w = _pctl([float(p.x) for p in g_wm], 0.5), _pctl([float(p.y) for p in g_wm], 0.5)
    sgn_pad = (1.0 if p_cuff.x < info["cx"] else -1.0) if side == "L" else (-1.0 if p_cuff.x > info["cx"] else 1.0)
    pk_t, _, _, _ = _detectar_5_dedos([float(p.z) for p in sub if p.z > g_wrist + 0.005], [(float(p.x) - gx_w) * sgn_pad for p in sub if p.z > g_wrist + 0.005], g_wrist, 0.0, min_r=max(0.045, min(0.055, 0.18 * zh)), ang_split_thumb=20.0)
    sgn_thumb = -sgn_pad if (len(pk_t) == 5 and (pk_t[0][0] - pk_t[1][0]) < -(pk_t[-1][0] - pk_t[-2][0]) - 5.0 and pk_t[0][1] < pk_t[-1][1] * 0.92) else sgn_pad
    gs, gw, gt = [float(p.z) for p in sub], [(float(p.x) - gx_w) * sgn_thumb for p in sub], [float(p.y) - gy_w for p in sub]
    hs, hw = [float((p - p_cuff).dot(u)) for p in hand_pts], [float((p - p_cuff).dot(ew)) for p in hand_pts]
    b_peaks, ba_lo, ba_hi, b_rmax = _detectar_5_dedos(hs, hw, wrist_s, bw_wrist, min_r=0.068, ang_split_thumb=28.0)
    g_peaks, ga_lo, ga_hi, g_rmax = _detectar_5_dedos([s for s in gs if s > g_wrist + 0.005], [w for s, w in zip(gs, gw) if s > g_wrist + 0.005], g_wrist, 0.0, min_r=max(0.055, min(0.068, 0.22 * zh)), ang_split_thumb=20.0)
    usar_leque = len(b_peaks) == 5 and len(g_peaks) == 5 and len(hand_pts) >= 20
    s_top_f, z_top_f, nb, pad_cuff, pad_hand = (wrist_s if usar_leque else (seg_len + 0.008)), (g_wrist if usar_leque else z1), 7, folga_eff + 0.0012, folga_eff + 0.0018
    s_bot_f = 0.0
    if usar_leque and (g_cuff_len := g_wrist - z0) < 0.72 * wrist_s:
        b_hl = max(br for _, br in b_peaks)
        g_hl = max(gr for _, gr in g_peaks)
        s_bot_f = max(0.0, wrist_s - g_cuff_len * _clamp(b_hl / max(g_hl, 0.05), 0.75, 1.35))
    bands = []
    for k in range(nb):
        sb, zg = s_bot_f + k / float(nb - 1) * (s_top_f - s_bot_f), z0 + k / float(nb - 1) * max(z_top_f - z0, 1e-4)
        bm_i = [i for i, s in enumerate(as_arr) if abs(s - sb) <= 0.020] or sorted(range(len(as_arr)), key=lambda i: abs(as_arr[i] - sb))[:24]
        gm_i = [i for i, s in enumerate(gs) if abs(s - zg) <= 0.020] or sorted(range(len(gs)), key=lambda i: abs(gs[i] - zg))[:24]
        bw0, bw1, bt0, bt1 = _pctl([aw_arr[i] for i in bm_i], 0.02), _pctl([aw_arr[i] for i in bm_i], 0.98), _pctl([at_arr[i] for i in bm_i], 0.02), _pctl([at_arr[i] for i in bm_i], 0.98)
        gw0, gw1, gt0, gt1 = _pctl([gw[i] for i in gm_i], 0.02), _pctl([gw[i] for i in gm_i], 0.98), _pctl([gt[i] for i in gm_i], 0.02), _pctl([gt[i] for i in gm_i], 0.98)
        bands.append((0.5 * (bw0 + bw1), 0.5 * (bt0 + bt1), max(0.5 * (bw1 - bw0), 0.012), max(0.5 * (bt1 - bt0), 0.011), 0.5 * (gw0 + gw1), 0.5 * (gt0 + gt1), max(0.5 * (gw1 - gw0), 0.012), max(0.5 * (gt1 - gt0), 0.012)))
    cell = 0.005
    if usar_leque:
        g_angs, b_angs, r_scales = _construir_tabela_leque(b_peaks, ba_lo, ba_hi, b_rmax, g_peaks, ga_lo, ga_hi, g_rmax, folga_eff)
        grid_b: dict[tuple[int, int], list[float]] = {}
        grid_g: dict[tuple[int, int], list[float]] = {}
        for s, w, t in zip(as_arr, aw_arr, at_arr):
            if s >= wrist_s - 0.020:
                grid_b.setdefault((int(math.floor(s / cell)), int(math.floor(w / cell))), []).append(t)
        for s, w, t in zip(gs, gw, gt):
            if s > g_wrist - 0.012:
                grid_g.setdefault((int(math.floor(s / cell)), int(math.floor(w / cell))), []).append(t)
    for idx in idxs:
        co = verts[idx].co
        sg, wg, tg = float(co.z), (float(co.x) - gx_w) * sgn_thumb, float(co.y) - gy_w
        tf = _clamp((sg - z0) / max(z_top_f - z0, 1e-4), 0.0, 1.0)
        pb = tf * (nb - 1)
        i0, i1, al = min(nb - 1, int(math.floor(pb))), min(nb - 1, int(math.floor(pb)) + 1), pb - int(math.floor(pb))
        bw_c, bt_c, bw_r, bt_r, gw_c, gt_c, gw_r, gt_r = [bands[i0][j] + al * (bands[i1][j] - bands[i0][j]) for j in range(8)]
        sf, wf, tf_o = s_bot_f + tf * (s_top_f - s_bot_f), bw_c + (wg - gw_c) * _clamp((bw_r + pad_cuff) / gw_r, 0.55, 1.45), bt_c + (tg - gt_c) * _clamp((bt_r + pad_cuff) / gt_r, 0.55, 1.35)
        if not usar_leque or sg <= g_wrist - 0.008:
            so, wo, to = sf, wf, tf_o
        else:
            ds, rg = max(sg - g_wrist, 0.0), math.hypot(max(sg - g_wrist, 0.0), wg)
            phi, ba = math.degrees(math.atan2(wg, max(ds, 1e-4))), _sstep(ds / 0.026)
            ang = math.radians((1.0 - ba) * phi + ba * _interp1(phi, g_angs, b_angs))
            ru = rg * ((1.0 - ba) * 1.08 + ba * _interp1(phi, g_angs, r_scales))
            so_h, wo_h = wrist_s + ru * math.cos(ang), bw_wrist + ru * math.sin(ang)
            bt_v, gt_v = _coletar_t_vizinhos(grid_b, so_h, wo_h, cell=cell), _coletar_t_vizinhos(grid_g, sg, wg, cell=cell)
            bt_lo, bt_hi = (_pctl(bt_v, 0.03), _pctl(bt_v, 0.97)) if bt_v else (bands[-1][1] - bands[-1][3], bands[-1][1] + bands[-1][3])
            gt_lo, gt_hi = (_pctl(gt_v, 0.03), _pctl(gt_v, 0.97)) if gt_v else (bands[-1][5] - bands[-1][7], bands[-1][5] + bands[-1][7])
            bt_c2, bt_r2 = 0.5 * (bt_lo + bt_hi), max(0.5 * (bt_hi - bt_lo), 0.004)
            if gt_lo < -0.004 and gt_hi > 0.004:
                gt_c2 = 0.0
                gt_r2 = max(min(-gt_lo, gt_hi), 0.5 * (gt_hi - gt_lo) * 0.72, 0.005)
            else:
                gt_c2, gt_r2 = 0.5 * (gt_lo + gt_hi), max(0.5 * (gt_hi - gt_lo), 0.005)
            to_h = bt_c2 + (tg - gt_c2) * _clamp((bt_r2 + pad_hand) / gt_r2, 0.65, 1.80)
            bl = _sstep((sg - (g_wrist - 0.008)) / 0.022)
            so, wo, to = sf + bl * (so_h - sf), wf + bl * (wo_h - wf), tf_o + bl * (to_h - tf_o)
        verts[idx].co = p_cuff + u * so + ew * wo + et * to
    return (p_cuff, u, ew, wrist_s, seg_len, bw_wrist)


def _push_local_suave_bvh(
    peca_obj,
    corpo_obj,
    folga_alvo: float,
    *,
    max_iters: int = 32,
    max_step: float = 0.0045,
    frames_by_side: dict[str, Any] | None = None,
    cx: float = 0.0,
    sign_l: float = -1.0,
) -> int:
    from mathutils.geometry import closest_point_on_tri
    if not (verts := peca_obj.data.vertices) or not corpo_obj.data.vertices:
        return 0
    orig_co = [v.co.copy() for v in verts]
    adj: dict[int, list[int]] = {}
    for e in peca_obj.data.edges:
        adj.setdefault(e.vertices[0], []).append(e.vertices[1])
        adj.setdefault(e.vertices[1], []).append(e.vertices[0])
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    bm_c.faces.ensure_lookup_table()
    emp, zero = 0, Vector((0.0, 0.0, 0.0))
    try:
        for _ in range(max_iters):
            bm_p = bmesh.new()
            bm_p.from_mesh(peca_obj.data)
            bmesh.ops.triangulate(bm_p, faces=list(bm_p.faces))
            bm_p.normal_update()
            bm_p.faces.ensure_lookup_table()
            bm_p.verts.index_update()
            ovs = BVHTree.FromBMesh(bm_p).overlap(bvh_c)
            v_sd: dict[int, float] = {}
            delta: dict[int, Any] = {}
            for i, v in enumerate(verts):
                loc, nrm, _, _ = bvh_c.find_nearest(v.co)
                if loc is not None and nrm is not None:
                    v_sd[i] = (sd := float((v.co - loc).dot(nrm)))
                    if sd < folga_alvo:
                        delta[i] = nrm * min(max_step, folga_alvo - sd + 0.0005)
            by_fa: dict[int, list[int]] = {}
            for fa, fb in ovs:
                by_fa.setdefault(fa, []).append(fb)
            for fa, fbs in by_fa.items():
                v0, v1, v2 = (f := bm_p.faces[fa]).verts[0].co, f.verts[1].co, f.verts[2].co
                best_req, best_n, best_p, n_list = 0.0, None, None, []
                for sp in (f.calc_center_median(), v0.lerp(v1, 0.5), v1.lerp(v2, 0.5), v2.lerp(v0, 0.5)):
                    loc, nrm, _, _ = bvh_c.find_nearest(sp)
                    if loc is not None and nrm is not None and (sd := float((sp - loc).dot(nrm))) < folga_alvo:
                        n_list.append(nrm)
                        if (folga_alvo - sd) > best_req:
                            best_req, best_n, best_p = folga_alvo - sd, nrm, loc
                for fb in fbs:
                    if (fc := bm_c.faces[fb]).normal.length >= 1e-8:
                        nb = fc.normal.normalized()
                        for bv in fc.verts:
                            if (sdb := float((closest_point_on_tri(bv.co, v0, v1, v2) - bv.co).dot(nb))) < folga_alvo:
                                n_list.append(nb)
                                if (folga_alvo - sdb) > best_req:
                                    best_req, best_n, best_p = folga_alvo - sdb, nb, bv.co
                if best_n is not None and best_req > 1e-5:
                    fr = None
                    if frames_by_side:
                        key = "L" if (f.calc_center_median().x - cx) * sign_l >= 0.0 else "R"
                        fr = frames_by_side.get(key) or next(iter(frames_by_side.values()), None)
                    u_dir = fr[1] if fr is not None else None
                    pinched = len(n_list) >= 2 and min(float(best_n.dot(nn)) for nn in n_list) < -0.45
                    v_clrs = [float((fv.co - best_p).dot(best_n)) for fv in f.verts] if best_p is not None else []
                    transverse_pierce = (
                        u_dir is not None
                        and f.normal.length > 1e-8
                        and abs(float(f.normal.normalized().dot(best_n))) < 0.60
                        and bool(v_clrs)
                        and max(v_clrs) > folga_alvo + 0.0015
                        and min(v_clrs) < folga_alvo * 0.5
                    )
                    if fr is not None and (pinched or transverse_pierce):
                        p_cf, u_k, ew_k, ws_k, sl_k, bww_k = fr
                        fc_m = f.calc_center_median()
                        s_f = float((fc_m - p_cf).dot(u_k))
                        w_f = float((fc_m - p_cf).dot(ew_k))
                        ang_f = math.degrees(math.atan2(w_f - bww_k, max(s_f - ws_k, 1e-4)))
                        max_du = max(float((verts[fv.index].co - orig_co[fv.index]).dot(u_k)) for fv in f.verts)
                        is_fore = s_f < ws_k + 0.35 * max(sl_k - ws_k, 0.10)
                        is_th = ang_f > 20.0 and max_du >= 0.016
                        rad_v = fc_m - (p_cf + u_k * s_f)
                        same_side = rad_v.length > 1e-6 and all(
                            (fv.co - (p_cf + u_k * float((fv.co - p_cf).dot(u_k)))).dot(rad_v) > 0.0 for fv in f.verts
                        )
                        if is_fore and same_side:
                            best_n = rad_v.normalized()
                        elif is_th:
                            best_n = (ew_k * 0.866 + u_k * 0.500).normalized()
                        else:
                            best_n = u_k
                    sr = min(max_step, best_req + 0.0006)
                    for fv in f.verts:
                        vid = fv.index
                        if (pr := float((cur := delta.get(vid, zero)).dot(best_n))) < sr:
                            delta[vid] = cur + best_n * (sr - pr)
            bm_p.free()
            if not delta:
                break
            sm_d: dict[int, Any] = {}
            for vid in set(delta) | {nb for k in delta for nb in adj.get(k, ())}:
                nbs, cur = adj.get(vid, ()), delta.get(vid, zero)
                avg = (sum((delta.get(nb, zero) for nb in nbs), zero) / float(len(nbs))) if nbs else cur
                if vid in delta:
                    bl = cur * 0.80 + avg * 0.20
                    if cur.length > 1e-12 and float(bl.dot(dn := cur.normalized())) < cur.length:
                        bl = bl + dn * (cur.length - float(bl.dot(dn)))
                    sm_d[vid] = bl
                elif v_sd.get(vid, 1.0) < folga_alvo + 0.005 and avg.length > 1e-5:
                    sm_d[vid] = avg * 0.30
            if not sm_d:
                break
            for vid, dv in sm_d.items():
                verts[vid].co = verts[vid].co + dv
            emp += len(sm_d)
            peca_obj.data.update()
    finally:
        bm_c.free()
    return emp


def _relaxar_picos_bvh(peca_obj, corpo_obj, orig_mapped: Sequence[Any], folga_min: float, *, max_passes: int = 12, limiar_pico: float = 0.010) -> int:
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    bm = bmesh.new()
    pulled = 0
    try:
        bm.from_mesh(peca_obj.data)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        for _ in range(max_passes):
            bm.normal_update()
            cands = [v for v in bm.verts if not any(e.is_boundary for e in v.link_edges) and ((v.co - orig_mapped[v.index]).length > limiar_pico or any(f.normal.dot(f2.normal) < 0.15 for f in v.link_faces for e in f.edges for f2 in e.link_faces if f2 is not f))]
            if not cands:
                break
            any_m = False
            for v in cands:
                if not (nbs := [e.other_vert(v).co for e in v.link_edges]):
                    continue
                avg_nb = sum(nbs, Vector()) / float(len(nbs))
                target, old = (avg_nb.lerp(orig_mapped[v.index], 0.35) if (v.co - orig_mapped[v.index]).length > limiar_pico else avg_nb), v.co.copy()
                for frac in (0.65, 0.35, 0.15):
                    cand = old.lerp(target, frac)
                    loc, nrm, _, _ = bvh_c.find_nearest(cand)
                    if loc is None or nrm is None or (cand - loc).dot(nrm) < folga_min + 0.0006:
                        continue
                    v.co = cand
                    ok, pts_l, polys_l, vidx = True, [], [], {}
                    for f in v.link_faces:
                        vs_f = [fv.co for fv in f.verts]
                        for sp in (sum(vs_f, Vector()) / float(len(vs_f)), vs_f[0].lerp(vs_f[1], 0.5), vs_f[1].lerp(vs_f[2], 0.5), vs_f[2].lerp(vs_f[0], 0.5)):
                            l2, n2, _, _ = bvh_c.find_nearest(sp)
                            if l2 is not None and n2 is not None and (sp - l2).dot(n2) < folga_min + 0.0004:
                                ok = False
                                break
                        if not ok:
                            break
                        poly = [vidx[fv.index] if fv.index in vidx else (vidx.setdefault(fv.index, len(pts_l)), pts_l.append(fv.co.copy()))[0] for fv in f.verts]
                        polys_l.extend((poly[0], poly[k], poly[k + 1]) for k in range(1, len(poly) - 1))
                    if ok and polys_l and BVHTree.FromPolygons(pts_l, polys_l).overlap(bvh_c):
                        ok = False
                    if ok:
                        pulled += 1
                        any_m = True
                        break
                    v.co = old
            if not any_m:
                break
        if pulled > 0:
            _gravar_bm(peca_obj, bm)
        else:
            bm.free()
    finally:
        bm_c.free()
    return pulled


def posicionar_luvas_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.007, limite_triangulos: int | None = None) -> dict[str, Any]:
    """Separa L/R, limpa bolso interno cego se presente e ajusta ao pulso/PCA 5-dedos sem inflacao."""
    if (prep := _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m)) is None:
        return {"aplicado": False, "motivo": "malha_vazia"}
    info, sign_l, folga_eff = prep
    reconstruida = _tentar_extrair_casca_externa(peca_obj, limite_triangulos=limite_triangulos)
    lado_l, lado_r = _dividir_ilhas_lr(peca_obj, sign_l)
    verts, c_verts = peca_obj.data.vertices, info["c_verts"]
    frames_by_side = {side: _mapear_lado_luva(verts, idxs, rig_obj, side, pfx, s_dir, c_verts, info, folga_eff) for side, pfx, idxs, s_dir in (("L", "Left", lado_l, sign_l), ("R", "Right", lado_r, -sign_l)) if idxs}
    peca_obj.data.update()
    if not reconstruida:
        return _finalizar_armadura(peca_obj, corpo_obj, folga_eff, "luvas_anatomico", casca_oca_reconstruida=False)
    _subdividir_arestas_longas_mao(peca_obj, None, frames_by_side, info["cx"], sign_l, folga_eff, limite_triangulos, thr_m=0.024, passes=5, budget_frac=0.90)
    verts = peca_obj.data.vertices
    orig_mapped, push_kw = [v.co.copy() for v in verts], {"frames_by_side": frames_by_side, "cx": info["cx"], "sign_l": sign_l}
    emp = _push_local_suave_bvh(peca_obj, corpo_obj, folga_eff + 0.0006, max_iters=44, max_step=0.0045, **push_kw)
    _relaxar_picos_bvh(peca_obj, corpo_obj, orig_mapped, folga_eff)
    col_r, pen_r, sd_r, _ = medir_colisoes_corpo_bvh(peca_obj, corpo_obj)
    if col_r > 0 or pen_r > 0 or sd_r < folga_eff + 0.0003:
        emp += _push_local_suave_bvh(peca_obj, corpo_obj, folga_eff + 0.0006, max_iters=36, max_step=0.0045, **push_kw)
        _relaxar_picos_bvh(peca_obj, corpo_obj, orig_mapped, folga_eff, max_passes=4)
    _subdividir_arestas_longas_mao(peca_obj, None, frames_by_side, info["cx"], sign_l, folga_eff, limite_triangulos, thr_m=0.023, passes=6)
    emp += _push_local_suave_bvh(peca_obj, corpo_obj, folga_eff + 0.0006, max_iters=32, **push_kw)
    _solidificar_para_fora_com_uv(peca_obj, corpo_obj, thickness_m=0.0024)
    col_tri, pen_v, min_sd, dist_fin = medir_colisoes_corpo_bvh(peca_obj, corpo_obj)
    if col_tri > 0 or pen_v > 0 or min_sd < folga_eff:
        emp += _push_local_suave_bvh(peca_obj, corpo_obj, folga_eff + 0.0006, max_iters=36, max_step=0.0045, **push_kw)
    emp += _ajustar_folga_luvas(peca_obj, corpo_obj, folga_eff)
    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    _garantir_densidade_uv_limpa(peca_obj, grid=448)
    col_tri, pen_v, min_sd, dist_fin = medir_colisoes_corpo_bvh(peca_obj, corpo_obj)
    return {
        "aplicado": True, "metodo": "luvas_anatomico", "folga_m": float(folga_eff),
        "empurrados": int(emp), "nao_manifold": int(nao_manifold), "distancia_min_m": round(float(dist_fin), 6),
        "signed_dist_min_m": round(float(min_sd), 6), "colisoes_tri": int(col_tri),
        "penetracoes_verts": int(pen_v), "casca_oca_reconstruida": True,
    }
