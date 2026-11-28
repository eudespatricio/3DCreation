#!/usr/bin/env python3
"""Otimizacoes opt-in/auto para TRELLIS.2-4B em GPU 6 GB (RTX 3060 sm_86, I9/D26)."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
from trellis2_step_cache import StepCacheController, instalar_step_cache  # noqa: E402,F401


def mem_disponivel_mb() -> int | None:
    """Le ``MemAvailable`` em MiB de ``/proc/meminfo`` quando disponivel."""
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return None
    try:
        for linha in meminfo.read_text(encoding="utf-8").splitlines():
            if linha.startswith("MemAvailable:"):
                partes = linha.split()
                if len(partes) >= 2:
                    return int(partes[1]) // 1024
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"[trellis2_optim] aviso leitura MemAvailable: {exc}\n")
    return None


def resolver_keep_loaded(
    modo: str, pipeline_type: str, quant: str, mem_avail_mb: int | None = None
) -> bool:
    """Resolve se o worker deve manter os modelos deserializados em CPU RAM entre jobs."""
    norm = str(modo or "auto").strip().lower()
    if norm in ("1", "true", "on"):
        return True
    if norm in ("0", "false", "off"):
        return False
    if norm != "auto":
        raise ValueError(f"keep_loaded invalido: {modo!r}")
    if str(pipeline_type or "512").strip().lower() != "512":
        return False
    limiar = 26000 if str(quant or "BF16").strip().upper() == "BF16" else 9000
    return mem_avail_mb is None or mem_avail_mb >= limiar


def resolver_pin_memory(
    modo: str,
    keep_loaded: bool,
    pipeline_type: str,
    quant: str,
    mem_avail_mb: int | None = None,
) -> bool:
    """Resolve se pesos CPU do pipeline devem usar ``pin_memory()`` para swap assincrono."""
    norm = str(modo or "0").strip().lower()
    if norm in ("0", "false", "off"):
        return False
    if norm in ("1", "true", "on"):
        return bool(keep_loaded)
    if norm != "auto":
        raise ValueError(f"pin_memory invalido: {modo!r}")
    if not keep_loaded or str(pipeline_type or "512").strip().lower() != "512":
        return False
    limiar = 16000 if str(quant or "BF16").strip().upper() == "BF16" else 12000
    return mem_avail_mb is not None and mem_avail_mb >= limiar


class StageProfiler:
    """Cronometra estagios do TRELLIS.2 e tempo de swap CPU<->GPU sem alterar saida."""

    _CHAVES = ("cond", "ss", "shape_slat", "tex_slat", "decode_shape", "decode_tex", "swap_s")

    def __init__(self, pipe: Any) -> None:
        self.pipe = pipe
        self._tempos: dict[str, float] = {k: 0.0 for k in self._CHAVES}
        self._wrapped_models: set[int] = set()
        self._instalar_hooks_pipe()

    def reset(self) -> None:
        for k in self._CHAVES:
            self._tempos[k] = 0.0
        self._wrapped_models.clear()
        self._embrulhar_modelos_existentes()

    @property
    def tempos_estagios_s(self) -> dict[str, float]:
        return self.resumo()

    def resumo(self) -> dict[str, float]:
        return {k: round(float(self._tempos.get(k, 0.0)), 3) for k in self._CHAVES}

    def __enter__(self) -> StageProfiler:
        self.reset()
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None

    def _somar(self, chave: str, dt: float) -> None:
        self._tempos[chave] = float(self._tempos.get(chave, 0.0)) + max(0.0, float(dt))

    def _embrulhar_modulo_swap(self, mod: Any) -> None:
        if mod is None or id(mod) in self._wrapped_models:
            return
        self._wrapped_models.add(id(mod))
        for attr in ("to", "cpu", "cuda"):
            orig = getattr(mod, attr, None)
            if not callable(orig) or getattr(orig, "_forge3d_swap_prof", False):
                continue

            def _make_swap(orig_fn: Any) -> Any:
                def _wrapped_swap(*args: Any, **kwargs: Any) -> Any:
                    t0 = time.monotonic()
                    try:
                        return orig_fn(*args, **kwargs)
                    finally:
                        self._somar("swap_s", time.monotonic() - t0)

                _wrapped_swap._forge3d_swap_prof = True  # type: ignore[attr-defined]
                return _wrapped_swap

            try:
                setattr(mod, attr, _make_swap(orig))
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_optim] aviso hook swap {attr}: {exc}\n")

    def _embrulhar_modelos_existentes(self) -> None:
        modelos = getattr(self.pipe, "models", None)
        if isinstance(modelos, dict):
            for mod in modelos.values():
                self._embrulhar_modulo_swap(mod)
        icm = getattr(self.pipe, "image_cond_model", None)
        if icm is not None:
            self._embrulhar_modulo_swap(icm)

    def _instalar_hooks_pipe(self) -> None:
        mapa = (
            ("get_cond", "cond"),
            ("get_proj_cond_ss", "cond"),
            ("sample_sparse_structure", "ss"),
            ("sample_shape_slat", "shape_slat"),
            ("sample_shape_slat_cascade", "shape_slat"),
            ("sample_tex_slat", "tex_slat"),
            ("decode_shape_slat", "decode_shape"),
            ("decode_tex_slat", "decode_tex"),
        )
        for metodo, chave in mapa:
            orig = getattr(self.pipe, metodo, None)
            if not callable(orig) or getattr(orig, "_forge3d_stage_prof", False):
                continue

            def _make_stage(orig_fn: Any, ch: str) -> Any:
                def _wrapped_stage(*args: Any, **kwargs: Any) -> Any:
                    self._embrulhar_modelos_existentes()
                    t0 = time.monotonic()
                    try:
                        return orig_fn(*args, **kwargs)
                    finally:
                        self._somar(ch, time.monotonic() - t0)
                        self._embrulhar_modelos_existentes()

                _wrapped_stage._forge3d_stage_prof = True  # type: ignore[attr-defined]
                return _wrapped_stage

            try:
                setattr(self.pipe, metodo, _make_stage(orig, chave))
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_optim] aviso hook estagio {metodo}: {exc}\n")

        for loader in (
            "load_image_cond_model",
            "load_sparse_structure_model",
            "load_shape_slat_flow_model_512",
            "load_shape_slat_flow_model_1024",
            "load_tex_slat_flow_model_512",
            "load_tex_slat_flow_model_1024",
            "load_shape_slat_decoder",
            "load_tex_slat_decoder",
        ):
            orig_l = getattr(self.pipe, loader, None)
            if not callable(orig_l) or getattr(orig_l, "_forge3d_loader_prof", False):
                continue

            def _make_loader(orig_fn: Any) -> Any:
                def _wrapped_loader(*args: Any, **kwargs: Any) -> Any:
                    res = orig_fn(*args, **kwargs)
                    self._embrulhar_modelos_existentes()
                    return res

                _wrapped_loader._forge3d_loader_prof = True  # type: ignore[attr-defined]
                return _wrapped_loader

            try:
                setattr(self.pipe, loader, _make_loader(orig_l))
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_optim] aviso hook loader {loader}: {exc}\n")


def instalar_profiler_estagios(pipe: Any) -> StageProfiler:
    """Anexa ``StageProfiler`` ao pipeline TRELLIS.2 e devolve o controlador."""
    return StageProfiler(pipe)


def _pin_e_wrap_modulo(mod: Any, torch_mod: Any, info: dict[str, Any]) -> None:
    if mod is None or not info.get("ativo") or getattr(mod, "_forge3d_pinned", False):
        return
    try:
        if hasattr(mod, "parameters"):
            for param in mod.parameters():
                if not getattr(param, "is_cuda", False) and not param.is_pinned():
                    param.data = param.data.pin_memory()
                    info["tensors_pinned"] += 1
        orig_to = getattr(mod, "to", None)
        if callable(orig_to) and not getattr(orig_to, "_forge3d_non_blocking", False):

            def _to_nb(*args: Any, **kwargs: Any) -> Any:
                if getattr(mod, "_forge3d_no_nb", False):
                    return orig_to(*args, **kwargs)
                alvo = args[0] if args else kwargs.get("device")
                eh_cuda = str(alvo).startswith("cuda") or (
                    hasattr(torch_mod, "device") and isinstance(alvo, torch_mod.device) and alvo.type == "cuda"
                )
                if eh_cuda and "non_blocking" not in kwargs:
                    try:
                        return orig_to(*args, **{**kwargs, "non_blocking": True})
                    except TypeError as exc:
                        if "non_blocking" not in str(exc):
                            raise
                        mod._forge3d_no_nb = True
                        sys.stderr.write(f"[trellis2_optim] {type(mod).__name__}.to sem non_blocking; fallback sync\n")
                return orig_to(*args, **kwargs)

            _to_nb._forge3d_non_blocking = True  # type: ignore[attr-defined]
            mod.to = _to_nb
        mod._forge3d_pinned = True
    except RuntimeError as exc:
        info["ativo"] = False
        info["erro"] = str(exc)
        sys.stderr.write(f"[trellis2_optim] aviso pin_memory desativado: {exc}\n")


def aplicar_pinned_offload(pipe: Any, torch_mod: Any) -> dict[str, Any]:
    """Fixa pesos em RAM *pinned* para streaming assincrono CPU->GPU com ``non_blocking=True``."""
    info: dict[str, Any] = {"ativo": True, "tensors_pinned": 0}
    modelos = getattr(pipe, "models", None)
    if isinstance(modelos, dict):
        for mod in modelos.values():
            _pin_e_wrap_modulo(mod, torch_mod, info)
    _pin_e_wrap_modulo(getattr(pipe, "image_cond_model", None), torch_mod, info)
    for loader in (
        "load_image_cond_model",
        "load_sparse_structure_model",
        "load_shape_slat_flow_model_512",
        "load_tex_slat_flow_model_512",
        "load_shape_slat_decoder",
        "load_tex_slat_decoder",
    ):
        orig = getattr(pipe, loader, None)
        if not callable(orig) or getattr(orig, "_forge3d_pin_loader", False):
            continue

        def _make_loader(orig_fn: Any) -> Any:
            def _wrapped(*args: Any, **kwargs: Any) -> Any:
                res = orig_fn(*args, **kwargs)
                ms = getattr(pipe, "models", None)
                if isinstance(ms, dict):
                    for m in ms.values():
                        _pin_e_wrap_modulo(m, torch_mod, info)
                _pin_e_wrap_modulo(getattr(pipe, "image_cond_model", None), torch_mod, info)
                return res

            _wrapped._forge3d_pin_loader = True  # type: ignore[attr-defined]
            return _wrapped

        setattr(pipe, loader, _make_loader(orig))
    return info


def aplicar_torch_compile(pipe: Any, mode: str, torch_mod: Any) -> dict[str, Any]:
    """Aplica ``torch.compile`` seletivo nos DiTs com fallback explicito para eager."""
    norm = str(mode or "0").strip().lower()
    if norm in ("0", "off", "false"):
        return {"ativo": False, "mode": "0", "compilados": []}
    if norm == "1":
        norm = "default"
    info: dict[str, Any] = {"ativo": True, "mode": norm, "compilados": [], "erros": {}}

    def _fazer_safe_forward(mod_ref: Any, mod_name: str, orig_fn: Any, compiled_fn: Any) -> Any:
        failed = [False]

        def _safe_forward(*args: Any, **kwargs: Any) -> Any:
            if failed[0]:
                return orig_fn(*args, **kwargs)
            try:
                return compiled_fn(*args, **kwargs)
            except (RuntimeError, AssertionError, TypeError, ValueError) as exc:
                failed[0] = True
                info["erros"][mod_name] = f"{type(exc).__name__}: {exc}"
                sys.stderr.write(
                    f"[trellis2_optim] aviso torch.compile runtime falhou em {mod_name} (fallback eager): {exc}\n"
                )
                mod_ref.forward = orig_fn
                return orig_fn(*args, **kwargs)

        return _safe_forward

    def _compilar_disponiveis() -> None:
        modelos = getattr(pipe, "models", None)
        if not isinstance(modelos, dict) or not hasattr(torch_mod, "compile"):
            return
        for nome in ("sparse_structure_flow_model", "shape_slat_flow_model_512", "tex_slat_flow_model_512"):
            mod = modelos.get(nome)
            if mod is None or getattr(mod, "_forge3d_compiled", False):
                continue
            try:
                use_mode = norm if nome == "sparse_structure_flow_model" else "default"
                dyn = nome != "sparse_structure_flow_model"
                orig_forward = mod.forward
                compiled_fn = torch_mod.compile(orig_forward, mode=use_mode, dynamic=dyn)
                mod.forward = _fazer_safe_forward(mod, nome, orig_forward, compiled_fn)
                mod._forge3d_compiled = True
                if nome not in info["compilados"]:
                    info["compilados"].append(nome)
            except (RuntimeError, TypeError, ValueError, OSError) as exc:
                info["erros"][nome] = str(exc)
                sys.stderr.write(f"[trellis2_optim] aviso torch.compile falhou em {nome} (fallback eager): {exc}\n")
                mod._forge3d_compiled = True

    _compilar_disponiveis()
    for loader in ("load_sparse_structure_model", "load_shape_slat_flow_model_512", "load_tex_slat_flow_model_512"):
        orig = getattr(pipe, loader, None)
        if not callable(orig) or getattr(orig, "_forge3d_comp_loader", False):
            continue

        def _make_loader(orig_fn: Any) -> Any:
            def _wrapped(*args: Any, **kwargs: Any) -> Any:
                res = orig_fn(*args, **kwargs)
                _compilar_disponiveis()
                return res

            _wrapped._forge3d_comp_loader = True  # type: ignore[attr-defined]
            return _wrapped

        setattr(pipe, loader, _make_loader(orig))
    return info


def aplicar_attn_backend(backend: str) -> dict[str, Any]:
    """Configura backend de atencao em runtime (incluindo ``sageattn`` via ``sageattention``)."""
    norm = str(backend or "flash_attn").strip()
    if norm == "sageattn":
        try:
            import sageattention  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("ATTN_BACKEND='sageattn' exige pacote sageattention instalado na venv") from exc
        sage_fn = getattr(sageattention, "sageattn", None)
        if not callable(sage_fn):
            raise RuntimeError("pacote sageattention sem funcao sageattn")
        _patchear_sage_trellis2(sage_fn)
        return {"backend": "sageattn", "sageattention_patched": True}

    if "trellis2_gguf.modules.attention.config" in sys.modules:
        attn_cfg = sys.modules["trellis2_gguf.modules.attention.config"]
        attn_cfg.BACKEND = norm
    # Nota: windowed_attn nao implementa 'sdpa'; mantemos sparse ATTN seguro em flash_attn fora de full_attn
    if norm == "sdpa" and "trellis2_gguf.modules.sparse.attention.full_attn" in sys.modules:
        _patchear_sparse_sdpa()
    return {"backend": norm, "sageattention_patched": False}


def _patchear_sparse_sdpa() -> None:
    mod_sp = sys.modules.get("trellis2_gguf.modules.sparse.attention.full_attn")
    cfg_sp = sys.modules.get("trellis2_gguf.modules.sparse.config")
    if mod_sp is None or cfg_sp is None:
        return
    orig_fn = getattr(mod_sp, "sparse_scaled_dot_product_attention", None)
    if not callable(orig_fn) or getattr(orig_fn, "_forge3d_sdpa_wrap", False):
        return

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        prev = cfg_sp.ATTN
        cfg_sp.ATTN = "sdpa"
        try:
            return orig_fn(*args, **kwargs)
        finally:
            cfg_sp.ATTN = prev

    _wrapped._forge3d_sdpa_wrap = True  # type: ignore[attr-defined]
    mod_sp.sparse_scaled_dot_product_attention = _wrapped


def _patchear_sage_trellis2(sage_fn: Any) -> None:
    dense_mod = sys.modules.get("trellis2_gguf.modules.attention.full_attn")
    if dense_mod is not None and not getattr(dense_mod.scaled_dot_product_attention, "_forge3d_sage", False):
        orig_dense = dense_mod.scaled_dot_product_attention

        def _sage_dense(*args: Any, **kwargs: Any) -> Any:
            if len(args) + len(kwargs) == 1:
                qkv = args[0] if args else kwargs["qkv"]
                q, k, v = qkv.unbind(dim=2)
            elif len(args) + len(kwargs) == 2:
                q = args[0] if args else kwargs["q"]
                kv = args[1] if len(args) > 1 else kwargs["kv"]
                k, v = kv.unbind(dim=2)
            else:
                q = args[0] if args else kwargs["q"]
                k = args[1] if len(args) > 1 else kwargs["k"]
                v = args[2] if len(args) > 2 else kwargs["v"]
            if q.shape[-1] in (64, 96, 128) and q.shape[-1] == k.shape[-1] == v.shape[-1]:
                return sage_fn(q, k, v, tensor_layout="NHD", is_causal=False)
            return orig_dense(*args, **kwargs)

        _sage_dense._forge3d_sage = True  # type: ignore[attr-defined]
        dense_mod.scaled_dot_product_attention = _sage_dense

    sp_mod = sys.modules.get("trellis2_gguf.modules.sparse.attention.full_attn")
    if sp_mod is not None and not getattr(sp_mod.sparse_scaled_dot_product_attention, "_forge3d_sage", False):
        orig_sp = sp_mod.sparse_scaled_dot_product_attention

        def _sage_sparse(*args: Any, **kwargs: Any) -> Any:
            n_args = len(args) + len(kwargs)
            s_ref = None
            n_batch = 0
            if n_args == 1:
                qkv = args[0] if args else kwargs["qkv"]
                s_ref, n_batch = qkv, qkv.shape[0]
                if n_batch == 1 and qkv.feats.shape[-1] in (64, 96, 128):
                    q, k, v = qkv.feats.unbind(dim=1)
                    out = sage_fn(q.unsqueeze(0), k.unsqueeze(0), v.unsqueeze(0), tensor_layout="NHD", is_causal=False)[0]
                    return s_ref.replace(out)
            elif n_args == 2:
                q = args[0] if args else kwargs["q"]
                kv = args[1] if len(args) > 1 else kwargs["kv"]
                n_batch = q.shape[0]
                q_t = q.feats.unsqueeze(0) if sp_mod._is_varlen(q) else q
                k_raw, v_raw = (kv.feats.unbind(dim=1) if sp_mod._is_varlen(kv) else kv.unbind(dim=2))
                k_t = k_raw.unsqueeze(0) if sp_mod._is_varlen(kv) else k_raw
                v_t = v_raw.unsqueeze(0) if sp_mod._is_varlen(kv) else v_raw
                if n_batch == 1 and q_t.shape[-1] in (64, 96, 128):
                    out = sage_fn(q_t, k_t, v_t, tensor_layout="NHD", is_causal=False)
                    return q.replace(out[0]) if sp_mod._is_varlen(q) else out
            return orig_sp(*args, **kwargs)

        _sage_sparse._forge3d_sage = True  # type: ignore[attr-defined]
        sp_mod.sparse_scaled_dot_product_attention = _sage_sparse


def medir_bordas_glb(glb_obj: Any) -> tuple[int, int]:
    """Conta ``(bordas_abertas, arestas_totais)`` soldando vertices 3D a 1e-5m sem falhar em mocks."""
    meshes = [glb_obj] if getattr(glb_obj, "faces", None) is not None else (
        [g for g in glb_obj.geometry.values() if getattr(g, "faces", None) is not None]
        if isinstance(getattr(glb_obj, "geometry", None), dict) else []
    )
    bo_tot = ar_tot = 0
    for m in meshes:
        faces = getattr(m, "faces", None)
        verts = getattr(m, "vertices", None)
        try:
            if faces is None or len(faces) <= 0:
                continue
        except TypeError:
            continue
        try:
            import numpy as np

            arr = np.asarray(faces, dtype=np.int64)
            if arr.ndim != 2 or arr.shape[1] < 3:
                continue
            if verts is not None:
                v_arr = np.asarray(verts, dtype=np.float64)
                if v_arr.ndim == 2 and v_arr.shape[1] >= 3 and len(v_arr) > int(arr.max()):
                    _, inv = np.unique(np.round(v_arr[:, :3] * 1e5).astype(np.int64), axis=0, return_inverse=True)
                    arr = inv[arr]
            edges = np.sort(np.concatenate([arr[:, [0, 1]], arr[:, [1, 2]], arr[:, [2, 0]]], axis=0), axis=1)
            edges = edges[edges[:, 0] != edges[:, 1]]
            _, counts = np.unique(edges, axis=0, return_counts=True)
            bo_tot += int((counts == 1).sum())
            ar_tot += int(len(counts))
        except ImportError:
            v_map: list[int] | None = None
            if verts is not None:
                v_ids: dict[tuple[int, int, int], int] = {}
                v_map = [v_ids.setdefault((round(float(v[0]) * 1e5), round(float(v[1]) * 1e5), round(float(v[2]) * 1e5)), len(v_ids)) for v in verts if len(v) >= 3]
            counts_py: dict[tuple[int, int], int] = {}
            for f in faces:
                if len(f) < 3:
                    continue
                a, b, c = int(f[0]), int(f[1]), int(f[2])
                if v_map is not None and max(a, b, c) < len(v_map):
                    a, b, c = v_map[a], v_map[b], v_map[c]
                for u, v in ((a, b), (b, c), (c, a)):
                    if u != v:
                        counts_py[(u, v) if u <= v else (v, u)] = counts_py.get((u, v) if u <= v else (v, u), 0) + 1
            ar_tot += len(counts_py)
            bo_tot += sum(1 for cnt in counts_py.values() if cnt == 1)
    return bo_tot, ar_tot
