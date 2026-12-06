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
