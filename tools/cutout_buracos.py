"""Cutout buracos."""

from __future__ import annotations

import math
import statistics
from collections import deque
from collections.abc import Sequence
from typing import Any
from PIL import Image
try:  # noqa: SIM105 - opcional no nucleo .venv sem numpy/cv2
    import cv2
    import numpy as np

    _TEM_CV2 = True
except ImportError:
    cv2, np, _TEM_CV2 = None, None, False



def _percentil_lista(valores: list[float], p: float) -> float:
    if not valores:
        return 0.0
    ord_v = sorted(valores)
    pos = (len(ord_v) - 1) * max(0.0, min(1.0, p))
    lo, hi = int(pos), min(len(ord_v) - 1, int(pos) + 1)
    return ord_v[lo] * (1.0 - (pos - lo)) + ord_v[hi] * (pos - lo)


def _indices_borda(w: int, h: int) -> list[int]:
    return [*(y * w + x for x in range(w) for y in (0, h - 1)), *(y * w + x for y in range(h) for x in (0, w - 1))]


def _border_p90_e_dists(raw: bytes | bytearray, w: int, h: int, bg_rgb: tuple[float, float, float]) -> tuple[list[int], float]:
    br, bg_g, bb = bg_rgb
    bordas = _indices_borda(w, h)
    dists_b = [((raw[i * 4] - br) ** 2 + (raw[i * 4 + 1] - bg_g) ** 2 + (raw[i * 4 + 2] - bb) ** 2) ** 0.5 for i in bordas]
    return bordas, _percentil_lista(dists_b, 0.90)


def _limpar_bolsos_pil(
    rec_raw: bytearray, orig_raw: bytes, w: int, h: int, bg3: tuple[float, float, float],
    lim_core: float, lim_bridge: float, max_comp_frac: float,
) -> tuple[bytearray, int] | None:
    br, bg_g, bb = bg3
    drg_b, dgb_b, drb_b = br - bg_g, bg_g - bb, br - bb
    lim_c2, lim_b2 = lim_core * lim_core, lim_bridge * lim_bridge
    n = w * h
    ext = bytearray(n)
    fg_area = 0
    for i in range(n):
        if rec_raw[i * 4 + 3] < 160:
            ext[i] = 1
        else:
            fg_area += 1
    if fg_area <= 0:
        return None
    core = bytearray(n)
    bridge_cand = bytearray(n)
    for i in range(n):
        if ext[i]:
            continue
        o = i * 4
        r, g, b = orig_raw[o], orig_raw[o + 1], orig_raw[o + 2]
        d2 = (r - br) ** 2 + (g - bg_g) ** 2 + (b - bb) ** 2
        ch = max(abs((r - g) - drg_b), abs((g - b) - dgb_b), abs((r - b) - drb_b))
        if d2 <= lim_c2 and ch <= 14.0:
            core[i] = 1
        elif d2 <= lim_b2 and ch <= 18.0:
            bridge_cand[i] = 1

    def _has_nb(buf: bytearray, x: int, y: int, rad: int) -> bool:
        for ny in range(max(0, y - rad), min(h, y + rad + 1)):
            row = ny * w
            for nx in range(max(0, x - rad), min(w, x + rad + 1)):
                if buf[row + nx]:
                    return True
        return False

    cand = bytearray(core)
    for i in range(n):
        if bridge_cand[i] and _has_nb(ext, i % w, i // w, 1) and _has_nb(core, i % w, i // w, 1):
            cand[i] = 1

    max_area = max_comp_frac * float(fg_area)
    vis = bytearray(n)
    erased = 0
    for i in range(n):
        if not cand[i] or vis[i]:
            continue
        vis[i] = 1
        comp = [i]
        q: deque[int] = deque([i])
        touches_ext = False
        while q:
            cur = q.popleft()
            cx, cy = cur % w, cur // w
            if not touches_ext and _has_nb(ext, cx, cy, 2):
                touches_ext = True
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    ni = ny * w + nx
                    if cand[ni] and not vis[ni]:
                        vis[ni] = 1
                        q.append(ni)
                        comp.append(ni)
        if touches_ext and float(len(comp)) <= max_area:
            erased += len(comp)
            for pi in comp:
                rec_raw[pi * 4 : pi * 4 + 4] = b"\x00\x00\x00\x00"
    return (rec_raw, erased) if erased > 0 else None


def limpar_bolsos_fundo_borda(
    recorte: Image.Image,
    rgba_orig: Image.Image,
    bg_rgb: Sequence[float],
    *,
    max_border_p90: float = 16.0,
    max_comp_frac: float = 0.015,
) -> tuple[Image.Image, int]:
    """Remove pequenos bolsos de fundo neutro (ex. vaos entre dedos) adjacentes a borda alpha=0."""
    rec = recorte.convert("RGBA")
    orig = rgba_orig.convert("RGBA")
    w, h = rec.size
    if orig.size != (w, h) or w < 8 or h < 8 or max_comp_frac <= 0.0:
        return recorte, 0
    bg3 = (float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2]))
    orig_bytes = orig.tobytes()
    _, p90 = _border_p90_e_dists(orig_bytes, w, h, bg3)
    if p90 >= max_border_p90:
        return recorte, 0

    lim_core = max(26.0, p90 + 14.0)
    lim_bridge = max(38.0, p90 + 22.0)
    if _TEM_CV2:
        rec_arr = np.array(rec)
        orig_rgb = np.array(orig)[:, :, :3].astype(np.float32)
        bg_arr = np.array(bg3, dtype=np.float32)
        ext = rec_arr[:, :, 3] < 160
        fg_area = int(np.count_nonzero(~ext))
        if fg_area <= 0:
            return recorte, 0
        dist = np.linalg.norm(orig_rgb - bg_arr, axis=2)
        drg = np.abs((orig_rgb[:, :, 0] - orig_rgb[:, :, 1]) - (bg_arr[0] - bg_arr[1]))
        dgb = np.abs((orig_rgb[:, :, 1] - orig_rgb[:, :, 2]) - (bg_arr[1] - bg_arr[2]))
        drb = np.abs((orig_rgb[:, :, 0] - orig_rgb[:, :, 2]) - (bg_arr[0] - bg_arr[2]))
        chroma = np.maximum(np.maximum(drg, dgb), drb)
        core = (~ext) & (dist <= lim_core) & (chroma <= 14.0)
        ext_u8 = ext.astype(np.uint8)
        ext_d1 = cv2.dilate(ext_u8, np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
        ext_d2 = cv2.dilate(ext_u8, np.ones((5, 5), dtype=np.uint8), iterations=1) > 0
        core_d1 = cv2.dilate(core.astype(np.uint8), np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
        bridge = (~ext) & (dist <= lim_bridge) & (chroma <= 18.0) & ext_d1 & core_d1
        cand = core | bridge
        if not np.any(cand):
            return recorte, 0
        n_lab, labels, stats, _ = cv2.connectedComponentsWithStats(cand.astype(np.uint8), connectivity=4)
        if n_lab <= 1:
            return recorte, 0
        max_area = max_comp_frac * float(fg_area)
        areas = stats[:, cv2.CC_STAT_AREA].astype(np.float64)
        touch_ids = np.unique(labels[(labels > 0) & ext_d2])
        erase_ids = touch_ids[(areas[touch_ids] > 0) & (areas[touch_ids] <= max_area)]
        if len(erase_ids) == 0:
            return recorte, 0
        erase_mask = np.isin(labels, erase_ids)
        rec_arr[erase_mask] = 0
        return Image.fromarray(rec_arr, mode="RGBA"), int(np.count_nonzero(erase_mask))

    res_pil = _limpar_bolsos_pil(bytearray(rec.tobytes()), orig_bytes, w, h, bg3, lim_core, lim_bridge, max_comp_frac)
    if res_pil is None:
        return recorte, 0
    raw_out, erased = res_pil
    return Image.frombytes("RGBA", (w, h), bytes(raw_out)), erased


def avaliar_qualidade_fast_studio(
    recorte: Image.Image, bg_rgb: tuple[float, float, float]
) -> dict[str, Any]:
    """Detecta borda clara residual (fringe) e sombra de piso no recorte fast_studio."""
    rgba = recorte.convert("RGBA")
    w, h = rgba.size
    if w <= 0 or h <= 0:
        return {
            "ok": False, "border_bright_frac": 0.0, "bottom_10pct_width_ratio": 0.0,
            "bottom_shadow_detected": False, "motivo": "silhueta_vazia",
        }
    raw = rgba.tobytes()
    alphas = raw[3::4]
    a_lim = 160 if max(alphas) >= 160 else 24
    fg = [a >= a_lim for a in alphas]
    fg_idxs = [i for i, v in enumerate(fg) if v]
    if not fg_idxs:
        return {
            "ok": False, "border_bright_frac": 0.0, "bottom_10pct_width_ratio": 0.0,
            "bottom_shadow_detected": False, "motivo": "silhueta_vazia",
        }

    br, bg_g, bb = float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2])
    bg_is_bright = (0.299 * br + 0.587 * bg_g + 0.114 * bb) >= 180.0
    border_total = border_bright = 0
    for idx in fg_idxs:
        x, y = idx % w, idx // w
        if x == 0 or x == w - 1 or y == 0 or y == h - 1 or not (
            fg[idx - 1] and fg[idx + 1] and fg[idx - w] and fg[idx + w]
        ):
            border_total += 1
            o = idx * 4
            r, g, b = raw[o], raw[o + 1], raw[o + 2]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            spread = max(r, g, b) - min(r, g, b)
            dist_bg = math.sqrt((r - br) ** 2 + (g - bg_g) ** 2 + (b - bb) ** 2)
            if (lum >= 225.0 and spread <= 25) or (bg_is_bright and dist_bg < 35.0):
                border_bright += 1

    border_bright_frac = border_bright / float(max(border_total, 1))
    xs_all = [i % w for i in fg_idxs]
    ys_all = [i // w for i in fg_idxs]
    x_min, x_max = min(xs_all), max(xs_all)
    y_min, y_max = min(ys_all), max(ys_all)
    fg_w, fg_h = max(1, x_max - x_min + 1), max(1, y_max - y_min + 1)

    por_linha: dict[int, list[int]] = {}
    for i in fg_idxs:
        por_linha.setdefault(i // w, []).append(i % w)

    mid_widths: list[float] = []
    mid_x0s: list[float] = []
    mid_x1s: list[float] = []
    bot_widths: list[float] = []
    bot_pixels: list[tuple[int, int]] = []
    for y in range(y_min, y_max + 1):
        norm_y = (y - y_min) / float(max(fg_h - 1, 1)) if fg_h > 1 else 0.5
        rxs = por_linha.get(y)
        span = float(max(rxs) - min(rxs) + 1) if rxs else 0.0
        if 0.70 <= norm_y <= 0.88:
            mid_widths.append(span)
            if rxs:
                mid_x0s.append(float(min(rxs)))
                mid_x1s.append(float(max(rxs)))
        if norm_y >= 0.90 and rxs:
            bot_widths.append(span)
            for rx in rxs:
                bot_pixels.append((rx, y * w + rx))

    mid_lower_width = float(statistics.median(mid_widths)) if mid_widths else float(fg_w)
    bot_width = _percentil_lista(bot_widths, 0.85) if bot_widths else 0.0
    bottom_10pct_width_ratio = bot_width / float(fg_w)
    geom_wide = (
        (bot_width >= 1.35 * mid_lower_width and bot_width > mid_lower_width + 2.0)
        or (bottom_10pct_width_ratio >= 0.80 and (mid_lower_width / float(fg_w)) <= 0.65)
    )

    mid_x0 = int(statistics.median(mid_x0s)) if mid_x0s else None
    mid_x1 = int(statistics.median(mid_x1s)) if mid_x1s else None
    all_shadow = excess_total = excess_shadow = 0
    for rx, pi in bot_pixels:
        o = pi * 4
        r, g, b = raw[o], raw[o + 1], raw[o + 2]
        eh_sombra = (max(r, g, b) - min(r, g, b)) <= 30 and (0.299 * r + 0.587 * g + 0.114 * b) <= 215.0
        if eh_sombra:
            all_shadow += 1
        if mid_x0 is None or mid_x1 is None or rx < mid_x0 or rx > mid_x1:
            excess_total += 1
            if eh_sombra:
                excess_shadow += 1

    frac_all = all_shadow / float(max(len(bot_pixels), 1))
    frac_excess = excess_shadow / float(max(excess_total, 1))
    predom_sombra = (frac_all >= 0.55) or (excess_total >= max(4, int(0.25 * len(bot_pixels))) and frac_excess >= 0.60)
    bottom_shadow_detected = bool(fg_h >= 12 and bot_pixels and geom_wide and predom_sombra)

    fringe_falhou = border_bright_frac > 0.025
    if fringe_falhou and bottom_shadow_detected:
        motivo: str | None = "borda_clara_e_sombra_base"
    elif fringe_falhou:
        motivo = "borda_clara_fringe"
    elif bottom_shadow_detected:
        motivo = "sombra_base_detectada"
    else:
        motivo = None

    return {
        "ok": motivo is None,
        "border_bright_frac": round(border_bright_frac, 6),
        "bottom_10pct_width_ratio": round(bottom_10pct_width_ratio, 4),
        "bottom_shadow_detected": bottom_shadow_detected,
        "motivo": motivo,
    }


def preencher_micro_buracos_internos(
    recorte: Image.Image, rgba_orig: Image.Image, max_hole_frac: float = 0.02
) -> tuple[Image.Image, int]:
    """Preenche micro-buracos transparentes internos (< ``max_hole_frac`` do foreground) via 4-flood-fill de bordas."""
    rec = recorte.convert("RGBA")
    orig = rgba_orig.convert("RGBA")
    w, h = rec.size
    if w <= 0 or h <= 0 or max_hole_frac <= 0.0:
        return rec, 0

    mesmo_tam = orig.size == rec.size
    if _TEM_CV2:
        arr = np.array(rec)
        alpha = arr[:, :, 3]
        fg_area = int(np.count_nonzero(alpha >= 160))
        if fg_area <= 0:
            return rec, 0
        lim_area = max_hole_frac * float(fg_area)
        trans = (alpha < 160).astype(np.uint8)
        n_lab, labels, stats, _ = cv2.connectedComponentsWithStats(trans, connectivity=4)
        if n_lab <= 1:
            return rec, 0
        borda_ids = set(np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])).tolist())
        orig_arr = np.array(orig) if mesmo_tam else None
        fill_mask = np.zeros((h, w), dtype=bool)
        preenchidos = 0
        for cid in range(1, n_lab):
            if cid in borda_ids:
                continue
            if float(stats[cid, cv2.CC_STAT_AREA]) < lim_area:
                fill_mask |= labels == cid
                preenchidos += 1
        if preenchidos == 0:
            return rec, 0
        if orig_arr is not None:
            arr[fill_mask, :3] = orig_arr[fill_mask, :3]
        arr[fill_mask, 3] = 255
        return Image.fromarray(arr, mode="RGBA"), preenchidos

    raw = bytearray(rec.tobytes())
    orig_raw = orig.tobytes() if mesmo_tam else None
    n = w * h
    trans_pil = [raw[i * 4 + 3] < 160 for i in range(n)]
    fg_area = n - sum(1 for v in trans_pil if v)
    if fg_area <= 0:
        return rec, 0
    lim_area = max_hole_frac * float(fg_area)

    visitado = bytearray(n)
    fila: deque[int] = deque()
    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if trans_pil[idx] and not visitado[idx]:
                visitado[idx] = 1
                fila.append(idx)
    for y in range(h):
        for x in (0, w - 1):
            idx = y * w + x
            if trans_pil[idx] and not visitado[idx]:
                visitado[idx] = 1
                fila.append(idx)

    def _bfs(inicio: int) -> list[int]:
        comp = [inicio]
        q = deque([inicio])
        while q:
            cur = q.popleft()
            cx, cy = cur % w, cur // w
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    ni = ny * w + nx
                    if trans_pil[ni] and not visitado[ni]:
                        visitado[ni] = 1
                        q.append(ni)
                        comp.append(ni)
        return comp

    while fila:
        cur = fila.popleft()
        cx, cy = cur % w, cur // w
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                ni = ny * w + nx
                if trans_pil[ni] and not visitado[ni]:
                    visitado[ni] = 1
                    fila.append(ni)

    preenchidos = 0
    for i in range(n):
        if trans_pil[i] and not visitado[i]:
            visitado[i] = 1
            comp = _bfs(i)
            if float(len(comp)) < lim_area:
                preenchidos += 1
                for pi in comp:
                    o = pi * 4
                    if orig_raw is not None:
                        raw[o : o + 3] = orig_raw[o : o + 3]
                    raw[o + 3] = 255
    return (Image.frombytes("RGBA", (w, h), bytes(raw)) if preenchidos else rec), preenchidos
