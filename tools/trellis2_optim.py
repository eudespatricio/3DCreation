#!/usr/bin/env python3
"""Otimizacoes opt-in/auto para TRELLIS.2-4B em GPU 6 GB (RTX 3060 sm_86, I9/D26)."""

from __future__ import annotations

import contextlib
import importlib
import itertools
import sys
import time
import weakref
from collections.abc import Callable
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


def _envolver_loaders_pipe(
    pipe: Any,
    loaders: tuple[str, ...],
    marker: str,
    on_load: Callable[[Any], None],
    orig_store: dict[str, tuple[bool, str, Any]] | None = None,
    wrap_store: dict[str, Any] | None = None,
) -> None:
    """Envolve loaders do pipeline sem ciclos chamando ``on_load(pipe)`` apos cada carga."""
    pipe_ref = _fazer_ref(pipe)
    for loader in loaders:
        orig = getattr(pipe, loader, None)
        if not callable(orig) or getattr(orig, marker, False):
            continue
        orig_spec = _capturar_attr_original(pipe, loader)
        _, modo_l, alvo_l = orig_spec

        def _make_loader(m_modo: str, m_alvo: Any, l_nome: str = loader) -> Any:
            def _wrapped(*args: Any, **kwargs: Any) -> Any:
                p = pipe_ref()
                if p is None:
                    raise ReferenceError(f"pipeline ja coletado durante {l_nome}")
                res = _invocar_attr_capturado(p, m_modo, m_alvo, args, kwargs)
                on_load(p)
                return res

            setattr(_wrapped, marker, True)
            return _wrapped

        wrapper = _make_loader(modo_l, alvo_l)
        try:
            setattr(pipe, loader, wrapper)
            if orig_store is not None:
                orig_store[loader] = orig_spec
            if wrap_store is not None:
                wrap_store[loader] = wrapper
        except (AttributeError, TypeError) as exc:
            sys.stderr.write(f"[trellis2_optim] aviso hook loader {loader}: {exc}\n")


class StageProfiler:
    """Cronometra estagios do TRELLIS.2 e tempo de swap CPU<->GPU sem alterar saida."""

    _CHAVES = ("cond", "ss", "shape_slat", "tex_slat", "decode_shape", "decode_tex", "swap_s")

    def __init__(self, pipe: Any) -> None:
        self._pipe_ref: Callable[[], Any] | None = _fazer_ref(pipe) if pipe is not None else None
        self._tempos: dict[str, float] = {k: 0.0 for k in self._CHAVES}
        self._orig_pipe_attrs: dict[str, tuple[bool, str, Any]] = {}
        self._pipe_wrappers: dict[str, Any] = {}
        self._orig_mod_attrs: weakref.WeakKeyDictionary[Any, dict[str, tuple[bool, str, Any]]] = weakref.WeakKeyDictionary()
        self._mod_wrappers: weakref.WeakKeyDictionary[Any, dict[str, Any]] = weakref.WeakKeyDictionary()
        self._fallback_mods: list[tuple[Any, dict[str, tuple[bool, str, Any]], dict[str, Any]]] = []
        self._instalar_hooks_pipe()
        self._embrulhar_modelos_existentes()

    @property
    def pipe(self) -> Any:
        return self._pipe_ref() if self._pipe_ref is not None else None

    def reset(self) -> None:
        for k in self._CHAVES:
            self._tempos[k] = 0.0
        self._embrulhar_modelos_existentes()

    def desinstalar(self) -> None:
        """Restaura atributos originais em ``pipe`` e modelos vivos e limpa hooks."""
        pipe = self.pipe
        if pipe is not None:
            for attr, orig_spec in list(self._orig_pipe_attrs.items()):
                _restaurar_attr_capturado(pipe, attr, orig_spec, self._pipe_wrappers.get(attr))
        for mod, attrs in list(self._orig_mod_attrs.items()):
            wraps = self._mod_wrappers.get(mod) or {}
            for attr, orig_spec in attrs.items():
                _restaurar_attr_capturado(mod, attr, orig_spec, wraps.get(attr))
        for mod, attrs, wraps in self._fallback_mods:
            for attr, orig_spec in attrs.items():
                _restaurar_attr_capturado(mod, attr, orig_spec, wraps.get(attr))
        self._orig_pipe_attrs.clear()
        self._pipe_wrappers.clear()
        self._orig_mod_attrs.clear()
        self._mod_wrappers.clear()
        self._fallback_mods.clear()
        self._pipe_ref = None

    def detach(self) -> None:
        """Alias de ``desinstalar()``."""
        self.desinstalar()

    def cleanup(self) -> None:
        """Alias de ``desinstalar()``."""
        self.desinstalar()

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
        if mod is None:
            return
        try:
            ja_wrap = mod in self._orig_mod_attrs
        except TypeError:
            ja_wrap = any(m is mod for m, _, _ in self._fallback_mods)
        if ja_wrap:
            return
        mod_ref = _fazer_ref(mod)
        prof_ref = _fazer_ref(self)
        origs: dict[str, tuple[bool, str, Any]] = {}
        wraps: dict[str, Any] = {}
        for attr in ("to", "cpu", "cuda"):
            orig = getattr(mod, attr, None)
            if not callable(orig) or getattr(orig, "_forge3d_swap_prof", False):
                continue
            orig_spec = _capturar_attr_original(mod, attr)
            _, modo, alvo = orig_spec

            def _make_swap(m_modo: str, m_alvo: Any) -> Any:
                def _wrapped_swap(*args: Any, **kwargs: Any) -> Any:
                    m = mod_ref()
                    if m is None:
                        raise ReferenceError("modulo ja coletado durante swap")
                    prof = prof_ref()
                    t0 = time.monotonic()
                    try:
                        return _invocar_attr_capturado(m, m_modo, m_alvo, args, kwargs)
                    finally:
                        if prof is not None:
                            prof._somar("swap_s", time.monotonic() - t0)

                _wrapped_swap._forge3d_swap_prof = True  # type: ignore[attr-defined]
                return _wrapped_swap

            wrapper = _make_swap(modo, alvo)
            try:
                setattr(mod, attr, wrapper)
                origs[attr] = orig_spec
                wraps[attr] = wrapper
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_optim] aviso hook swap {attr}: {exc}\n")
        if origs:
            try:
                self._orig_mod_attrs[mod] = origs
                self._mod_wrappers[mod] = wraps
            except TypeError:
                self._fallback_mods.append((mod, origs, wraps))

    def _embrulhar_modelos_existentes(self) -> None:
        pipe = self.pipe
        if pipe is None:
            return
        modelos = getattr(pipe, "models", None)
        if isinstance(modelos, dict):
            for mod in modelos.values():
                self._embrulhar_modulo_swap(mod)
        icm = getattr(pipe, "image_cond_model", None)
        if icm is not None:
            self._embrulhar_modulo_swap(icm)

    def _instalar_hooks_pipe(self) -> None:
        pipe = self.pipe
        if pipe is None:
            return
        pipe_ref = _fazer_ref(pipe)
        prof_ref = _fazer_ref(self)
        mapa = (
            ("get_cond", "cond"), ("get_proj_cond_ss", "cond"), ("sample_sparse_structure", "ss"),
            ("sample_shape_slat", "shape_slat"), ("sample_shape_slat_cascade", "shape_slat"),
            ("sample_tex_slat", "tex_slat"), ("decode_shape_slat", "decode_shape"), ("decode_tex_slat", "decode_tex"),
        )
        for metodo, chave in mapa:
            orig = getattr(pipe, metodo, None)
            if not callable(orig) or getattr(orig, "_forge3d_stage_prof", False):
                continue
            orig_spec = _capturar_attr_original(pipe, metodo)
            _, modo, alvo = orig_spec

            def _make_stage(m_modo: str, m_alvo: Any, ch: str) -> Any:
                def _wrapped_stage(*args: Any, **kwargs: Any) -> Any:
                    p = pipe_ref()
                    if p is None:
                        raise ReferenceError("pipeline ja coletado durante estagio")
                    prof = prof_ref()
                    if prof is not None:
                        prof._embrulhar_modelos_existentes()
                    t0 = time.monotonic()
                    try:
                        return _invocar_attr_capturado(p, m_modo, m_alvo, args, kwargs)
                    finally:
                        if prof is not None:
                            prof._somar(ch, time.monotonic() - t0)
                            prof._embrulhar_modelos_existentes()

                _wrapped_stage._forge3d_stage_prof = True  # type: ignore[attr-defined]
                return _wrapped_stage

            wrapper = _make_stage(modo, alvo, chave)
            try:
                setattr(pipe, metodo, wrapper)
                self._orig_pipe_attrs[metodo] = orig_spec
                self._pipe_wrappers[metodo] = wrapper
            except (AttributeError, TypeError) as exc:
                sys.stderr.write(f"[trellis2_optim] aviso hook estagio {metodo}: {exc}\n")

        loaders = (
            "load_image_cond_model", "load_sparse_structure_model", "load_shape_slat_flow_model_512",
            "load_shape_slat_flow_model_1024", "load_tex_slat_flow_model_512", "load_tex_slat_flow_model_1024",
            "load_shape_slat_decoder", "load_tex_slat_decoder",
        )
        _envolver_loaders_pipe(
            pipe, loaders, "_forge3d_loader_prof",
            lambda _p: prof._embrulhar_modelos_existentes() if (prof := prof_ref()) is not None else None,
            self._orig_pipe_attrs, self._pipe_wrappers,
        )


def instalar_profiler_estagios(pipe: Any) -> StageProfiler:
    """Anexa ``StageProfiler`` ao pipeline TRELLIS.2 e devolve o controlador."""
    return StageProfiler(pipe)


_PIPE_HOOK_GROUPS: weakref.WeakKeyDictionary[Any, dict[str, list[Any]]] = weakref.WeakKeyDictionary()
_PIPE_HOOK_FALLBACK: dict[int, tuple[Any, dict[str, list[Any]]]] = {}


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


def _importar_mod_opcional(nome: str) -> Any:
    mod = sys.modules.get(nome)
    if mod is not None:
        return mod
    try:
        return importlib.import_module(nome)
    except ImportError:
        return None


def aplicar_flex_gemm_algo(pipeline_type: str = "512") -> str:
    """Define ``FLEX_GEMM_ALGO`` ideal: ``masked_implicit_gemm_splitk`` em 512, ``implicit_gemm`` em 1024."""
    pt = str(pipeline_type or "512").strip().lower()
    algo = "implicit_gemm" if pt in ("1024", "1024_cascade", "1536_cascade") else "masked_implicit_gemm_splitk"
    spconv_cfg = _importar_mod_opcional("trellis2_gguf.modules.sparse.conv.config")
    if spconv_cfg is not None:
        spconv_cfg.FLEX_GEMM_ALGO = algo
    return algo


def instalar_defer_ss_load(pipe_cls: Any = None) -> bool:
    """Adia idempotentemente a 1a carga de ``sparse_structure_flow_model`` em ``run`` para apos DINOv3 (FP32)."""
    cls = pipe_cls
    if cls is None:
        mod_p = _importar_mod_opcional("trellis2_gguf.pipelines.trellis2_image_to_3d") or _importar_mod_opcional(
            "trellis2_gguf.pipelines"
        )
        cls = getattr(mod_p, "Trellis2ImageTo3DPipeline", None) if mod_p is not None else None
    orig_run = getattr(cls, "run", None) if cls is not None else None
    if cls is None or not callable(orig_run):
        sys.stderr.write("[trellis2_optim] aviso Trellis2ImageTo3DPipeline.run indisponivel para defer_ss\n")
        return False
    if getattr(orig_run, "_forge3d_defer_ss_load", False):
        return True

    def _wrapped_run(self: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(self, "isPixal3D", False) or not callable(getattr(self, "load_sparse_structure_model", None)):
            return orig_run(self, *args, **kwargs)
        orig_spec = _capturar_attr_original(self, "load_sparse_structure_model")
        _, modo_l, alvo_l = orig_spec
        self_ref = _fazer_ref(self)
        skipped_first = [False]

        def _lazy_ss(*l_args: Any, **l_kwargs: Any) -> Any:
            p = self_ref()
            if p is None:
                raise ReferenceError("pipeline ja coletado durante defer_ss")
            if not skipped_first[0]:
                skipped_first[0] = True
                ms = getattr(p, "models", None)
                if isinstance(ms, dict):
                    ms.setdefault("sparse_structure_flow_model", None)
                return None
            _restaurar_attr_capturado(p, "load_sparse_structure_model", orig_spec, _lazy_ss)
            return _invocar_attr_capturado(p, modo_l, alvo_l, l_args, l_kwargs)

        self.load_sparse_structure_model = _lazy_ss
        try:
            return orig_run(self, *args, **kwargs)
        finally:
            _restaurar_attr_capturado(self, "load_sparse_structure_model", orig_spec, _lazy_ss)

    _wrapped_run._forge3d_defer_ss_load = True  # type: ignore[attr-defined]
    cls._forge3d_orig_run_defer_ss = orig_run
    cls.run = _wrapped_run
    return True


def instalar_cu_seqlens_cache(max_entries: int = 64) -> dict[str, Any]:
    """Cacheia ``cu_seqlens`` por ``(tuple(seqlen), str(device))`` em ``sparse_scaled_dot_product_attention``."""
    limite = max(1, int(max_entries))
    fa_mod = _importar_mod_opcional("trellis2_gguf.modules.sparse.attention.full_attn")
    orig_fn = getattr(fa_mod, "sparse_scaled_dot_product_attention", None) if fa_mod is not None else None
    if fa_mod is None or not callable(orig_fn):
        sys.stderr.write("[trellis2_optim] aviso full_attn indisponivel para cu_seqlens_cache\n")
        return {"ativo": False, "max_entries": limite, "hits": 0, "misses": 0, "cache": {}}

    if getattr(orig_fn, "_forge3d_cu_cache_wrap", False):
        state_prev: dict[str, Any] = orig_fn._forge3d_cu_state
        state_prev["max_entries"] = limite
        c_dict = state_prev["cache"]
        while len(c_dict) > limite:
            c_dict.pop(next(iter(c_dict)))
        return state_prev

    cu_cache: dict[tuple[tuple[int, ...], str], Any] = {}
    state: dict[str, Any] = {"ativo": True, "max_entries": limite, "hits": 0, "misses": 0, "cache": cu_cache}

    def _get_cu(seqlen: list[int], device: Any, tm: Any) -> Any:
        key = (tuple(int(x) for x in seqlen), str(device))
        if key in cu_cache:
            val = cu_cache.pop(key)
            cu_cache[key] = val
            state["hits"] += 1
            return val
        state["misses"] += 1
        prefix = [0, *itertools.accumulate(int(x) for x in seqlen)]
        t = tm.tensor(prefix, dtype=getattr(tm, "int32", "int32"), device=device)
        if callable(getattr(t, "int", None)) and callable(getattr(t, "to", None)):
            t = t.int().to(device)
        cap = max(1, int(state["max_entries"]))
        while len(cu_cache) >= cap:
            cu_cache.pop(next(iter(cu_cache)))
        cu_cache[key] = t
        return t

    def _garantir_cum(obj: Any, seq: list[int], dev: Any, tm: Any) -> Any:
        cum = getattr(obj, "cum_seqlen", None)
        if cum is not None:
            return cum.int() if callable(getattr(cum, "int", None)) else cum
        cu = _get_cu(seq, dev, tm)
        with contextlib.suppress(AttributeError, TypeError):
            obj.cum_seqlen = cu
        return cu

    def _fast_sparse_attn(*args: Any, **kwargs: Any) -> Any:
        sp_cfg = sys.modules.get("trellis2_gguf.modules.sparse.config") or getattr(fa_mod, "config", None)
        if getattr(sp_cfg, "ATTN", None) != "flash_attn":
            return orig_fn(*args, **kwargs)
        tm = getattr(fa_mod, "torch", None) or _importar_mod_opcional("torch")
        if tm is None:
            return orig_fn(*args, **kwargs)
        fa_pkg = getattr(fa_mod, "flash_attn", None) or _importar_mod_opcional("flash_attn")
        if fa_pkg is not None:
            fa_mod.flash_attn = fa_pkg
        is_vl = getattr(
            fa_mod,
            "_is_varlen",
            lambda x: getattr(x, "layout", None) is not None and (hasattr(x, "feats") or hasattr(x, "cum_seqlen")),
        )
        n_args = len(args) + len(kwargs)
        if n_args == 1:
            qkv = args[0] if args else kwargs["qkv"]
            if is_vl(qkv):
                n_b = qkv.shape[0] if getattr(qkv, "shape", None) is not None else len(qkv.layout)
                q_seq = [qkv.layout[i].stop - qkv.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(qkv, q_seq, qkv.device, tm)
                if fa_pkg is not None and hasattr(qkv, "feats"):
                    return qkv.replace(fa_pkg.flash_attn_varlen_qkvpacked_func(qkv.feats, cu_q, max(q_seq)))
        elif n_args == 2:
            q = args[0] if args else kwargs["q"]
            kv = args[1] if len(args) > 1 else kwargs["kv"]
            if is_vl(q):
                n_b = q.shape[0] if getattr(q, "shape", None) is not None else len(q.layout)
                q_seq = [q.layout[i].stop - q.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(q, q_seq, q.device, tm)
                if is_vl(kv):
                    n_kv = kv.shape[0] if getattr(kv, "shape", None) is not None else len(kv.layout)
                    kv_seq = [kv.layout[i].stop - kv.layout[i].start for i in range(n_kv)]
                    cu_kv = _garantir_cum(kv, kv_seq, q.device, tm)
                    kv_f = getattr(kv, "feats", None)
                else:
                    n, l_kv, _, h, c = kv.shape
                    kv_seq = [l_kv] * n
                    cu_kv = _get_cu(kv_seq, q.device, tm)
                    kv_f = kv.reshape(n * l_kv, 2, h, c)
                if fa_pkg is not None and hasattr(q, "feats") and kv_f is not None:
                    return q.replace(
                        fa_pkg.flash_attn_varlen_kvpacked_func(q.feats, kv_f, cu_q, cu_kv, max(q_seq), max(kv_seq))
                    )
        elif n_args == 3:
            q = args[0] if args else kwargs["q"]
            k = args[1] if len(args) > 1 else kwargs["k"]
            v = args[2] if len(args) > 2 else kwargs["v"]
            if is_vl(q):
                n_b = q.shape[0] if getattr(q, "shape", None) is not None else len(q.layout)
                q_seq = [q.layout[i].stop - q.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(q, q_seq, q.device, tm)
                if is_vl(k):
                    n_kv = k.shape[0] if getattr(k, "shape", None) is not None else len(k.layout)
                    kv_seq = [k.layout[i].stop - k.layout[i].start for i in range(n_kv)]
                    cu_kv = _garantir_cum(k, kv_seq, q.device, tm)
                    k_f, v_f = getattr(k, "feats", None), getattr(v, "feats", None)
                else:
                    n, l_kv, h, ci = k.shape
                    kv_seq = [l_kv] * n
                    cu_kv = _get_cu(kv_seq, q.device, tm)
                    k_f, v_f = k.reshape(n * l_kv, h, ci), v.reshape(n * l_kv, h, v.shape[-1])
                if fa_pkg is not None and hasattr(q, "feats") and k_f is not None and v_f is not None:
                    return q.replace(
                        fa_pkg.flash_attn_varlen_func(q.feats, k_f, v_f, cu_q, cu_kv, max(q_seq), max(kv_seq))
                    )
        return orig_fn(*args, **kwargs)

    _fast_sparse_attn._forge3d_cu_cache_wrap = True  # type: ignore[attr-defined]
    _fast_sparse_attn._forge3d_cu_state = state  # type: ignore[attr-defined]
    fa_mod._forge3d_orig_sparse_sdpa = orig_fn
    fa_mod.sparse_scaled_dot_product_attention = _fast_sparse_attn
    return state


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
