"""Testes unitarios dos conectores IA em nuvem (Gemini, Higgsfield), doctor e fallbacks HD."""

from __future__ import annotations

import ast
import base64
import io
import json
import urllib.error
from pathlib import Path

import pytest
from PIL import Image

from forge3d import doctor
from forge3d.errors import ForgeError
from forge3d.providers import LICENCAS, cloud_ai, concept

RAIZ = Path(__file__).resolve().parents[1]


def _png_bytes_rgba(cor: tuple[int, int, int, int] = (90, 140, 210, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), cor).save(buf, format="PNG")
    return buf.getvalue()


def test_cloud_ai_usa_apenas_stdlib_d26():
    """Garante zero dependencias externas de pip em cloud_*.py (D26)."""
    permitidos = {
        "__future__",
        "base64",
        "hashlib",
        "json",
        "math",
        "os",
        "pathlib",
        "re",
        "time",
        "typing",
        "urllib",
    }
    alvos = sorted((RAIZ / "src" / "forge3d" / "providers").glob("cloud_*.py"))
    assert alvos
    for arq in alvos:
        arvore = ast.parse(arq.read_text("utf-8"))
        for node in ast.walk(arvore):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mod = alias.name.split(".")[0]
                    assert mod in permitidos, f"import externo proibido em {arq.name}: {mod}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mod = node.module.split(".")[0]
                assert mod in permitidos, f"from-import externo proibido em {arq.name}: {mod}"


def test_licencas_comerciais_gemini_e_higgsfield_registradas():
    cloud_ai.registrar_licencas_cloud()
    assert "gemini" in LICENCAS
    assert LICENCAS["gemini"]["uso_comercial"] is True
    assert "gemini_embedding" in LICENCAS
    assert LICENCAS["gemini_embedding"]["uso_comercial"] is True
    assert "gemini_kitbash" in LICENCAS
    assert LICENCAS["gemini_kitbash"]["uso_comercial"] is True
    assert cloud_ai._LICENCAS_CLOUD["gemini_embedding"]["uso_comercial"] is True
    assert cloud_ai._LICENCAS_CLOUD["gemini_kitbash"]["uso_comercial"] is True
    assert "higgsfield" in LICENCAS
    assert LICENCAS["higgsfield"]["uso_comercial"] is True
    assert "trellis" in LICENCAS
    assert LICENCAS["trellis"]["uso_comercial"] is True
    assert "Microsoft TRELLIS" in LICENCAS["trellis"]["modelo"]


def test_gemini_connector_env_e_arquivo_key_mock_http(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    monkeypatch.setenv("FORGE3D_CONFIG", str(cfg_dir))
    monkeypatch.delenv("FORGE3D_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("FORGE3D_GEMINI_MODELO", raising=False)

    ok0, det0 = cloud_ai.gemini_disponivel()
    assert ok0 is False
    assert "FORGE3D_GEMINI_API_KEY" in det0

    segredo = "AIzaSy_SEGREDO_SUPER_CONFIDENCIAL_998877"
    (cfg_dir / "gemini.key").write_text(segredo + "\n", encoding="utf-8")
    ok1, det1 = cloud_ai.gemini_disponivel()
    assert ok1 is True
    assert "arquivo:gemini.key" in det1
    assert "gemini-nano-banana-2.1" in det1
    assert segredo not in det1

    png_raw = _png_bytes_rgba((200, 80, 40, 255))
    b64_png = base64.b64encode(png_raw).decode("ascii")
    capturado: dict = {}

    class _FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

    resposta_interactions = {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "image", "data": b64_png}],
            }
        ]
    }

    def fake_urlopen(req, timeout=120):
        capturado["url"] = req.full_url
        capturado["headers"] = {k.lower(): v for k, v in req.header_items()}
        capturado["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp(resposta_interactions)

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    destino = tmp_path / "out_gemini" / "concept.png"
    meta = cloud_ai.gerar_conceito_gemini(
        "armored paladin",
        "blurry, text",
        42,
        destino,
        largura=512,
        altura=512,
    )
    assert destino.is_file()
    assert destino.read_bytes() == png_raw
    assert capturado["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert capturado["headers"]["api-revision"] == "2026-05-20"
    assert capturado["headers"]["x-goog-api-key"] == segredo
    assert capturado["body"] == {
        "model": "gemini-nano-banana-2.1",
        "input": [{"type": "text", "text": "armored paladin. Avoid: blurry, text"}],
    }
    assert meta["ok"] is True
    assert meta["provider_conceito"] == "gemini"
    assert meta["modelo"] == "gemini/gemini-nano-banana-2.1"
    assert meta["licenca"]["uso_comercial"] is True
    assert segredo not in json.dumps(meta)


def test_gemini_concept_com_referencia_estilo_payload_e_proveniencia(monkeypatch, tmp_path):
    """D113: referencia_estilo vira parte de imagem no payload e hash no resultado."""
    import hashlib as _hl

    segredo = "AIza_TEST_KEY_REF_ESTILO_42"
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", segredo)
    monkeypatch.delenv("FORGE3D_GEMINI_MODELO", raising=False)

    png_ref = tmp_path / "style_sheet.png"
    png_ref.write_bytes(_png_bytes_rgba((10, 20, 30, 255)))
    png_saida = _png_bytes_rgba((200, 60, 40, 255))
    b64_saida = base64.b64encode(png_saida).decode("ascii")
    capturado: dict = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {"steps": [{"type": "model_output", "content": [{"type": "image", "data": b64_saida}]}]}
            ).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        capturado["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    destino = tmp_path / "out_ref" / "concept.png"
    meta = cloud_ai.gerar_conceito_gemini(
        "sword in the style sheet",
        "",
        7,
        destino,
        referencia_png=png_ref,
    )
    entrada = capturado["body"]["input"]
    assert entrada[0] == {"type": "text", "text": "sword in the style sheet"}
    assert entrada[1]["type"] == "image"
    assert entrada[1]["mime_type"] == "image/png"
    assert entrada[1]["data"] == base64.b64encode(png_ref.read_bytes()).decode("ascii")
    assert meta["referencia_estilo"] == str(png_ref)
    assert meta["referencia_estilo_sha256"] == _hl.sha256(png_ref.read_bytes()).hexdigest()
    assert segredo not in json.dumps(meta)


def test_gemini_referencia_estilo_inexistente_falha(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "AIza_TEST_KEY_REF_AUSENTE")
    with pytest.raises(ForgeError):
        cloud_ai.gerar_conceito_gemini(
            "x", "", 1, tmp_path / "c.png", referencia_png=tmp_path / "nao_existe.png"
        )


def test_gemini_modelos_novos_e_legado_imagen_predict(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "AIza_TEST_KEY_778899")
    png_raw = _png_bytes_rgba((50, 120, 210, 255))
    b64_png = base64.b64encode(png_raw).decode("ascii")
    chamadas: list[dict] = []

    class _FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        body = json.loads(req.data.decode("utf-8"))
        chamadas.append({"url": req.full_url, "body": body})
        if req.full_url.endswith(":predict"):
            return _FakeResp({"predictions": [{"bytesBase64Encoded": b64_png}]})
        if body.get("model") == "gemini-3-pro-image":
            return _FakeResp(
                {"steps": [{"type": "model_output", "content": [{"type": "image", "inline_data": {"data": b64_png}}]}]}
            )
        return _FakeResp(
            {"candidates": [{"content": {"parts": [{"inlineData": {"data": b64_png}}]}}]}
        )

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)

    monkeypatch.setenv("FORGE3D_GEMINI_MODELO", "gemini-3-pro-image")
    m1 = cloud_ai.gerar_conceito_gemini("golem", "", 10, tmp_path / "g1.png")
    assert m1["modelo"] == "gemini/gemini-3-pro-image"
    assert chamadas[-1]["url"].endswith("/v1beta/interactions")

    monkeypatch.setenv("FORGE3D_GEMINI_MODELO", "gemini-3.1-flash-lite-image")
    m2 = cloud_ai.gerar_conceito_gemini("knight", "", 11, tmp_path / "g2.png")
    assert m2["modelo"] == "gemini/gemini-3.1-flash-lite-image"
    assert chamadas[-1]["url"].endswith("/v1beta/interactions")

    monkeypatch.setenv("FORGE3D_GEMINI_MODELO", "imagen-3.0-generate-002")
    m3 = cloud_ai.gerar_conceito_gemini("wizard", "", 12, tmp_path / "g3.png")
    assert m3["modelo"] == "gemini/imagen-3.0-generate-002"
    assert chamadas[-1]["url"].endswith("/imagen-3.0-generate-002:predict")


def test_higgsfield_connector_e_concept_provider_auto(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "config_hf"
    cfg_dir.mkdir()
    monkeypatch.setenv("FORGE3D_CONFIG", str(cfg_dir))
    monkeypatch.delenv("FORGE3D_GEMINI_API_KEY", raising=False)
    segredo_hf = "hf_secret_key_never_expose_123456789"
    monkeypatch.setenv("FORGE3D_HIGGSFIELD_API_KEY", segredo_hf)
    monkeypatch.setenv("FORGE3D_HIGGSFIELD_API_URL", "https://custom.higgsfield.example/v1/gen")

    ok, det = cloud_ai.higgsfield_disponivel()
    assert ok is True
    assert segredo_hf not in det
    assert concept.resolver_provider_conceito({"prompt": "dragon"}) == "higgsfield"

    png_raw = _png_bytes_rgba((40, 180, 110, 255))
    b64_png = base64.b64encode(png_raw).decode("ascii")
    chamadas: list[str] = []

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps({"data": [{"b64_json": b64_png}]}).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        chamadas.append(req.full_url)
        return _FakeResp()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    prov = concept.ConceptProvider()
    pronto, razao = prov.preflight({"provider_conceito": "higgsfield"})
    assert pronto is True
    assert segredo_hf not in razao

    res = prov.gerar(
        {
            "id": "mob.dragon.01",
            "prompt": "emerald dragon",
            "seed": 77,
            "provider_conceito": "higgsfield",
        },
        tmp_path / "concept_hf",
    )
    assert res["png"].is_file()
    assert res["meta"]["provider_conceito"] == "higgsfield"
    assert res["meta"]["licenca"]["uso_comercial"] is True
    assert chamadas == ["https://custom.higgsfield.example/v1/gen"]
    assert segredo_hf not in json.dumps(res["meta"])


def test_doctor_conectores_ia_e_zero_vazamento_de_segredos(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "cfg_doc"
    cfg_dir.mkdir()
    monkeypatch.setenv("FORGE3D_CONFIG", str(cfg_dir))
    monkeypatch.delenv("FORGE3D_GEMINI_MODELO", raising=False)
    k_gem = "GEM_SUPER_SECRET_TOKEN_ABC123XYZ"
    k_hig = "HIG_SUPER_SECRET_TOKEN_DEF456UVW"
    k_rbx = "RBX_SUPER_SECRET_TOKEN_GHI789RST"
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", k_gem)
    monkeypatch.setenv("FORGE3D_HIGGSFIELD_API_KEY", k_hig)
    monkeypatch.setenv("FORGE3D_ROBLOX_API_KEY", k_rbx)

    rel = doctor.checar()
    assert "conectores_ia" in rel
    con = rel["conectores_ia"]
    for esperado in ("sd15", "triposr", "mpfb_cc0", "gemini", "higgsfield", "trellis", "roblox_open_cloud"):
        assert esperado in con
        assert isinstance(con[esperado]["ok"], bool)
        assert isinstance(con[esperado]["pronto"], bool)
        assert isinstance(con[esperado]["detalhe"], str)

    assert con["gemini"]["pronto"] is True
    assert "gemini-nano-banana-2.1" in con["gemini"]["detalhe"]
    assert con["higgsfield"]["pronto"] is True
    assert isinstance(con["trellis"]["pronto"], bool)
    assert "colab" not in con["trellis"]["detalhe"].lower()
    assert con["roblox_open_cloud"]["pronto"] is True

    serializado = json.dumps(rel)
    assert k_gem not in serializado
    assert k_hig not in serializado
    assert k_rbx not in serializado
    serial_low = serializado.lower()
    for proibido in ("fal" + ".run", "fal" + ".ai", "fal" + ".key", "forge3d_" + "fal_api_key"):
        assert proibido not in serial_low

    # Sanitizacao também em erros HTTP
    def fake_err(req, timeout=120):
        raise urllib.error.URLError(f"falha em ?key={k_gem} com Bearer {k_gem}")

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_err)
    with pytest.raises(ForgeError) as exc_info:
        cloud_ai.gerar_conceito_gemini("knight", "", 1, tmp_path / "x.png")
    assert k_gem not in str(exc_info.value)
    assert "REDACTED" in str(exc_info.value)
