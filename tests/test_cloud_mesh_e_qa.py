"""Cloud mesh e qa. """

from __future__ import annotations

import base64
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from forge3d.errors import ForgeError
from forge3d.providers import cloud_ai, concept, mesh
from tests.test_cloud_connectors import (
    RAIZ,
    _png_bytes_rgba,
)


def test_i23d_oom_fallback_320_para_256_e_taubin_smooth():
    import importlib.util

    spec_i23d = importlib.util.spec_from_file_location(
        "i23d_infer_test_hd", RAIZ / "tools" / "i23d_infer.py"
    )
    assert spec_i23d and spec_i23d.loader
    mod = importlib.util.module_from_spec(spec_i23d)
    spec_i23d.loader.exec_module(mod)

    res_tentadas: list[int] = []

    class _FakeMesh:
        def __init__(self):
            self.vertices = [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
                [1.0, 1.0, 1.2],
            ]
            self.faces = [
                [0, 1, 2],
                [0, 1, 3],
                [0, 2, 3],
                [1, 2, 4],
                [1, 3, 4],
                [2, 3, 4],
            ]

    class _FakeModel:
        def extract_mesh(self, codigos, has_vertex_color, resolution=256):
            res_tentadas.append(int(resolution))
            if int(resolution) > 256:
                raise RuntimeError("CUDA out of memory")
            return [_FakeMesh()]

    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: True, empty_cache=lambda: None)
    )
    malha, res_final, oom_fb = mod._extrair_malha_com_fallback_oom(
        _FakeModel(), ["cod"], 320, torch_mod=fake_torch
    )
    assert res_tentadas == [320, 256]
    assert res_final == 256
    assert oom_fb is True

    v_antes = [list(v) for v in malha.vertices]
    info_taubin = mod._suavizar_malha_taubin(malha, iteracoes=3)
    assert info_taubin["aplicado"] is True
    assert [list(v) for v in malha.vertices] != v_antes


def test_mpfb2_auto_template_humanoide_e_delight_escamas_coloridas(monkeypatch, tmp_path):
    import importlib.util

    from PIL import ImageDraw

    zip_falso = tmp_path / "makehuman_system_assets_cc0.zip"
    zip_falso.write_bytes(b"PK\x03\x04")
    mpfb_dir = tmp_path / "mpfb"
    mpfb_dir.mkdir()
    (mpfb_dir / "__init__.py").write_text("# mpfb\n", encoding="utf-8")

    monkeypatch.setenv("FORGE3D_MPFB_ASSETS_ZIP", str(zip_falso))
    monkeypatch.setenv("FORGE3D_MPFB_DIR", str(mpfb_dir))
    monkeypatch.delenv("FORGE3D_HUMANOIDE_TEMPLATE", raising=False)

    ok_mpfb, _ = mesh.mpfb2_cc0_disponivel()
    assert ok_mpfb is True
    assert mesh._usar_template_humanoide({"tipo": "personagem_humanoide"}) is True
    assert (
        mesh._usar_template_humanoide(
            {"tipo": "personagem_humanoide", "template_humanoide": False}
        )
        is False
    )

    spec_dl = importlib.util.spec_from_file_location("delight_soft", RAIZ / "tools" / "delight.py")
    assert spec_dl and spec_dl.loader
    dl = importlib.util.module_from_spec(spec_dl)
    spec_dl.loader.exec_module(dl)

    # Escamas verdes/ambar nao metalicas nao devem ser esmagadas como metal (metallic == 0)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((8, 8, 56, 56), fill=(180, 145, 45, 255))  # ocre/ambar fosco (V=180, S=191 -> V<165 se 150)
    d.rectangle((12, 12, 52, 52), fill=(145, 118, 42, 255))
    m_map, r_map = dl.estimar_mapas_pbr(img)
    assert m_map.getpixel((32, 32)) == 0
    assert 120 <= r_map.getpixel((32, 32)) <= 215


def test_avaliar_qualidade_visual_gemini_mock(monkeypatch, tmp_path):
    segredo = "AIza_QA_SECRET_11223344"
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", segredo)
    png_path = tmp_path / "turntable.png"
    png_path.write_bytes(_png_bytes_rgba((180, 150, 120, 255)))
    capturado: dict = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            qa_json = json.dumps(
                {"aprovado": False, "nota": 4.2, "defeitos": ["black forehead band"]}
            )
            return json.dumps(
                {
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "text", "text": f"```json\n{qa_json}\n```"}],
                        }
                    ]
                }
            ).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        capturado["url"] = req.full_url
        capturado["headers"] = {k.lower(): v for k, v in req.header_items()}
        capturado["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    res = cloud_ai.avaliar_qualidade_visual_gemini(png_path, contexto="hero paladin")
    assert res["ok"] is True
    assert res["aprovado"] is False
    assert res["nota"] == 4.2
    assert res["defeitos"] == ["black forehead band"]
    assert res["modelo"] == "gemini-4-hydrogen"
    assert capturado["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert capturado["headers"]["api-revision"] == "2026-05-20"
    assert capturado["body"]["model"] == "gemini-4-hydrogen"
    assert capturado["body"]["input"][1]["type"] == "image"

    def fake_err(req, timeout=120):
        raise urllib.error.URLError(f"erro ?key={segredo}")

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_err)
    with pytest.raises(ForgeError) as exc_info:
        cloud_ai.avaliar_qualidade_visual_gemini(png_path)
    assert segredo not in str(exc_info.value)
    assert "REDACTED" in str(exc_info.value)


def test_trellis_connector_mock(monkeypatch, tmp_path):
    from forge3d import locks
    from forge3d.providers import mesh_trellis

    vazio = tmp_path / "sem_trellis2"
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR", str(vazio))
    monkeypatch.delenv("FORGE3D_TRELLIS2_SCRIPT", raising=False)
    monkeypatch.delenv("FORGE3D_I23D_DEVICE", raising=False)
    monkeypatch.delenv("FORGE3D_I23D_TRELLIS_MODEL", raising=False)
    ok0, det0 = cloud_ai.trellis_disponivel()
    assert ok0 is False
    assert "inativo" in det0.lower()
    assert "colab" not in det0.lower() and "endpoint" not in det0.lower()

    t2_root = tmp_path / "trellis2"
    (t2_root / "venv" / "bin").mkdir(parents=True)
    (t2_root / "venv" / "bin" / "python").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (t2_root / "repo" / "trellis2_gguf").mkdir(parents=True)
    script = tmp_path / "trellis2_infer.py"
    script.write_text("# stub\n", encoding="utf-8")
    m = t2_root / "models"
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
        p.write_text("x", encoding="utf-8")
    (m / "facebook" / "dinov3-vitl16-pretrain-lvd1689m").mkdir(parents=True)

    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR", str(t2_root))
    monkeypatch.setenv("FORGE3D_TRELLIS2_SCRIPT", str(script))
    monkeypatch.setattr(mesh_trellis, "diagnostico_trellis2", lambda: {"ok": True, "torch": "2.9.1+cu128", "cuda": True})
    monkeypatch.setattr(locks, "vram_livre_mb", lambda: 5600)

    ok1, det1 = cloud_ai.trellis_disponivel()
    assert ok1 is True, det1
    assert "local" in det1.lower() and "TRELLIS.2" in det1
    for proibido in ("fal" + ".run", "fal" + ".ai", "fal" + ".key", "forge3d_" + "fal_api_key", "colab"):
        assert proibido not in det1.lower()

    assert not hasattr(cloud_ai, "gerar_malha_trellis")
    assert not hasattr(cloud_ai, "URL_TRELLIS_PADRAO")
    assert not hasattr(cloud_ai, "_ler_chave_fal")


def test_ler_arquivo_chave_falha_explicita_em_oserror_e_gemini_disponivel_reporta(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "cfg_perm"
    cfg_dir.mkdir()
    monkeypatch.setenv("FORGE3D_CONFIG", str(cfg_dir))
    monkeypatch.delenv("FORGE3D_GEMINI_API_KEY", raising=False)
    chave_path = cfg_dir / "gemini.key"
    chave_path.write_text("segredo\n", encoding="utf-8")

    def _boom_read_text(self, *args, **kwargs):
        raise PermissionError("sem permissao de leitura")

    monkeypatch.setattr(Path, "read_text", _boom_read_text)
    with pytest.raises(PermissionError):
        cloud_ai._ler_arquivo_chave("gemini.key")
    ok, det = cloud_ai.gemini_disponivel()
    assert ok is False
    assert "erro ao ler chave Gemini" in det


def test_concept_4_vistas_sem_referencia_usa_front_como_ancora_com_sha_nulo(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "gem_4v_noref_secret")
    monkeypatch.delenv("FORGE3D_GEMINI_MODELO", raising=False)
    chamadas: list[dict] = []
    b64_out = base64.b64encode(_png_bytes_rgba((180, 120, 90, 255))).decode("ascii")

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {"steps": [{"type": "model_output", "content": [{"type": "image", "data": b64_out}]}]}
            ).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        chamadas.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    out_dir = tmp_path / "c4v_noref"
    res = concept.ConceptProvider().gerar(
        {
            "id": "prop.shield.01",
            "tipo": "prop_equipavel",
            "prompt": "ornate dwarven shield",
            "provider_conceito": "gemini",
            "vistas": 4,
            "seed": 50,
        },
        out_dir,
    )
    assert len(chamadas) == 4
    assert not any(p.get("type") == "image" for p in chamadas[0]["input"])
    assert all(any(p.get("type") == "image" for p in c["input"]) for c in chamadas[1:])
    assert res["meta"]["referencia_estilo"] is None
    assert res["meta"]["referencia_estilo_sha256"] is None
    assert (out_dir / "concept.json").is_file()
    cjson = json.loads((out_dir / "concept.json").read_text(encoding="utf-8"))
    assert cjson["prompt_final"]
    assert set(cjson["vistas"]) == {"front", "back", "left", "right"}
    for p_str in cjson["vistas"].values():
        assert Path(p_str).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
