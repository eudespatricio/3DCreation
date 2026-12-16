"""Trellis2 multiview."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any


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
