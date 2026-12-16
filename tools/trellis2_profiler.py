"""Trellis2 profiler."""

from __future__ import annotations

import sys
import time
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any
from trellis2_step_cache import _capturar_attr_original, _fazer_ref, _invocar_attr_capturado, _restaurar_attr_capturado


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
