"""Testes clean-room do stack GO TRELLIS.2 (SDNQ, optim, retexture, perfis P5b, inpaint seguro)."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from forge3d import cache_diag
from forge3d.providers import mesh_trellis, mesh_trellis_worker

RAIZ = Path(__file__).resolve().parents[1]
SDNQ_PATH, OPTIM_PATH, RETEX_PATH, INFER_PATH = (RAIZ / "tools" / f"trellis2_{n}.py" for n in ("sdnq", "optim", "retexture", "infer"))
_ENV_LIMPAR = (
    "FORGE3D_MODELO_MESH", "FORGE3D_I23D_DEVICE", "FORGE3D_TRELLIS2_DIR", "FORGE3D_TRELLIS2_SCRIPT", "FORGE3D_TRELLIS2_WORKER_SCRIPT",
    "FORGE3D_TRELLIS2_SDNQ", "FORGE3D_TRELLIS2_SDNQ_DIR", "FORGE3D_TRELLIS2_TO_GLB_PERFIL", "FORGE3D_TRELLIS2_TEX_GUIDANCE",
    "FORGE3D_I23D_DECIMATION_TARGET", "FORGE3D_TRELLIS2_DECIMATION", "FORGE3D_TEX_PX", "FORGE3D_DELIGHT",
    "FORGE3D_TRELLIS2_WARM_WORKER", "FORGE3D_TRELLIS2_QUANT", "FORGE3D_TRELLIS2_PIPELINE_TYPE", "FORGE3D_TRELLIS2_COMPILE",
)


def _load_tool(nome: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(nome, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _limpar_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(exist_ok=True)
    for var in _ENV_LIMPAR:
        monkeypatch.delenv(var, raising=False)
    mesh_trellis._DIAGNOSTICO_TRELLIS2.clear()


class _FakeTensor:
    def __init__(self, shape=(2, 2), dtype="float32", device="cpu", req_grad=True) -> None:
        self.shape, self.dtype, self.device = tuple(shape), dtype, str(device)
        self.requires_grad, self._pinned, self.data = req_grad, False, self

    @property
    def is_meta(self) -> bool: return self.device == "meta"
    @property
    def is_cuda(self) -> bool: return self.device.startswith("cuda")
    def is_pinned(self) -> bool: return self._pinned
    def pin_memory(self) -> _FakeTensor: self._pinned = True; return self  # noqa: E702
    def cpu(self) -> _FakeTensor: return self.to("cpu")
    def cuda(self) -> _FakeTensor: return self.to("cuda:0")
    def requires_grad_(self, flag: bool = True) -> _FakeTensor: self.requires_grad = flag; return self  # noqa: E702
    def numel(self) -> int:
        n = 1
        for d in self.shape: n *= d  # noqa: E701
        return n

    def to(self, device=None, dtype=None, **_kw: Any) -> _FakeTensor:
        t = _FakeTensor(self.shape, dtype or self.dtype, device or self.device, self.requires_grad)
        t._pinned = self._pinned and not t.is_cuda
        return t


class _FakeModule:
    def __init__(self, device="meta", rope_device="meta") -> None:
        self._params = {"w": _FakeTensor((4, 4), "bfloat16", device), "norm": _FakeTensor((4,), "float32", device)}
        self._buffers = {"scale": _FakeTensor((4,), "float32", device)}
        self.rope_phases = _FakeTensor((8, 4), "float32", rope_device, req_grad=False)
        self.freqs = _FakeTensor((8,), "float32", rope_device, req_grad=False)
        self.training, self.loaded_sd = True, None

    def named_parameters(self, **_kw: Any): return list(self._params.items())
    def named_buffers(self, **_kw: Any): return list(self._buffers.items())
    def parameters(self): return list(self._params.values())
    def buffers(self): return list(self._buffers.values())
    def modules(self): return [self]
    def eval(self) -> _FakeModule: self.training = False; return self  # noqa: E702
    def cpu(self) -> _FakeModule: return self.to("cpu")

    def requires_grad_(self, flag: bool = True) -> _FakeModule:
        for t in (*self._params.values(), *self._buffers.values()): t.requires_grad_(flag)  # noqa: E701
        return self

    def load_state_dict(self, sd: dict[str, Any], **_kw: Any) -> tuple[list[str], list[str]]:
        self.loaded_sd = sd
        for k, v in sd.items():
            if k in self._params: self._params[k] = v  # noqa: E701
            elif k in self._buffers: self._buffers[k] = v  # noqa: E701
        return [], []

    def to(self, device=None, **_kw: Any) -> _FakeModule:
        dev = str(device)
        for d in (self._params, self._buffers):
            for k, v in d.items(): d[k] = v.to(dev)  # noqa: E701
        self.rope_phases, self.freqs = self.rope_phases.to(dev), self.freqs.to(dev)
        return self


def _build_fake_torch() -> Any:
    rng_state, ctx_dev = [12345], ["cpu"]

    class _Dev(str):
        @property
        def type(self) -> str: return self.split(":")[0]
        def __enter__(self):
            self._prev, ctx_dev[0] = ctx_dev[0], str(self)
            return self
        def __exit__(self, *_a): ctx_dev[0] = self._prev

    def _mk(s, dtype="float32", device=None):
        shp = s[0] if len(s) == 1 and isinstance(s[0], tuple) else s
        return _FakeTensor(shp, dtype, device or ctx_dev[0])

    return types.SimpleNamespace(
        float32="float32", float16="float16", bfloat16="bfloat16", int64="int64",
        Tensor=_FakeTensor, device=_Dev,
        get_rng_state=lambda: list(rng_state), set_rng_state=lambda s: rng_state.__setitem__(0, s[0]),
        empty=lambda *s, dtype="float32", device=None: _mk(s, dtype, device),
        zeros=lambda *s, dtype="float32", device=None: _mk(s, dtype, device),
        ones=lambda *s, dtype="float32", device=None: _mk(s, dtype, device),
        arange=lambda n, dtype="float32", device=None: _FakeTensor((n,), dtype, device or ctx_dev[0]),
        is_tensor=lambda o: isinstance(o, _FakeTensor),
        no_grad=lambda: contextmanager(lambda: (yield))(),
        _rng=rng_state, _ctx_dev=ctx_dev,
    )


def _mk_sdnq_ckpts(sdnq_dir: Path, dits: frozenset[str]) -> None:
    sdnq_dir.mkdir(parents=True, exist_ok=True)
    for d in dits:
        (sdnq_dir / f"{d}.json").write_text(json.dumps({"name": "FakeDit", "args": {}}), encoding="utf-8")
        (sdnq_dir / f"{d}.safetensors").write_bytes(b"stub")
        (sdnq_dir / f"{d}_quantization_config.json").write_text("{}", encoding="utf-8")


def test_sdnq_constantes_resolver_ckpts_e_triton_shim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sdnq = _load_tool("trellis2_sdnq", SDNQ_PATH)
    assert sdnq.SDNQ_HYBRID_DITS == frozenset({
        "slat_flow_img2shape_dit_1_3B_512_bf16",
        "slat_flow_imgshape2tex_dit_1_3B_512_bf16",
    })
    assert sdnq.resolver_sdnq_dir(tmp_path / "models") == tmp_path / "models" / "Trellis2" / "sdnq_int8_svd32"
    custom = tmp_path / "custom_sdnq"
    monkeypatch.setenv("FORGE3D_TRELLIS2_SDNQ_DIR", str(custom))
    assert sdnq.resolver_sdnq_dir(tmp_path / "models") == custom

    assert sdnq.sdnq_ckpts_prontos(custom) is False
    _mk_sdnq_ckpts(custom, sdnq.SDNQ_HYBRID_DITS)
    assert sdnq.sdnq_ckpts_prontos(custom) is True
    (custom / "slat_flow_img2shape_dit_1_3B_512_bf16_quantization_config.json").unlink()
    assert sdnq.sdnq_ckpts_prontos(custom) is False

    triton_mod = types.ModuleType("triton")
    tl_mod = types.ModuleType("triton.language")
    core_mod = types.ModuleType("triton.language.core")
    core_mod.mul, core_mod.add, core_mod.sub = object(), object(), object()
    tl_mod.core = core_mod
    triton_mod.language = tl_mod
    for k, m in (("triton", triton_mod), ("triton.language", tl_mod), ("triton.language.core", core_mod)):
        monkeypatch.setitem(sys.modules, k, m)
    assert sdnq.instalar_shim_triton_351() is True and sdnq.instalar_shim_triton_351() is True
    assert (tl_mod.mul, tl_mod.add, tl_mod.sub) == (core_mod.mul, core_mod.add, core_mod.sub)


def test_sdnq_single_load_fixed_dtypes_rng_e_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    sdnq = _load_tool("trellis2_sdnq", SDNQ_PATH)
    torch_mod = _build_fake_torch()
    models_dir = tmp_path / "models"
    ckpt_base = models_dir / "Trellis2" / "ckpts" / "slat_flow_img2shape_dit_1_3B_512_bf16"
    ckpt_base.parent.mkdir(parents=True, exist_ok=True)
    ckpt_base.with_suffix(".json").write_text(json.dumps({"name": "FakeDit", "args": {}}), encoding="utf-8")
    ckpt_base.with_suffix(".safetensors").write_bytes(b"stub")

    class _FakeDit(_FakeModule):
        def __init__(self, **_kw: Any) -> None:
            super().__init__(device=torch_mod._ctx_dev[0], rope_device=torch_mod._ctx_dev[0])
            self.rope_phases = _FakeTensor((8, 4), "float32", "cpu", req_grad=False)
            self.freqs = _FakeTensor((8,), "float32", "cpu", req_grad=False)

    def _orig_fp(path: str, **_kw: Any) -> _FakeModule:
        torch_mod._rng[0] = 99999
        return _FakeModule(device="cpu", rope_device="cpu")

    t2_pkg, t2_models = types.ModuleType("trellis2_gguf"), types.ModuleType("trellis2_gguf.models")
    t2_models.FakeDit, t2_models.from_pretrained = _FakeDit, _orig_fp
    t2_mm = types.ModuleType("trellis2_model_manager")
    t2_mm.resolve_local_path = lambda p: str(ckpt_base) if "img2shape" in str(p) else str(models_dir / "other")
    st_pkg, st_torch = types.ModuleType("safetensors"), types.ModuleType("safetensors.torch")
    st_torch.load_file = lambda _p, device="cpu": {
        "w": _FakeTensor((4, 4), "bfloat16", device), "norm": _FakeTensor((4,), "float32", device), "scale": _FakeTensor((4,), "float32", device),
    }
    st_pkg.torch = st_torch
    for k, m in (
        ("torch", torch_mod), ("trellis2_gguf", t2_pkg), ("trellis2_gguf.models", t2_models),
        ("trellis2_model_manager", t2_mm), ("trellis2_gguf.trellis2_model_manager", t2_mm),
        ("safetensors", st_pkg), ("safetensors.torch", st_torch),
    ):
        monkeypatch.setitem(sys.modules, k, m)

    # (c) sdnq_hybrid=True com ckpts ausentes -> fallback gracioso para BF16 com aviso em stderr
    meta = sdnq.instalar_single_load_fixed(torch_mod, models_dir, sdnq_hybrid=True, sdnq_dir=tmp_path / "missing_sdnq")
    assert meta["ativo"] is True and meta["sdnq_hybrid_solicitado"] is True and meta["sdnq_hybrid_ativo"] is False
    m_bf16 = t2_models.from_pretrained("Trellis2/ckpts/slat_flow_img2shape_dit_1_3B_512_bf16")
    assert meta.get("sdnq_fallback") is True and capsys.readouterr().err.strip()

    # (a) Preserva float32 vs bfloat16, materializa rope_phases/freqs, requires_grad=False, zero meta
    assert m_bf16._params["w"].dtype == "bfloat16" and m_bf16._params["norm"].dtype == "float32" and m_bf16._buffers["scale"].dtype == "float32"
    assert all(not t.is_meta and not t.requires_grad for _, t in m_bf16.named_parameters())
    assert all(not t.is_meta for _, t in m_bf16.named_buffers())
    assert not m_bf16.rope_phases.is_meta and not m_bf16.freqs.is_meta

    # (b) Fallback orig_fp preserva estado de RNG na CPU e zera requires_grad
    torch_mod._rng[0] = 4242
    m_fb = t2_models.from_pretrained("unmatched/other_model")
    assert torch_mod.get_rng_state() == [4242] and all(not p.requires_grad for p in m_fb.parameters())


def test_optim_flex_gemm_cu_seqlens_defer_ss_e_pinned_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    optim = _load_tool("trellis2_optim", OPTIM_PATH)

    conv_cfg = types.ModuleType("trellis2_gguf.modules.sparse.conv.config")
    conv_cfg.FLEX_GEMM_ALGO = None
    monkeypatch.setitem(sys.modules, "trellis2_gguf.modules.sparse.conv.config", conv_cfg)
    assert optim.aplicar_flex_gemm_algo("512") == "masked_implicit_gemm_splitk"
    assert conv_cfg.FLEX_GEMM_ALGO == "masked_implicit_gemm_splitk"
    assert optim.aplicar_flex_gemm_algo("1024_cascade") == "implicit_gemm"
    assert conv_cfg.FLEX_GEMM_ALGO == "implicit_gemm"

    # Cache cu_seqlens (ATTN == "flash_attn" e qkv.cum_seqlen is None) com LRU max_entries=4
    sp_cfg = types.ModuleType("trellis2_gguf.modules.sparse.config")
    sp_cfg.ATTN = "flash_attn"
    sp_fa = types.ModuleType("trellis2_gguf.modules.sparse.attention.full_attn")
    seen_cums: list[Any] = []

    def _orig_sp_attn(qkv: Any, *_a: Any, **_kw: Any) -> str:
        seen_cums.append(qkv.cum_seqlen)
        return "ok"

    sp_fa.sparse_scaled_dot_product_attention = _orig_sp_attn
    torch_cu = types.SimpleNamespace(
        int32="int32",
        tensor=lambda vals, dtype="int32", device="cuda:0": SimpleNamespace(vals=list(vals), dtype=dtype, device=str(device)),
    )
    monkeypatch.setitem(sys.modules, "torch", torch_cu)
    monkeypatch.setitem(sys.modules, "trellis2_gguf.modules.sparse.config", sp_cfg)
    monkeypatch.setitem(sys.modules, "trellis2_gguf.modules.sparse.attention.full_attn", sp_fa)

    c_info = optim.instalar_cu_seqlens_cache(max_entries=4)
    assert c_info["ativo"] is True
    for i in range(5):
        sl = 10 + i
        qkv = SimpleNamespace(cum_seqlen=None, layout=[slice(0, sl)], device="cuda:0")
        assert sp_fa.sparse_scaled_dot_product_attention(qkv) == "ok"
        assert qkv.cum_seqlen is not None
    q_hit = SimpleNamespace(cum_seqlen=None, layout=[slice(0, 14)], device="cuda:0")
    sp_fa.sparse_scaled_dot_product_attention(q_hit)
    assert seen_cums[-1] is seen_cums[-2]

    # Defer SS load dentro de Trellis2ImageTo3DPipeline.run ate image_cond_model descarregar
    events: list[str] = []

    class _FakePipe:
        def __init__(self) -> None:
            self.image_cond_model, self.models = object(), {}
        def load_sparse_structure_model(self) -> None: events.append("load_ss")
        def unload_image_cond_model(self) -> None:
            self.image_cond_model = None
            events.append("unload_cond")
        def run(self) -> str:
            self.load_sparse_structure_model()
            events.append("cond_run")
            self.unload_image_cond_model()
            self.load_sparse_structure_model()
            return "mesh"

    pipes_mod = types.ModuleType("trellis2_gguf.pipelines")
    pipes_mod.Trellis2ImageTo3DPipeline = _FakePipe
    monkeypatch.setitem(sys.modules, "trellis2_gguf.pipelines", pipes_mod)
    assert optim.instalar_defer_ss_load() is True
    p = _FakePipe()
    assert p.run() == "mesh"
    assert events.index("load_ss") > events.index("unload_cond")

    # Pinned offload: modulo inicialmente em CUDA (tensors_pinned=0), depois .cpu() -> pin + desinstalar
    mod_cuda = _FakeModule(device="cuda:0", rope_device="cuda:0")
    orig_cpu, orig_to = mod_cuda.cpu, mod_cuda.to
    pipe_pin = SimpleNamespace(models={"m": mod_cuda})
    pin_info = optim.aplicar_pinned_offload(pipe_pin, _build_fake_torch())
    assert pin_info["tensors_pinned"] == 0
    mod_cuda.cpu()
    assert pin_info["tensors_pinned"] > 0
    assert all(prm.is_pinned() for prm in mod_cuda.parameters())
    optim.desinstalar_otimizacoes_pipe(pipe_pin)
    assert mod_cuda.cpu == orig_cpu and mod_cuda.to == orig_to


def test_providers_sdnq_p5b_tex_guidance_e_worker_chave(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert mesh_trellis.sdnq_trellis2() == "auto" and mesh_trellis.perfil_to_glb_trellis2() == "standard"
    for mode in ("auto", "hybrid", "off"):
        monkeypatch.setenv("FORGE3D_TRELLIS2_SDNQ", mode.upper())
        assert mesh_trellis.sdnq_trellis2() == mode
    for var, bad, fn in (("FORGE3D_TRELLIS2_SDNQ", "bogus", mesh_trellis.sdnq_trellis2),
                         ("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "ultra_x", mesh_trellis.perfil_to_glb_trellis2)):
        monkeypatch.setenv(var, bad)
        with pytest.raises(ValueError):
            fn()
        monkeypatch.delenv(var)
    for p in ("standard", "p5b"):
        monkeypatch.setenv("FORGE3D_TRELLIS2_TO_GLB_PERFIL", p.upper())
        assert mesh_trellis.perfil_to_glb_trellis2() == p
    monkeypatch.delenv("FORGE3D_TRELLIS2_TO_GLB_PERFIL")

    assert mesh_trellis.tex_guidance_trellis2() == pytest.approx(3.0)
    for cat in ("prop", "prop_estatico", "arquitetura"):
        assert mesh_trellis.tex_guidance_trellis2({"categoria": cat}) == pytest.approx(1.0)
    for cat in ("criatura", "organic", "character", "boss"):
        assert mesh_trellis.tex_guidance_trellis2({"categoria": cat}) == pytest.approx(3.0)
    monkeypatch.setenv("FORGE3D_TRELLIS2_TEX_GUIDANCE", "2.25")
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "prop"}) == pytest.approx(2.25)
    monkeypatch.delenv("FORGE3D_TRELLIS2_TEX_GUIDANCE")

    monkeypatch.setenv("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "p5b")
    assert mesh_trellis.calcular_decimation_target({"qualidade": "hero"}) == 160000
    assert cache_diag.extrair_campos_provider({"categoria": "prop"}, SimpleNamespace(nome="i23d_trellis2"))["tex_guidance"] == pytest.approx(1.0)

    # env_sub propaga SDNQ + TO_GLB_PERFIL enquanto cli_req mantem exatamente 15 flags
    tdir = tmp_path / "tr2"
    py = tdir / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text(f"#!{sys.executable}\nimport subprocess, sys\nraise SystemExit(subprocess.call([sys.executable, *sys.argv[1:]]))\n")
    py.chmod(0o755)
    (tdir / "repo" / "trellis2_gguf").mkdir(parents=True, exist_ok=True)
    (tdir / "models" / "facebook" / "dinov3-vitl16-pretrain-lvd1689m").mkdir(parents=True, exist_ok=True)
    for rel in ("Trellis2/pipeline.json", "Trellis2/decoders/Stage1/ss_dec_conv3d_16l8_fp16.safetensors",
                "Trellis2/decoders/Stage2/shape_dec_next_dc_f16c32_fp16.safetensors", "Trellis2/decoders/Stage2/tex_dec_next_dc_f16c32_fp16.safetensors",
                "Trellis2/refiner/ss_flow_img_dit_1_3B_64_bf16.safetensors", "Trellis2/shape/slat_flow_img2shape_dit_1_3B_512_bf16.safetensors",
                "Trellis2/texture/slat_flow_imgshape2tex_dit_1_3B_512_bf16.safetensors"):
        (tdir / "models" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tdir / "models" / rel).write_bytes(b"stub")
    shim = tmp_path / "shim15.py"
    shim.write_text(
        "import json, os, sys\nfrom pathlib import Path\na = sys.argv[1:]\n"
        "od = Path(a[a.index('--saida-dir') + 1]); od.mkdir(parents=True, exist_ok=True)\n"
        "(od / 'modelo.glb').write_bytes(b'glTF' + b'\\x00' * 16)\n"
        "Path(a[a.index('--resultado') + 1]).write_text(json.dumps({'ok': True, 'modelo': 'trellis2', 'faces': 10, "
        "'flags': [x for x in a if x.startswith('--')], 'sdnq': os.environ.get('FORGE3D_TRELLIS2_SDNQ'), "
        "'perfil': os.environ.get('FORGE3D_TRELLIS2_TO_GLB_PERFIL')}))\n", encoding="utf-8",
    )
    img = tmp_path / "in.png"
    Image.new("RGBA", (16, 16), (200, 100, 50, 255)).save(img)
    for k, v in (("FORGE3D_MODELO_MESH", "trellis2"), ("FORGE3D_TRELLIS2_DIR", str(tdir)), ("FORGE3D_TRELLIS2_SCRIPT", str(shim)),
                 ("FORGE3D_TRELLIS2_SDNQ", "hybrid"), ("FORGE3D_TRELLIS2_WARM_WORKER", "0"), ("FORGE3D_DELIGHT", "0")):
        monkeypatch.setenv(k, v)
    res = mesh_trellis.executar_i23d_trellis2_local({"id": "p5b_1", "qualidade": "hero"}, tmp_path / "out", img, dict(os.environ))
    assert len(res["flags"]) == 15 and res["sdnq"] == "hybrid" and res["perfil"] == "p5b"

    base_req = {"quant": "BF16", "pipeline_type": "512", "tiled_tex": False, "keep_loaded": "auto", "pin_memory": "auto", "compile": "0", "attn_backend": "flash_attn", "sdnq_mode": "auto"}
    k_std = mesh_trellis_worker._config_chave({**base_req, "qualidade": "standard", "decimation_target": 48000})
    assert k_std == mesh_trellis_worker._config_chave({**base_req, "qualidade": "hero", "decimation_target": 160000})
    assert k_std != mesh_trellis_worker._config_chave({**base_req, "sdnq_mode": "hybrid"})


def test_retexture_guards_e_infer_inpaint_cpu_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    retex = _load_tool("trellis2_retexture", RETEX_PATH)
    models_dir, glb_in, img_in, glb_out, res_json = tmp_path / "models", tmp_path / "in.glb", tmp_path / "in.png", tmp_path / "out.glb", tmp_path / "res.json"
    models_dir.mkdir()
    glb_in.write_bytes(b"glTF")
    Image.new("RGBA", (16, 16), (100, 100, 100, 255)).save(img_in)
    with pytest.raises((ValueError, RuntimeError), match=r"1024|6\s*GB|OOM|permitir_1024"):
        retex.retexturizar_malha_trellis2(glb_in=glb_in, imagem=img_in, glb_out=glb_out, resultado=res_json, models_dir=models_dir, repo_dir=tmp_path, resolution=1024, permitir_1024=False)
    with pytest.raises((FileNotFoundError, RuntimeError), match=r"shape_enc_next_dc_f16c32_fp16\.safetensors"):
        retex.retexturizar_malha_trellis2(glb_in=glb_in, imagem=img_in, glb_out=glb_out, resultado=res_json, models_dir=models_dir, repo_dir=tmp_path, resolution=512)

    infer = _load_tool("trellis2_infer", INFER_PATH)
    cpu_calls: list[tuple[int, int]] = []
    _orig_inpaint = lambda img, _m, _r, _f: (cpu_calls.append((int(img.shape[0]), int(img.shape[1]))), img)[1]  # noqa: E731
    _arr = lambda h, w: SimpleNamespace(shape=(h, w, 3))  # noqa: E731
    out_big = infer._dilatar_inpaint_seguro(_arr(4096, 4096), _arr(4096, 4096), 3.0, 0, orig_inpaint=_orig_inpaint)
    assert out_big.shape == (4096, 4096, 3) and cpu_calls == [(4096, 4096)]

    bad_torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True), from_numpy=lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("OOM simulado GPU")))
    monkeypatch.setitem(sys.modules, "torch", bad_torch)
    out_err = infer._dilatar_inpaint_seguro(_arr(512, 512), _arr(512, 512), 3.0, 0, orig_inpaint=_orig_inpaint)
    assert out_err.shape == (512, 512, 3) and cpu_calls[-1] == (512, 512) and capsys.readouterr().err.strip()

    # Regressao (H, W, 1) single-channel (ndim=3): retorna 2D (H, W) em GPU avg_pool2d e CPU fallback
    class _ArrN:
        def __init__(self, shape: tuple[int, ...]) -> None: self.shape, self.ndim = shape, len(shape)
        def __eq__(self, _o: Any) -> Any: return self
        def __and__(self, _o: Any) -> Any: return self
        def __gt__(self, _o: Any) -> Any: return self
        def __mul__(self, _o: Any) -> Any: return self
        def __add__(self, _o: Any) -> Any: return self
        def __radd__(self, _o: Any) -> Any: return self
        def __truediv__(self, _o: Any) -> Any: return self
        def __getitem__(self, k: Any) -> _ArrN: return _ArrN(self.shape[:2] if k == (Ellipsis, 0) else self.shape + (1,) if k == (Ellipsis, None) else self.shape)
        def any(self) -> bool: return False
        def astype(self, *_a: Any, **_kw: Any) -> _ArrN: return self
        def to(self, *_a: Any, **_kw: Any) -> _ArrN: return self
        def permute(self, *d: int) -> _ArrN: return _ArrN(tuple(self.shape[i] for i in d))
        def unsqueeze(self, d: int) -> _ArrN: return _ArrN(self.shape[:d] + (1,) + self.shape[d:])
        def squeeze(self, d: int) -> _ArrN: return _ArrN(self.shape[:d] + self.shape[d + 1:])
        def clamp(self, *_a: Any, **_kw: Any) -> _ArrN: return self
        def round(self) -> _ArrN: return self
        def cpu(self) -> _ArrN: return self
        def numpy(self) -> _ArrN: return self

    gpu_torch = types.SimpleNamespace(
        float32="float32", uint8="uint8", cuda=types.SimpleNamespace(is_available=lambda: True),
        from_numpy=lambda a: a, ones_like=lambda a: a, where=lambda _m, a, _b: a,
        nn=types.SimpleNamespace(functional=types.SimpleNamespace(avg_pool2d=lambda a, **_kw: a)),
    )
    assert infer._dilatar_inpaint_seguro(_ArrN((8, 8, 1)), _ArrN((8, 8, 1)), 1.0, 0, torch_mod=gpu_torch).shape == (8, 8)
    fake_np = types.SimpleNamespace(
        float32="float32", uint8="uint8", asarray=lambda a: a, pad=lambda a, *_a, **_kw: a,
        where=lambda _m, a, _b: a, maximum=lambda a, _b: a, clip=lambda a, *_a: a, rint=lambda a: a,
    )
    monkeypatch.setitem(sys.modules, "numpy", fake_np)
    assert infer._dilatar_inpaint_seguro(_ArrN((8, 8, 1)), _ArrN((8, 8, 1)), 1.0, 0).shape == (8, 8)
