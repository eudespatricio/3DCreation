"""Smart-Fit craniano dedicado (camada 1A com corpo_glb + camada 1B catalogo generico) para elmos, coroas e tiaras."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_contato import HAS_BPY, Vector, _amostrar_vertices_mundo, _aplicar_identidade_peca, _bvh_mundo, _exigir_bpy, _limpar_topologia_smart_fit
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_contato import HAS_BPY, Vector, _amostrar_vertices_mundo, _aplicar_identidade_peca, _bvh_mundo, _exigir_bpy, _limpar_topologia_smart_fit

__all__ = [
    "HAS_BPY", "_normalizar_subtipo", "_suavizar_perfil_polar", "_interpolar_setores_vazios",
    "_detectar_subtipo_elmo", "_medir_cavidade_elmo", "posicionar_e_moldar_elmo",
]

_N_SECTORS = 24
_SUBTIPO_ALIASES = {
    "diadema": "tiara", "circlet": "tiara", "anel": "tiara", "tiara": "tiara",
    "crown": "coroa", "coroa": "coroa",
    "helmet": "capacete", "helm": "capacete", "elmo": "capacete", "capacete": "capacete",
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _percentil(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = _clamp(float(q), 0.0, 1.0) * float(len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    return float(sorted_vals[lo]) * (1.0 - (pos - lo)) + float(sorted_vals[hi]) * (pos - lo)


def _mediana(vals: Sequence[float]) -> float:
    return _percentil(sorted(vals), 0.5) if vals else 0.0


def _normalizar_subtipo(raw: str) -> str:
    """Normaliza alias de subtipo craniano para ``tiara``, ``coroa``, ``capacete`` ou ``auto``."""
    return _SUBTIPO_ALIASES.get(str(raw or "").strip().lower(), "auto")


def _suavizar_perfil_polar(vals: list[float], harmonicos: int = 3) -> list[float]:
    """Reconstrucao passa-baixa circular de Fourier mantendo harmonicos ``0..harmonicos``."""
    n = len(vals)
    if n == 0:
        return []
    f_vals = [float(v) for v in vals]
    h = max(0, min(int(harmonicos), n // 2))
    out = [sum(f_vals) / float(n)] * n
    for k in range(1, h + 1):
        coef = (1.0 / n) if (n % 2 == 0 and k == n // 2) else (2.0 / n)
        w = (2.0 * math.pi * k) / float(n)
        ak = coef * sum(f_vals[j] * math.cos(w * j) for j in range(n))
        bk = coef * sum(f_vals[j] * math.sin(w * j) for j in range(n))
        for j in range(n):
            out[j] += ak * math.cos(w * j) + bk * math.sin(w * j)
    return out


def _interpolar_setores_vazios(vals: list[float | None]) -> list[float]:
    """Preenche setores vazios (``None``) via interpolacao angular circular sem NaN ou colapso a zero."""
    n = len(vals)
    if n == 0:
        return []
    valid = {i: float(v) for i, v in enumerate(vals) if v is not None and math.isfinite(float(v))}
    if not valid:
        return [0.0] * n
    if len(valid) == 1:
        return [next(iter(valid.values()))] * n
    out = [0.0] * n
    for i in range(n):
        if i in valid:
            out[i] = valid[i]
            continue
        dp = next(d for d in range(1, n + 1) if (i - d) % n in valid)
        dn = next(d for d in range(1, n + 1) if (i + d) % n in valid)
        t = float(dp) / float(dp + dn)
        out[i] = (1.0 - t) * valid[(i - dp) % n] + t * valid[(i + dn) % n]
    return out


def _sector_index(theta: float, n_sectors: int) -> int:
    return int(((theta + math.pi) / (2.0 * math.pi)) * n_sectors) % n_sectors


def _eval_polar_linear(vals: Sequence[float], theta: float) -> float:
    n = len(vals)
    if n == 0:
        return 0.0
    sec_f = ((theta + math.pi) / (2.0 * math.pi)) * n - 0.5
    i0 = int(math.floor(sec_f)) % n
    frac = sec_f - math.floor(sec_f)
    return (1.0 - frac) * float(vals[i0]) + frac * float(vals[(i0 + 1) % n])


def _smoothstep(t: float) -> float:
    x = _clamp(float(t), 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _medir_banda_polar(
    verts_xyz: Sequence[tuple[float, float, float]],
    cx: float, cy: float, z_lo: float, z_hi: float,
    q_in: float, n_sectors: int = _N_SECTORS,
) -> list[float | None]:
    band = [(x, y, z) for x, y, z in verts_xyz if z_lo <= z <= z_hi]
    if len(band) < 12:
        return [None] * n_sectors
    buckets: list[list[float]] = [[] for _ in range(n_sectors)]
    for x, y, _z in band:
        buckets[_sector_index(math.atan2(y - cy, x - cx), n_sectors)].append(math.hypot(x - cx, y - cy))
    return [_percentil(sorted(rs_s), q_in) if rs_s else None for rs_s in buckets]


def _detectar_subtipo_elmo(verts_xyz: Sequence[tuple[float, float, float]]) -> str:
    """Classifica geometria em ``capacete``, ``coroa`` ou ``tiara`` usando dome superior e razao de altura."""
    if not verts_xyz:
        return "tiara"
    xs, ys, zs = [float(p[0]) for p in verts_xyz], [float(p[1]) for p in verts_xyz], [float(p[2]) for p in verts_xyz]
    x_min, x_max, y_min, y_max, z_lo, z_hi = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
    cx, cy = 0.5 * (x_min + x_max), 0.5 * (y_min + y_max)
    p_w, p_d, p_h = max(x_max - x_min, 1e-4), max(y_max - y_min, 1e-4), max(z_hi - z_lo, 1e-4)
    rs = sorted(math.hypot(x - cx, y - cy) for x, y, _z in verts_xyz)
    r_outer, r_p05 = max(rs[-1], 1e-4), _percentil(rs, 0.05)
    z_dome, r_lim = z_lo + 0.75 * p_h, 0.42 * r_outer
    top_dome = sum(1 for x, y, z in verts_xyz if z >= z_dome and math.hypot(x - cx, y - cy) < r_lim)
    ratio_h = p_h / max(p_w, p_d, 1e-4)
    if top_dome >= max(8, int(0.02 * len(verts_xyz))) or (ratio_h >= 0.72 and r_p05 < 0.35 * r_outer):
        return "capacete"
    return "coroa" if ratio_h >= 0.42 else "tiara"


def _medir_cavidade_elmo(
    verts_xyz: Sequence[tuple[float, float, float]],
    subtipo: str,
    n_sectors: int = _N_SECTORS,
    center_xy: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Mede raios internos/externos por setor polar e teto interno do dome."""
    if not verts_xyz:
        return {
            "cx": 0.0, "cy": 0.0, "z_lo": 0.0, "z_hi": 0.0, "p_w": 0.0, "p_d": 0.0, "p_h": 0.0,
            "r_outer": 1e-4, "r_outer_p95": 1e-4, "r_in_raw": [None] * n_sectors, "r_in_eff_raw": [None] * n_sectors,
            "r_in": [0.0] * n_sectors, "r_out": [0.0] * n_sectors, "solid_fallback": False,
            "piece_rx_in": 1e-4, "piece_ry_in": 1e-4, "z_inner_top": 0.0,
        }
    xs, ys, zs = [float(p[0]) for p in verts_xyz], [float(p[1]) for p in verts_xyz], [float(p[2]) for p in verts_xyz]
    x_min, x_max, y_min, y_max, z_lo, z_hi = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
    p_w, p_d, p_h = max(x_max - x_min, 1e-4), max(y_max - y_min, 1e-4), max(z_hi - z_lo, 1e-4)

    lo_f, hi_f, q_in = (0.42, 0.62, 0.25) if subtipo == "capacete" else (0.05, 0.80, 0.05)
    band = [(float(x), float(y), float(z)) for x, y, z in verts_xyz if (z_lo + lo_f * p_h) <= z <= (z_lo + hi_f * p_h)]
    if len(band) < 12:
        band = [(float(x), float(y), float(z)) for x, y, z in verts_xyz]
    if center_xy is None:
        if subtipo == "capacete" and len(band) >= 12:
            # Centraliza pelo aro craniano para que abas de bochecha ou cristas nao desloquem o centro para frente.
            cx = 0.5 * (min(p[0] for p in band) + max(p[0] for p in band))
            cy = 0.5 * (min(p[1] for p in band) + max(p[1] for p in band))
        else:
            cx, cy = 0.5 * (x_min + x_max), 0.5 * (y_min + y_max)
    else:
        cx, cy = float(center_xy[0]), float(center_xy[1])
    r_outer = max(max((math.hypot(x - cx, y - cy) for x, y, _z in verts_xyz), default=1e-4), 1e-4)

    buckets: list[list[float]] = [[] for _ in range(n_sectors)]
    all_band_r: list[float] = []
    for x, y, _z in band:
        r = math.hypot(x - cx, y - cy)
        all_band_r.append(r)
        buckets[_sector_index(math.atan2(y - cy, x - cx), n_sectors)].append(r)

    r_outer_p95 = max(_percentil(sorted(all_band_r), 0.95), 1e-4)
    r_in_raw = [_percentil(sorted(rs_s), q_in) if rs_s else None for rs_s in buckets]
    r_out_raw = [_percentil(sorted(rs_s), 0.95) if rs_s else None for rs_s in buckets]
    valid_in = [r for r in r_in_raw if r is not None]
    solid_fallback = bool(valid_in and _mediana(valid_in) < 0.35 * r_outer_p95)
    r_in_eff_raw = [0.85 * r_out_raw[i] if r_out_raw[i] is not None else None for i in range(n_sectors)] if solid_fallback else list(r_in_raw)

    lat_vals, front_vals, back_vals, valid_eff = [], [], [], []
    for i, r_val in enumerate(r_in_eff_raw):
        if r_val is None:
            continue
        valid_eff.append(r_val)
        th = -math.pi + (i + 0.5) * (2.0 * math.pi / float(n_sectors))
        if abs(math.cos(th)) >= 0.5:
            lat_vals.append(r_val)
        if math.sin(th) > 0.5:
            front_vals.append(r_val)
        elif math.sin(th) < -0.5:
            back_vals.append(r_val)

    med_all = _mediana(valid_eff) if valid_eff else 0.5 * min(p_w, p_d)
    piece_rx_in = _mediana(lat_vals) if lat_vals else med_all
    fb_vals = (front_vals + back_vals) if (front_vals and back_vals) else (front_vals or back_vals)
    piece_ry_in = _mediana(fb_vals) if fb_vals else piece_rx_in

    if subtipo == "capacete":
        dome_zs = [float(z) for x, y, z in verts_xyz if math.hypot(x - cx, y - cy) < 0.35 * r_outer and z > z_lo + 0.55 * p_h]
        z_inner_top = min(dome_zs) if dome_zs else (z_hi - 0.015 * p_h)
    else:
        z_inner_top = z_hi

    return {
        "cx": cx, "cy": cy, "z_lo": z_lo, "z_hi": z_hi, "p_w": p_w, "p_d": p_d, "p_h": p_h,
        "r_outer": r_outer, "r_outer_p95": r_outer_p95, "r_in_raw": r_in_raw, "r_in_eff_raw": r_in_eff_raw,
        "r_in": _interpolar_setores_vazios(r_in_eff_raw), "r_out": _interpolar_setores_vazios(r_out_raw),
        "solid_fallback": solid_fallback, "piece_rx_in": max(piece_rx_in, 1e-4),
        "piece_ry_in": max(piece_ry_in, 1e-4), "z_inner_top": z_inner_top,
    }


def _extrair_perfil_cabeca_corpo(corpo_obj, rig_obj, subtipo: str, n_sectors: int = _N_SECTORS) -> dict[str, Any]:
    mw_c = corpo_obj.matrix_world
    c_verts = [mw_c @ v.co for v in corpo_obj.data.vertices]
    c_zs = [v.z for v in c_verts]
    c_min_z, c_max_z = min(c_zs), max(c_zs)
    corpo_h = max(c_max_z - c_min_z, 0.2)
    s_corpo = max(corpo_h / 1.75, 0.5)
    c_cx, c_cy = 0.5 * (min(v.x for v in c_verts) + max(v.x for v in c_verts)), 0.5 * (min(v.y for v in c_verts) + max(v.y for v in c_verts))

    bones = rig_obj.data.bones if (rig_obj is not None and getattr(rig_obj, "type", None) == "ARMATURE") else None
    head_b = (bones.get("Head") or bones.get("head") or bones.get("cabeca")) if bones is not None else None
    if head_b is not None:
        head_h, head_t = rig_obj.matrix_world @ head_b.head_local, rig_obj.matrix_world @ head_b.tail_local
    else:
        head_h, head_t = Vector((c_cx, c_cy, c_max_z - 0.145 * corpo_h)), Vector((c_cx, c_cy, c_max_z))

    eye_zs = [float((rig_obj.matrix_world @ b.head_local).z) for nm in ("Eye.L", "Eye.R") if bones is not None and (b := bones.get(nm)) is not None]
    eye_ys = [float((rig_obj.matrix_world @ b.head_local).y) for nm in ("Eye.L", "Eye.R") if bones is not None and (b := bones.get(nm)) is not None]
    front_sign = (1.0 if (sum(eye_ys) / len(eye_ys)) >= float(head_h.y) else -1.0) if eye_ys else 0.0

    head_verts = [v for v in c_verts if v.z >= head_h.z and math.hypot(v.x - head_h.x, v.y - head_h.y) < 0.24 * s_corpo]
    if len(head_verts) < 12:
        head_verts = [v for v in c_verts if v.z >= (head_h.z - 0.02 * s_corpo) and math.hypot(v.x - head_h.x, v.y - head_h.y) < 0.36 * s_corpo] or [
            v for v in c_verts if v.z >= c_max_z - 0.20 * corpo_h
        ] or c_verts
    head_top_z = max(v.z for v in head_verts)
    skull_h = max(head_top_z - float(head_h.z), 0.10 * s_corpo)
    if (float(head_t.z) - float(head_h.z)) >= 0.75 * skull_h:
        socket_head = head_h + (head_t - head_h) * 0.65
    else:
        # glTF re-imports leaf Head bones with an arbitrary short tail; reconstruct 0.65 socket height from crown top.
        socket_head = Vector((float(head_h.x), float(head_h.y), float(head_h.z) + 0.65 * skull_h))
    eye_z = (sum(eye_zs) / len(eye_zs)) if eye_zs else (float(socket_head.z) - 0.02 * s_corpo)

    if subtipo in ("tiara", "coroa"):
        z_band_lo = float(socket_head.z) - 0.008 * s_corpo
        z_band_hi = min(head_top_z - 0.015 * s_corpo, float(socket_head.z) + (0.055 if subtipo == "tiara" else 0.075) * s_corpo)
    else:
        # Isola crânio/têmporas em capacete para não inflar escala lateral por orelhas pontudas ou rosto inferior.
        z_band_lo = max(float(head_h.z) + 0.03 * s_corpo, eye_z - 0.008 * s_corpo)
        z_band_hi = head_top_z - 0.015 * s_corpo
    if z_band_hi <= z_band_lo + 0.01 * s_corpo:
        z_band_lo = min(z_band_lo, head_top_z - 0.05 * s_corpo)
        z_band_hi = max(z_band_lo + 0.02 * s_corpo, head_top_z - 0.005 * s_corpo)

    band_verts = [v for v in head_verts if z_band_lo <= v.z <= z_band_hi]
    if len(band_verts) < 12:
        band_verts = [v for v in head_verts if (z_band_lo - 0.025 * s_corpo) <= v.z <= (z_band_hi + 0.020 * s_corpo)] or head_verts

    brow_lo, brow_hi = float(socket_head.z) - 0.01 * s_corpo, min(head_top_z - 0.02 * s_corpo, float(socket_head.z) + 0.06 * s_corpo)
    brow_verts = [v for v in head_verts if brow_lo <= v.z <= brow_hi]
    if len(brow_verts) < 4:
        brow_verts = band_verts
    h_cx = 0.5 * (min(v.x for v in brow_verts) + max(v.x for v in brow_verts))
    h_cy = 0.5 * (min(v.y for v in brow_verts) + max(v.y for v in brow_verts))

    sec_rs: list[list[float]] = [[] for _ in range(n_sectors)]
    for v in band_verts:
        dx, dy = v.x - h_cx, v.y - h_cy
        sec_rs[_sector_index(math.atan2(dy, dx), n_sectors)].append(math.hypot(dx, dy))
    raw_head_r = [_percentil(sorted(rs_s), 0.95) if rs_s else None for rs_s in sec_rs]
    r_head_band = _suavizar_perfil_polar(_interpolar_setores_vazios(raw_head_r), harmonicos=3)
    if subtipo == "capacete" and len(band_verts) >= 24:
        xs_b, ys_b = sorted(v.x for v in band_verts), sorted(v.y for v in band_verts)
        head_w = max(_percentil(xs_b, 0.99) - _percentil(xs_b, 0.01), 0.05 * s_corpo)
        head_d = max(_percentil(ys_b, 0.99) - _percentil(ys_b, 0.01), 0.05 * s_corpo)
    else:
        head_w = max(max(v.x for v in band_verts) - min(v.x for v in band_verts), 0.05 * s_corpo)
        head_d = max(max(v.y for v in band_verts) - min(v.y for v in band_verts), 0.05 * s_corpo)
    cheek_ratio = 1.0
    if subtipo == "capacete" and front_sign != 0.0:
        cheek_v = [v for v in head_verts if (float(head_h.z) + 0.03 * s_corpo) <= v.z <= (eye_z - 0.01 * s_corpo) and (v.y - h_cy) * front_sign >= 0.015 * s_corpo]
        if len(cheek_v) >= 12:
            xs_ch = sorted(v.x for v in cheek_v)
            cheek_ratio = _clamp((_percentil(xs_ch, 0.98) - _percentil(xs_ch, 0.02)) / max(head_w, 1e-4), 0.84, 1.0)
    return {
        "h_cx": h_cx, "h_cy": h_cy, "head_w": head_w, "head_d": head_d, "head_top_z": head_top_z,
        "head_h_z": float(head_h.z), "eye_z": eye_z, "socket_head": socket_head, "s_corpo": s_corpo,
        "r_head_band": r_head_band, "front_sign": front_sign, "cheek_ratio": cheek_ratio,
    }


def _atenuacao_apex_capacete(r: float, z: float, z_dome_start: float, h_post: float, r_outer_post: float) -> float:
    if z <= z_dome_start or r >= 0.40 * r_outer_post:
        return 1.0
    tz = _clamp((z - z_dome_start) / max(0.45 * h_post, 1e-4), 0.0, 1.0)
    tr = _clamp((0.40 * r_outer_post - r) / max(0.35 * r_outer_post, 1e-4), 0.0, 1.0)
    return 1.0 - (tz * tz * (3.0 - 2.0 * tz)) * (tr * tr * (3.0 - 2.0 * tr))


def _aplicar_guarda_bvh_cabeca(
    peca_obj, corpo_obj, subtipo: str, h_cx: float, h_cy: float,
    head_h_z: float, eye_z: float, s_corpo: float, folga_eff: float, n_sectors: int = _N_SECTORS,
) -> float:
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    try:
        for _ in range(2):
            push_z_dome, push_r_lo, push_r_hi = 0.0, [0.0] * n_sectors, [0.0] * n_sectors
            for v in peca_obj.data.vertices:
                loc, norm, _idx, _dist = bvh_c.find_nearest(v.co)
                if loc is None or norm is None or float(loc.z) < head_h_z - 0.02 * s_corpo:
                    continue
                sd = float((v.co - loc).dot(norm))
                if sd >= folga_eff:
                    continue
                req = folga_eff - sd
                if subtipo == "capacete" and float(norm.z) > 0.7:
                    push_z_dome = max(push_z_dome, req)
                    continue
                dx, dy = v.co.x - h_cx, v.co.y - h_cy
                r = math.hypot(dx, dy)
                if r <= 1e-6:
                    continue
                dot_xy = (dx / r) * float(norm.x) + (dy / r) * float(norm.y)
                if sd < 0.0 or dot_xy > 0.10:
                    gain = (req / max(dot_xy, 0.45)) if dot_xy > 0.10 else req
                    sec = _sector_index(math.atan2(dy, dx), n_sectors)
                    alvo_pr = push_r_lo if (subtipo == "capacete" and v.co.z < eye_z) else push_r_hi
                    alvo_pr[sec] = max(alvo_pr[sec], min(gain, req * 1.6))
                    if subtipo != "capacete":
                        push_r_lo[sec] = push_r_hi[sec]

            if push_z_dome <= 1e-6 and max(push_r_lo) <= 1e-6 and max(push_r_hi) <= 1e-6:
                break
            if push_z_dome > 1e-6:
                zs_c = [v.co.z for v in peca_obj.data.vertices]
                z_lo_c, z_hi_c = min(zs_c), max(zs_c)
                z_brow = max(eye_z, z_lo_c + 0.35 * max(z_hi_c - z_lo_c, 1e-4))
                span_up = max(z_hi_c - z_brow, 1e-4)
                for v in peca_obj.data.vertices:
                    v.co.z += push_z_dome * _clamp((v.co.z - z_brow) / span_up, 0.0, 1.0)
            if max(push_r_lo) > 1e-6 or max(push_r_hi) > 1e-6:
                passos_pr = 2 if subtipo == "capacete" else 3
                def _suavizar_push(pr: list[float], passos: int) -> list[float]:
                    ps = list(pr)
                    for _s in range(passos):
                        ps = [max(pr[i], 0.25 * ps[(i - 1) % n_sectors] + 0.50 * ps[i] + 0.25 * ps[(i + 1) % n_sectors]) for i in range(n_sectors)]
                    return ps
                plo_s, phi_s = _suavizar_push(push_r_lo, passos_pr), _suavizar_push(push_r_hi, passos_pr)
                zs_r = [v.co.z for v in peca_obj.data.vertices]
                z_lo_r, z_hi_r = min(zs_r), max(zs_r)
                h_r = max(z_hi_r - z_lo_r, 1e-4)
                z_dome_s, r_out_r = z_lo_r + 0.55 * h_r, max((math.hypot(v.co.x - h_cx, v.co.y - h_cy) for v in peca_obj.data.vertices), default=1e-4)
                for v in peca_obj.data.vertices:
                    dx, dy = v.co.x - h_cx, v.co.y - h_cy
                    r = math.hypot(dx, dy)
                    if r <= 1e-6:
                        continue
                    th = math.atan2(dy, dx)
                    t_z = _smoothstep((v.co.z - (eye_z - 0.025 * s_corpo)) / max(0.040 * s_corpo, 1e-4)) if subtipo == "capacete" else 1.0
                    shift = (1.0 - t_z) * _eval_polar_linear(plo_s, th) + t_z * _eval_polar_linear(phi_s, th)
                    if subtipo == "capacete":
                        shift *= _atenuacao_apex_capacete(r, v.co.z, z_dome_s, h_r, r_out_r)
                    if shift > 0.0:
                        v.co.x += (dx / r) * shift
                        v.co.y += (dy / r) * shift

        peca_obj.data.update()
        pts_pos = _amostrar_vertices_mundo(peca_obj, max_verts=2000)
        return min((res[3] for p in pts_pos if (res := bvh_c.find_nearest(p))[0] is not None), default=0.0)
    finally:
        bm_c.free()


def posicionar_e_moldar_elmo(
    peca_obj, corpo_obj=None, rig_obj=None, *, folga_m: float | None = None,
    subtipo_elmo: str = "auto", cabeca_ref_m: Sequence[float] | None = None,
    escala_saida: float = 1.0, manter_pivo_socket: bool = True, somente_se_fora_faixa: bool = False,
) -> dict[str, Any]:
    """Ajusta escala oval, contorno polar suave, guarda BVH craniana e pivo Socket_Head para elmos/coroas/tiaras."""
    _exigir_bpy()
    if peca_obj is None or not peca_obj.data.vertices:
        return {"aplicado": False, "motivo": "malha_vazia"}
    if corpo_obj is not None and not corpo_obj.data.vertices:
        return {"aplicado": False, "motivo": "corpo_vazio"}

    _aplicar_identidade_peca(peca_obj)
    verts_xyz = [(float(v.co.x), float(v.co.y), float(v.co.z)) for v in peca_obj.data.vertices]
    subtipo = _normalizar_subtipo(subtipo_elmo)
    if subtipo == "auto":
        subtipo = _detectar_subtipo_elmo(verts_xyz)

    cav = _medir_cavidade_elmo(verts_xyz, subtipo, n_sectors=_N_SECTORS)
    piece_rx_in, piece_ry_in = cav["piece_rx_in"], cav["piece_ry_in"]

    if corpo_obj is not None:
        hi = _extrair_perfil_cabeca_corpo(corpo_obj, rig_obj, subtipo, n_sectors=_N_SECTORS)
        h_cx, h_cy, head_w, head_d = hi["h_cx"], hi["h_cy"], hi["head_w"], hi["head_d"]
        r_head_band, s_scale = hi["r_head_band"], hi["s_corpo"]
        socket_head, head_top_z, head_h_z, eye_z = hi["socket_head"], hi["head_top_z"], hi["head_h_z"], hi["eye_z"]
        front_sign, cheek_ratio = float(hi["front_sign"]), float(hi["cheek_ratio"])
    else:
        s_u = float(escala_saida) if float(escala_saida) > 1.5 else 1.0
        has_ref = cabeca_ref_m is not None and len(cabeca_ref_m) >= 2
        head_w = (float(cabeca_ref_m[0]) if has_ref else 0.195) * s_u  # type: ignore[index]
        head_d = (float(cabeca_ref_m[1]) if has_ref else 0.225) * s_u  # type: ignore[index]
        if somente_se_fora_faixa and (0.155 * s_u <= 2.0 * piece_rx_in <= 0.235 * s_u and 0.175 * s_u <= 2.0 * piece_ry_in <= 0.265 * s_u):
            return {
                "aplicado": False, "motivo": "dentro_faixa_cranial", "subtipo": subtipo,
                "cavidade_xy_m": [round(2.0 * piece_rx_in, 4), round(2.0 * piece_ry_in, 4)],
            }
        a_ax, b_ax = max(0.5 * head_w, 1e-4), max(0.5 * head_d, 1e-4)
        r_head_band = [
            1.0 / max(math.hypot(math.cos(t) / a_ax, math.sin(t) / b_ax), 1e-4)
            for i in range(_N_SECTORS) for t in (-math.pi + (i + 0.5) * (2.0 * math.pi / float(_N_SECTORS)),)
        ]
        h_cx, h_cy, s_scale, socket_head, head_top_z, head_h_z, eye_z, front_sign, cheek_ratio = 0.0, 0.0, s_u, None, 0.0, 0.0, 0.0, 0.0, 1.0

    folga_eff = max(float(folga_m), 0.002) if folga_m is not None else ((0.004 if subtipo in ("tiara", "coroa") else 0.010) * s_scale)
    sx = _clamp((0.5 * head_w + folga_eff) / max(piece_rx_in, 1e-4), 0.45, 1.65)
    sy = _clamp((0.5 * head_d + folga_eff) / max(piece_ry_in, 1e-4), 0.45, 1.65)
    sz_xy = math.sqrt(sx * sy)
    if subtipo in ("tiara", "coroa"):
        sz = _clamp(sz_xy, 0.72, 1.12)
    elif corpo_obj is not None:
        inner_h = max(cav["z_inner_top"] - cav["z_lo"], 0.3 * cav["p_h"])
        req_h = (head_top_z + folga_eff) - max(head_h_z + 0.02 * s_scale, eye_z - 0.06 * s_scale)
        sz = _clamp(0.5 * sz_xy + 0.5 * max(sz_xy, req_h / max(inner_h, 1e-4)), 0.65, 1.18)
    else:
        sz = _clamp(sz_xy, 0.72, 1.18)

    px_c, py_c = cav["cx"], cav["cy"]
    z_ref_piece = cav["z_inner_top"] if (corpo_obj is not None and subtipo == "capacete") else cav["z_lo"]
    z_seat = ((head_top_z + folga_eff) if subtipo == "capacete" else float(socket_head.z)) if corpo_obj is not None else cav["z_lo"]
    for v in peca_obj.data.vertices:
        v.co.x, v.co.y, v.co.z = h_cx + (v.co.x - px_c) * sx, h_cy + (v.co.y - py_c) * sy, z_seat + (v.co.z - z_ref_piece) * sz

    verts_post = [(float(v.co.x), float(v.co.y), float(v.co.z)) for v in peca_obj.data.vertices]
    cav2 = _medir_cavidade_elmo(verts_post, subtipo, n_sectors=_N_SECTORS, center_xy=(h_cx, h_cy))
    r_in_band = _medir_banda_polar(verts_post, h_cx, h_cy, eye_z - 0.010 * s_scale, eye_z + 0.045 * s_scale, 0.25, _N_SECTORS) if (subtipo == "capacete" and corpo_obj is not None and not cav2["solid_fallback"]) else []
    r_ref_in = r_in_band if sum(1 for x in r_in_band if x is not None) >= 4 else cav2["r_in_eff_raw"]
    dr_lo_lim, dr_hi_lim = (-0.035 * s_scale, 0.025 * s_scale) if subtipo == "capacete" else (-0.025 * s_scale, 0.030 * s_scale)
    raw_dr = [_clamp((r_head_band[i] + folga_eff) - rc, dr_lo_lim, dr_hi_lim) if rc is not None else None for i, rc in enumerate(r_ref_in)]
    dr_smooth = _suavizar_perfil_polar(_interpolar_setores_vazios(raw_dr), harmonicos=3)
    z_dome_start, r_outer_post = cav2["z_lo"] + 0.55 * cav2["p_h"], cav2["r_outer"]
    for v in peca_obj.data.vertices:
        dx, dy = v.co.x - h_cx, v.co.y - h_cy
        r = math.hypot(dx, dy)
        if r <= 1e-6:
            continue
        dr_v = _eval_polar_linear(dr_smooth, math.atan2(dy, dx))
        if subtipo == "capacete":
            dr_v *= _atenuacao_apex_capacete(r, v.co.z, z_dome_start, cav2["p_h"], r_outer_post)
        v.co.x += (dx / r) * dr_v
        v.co.y += (dy / r) * dr_v
    if subtipo == "capacete" and corpo_obj is not None and cheek_ratio < 0.98 and front_sign != 0.0:
        # Aproxima protetores de bochecha lateralmente sem afetar o crânio ou a abertura frontal.
        for v in peca_obj.data.vertices:
            w_z = 1.0 - _smoothstep((v.co.z - (eye_z - 0.055 * s_scale)) / max(0.065 * s_scale, 1e-4))
            w_f = _smoothstep(((v.co.y - h_cy) * front_sign + 0.015 * s_scale) / max(0.045 * s_scale, 1e-4))
            if (w_lat := w_z * w_f) > 1e-4:
                v.co.x = h_cx + (v.co.x - h_cx) * (1.0 - w_lat * (1.0 - cheek_ratio))

    peca_obj.data.update()
    dist_final = _aplicar_guarda_bvh_cabeca(peca_obj, corpo_obj, subtipo, h_cx, h_cy, head_h_z, eye_z, s_scale, folga_eff, _N_SECTORS) if corpo_obj is not None else 0.0
    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    if corpo_obj is not None and manter_pivo_socket and socket_head is not None:
        for v in peca_obj.data.vertices:
            v.co -= socket_head
        peca_obj.data.update()

    out: dict[str, Any] = {
        "aplicado": True, "modo": "corpo_anatomico" if corpo_obj is not None else "generico_faixa",
        "subtipo": subtipo, "folga_m": round(float(folga_eff), 6),
        "escala_aplicada": [round(float(sx), 4), round(float(sy), 4), round(float(sz), 4)],
        "cabeca_xy_m": [round(float(head_w), 4), round(float(head_d), 4)],
        "cavidade_xy_antes_m": [round(2.0 * float(piece_rx_in), 4), round(2.0 * float(piece_ry_in), 4)],
        "pivo_socket": bool(corpo_obj is not None and manter_pivo_socket), "nao_manifold": int(nao_manifold),
    }
    if corpo_obj is not None:
        out["distancia_min_m"] = round(float(dist_final), 6)
        out["socket_head_m"] = [round(float(socket_head.x), 5), round(float(socket_head.y), 5), round(float(socket_head.z), 5)]
    return out
