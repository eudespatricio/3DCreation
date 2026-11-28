"""Wave 1 GPU optimization & Z-Image-Turbo behavioral tests."""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from forge3d import config
from forge3d.errors import ForgeError
from forge3d.providers import LICENCAS, concept, mesh_trellis, mesh_trellis_worker

RAIZ = Path(__file__).resolve().parents[1]
OPTIM_PATH = RAIZ / "tools" / "trellis2_optim.py"
STEP_CACHE_PATH = RAIZ / "tools" / "trellis2_step_cache.py"
CONCEPT_INFER = RAIZ / "tools" / "concept_infer.py"
SDCPP_INFER = RAIZ / "tools" / "concept_sdcpp_infer.py"
_ENV_LIMPAR = (
    "FORGE3D_MODELO_MESH", "FORGE3D_I23D_DEVICE", "FORGE3D_TRELLIS2_DIR", "FORGE3D_TRELLIS2_SCRIPT", "FORGE3D_TRELLIS2_WORKER_SCRIPT",
    "FORGE3D_TRELLIS2_WARM_WORKER", "FORGE3D_TRELLIS2_QUANT", "FORGE3D_TRELLIS2_PIPELINE_TYPE", "FORGE3D_TRELLIS2_STEPS",
    "FORGE3D_TRELLIS2_SS_STEPS", "FORGE3D_TRELLIS2_SHAPE_STEPS", "FORGE3D_TRELLIS2_TEX_STEPS", "FORGE3D_TRELLIS2_STEP_CACHE",
    "FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "FORGE3D_TRELLIS2_KEEP_LOADED", "FORGE3D_TRELLIS2_PIN_MEMORY", "FORGE3D_TRELLIS2_COMPILE",
    "ATTN_BACKEND", "PYTORCH_ALLOC_CONF", "PYTORCH_CUDA_ALLOC_CONF", "FORGE3D_SDCPP_BIN", "FORGE3D_ZIMAGE_DIR",
    "FORGE3D_PROVIDER_CONCEITO", "FORGE3D_CONCEPT_ATTENTION_SLICING", "FORGE3D_VENV_CONCEPT", "FORGE3D_DELIGHT", "FORGE3D_I23D_TIMEOUT",
)

@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    for var in _ENV_LIMPAR:
        monkeypatch.delenv(var, raising=False)
    mesh_trellis._DIAGNOSTICO_TRELLIS2.clear()
    config.adicionar(tmp_path)
    yield fake_home
    mesh_trellis_worker.encerrar_worker_trellis2()


def _png(caminho: Path) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    img.putpixel((8, 8), (220, 40, 40, 255))
    img.save(caminho, format="PNG")
    return caminho


def _trellis2_fake(raiz: Path) -> dict[str, Path]:
    py = raiz / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        "if len(sys.argv) >= 3 and sys.argv[1] == '-c' and 'o_voxel' in sys.argv[2]:\n"
        "    print(json.dumps({'torch': '2.6.0+cu128', 'cuda': True})); raise SystemExit(0)\n"
        "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n", encoding="utf-8",
    )
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    (raiz / "repo" / "trellis2_gguf").mkdir(parents=True, exist_ok=True)
    m = raiz / "models"
    for rel in (
        "Trellis2/pipeline.json", "Trellis2/decoders/Stage1/ss_dec_conv3d_16l8_fp16.safetensors",
        "Trellis2/decoders/Stage2/shape_dec_next_dc_f16c32_fp16.safetensors", "Trellis2/decoders/Stage2/tex_dec_next_dc_f16c32_fp16.safetensors",
        "Trellis2/refiner/ss_flow_img_dit_1_3B_64_bf16.safetensors", "Trellis2/shape/slat_flow_img2shape_dit_1_3B_512_bf16.safetensors",
        "Trellis2/texture/slat_flow_imgshape2tex_dit_1_3B_512_bf16.safetensors",
    ):
        p = m / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"stub")
    (m / "facebook" / "dinov3-vitl16-pretrain-lvd1689m").mkdir(parents=True, exist_ok=True)
    return {"venv_py": py, "models": m, "repo": raiz / "repo"}


def _fake_worker(path: Path) -> Path:
    path.write_text(
        "import json, os, sys\nfrom pathlib import Path\nproto, sys.stdout = sys.stdout, sys.stderr\n"
        "for line in sys.stdin:\n    m = json.loads(line)\n"
        "    if m['cmd'] == 'shutdown': proto.write('{\"ok\":true}\\n'); proto.flush(); break\n"
        "    if m['cmd'] == 'infer':\n        req = json.loads(Path(m['req_path']).read_text())\n"
        "        out = Path(req['saida_dir']); out.mkdir(parents=True, exist_ok=True); (out / 'modelo.glb').write_bytes(b'glTF' + b'\\x00' * 32)\n"
        "        Path(req['resultado']).write_text(json.dumps({'ok': True, 'modelo': req.get('modelo'), 'faces': 10, 'pid': os.getpid(), 'req': req}))\n"
        "        proto.write(json.dumps({'ok': True, 'resultado': req['resultado'], 'jobs': 1}) + '\\n'); proto.flush()\n",
        encoding="utf-8",
    )
    return path


def _sdcpp_fake(raiz: Path) -> tuple[Path, Path]:
    b = raiz / "bin" / "sd-cli"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    b.chmod(b.stat().st_mode | stat.S_IXUSR)
    z = raiz / "zimage"
    z.mkdir(parents=True, exist_ok=True)
    for nome in ("z_image_turbo-Q8_0.gguf", "ae.safetensors", "qwen_3_4b-Q4_K_M.gguf"):
        (z / nome).write_bytes(b"stub")
    return b, z


def test_pytorch_alloc_conf_e_env_subprocesso() -> None:
    expected = "expandable_segments:True,max_split_size_mb:512"
    assert mesh_trellis.PYTORCH_ALLOC_CONF_PADRAO == expected
    d = mesh_trellis.env_subprocesso_trellis2({})
    assert (d["PYTORCH_ALLOC_CONF"], d["PYTORCH_CUDA_ALLOC_CONF"], d["ATTN_BACKEND"]) == (expected, expected, "flash_attn")
    over = mesh_trellis.env_subprocesso_trellis2({"PYTORCH_ALLOC_CONF": "a", "PYTORCH_CUDA_ALLOC_CONF": "b", "ATTN_BACKEND": "sdpa"})
    assert (over["PYTORCH_ALLOC_CONF"], over["PYTORCH_CUDA_ALLOC_CONF"], over["ATTN_BACKEND"]) == ("a", "b", "sdpa")


def test_steps_por_estagio_trellis2(monkeypatch: pytest.MonkeyPatch) -> None:
    assert mesh_trellis.steps_por_estagio_trellis2(None) == (12, 12, 12)
    assert mesh_trellis.steps_por_estagio_trellis2({"qualidade": "standard"}) == (12, 12, 12)
    assert mesh_trellis.steps_por_estagio_trellis2({"qualidade": "hero"}) == (12, 25, 25)
    assert mesh_trellis.steps_por_estagio_trellis2({"qualidade": "ultra"}) == (12, 25, 25)
    monkeypatch.setenv("FORGE3D_TRELLIS2_STEPS", "30")
    assert mesh_trellis.steps_por_estagio_trellis2({"qualidade": "hero"}) == (30, 30, 30)
    monkeypatch.setenv("FORGE3D_TRELLIS2_SS_STEPS", "8")
    monkeypatch.setenv("FORGE3D_TRELLIS2_SHAPE_STEPS", "1")
    monkeypatch.setenv("FORGE3D_TRELLIS2_TEX_STEPS", "200")
    assert mesh_trellis.steps_por_estagio_trellis2({"qualidade": "hero"}) == (8, 1, 200)
    for var in ("FORGE3D_TRELLIS2_SS_STEPS", "FORGE3D_TRELLIS2_SHAPE_STEPS", "FORGE3D_TRELLIS2_TEX_STEPS"):
        for bad in ("0", "201", "-2", "abc"):
            with monkeypatch.context() as mp, pytest.raises(ValueError):
                mp.setenv(var, bad)
                mesh_trellis.steps_por_estagio_trellis2()


def test_getters_validacao_e_preflight_p3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert mesh_trellis.step_cache_trellis2() == "none"
    assert mesh_trellis.step_cache_thresh_trellis2() == pytest.approx(0.12)
    assert (mesh_trellis.keep_loaded_trellis2(), mesh_trellis.pin_memory_trellis2()) == ("auto", "auto")
    assert (mesh_trellis.compile_trellis2(), mesh_trellis.attn_backend_trellis2()) == ("0", "flash_attn")
    for v, n in [("MagCache", "magcache"), ("TAYLORSEER", "taylorseer"), ("NONE", "none")]:
        monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE", v)
        assert mesh_trellis.step_cache_trellis2() == n
    for v, n in [("true", "1"), ("on", "1"), ("false", "0"), ("off", "0"), ("auto", "auto")]:
        monkeypatch.setenv("FORGE3D_TRELLIS2_KEEP_LOADED", v)
        monkeypatch.setenv("FORGE3D_TRELLIS2_PIN_MEMORY", v)
        assert mesh_trellis.keep_loaded_trellis2() == n and mesh_trellis.pin_memory_trellis2() == n
    for v, n in [("off", "0"), ("false", "0"), ("1", "default"), ("reduce-overhead", "reduce-overhead")]:
        monkeypatch.setenv("FORGE3D_TRELLIS2_COMPILE", v)
        assert mesh_trellis.compile_trellis2() == n
    for b in ("flash_attn", "sdpa", "sageattn", "xformers", "naive"):
        monkeypatch.setenv("ATTN_BACKEND", b)
        assert mesh_trellis.attn_backend_trellis2() == b
    tdir = tmp_path / "tr2_pf"
    _trellis2_fake(tdir)
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR", str(tdir))
    monkeypatch.setenv("FORGE3D_MODELO_MESH", "trellis2")
    for var, bad, fn in [
        ("FORGE3D_TRELLIS2_SS_STEPS", "0", mesh_trellis.steps_por_estagio_trellis2),
        ("FORGE3D_TRELLIS2_STEP_CACHE", "magic", mesh_trellis.step_cache_trellis2),
        ("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.0", mesh_trellis.step_cache_thresh_trellis2),
        ("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "1.1", mesh_trellis.step_cache_thresh_trellis2),
        ("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "nan", mesh_trellis.step_cache_thresh_trellis2),
        ("FORGE3D_TRELLIS2_KEEP_LOADED", "maybe", mesh_trellis.keep_loaded_trellis2),
        ("FORGE3D_TRELLIS2_PIN_MEMORY", "yes", mesh_trellis.pin_memory_trellis2),
        ("FORGE3D_TRELLIS2_COMPILE", "max-autotune", mesh_trellis.compile_trellis2),
        ("ATTN_BACKEND", "triton", mesh_trellis.attn_backend_trellis2),
    ]:
        with monkeypatch.context() as mp:
            mp.setenv(var, bad)
            with pytest.raises(ValueError):
                fn()
            ok, msg = mesh_trellis.preflight_trellis2()
            assert ok is False and msg.startswith("P3:")


def test_cache_tag_trellis2_d6_e_bytes_optim(monkeypatch: pytest.MonkeyPatch) -> None:
    base = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.25")
    assert mesh_trellis.cache_tag_trellis2() == base
    monkeypatch.delenv("FORGE3D_TRELLIS2_STEP_CACHE_THRESH")
    muts = [("FORGE3D_TRELLIS2_SS_STEPS", "10"), ("FORGE3D_TRELLIS2_SHAPE_STEPS", "20"), ("FORGE3D_TRELLIS2_TEX_STEPS", "18"),
            ("FORGE3D_TRELLIS2_STEP_CACHE", "magcache"), ("FORGE3D_TRELLIS2_COMPILE", "default"), ("ATTN_BACKEND", "sdpa")]
    tags = {base}
    for var, val in muts:
        with monkeypatch.context() as mp:
            mp.setenv(var, val)
            t = mesh_trellis.cache_tag_trellis2()
            assert t != base
            tags.add(t)
    assert len(tags) == len(muts) + 1
    monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE", "taylorseer")
    t1 = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.25")
    assert mesh_trellis.cache_tag_trellis2() != t1
    for path in (OPTIM_PATH, STEP_CACHE_PATH):
        assert path.is_file()
        orig = path.read_bytes()
        try:
            t_antes = mesh_trellis.cache_tag_trellis2()
            path.write_bytes(orig + b"\n# d6-tag-probe\n")
            assert mesh_trellis.cache_tag_trellis2() != t_antes
        finally:
            path.write_bytes(orig)


def test_executar_single_shot_15_flags_e_worker_req(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tdir = tmp_path / "tr2"
    _trellis2_fake(tdir)
    shim = tmp_path / "shim15.py"
    shim.write_text(
        "import argparse, json, os\nfrom pathlib import Path\np = argparse.ArgumentParser()\n"
        "for f in ('--imagem','--saida-dir','--resultado','--models-dir','--repo-dir','--modelo','--seed','--quant','--pipeline-type',"
        "'--steps','--shape-guidance','--tex-guidance','--texture-size','--decimation-target','--remesh-project'): p.add_argument(f, required=True)\n"
        "a = p.parse_args(); out = Path(a.saida_dir); out.mkdir(parents=True, exist_ok=True); (out / 'modelo.glb').write_bytes(b'glTF' + b'\\x00' * 32)\n"
        "keys = ('FORGE3D_TRELLIS2_SS_STEPS','FORGE3D_TRELLIS2_SHAPE_STEPS','FORGE3D_TRELLIS2_TEX_STEPS','FORGE3D_TRELLIS2_STEP_CACHE',"
        "'FORGE3D_TRELLIS2_STEP_CACHE_THRESH','FORGE3D_TRELLIS2_KEEP_LOADED','FORGE3D_TRELLIS2_PIN_MEMORY','FORGE3D_TRELLIS2_COMPILE','ATTN_BACKEND')\n"
        "Path(a.resultado).write_text(json.dumps({'ok': True, 'modelo': a.modelo, 'faces': 10, 'env': {k: os.environ.get(k) for k in keys}}))\n",
        encoding="utf-8",
    )
    fake_wk = _fake_worker(tmp_path / "fake_wk.py")
    for k, v in {
        "FORGE3D_MODELO_MESH": "trellis2", "FORGE3D_TRELLIS2_DIR": str(tdir), "FORGE3D_TRELLIS2_SCRIPT": str(shim),
        "FORGE3D_TRELLIS2_WORKER_SCRIPT": str(fake_wk), "FORGE3D_DELIGHT": "0", "FORGE3D_TRELLIS2_STEP_CACHE": "magcache",
        "FORGE3D_TRELLIS2_STEP_CACHE_FORCE": "1", "FORGE3D_TRELLIS2_STEP_CACHE_THRESH": "0.15", "FORGE3D_TRELLIS2_KEEP_LOADED": "1",
        "FORGE3D_TRELLIS2_PIN_MEMORY": "auto", "FORGE3D_TRELLIS2_COMPILE": "default", "ATTN_BACKEND": "sdpa",
    }.items():
        monkeypatch.setenv(k, v)
    img = _png(tmp_path / "in.png")
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "0")
    res_ss = mesh_trellis.executar_i23d_trellis2_local({"id": "s1", "qualidade": "hero"}, tmp_path / "out_ss", img, dict(os.environ))
    assert res_ss["env"] == {
        "FORGE3D_TRELLIS2_SS_STEPS": "12", "FORGE3D_TRELLIS2_SHAPE_STEPS": "25", "FORGE3D_TRELLIS2_TEX_STEPS": "25",
        "FORGE3D_TRELLIS2_STEP_CACHE": "magcache", "FORGE3D_TRELLIS2_STEP_CACHE_THRESH": "0.15",
        "FORGE3D_TRELLIS2_KEEP_LOADED": "1", "FORGE3D_TRELLIS2_PIN_MEMORY": "auto",
        "FORGE3D_TRELLIS2_COMPILE": "default", "ATTN_BACKEND": "sdpa",
    }
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "1")
    res_wk = mesh_trellis.executar_i23d_trellis2_local({"id": "w1", "qualidade": "hero"}, tmp_path / "out_wk", img, dict(os.environ))
    for k, exp in [("ss_steps", 12), ("shape_steps", 25), ("tex_steps", 25), ("step_cache", "magcache"), ("step_cache_thresh", 0.15),
                   ("keep_loaded", "1"), ("pin_memory", "auto"), ("compile", "default"), ("attn_backend", "sdpa")]:
        assert res_wk["req"][k] == exp


def test_worker_config_chave_e_reciclagem(tmp_path: Path) -> None:
    base = {"quant": "BF16", "pipeline_type": "512", "tiled_tex": False, "keep_loaded": "auto", "pin_memory": "0", "compile": "0", "attn_backend": "flash_attn"}
    k0 = mesh_trellis_worker._config_chave(base)
    for k, v in [("keep_loaded", "1"), ("pin_memory", "1"), ("compile", "default"), ("attn_backend", "sdpa")]:
        assert mesh_trellis_worker._config_chave({**base, k: v}) != k0
    info = _trellis2_fake(tmp_path / "tr2_w")
    wk = _fake_worker(tmp_path / "wk.py")
    client = mesh_trellis_worker.Trellis2WorkerClient()
    try:
        pids = []
        for i, over in enumerate([{}, {"keep_loaded": "1"}, {"attn_backend": "sdpa"}]):
            rp = tmp_path / f"r{i}.json"
            r = client.infer({**base, **over, "imagem": "x.png", "saida_dir": str(tmp_path / f"o{i}"), "resultado": str(rp)},
                             venv_py=info["venv_py"], worker_script=wk, env=dict(os.environ), timeout_s=15)
            assert r["ok"] is True
            pids.append(json.loads(rp.read_text())["pid"])
        assert len(set(pids)) == 3
    finally:
        client.shutdown()


def _carregar_optim():
    spec = importlib.util.spec_from_file_location("trellis2_optim", OPTIM_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeTensor:
    def __init__(self, data: list[float], dtype: str = "float32", device: str = "cuda:0") -> None:
        self._data = [float(x) for x in data]
        self.shape, self.dtype, self.device = (len(self._data),), dtype, device

    def _op(self, o, fn):
        vals = o._data if isinstance(o, _FakeTensor) else [float(o)] * len(self._data)
        return _FakeTensor([fn(a, b) for a, b in zip(self._data, vals)], self.dtype, self.device)

    def __add__(self, o): return self._op(o, lambda a, b: a + b)
    def __sub__(self, o): return self._op(o, lambda a, b: a - b)
    def __mul__(self, o): return self._op(o, lambda a, b: a * b)
    def __truediv__(self, o): return self._op(o, lambda a, b: a / b)
    def __neg__(self): return _FakeTensor([-x for x in self._data], self.dtype, self.device)
    def abs(self): return _FakeTensor([abs(x) for x in self._data], self.dtype, self.device)
    def norm(self): return _FakeTensor([sum(x * x for x in self._data) ** 0.5])
    def mean(self): return _FakeTensor([sum(self._data) / max(len(self._data), 1)])
    def sum(self): return _FakeTensor([sum(self._data)])
    def item(self): return self._data[0]
    def clone(self): return _FakeTensor(list(self._data), self.dtype, self.device)
    def detach(self): return self.clone()
    def float(self): return _FakeTensor(list(self._data), "float32", self.device)
    def numel(self): return len(self._data)


class _FakeSparseTensor:
    def __init__(self, feats: _FakeTensor, coords: tuple[int, ...] = (0,)) -> None:
        self.feats, self.coords, self.shape, self.dtype, self.device = feats, coords, feats.shape, feats.dtype, feats.device
    def replace(self, feats: _FakeTensor) -> _FakeSparseTensor: return _FakeSparseTensor(feats, self.coords)

def _fake_torch():
    return SimpleNamespace(Tensor=_FakeTensor, float32="float32", bfloat16="bfloat16", no_grad=lambda: nullcontext(),
                           is_tensor=lambda o: isinstance(o, _FakeTensor), zeros_like=lambda t: _FakeTensor([0.0] * len(t._data), t.dtype, t.device),
                           abs=lambda t: t.abs(), norm=lambda t: t.norm(), mean=lambda t: t.mean())

def test_optim_resolvers_e_profiler() -> None:
    optim = _carregar_optim()
    for a, exp in [(("1", "1024_cascade", "BF16", 1000), True), (("0", "512", "BF16", 32000), False), (("auto", "512", "BF16", None), True),
                   (("auto", "512", "BF16", 26000), True), (("auto", "512", "BF16", 25999), False), (("auto", "512", "Q8_0", 9000), True),
                   (("auto", "512", "Q8_0", 8999), False), (("auto", "1024_cascade", "BF16", 64000), False)]:
        assert optim.resolver_keep_loaded(*a) is exp
    for a, exp in [(("0", True, "512", "BF16", 64000), False), (("1", True, "512", "BF16", 64000), True), (("1", False, "512", "BF16", 64000), False),
                   (("auto", True, "512", "BF16", None), False), (("auto", False, "512", "BF16", 32000), False), (("auto", True, "1024_cascade", "BF16", 32000), False),
                   (("auto", True, "512", "BF16", 16000), True), (("auto", True, "512", "BF16", 15999), False), (("auto", True, "512", "Q8_0", 12000), True),
                   (("auto", True, "512", "Q8_0", 11999), False)]:
        assert optim.resolver_pin_memory(*a) is exp
    prof = optim.instalar_profiler_estagios(SimpleNamespace(models={}))
    assert all(ch in prof.resumo() and isinstance(prof.resumo()[ch], float) for ch in ("cond", "ss", "shape_slat", "tex_slat", "decode_shape", "decode_tex", "swap_s"))
    prof.reset()
    assert all(v == 0.0 for v in prof.resumo().values())


@pytest.mark.parametrize(("mode", "warmup"), [("none", 10), ("magcache", 2), ("taylorseer", 3)])
def test_optim_step_cache_e_attn_backend(monkeypatch: pytest.MonkeyPatch, mode: str, warmup: int) -> None:
    optim = _carregar_optim()

    class _Flow:
        def __init__(self) -> None:
            self.called_t: list[float] = []

        def forward(self, x, t, cond=None):
            self.called_t.append(float(t.item() if hasattr(t, "item") else t))
            d = 1.0 if cond == "pos" else 0.5
            return x.replace(_FakeTensor([d, d])) if isinstance(x, _FakeSparseTensor) else _FakeTensor([d, d])

        def __call__(self, *a, **kw):
            return self.forward(*a, **kw)

    flow = _Flow()
    pipe = SimpleNamespace(models={"sparse_structure_flow_model": flow})
    ctrl = optim.instalar_step_cache(pipe, mode=mode, thresh=0.12, torch_mod=_fake_torch())
    step_map = {"ss": 10, "sparse_structure_flow_model": 10}
    ctrl.reset(step_map)
    x_st = _FakeSparseTensor(_FakeTensor([1.0, 1.0]))
    ts = [1.0 - i * 0.1 for i in range(10)]
    for t in ts:
        assert isinstance(pipe.models["sparse_structure_flow_model"](x_st, t, "pos"), _FakeSparseTensor)
        assert isinstance(pipe.models["sparse_structure_flow_model"](x_st, t, "neg"), _FakeSparseTensor)
    st = ctrl.stats()
    assert set(st) >= {"mode", "total_calls", "skipped_calls", "skip_ratio"} and st["mode"] == mode and st["total_calls"] == 20
    if mode == "none":
        assert st["skipped_calls"] == 0 and st["skip_ratio"] == 0.0
    else:
        assert st["skipped_calls"] > 0 and 0.0 < st["skip_ratio"] < 1.0
        for t_warm in ts[:warmup]:
            assert flow.called_t.count(t_warm) == 2
        assert flow.called_t.count(ts[-1]) == 2
    ctrl.reset(step_map)
    assert ctrl.stats()["total_calls"] == 0
    monkeypatch.setitem(sys.modules, "sageattention", None)
    with pytest.raises(RuntimeError):
        optim.aplicar_attn_backend("sageattn")
    assert isinstance(optim.aplicar_attn_backend("sdpa"), dict)


def test_optim_pinned_offload_e_torch_compile_fallbacks() -> None:
    optim = _carregar_optim()

    class _NoNbMod:
        def __init__(self) -> None:
            self.nb_attempts, self.sync_calls = 0, []

        def parameters(self):
            return [SimpleNamespace(is_cuda=False, is_pinned=lambda: False, data=SimpleNamespace(pin_memory=lambda: "pinned"))]

        def to(self, device, **kw):
            if "non_blocking" in kw:
                self.nb_attempts += 1
                raise TypeError("to() got an unexpected keyword argument 'non_blocking'")
            self.sync_calls.append(device)
            return self

    mod_nb = _NoNbMod()
    pin_info = optim.aplicar_pinned_offload(SimpleNamespace(models={"m": mod_nb}), SimpleNamespace())
    assert pin_info["ativo"] is True and pin_info["tensors_pinned"] == 1
    assert mod_nb.to("cuda") is mod_nb and mod_nb.to("cuda") is mod_nb
    assert mod_nb.nb_attempts == 1 and mod_nb.sync_calls == ["cuda", "cuda"]

    class _CompMod:
        def __init__(self) -> None:
            self.eager_calls = 0

        def forward(self, x: int) -> int:
            self.eager_calls += 1
            return x + 1

    compiled_calls = 0

    def _stub_compile(fn, **_kw):
        def _bad(x: int) -> int:
            nonlocal compiled_calls
            compiled_calls += 1
            raise AssertionError("guard mismatch")
        return _bad

    m0 = _CompMod()
    orig_fwd = m0.forward
    pipe = SimpleNamespace(models={"sparse_structure_flow_model": m0})
    reloads = [m0, _CompMod()]
    pipe.load_sparse_structure_model = lambda: pipe.models.__setitem__("sparse_structure_flow_model", reloads.pop(0))
    comp_meta = optim.aplicar_torch_compile(pipe, "default", SimpleNamespace(compile=_stub_compile))
    assert comp_meta["compilados"] == ["sparse_structure_flow_model"]
    assert m0.forward(10) == 11 and m0.forward == orig_fwd and m0.forward(20) == 21
    assert compiled_calls == 1 and m0.eager_calls == 2
    assert "AssertionError: guard mismatch" in comp_meta["erros"]["sparse_structure_flow_model"]
    pipe.load_sparse_structure_model()
    pipe.load_sparse_structure_model()
    assert comp_meta["compilados"].count("sparse_structure_flow_model") == 1


def test_concept_infer_alloc_conf_slicing_e_cli(tmp_path: Path) -> None:
    fake_pkg = tmp_path / "fakepkg"
    fake_pkg.mkdir()
    probe = tmp_path / "torch_probe.json"
    (fake_pkg / "torch.py").write_text(
        "import json, os\nfrom pathlib import Path\n"
        f"Path({str(probe)!r}).write_text(json.dumps({{'alloc': os.environ.get('PYTORCH_ALLOC_CONF'), "
        "'cuda_alloc': os.environ.get('PYTORCH_CUDA_ALLOC_CONF')}}))\n".replace("}}", "}"), encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k not in ("PYTORCH_ALLOC_CONF", "PYTORCH_CUDA_ALLOC_CONF")}
    env["PYTHONPATH"] = f"{fake_pkg}{os.pathsep}{RAIZ / 'src'}"
    code = (
        f"import importlib.util\nspec = importlib.util.spec_from_file_location('ci', {str(CONCEPT_INFER)!r})\n"
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); import torch\n"
        "assert mod.resolver_attention_slicing('auto', 512, 512, '') is False\n"
        "assert mod.resolver_attention_slicing('auto', 513, 512, '') is True\n"
        "assert mod.resolver_attention_slicing('auto', 512, 512, 'pose') is True\n"
        "assert mod.resolver_attention_slicing('on', 512, 512, '') is True\n"
        "assert mod.resolver_attention_slicing('off', 1024, 1024, 'pose') is False\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    dados = json.loads(probe.read_text())
    assert dados["alloc"] == dados["cuda_alloc"] == "expandable_segments:True,max_split_size_mb:512"
    hp = subprocess.run([sys.executable, str(CONCEPT_INFER), "--help"], env=env, capture_output=True, text=True, timeout=30)
    assert hp.returncode == 0 and "--attention-slicing" in hp.stdout


def test_licencas_sdcpp_e_concept_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "z_image_turbo" in LICENCAS and LICENCAS["z_image_turbo"]["uso_comercial"] is True
    assert "Apache-2.0" in LICENCAS["z_image_turbo"]["notice"]
    sdcpp = importlib.import_module("forge3d.providers.concept_sdcpp")
    ok_m, msg_m = sdcpp.preflight_sdcpp()
    assert ok_m is False and msg_m.startswith("P3.5:")
    bin_path, zdir = _sdcpp_fake(tmp_path / "sdcpp_ok")
    monkeypatch.setenv("FORGE3D_SDCPP_BIN", str(bin_path))
    monkeypatch.setenv("FORGE3D_ZIMAGE_DIR", str(zdir))
    assert sdcpp.preflight_sdcpp()[0] is True
    cmd, env_cmd = sdcpp.montar_comando_sdcpp({"id": "c1", "prompt": "orc warrior", "seed": 42}, tmp_path / "out_sd")
    assert isinstance(env_cmd, dict) and all(f in cmd for f in (
        "--diffusion-model", "--vae", "--llm", "--cfg-scale", "--steps", "-W", "-H", "-s", "--offload-to-cpu", "--diffusion-fa", "-p", "-o",
    ))
    assert concept.resolver_provider_conceito({"provider_conceito": "z_image_turbo"}) == "z_image_turbo"
    assert concept.resolver_provider_conceito({"provider_conceito": "sdcpp"}) == "z_image_turbo"
    prov = concept.ConceptProvider()
    v0 = prov.versao
    with monkeypatch.context() as mp:
        mp.setenv("FORGE3D_CONCEPT_ATTENTION_SLICING", "on")
        assert prov.versao != v0
    with monkeypatch.context() as mp:
        mp.setenv("FORGE3D_PROVIDER_CONCEITO", "z_image_turbo")
        assert prov.versao != v0
    ref = _png(tmp_path / "ref.png")
    with pytest.raises(ForgeError):
        prov.gerar({"id": "v4", "prompt": "golem", "seed": 1, "provider_conceito": "z_image_turbo", "vistas": 4}, tmp_path / "o4")
    with pytest.raises(ForgeError):
        prov.gerar({"id": "rs", "prompt": "golem", "seed": 1, "provider_conceito": "z_image_turbo", "referencia_estilo": str(ref)}, tmp_path / "or")


def test_concept_sdcpp_infer_cli_help_e_i9_json(tmp_path: Path) -> None:
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}
    h = subprocess.run([sys.executable, str(SDCPP_INFER), "--help"], env=env, capture_output=True, text=True, timeout=30)
    assert h.returncode == 0 and all(f in h.stdout for f in (
        "--sd-cli", "--diffusion-model", "--vae", "--llm", "--prompt", "--negative", "--seed", "--largura", "--altura", "--passos", "--cfg-scale", "--saida", "--resultado",
    ))
    res_json = tmp_path / "res_err.json"
    err = subprocess.run(
        [sys.executable, str(SDCPP_INFER), "--sd-cli", str(tmp_path / "no-bin"), "--diffusion-model", str(tmp_path / "m.gguf"),
         "--vae", str(tmp_path / "v.safetensors"), "--llm", str(tmp_path / "l.gguf"), "--prompt", "test",
         "--saida", str(tmp_path / "out.png"), "--resultado", str(res_json)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert err.returncode != 0 and err.stdout == ""
    dados = json.loads(res_json.read_text(encoding="utf-8"))
    assert dados["ok"] is False and isinstance(dados.get("erro"), str) and dados["erro"].strip()
