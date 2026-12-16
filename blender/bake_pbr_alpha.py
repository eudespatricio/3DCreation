"""Bake pbr alpha."""

from __future__ import annotations

import importlib
from array import array
try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]



def _srgb_to_linear_val(c: float) -> float:
    c = 0.0 if c < 0.0 else (1.0 if c > 1.0 else c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb_val(c: float) -> float:
    c = 0.0 if c < 0.0 else (1.0 if c > 1.0 else c)
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def _srgb_to_linear_np(arr):
    c = np.clip(arr, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb_np(arr):
    c = np.clip(arr, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def _erodir_fg_3x3_np(fg):
    pad = np.pad(fg, 1, mode="edge")
    res = fg.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy != 0 or dx != 0:
                res &= pad[1 + dy : 1 + dy + fg.shape[0], 1 + dx : 1 + dx + fg.shape[1]]
    return res


def _erodir_suavizar_alpha_vista_buf(
    rgba_buf, w: int, h: int, *, erode_px: int = 2, feather_px: int = 4
):
    """Erode a borda de cutout e suaviza (smoothstep) o alpha interno para evitar franja na projecao."""
    if w <= 0 or h <= 0:
        return rgba_buf
    er_n, ft_n = max(0, int(erode_px)), max(0, int(feather_px))
    if er_n == 0 and ft_n == 0:
        return rgba_buf

    if np is not None:
        arr = np.asarray(rgba_buf, dtype=np.float32).reshape(h, w, 4).copy()
        alpha_orig = np.clip(arr[:, :, 3], 0.0, 1.0)
        fg = alpha_orig >= 0.95
        if np.any(fg) and not np.all(fg):
            for _ in range(er_n):
                fg = _erodir_fg_3x3_np(fg)
                if not np.any(fg):
                    break
            if ft_n > 0 and np.any(fg):
                dist = np.zeros((h, w), dtype=np.float32)
                cur = fg.copy()
                for passo in range(1, ft_n + 1):
                    nxt = _erodir_fg_3x3_np(cur)
                    borda = cur & (~nxt)
                    if np.any(borda):
                        dist[borda] = float(passo)
                    cur = nxt
                    if not np.any(cur):
                        break
                if np.any(cur):
                    dist[cur] = float(ft_n + 1)
                t = np.clip(dist / float(ft_n + 1), 0.0, 1.0)
                soft_a = t * t * (3.0 - 2.0 * t)
                arr[:, :, 3] = np.where(fg, np.minimum(alpha_orig, soft_a), 0.0)
            else:
                arr[:, :, 3] = np.where(fg, alpha_orig, 0.0)
        else:
            arr[:, :, 3] = alpha_orig
        if isinstance(rgba_buf, np.ndarray):
            out = rgba_buf.copy()
            out[...] = arr.reshape(rgba_buf.shape).astype(rgba_buf.dtype, copy=False)
            return out
        if isinstance(rgba_buf, array):
            out_a = array("f")
            out_a.frombytes(np.ascontiguousarray(arr, dtype=np.float32).tobytes())
            return out_a
        return arr.ravel().tolist()

    n_px = w * h
    alpha_orig = [max(0.0, min(1.0, float(rgba_buf[i * 4 + 3]))) for i in range(n_px)]
    fg = [a >= 0.95 for a in alpha_orig]
    if not any(fg) or all(fg):
        return list(rgba_buf) if isinstance(rgba_buf, list) else array("f", rgba_buf)

    def _erode_py(mask: list[bool]) -> list[bool]:
        out = [False] * n_px
        for y in range(h):
            for x in range(w):
                idx = y * w + x
                if not mask[idx]:
                    continue
                ok = True
                for dy in (-1, 0, 1):
                    row = min(h - 1, max(0, y + dy)) * w
                    for dx in (-1, 0, 1):
                        if not mask[row + min(w - 1, max(0, x + dx))]:
                            ok = False
                            break
                    if not ok:
                        break
                out[idx] = ok
        return out

    for _ in range(er_n):
        fg = _erode_py(fg)
        if not any(fg):
            break
    soft = [1.0 if m else 0.0 for m in fg]
    if ft_n > 0 and any(fg):
        dist = [0.0] * n_px
        cur = list(fg)
        for passo in range(1, ft_n + 1):
            nxt = _erode_py(cur)
            any_cur = False
            for idx in range(n_px):
                if cur[idx] and not nxt[idx]:
                    dist[idx] = float(passo)
                if nxt[idx]:
                    any_cur = True
            cur = nxt
            if not any_cur:
                break
        for idx in range(n_px):
            if cur[idx]:
                dist[idx] = float(ft_n + 1)
            t = max(0.0, min(1.0, dist[idx] / float(ft_n + 1)))
            soft[idx] = t * t * (3.0 - 2.0 * t)
    out_buf = array("f", rgba_buf) if isinstance(rgba_buf, array) else list(rgba_buf)
    for idx in range(n_px):
        out_buf[idx * 4 + 3] = min(alpha_orig[idx], soft[idx]) if fg[idx] else 0.0
    return out_buf
