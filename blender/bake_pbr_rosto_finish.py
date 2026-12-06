"""Acabamento Stage-2 de rosto descoberto: suavizacao de normal facial e remocao de specks AO."""

from __future__ import annotations

import importlib
import math
import os
import sys
from typing import Any

try:
    import bpy
except ImportError:  # pragma: no cover - permite import puro fora do Blender
    bpy = None  # type: ignore[assignment]
try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_config as _cfg, bake_pbr_heal as _heal
else:
    if (_bdir := os.path.dirname(os.path.abspath(__file__))) not in sys.path:
        sys.path.insert(0, _bdir)
    import bake_pbr_config as _cfg
    import bake_pbr_heal as _heal


def _gravar_buf(buf, arr):
    if isinstance(buf, np.ndarray):
        buf[...] = arr.reshape(buf.shape).astype(buf.dtype, copy=False)
        return buf
    return _heal._escrever_buf_saida(buf, arr)


def _box_sum_np(m, r: int, px: int):
    ph = np.pad(m, ((0, 0), (r, r)), mode="constant")
    pv = np.pad(sum((ph[:, i : i + px] for i in range(2 * r + 1)), np.zeros_like(m)), ((r, r), (0, 0)), mode="constant")
    return sum((pv[i : i + px, :] for i in range(2 * r + 1)), np.zeros_like(m))


def suavizar_normal_rosto_buf(nm_buf, face_mask_sub, px_sub: int, *, fator_forca: float = 0.35, margem_transicao_px: int = 6) -> tuple[Any, int]:
    """Atenua normais tangentes no rosto com feather 3x3 (box-blur) preservando vetor unitario."""
    if nm_buf is None or px_sub <= 0 or float(fator_forca) >= 0.999:
        return nm_buf, 0
    forca, n_passos = max(0.0, float(fator_forca)), max(1, int(margem_transicao_px))

    if np is not None:
        mask = np.asarray(face_mask_sub, dtype=bool).reshape(px_sub, px_sub)
        if not np.any(mask):
            return nm_buf, 0
        alpha = mask.astype(np.float32)
        for _ in range(n_passos):
            px_p = np.pad(alpha, ((0, 0), (1, 1)), mode="edge")
            py_p = np.pad((px_p[:, :-2] + px_p[:, 1:-1] + px_p[:, 2:]) * np.float32(1.0 / 3.0), ((1, 1), (0, 0)), mode="edge")
            alpha = (py_p[:-2, :] + py_p[1:-1, :] + py_p[2:, :]) * np.float32(1.0 / 3.0)
        mod = alpha > 1e-4
        if not np.any(mod):
            return nm_buf, 0
        arr = np.asarray(nm_buf, dtype=np.float32).reshape(px_sub, px_sub, 4).copy()
        escala = 1.0 - alpha[mod] * (1.0 - forca)
        nx, ny = (arr[mod, 0] * 2.0 - 1.0) * escala, (arr[mod, 1] * 2.0 - 1.0) * escala
        sq = nx * nx + ny * ny
        f_cl = np.where(sq > 0.9999, np.sqrt(0.9999 / np.maximum(sq, 1e-12)), 1.0)
        nx, ny, nz = nx * f_cl, ny * f_cl, np.sqrt(np.maximum(0.0, 1.0 - np.minimum(sq, 0.9999)))
        arr[mod, 0], arr[mod, 1], arr[mod, 2], arr[mod, 3] = 0.5 * nx + 0.5, 0.5 * ny + 0.5, 0.5 * nz + 0.5, 1.0
        return _gravar_buf(nm_buf, arr), int(np.count_nonzero(mod))

    n_px, mask_l = px_sub * px_sub, [bool(v) for v in face_mask_sub]
    if len(mask_l) != n_px or not any(mask_l):
        return nm_buf, 0
    alpha_l = [1.0 if m else 0.0 for m in mask_l]
    for _ in range(n_passos):
        h_l = [(alpha_l[y * px_sub + max(0, x - 1)] + alpha_l[y * px_sub + x] + alpha_l[y * px_sub + min(px_sub - 1, x + 1)]) / 3.0 for y in range(px_sub) for x in range(px_sub)]
        alpha_l = [(h_l[max(0, y - 1) * px_sub + x] + h_l[y * px_sub + x] + h_l[min(px_sub - 1, y + 1) * px_sub + x]) / 3.0 for y in range(px_sub) for x in range(px_sub)]
    n_mod = 0
    for p, a_v in enumerate(alpha_l):
        if a_v > 1e-4:
            off, escala = p * 4, 1.0 - a_v * (1.0 - forca)
            nx, ny = (float(nm_buf[off]) * 2.0 - 1.0) * escala, (float(nm_buf[off + 1]) * 2.0 - 1.0) * escala
            sq = nx * nx + ny * ny
            s = math.sqrt(0.9999 / sq) if sq > 0.9999 else 1.0
            nx, ny, nz = nx * s, ny * s, math.sqrt(max(0.0, 1.0 - min(sq, 0.9999)))
            nm_buf[off], nm_buf[off + 1], nm_buf[off + 2], nm_buf[off + 3] = 0.5 * nx + 0.5, 0.5 * ny + 0.5, 0.5 * nz + 0.5, 1.0
            n_mod += 1
    return nm_buf, n_mod


def remover_specks_ao_rosto_buf(ao_buf, head_mask_sub, px_sub: int, *, limiar_speck: float = 0.35, limiar_vizinho: float = 0.72, raio: int = 2) -> tuple[Any, int]:
    """Substitui specks escuros isolados de AO na cabeca pela media dos vizinhos claros."""
    r, lim_sp, lim_vz = int(raio), float(limiar_speck), float(limiar_vizinho)
    if ao_buf is None or px_sub <= 0 or r <= 0:
        return ao_buf, 0

    if np is not None:
        hd_mask = np.asarray(head_mask_sub, dtype=bool).reshape(px_sub, px_sub)
        if not np.any(hd_mask):
            return ao_buf, 0
        arr = np.asarray(ao_buf, dtype=np.float32).reshape(px_sub, px_sub, 4).copy()
        cand = hd_mask & ((ao_r := arr[:, :, 0]) < lim_sp)
        if not np.any(cand):
            return ao_buf, 0
        b_int, b_val = (bright := ao_r >= lim_vz).astype(np.int32), np.where(bright, ao_r, np.float32(0.0))
        tot = _box_sum_np(np.ones((px_sub, px_sub), dtype=np.int32), r, px_sub) - 1
        cnt, acc = _box_sum_np(b_int, r, px_sub) - b_int, _box_sum_np(b_val, r, px_sub) - b_val
        fix = cand & (tot > 0) & (cnt * 2 >= tot)
        if not np.any(fix):
            return ao_buf, 0
        arr[fix, 0] = arr[fix, 1] = arr[fix, 2] = acc[fix] / cnt[fix].astype(np.float32)
        return _gravar_buf(ao_buf, arr), int(np.count_nonzero(fix))

    n_px, hd_l = px_sub * px_sub, [bool(v) for v in head_mask_sub]
    if len(hd_l) != n_px or not any(hd_l):
        return ao_buf, 0
    ao_orig, n_fix = [float(ao_buf[p * 4]) for p in range(n_px)], 0
    for p in range(n_px):
        if hd_l[p] and ao_orig[p] < lim_sp:
            y, x = p // px_sub, p % px_sub
            nbs = [ao_orig[ny * px_sub + nx] for ny in range(max(0, y - r), min(px_sub, y + r + 1)) for nx in range(max(0, x - r), min(px_sub, x + r + 1)) if ny != y or nx != x]
            bv = [v for v in nbs if v >= lim_vz]
            if nbs and len(bv) * 2 >= len(nbs):
                off = p * 4
                ao_buf[off] = ao_buf[off + 1] = ao_buf[off + 2] = sum(bv) / float(len(bv))
                n_fix += 1
    return ao_buf, n_fix


def _img_ok(img, px_sub: int) -> bool:
    sz = getattr(img, "size", None)
    return bool(img is not None and sz and int(sz[0]) == px_sub and int(sz[1]) == px_sub and len(getattr(img, "pixels", ())) == px_sub * px_sub * 4)


def aplicar_acabamento_rosto_em_imagens(cena, img_nm, path_nm: str | None, img_ao_tmp, face_mask, head_mask, px_sub: int) -> dict:
    """Aplica suavizacao de normal facial em ``img_nm`` e remocao de specks AO em ``img_ao_tmp``."""
    n_nm = n_ao = 0
    if bpy is None or px_sub <= 0:
        return {"normal_rosto_suavizado": 0, "ao_specks_rosto_removidos": 0}
    if _img_ok(img_nm, px_sub):
        nm_buf, n_nm = suavizar_normal_rosto_buf(_heal._ler_buf_imagem(img_nm, px_sub, px_sub), face_mask, px_sub)
        if n_nm > 0:
            img_nm.pixels.foreach_set(nm_buf)
            if path_nm and cena is not None:
                estado = _cfg._capturar_estado_cena(cena)
                try:
                    _cfg._configurar_render_png_linear(cena)
                    cena.render.image_settings.compression = 90
                    img_nm.save_render(filepath=path_nm, scene=cena)
                    img_nm.filepath = img_nm.filepath_raw = path_nm
                    if getattr(img_nm, "source", "FILE") != "FILE":
                        img_nm.source = "FILE"
                    img_nm.reload()
                    img_nm.colorspace_settings.name = "Non-Color"
                finally:
                    _cfg._restaurar_estado_cena(cena, estado)
    if _img_ok(img_ao_tmp, px_sub):
        ao_buf, n_ao = remover_specks_ao_rosto_buf(_heal._ler_buf_imagem(img_ao_tmp, px_sub, px_sub), head_mask, px_sub)
        if n_ao > 0:
            img_ao_tmp.pixels.foreach_set(ao_buf)
    return {"normal_rosto_suavizado": int(n_nm), "ao_specks_rosto_removidos": int(n_ao)}
