"""Trellis2 export."""

from __future__ import annotations

import gc
import inspect
import math
import shutil
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any
import trellis2_optim as _optim


def _copiar_se_diferente(origem: Path, destino: Path) -> None:
    if origem.resolve() != destino.resolve():
        shutil.copyfile(origem, destino)


def _contar_faces_glb(glb_obj: Any) -> int | None:
    faces = getattr(glb_obj, "faces", None)
    if faces is not None and hasattr(faces, "__len__"):
        return int(len(faces))
    geom = getattr(glb_obj, "geometry", None)
    if isinstance(geom, dict):
        return sum(int(len(g.faces)) for g in geom.values() if hasattr(g, "faces"))
    return None


def _chamar_com_sigalrm(timeout_s: float, fn: Any) -> Any:
    """Executa ``fn()`` sob guarda POSIX SIGALRM quando na thread principal e ``timeout_s > 0``."""
    usar_alarme = (
        float(timeout_s) > 0.0
        and hasattr(signal, "SIGALRM")
        and hasattr(signal, "setitimer")
        and threading.current_thread() is threading.main_thread()
    )
    if not usar_alarme:
        return fn()

    def _on_alarm(_signum: int, _frame: Any) -> None:
        raise TimeoutError(f"o_voxel.postprocess.to_glb excedeu timeout de {timeout_s:.1f}s")

    prev_handler = signal.signal(signal.SIGALRM, _on_alarm)
    t_ini = time.monotonic()
    timeout_lim = min(float(timeout_s), 86400.0)
    prev_itimer = signal.setitimer(signal.ITIMER_REAL, timeout_lim)
    try:
        return fn()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, prev_handler)
        if prev_itimer[0] > 0.0:
            restante = max(1e-4, prev_itimer[0] - (time.monotonic() - t_ini))
            signal.setitimer(signal.ITIMER_REAL, restante, prev_itimer[1])


def _dilatar_inpaint_torch(
    img_np: Any, mask_inv_np: Any, n_iter: int, dev: str, single_chan: bool, torch_mod: Any, f_mod: Any,
) -> Any:
    np_mod = _optim._importar_mod_opcional("numpy")
    fp32 = getattr(torch_mod, "float32", "float32")
    u8 = getattr(torch_mod, "uint8", "uint8")
    if np_mod is not None:
        arr_raw = np_mod.asarray(img_np)
        arr3 = (arr_raw if arr_raw.ndim == 3 else arr_raw[..., None]) if single_chan else arr_raw
        m_raw = np_mod.asarray(mask_inv_np)
        m_2d = m_raw[..., 0] if m_raw.ndim == 3 else m_raw
        m_np = (m_2d == 0).astype(np_mod.float32)
        t_img = torch_mod.from_numpy(arr3).to(device=dev, dtype=fp32).permute(2, 0, 1).unsqueeze(0)
        m_valid = torch_mod.from_numpy(m_np).to(device=dev, dtype=fp32).unsqueeze(0).unsqueeze(0)
    else:
        t_raw = torch_mod.from_numpy(img_np).to(device=dev, dtype=fp32)
        t_img = t_raw.unsqueeze(0).unsqueeze(0) if single_chan and len(t_raw.shape) == 2 else t_raw.permute(2, 0, 1).unsqueeze(0)
        t_m_raw = torch_mod.from_numpy(mask_inv_np)
        if len(getattr(t_m_raw, "shape", ())) == 3:
            t_m_raw = t_m_raw[..., 0]
        eq0 = t_m_raw == 0
        m_base = (1.0 - t_m_raw.to(device=dev, dtype=fp32).clamp(0.0, 1.0)) if isinstance(eq0, bool) else eq0.to(device=dev, dtype=fp32)
        m_valid = m_base.unsqueeze(0).unsqueeze(0)

    for _ in range(n_iter):
        cur = t_img * m_valid
        neigh_sum = f_mod.avg_pool2d(cur, kernel_size=3, stride=1, padding=1, divisor_override=1)
        w_sum = f_mod.avg_pool2d(m_valid, kernel_size=3, stride=1, padding=1, divisor_override=1)
        fill_mask = (m_valid == 0) & (w_sum > 0)
        if not bool(fill_mask.any()):
            break
        t_img = torch_mod.where(fill_mask, neigh_sum / w_sum.clamp(min=1e-6), t_img)
        m_valid = torch_mod.where(fill_mask, torch_mod.ones_like(m_valid), m_valid)
    out = t_img.squeeze(0).permute(1, 2, 0).clamp(0.0, 255.0).round().to(u8).cpu().numpy()
    return out[..., 0] if single_chan else out


def _dilatar_inpaint_cpu_fallback(img_np: Any, mask_inv_np: Any, h: int, w: int, n_iter: int, single_chan: bool) -> Any:
    np_mod = _optim._importar_mod_opcional("numpy")
    if np_mod is not None:
        arr_in = np_mod.asarray(img_np)
        cur = (arr_in[..., None] if arr_in.ndim == 2 else arr_in).astype(np_mod.float32, copy=True)
        m_in = np_mod.asarray(mask_inv_np)
        m_2d = m_in[..., 0] if m_in.ndim == 3 else m_in
        valid = (m_2d == 0).astype(np_mod.float32)[..., None]
        for _ in range(n_iter):
            p_cur = np_mod.pad(cur * valid, ((1, 1), (1, 1), (0, 0)), mode="constant")
            p_val = np_mod.pad(valid, ((1, 1), (1, 1), (0, 0)), mode="constant")
            nsum = sum(p_cur[dy : dy + h, dx : dx + w] for dy in range(3) for dx in range(3))
            wsum = sum(p_val[dy : dy + h, dx : dx + w] for dy in range(3) for dx in range(3))
            fill = (valid == 0) & (wsum > 0)
            if not bool(fill.any()):
                break
            cur, valid = np_mod.where(fill, nsum / np_mod.maximum(wsum, 1e-6), cur), np_mod.where(fill, 1.0, valid)
        out_u8 = np_mod.clip(np_mod.rint(cur), 0, 255).astype(np_mod.uint8)
        return out_u8[..., 0] if single_chan else out_u8
    from PIL import Image, ImageChops, ImageFilter

    if isinstance(img_np, Image.Image):
        im_w = img_np.copy()
    elif isinstance(img_np, list):
        im_w = Image.new("L" if single_chan else "RGB", (w, h))
        im_w.putdata([
            (int(px[0]) if isinstance(px, (list, tuple)) else int(px)) if single_chan else tuple(int(c) for c in px)
            for row in img_np for px in row
        ])
    else:
        return img_np
    m_w = mask_inv_np.convert("L") if isinstance(mask_inv_np, Image.Image) else Image.new("L", (w, h))
    if isinstance(mask_inv_np, list):
        m_w.putdata([0 if (int(v[0]) if isinstance(v, (list, tuple)) else int(v)) == 0 else 255 for row in mask_inv_np for v in row])
    val_im = m_w.point(lambda p: 255 if p == 0 else 0)
    for _ in range(n_iter):
        im_w = Image.composite(im_w.filter(ImageFilter.BoxBlur(1)), im_w, ImageChops.invert(val_im))
        val_im = val_im.filter(ImageFilter.MaxFilter(3))
    if isinstance(img_np, list):
        fl = list(im_w.getdata())
        return [fl[r * w : (r + 1) * w] if single_chan else [list(px) for px in fl[r * w : (r + 1) * w]] for r in range(h)]
    return im_w


def _dilatar_inpaint_seguro(
    img_np: Any,
    mask_inv_np: Any,
    radius: float = 3.0,
    flags: int = 0,
    dilate_iters: int = 8,
    orig_inpaint: Any = None,
    torch_mod: Any = None,
    f_mod: Any = None,
) -> Any:
    """Dilata bordas de UV inpaint (GPU ``avg_pool2d`` <= 2048^2; fallback CPU > 2048^2 ou em RuntimeError GPU)."""
    if hasattr(img_np, "shape"):
        sh = img_np.shape
        h, w = int(sh[0]), int(sh[1])
        single_chan = len(sh) == 2 or (len(sh) == 3 and int(sh[2]) == 1)
    elif hasattr(img_np, "size") and hasattr(img_np, "mode"):
        w, h = int(img_np.size[0]), int(img_np.size[1])
        single_chan = str(img_np.mode) == "L"
    else:
        h = len(img_np)
        w = len(img_np[0]) if h else 0
        single_chan = bool(h and w and not isinstance(img_np[0][0], (list, tuple)))

    n_iter = max(int(math.ceil(float(radius))) + 1, int(dilate_iters))
    tm = torch_mod if torch_mod is not None else _optim._importar_mod_opcional("torch")
    fm = f_mod if f_mod is not None else getattr(getattr(tm, "nn", None), "functional", None)
    if fm is None and tm is not None:
        fm = _optim._importar_mod_opcional("torch.nn.functional")

    if (h * w) > (2048 * 2048):
        sys.stderr.write(f"[trellis2_infer] info inpaint {w}x{h} (>2048^2): fallback CPU\n")
    else:
        cuda_obj = getattr(tm, "cuda", None) if tm is not None else None
        cuda_disp = (
            True
            if (torch_mod is not None and cuda_obj is None)
            else bool(cuda_obj is not None and callable(getattr(cuda_obj, "is_available", None)) and cuda_obj.is_available())
        )
        if tm is not None and cuda_disp:
            try:
                if fm is None or not callable(getattr(fm, "avg_pool2d", None)):
                    fn_t = getattr(tm, "from_numpy", None) or getattr(tm, "as_tensor", None)
                    if callable(fn_t):
                        t0 = fn_t(img_np)
                        if callable(getattr(t0, "to", None)):
                            t0.to(device="cuda")
                    raise RuntimeError("torch.nn.functional.avg_pool2d indisponivel no dispositivo cuda")
                return _dilatar_inpaint_torch(img_np, mask_inv_np, n_iter, "cuda", single_chan, tm, fm)
            except RuntimeError as exc:
                sys.stderr.write(f"[trellis2_infer] aviso dilate inpaint GPU falhou ({exc}); fallback CPU\n")
                empty_fn = getattr(cuda_obj, "empty_cache", None) if cuda_obj is not None else None
                if callable(empty_fn):
                    empty_fn()

    if callable(orig_inpaint):
        return orig_inpaint(img_np, mask_inv_np, radius, flags)
    if tm is not None and fm is not None and callable(getattr(fm, "avg_pool2d", None)) and callable(getattr(tm, "from_numpy", None)):
        return _dilatar_inpaint_torch(img_np, mask_inv_np, n_iter, "cpu", single_chan, tm, fm)
    return _dilatar_inpaint_cpu_fallback(img_np, mask_inv_np, h, w, n_iter, single_chan)


def _executar_to_glb_seguro(
    o_voxel_mod: Any,
    cumesh_mod: Any,
    mesh_out: Any,
    *,
    decimation_target: int,
    texture_size: int,
    remesh: bool,
    remesh_project: float,
    timeout_s: float = 240.0,
) -> tuple[Any, dict[str, Any]]:
    """Executa ``o_voxel.postprocess.to_glb`` com injecao de remesh/pre-UV, guarda SIGALRM e fallback seguro."""
    meta: dict[str, Any] = {
        "remesh_solicitado": bool(remesh),
        "remesh_aplicado": bool(remesh),
        "remesh_fallback": False,
        "motivo_fallback": None,
        "remove_inner_faces_injetado": False,
        "remove_inner_faces_aplicado": False,
        "remove_inner_faces_fallback": False,
        "pre_uv_limpezas": [],
        "bordas_abertas": 0,
        "arestas_totais": 0,
        "frac_bordas_abertas": 0.0,
        "inpaint_dilate_iters": 8,
    }
    cv2_mod = _optim._importar_mod_opcional("cv2")
    orig_inpaint = getattr(cv2_mod, "inpaint", None) if cv2_mod is not None else None
    if cv2_mod is not None and callable(orig_inpaint):
        def _wrapped_inpaint(src: Any, mask: Any, radius: Any, flags: Any = 0) -> Any:
            return _dilatar_inpaint_seguro(src, mask, float(radius), int(flags), dilate_iters=8)

        cv2_mod.inpaint = _wrapped_inpaint
    injetar_remove_inner = [True]
    remeshing_ns = getattr(cumesh_mod, "remeshing", None) if cumesh_mod is not None else None
    orig_rnb = getattr(remeshing_ns, "remesh_narrow_band_dc", None) if remeshing_ns is not None else None
    if remeshing_ns is not None and callable(orig_rnb):
        def _wrapped_rnb(*args: Any, **kwargs: Any) -> Any:
            try:
                sig = inspect.signature(orig_rnb)
                if "remove_inner_faces" in sig.parameters:
                    bound = sig.bind_partial(*args, **kwargs)
                    if "remove_inner_faces" not in bound.arguments:
                        kwargs["remove_inner_faces"] = injetar_remove_inner[0]
                        if injetar_remove_inner[0]:
                            meta["remove_inner_faces_injetado"] = True
                            meta["remove_inner_faces_aplicado"] = True
            except (TypeError, ValueError) as exc:
                sys.stderr.write(f"[trellis2_infer] aviso inspect remesh_narrow_band_dc: {exc}\n")
            return orig_rnb(*args, **kwargs)

        remeshing_ns.remesh_narrow_band_dc = _wrapped_rnb

    cumesh_cls = getattr(cumesh_mod, "CuMesh", None) if cumesh_mod is not None else None
    orig_uv_unwrap = getattr(cumesh_cls, "uv_unwrap", None) if cumesh_cls is not None else None
    if cumesh_cls is not None and callable(orig_uv_unwrap):
        def _wrapped_uv_unwrap(self_mesh: Any, *args: Any, **kwargs: Any) -> Any:
            passos = (
                (
                    ("remove_duplicate_faces", (), {}),
                    ("remove_degenerate_faces", (), {}),
                    ("repair_non_manifold_edges", (), {}),
                    ("remove_small_connected_components", (1e-5,), {}),
                    ("fill_holes", (), {"max_hole_perimeter": 0.25}),
                    ("unify_face_orientations", (), {}),
                )
                if injetar_remove_inner[0]
                else (
                    ("remove_duplicate_faces", (), {}),
                    ("remove_degenerate_faces", (), {}),
                    ("fill_holes", (), {"max_hole_perimeter": 0.25}),
                    ("unify_face_orientations", (), {}),
                )
            )
            for nome_m, m_args, m_kwargs in passos:
                if hasattr(self_mesh, nome_m):
                    fn_m = getattr(self_mesh, nome_m)
                    if callable(fn_m):
                        try:
                            fn_m(*m_args, **m_kwargs)
                        except (RuntimeError, ValueError, TypeError) as exc:
                            sys.stderr.write(f"[trellis2_infer] aviso pre_uv {nome_m}: {exc}\n")
                        else:
                            meta["pre_uv_limpezas"].append(nome_m)
            return orig_uv_unwrap(self_mesh, *args, **kwargs)

        cumesh_cls.uv_unwrap = _wrapped_uv_unwrap

    def _rodar(usar_remesh: bool) -> Any:
        return _chamar_com_sigalrm(
            timeout_s,
            lambda: o_voxel_mod.postprocess.to_glb(
                vertices=mesh_out.vertices,
                faces=mesh_out.faces,
                attr_volume=mesh_out.attrs,
                coords=mesh_out.coords,
                attr_layout=mesh_out.layout,
                voxel_size=mesh_out.voxel_size,
                aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
                decimation_target=decimation_target,
                texture_size=texture_size,
                remesh=usar_remesh,
                remesh_project=remesh_project,
            ),
        )

    def _registrar_bordas(glb_cand: Any) -> tuple[int, int]:
        bo_c, tot_c = _optim.medir_bordas_glb(glb_cand)
        meta["bordas_abertas"] = bo_c
        meta["arestas_totais"] = tot_c
        meta["frac_bordas_abertas"] = round(bo_c / float(tot_c), 6) if tot_c > 0 else 0.0
        return bo_c, tot_c

    glb_obj: Any = None
    try:
        try:
            glb_obj = _rodar(bool(remesh))
            bo, ar_tot = _registrar_bordas(glb_obj)
            limiar_abs_bo = max(500, int(decimation_target * 0.015))
            if meta["remove_inner_faces_injetado"] and meta["remesh_aplicado"] and ar_tot > 0 and (
                bo / float(ar_tot) > 0.05 or bo > limiar_abs_bo
            ):
                sys.stderr.write(
                    f"[trellis2_infer] aviso remove_inner_faces perfurou bruto (bo={bo}/{ar_tot}); tentando sem remove_inner_faces\n"
                )
                injetar_remove_inner[0] = False
                meta["bordas_abertas_com_remove_inner_faces"] = bo
                pre_uv_orig = list(meta["pre_uv_limpezas"])
                meta["pre_uv_limpezas"] = []
                gc.collect()
                torch_mod = sys.modules.get("torch")
                if torch_mod is not None and torch_mod.cuda.is_available():
                    torch_mod.cuda.synchronize()
                    torch_mod.cuda.empty_cache()
                usou_fb = False
                try:
                    glb_fb = _rodar(True)
                    bo_fb, _ar_fb = _optim.medir_bordas_glb(glb_fb)
                    if bo_fb < bo:
                        glb_obj = glb_fb
                        _registrar_bordas(glb_obj)
                        meta["remove_inner_faces_fallback"] = True
                        meta["remove_inner_faces_aplicado"] = False
                        usou_fb = True
                except (TimeoutError, RuntimeError) as exc_fb:
                    sys.stderr.write(
                        f"[trellis2_infer] aviso fallback sem remove_inner_faces falhou ({type(exc_fb).__name__}: {exc_fb}); mantendo resultado com remove_inner_faces\n"
                    )
                    meta["remove_inner_faces_fallback_erro"] = str(exc_fb)
                    gc.collect()
                    if torch_mod is not None and torch_mod.cuda.is_available():
                        torch_mod.cuda.synchronize()
                        torch_mod.cuda.empty_cache()
                if not usou_fb:
                    injetar_remove_inner[0] = True
                    meta["pre_uv_limpezas"] = pre_uv_orig
                    meta["bordas_abertas"] = bo
                    meta["arestas_totais"] = ar_tot
                    meta["frac_bordas_abertas"] = round(bo / float(ar_tot), 6)
        except (TimeoutError, RuntimeError) as exc:
            if not remesh:
                raise
            glb_obj = None
            sys.stderr.write(
                f"[trellis2_infer] to_glb(remesh=True) falhou ({type(exc).__name__}: {exc}); tentando remesh=False\n"
            )
            injetar_remove_inner[0] = False
            meta["remove_inner_faces_aplicado"] = False
            meta["remesh_fallback"] = True
            meta["motivo_fallback"] = str(exc)
            meta["remesh_aplicado"] = False
            meta["pre_uv_limpezas_falha_remesh"] = list(meta["pre_uv_limpezas"])
            meta["pre_uv_limpezas"] = []
            gc.collect()
            torch_mod = sys.modules.get("torch")
            if torch_mod is not None and torch_mod.cuda.is_available():
                torch_mod.cuda.synchronize()
                torch_mod.cuda.empty_cache()
            glb_obj = _rodar(False)
            _registrar_bordas(glb_obj)
    finally:
        if cv2_mod is not None and callable(orig_inpaint):
            cv2_mod.inpaint = orig_inpaint
        if remeshing_ns is not None and callable(orig_rnb):
            remeshing_ns.remesh_narrow_band_dc = orig_rnb
        if cumesh_cls is not None and callable(orig_uv_unwrap):
            cumesh_cls.uv_unwrap = orig_uv_unwrap
    return glb_obj, meta
