#!/usr/bin/env python3
"""Inferencia image-to-3D local com TRELLIS.2-4B em subprocesso isolado (MIT, I9, D29)."""

from __future__ import annotations

import argparse
import gc
import inspect
import json
import math
import os
import shutil
import signal
import sys
import threading
import time
import traceback
import types
from pathlib import Path
from typing import Any

# Salvaguardas obrigatorias antes de importar torch/cv2 em GPU 6 GB
_ALLOC_CONF_PADRAO = "expandable_segments:True,max_split_size_mb:512"
os.environ.setdefault("PYTORCH_ALLOC_CONF", _ALLOC_CONF_PADRAO)
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", _ALLOC_CONF_PADRAO)
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
os.environ.setdefault("ATTN_BACKEND", "flash_attn")

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import trellis2_optim as _optim  # noqa: E402
import trellis2_sdnq as _sdnq  # noqa: E402

_LOAD_TRIM_METODOS = (
    "load_image_cond_model",
    "load_sparse_structure_model",
    "load_shape_slat_flow_model_512",
    "load_shape_slat_flow_model_1024",
    "load_tex_slat_flow_model_512",
    "load_tex_slat_flow_model_1024",
)


def _dir_padrao_trellis2() -> Path:
    env = os.environ.get("FORGE3D_TRELLIS2_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "forge3d" / "trellis2"


def _default_models_dir() -> str:
    env = os.environ.get("FORGE3D_TRELLIS2_MODELS", "").strip()
    return env or str(_dir_padrao_trellis2() / "models")


def _default_repo_dir() -> str:
    env = os.environ.get("FORGE3D_TRELLIS2_REPO", "").strip()
    return env or str(_dir_padrao_trellis2() / "repo")


def _salvar_json(caminho: Path, dados: dict[str, Any]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8") as fh:
        json.dump(dados, fh, sort_keys=True, indent=1)
        fh.write("\n")


def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Forge3D i23d local (TRELLIS.2-4B MIT) — canal JSON")
    p.add_argument("--imagem", required=True, help="Caminho da imagem de entrada")
    p.add_argument("--saida-dir", required=True, help="Diretorio de saida (modelo.glb)")
    p.add_argument("--resultado", required=True, help="Arquivo JSON de resultado")
    p.add_argument("--models-dir", default=_default_models_dir(), help="Diretorio raiz dos pesos TRELLIS.2")
    p.add_argument("--repo-dir", default=_default_repo_dir(), help="Diretorio do pacote trellis2_gguf")
    p.add_argument("--modelo", default="microsoft/TRELLIS.2-4B", help="Identificador MIT do modelo")
    p.add_argument("--seed", type=int, default=1, help="Seed deterministica")
    p.add_argument("--quant", choices=("BF16", "Q8_0", "Q4_K_M"), default="BF16", help="Precisao dos DiTs")
    p.add_argument("--pipeline-type", choices=("512", "1024_cascade", "1024_cascade_chunked"), default="512", help="Modo de resolucao")
    p.add_argument("--steps", type=int, default=25, help="Passos do sampler")
    p.add_argument("--shape-guidance", type=float, default=7.5, help="CFG da geometria")
    p.add_argument("--tex-guidance", type=float, default=3.0, help="CFG da textura")
    p.add_argument("--max-tokens", type=int, default=49152, help="Teto de tokens esparsos")
    p.add_argument("--texture-size", type=int, default=2048, help="Resolucao da textura o_voxel")
    p.add_argument("--decimation-target", type=int, default=80000, help="Alvo de faces do o_voxel.to_glb")
    p.add_argument("--remesh-project", type=float, default=0.9, help="Proporcao de projecao do remesh [0, 1]")
    p.add_argument(
        "--to-glb-timeout-s", type=float, default=float(os.environ.get("FORGE3D_TRELLIS2_TO_GLB_TIMEOUT_S", "240") or "240"),
        help="Timeout em segundos para o_voxel.postprocess.to_glb (<=0 desativa)",
    )
    p.add_argument("--no-remesh", action="store_true", help="Desativa remesh no o_voxel.to_glb")
    p.add_argument("--tiled-tex", action="store_true", help="Ativa decoder de textura em tiles")
    p.add_argument("--ss-steps", type=int, default=None)
    p.add_argument("--shape-steps", type=int, default=None)
    p.add_argument("--tex-steps", type=int, default=None)
    p.add_argument("--step-cache", default=None)
    p.add_argument("--step-cache-thresh", type=float, default=None)
    p.add_argument("--compile", default=None)
    p.add_argument("--imagem-back", default="", help="Vista traseira opcional para run_multiview")
    p.add_argument("--front-axis", choices=("z", "x", "y", "-z", "-x", "-y"), default="z", help="Eixo frontal no blending multiview (z/x)")
    p.add_argument("--blend-temperature", type=float, default=2.0, help="Temperatura softmax do blending multiview")
    return p


def _tem_alfa_transparente(imagem_pil: Any) -> bool:
    tem_alfa = imagem_pil.mode in ("RGBA", "LA", "PA") or "transparency" in imagem_pil.info
    if not tem_alfa:
        return False
    alfa = imagem_pil.convert("RGBA").getchannel("A")
    hist = alfa.histogram()
    total = sum(hist) or 1
    return (sum(hist[:250]) / total) >= 0.01


def _validar_parametros(args: argparse.Namespace) -> tuple[Path, Path, Path, Any]:
    from PIL import Image

    imagem_path = Path(args.imagem).expanduser()
    if not imagem_path.is_file():
        raise FileNotFoundError(f"imagem de entrada inexistente: {imagem_path}")
    with Image.open(imagem_path) as im:
        im.load()
        img_copia = im.copy()

    if args.seed < 0:
        raise ValueError(f"--seed deve ser >= 0: {args.seed}")
    if not (1 <= args.steps <= 200):
        raise ValueError(f"--steps fora do intervalo [1, 200]: {args.steps}")
    if args.shape_guidance <= 0.0:
        raise ValueError(f"--shape-guidance deve ser > 0: {args.shape_guidance}")
    if args.tex_guidance < 0.0:
        raise ValueError(f"--tex-guidance deve ser >= 0: {args.tex_guidance}")
    if args.max_tokens < 1024:
        raise ValueError(f"--max-tokens deve ser >= 1024: {args.max_tokens}")
    if not (256 <= args.texture_size <= 4096):
        raise ValueError(f"--texture-size fora do intervalo [256, 4096]: {args.texture_size}")
    if not (8000 <= args.decimation_target <= 300000):
        raise ValueError(f"--decimation-target fora do intervalo [8000, 300000]: {args.decimation_target}")
    if not (0.0 <= args.remesh_project <= 1.0):
        raise ValueError(f"--remesh-project fora do intervalo [0.0, 1.0]: {args.remesh_project}")
    if not math.isfinite(args.to_glb_timeout_s) or args.to_glb_timeout_s < 0.0:
        raise ValueError(f"--to-glb-timeout-s deve ser >= 0: {args.to_glb_timeout_s}")
    bt = float(getattr(args, "blend_temperature", 2.0))
    if not math.isfinite(bt) or bt <= 0.0:
        raise ValueError(f"--blend-temperature deve ser > 0: {bt}")
    _sdnq.resolver_modo_sdnq(os.environ.get("FORGE3D_TRELLIS2_SDNQ"))

    models_dir = Path(args.models_dir).expanduser().resolve()
    repo_dir = Path(args.repo_dir).expanduser().resolve()
    if not (models_dir / "Trellis2").is_dir():
        raise FileNotFoundError(f"diretorio de modelos Trellis2 ausente em {models_dir / 'Trellis2'}")
    if not (repo_dir / "trellis2_gguf").is_dir():
        raise FileNotFoundError(f"pacote trellis2_gguf ausente em {repo_dir}")
    return imagem_path, models_dir, repo_dir, img_copia


def _instalar_shims_comfy(models_dir: Path, repo_dir: Path) -> None:
    sys.modules["folder_paths"] = types.SimpleNamespace(models_dir=str(models_dir))
    comfy_mod = types.ModuleType("comfy")
    comfy_utils = types.ModuleType("comfy.utils")

    class _ProgressBar:
        def __init__(self, total: int) -> None:
            self.total = total
            self.cur = 0

        def update(self, n: int = 1) -> None:
            self.cur += n
            sys.stderr.write(f"[trellis2_infer] step {self.cur}/{self.total}\n")

        def update_absolute(self, value: int, total: int | None = None) -> None:
            self.cur = value
            if total is not None:
                self.total = total

    comfy_utils.ProgressBar = _ProgressBar  # type: ignore[attr-defined]
    comfy_mod.utils = comfy_utils  # type: ignore[attr-defined]
    sys.modules["comfy"] = comfy_mod
    sys.modules["comfy.utils"] = comfy_utils
    repo_str = str(repo_dir)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)


def _aplicar_patch_ggml(gguf_utils: Any, torch_mod: Any) -> None:
    try:
        from trellis2_gguf.pipelines import samplers as t2_samplers
    except ImportError:
        t2_samplers = None
    if t2_samplers is not None:
        _aplicar_patch_multiview_eixo(t2_samplers, torch_mod)
    if getattr(gguf_utils, "_native_dequantize_tensor", None) is not None:
        return

    class _StandaloneGGMLSparseLinear(gguf_utils.GGMLLayer, torch_mod.nn.Linear):
        def __init__(
            self, in_features: int, out_features: int, bias: bool = True, device=None, dtype=None
        ) -> None:
            torch_mod.nn.Linear.__init__(self, in_features, out_features, bias=bias, device=device, dtype=dtype)
            self.low_vram = False
            self.chunk_size = 65536

        def forward(self, input_tensor: Any, *args: Any, **kwargs: Any) -> Any:
            is_sparse = (
                input_tensor.__class__.__name__ in ("VarLenTensor", "SparseTensor")
                or hasattr(input_tensor, "feats")
            )
            x = input_tensor.feats if is_sparse else input_tensor
            if self.is_ggml_quantized():
                weight, bias = self.cast_bias_weight(x)
            else:
                weight = self.weight.to(device=x.device, dtype=x.dtype)
                bias = self.bias.to(device=x.device, dtype=x.dtype) if self.bias is not None else None
            if self.low_vram and x.shape[0] > self.chunk_size:
                out = gguf_utils.chunked_apply_linear(weight, bias, x, self.chunk_size)
            else:
                out = torch_mod.nn.functional.linear(x, weight, bias)
            return input_tensor.replace(out) if is_sparse else out

    gguf_utils.GGMLSparseLinear = _StandaloneGGMLSparseLinear


def _eixos_multiview_coords(front_axis: str, x: Any, y: Any, z: Any, torch_mod: Any) -> dict[str, Any]:
    """Mapeia ``front_axis`` nos eixos reais (X, Y, Z) do voxel grid TRELLIS.2."""
    fa = str(front_axis or "-y").strip().lower()
    zero = torch_mod.zeros_like(x)
    mapa = {
        "-y": {"front": (zero, -y), "back": (zero, y), "right": (x, zero), "left": (-x, zero)},
        "y": {"front": (zero, y), "back": (zero, -y), "right": (-x, zero), "left": (x, zero)},
        "-x": {"front": (-x, zero), "back": (x, zero), "right": (zero, -y), "left": (zero, y)},
        "x": {"front": (x, zero), "back": (-x, zero), "right": (zero, y), "left": (zero, -y)},
        "-z": {"front": (zero, -z), "back": (zero, z), "right": (x, zero), "left": (-x, zero)},
    }
    return mapa.get(fa, {"front": (zero, z), "back": (zero, -z), "right": (x, zero), "left": (-x, zero)})


def _calcular_pesos_multiview_sparse(
    coords: Any, resolution: int, views: list[str], front_axis: str, blend_temperature: float, torch_mod: Any,
) -> Any:
    """Calcula pesos softmax por voxel esparso alinhando ``coords[:, 1:4]`` a ``(X, Y, Z)``."""
    res = float(max(int(resolution), 1))
    x = (coords[:, 1].float() / res) * 2.0 - 1.0
    y = (coords[:, 2].float() / res) * 2.0 - 1.0
    z = (coords[:, 3].float() / res) * 2.0 - 1.0
    view_axes = _eixos_multiview_coords(front_axis, x, y, z, torch_mod)
    scores = []
    for view in views:
        if view in view_axes:
            a, b = view_axes[view]
            scores.append(a + b)
        else:
            scores.append(torch_mod.full_like(x, -10.0))
    return torch_mod.softmax(torch_mod.stack(scores, dim=1) * float(blend_temperature), dim=1)


def _calcular_pesos_multiview_dense(
    shape: tuple[int, ...], device: Any, views: list[str], front_axis: str, blend_temperature: float, torch_mod: Any,
) -> Any:
    """Calcula pesos softmax em grade densa ``(B, C, X, Y, Z)`` no eixo real."""
    d_x, h_y, w_z = int(shape[2]), int(shape[3]), int(shape[4])
    gx = torch_mod.linspace(-1.0, 1.0, d_x, device=device)
    gy = torch_mod.linspace(-1.0, 1.0, h_y, device=device)
    gz = torch_mod.linspace(-1.0, 1.0, w_z, device=device)
    grid_x, grid_y, grid_z = torch_mod.meshgrid(gx, gy, gz, indexing="ij")
    view_axes = _eixos_multiview_coords(front_axis, grid_x, grid_y, grid_z, torch_mod)
    scores = []
    for view in views:
        if view in view_axes:
            a, b = view_axes[view]
            scores.append(a + b)
        else:
            scores.append(torch_mod.full_like(grid_x, -10.0))
    return torch_mod.softmax(torch_mod.stack(scores, dim=0) * float(blend_temperature), dim=0)


def _aplicar_patch_multiview_eixo(samplers_mod: Any, torch_mod: Any) -> bool:
    """Patcheia ``FlowEulerMultiViewSampler`` em runtime para suportar eixos Y/X/Z reais."""
    cls = getattr(samplers_mod, "FlowEulerMultiViewSampler", None)
    if cls is None:
        return False
    if getattr(cls, "_forge3d_multiview_eixo_patch", False):
        return True

    def _compute_view_weights_sparse(
        self: Any, coords: Any, views: list[str], front_axis: str = "z", blend_temperature: float = 2.0
    ) -> Any:
        return _calcular_pesos_multiview_sparse(
            coords, getattr(self, "resolution", 32), views, front_axis, blend_temperature, torch_mod
        )

    def _compute_view_weights_dense(
        self: Any, shape: tuple[int, ...], device: Any, views: list[str], front_axis: str = "z", blend_temperature: float = 2.0
    ) -> Any:
        return _calcular_pesos_multiview_dense(shape, device, views, front_axis, blend_temperature, torch_mod)

    cls._compute_view_weights_sparse = _compute_view_weights_sparse
    cls._compute_view_weights_dense = _compute_view_weights_dense
    cls._forge3d_multiview_eixo_patch = True
    return True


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


def _instalar_hooks_load_trim(
    pipe: Any, torch_mod: Any
) -> dict[str, tuple[tuple[bool, str, Any], Any]]:
    """Envolve ``pipe.load_*`` sem ciclos para executar ``gc.collect()`` + ``empty_cache()`` apos cada carga."""
    hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
    pipe_ref = _optim._fazer_ref(pipe)
    for nome in _LOAD_TRIM_METODOS:
        orig = getattr(pipe, nome, None)
        if not callable(orig) or getattr(orig, "_forge3d_load_trim", False):
            continue
        orig_spec = _optim._capturar_attr_original(pipe, nome)
        _, modo, alvo = orig_spec

        def _make_load(m_modo: str, m_alvo: Any, l_nome: str = nome) -> Any:
            def _wrapped_load(*args: Any, **kwargs: Any) -> Any:
                p = pipe_ref()
                if p is None:
                    raise ReferenceError(f"pipeline ja coletado durante {l_nome}")
                try:
                    return _optim._invocar_attr_capturado(p, m_modo, m_alvo, args, kwargs)
                finally:
                    gc.collect()
                    cuda = getattr(torch_mod, "cuda", None) if torch_mod is not None else None
                    empty_fn = getattr(cuda, "empty_cache", None) if cuda is not None else None
                    if cuda is not None and callable(getattr(cuda, "is_available", None)) and cuda.is_available() and callable(empty_fn):
                        empty_fn()

            _wrapped_load._forge3d_load_trim = True  # type: ignore[attr-defined]
            return _wrapped_load

        wrapper = _make_load(modo, alvo)
        try:
            setattr(pipe, nome, wrapper)
            hooks[nome] = (orig_spec, wrapper)
        except (AttributeError, TypeError) as exc:
            sys.stderr.write(f"[trellis2_infer] aviso hook load_trim {nome}: {exc}\n")
    return hooks


def _abrir_imagem_back(args: argparse.Namespace) -> Any:
    raw = str(getattr(args, "imagem_back", "") or "").strip()
    if not raw:
        return None
    back_path = Path(raw).expanduser()
    if not back_path.is_file():
        return None
    from PIL import Image

    with Image.open(back_path) as im:
        im.load()
        return im.convert("RGBA")


def _garantir_rgba_sem_rembg(pipe: Any, img: Any) -> Any:
    """Garante RGBA com alfa util antes de ``preprocess_image`` quando ``pipe.rembg_model is None``."""
    if img is None:
        return img
    precisa = img.mode != "RGBA" and getattr(pipe, "rembg_model", None) is None
    if not precisa and hasattr(pipe, "rembg_model") and pipe.rembg_model is None:
        precisa = not _tem_alfa_transparente(img)
    if not precisa:
        return img
    from cutout_clean import recorte_estudio_emergencia_pil

    sys.stderr.write("[trellis2_infer] aviso imagem sem alfa com pipe.rembg_model=None; aplicando recorte_estudio_emergencia_pil\n")
    return recorte_estudio_emergencia_pil(img)


def _executar_pipe_inferencia(
    pipe: Any,
    img_front: Any,
    args: argparse.Namespace,
    img_back: Any = None,
    *,
    ss_steps: int | None = None,
    shape_steps: int | None = None,
    tex_steps: int | None = None,
) -> Any:
    """Executa ``pipe.run_multiview(front, back)`` quando ``img_back`` esta presente, ou ``pipe.run``."""
    base_steps = int(getattr(args, "steps", 25) or 25)
    ss_raw = ss_steps if ss_steps is not None else getattr(args, "ss_steps", None)
    sh_raw = shape_steps if shape_steps is not None else getattr(args, "shape_steps", None)
    tx_raw = tex_steps if tex_steps is not None else getattr(args, "tex_steps", None)
    ss_s = int(ss_raw if ss_raw is not None else base_steps)
    sh_s = int(sh_raw if sh_raw is not None else base_steps)
    tx_s = int(tx_raw if tx_raw is not None else base_steps)
    img_front = _garantir_rgba_sem_rembg(pipe, img_front)
    if img_back is not None:
        img_back = _garantir_rgba_sem_rembg(pipe, img_back)
        img_f = pipe.preprocess_image(img_front)
        img_b = pipe.preprocess_image(img_back)
        return pipe.run_multiview(
            front=img_f,
            back=img_b,
            seed=args.seed,
            pipeline_type=args.pipeline_type,
            sparse_structure_sampler_params={"steps": ss_s},
            shape_slat_sampler_params={"steps": sh_s, "guidance_strength": args.shape_guidance},
            tex_slat_sampler_params={"steps": tx_s, "guidance_strength": args.tex_guidance},
            max_num_tokens=args.max_tokens,
            sparse_structure_resolution=32,
            use_tiled=True,
            generate_texture_slat=True,
            front_axis=getattr(args, "front_axis", "z") or "z",
            blend_temperature=float(getattr(args, "blend_temperature", 2.0)),
        )
    return pipe.run(
        image=img_front,
        seed=args.seed,
        preprocess_image=True,
        pipeline_type=args.pipeline_type,
        sparse_structure_sampler_params={"steps": ss_s},
        shape_slat_sampler_params={"steps": sh_s, "guidance_strength": args.shape_guidance},
        tex_slat_sampler_params={"steps": tx_s, "guidance_strength": args.tex_guidance},
        max_num_tokens=args.max_tokens,
        sparse_structure_resolution=32,
        use_tiled=True,
        generate_texture_slat=True,
    )


def _executar_inferencia(
    args: argparse.Namespace,
    imagem_path: Path,
    img_pil: Any,
    models_dir: Path,
    repo_dir: Path,
    saida_dir: Path,
    resultado: dict[str, Any],
) -> None:
    if args.pipeline_type == "1024_cascade_chunked":
        import trellis2_chunked_1024 as _chunked

        saida_dir.mkdir(parents=True, exist_ok=True)
        _copiar_se_diferente(imagem_path, saida_dir / "input.png")
        if _tem_alfa_transparente(img_pil):
            _copiar_se_diferente(imagem_path, saida_dir / "input_rgba.png")
        destino_glb = saida_dir / "modelo.glb"
        res_c = _chunked.executar_chunked_1024(
            imagem_path,
            destino_glb,
            models_dir=models_dir,
            repo_dir=repo_dir,
            run_dir=saida_dir / "_chunked_1024_work",
            seed=int(args.seed),
            max_tokens=int(min(args.max_tokens, 20000)),
            decimation_target=int(args.decimation_target),
            keep_intermediates=False,
        )
        resultado.update(
            {
                "ok": True,
                "arquivo": "modelo.glb",
                "glb": str(destino_glb),
                "glb_bytes": int(res_c.get("glb_bytes") or destino_glb.stat().st_size),
                "faces": int(res_c.get("faces") or 0),
                "texture_size": int(res_c.get("texture_size") or args.texture_size),
                "multiview_back": False,
                "vram_pico_mb": float(res_c.get("peak_vram_mib") or 0.0),
                "tempos_s": {"total": float(res_c.get("total_wall_s") or 0.0)},
                "chunked_1024": res_c,
            }
        )
        return

    import torch

    resultado["torch"] = torch.__version__
    resultado["cuda_disponivel"] = bool(torch.cuda.is_available())
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA indisponivel na venv de TRELLIS.2")
    reset_stats = getattr(torch.cuda, "reset_peak_memory_stats", None)
    if callable(reset_stats):
        reset_stats()

    import cumesh
    import o_voxel

    _instalar_shims_comfy(models_dir, repo_dir)
    from trellis2_gguf.pipelines import Trellis2ImageTo3DPipeline, samplers as t2_samplers
    from trellis2_gguf.utils import gguf_utils

    _aplicar_patch_ggml(gguf_utils, torch)
    mv_patch_ok = _aplicar_patch_multiview_eixo(t2_samplers, torch)
    attn_meta = _optim.aplicar_attn_backend(os.environ.get("ATTN_BACKEND", "flash_attn"))
    flex_algo = _optim.aplicar_flex_gemm_algo(args.pipeline_type)
    ss_steps = int(args.ss_steps or os.environ.get("FORGE3D_TRELLIS2_SS_STEPS") or args.steps)
    shape_steps = int(args.shape_steps or os.environ.get("FORGE3D_TRELLIS2_SHAPE_STEPS") or args.steps)
    tex_steps = int(args.tex_steps or os.environ.get("FORGE3D_TRELLIS2_TEX_STEPS") or args.steps)
    sc_mode = (args.step_cache or os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE") or "none").strip().lower()
    sc_thresh = float(args.step_cache_thresh or os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_THRESH") or "0.12")
    comp_mode = (args.compile or os.environ.get("FORGE3D_TRELLIS2_COMPILE") or "0").strip().lower()
    sdnq_mode = _sdnq.resolver_modo_sdnq(os.environ.get("FORGE3D_TRELLIS2_SDNQ"))
    sdnq_dir = _sdnq.resolver_sdnq_dir(models_dir)
    usar_sdnq_hybrid = (
        args.quant == "BF16"
        and args.pipeline_type == "512"
        and (sdnq_mode == "hybrid" or (sdnq_mode == "auto" and _sdnq.sdnq_ckpts_prontos(sdnq_dir)))
    )
    if usar_sdnq_hybrid and comp_mode not in ("0", "off", "false"):
        sys.stderr.write(f"[trellis2_infer] info SDNQ hybrid ativo; forcando compile='0' (era {comp_mode!r})\n")
        comp_mode = "0"
    loader_meta = _sdnq.instalar_single_load_fixed(
        torch, models_dir, sdnq_hybrid=usar_sdnq_hybrid, sdnq_dir=sdnq_dir
    )
    defer_ss_ok = _optim.instalar_defer_ss_load(Trellis2ImageTo3DPipeline)
    cu_cache_meta = _optim.instalar_cu_seqlens_cache()

    saida_dir.mkdir(parents=True, exist_ok=True)
    _copiar_se_diferente(imagem_path, saida_dir / "input.png")
    if _tem_alfa_transparente(img_pil):
        _copiar_se_diferente(imagem_path, saida_dir / "input_rgba.png")

    pipe = None
    profiler = None
    step_ctrl = None
    mesh_out = None
    glb_obj = None
    img_back = None
    load_trim_hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
    try:
        img_back = _abrir_imagem_back(args)
        t0 = time.monotonic()
        is_bf16 = args.quant == "BF16"
        pipe = Trellis2ImageTo3DPipeline.from_pretrained(
            str(models_dir / "Trellis2"),
            keep_models_loaded=False,
            enable_gguf=not is_bf16,
            gguf_quant="Q8_0" if is_bf16 else args.quant,
            precision=None,
        )
        pipe.low_vram = True
        pipe.cuda()
        pipe.use_tiled_decoder_for_texture = bool(args.tiled_tex)
        profiler = _optim.instalar_profiler_estagios(pipe)
        compile_meta = _optim.aplicar_torch_compile(pipe, comp_mode, torch)
        step_ctrl = _optim.instalar_step_cache(pipe, mode=sc_mode, thresh=sc_thresh, torch_mod=torch)
        step_ctrl.reset({"ss": ss_steps, "shape_slat": shape_steps, "tex_slat": tex_steps})
        load_trim_hooks = _instalar_hooks_load_trim(pipe, torch)
        t_carga = time.monotonic()

        meshes = _executar_pipe_inferencia(
            pipe, img_pil, args, img_back=img_back,
            ss_steps=ss_steps, shape_steps=shape_steps, tex_steps=tex_steps,
        )
        t_inf = time.monotonic()
        mesh_out = meshes[0]

        pipe.move_all_to_cpu()
        gc.collect()
        if callable(getattr(torch.cuda, "empty_cache", None)):
            torch.cuda.empty_cache()

        glb_obj, to_glb_meta = _executar_to_glb_seguro(
            o_voxel,
            cumesh,
            mesh_out,
            decimation_target=args.decimation_target,
            texture_size=args.texture_size,
            remesh=not args.no_remesh,
            remesh_project=args.remesh_project,
            timeout_s=args.to_glb_timeout_s,
        )
        destino_glb = saida_dir / "modelo.glb"
        glb_obj.export(str(destino_glb))
        t_glb = time.monotonic()

        mv_meta: dict[str, Any] = (
            {
                "multiview_back": True,
                "multiview_eixo_patch": mv_patch_ok,
                "front_axis": getattr(args, "front_axis", "z") or "z",
                "vistas_usadas": ["front", "back"],
            }
            if img_back is not None
            else {"multiview_back": False}
        )
        resultado.update(
            {
                "ok": True,
                "arquivo": "modelo.glb",
                "glb": str(destino_glb),
                "glb_bytes": int(destino_glb.stat().st_size),
                "faces": _contar_faces_glb(glb_obj),
                "to_glb_meta": to_glb_meta,
                **mv_meta,
                "steps_estagios": {"ss": ss_steps, "shape_slat": shape_steps, "tex_slat": tex_steps},
                "tempos_estagios_s": profiler.resumo(),
                "step_cache_meta": step_ctrl.stats(),
                "keep_models_loaded": False,
                "pin_memory": False,
                "compile_meta": compile_meta,
                "attn_backend": attn_meta,
                "go_stack": {
                    "single_load_fixed": loader_meta,
                    "sdnq_mode": sdnq_mode,
                    "sdnq_hybrid": bool(loader_meta.get("sdnq_hybrid_ativo", False)),
                    "defer_ss_load": bool(defer_ss_ok),
                    "cu_seqlens_cache": {
                        "ativo": bool(cu_cache_meta.get("ativo", False)),
                        "hits": int(cu_cache_meta.get("hits", 0)),
                        "misses": int(cu_cache_meta.get("misses", 0)),
                        "entries": len(cu_cache_meta.get("cache", {})),
                    },
                    "flex_gemm_algo": flex_algo,
                    "to_glb_perfil": os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "standard").strip().lower() or "standard",
                },
                "vram_pico_mb": round(
                    (torch.cuda.max_memory_allocated() if callable(getattr(torch.cuda, "max_memory_allocated", None)) else 0.0)
                    / (1024**2),
                    1,
                ),
                "vram_reservada_mb": round(
                    (torch.cuda.max_memory_reserved() if callable(getattr(torch.cuda, "max_memory_reserved", None)) else 0.0)
                    / (1024**2),
                    1,
                ),
                "tempos_s": {
                    "carga": round(t_carga - t0, 3),
                    "inferencia": round(t_inf - t_carga, 3),
                    "to_glb": round(t_glb - t_inf, 3),
                    "total": round(t_glb - t0, 3),
                },
            }
        )
    finally:
        if pipe is not None:
            for nome_h, (orig_spec, wrapper) in list(load_trim_hooks.items()):
                _optim._restaurar_attr_capturado(pipe, nome_h, orig_spec, wrapper)
            if step_ctrl is not None and callable(getattr(step_ctrl, "desinstalar", None)):
                step_ctrl.desinstalar()
            _optim.desinstalar_otimizacoes_pipe(pipe, grupo="compile")
            if profiler is not None and callable(getattr(profiler, "desinstalar", None)):
                profiler.desinstalar()
            pipe.move_all_to_cpu()
        del mesh_out, glb_obj, pipe, img_back
        gc.collect()
        if torch.cuda.is_available() and callable(getattr(torch.cuda, "empty_cache", None)):
            torch.cuda.empty_cache()


def main(argv: list[str] | None = None) -> int:
    args = _construir_parser().parse_args(argv)
    saida_dir, resultado_path = Path(args.saida_dir).expanduser(), Path(args.resultado).expanduser()
    resultado: dict[str, Any] = {
        "ok": False, "provedor": "trellis2_local", "modelo": args.modelo, "seed": args.seed,
        "quant": args.quant, "pipeline_type": args.pipeline_type, "steps": args.steps,
        "shape_guidance": args.shape_guidance, "tex_guidance": args.tex_guidance,
        "decimation_target": args.decimation_target, "texture_size": args.texture_size, "remesh_project": args.remesh_project,
    }
    try:
        imagem_path, models_dir, repo_dir, img_pil = _validar_parametros(args)
        _executar_inferencia(args, imagem_path, img_pil, models_dir, repo_dir, saida_dir, resultado)
        return 0
    except (ValueError, FileNotFoundError, OSError) as exc:
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_infer] erro de validacao: {msg}\n")
        return 2
    except Exception as exc:  # noqa: BLE001 - erro vira arquivo JSON e stderr, nunca stdout
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_infer] falha na inferencia: {msg}\n")
        return 1
    finally:
        _salvar_json(resultado_path, resultado)


if __name__ == "__main__":
    raise SystemExit(main())
