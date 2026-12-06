"""Testes comportamentais independentes do conector Antigravity e hermeticidade (D25/D122)."""

from __future__ import annotations

import hashlib
import io
import json
import re
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from forge3d import doctor
from forge3d.errors import ForgeError
from forge3d.providers import cloud_ai, cloud_antigravity, concept_views_origem

_ENV_VARS_LIMPAS = (
    "FORGE3D_GEMINI_BACKEND", "FORGE3D_GEMINI_API_KEY", "FORGE3D_GEMINI_MODELO",
    "FORGE3D_GEMINI_QA_MODELO", "FORGE3D_GEMINI_KITBASH_MODEL", "FORGE3D_GEMINI_API_URL",
    "ANTIGRAVITY_LS_ADDRESS", "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_PROJECT_ID",
    "FORGE3D_ANTIGRAVITY_MODEL", "FORGE3D_ANTIGRAVITY_IMAGE_MODEL",
    "FORGE3D_ANTIGRAVITY_TIMEOUT_S", "FORGE3D_ANTIGRAVITY_KEEP_CONVERSATION",
    "FORGE3D_CONCEPT_PREFERIR_BACK_LOCAL", "FORGE3D_PROVIDER_CONCEITO",
)


def _png_bytes(size: tuple[int, int] = (32, 32), cor: tuple[int, int, int, int] = (40, 110, 190, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, cor).save(buf, format="PNG")
    return buf.getvalue()


def _assert_png_valida(caminho: Path, size: tuple[int, int] | None = None) -> None:
    assert caminho.is_file()
    with Image.open(caminho) as img:
        img.verify()
    with Image.open(caminho) as img:
        assert img.format == "PNG"
        if size is not None:
            assert img.size == size


class _FakeHttpResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHttpResp:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeConversationServer:
    """Stub deterministico de ``ConversationService`` para interceptar ``urlopen``."""

    def __init__(self, handler: Any, *, addr: str, csrf: str) -> None:
        self._handler, self._addr, self._csrf = handler, addr, csrf
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def metodos(self) -> list[str]:
        return [m for m, _, _ in self.calls]

    def __call__(self, req: Any, timeout: int = 30) -> _FakeHttpResp:
        url = str(req.full_url)
        prefixo = f"http://{self._addr}/product.v1.ConversationService/"
        assert url.startswith(prefixo), f"URL inesperada: {url}"
        metodo = url[len(prefixo) :]
        hdrs = {k.lower(): v for k, v in req.header_items()}
        assert hdrs.get("x-antigravity-csrf-token") == self._csrf
        assert hdrs.get("connect-protocol-version") == "1"
        payload = json.loads(req.data.decode("utf-8"))
        self.calls.append((metodo, payload, hdrs))
        return _FakeHttpResp(self._handler(metodo, payload, self.calls))


def _instalar_conv_mock(
    monkeypatch: pytest.MonkeyPatch, addr: str, csrf: str, *, conv_id: str, on_poll: Any, on_create: Any = None,
) -> _FakeConversationServer:
    def _handler(metodo: str, payload: dict[str, Any], calls: list[Any]) -> dict[str, Any]:
        if metodo == "CreateConversation":
            if on_create is not None:
                on_create(payload)
            return {"conversation": {"id": conv_id}}
        if metodo == "GetConversation":
            return on_poll(payload["conversationId"], calls)
        if metodo == "DeleteConversation":
            return {}
        raise AssertionError(f"Metodo inesperado: {metodo}")

    srv = _FakeConversationServer(_handler, addr=addr, csrf=csrf)
    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", srv)
    return srv


def _mock_recibo(
    monkeypatch: pytest.MonkeyPatch, addr: str, csrf: str, conv_id: str, recibo_fn: Any, texto: str,
    *, run_state: str = "RUN_STATE_RUNNING", pre_fn: Any = None, on_create: Any = None,
) -> _FakeConversationServer:
    def _poll(_cid: str, _c: list[Any]) -> dict[str, Any]:
        if pre_fn is not None:
            pre_fn()
        recibo_fn().write_text(texto, encoding="utf-8")
        return {"state": {"runState": run_state}}

    return _instalar_conv_mock(monkeypatch, addr, csrf, conv_id=conv_id, on_poll=_poll, on_create=on_create)


@pytest.fixture(autouse=True)
def _isolamento_hermetico(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Path]:
    cfg_dir, state_dir, home_dir = tmp_path / "cfg", tmp_path / "state", tmp_path / "home"
    for d in (cfg_dir, state_dir, home_dir):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FORGE3D_CONFIG", str(cfg_dir))
    monkeypatch.setenv("FORGE3D_HOME", str(state_dir))
    monkeypatch.setattr(Path, "home", lambda: home_dir)
    for var in _ENV_VARS_LIMPAS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cloud_antigravity.time, "sleep", lambda _s: None)
    return {"cfg": cfg_dir, "state": state_dir, "home": home_dir}


def _ativar_antigravity(
    monkeypatch: pytest.MonkeyPatch, *, addr: str = "127.0.0.1:41999",
    csrf: str = "csrf_secret_test_token", backend: str = "antigravity",
) -> tuple[str, str]:
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", addr)
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", csrf)
    if backend:
        monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", backend)
    return addr, csrf


def _escrever_transcript_subagente(home_dir: Path, conv_uuid: str, sub_uuid: str) -> None:
    tpath = home_dir / ".gemini" / "antigravity" / "brain" / conv_uuid / ".system_generated" / "logs" / "transcript.jsonl"
    tpath.parent.mkdir(parents=True, exist_ok=True)
    tpath.write_text(json.dumps({"role": "tool", "content": json.dumps({"conversationId": sub_uuid})}) + "\n", encoding="utf-8")


def test_backend_resolution_e_hermeticidade_d25_d122(
    monkeypatch: pytest.MonkeyPatch, _isolamento_hermetico: dict[str, Path]
) -> None:
    cfg_dir = _isolamento_hermetico["cfg"]
    home_cfg = _isolamento_hermetico["home"] / ".config" / "forge3d"
    home_cfg.mkdir(parents=True, exist_ok=True)
    (home_cfg / "gemini.backend").write_text("antigravity\n", encoding="utf-8")

    # Mesmo com env Antigravity e ~/.config falso, FORGE3D_CONFIG isola para ("api", "padrao").
    _ativar_antigravity(monkeypatch, backend="")
    assert cloud_ai.resolver_backend_gemini() == ("api", "padrao")
    assert cloud_ai.usar_antigravity_gemini() is False

    (cfg_dir / "gemini.backend").write_text("antigravity\n", encoding="utf-8")
    assert cloud_ai.resolver_backend_gemini() == ("antigravity", "arquivo:gemini.backend")
    assert cloud_ai.usar_antigravity_gemini() is True

    # Precedencia: FORGE3D_GEMINI_API_KEY supera arquivo gemini.backend; FORGE3D_GEMINI_BACKEND supera a chave.
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "AIzaSy_PRECEDENCIA_TESTE")
    assert cloud_ai.resolver_backend_gemini() == ("api", "env:FORGE3D_GEMINI_API_KEY")
    assert cloud_ai.usar_antigravity_gemini() is False

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "antigravity")
    assert cloud_ai.resolver_backend_gemini() == ("antigravity", "env:FORGE3D_GEMINI_BACKEND")
    assert cloud_ai.usar_antigravity_gemini() is True

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "auto")
    assert cloud_ai.resolver_backend_gemini() == ("auto", "env:FORGE3D_GEMINI_BACKEND")
    assert cloud_ai.usar_antigravity_gemini() is True

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "bogus")
    with pytest.raises(ForgeError):
        cloud_ai.resolver_backend_gemini()
    ok_inv, det_inv = cloud_ai.gemini_disponivel()
    assert ok_inv is False and "bogus" in det_inv

    monkeypatch.delenv("FORGE3D_GEMINI_BACKEND", raising=False)
    monkeypatch.delenv("FORGE3D_GEMINI_API_KEY", raising=False)
    (cfg_dir / "gemini.backend").write_text("bogus\n", encoding="utf-8")
    with pytest.raises(ForgeError):
        cloud_ai.resolver_backend_gemini()
    assert cloud_ai.gemini_disponivel()[0] is False


def test_disponibilidade_e_higiene_de_segredos(monkeypatch: pytest.MonkeyPatch) -> None:
    segredo_csrf, segredo_api = "CSRF_TOKEN_ULTRA_SECRETO_9911", "AIzaSy_API_KEY_SECRETA_2233"

    assert cloud_antigravity.antigravity_disponivel()[0] is False
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:42000")
    assert cloud_antigravity.antigravity_disponivel()[0] is False
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", segredo_csrf)
    ok_sem_addr, msg_sem_addr = cloud_antigravity.antigravity_disponivel()
    assert ok_sem_addr is False and segredo_csrf not in msg_sem_addr

    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:42000")
    ok_ag, msg_ag = cloud_antigravity.antigravity_disponivel()
    assert ok_ag is True and "127.0.0.1:42000" in msg_ag and segredo_csrf not in msg_ag

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "api")
    assert cloud_ai.gemini_disponivel()[0] is False
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", segredo_api)
    ok_api, det_api = cloud_ai.gemini_disponivel()
    assert ok_api is True and "env:FORGE3D_GEMINI_API_KEY" in det_api and segredo_api not in det_api

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "antigravity")
    ok_ag_gem, det_ag_gem = cloud_ai.gemini_disponivel()
    assert ok_ag_gem is True and "antigravity:conversation_service" in det_ag_gem and segredo_csrf not in det_ag_gem
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN")
    assert cloud_ai.gemini_disponivel()[0] is False

    monkeypatch.setenv("FORGE3D_GEMINI_BACKEND", "auto")
    ok_auto_fb, det_auto_fb = cloud_ai.gemini_disponivel()
    assert ok_auto_fb is True and "env:FORGE3D_GEMINI_API_KEY" in det_auto_fb

    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", segredo_csrf)
    ok_auto_ag, det_auto_ag = cloud_ai.gemini_disponivel()
    assert ok_auto_ag is True and "antigravity:conversation_service" in det_auto_ag and segredo_csrf not in det_auto_ag


def test_doctor_conectores_antigravity_e_redacao_csrf_em_erros(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch, csrf="CSRF_DOCTOR_SEGREDO_5544")
    rel = doctor.checar()
    ag = rel["conectores_ia"]["antigravity"]
    assert {"ok", "pronto", "status", "detalhe"}.issubset(ag)
    assert ag["ok"] is True and ag["pronto"] is True and ag["status"] == "pronto"
    assert isinstance(ag["detalhe"], str) and addr in ag["detalhe"]
    assert csrf not in json.dumps(rel)

    san = cloud_ai._sanitizar_texto_erro("falha header x-antigravity-csrf-token: TOKEN_VAZADO_XYZ", [])
    assert "TOKEN_VAZADO_XYZ" not in san and "x-antigravity-csrf-token: ***REDACTED***" in san

    def _err_url(req: Any, timeout: int = 30) -> Any:
        raise urllib.error.URLError(f"conexao falhou com x-antigravity-csrf-token: {csrf}")

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", _err_url)
    with pytest.raises(ForgeError) as exc_url:
        cloud_ai.gerar_conceito_gemini("shield", "", 1, tmp_path / "u.png")
    assert csrf not in str(exc_url.value) and "***REDACTED***" in str(exc_url.value)

    def _err_http(req: Any, timeout: int = 30) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 403, "Forbidden", None,  # type: ignore[arg-type]
            io.BytesIO(b"rejeitado x-antigravity-csrf-token: HDR_TOKEN_SECRETO_7788"),
        )

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", _err_http)
    with pytest.raises(ForgeError) as exc_http:
        cloud_ai.gerar_conceito_gemini("shield", "", 1, tmp_path / "h.png")
    assert "HDR_TOKEN_SECRETO_7788" not in str(exc_http.value) and "***REDACTED***" in str(exc_http.value)


def test_gerar_conceito_antigravity_idle_subagente_running_e_resgate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _isolamento_hermetico: dict[str, Path]
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    conv_uuid = "11111111-2222-3333-4444-555555555555"
    sub_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    destino, source_img = tmp_path / "out" / "heater_shield.png", tmp_path / "subagent_generated.png"
    recibo = destino.with_suffix(".png.antigravity.json")
    parent_polls = 0

    def _poll(cid: str, _calls: list[Any]) -> dict[str, Any]:
        nonlocal parent_polls
        if cid == sub_uuid:
            return {"state": {"runState": "RUN_STATE_RUNNING"}}
        parent_polls += 1
        if parent_polls == 1:
            return {"state": {"runState": "RUN_STATE_IDLE"}}
        source_img.write_bytes(_png_bytes((48, 48), (180, 90, 30, 255)))
        recibo.write_text(json.dumps({"ok": True, "saved_path": str(destino), "source_path": str(source_img)}), encoding="utf-8")
        return {"state": {"runState": "RUN_STATE_RUNNING"}}

    srv = _instalar_conv_mock(
        monkeypatch, addr, csrf, conv_id=conv_uuid, on_poll=_poll,
        on_create=lambda _p: _escrever_transcript_subagente(_isolamento_hermetico["home"], conv_uuid, sub_uuid),
    )
    meta = cloud_ai.gerar_conceito_gemini("medieval iron heater shield", "text, watermark", 42, destino, item_id="shield_01")
    assert parent_polls == 2
    assert any(m == "GetConversation" and p.get("conversationId") == sub_uuid for m, p, _ in srv.calls)
    assert any(m == "DeleteConversation" and p.get("conversationId") == conv_uuid for m, p, _ in srv.calls)
    assert not recibo.exists()
    _assert_png_valida(destino, (48, 48))
    assert meta["ok"] is True and meta["provider_conceito"] == "gemini"
    assert meta["backend"] == "antigravity" and meta["fonte_credencial"] == "antigravity:conversation_service"
    assert meta["seed"] == 42


def test_antigravity_idle_grace_reseta_com_subagente_e_aborta_sem_subagente(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _isolamento_hermetico: dict[str, Path]
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    conv_uuid = "22222222-3333-4444-5555-666666666666"
    sub_uuid = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    destino_ok = tmp_path / "ok.png"
    recibo_ok = destino_ok.with_suffix(".png.antigravity.json")
    polls = 0

    def _poll_grace(cid: str, _calls: list[Any]) -> dict[str, Any]:
        nonlocal polls
        if cid == sub_uuid:
            return {"state": {"runState": "RUN_STATE_RUNNING"}}
        polls += 1
        if polls <= 12:
            return {"state": {"runState": "RUN_STATE_IDLE"}}
        destino_ok.write_bytes(_png_bytes((32, 32)))
        recibo_ok.write_text(json.dumps({"ok": True, "saved_path": str(destino_ok), "source_path": str(destino_ok)}), encoding="utf-8")
        return {"state": {"runState": "RUN_STATE_RUNNING"}}

    _instalar_conv_mock(
        monkeypatch, addr, csrf, conv_id=conv_uuid, on_poll=_poll_grace,
        on_create=lambda _p: _escrever_transcript_subagente(_isolamento_hermetico["home"], conv_uuid, sub_uuid),
    )
    meta = cloud_ai.gerar_conceito_gemini("knight helm", "", 7, destino_ok)
    assert polls == 13 and meta["backend"] == "antigravity"
    _assert_png_valida(destino_ok, (32, 32))

    srv_fail = _instalar_conv_mock(monkeypatch, addr, csrf, conv_id=conv_uuid, on_poll=lambda _cid, _c: {"state": {"runState": "RUN_STATE_IDLE"}})
    with pytest.raises(ForgeError, match="ociosa"):
        cloud_ai.gerar_conceito_gemini("knight helm", "", 7, tmp_path / "idle_fail.png")
    assert "DeleteConversation" in srv_fail.metodos()


def test_gerar_conceito_antigravity_recibo_erro_imagem_corrupta_e_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    conv_uuid = "33333333-4444-5555-6666-777777777777"

    dest_err = tmp_path / "err503.png"
    recibo_err = dest_err.with_suffix(".png.antigravity.json")
    srv_err = _mock_recibo(monkeypatch, addr, csrf, conv_uuid, lambda: recibo_err, json.dumps({"ok": False, "error": "HTTP 503 capacity"}))
    with pytest.raises(ForgeError, match="HTTP 503 capacity"):
        cloud_ai.gerar_conceito_gemini("sword", "", 1, dest_err)
    assert "DeleteConversation" in srv_err.metodos() and not recibo_err.exists()

    dest_bad = tmp_path / "corrupto.png"
    recibo_bad = dest_bad.with_suffix(".png.antigravity.json")
    srv_bad = _mock_recibo(
        monkeypatch, addr, csrf, conv_uuid, lambda: recibo_bad,
        json.dumps({"ok": True, "saved_path": str(dest_bad), "source_path": str(dest_bad)}),
        pre_fn=lambda: dest_bad.write_bytes(b"NOT_AN_IMAGE..." * 20),
    )
    with pytest.raises(ForgeError, match="imagem Antigravity invalida"):
        cloud_ai.gerar_conceito_gemini("sword", "", 2, dest_bad)
    assert "DeleteConversation" in srv_bad.metodos() and not recibo_bad.exists()

    agora = [100.0]
    monkeypatch.setattr(cloud_antigravity.time, "monotonic", lambda: agora[0])
    monkeypatch.setattr(cloud_antigravity.time, "sleep", lambda _s: agora.__setitem__(0, agora[0] + 75.0))
    srv_to = _instalar_conv_mock(monkeypatch, addr, csrf, conv_id=conv_uuid, on_poll=lambda _cid, _c: {"state": {"runState": "RUN_STATE_RUNNING"}})
    with pytest.raises(ForgeError, match="timeout"):
        cloud_ai.gerar_conceito_gemini("sword", "", 3, tmp_path / "timeout.png")
    assert "DeleteConversation" in srv_to.metodos()


def test_gerar_conceito_antigravity_referencia_estilo_sha256_e_ausente(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    srv_guard = _instalar_conv_mock(monkeypatch, addr, csrf, conv_id="unused", on_poll=lambda _cid, _c: {})
    with pytest.raises(ForgeError, match="referencia de estilo inexistente"):
        cloud_ai.gerar_conceito_gemini("back view", "", 10, tmp_path / "missing.png", referencia_png=tmp_path / "nao_existe.png")
    assert srv_guard.calls == []

    ref_png, dest = tmp_path / "ref_front.png", tmp_path / "out_back.png"
    ref_bytes = _png_bytes((32, 32), (210, 40, 40, 255))
    ref_png.write_bytes(ref_bytes)
    recibo = dest.with_suffix(".png.antigravity.json")
    srv_ref = _mock_recibo(
        monkeypatch, addr, csrf, "44444444-5555-6666-7777-888888888888", lambda: recibo,
        json.dumps({"ok": True, "saved_path": str(dest), "source_path": str(dest)}),
        pre_fn=lambda: dest.write_bytes(_png_bytes((32, 32), (40, 40, 210, 255))),
    )
    meta = cloud_ai.gerar_conceito_gemini("orthographic back view", "", 11, dest, referencia_png=ref_png, dicas_composicao=True)
    create_prompt = next(p["prompt"][0]["text"] for m, p, _ in srv_ref.calls if m == "CreateConversation")
    assert str(ref_png) in create_prompt
    assert meta["referencia_estilo"] == str(ref_png)
    assert meta["referencia_estilo_sha256"] == hashlib.sha256(ref_bytes).hexdigest()
    _assert_png_valida(dest, (32, 32))


def test_avaliar_qualidade_visual_antigravity_e_recibo_malformado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    conv_uuid = "55555555-6666-7777-8888-999999999999"
    render_png = tmp_path / "turntable.png"
    render_png.write_bytes(_png_bytes((64, 64)))
    recibo = render_png.with_suffix(".png.qa.antigravity.json")

    srv_ok = _mock_recibo(monkeypatch, addr, csrf, conv_uuid, lambda: recibo, json.dumps({"ok": True, "resultado": {"aprovado": True, "nota": 9.2, "defeitos": []}}))
    qa = cloud_ai.avaliar_qualidade_visual_gemini(render_png, contexto="shield turnaround")
    assert qa["ok"] is True and qa["aprovado"] is True and qa["nota"] == 9.2 and qa["defeitos"] == []
    assert qa["backend"] == "antigravity" and "DeleteConversation" in srv_ok.metodos() and not recibo.exists()

    srv_bad = _mock_recibo(monkeypatch, addr, csrf, conv_uuid, lambda: recibo, json.dumps({"ok": True, "resultado": {"aprovado": False, "nota": "invalida"}}))
    with pytest.raises(ForgeError, match="interpretar QA Antigravity"):
        cloud_ai.avaliar_qualidade_visual_gemini(render_png)
    assert "DeleteConversation" in srv_bad.metodos() and not recibo.exists()

    srv_json = _mock_recibo(monkeypatch, addr, csrf, conv_uuid, lambda: recibo, "{json_quebrado", run_state="RUN_STATE_IDLE")
    with pytest.raises(ForgeError):
        cloud_ai.avaliar_qualidade_visual_gemini(render_png)
    assert "DeleteConversation" in srv_json.metodos() and not recibo.exists()


def test_planejar_kitbash_antigravity_sucesso_e_json_malformado(
    monkeypatch: pytest.MonkeyPatch, _isolamento_hermetico: dict[str, Path]
) -> None:
    addr, csrf = _ativar_antigravity(monkeypatch)
    conv_uuid = "66666666-7777-8888-9999-aaaaaaaaaaaa"
    state_dir = _isolamento_hermetico["state"]
    catalogo = [{"id": "kb.blade_01", "nome": "Iron Blade", "tipo": "mesh", "categoria": "weapon", "tags": ["metal"]}]
    recibo_capturado: list[Path] = []

    def _extrair_recibo(payload: dict[str, Any]) -> None:
        m = re.search(r"write '([^']+\.antigravity\.json)'", payload["prompt"][0]["text"])
        assert m is not None
        p = Path(m.group(1))
        assert p.is_relative_to(state_dir)
        recibo_capturado.append(p)

    srv_ok = _mock_recibo(
        monkeypatch, addr, csrf, conv_uuid, lambda: recibo_capturado[-1],
        json.dumps({"ok": True, "plano": {
            "pecas": [{"id": "kb.blade_01", "papel": "base", "snap_para": None, "escala": 1.0, "pbr_zona": "aco_forjado"}],
            "pbr_zonas": [{"nome": "aco_forjado", "preset": "steel", "cor_hex": "#778899"}],
            "estilo": "dark_medieval",
        }}),
        on_create=_extrair_recibo,
    )
    plano = cloud_ai.planejar_kitbash_gemini("medieval iron sword", catalogo)
    assert plano["ok"] is True and plano["modo"] == "antigravity_conversation" and plano["backend"] == "antigravity"
    assert plano["estilo"] == "dark_medieval" and plano["pecas"][0]["id"] == "kb.blade_01"
    assert plano["pbr_zonas"][0]["nome"] == "aco_forjado"
    assert "DeleteConversation" in srv_ok.metodos() and not recibo_capturado[-1].exists()

    srv_bad = _mock_recibo(
        monkeypatch, addr, csrf, conv_uuid, lambda: recibo_capturado[-1],
        json.dumps({"ok": True, "plano": {"estilo": "incompleto"}}), on_create=_extrair_recibo,
    )
    with pytest.raises(ForgeError, match="interpretar plano Kitbash"):
        cloud_ai.planejar_kitbash_gemini("medieval iron sword", catalogo)
    assert "DeleteConversation" in srv_bad.metodos() and not recibo_capturado[-1].exists()

    srv_raw = _mock_recibo(
        monkeypatch, addr, csrf, conv_uuid, lambda: recibo_capturado[-1],
        "{json_malformado", run_state="RUN_STATE_IDLE", on_create=_extrair_recibo,
    )
    with pytest.raises(ForgeError):
        cloud_ai.planejar_kitbash_gemini("medieval iron sword", catalogo)
    assert "DeleteConversation" in srv_raw.metodos() and not recibo_capturado[-1].exists()


def test_anexar_vista_back_trellis_preferir_back_local(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    origem_dir = tmp_path / "origem"
    origem_dir.mkdir()
    front_png, back_irmao = origem_dir / "concept.png", origem_dir / "concept_back.png"
    front_png.write_bytes(_png_bytes((32, 32), (200, 30, 30, 255)))
    back_irmao.write_bytes(_png_bytes((32, 32), (20, 60, 220, 255)))
    destino = tmp_path / "destino"
    chamadas_remotas: list[str] = []

    def _fake_remota(_item: dict, f_png: Path, dst: Path, _env: dict[str, str]) -> dict[str, Any]:
        chamadas_remotas.append(str(f_png))
        out_back = dst / "concept_back.png"
        out_back.parent.mkdir(parents=True, exist_ok=True)
        out_back.write_bytes(_png_bytes((32, 32), (30, 180, 40, 255)))
        return {"ok": True, "vistas": {"front": str(f_png), "back": str(out_back)}}

    monkeypatch.setattr(concept_views_origem, "gerar_vista_traseira_de_origem", _fake_remota)
    meta = concept_views_origem.anexar_vista_back_trellis({"id": "shield"}, front_png, {"ok": True}, destino, {"FORGE3D_CONCEPT_PREFERIR_BACK_LOCAL": "1"})
    dst_back = destino / "concept_back.png"
    assert chamadas_remotas == []
    assert meta["vista_back_textura_trellis"] is True and meta["vista_back_fallback_irmao"] is True
    assert meta["vistas"] == {"front": str(front_png), "back": str(dst_back)}
    _assert_png_valida(dst_back, (32, 32))
    with Image.open(dst_back) as img:
        assert img.getpixel((0, 0)) == (20, 60, 220, 255)

    back_irmao.unlink()
    _ativar_antigravity(monkeypatch)
    destino_rem = tmp_path / "destino_rem"
    meta_rem = concept_views_origem.anexar_vista_back_trellis({"id": "shield"}, front_png, {"ok": True}, destino_rem, {"FORGE3D_CONCEPT_PREFERIR_BACK_LOCAL": "1"})
    assert len(chamadas_remotas) == 1
    assert meta_rem["vistas"]["back"] == str(destino_rem / "concept_back.png")
