"""Independent RED-phase unit/contract tests for Forge3D Wave B (v0.9.16)."""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import stat
import sys
import weakref
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from forge3d import config
from forge3d.providers import concept_views_origem, mesh, mesh_diag, mesh_i23d, mesh_trellis, mesh_trellis_worker
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]
_INFER_PATH = RAIZ / "tools" / "trellis2_infer.py"
_WORKER_PATH = RAIZ / "tools" / "trellis2_worker.py"
_OPTIM_PATH = RAIZ / "tools" / "trellis2_optim.py"

_ENV_LIMPAR = (
    "FORGE3D_MODELO_MESH",
    "FORGE3D_I23D_DEVICE",
    "FORGE3D_TRELLIS2_DIR",
    "FORGE3D_TRELLIS2_SCRIPT",
    "FORGE3D_TRELLIS2_WORKER_SCRIPT",
    "FORGE3D_TRELLIS2_WARM_WORKER",
    "FORGE3D_TRELLIS2_QUANT",
    "FORGE3D_TRELLIS2_PIPELINE_TYPE",
    "FORGE3D_TRELLIS2_STEPS",
    "FORGE3D_TRELLIS2_SS_STEPS",
    "FORGE3D_TRELLIS2_SHAPE_STEPS",
    "FORGE3D_TRELLIS2_TEX_STEPS",
    "FORGE3D_TRELLIS2_STEP_CACHE",
    "FORGE3D_TRELLIS2_STEP_CACHE_THRESH",
    "FORGE3D_TRELLIS2_KEEP_LOADED",
    "FORGE3D_TRELLIS2_PIN_MEMORY",
    "FORGE3D_TRELLIS2_COMPILE",
    "FORGE3D_TRELLIS2_MULTIVIEW_BACK",
    "ATTN_BACKEND",
)


@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    for var in _ENV_LIMPAR:
        monkeypatch.delenv(var, raising=False)
    mesh_trellis._DIAGNOSTICO_TRELLIS2.clear()
    config.adicionar(tmp_path)
    yield
    mesh_trellis_worker.encerrar_worker_trellis2()


def _carregar_modulo(nome: str, caminho: Path):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _png_rgba(caminho: Path, cor: tuple[int, int, int, int] = (200, 70, 50, 255), size: int = 128) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    lo, hi = size // 4, (3 * size) // 4
    r0, g0, b0, a0 = cor
    for y in range(lo, hi):
        for x in range(lo, hi):
            t = ((x - lo) + (y - lo)) / max(1, 2 * (hi - lo))
            mod = 25 if ((x // 8 + y // 8) % 2 == 0) else -25
            px[x, y] = (
                max(10, min(245, int(r0 * (0.6 + 0.5 * t) + mod))),
                max(10, min(245, int(g0 * (0.6 + 0.5 * (1.0 - t)) - mod))),
                max(10, min(245, int(b0 * (0.5 + 0.6 * t) + mod // 2))),
                a0,
            )
    img.save(caminho, format="PNG")
    return caminho


def _trellis2_fake(raiz: Path) -> dict[str, Path]:
    py = raiz / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        "if len(sys.argv) >= 3 and sys.argv[1] == '-c' and 'o_voxel' in sys.argv[2]:\n"
        "    print(json.dumps({'torch': '2.6.0+cu128', 'cuda': True})); raise SystemExit(0)\n"
        "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    (raiz / "repo" / "trellis2_gguf").mkdir(parents=True, exist_ok=True)
    m = raiz / "models"
    for rel in (
        "Trellis2/pipeline.json",
        "Trellis2/decoders/Stage1/ss_dec_conv3d_16l8_fp16.safetensors",
        "Trellis2/decoders/Stage2/shape_dec_next_dc_f16c32_fp16.safetensors",
        "Trellis2/decoders/Stage2/tex_dec_next_dc_f16c32_fp16.safetensors",
        "Trellis2/refiner/ss_flow_img_dit_1_3B_64_bf16.safetensors",
        "Trellis2/shape/slat_flow_img2shape_dit_1_3B_512_bf16.safetensors",
        "Trellis2/texture/slat_flow_imgshape2tex_dit_1_3B_512_bf16.safetensors",
    ):
        p = m / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"stub")
    (m / "facebook" / "dinov3-vitl16-pretrain-lvd1689m").mkdir(parents=True, exist_ok=True)
    return {"venv_py": py, "models": m, "repo": raiz / "repo"}


def _fake_worker_captura(path: Path) -> Path:
    path.write_text(
        "import json, sys\nfrom pathlib import Path\nproto, sys.stdout = sys.stdout, sys.stderr\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m['cmd'] == 'shutdown': proto.write('{\"ok\":true}\\n'); proto.flush(); break\n"
        "    if m['cmd'] == 'infer':\n"
        "        req = json.loads(Path(m['req_path']).read_text(encoding='utf-8'))\n"
        "        out = Path(req['saida_dir']); out.mkdir(parents=True, exist_ok=True)\n"
        "        (out / 'modelo.glb').write_bytes(b'glTF' + b'\\x00' * 32)\n"
        "        Path(req['resultado']).write_text(json.dumps({'ok': True, 'modelo': req.get('modelo'), 'faces': 12, 'req': req}))\n"
        "        proto.write(json.dumps({'ok': True, 'resultado': req['resultado'], 'jobs': 1}) + '\\n'); proto.flush()\n",
        encoding="utf-8",
    )
    return path


def _fake_cli_shim(path: Path) -> Path:
    path.write_text(
        "import json, sys\nfrom pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "saida = Path(argv[argv.index('--saida-dir') + 1])\n"
        "res_path = Path(argv[argv.index('--resultado') + 1])\n"
        "saida.mkdir(parents=True, exist_ok=True)\n"
        "(saida / 'modelo.glb').write_bytes(b'glTF' + b'\\x00' * 32)\n"
        "res_path.write_text(json.dumps({'ok': True, 'modelo': 'microsoft/TRELLIS.2-4B', 'faces': 12, 'argv': argv}))\n",
        encoding="utf-8",
    )
    return path


# ------------------------------------------------------------------ 1. trellis2_infer & trellis2_worker


def test_trellis2_infer_parser_multiview_back_flags() -> None:
    infer = _carregar_modulo("trellis2_infer_wave_b", _INFER_PATH)
    parser_fn = getattr(infer, "_parse_args", None)
    if callable(parser_fn):
        args_def = parser_fn(["--imagem", "f.png", "--saida-dir", "out", "--resultado", "r.json"])
        args_mv = parser_fn([
            "--imagem", "f.png", "--saida-dir", "out", "--resultado", "r.json",
            "--imagem-back", "b.png", "--front-axis", "y", "--blend-temperature", "1.5",
        ])
    else:
        p = infer._construir_parser()
        args_def = p.parse_args(["--imagem", "f.png", "--saida-dir", "out", "--resultado", "r.json"])
        args_mv = p.parse_args([
            "--imagem", "f.png", "--saida-dir", "out", "--resultado", "r.json",
            "--imagem-back", "b.png", "--front-axis", "y", "--blend-temperature", "1.5",
        ])

    assert args_def.imagem_back == ""
    assert args_def.front_axis == "z"
    assert args_def.blend_temperature == pytest.approx(2.0)

    assert args_mv.imagem_back == "b.png"
    assert args_mv.front_axis == "y"
    assert args_mv.blend_temperature == pytest.approx(1.5)


def test_trellis2_worker_req_para_args_multiview_back() -> None:
    worker = _carregar_modulo("trellis2_worker_wave_b", _WORKER_PATH)
    base_req = {"imagem": "f.png", "saida_dir": "out", "resultado": "r.json"}
    args_def = worker._req_para_args(base_req)
    assert args_def.imagem_back == ""
    assert args_def.front_axis == "z"
    assert args_def.blend_temperature == pytest.approx(2.0)

    mv_req = {**base_req, "imagem_back": "b.png", "front_axis": "-y", "blend_temperature": 1.25}
    args_mv = worker._req_para_args(mv_req)
    assert args_mv.imagem_back == "b.png"
    assert args_mv.front_axis == "-y"
    assert args_mv.blend_temperature == pytest.approx(1.25)


def test_executar_pipe_inferencia_single_vs_multiview_front_back() -> None:
    infer = _carregar_modulo("trellis2_infer_exec_wave_b", _INFER_PATH)
    exec_fn = getattr(infer, "_executar_pipe_inferencia", None)
    assert callable(exec_fn), "tools/trellis2_infer.py missing _executar_pipe_inferencia"

    class _FakePipe:
        def __init__(self) -> None:
            self.preprocess_calls: list[Any] = []
            self.run_calls: list[dict[str, Any]] = []
            self.mv_calls: list[dict[str, Any]] = []

        def preprocess_image(self, im: Any) -> tuple[str, Any]:
            self.preprocess_calls.append(im)
            return ("prep", im)

        def run(self, **kwargs: Any) -> list[str]:
            self.run_calls.append(kwargs)
            return ["mesh_single"]

        def run_multiview(self, **kwargs: Any) -> list[str]:
            self.mv_calls.append(kwargs)
            return ["mesh_mv"]

    args = SimpleNamespace(
        seed=7,
        pipeline_type="512",
        steps=12,
        ss_steps=12,
        shape_steps=20,
        tex_steps=22,
        shape_guidance=7.5,
        tex_guidance=3.0,
        max_tokens=49152,
        front_axis="z",
        blend_temperature=1.8,
    )
    img_front = Image.new("RGBA", (16, 16), (255, 0, 0, 255))
    img_back = Image.new("RGBA", (16, 16), (0, 0, 255, 255))

    pipe_single = _FakePipe()
    out_single = exec_fn(pipe_single, img_front, args, img_back=None)
    assert out_single == ["mesh_single"]
    assert len(pipe_single.run_calls) == 1 and pipe_single.run_calls[0]["image"] is img_front
    assert pipe_single.mv_calls == []

    pipe_mv = _FakePipe()
    out_mv = exec_fn(pipe_mv, img_front, args, img_back=img_back)
    assert out_mv == ["mesh_mv"]
    assert pipe_mv.preprocess_calls == [img_front, img_back]
    assert pipe_mv.run_calls == []
    assert len(pipe_mv.mv_calls) == 1
    mv_kw = pipe_mv.mv_calls[0]
    assert mv_kw["front"] == ("prep", img_front)
    assert mv_kw["back"] == ("prep", img_back)
    assert mv_kw["front_axis"] == "z"
    assert mv_kw["blend_temperature"] == pytest.approx(1.8)


def test_instalar_hooks_load_trim_calls_empty_cache_without_ref_cycle() -> None:
    worker = _carregar_modulo("trellis2_worker_trim_wave_b", _WORKER_PATH)
    optim = _carregar_modulo("trellis2_optim_trim_wave_b", _OPTIM_PATH)
    hook_fn = getattr(worker, "_instalar_hooks_load_trim", None) or getattr(optim, "_instalar_hooks_load_trim", None)
    assert callable(hook_fn), "Missing _instalar_hooks_load_trim helper"

    events: list[str] = []
    torch_mod = SimpleNamespace(
        cuda=SimpleNamespace(
            is_available=lambda: True,
            empty_cache=lambda: events.append("empty_cache"),
        )
    )

    class _DummyPipe:
        def load_image_cond_model(self):
            events.append("load_image_cond_model")
            return "icm"

        def load_sparse_structure_model(self):
            events.append("load_sparse_structure_model")
            return "ss"

        def load_shape_slat_flow_model_512(self):
            events.append("load_shape_slat_flow_model_512")
            return "shape"

        def load_tex_slat_flow_model_512(self):
            events.append("load_tex_slat_flow_model_512")
            return "tex"

    gc.collect()
    gc_was = gc.isenabled()
    gc.disable()
    try:
        pipe = _DummyPipe()
        wr_pipe = weakref.ref(pipe)
        hooks = hook_fn(pipe, torch_mod)
        assert events == []

        assert pipe.load_image_cond_model() == "icm"
        assert pipe.load_sparse_structure_model() == "ss"
        assert pipe.load_shape_slat_flow_model_512() == "shape"
        assert pipe.load_tex_slat_flow_model_512() == "tex"
        assert events == [
            "load_image_cond_model", "empty_cache",
            "load_sparse_structure_model", "empty_cache",
            "load_shape_slat_flow_model_512", "empty_cache",
            "load_tex_slat_flow_model_512", "empty_cache",
        ]

        if isinstance(hooks, dict) and callable(getattr(optim, "_restaurar_attr_capturado", None)):
            for nome, entry in list(hooks.items()):
                if isinstance(entry, tuple) and len(entry) == 2:
                    optim._restaurar_attr_capturado(pipe, nome, entry[0], entry[1])
        else:
            for fn_name in ("detach", "cleanup", "desinstalar"):
                fn = getattr(hooks, fn_name, None)
                if callable(fn):
                    fn()
                    break
        del hooks, pipe
        assert wr_pipe() is None, "_instalar_hooks_load_trim retained cyclic reference to pipe"
    finally:
        if gc_was:
            gc.enable()


# ------------------------------------------------------------------ 2. mesh_trellis multiview_back & imagem_back


def test_multiview_back_trellis2_and_cache_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert mesh_trellis.multiview_back_trellis2() == "auto"
    assert mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "off"}) == "off"
    assert mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "on"}) == "on"

    for raw, exp in (
        ("off", "off"), ("0", "off"), ("false", "off"), ("nao", "off"), ("OFF", "off"),
        ("on", "on"), ("1", "on"), ("true", "on"), ("sim", "on"), ("ON", "on"),
        ("auto", "auto"), ("AUTO", "auto"),
    ):
        monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raw)
        assert mesh_trellis.multiview_back_trellis2() == exp

    with pytest.raises(ValueError):
        mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "invalido"})

    monkeypatch.delenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raising=False)
    tag_unset = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "auto")
    tag_auto = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    tag_off = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "on")
    tag_on = mesh_trellis.cache_tag_trellis2()

    assert tag_auto == tag_unset
    assert tag_off != tag_auto
    assert tag_on != tag_off


def test_executar_i23d_trellis2_local_propagates_and_omits_imagem_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tinfo = _trellis2_fake(tmp_path / "t2")
    shim = _fake_cli_shim(tmp_path / "shim.py")
    wk = _fake_worker_captura(tmp_path / "wk.py")
    monkeypatch.setenv("FORGE3D_MODELO_MESH", "trellis2")
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR", str(tinfo["venv_py"].parents[2]))
    monkeypatch.setenv("FORGE3D_TRELLIS2_SCRIPT", str(shim))
    monkeypatch.setenv("FORGE3D_TRELLIS2_WORKER_SCRIPT", str(wk))
    monkeypatch.setattr(mesh_trellis, "dir_venv_trellis2", lambda: tinfo["venv_py"].parents[1])
    monkeypatch.setattr(mesh_trellis, "dir_repo_trellis2", lambda: tinfo["repo"])
    monkeypatch.setattr(mesh_trellis, "dir_models_trellis2", lambda: tinfo["models"])
    monkeypatch.setattr(mesh_diag, "_device", lambda: "cuda")

    front_png = _png_rgba(tmp_path / "front.png", (220, 60, 60, 255))
    back_png = _png_rgba(tmp_path / "back.png", (60, 120, 220, 255))
    item = {"id": "hero.mv.01", "tipo": "personagem_humanoide", "qualidade": "standard", "seed": 1}

    # Worker mode: imagem_back propagated when auto/on, omitted when None or off
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "1")
    res_wk_mv = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_mv", front_png, dict(os.environ), imagem_back=back_png
    )
    assert res_wk_mv["req"].get("imagem_back") and Path(res_wk_mv["req"]["imagem_back"]).is_file()

    res_wk_none = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_none", front_png, dict(os.environ), imagem_back=None
    )
    assert not res_wk_none["req"].get("imagem_back")

    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    res_wk_off = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_off", front_png, dict(os.environ), imagem_back=back_png
    )
    assert not res_wk_off["req"].get("imagem_back")

    # Single-shot CLI mode
    monkeypatch.delenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raising=False)
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "0")
    res_cli_mv = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_mv", front_png, dict(os.environ), imagem_back=back_png
    )
    assert "--imagem-back" in res_cli_mv["argv"]
    ib_cli = res_cli_mv["argv"][res_cli_mv["argv"].index("--imagem-back") + 1]
    assert Path(ib_cli).is_file()

    res_cli_none = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_none", front_png, dict(os.environ), imagem_back=None
    )
    assert "--imagem-back" not in res_cli_none["argv"]

    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    res_cli_off = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_off", front_png, dict(os.environ), imagem_back=back_png
    )
    assert "--imagem-back" not in res_cli_off["argv"]


# ------------------------------------------------------------------ 3. mesh & mesh_i23d auto humanoid vista_back


def test_mesh_resolver_entrada_auto_humanoid_vista_back_and_opt_outs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    front_png = _png_rgba(tmp_path / "hero_front.png")
    back_png = _png_rgba(tmp_path / "hero_back.png", (40, 80, 200, 255))
    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")

    calls: list[dict[str, Any]] = []

    def _spy_back(item, png_f, meta_c, destino, env):
        calls.append({"id": item["id"], "front": png_f, "meta": meta_c, "destino": destino})
        return {"vistas": {"front": str(png_f), "back": str(back_png)}}

    monkeypatch.setattr(concept_views_origem, "anexar_vista_back_trellis", _spy_back)
    prov = mesh.I23DProvider()

    # 1. Humanoid with frontal origem, vistas omitted, no 3/4 tag -> auto attaches vista_back
    it_auto = {"id": "hero.auto.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png)}
    img_out, meta_out = prov._resolver_entrada(it_auto, tmp_path / "d_auto", dict(os.environ))
    assert img_out == front_png
    assert len(calls) == 1
    assert isinstance(meta_out, dict) and (meta_out.get("vistas") or {}).get("back") == str(back_png)

    # 2. Explicit vistas=1 on humanoid -> opt-out (does NOT call anexar_vista_back_trellis)
    calls.clear()
    it_v1 = {"id": "hero.v1.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png), "vistas": 1}
    _, meta_v1 = prov._resolver_entrada(it_v1, tmp_path / "d_v1", dict(os.environ))
    assert calls == [] and meta_v1 is None

    # 3. 3/4 tag on humanoid -> does NOT call anexar_vista_back_trellis
    calls.clear()
    it_34 = {"id": "hero.34.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png), "tags": ["3/4"]}
    _, meta_34 = prov._resolver_entrada(it_34, tmp_path / "d_34", dict(os.environ))
    assert calls == [] and meta_34 is None

    # 4. Non-humanoid creature -> does NOT call anexar_vista_back_trellis
    calls.clear()
    it_cri = {"id": "cri.01", "tipo": "criatura", "rota": "i23d", "origem": str(front_png)}
    _, meta_cri = prov._resolver_entrada(it_cri, tmp_path / "d_cri", dict(os.environ))
    assert calls == [] and meta_cri is None


def test_mesh_i23d_step_preserves_humanoid_back_and_passes_imagem_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v_f = _png_rgba(tmp_path / "f.png")
    v_b = _png_rgba(tmp_path / "b.png", (40, 80, 200, 255))
    v_l = _png_rgba(tmp_path / "l.png", (60, 180, 80, 255))
    v_r = _png_rgba(tmp_path / "r.png", (180, 180, 60, 255))
    cmeta = {"vistas": {"front": str(v_f), "back": str(v_b), "left": str(v_l), "right": str(v_r)}}

    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")
    seen_kwargs: list[dict[str, Any]] = []

    def _fake_tr(_it, dest: Path, _im: Path, _env: dict[str, str], **kw: Any):
        seen_kwargs.append(kw)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "modelo.glb").write_bytes(_glb_bytes())
        return {"ok": True, "provedor": "trellis2_local"}

    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", _fake_tr)
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {  # noqa: E731
        "report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []
    }

    # A: Humanoid with vistas omitted and concept_meta.vistas.back -> preserves back & passes imagem_back
    d_hum = tmp_path / "out_hum_auto"
    mesh_i23d.executar_i23d_step(
        {"id": "h.auto.01", "tipo": "personagem_humanoide", "rota": "i23d"},
        d_hum, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_hum = json.loads((d_hum / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" in vo_hum and "left" not in vo_hum and "right" not in vo_hum
    assert seen_kwargs[-1].get("imagem_back") is not None
    assert Path(seen_kwargs[-1]["imagem_back"]).is_file()

    # B: Humanoid with explicit vistas=1 -> does NOT preserve back & does NOT pass imagem_back
    d_v1 = tmp_path / "out_hum_v1"
    mesh_i23d.executar_i23d_step(
        {"id": "h.v1.01", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 1},
        d_v1, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_v1 = json.loads((d_v1 / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" not in vo_v1
    assert seen_kwargs[-1].get("imagem_back") is None

    # C: Creature without explicit vistas_ortograficas.back -> does NOT preserve back & does NOT pass imagem_back
    d_cri = tmp_path / "out_cri"
    mesh_i23d.executar_i23d_step(
        {"id": "c.01", "tipo": "criatura", "rota": "i23d"},
        d_cri, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_cri = json.loads((d_cri / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" not in vo_cri
    assert seen_kwargs[-1].get("imagem_back") is None
