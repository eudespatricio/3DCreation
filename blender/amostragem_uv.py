"""Interpola por faixas para limitar arrays temporários, preservando a precisão."""

import importlib


def bilinear(arr, u, v):
    np = importlib.import_module("numpy")
    if getattr(u, "ndim", 0) != 2 or u.shape != getattr(v, "shape", ()) or u.size <= 262144:
        return _faixa(np, arr, u, v)
    passo = max(1, 262144 // u.shape[1])
    inicio = _faixa(np, arr, u[:passo], v[:passo])
    out = np.empty((len(u), *inicio.shape[1:]), dtype=inicio.dtype)
    out[:passo] = inicio
    for i in range(passo, len(u), passo):
        fatia = slice(i, i + passo)
        out[fatia] = _faixa(np, arr, u[fatia], v[fatia])
    return out


def _faixa(np, arr, u, v):
    h, w = arr.shape[:2]
    x = np.clip(u, 0.0, 1.0) * max(w - 1, 1)
    y = np.clip(v, 0.0, 1.0) * max(h - 1, 1)
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    return (arr[y0, x0] * (1.0 - fx) + arr[y0, x1] * fx) * (1.0 - fy) + (arr[y1, x0] * (1.0 - fx) + arr[y1, x1] * fx) * fy


def _amostrar_reg(src, reg: dict, um, vm):
    np = importlib.import_module("numpy")
    u0, u1, v0, v1, (rx0, rx1), (rz0, rz1) = *reg["src_bbox"], reg["region_x"], reg["region_z"]
    us = u0 + (0.5 + reg["su"] * ((um - rx0) / max(rx1 - rx0, 1e-5) - 0.5) + reg["du"]) * (u1 - u0)
    vs = v0 + (0.5 + reg["sv"] * ((vm - rz0) / max(rz1 - rz0, 1e-5) - 0.5) + reg["dv"]) * (v1 - v0)
    s = bilinear(src, us, vs)
    s[:, :, 3] *= ((us >= 0.0) & (us <= 1.0) & (vs >= 0.0) & (vs <= 1.0)).astype(np.float32)
    return s


def _misturar(proj_rgb, proj_w, rgb, w, base, valid, s: float = 0.30):
    np = importlib.import_module("numpy")
    m = valid & (w > 0.15) & (w < 0.78)
    if int(np.count_nonzero(m)) >= 200:
        g = np.clip(base[m].mean(axis=0) / np.maximum(rgb[m].mean(axis=0), 0.05), 0.85, 1.18)
        rgb = np.clip(rgb * (1.0 + s * (g - 1.0))[None, None, :], 0.0, 1.0)
    return proj_rgb * (1.0 - w[..., None]) + rgb * w[..., None], np.maximum(proj_w, w)


def erodir_alpha_px(alpha_2d, px: int):
    """Erosao morfologica 2D de ``alpha_2d`` por ``px`` pixels usando minimo separavel."""
    np = importlib.import_module("numpy")
    arr, r = np.asarray(alpha_2d, dtype=np.float32), int(px)
    if r <= 0 or arr.ndim != 2 or arr.size == 0:
        return arr.copy()
    k = 2 * r + 1
    mx = np.lib.stride_tricks.sliding_window_view(np.pad(arr, ((0, 0), (r, r)), mode="constant"), k, axis=1).min(axis=-1)
    return np.asarray(np.lib.stride_tricks.sliding_window_view(np.pad(mx, ((r, r), (0, 0)), mode="constant"), k, axis=0).min(axis=-1), dtype=np.float32)
