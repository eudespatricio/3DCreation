#!/usr/bin/env python3
"""Controlador training-free de step/feature cache (MagCache / TaylorSeer) para TRELLIS.2."""

from __future__ import annotations

import math
import sys
import types
from typing import Any

_CACHE_MODELOS_FLOW = (
    "sparse_structure_flow_model",
    "shape_slat_flow_model_512",
    "shape_slat_flow_model_1024",
    "tex_slat_flow_model_512",
    "tex_slat_flow_model_1024",
)
_ALIAS_ESTAGIO_MODELO = {
    "sparse_structure_flow_model": "ss",
    "shape_slat_flow_model_512": "shape_slat",
    "shape_slat_flow_model_1024": "shape_slat",
    "tex_slat_flow_model_512": "tex_slat",
    "tex_slat_flow_model_1024": "tex_slat",
}
_WARMUP_MODO = {"none": 0, "magcache": 2, "taylorseer": 3}


def _extrair_t_escalar(t: Any) -> float:
    if hasattr(t, "flatten"):
        flat = t.flatten()
        if hasattr(flat, "numel") and flat.numel() == 0:
            raise ValueError("timestep tensor vazio")
        return float(flat[0].item())
    if hasattr(t, "item"):
        return float(t.item())
    if isinstance(t, (list, tuple)) and t:
        return float(t[0])
    return float(t)


def _extrair_feats(tensor: Any) -> Any:
    return tensor.feats if hasattr(tensor, "feats") else tensor


def _para_float32(tensor: Any) -> Any:
    return tensor.float() if hasattr(tensor, "float") else tensor


def _como_dtype(tensor: Any, ref: Any) -> Any:
    dtype = getattr(ref, "dtype", None)
    device = getattr(ref, "device", None)
    need_dtype = dtype is not None and getattr(tensor, "dtype", None) != dtype
    need_dev = device is not None and getattr(tensor, "device", None) != device
    if hasattr(tensor, "to") and (need_dtype or need_dev):
        kwargs: dict[str, Any] = {}
        if need_dtype:
            kwargs["dtype"] = dtype
        if need_dev:
            kwargs["device"] = device
        return tensor.to(**kwargs)
    return tensor


def _norma_float(tensor: Any, torch_mod: Any) -> float:
    if hasattr(tensor, "norm"):
        n = tensor.norm()
    elif torch_mod is not None and hasattr(torch_mod, "norm"):
        n = torch_mod.norm(tensor)
    else:
        n = (tensor * tensor).sum() ** 0.5
    return float(n.item() if hasattr(n, "item") else n)


def _novo_estado_stream() -> dict[str, Any]:
    return {
        "step": 0,
        "consec_skips": 0,
        "err_acc": 0.0,
        "gamma_ema": 1.0,
        "hist": [],
        "last_feats": None,
        "last_norm": None,
        "prev_norm": None,
    }


class StepCacheController:
    """Controlador *training-free* de feature/velocity cache (MagCache / TaylorSeer) para DiTs."""

    def __init__(self, pipe: Any, mode: str = "none", thresh: float = 0.12, torch_mod: Any = None) -> None:
        norm = str(mode or "none").strip().lower()
        if norm not in _WARMUP_MODO:
            raise ValueError(f"step_cache invalido: {mode!r}")
        if not math.isfinite(float(thresh)) or not (0.0 < float(thresh) <= 1.0):
            raise ValueError(f"step_cache_thresh invalido: {thresh!r}")
        self.pipe = pipe
        self.mode = norm
        self.thresh = float(thresh)
        self.torch_mod = torch_mod
        self.total_calls = 0
        self.skipped_calls = 0
        self._steps_map: dict[str, int] = {}
        self._streams: dict[str, dict[str, Any]] = {}
        self._model_stream_state: dict[str, dict[str, Any]] = {}
        self._patched_ids: set[int] = set()
        self._instalar_loaders()
        self._patchear_existentes()

    def reset(self, total_steps_map: dict[str, int] | None = None) -> None:
        self.total_calls = 0
        self.skipped_calls = 0
        self._steps_map = dict(total_steps_map or {})
        self._streams.clear()
        self._model_stream_state.clear()
        self._patchear_existentes()

    def stats(self) -> dict[str, Any]:
        ratio = (self.skipped_calls / self.total_calls) if self.total_calls > 0 else 0.0
        return {
            "mode": self.mode,
            "thresh": self.thresh,
            "total_calls": self.total_calls,
            "skipped_calls": self.skipped_calls,
            "skip_ratio": round(ratio, 4),
        }

    def _total_steps_modelo(self, nome_modelo: str) -> int | None:
        if nome_modelo in self._steps_map:
            return int(self._steps_map[nome_modelo])
        alias = _ALIAS_ESTAGIO_MODELO.get(nome_modelo)
        if alias and alias in self._steps_map:
            return int(self._steps_map[alias])
        return None

    def _instalar_loaders(self) -> None:
        for loader in (
            "load_sparse_structure_model",
            "load_shape_slat_flow_model_512",
            "load_shape_slat_flow_model_1024",
            "load_tex_slat_flow_model_512",
            "load_tex_slat_flow_model_1024",
        ):
            orig = getattr(self.pipe, loader, None)
            if not callable(orig) or getattr(orig, "_forge3d_sc_loader", False):
                continue

            def _make_loader(orig_fn: Any) -> Any:
                def _wrapped_loader(*args: Any, **kwargs: Any) -> Any:
                    res = orig_fn(*args, **kwargs)
                    self._patchear_existentes()
                    return res

                _wrapped_loader._forge3d_sc_loader = True  # type: ignore[attr-defined]
                return _wrapped_loader

            try:
                setattr(self.pipe, loader, _make_loader(orig))
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_step_cache] aviso loader {loader}: {exc}\n")

    def _patchear_existentes(self) -> None:
        modelos = getattr(self.pipe, "models", None)
        if not isinstance(modelos, dict):
            return
        for nome in _CACHE_MODELOS_FLOW:
            mod = modelos.get(nome)
            if mod is not None:
                self._patchear_modelo(nome, mod)

    def _identificar_stream(self, nome_modelo: str, t_val: float, batch_sz: int = 1) -> dict[str, Any]:
        ms = self._model_stream_state.setdefault(nome_modelo, {"last_t": None, "call_idx": 0})
        if ms["last_t"] is None or abs(float(ms["last_t"]) - t_val) > 1e-4:
            ms["last_t"] = t_val
            ms["call_idx"] = 0
        else:
            ms["call_idx"] += 1
        sid = "pos" if ms["call_idx"] == 0 else f"neg_{ms['call_idx']}"
        return self._streams.setdefault(f"{nome_modelo}:b{batch_sz}:{sid}", _novo_estado_stream())

    def _pode_pular_magcache(self, st: dict[str, Any], total_steps: int | None) -> tuple[bool, float]:
        step = st["step"]
        if step < _WARMUP_MODO["magcache"] or st["last_feats"] is None:
            return False, 1.0
        if total_steps is not None and step >= total_steps - 1:
            return False, 1.0
        if st["consec_skips"] >= 2:
            return False, 1.0
        gamma = float(st["gamma_ema"])
        erro_est = float(st["err_acc"]) + abs(1.0 - gamma)
        return erro_est <= self.thresh, gamma

    def _prever_magcache(self, st: dict[str, Any], gamma: float) -> Any:
        st["consec_skips"] += 1
        st["err_acc"] += abs(1.0 - gamma) + 0.03
        st["step"] += 1
        return st["last_feats"] * gamma

    def _atualizar_magcache(self, st: dict[str, Any], feat_f32: Any) -> None:
        norm = max(_norma_float(feat_f32, self.torch_mod), 1e-6)
        if st["last_norm"] is not None:
            raz = max(0.5, min(1.5, norm / max(float(st["last_norm"]), 1e-6)))
            st["gamma_ema"] = 0.6 * raz + 0.4 * float(st["gamma_ema"])
        st["prev_norm"] = st["last_norm"]
        st["last_norm"] = norm
        st["last_feats"] = feat_f32.detach().clone() if hasattr(feat_f32, "detach") else feat_f32
        st["consec_skips"] = 0
        st["err_acc"] = 0.0
        st["step"] += 1

    def _pode_pular_taylor(self, st: dict[str, Any], total_steps: int | None) -> bool:
        step = st["step"]
        if step < _WARMUP_MODO["taylorseer"] or len(st["hist"]) < 2:
            return False
        if total_steps is not None and step >= total_steps - 1:
            return False
        if st["consec_skips"] >= 1:
            return False
        return True

    def _prever_taylor(self, st: dict[str, Any], t_val: float) -> Any:
        hist = st["hist"]
        t_i, f_i = hist[-1]
        t_im1, f_im1 = hist[-2]
        dt = t_i - t_im1
        if abs(dt) < 1e-8:
            dt = -1e-8 if dt < 0 else 1e-8
        k = max(-2.5, min(2.5, (t_val - t_i) / dt))
        pred = f_i + (f_i - f_im1) * k
        if len(hist) >= 3:
            _, f_im2 = hist[-3]
            d2 = f_i - (f_im1 * 2.0) + f_im2
            pred = pred + d2 * (0.5 * k * (k - 1.0))
        st["consec_skips"] += 1
        st["step"] += 1
        return pred

    def _atualizar_taylor(self, st: dict[str, Any], t_val: float, feat_f32: Any) -> None:
        copia = feat_f32.detach().clone() if hasattr(feat_f32, "detach") else feat_f32
        st["hist"].append((float(t_val), copia))
        if len(st["hist"]) > 3:
            st["hist"] = st["hist"][-3:]
        st["consec_skips"] = 0
        st["step"] += 1

    def _patchear_modelo(self, nome_modelo: str, mod: Any) -> None:
        if id(mod) in self._patched_ids:
            return
        orig_forward = getattr(mod, "forward", None)
        if not callable(orig_forward):
            return
        self._patched_ids.add(id(mod))
        ctrl = self

        def _cached_forward(self_mod: Any, x: Any, t: Any, cond: Any = None, *args: Any, **kwargs: Any) -> Any:
            _ = self_mod
            ctrl.total_calls += 1
            if ctrl.mode == "none":
                return orig_forward(x, t, cond, *args, **kwargs)
            t_val = _extrair_t_escalar(t)
            shp = getattr(x, "shape", None)
            batch_sz = int(shp[0]) if shp and len(shp) > 0 else 1
            st = ctrl._identificar_stream(nome_modelo, t_val, batch_sz)
            total_steps = ctrl._total_steps_modelo(nome_modelo)
            if ctrl.mode == "magcache":
                pular, gamma = ctrl._pode_pular_magcache(st, total_steps)
                if pular:
                    ctrl.skipped_calls += 1
                    pred_f32 = ctrl._prever_magcache(st, gamma)
                    pred = _como_dtype(pred_f32, _extrair_feats(x))
                    return x.replace(pred) if hasattr(x, "replace") else pred
                out = orig_forward(x, t, cond, *args, **kwargs)
                ctrl._atualizar_magcache(st, _para_float32(_extrair_feats(out)))
                return out

            if ctrl._pode_pular_taylor(st, total_steps):
                ctrl.skipped_calls += 1
                pred_f32 = ctrl._prever_taylor(st, t_val)
                pred = _como_dtype(pred_f32, _extrair_feats(x))
                return x.replace(pred) if hasattr(x, "replace") else pred
            out = orig_forward(x, t, cond, *args, **kwargs)
            ctrl._atualizar_taylor(st, t_val, _para_float32(_extrair_feats(out)))
            return out

        mod.forward = types.MethodType(_cached_forward, mod)


def instalar_step_cache(
    pipe: Any, mode: str = "none", thresh: float = 0.12, torch_mod: Any = None
) -> StepCacheController:
    """Instala ``StepCacheController`` (MagCache/TaylorSeer) nos DiTs do pipeline."""
    return StepCacheController(pipe, mode=mode, thresh=thresh, torch_mod=torch_mod)
