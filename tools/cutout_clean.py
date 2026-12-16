"""Limpeza de halo semitransparente, bleed RGB 8-vizinhos e sessao rembg otimizada."""

from __future__ import annotations

import inspect
import math
import os
import statistics
import sys
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageOps

try:  # noqa: SIM105 - opcional no nucleo .venv sem numpy/cv2
    import cv2
    import numpy as np

    _TEM_CV2 = True
except ImportError:
    cv2, np, _TEM_CV2 = None, None, False

_VIZINHOS_8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1))



if __package__:
    from .cutout_buracos import (  # noqa: F401
        _percentil_lista,
        _indices_borda,
        _border_p90_e_dists,
        _limpar_bolsos_pil,
        limpar_bolsos_fundo_borda,
        avaliar_qualidade_fast_studio,
        preencher_micro_buracos_internos,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from cutout_buracos import (  # noqa: F401
        _percentil_lista,
        _indices_borda,
        _border_p90_e_dists,
        _limpar_bolsos_pil,
        limpar_bolsos_fundo_borda,
        avaliar_qualidade_fast_studio,
        preencher_micro_buracos_internos,
    )

def onnx_tem_cuda() -> bool:
    """Retorna True se ``onnxruntime`` expuser ``CUDAExecutionProvider``."""
    try:
        import onnxruntime as ort

        return "CUDAExecutionProvider" in ort.get_available_providers()
    except ImportError:
        return False
    except (AttributeError, RuntimeError, OSError) as exc:
        sys.stderr.write(f"[cutout_clean] aviso ao sondar CUDA no onnxruntime: {exc}\n")
        return False


def modelo_rembg_padrao_cpu() -> str:
    """Escolhe modelo rembg respeitando env e evitando BiRefNet pesado em CPU."""
    env = os.environ.get("FORGE3D_REMBG_MODELO", "").strip()
    if env:
        return env
    dev = os.environ.get("FORGE3D_I23D_DEVICE", os.environ.get("FORGE3D_DEVICE", "")).strip().lower()
    if dev.startswith("cpu") or not onnx_tem_cuda():
        return "u2net"
    u2net_home = Path(os.environ.get("U2NET_HOME", str(Path.home() / ".u2net"))).expanduser()
    return "birefnet-general-lite" if (u2net_home / "birefnet-general-lite.onnx").is_file() else "u2net"


def criar_sessao_rembg_otimizada(
    rembg_mod: Any,
    modelo: str,
    *,
    cpu_only: bool = False,
    intra_threads: int | None = None,
) -> Any:
    """Cria sessao rembg injetando ``SessionOptions`` e provedor CPU quando suportado."""
    opts: Any = None
    try:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        threads = max(1, int(intra_threads)) if intra_threads is not None else min(8, os.cpu_count() or 4)
        opts.intra_op_num_threads, opts.inter_op_num_threads = threads, 1
        if hasattr(ort, "GraphOptimizationLevel"):
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    except ImportError:
        opts = None
    except (AttributeError, RuntimeError, OSError, ValueError) as exc:
        sys.stderr.write(f"[cutout_clean] aviso onnxruntime SessionOptions indisponivel: {exc}\n")
    try:
        params = inspect.signature(rembg_mod.new_session).parameters
        aceita_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, Any] = {}
        if opts is not None and ("sess_opts" in params or aceita_kw):
            kwargs["sess_opts"] = opts
        if cpu_only and ("providers" in params or aceita_kw):
            kwargs["providers"] = ["CPUExecutionProvider"]
        if kwargs:
            return rembg_mod.new_session(modelo, **kwargs)
    except (TypeError, ValueError) as exc:
        sys.stderr.write(f"[cutout_clean] aviso assinatura rembg.new_session: {exc}\n")
    return rembg_mod.new_session(modelo)


def estimar_cor_fundo_borda(rgba_orig: Image.Image) -> tuple[float, float, float]:
    """Estima RGB mediano do fundo pelas bordas (ou anel translucido quando borda tem alfa=0)."""
    rgba = rgba_orig.convert("RGBA")
    w, h = rgba.size
    if w <= 0 or h <= 0:
        return (128.0, 128.0, 128.0)
    raw = rgba.tobytes()
    bordas = (*(y * w + x for x in range(w) for y in (0, h - 1)), *(y * w + x for y in range(h) for x in (0, w - 1)))
    amostras = [(raw[i * 4], raw[i * 4 + 1], raw[i * 4 + 2]) for i in bordas if raw[i * 4 + 3] >= 16]
    if not amostras:
        amostras = [(raw[o], raw[o + 1], raw[o + 2]) for o in range(0, len(raw), 4) if 16 <= raw[o + 3] < 128]
    if not amostras:
        return (128.0, 128.0, 128.0)
    return tuple(float(statistics.median(p[c] for p in amostras)) for c in (0, 1, 2))  # type: ignore[return-value]


def _sangrar_rgb_alfa_zero(rgba: Image.Image, bleed_px: int) -> Image.Image:
    if bleed_px <= 0:
        return rgba
    if _TEM_CV2:
        arr = np.array(rgba.convert("RGBA"))
        alpha = arr[:, :, 3]
        valid = alpha > 0
        if not np.any(valid) or np.all(valid):
            return rgba
        rgb_f = np.where(valid[:, :, None], arr[:, :, :3].astype(np.float32), 0.0)
        valid_f = valid.astype(np.float32)
        for _ in range(bleed_px):
            w_sum = cv2.boxFilter(valid_f, -1, (3, 3), normalize=False, borderType=cv2.BORDER_CONSTANT)
            novos = (~valid) & (w_sum > 0.5)
            if not np.any(novos):
                break
            c_sum = cv2.boxFilter(rgb_f * valid_f[:, :, None], -1, (3, 3), normalize=False, borderType=cv2.BORDER_CONSTANT)
            rgb_f[novos] = np.rint(c_sum[novos] / w_sum[novos, None])
            valid[novos], valid_f[novos] = True, 1.0
        return Image.fromarray(np.dstack([np.clip(rgb_f, 0, 255).astype(np.uint8), alpha]), mode="RGBA")

    w, h = rgba.size
    r_ch, g_ch, b_ch, a_ch = rgba.convert("RGBA").split()
    cur_val = a_ch.point(lambda a: 255 if a > 0 else 0)
    if cur_val.getextrema() in ((0, 0), (255, 255)):
        return rgba
    cur_rgb = Image.composite(Image.merge("RGB", (r_ch, g_ch, b_ch)), Image.new("RGB", (w, h), (0, 0, 0)), cur_val)
    for _ in range(bleed_px):
        if cur_val.getextrema()[0] == 255:
            break
        base_rgb, base_val = cur_rgb.copy(), cur_val.copy()
        for dx, dy in _VIZINHOS_8:
            sh_val = Image.new("L", (w, h), 0)
            sh_val.paste(base_val, (dx, dy))
            sh_rgb = Image.new("RGB", (w, h), (0, 0, 0))
            sh_rgb.paste(base_rgb, (dx, dy))
            cur_rgb.paste(sh_rgb, (0, 0), ImageChops.darker(ImageOps.invert(cur_val), sh_val))
            cur_val = ImageChops.lighter(cur_val, sh_val)
    return Image.merge("RGBA", (*cur_rgb.split(), a_ch))


def limpar_halo_e_sangrar_rgb(
    recorte: Image.Image, bg_rgb: Sequence[float], *, usou_rembg: bool = False, alpha_corte: int = 160, bleed_px: int = 6,
) -> Image.Image:
    """Descontamina borda, binariza alfa em {0, 255}, erode 1px seguro e sangra RGB em alfa=0."""
    rgba = recorte.convert("RGBA")
    bg_r, bg_g, bg_b = float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2])
    if _TEM_CV2:
        arr = np.array(rgba)
        rgb, a = arr[:, :, :3].astype(np.float32), arr[:, :, 3]
        semi = (a >= alpha_corte) & (a < 255)
        if np.any(semi):
            af = np.maximum(a[semi].astype(np.float32) / 255.0, 0.25)[:, None]
            rgb[semi] = np.clip(np.rint((rgb[semi] - (1.0 - af) * np.array([[bg_r, bg_g, bg_b]], dtype=np.float32)) / af), 0.0, 255.0)
        a_bin = np.where(a >= alpha_corte, np.uint8(255), np.uint8(0))
        ys, xs = np.nonzero(a_bin)
        if usou_rembg and len(xs) > 0 and min(int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)) >= 64:
            a_er = cv2.erode(a_bin, np.ones((3, 3), dtype=np.uint8), iterations=1)
            if int(np.count_nonzero(a_er)) >= 0.85 * int(np.count_nonzero(a_bin)):
                a_bin = a_er
        rgb[a_bin == 0] = 0.0
        limpo = Image.fromarray(np.dstack([rgb.astype(np.uint8), a_bin]), mode="RGBA")
    else:
        raw = bytearray(rgba.tobytes())
        for i in range(0, len(raw), 4):
            a_v = raw[i + 3]
            if a_v < alpha_corte:
                raw[i : i + 4] = b"\x00\x00\x00\x00"
            elif a_v < 255:
                af = max(a_v / 255.0, 0.25)
                raw[i] = max(0, min(255, round((raw[i] - (1.0 - af) * bg_r) / af)))
                raw[i + 1] = max(0, min(255, round((raw[i + 1] - (1.0 - af) * bg_g) / af)))
                raw[i + 2] = max(0, min(255, round((raw[i + 2] - (1.0 - af) * bg_b) / af)))
                raw[i + 3] = 255
        limpo = Image.frombytes("RGBA", rgba.size, bytes(raw))
        bbox = limpo.getchannel("A").getbbox()
        if usou_rembg and bbox and min(bbox[2] - bbox[0], bbox[3] - bbox[1]) >= 64:
            a_ch = limpo.getchannel("A")
            a_er = a_ch.filter(ImageFilter.MinFilter(3))
            if sum(1 for v in a_er.tobytes() if v >= 160) >= 0.85 * max(sum(1 for v in a_ch.tobytes() if v >= 160), 1):
                limpo.putalpha(a_er)
    return _sangrar_rgb_alfa_zero(limpo, bleed_px)


def recortar_com_margem_segura(recorte: Image.Image, *, margem_frac: float = 0.12) -> Image.Image:
    """Recorta com margem proporcional, expandindo canvas quando >= 256px para ``area_fg <= 0.65``."""
    bbox = recorte.getchannel("A").getbbox()
    if not bbox:
        return recorte
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    m_dim = max(bw, bh)
    if m_dim < 256:
        pad = max(2, min(8, int(round(m_dim * 0.06))))
        return recorte.crop((max(0, x0 - pad), max(0, y0 - pad), min(recorte.width, x1 + pad), min(recorte.height, y1 + pad)))
    pad = max(8, int(round(m_dim * margem_frac)))
    out_w, out_h = bw + 2 * pad, bh + 2 * pad
    area_min = math.ceil(sum(1 for a in recorte.getchannel("A").tobytes() if a >= 160) / 0.645)
    if out_w * out_h < area_min:
        esc = math.sqrt(area_min / float(max(out_w * out_h, 1)))
        ew, eh = max(2, int(math.ceil(out_w * (esc - 1.0)))), max(2, int(math.ceil(out_h * (esc - 1.0))))
        out_w, out_h = out_w + ew + (ew % 2), out_h + eh + (eh % 2)
    dx, dy = (out_w - bw) // 2, (out_h - bh) // 2
    sx0, sy0 = max(0, x0 - dx), max(0, y0 - dy)
    sx1, sy1 = min(recorte.width, x1 + (out_w - dx - bw)), min(recorte.height, y1 + (out_h - dy - bh))
    canvas = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    canvas.paste(recorte.crop((sx0, sy0, sx1, sy1)), (dx - (x0 - sx0), dy - (y0 - sy0)))
    if x0 < 6 or y0 < 6 or x1 > recorte.width - 6 or y1 > recorte.height - 6:
        canvas = _sangrar_rgb_alfa_zero(canvas, 6)
    return canvas


def recorte_rapido_estudio(
    rgba: Image.Image,
    bg_rgb: tuple[float, float, float],
    *,
    max_border_p90: float = 16.0,
    min_fg_frac: float = 0.03,
    max_fg_frac: float = 0.90,
) -> Image.Image | None:
    """Flood-fill rapido pelas 4 bordas quando o fundo de estudio e uniforme."""
    if rgba.mode != "RGBA":
        rgba = rgba.convert("RGBA")
    w, h = rgba.size
    if w < 8 or h < 8:
        return None
    raw = bytearray(rgba.tobytes())
    bordas, p90 = _border_p90_e_dists(raw, w, h, bg_rgb)
    if p90 >= max_border_p90:
        return None
    lim = max(18.0, p90 + 8.0)
    if _TEM_CV2:
        arr = np.array(rgba)
        cand = (np.linalg.norm(arr[:, :, :3].astype(np.float32) - np.array(bg_rgb, dtype=np.float32), axis=2) < lim).astype(np.uint8)
        n_lab, labels = cv2.connectedComponents(cand, connectivity=4)
        ids = np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])) if n_lab > 1 else np.array([], dtype=np.int32)
        ids = ids[ids > 0]
        if len(ids) == 0:
            return None
        eh_bg = np.isin(labels, ids)
        if not (min_fg_frac <= 1.0 - float(np.count_nonzero(eh_bg)) / float(w * h) <= max_fg_frac):
            return None
        arr[eh_bg] = 0
        return Image.fromarray(arr, mode="RGBA")
    br, bg_g, bb = bg_rgb
    lim2 = lim**2
    bg_m = bytearray(w * h)
    fila: deque[int] = deque()
    for idx in bordas:
        o = idx * 4
        if not bg_m[idx] and (raw[o] - br) ** 2 + (raw[o + 1] - bg_g) ** 2 + (raw[o + 2] - bb) ** 2 < lim2:
            bg_m[idx] = 1
            fila.append(idx)
    while fila:
        idx = fila.popleft()
        cx, cy = idx % w, idx // w
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                ni = ny * w + nx
                no = ni * 4
                if not bg_m[ni] and (raw[no] - br) ** 2 + (raw[no + 1] - bg_g) ** 2 + (raw[no + 2] - bb) ** 2 < lim2:
                    bg_m[ni] = 1
                    fila.append(ni)
    if not (min_fg_frac <= 1.0 - sum(bg_m) / float(w * h) <= max_fg_frac):
        return None
    for i, eh in enumerate(bg_m):
        if eh:
            raw[i * 4 : i * 4 + 4] = b"\x00\x00\x00\x00"
    return Image.frombytes("RGBA", (w, h), bytes(raw))


def _garantir_borda_transparente_fallback(raw: bytearray, w: int, h: int) -> None:
    """Garante ao menos 1px transparente na borda e interior >204 para nao quebrar pre-processamento."""
    for idx in _indices_borda(w, h):
        raw[idx * 4 : idx * 4 + 4] = b"\x00\x00\x00\x00"
    if w > 2 and h > 2:
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                raw[(y * w + x) * 4 + 3] = 255


def recorte_estudio_emergencia_pil(
    rgba: Image.Image,
    bg_rgb: tuple[float, float, float] | None = None,
) -> Image.Image:
    """Segmentacao zero-ONNX (<30 MB RAM) por floodfill/cor de borda para emergencia OOM."""
    img = rgba.convert("RGBA")
    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    a_ch = img.getchannel("A")
    a_min, a_max = a_ch.getextrema()
    if a_min < 250 and a_max > 204 and (sum(a_ch.histogram()[:250]) / float(w * h)) >= 0.01:
        return img

    bg = tuple(float(c) for c in bg_rgb) if bg_rgb is not None else estimar_cor_fundo_borda(img)
    bg3: tuple[float, float, float] = (bg[0], bg[1], bg[2])
    cut = recorte_rapido_estudio(img, bg3)
    if cut is None:
        cut = recorte_rapido_estudio(img, bg3, max_border_p90=48.0, min_fg_frac=0.01, max_fg_frac=0.98)
    if cut is not None:
        return limpar_halo_e_sangrar_rgb(cut, bg3, usou_rembg=False, alpha_corte=160, bleed_px=4)

    raw = bytearray(img.tobytes())
    _, p90 = _border_p90_e_dists(raw, w, h, bg3)
    br, bg_g, bb = bg3
    lim2 = max(24.0, min(60.0, p90 + 12.0)) ** 2
    fg_cnt = 0
    for i in range(w * h):
        o = i * 4
        if (raw[o] - br) ** 2 + (raw[o + 1] - bg_g) ** 2 + (raw[o + 2] - bb) ** 2 > lim2:
            raw[o + 3] = 255
            fg_cnt += 1
        else:
            raw[o : o + 4] = b"\x00\x00\x00\x00"
    if fg_cnt == 0 or fg_cnt == w * h:
        raw = bytearray(img.tobytes())
        _garantir_borda_transparente_fallback(raw, w, h)
        return Image.frombytes("RGBA", (w, h), bytes(raw))
    return limpar_halo_e_sangrar_rgb(Image.frombytes("RGBA", (w, h), bytes(raw)), bg3, usou_rembg=False, alpha_corte=160, bleed_px=4)
