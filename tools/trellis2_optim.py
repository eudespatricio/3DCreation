#!/usr/bin/env python3
"""Otimizacoes opt-in/auto para TRELLIS.2-4B em GPU 6 GB (RTX 3060 sm_86, I9/D26)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
from trellis2_step_cache import (  # noqa: E402,F401
    StepCacheController,
    _capturar_attr_original,
    _fazer_ref,
    _invocar_attr_capturado,
    _restaurar_attr_capturado,
    instalar_step_cache,
)



if __package__:
    from .trellis2_profiler import (  # noqa: F401
        mem_disponivel_mb,
        resolver_keep_loaded,
        resolver_pin_memory,
        _envolver_loaders_pipe,
        StageProfiler,
        instalar_profiler_estagios,
        _PIPE_HOOK_GROUPS,
        _PIPE_HOOK_FALLBACK,
    )
    from .trellis2_kernels import (  # noqa: F401
        aplicar_attn_backend,
        _patchear_sparse_sdpa,
        _patchear_sage_trellis2,
        _importar_mod_opcional,
        aplicar_flex_gemm_algo,
        instalar_defer_ss_load,
        instalar_cu_seqlens_cache,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from trellis2_profiler import (  # noqa: F401
        mem_disponivel_mb,
        resolver_keep_loaded,
        resolver_pin_memory,
        _envolver_loaders_pipe,
        StageProfiler,
        instalar_profiler_estagios,
        _PIPE_HOOK_GROUPS,
        _PIPE_HOOK_FALLBACK,
    )
    from trellis2_kernels import (  # noqa: F401
        aplicar_attn_backend,
        _patchear_sparse_sdpa,
        _patchear_sage_trellis2,
        _importar_mod_opcional,
        aplicar_flex_gemm_algo,
        instalar_defer_ss_load,
        instalar_cu_seqlens_cache,
    )

def _registrar_desinstalador_pipe(pipe: Any, grupo: str, fn: Any) -> None:
    try:
        grupos = _PIPE_HOOK_GROUPS.setdefault(pipe, {})
    except TypeError:
         _, grupos = _PIPE_HOOK_FALLBACK.setdefault(id(pipe), (pipe, {}))
    grupos.setdefault(grupo, []).append(fn)


def desinstalar_otimizacoes_pipe(pipe: Any, grupo: str | None = None) -> None:
    """Desinstala hooks registrados em ``pipe`` (por ``grupo`` ou todos) em ordem LIFO."""
    if pipe is None:
        return
    usa_fb = False
    try:
        grupos = _PIPE_HOOK_GROUPS.get(pipe)
    except TypeError:
        usa_fb = True
        par = _PIPE_HOOK_FALLBACK.get(id(pipe))
        grupos = par[1] if par is not None and par[0] is pipe else None
    if not grupos:
        return
    nomes = [grupo] if grupo is not None else list(reversed(list(grupos.keys())))
    for nome in nomes:
        fns = grupos.pop(nome, None) or []
        for fn in reversed(fns):
            fn()
    if not grupos:
        if usa_fb:
            _PIPE_HOOK_FALLBACK.pop(id(pipe), None)
        else:
            _PIPE_HOOK_GROUPS.pop(pipe, None)


def _eh_dev_cuda(alvo_dev: Any, torch_mod: Any) -> bool:
    if str(alvo_dev).startswith("cuda"):
        return True
    dev_cls = getattr(torch_mod, "device", None)
    return bool(isinstance(dev_cls, type) and isinstance(alvo_dev, dev_cls) and getattr(alvo_dev, "type", "") == "cuda")


def _eh_dev_cpu(alvo_dev: Any, torch_mod: Any) -> bool:
    s = str(alvo_dev)
    if s == "cpu" or s.startswith("cpu:"):
        return True
    dev_cls = getattr(torch_mod, "device", None)
    return bool(isinstance(dev_cls, type) and isinstance(alvo_dev, dev_cls) and getattr(alvo_dev, "type", "") == "cpu")


def _pin_params_cpu(mod: Any, info: dict[str, Any]) -> None:
    if mod is None or not info.get("ativo") or not callable(getattr(mod, "parameters", None)):
        return
    try:
        for param in mod.parameters():
            if getattr(param, "is_cuda", False):
                continue
            is_pin_fn = getattr(param, "is_pinned", None)
            ja_pin = bool(is_pin_fn()) if callable(is_pin_fn) else bool(is_pin_fn)
            if ja_pin:
                continue
            data = getattr(param, "data", None)
            if data is not None and callable(getattr(data, "pin_memory", None)):
                param.data = data.pin_memory()
                info["tensors_pinned"] += 1
            elif callable(getattr(param, "pin_memory", None)):
                pinned_p = param.pin_memory()
                if hasattr(param, "data") and pinned_p is not None:
                    param.data = getattr(pinned_p, "data", pinned_p)
                info["tensors_pinned"] += 1
    except RuntimeError as exc:
        info["ativo"] = False
        info["erro"] = str(exc)
        sys.stderr.write(f"[trellis2_optim] aviso pin_memory desativado: {exc}\n")


def _pin_e_wrap_modulo(
    mod: Any,
    torch_mod: Any,
    info: dict[str, Any],
    mod_hooks: list[tuple[Any, str, tuple[bool, str, Any], Any]] | None = None,
) -> None:
    if mod is None or not info.get("ativo"):
        return
    _pin_params_cpu(mod, info)
    if not info.get("ativo") or getattr(mod, "_forge3d_pin_wrapped", False):
        return
    mod_ref = _fazer_ref(mod)
    try:
        orig_to = getattr(mod, "to", None)
        if callable(orig_to) and not getattr(orig_to, "_forge3d_non_blocking", False):
            orig_to_spec = _capturar_attr_original(mod, "to")
            _, modo_to, alvo_to = orig_to_spec

            def _to_nb(*args: Any, **kwargs: Any) -> Any:
                m = mod_ref()
                if m is None:
                    raise ReferenceError("modulo ja coletado durante .to()")
                alvo_dev = args[0] if args else kwargs.get("device")
                eh_cuda = _eh_dev_cuda(alvo_dev, torch_mod)
                eh_cpu = _eh_dev_cpu(alvo_dev, torch_mod)
                res = None
                chamou = False
                if eh_cuda and "non_blocking" not in kwargs and not getattr(m, "_forge3d_no_nb", False):
                    try:
                        res = _invocar_attr_capturado(m, modo_to, alvo_to, args, {**kwargs, "non_blocking": True})
                        chamou = True
                    except TypeError as exc:
                        if "non_blocking" not in str(exc):
                            raise
                        m._forge3d_no_nb = True
                        sys.stderr.write(f"[trellis2_optim] {type(m).__name__}.to sem non_blocking; fallback sync\n")
                if not chamou:
                    res = _invocar_attr_capturado(m, modo_to, alvo_to, args, kwargs)
                if eh_cpu and info.get("ativo"):
                    _pin_params_cpu(m, info)
                    if res is not None and res is not m:
                        _pin_params_cpu(res, info)
                return res

            _to_nb._forge3d_non_blocking = True  # type: ignore[attr-defined]
            mod.to = _to_nb
            if mod_hooks is not None:
                mod_hooks.append((mod_ref, "to", orig_to_spec, _to_nb))

        orig_cpu = getattr(mod, "cpu", None)
        if callable(orig_cpu) and not getattr(orig_cpu, "_forge3d_pin_cpu", False):
            orig_cpu_spec = _capturar_attr_original(mod, "cpu")
            _, modo_cpu, alvo_cpu = orig_cpu_spec

            def _cpu_pin(*args: Any, **kwargs: Any) -> Any:
                m = mod_ref()
                if m is None:
                    raise ReferenceError("modulo ja coletado durante .cpu()")
                res = _invocar_attr_capturado(m, modo_cpu, alvo_cpu, args, kwargs)
                if info.get("ativo"):
                    _pin_params_cpu(m, info)
                    if res is not None and res is not m:
                        _pin_params_cpu(res, info)
                return res

            _cpu_pin._forge3d_pin_cpu = True  # type: ignore[attr-defined]
            mod.cpu = _cpu_pin
            if mod_hooks is not None:
                mod_hooks.append((mod_ref, "cpu", orig_cpu_spec, _cpu_pin))

        try:
            mod._forge3d_pin_wrapped = True
            mod._forge3d_pinned = True
        except (AttributeError, TypeError) as exc:
            sys.stderr.write(f"[trellis2_optim] aviso flag _forge3d_pin_wrapped: {exc}\n")
    except RuntimeError as exc:
        info["ativo"] = False
        info["erro"] = str(exc)
        sys.stderr.write(f"[trellis2_optim] aviso pin_memory desativado: {exc}\n")


def aplicar_pinned_offload(pipe: Any, torch_mod: Any) -> dict[str, Any]:
    """Fixa pesos em RAM *pinned* para streaming assincrono CPU->GPU com ``non_blocking=True``."""
    info: dict[str, Any] = {"ativo": True, "tensors_pinned": 0}
    loader_origs: dict[str, tuple[bool, str, Any]] = {}
    loader_wrappers: dict[str, Any] = {}
    mod_hooks: list[tuple[Any, str, tuple[bool, str, Any], Any]] = []

    def _pin_todos(p_obj: Any) -> None:
        ms = getattr(p_obj, "models", None)
        if isinstance(ms, dict):
            for m in ms.values():
                _pin_e_wrap_modulo(m, torch_mod, info, mod_hooks)
        _pin_e_wrap_modulo(getattr(p_obj, "image_cond_model", None), torch_mod, info, mod_hooks)

    _pin_todos(pipe)
    _envolver_loaders_pipe(
        pipe,
        (
            "load_image_cond_model", "load_sparse_structure_model",
            "load_shape_slat_flow_model_512", "load_shape_slat_flow_model_1024",
            "load_tex_slat_flow_model_512", "load_tex_slat_flow_model_1024",
            "load_shape_slat_decoder", "load_tex_slat_decoder", "load_shape_slat_encoder",
        ),
        "_forge3d_pin_loader", _pin_todos, loader_origs, loader_wrappers,
    )
    pipe_ref = _fazer_ref(pipe)

    def _desinstalar_pin() -> None:
        for m_ref, attr_n, o_spec, wrap in reversed(mod_hooks):
            m = m_ref()
            if m is not None:
                _restaurar_attr_capturado(m, attr_n, o_spec, wrap)
                for flg in ("_forge3d_pin_wrapped", "_forge3d_pinned"):
                    if getattr(m, flg, False):
                        try:
                            setattr(m, flg, False)
                        except (AttributeError, TypeError):
                            pass
        mod_hooks.clear()
        p = pipe_ref()
        if p is not None:
            for attr, o_spec in list(loader_origs.items()):
                _restaurar_attr_capturado(p, attr, o_spec, loader_wrappers.get(attr))
        loader_origs.clear()
        loader_wrappers.clear()

    _registrar_desinstalador_pipe(pipe, "pin", _desinstalar_pin)
    return info


def aplicar_torch_compile(pipe: Any, mode: str, torch_mod: Any) -> dict[str, Any]:
    """Aplica ``torch.compile`` seletivo nos DiTs com fallback explicito para eager."""
    norm = str(mode or "0").strip().lower()
    if norm in ("0", "off", "false"):
        return {"ativo": False, "mode": "0", "compilados": []}
    if norm == "1":
        norm = "default"
    info: dict[str, Any] = {"ativo": True, "mode": norm, "compilados": [], "erros": {}}
    loader_origs: dict[str, tuple[bool, str, Any]] = {}
    loader_wrappers: dict[str, Any] = {}
    mod_hooks: list[tuple[Any, tuple[bool, str, Any], Any, list[Any]]] = []

    def _fazer_safe_forward(
        mod_obj: Any, mod_name: str, orig_spec: tuple[bool, str, Any], compiled_fn: Any, is_unbound: bool
    ) -> tuple[Any, list[Any]]:
        failed = [False]
        compiled_box: list[Any] = [compiled_fn]
        mod_ref = _fazer_ref(mod_obj)
        _, modo_f, alvo_f = orig_spec

        def _safe_forward(*args: Any, **kwargs: Any) -> Any:
            m = mod_ref()
            if m is None:
                raise ReferenceError("modulo ja coletado durante forward compilado")
            fn_comp = compiled_box[0]
            if failed[0] or fn_comp is None:
                return _invocar_attr_capturado(m, modo_f, alvo_f, args, kwargs)
            try:
                return fn_comp(m, *args, **kwargs) if is_unbound else fn_comp(*args, **kwargs)
            except (RuntimeError, AssertionError, TypeError, ValueError) as exc:
                failed[0] = True
                compiled_box[0] = None
                info["erros"][mod_name] = f"{type(exc).__name__}: {exc}"
                sys.stderr.write(
                    f"[trellis2_optim] aviso torch.compile runtime falhou em {mod_name} (fallback eager): {exc}\n"
                )
                _restaurar_attr_capturado(m, "forward", orig_spec, _safe_forward)
                return _invocar_attr_capturado(m, modo_f, alvo_f, args, kwargs)

        return _safe_forward, compiled_box

    def _compilar_disponiveis(p_obj: Any) -> None:
        modelos = getattr(p_obj, "models", None)
        if not isinstance(modelos, dict) or not hasattr(torch_mod, "compile"):
            return
        for nome in ("sparse_structure_flow_model", "shape_slat_flow_model_512", "tex_slat_flow_model_512"):
            mod = modelos.get(nome)
            if mod is None or getattr(mod, "_forge3d_compiled", False):
                continue
            try:
                use_mode = norm if nome == "sparse_structure_flow_model" else "default"
                dyn = nome != "sparse_structure_flow_model"
                orig_spec = _capturar_attr_original(mod, "forward")
                _, modo_f, alvo_f = orig_spec
                # Compila metodo nao vinculado quando disponivel na classe para evitar ciclo forte mod -> compiled -> mod.
                if modo_f == "class" and callable(alvo_f):
                    compiled_fn = torch_mod.compile(alvo_f, mode=use_mode, dynamic=dyn)
                    is_unbound = True
                else:
                    compiled_fn = torch_mod.compile(mod.forward, mode=use_mode, dynamic=dyn)
                    is_unbound = False
                wrap, comp_box = _fazer_safe_forward(mod, nome, orig_spec, compiled_fn, is_unbound)
                mod.forward = wrap
                mod._forge3d_compiled = True
                mod_hooks.append((_fazer_ref(mod), orig_spec, wrap, comp_box))
                if nome not in info["compilados"]:
                    info["compilados"].append(nome)
            except (RuntimeError, TypeError, ValueError, OSError) as exc:
                info["erros"][nome] = str(exc)
                sys.stderr.write(f"[trellis2_optim] aviso torch.compile falhou em {nome} (fallback eager): {exc}\n")
                mod._forge3d_compiled = True

    _compilar_disponiveis(pipe)
    _envolver_loaders_pipe(
        pipe,
        ("load_sparse_structure_model", "load_shape_slat_flow_model_512", "load_tex_slat_flow_model_512"),
        "_forge3d_comp_loader", _compilar_disponiveis, loader_origs, loader_wrappers,
    )
    pipe_ref = _fazer_ref(pipe)

    def _desinstalar_compile() -> None:
        for m_ref, o_spec, wrap, comp_box in reversed(mod_hooks):
            comp_box[0] = None
            m = m_ref()
            if m is not None:
                _restaurar_attr_capturado(m, "forward", o_spec, wrap)
                if getattr(m, "_forge3d_compiled", False):
                    m._forge3d_compiled = False
        mod_hooks.clear()
        p = pipe_ref()
        if p is not None:
            for attr, o_spec in list(loader_origs.items()):
                _restaurar_attr_capturado(p, attr, o_spec, loader_wrappers.get(attr))
        loader_origs.clear()
        loader_wrappers.clear()

    _registrar_desinstalador_pipe(pipe, "compile", _desinstalar_compile)
    return info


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
