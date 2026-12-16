"""V0916 memoria. """

from __future__ import annotations

import builtins
import gc
import io
import os
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge3d import pipeline_overlap
from tests.test_v0916_wave_a import (
    _OPTIM_PATH,
    _STEP_CACHE_PATH,
    _carregar_modulo,
)
from tests.test_v0916_wave_a import (
    _autorig_mods as _autorig_mods,
)


def test_stage_profiler_no_cyclic_reference_leak() -> None:
    optim = _carregar_modulo("trellis2_optim_wave_a", _OPTIM_PATH)

    class _DummyMod:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def to(self, *_a, **_kw):
            self.calls.append("to")
            return self

        def cpu(self):
            self.calls.append("cpu")
            return self

        def cuda(self):
            self.calls.append("cuda")
            return self

    class _DummyPipe:
        def __init__(self, m) -> None:
            self.models = {"m": m}

        def sample_sparse_structure(self):
            return "ss"

        def load_sparse_structure_model(self):
            return self.models.get("m")

    gc.collect()
    gc_was = gc.isenabled()
    gc.disable()
    try:
        mod = _DummyMod()
        pipe = _DummyPipe(mod)
        wr_mod = weakref.ref(mod)
        wr_pipe = weakref.ref(pipe)
        prof = optim.instalar_profiler_estagios(pipe)
        mod.to("cuda")
        mod.cpu()
        mod.cuda()
        pipe.sample_sparse_structure()
        for fn_name in ("detach", "cleanup", "desinstalar"):
            fn = getattr(prof, fn_name, None)
            if callable(fn):
                fn()
                break
        pipe.models.clear()
        del mod, pipe, prof
        assert wr_mod() is None, "StageProfiler retained cyclic reference to model object"
        assert wr_pipe() is None, "StageProfiler retained cyclic reference to pipe object"
    finally:
        if gc_was:
            gc.enable()


def test_step_cache_controller_no_cyclic_reference_leak() -> None:
    step_cache = _carregar_modulo("trellis2_step_cache_wave_a", _STEP_CACHE_PATH)

    class _DummyFlow:
        def forward(self, x, t, cond=None):
            _ = (t, cond)
            return x

        def __call__(self, *a, **kw):
            return self.forward(*a, **kw)

    class _DummyPipe:
        def __init__(self, m) -> None:
            self.models = {"sparse_structure_flow_model": m}

        def load_sparse_structure_model(self):
            return self.models.get("sparse_structure_flow_model")

    gc.collect()
    gc_was = gc.isenabled()
    gc.disable()
    try:
        mod = _DummyFlow()
        pipe = _DummyPipe(mod)
        wr_mod = weakref.ref(mod)
        wr_pipe = weakref.ref(pipe)
        ctrl = step_cache.instalar_step_cache(pipe, mode="none")
        assert mod(42, 0.5) == 42
        for fn_name in ("cleanup", "detach", "desinstalar"):
            fn = getattr(ctrl, fn_name, None)
            if callable(fn):
                fn()
                break
        pipe.models.clear()
        del mod, pipe, ctrl
        assert wr_mod() is None, "StepCacheController retained cyclic reference to flow model"
        assert wr_pipe() is None, "StepCacheController retained cyclic reference to pipe object"
    finally:
        if gc_was:
            gc.enable()


def _mock_meminfo(monkeypatch: pytest.MonkeyPatch, mem_total_mb: int, mem_disp_mb: int) -> None:
    conteudo = f"MemTotal:       {int(mem_total_mb) * 1024} kB\nMemAvailable:   {int(mem_disp_mb) * 1024} kB\n"
    orig_is_file = Path.is_file
    orig_read_text = Path.read_text
    orig_open = builtins.open
    orig_sysconf = getattr(os, "sysconf", None)

    def _is_file(self: Path) -> bool:
        return True if str(self) == "/proc/meminfo" else orig_is_file(self)

    def _read_text(self: Path, *args, **kwargs) -> str:
        return conteudo if str(self) == "/proc/meminfo" else orig_read_text(self, *args, **kwargs)

    def _open(file, *args, **kwargs):
        if str(file) == "/proc/meminfo":
            return io.StringIO(conteudo)
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", _is_file)
    monkeypatch.setattr(Path, "read_text", _read_text)
    monkeypatch.setattr(builtins, "open", _open)
    if orig_sysconf is not None:
        pg = orig_sysconf("SC_PAGE_SIZE")

        def _sysconf(name):
            if name in ("SC_PHYS_PAGES", os.sysconf_names.get("SC_PHYS_PAGES")):
                return (int(mem_total_mb) * 1024 * 1024) // pg
            if name in ("SC_AVPHYS_PAGES", os.sysconf_names.get("SC_AVPHYS_PAGES")):
                return (int(mem_disp_mb) * 1024 * 1024) // pg
            return orig_sysconf(name)

        monkeypatch.setattr(os, "sysconf", _sysconf)


def test_overlap_ativo_ram_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FORGE3D_OVERLAP", raising=False)
    monkeypatch.setattr("forge3d.providers.obter", lambda rota: SimpleNamespace(usa_gpu=(rota == "mesh")))
    gpu2 = [
        {"id": "item_a", "rota": "mesh", "estado_previsto": "pronto", "cache_hit": False},
        {"id": "item_b", "rota": "mesh", "estado_previsto": "pronto", "cache_hit": False},
    ]

    # 12 GB WSL2 host, auto -> False (RAM OOM protection + preserve Cycles GPU)
    _mock_meminfo(monkeypatch, mem_total_mb=12000, mem_disp_mb=8000)
    assert pipeline_overlap.overlap_ativo(gpu2) is False

    # 24 GB host with 16 GB available, auto -> True
    _mock_meminfo(monkeypatch, mem_total_mb=24000, mem_disp_mb=16000)
    assert pipeline_overlap.overlap_ativo(gpu2) is True

    # 12 GB host, explicit "on" (flag and env) -> True
    _mock_meminfo(monkeypatch, mem_total_mb=12000, mem_disp_mb=8000)
    assert pipeline_overlap.overlap_ativo(gpu2, overlap=True) is True
    monkeypatch.setenv("FORGE3D_OVERLAP", "on")
    assert pipeline_overlap.overlap_ativo(gpu2) is True
    monkeypatch.delenv("FORGE3D_OVERLAP", raising=False)

    # 24 GB host with low available RAM (6 GB), auto -> False
    _mock_meminfo(monkeypatch, mem_total_mb=24000, mem_disp_mb=6000)
    assert pipeline_overlap.overlap_ativo(gpu2) is False
