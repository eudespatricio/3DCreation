"""Conector Antigravity local (ConversationService + image-generator) — stdlib pura (D26, D142)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
from pathlib import Path
from typing import Any

from .. import paths
from ..errors import ForgeError, erro_provider_run

ENV_ANTIGRAVITY_MODEL = "FORGE3D_ANTIGRAVITY_MODEL"
ENV_ANTIGRAVITY_IMAGE_MODEL = "FORGE3D_ANTIGRAVITY_IMAGE_MODEL"
ENV_ANTIGRAVITY_TIMEOUT_S = "FORGE3D_ANTIGRAVITY_TIMEOUT_S"
ENV_ANTIGRAVITY_KEEP_CONV = "FORGE3D_ANTIGRAVITY_KEEP_CONVERSATION"
FONTE_CREDENCIAL_ANTIGRAVITY = "antigravity:conversation_service"

_PADRAO_UUID_SUBAGENTE = re.compile(r'"conversationId"\s*:\s*"([0-9a-f-]{36})"')
_PNG_MAGIC, _JPEG_MAGIC = b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"

__all__ = [
    "ENV_ANTIGRAVITY_IMAGE_MODEL", "ENV_ANTIGRAVITY_KEEP_CONV", "ENV_ANTIGRAVITY_MODEL",
    "ENV_ANTIGRAVITY_TIMEOUT_S", "FONTE_CREDENCIAL_ANTIGRAVITY", "_executar_conversa_efemera",
    "_extrair_subagentes_transcript", "_ler_config_antigravity", "_ler_recibo_json",
    "_post_conversation_service", "_validar_bytes_imagem", "antigravity_disponivel",
    "avaliar_qualidade_visual_antigravity", "gerar_conceito_antigravity",
    "modelo_antigravity_escolhido", "modelo_imagem_antigravity_escolhido",
    "planejar_kitbash_antigravity",
]


def modelo_antigravity_escolhido() -> str:
    return os.environ.get(ENV_ANTIGRAVITY_MODEL, "flash").strip() or "flash"


def modelo_imagem_antigravity_escolhido() -> str:
    return os.environ.get(ENV_ANTIGRAVITY_IMAGE_MODEL, "pro").strip() or "pro"


def _resolver_timeout_s(padrao: int) -> int:
    bruto = os.environ.get(ENV_ANTIGRAVITY_TIMEOUT_S, "").strip()
    if not bruto:
        return int(padrao)
    try:
        return max(10, int(bruto))
    except ValueError:
        return int(padrao)


def _ler_config_antigravity() -> tuple[str, str, str]:
    return (
        os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip(),
        os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip(),
        os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip(),
    )


def antigravity_disponivel() -> tuple[bool, str]:
    addr, csrf, _proj = _ler_config_antigravity()
    if not addr or not csrf:
        return False, "indisponivel (ANTIGRAVITY_LS_ADDRESS/ANTIGRAVITY_CSRF_TOKEN ausentes; abra o Antigravity)"
    return True, f"pronto (ls={addr}, modelo={modelo_antigravity_escolhido()})"


def _validar_bytes_imagem(dados: bytes) -> tuple[bool, str]:
    if not dados:
        return False, "arquivo de imagem vazio"
    if dados.startswith(_PNG_MAGIC):
        if len(dados) < 24 or dados[12:16] != b"IHDR":
            return False, "PNG sem cabecalho IHDR valido"
        w, h = int.from_bytes(dados[16:20], "big"), int.from_bytes(dados[20:24], "big")
        if w < 16 or h < 16:
            return False, f"dimensoes PNG invalidas ({w}x{h})"
        return True, f"PNG {w}x{h}"
    if dados.startswith(_JPEG_MAGIC):
        return (True, "JPEG") if len(dados) >= 64 else (False, "JPEG truncado (< 64 bytes)")
    if len(dados) >= 32 and dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return True, "WEBP"
    return False, f"assinatura binaria invalida (nao e PNG/JPEG/WEBP; magic={dados[:8]!r})"


def _post_conversation_service(
    metodo: str, payload: dict[str, Any], *, timeout_s: int, item_id: Any = None,
) -> dict[str, Any]:
    from . import cloud_ai

    addr, csrf, _proj = _ler_config_antigravity()
    if not addr or not csrf:
        raise erro_provider_run(
            "conector Antigravity indisponivel (ANTIGRAVITY_LS_ADDRESS/ANTIGRAVITY_CSRF_TOKEN ausentes)",
            id=item_id, modelo="gemini",
        )
    hdrs = {"Content-Type": "application/json", "Connect-Protocol-Version": "1", "x-antigravity-csrf-token": csrf}
    return cloud_ai._post_json_seguro(
        f"http://{addr}/product.v1.ConversationService/{metodo}", payload, hdrs,
        timeout_s=int(timeout_s), segredos=[csrf], provedor="Antigravity",
        modelo=modelo_antigravity_escolhido(), item_id=item_id,
    )


def _extrair_subagentes_transcript(conv_id: str) -> list[str]:
    tpath = Path.home() / ".gemini" / "antigravity" / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    if not tpath.is_file():
        return []
    try:
        linhas = tpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    sub_ids: list[str] = []
    vistos: set[str] = set()
    for ln in linhas:
        try:
            obj = json.loads(ln)
            conteudo = str(obj.get("content", "")) if isinstance(obj, dict) else ln
        except ValueError:
            conteudo = ln
        for sid in _PADRAO_UUID_SUBAGENTE.findall(conteudo):
            if sid not in vistos and sid != conv_id:
                vistos.add(sid)
                sub_ids.append(sid)
    return sub_ids


def _ler_recibo_json(recibo_json: Path) -> dict[str, Any] | None:
    if not recibo_json.is_file():
        return None
    try:
        dados = json.loads(recibo_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _resgatar_imagem_antes_delete(recibo: dict[str, Any], destino_png: Path) -> None:
    if recibo.get("ok") is not True or destino_png.is_file():
        return
    for chave in ("saved_path", "source_path"):
        cand = str(recibo.get(chave) or "").strip()
        if cand and (p := Path(cand).expanduser()).is_file():
            dados = p.read_bytes()
            if _validar_bytes_imagem(dados)[0]:
                destino_png.parent.mkdir(parents=True, exist_ok=True)
                destino_png.write_bytes(dados)
                return


def _subagente_ativo(conv_id: str, timeout_req: int, csrf: str, item_id: Any) -> bool:
    from . import cloud_ai

    for sid in _extrair_subagentes_transcript(conv_id):
        try:
            sc = _post_conversation_service("GetConversation", {"conversationId": sid}, timeout_s=timeout_req, item_id=item_id)
            if (sc.get("state") or {}).get("runState") == "RUN_STATE_RUNNING":
                return True
        except (ForgeError, urllib.error.URLError, OSError, ValueError) as exc:
            _ = cloud_ai._sanitizar_texto_erro(str(exc), [csrf])
    return False


def _executar_conversa_efemera(
    prompt: str, *, titulo: str, recibo_json: Path, timeout_s: int,
    poll_s: float = 2.0, idle_grace_polls: int = 10, resgatar_arquivo: Path | None = None,
    item_id: Any = None, modelo_diag: str = "gemini",
) -> tuple[str, dict[str, Any]]:
    from . import cloud_ai

    _addr, csrf, proj = _ler_config_antigravity()
    recibo_json.parent.mkdir(parents=True, exist_ok=True)
    if recibo_json.exists():
        recibo_json.unlink()

    body: dict[str, Any] = {
        "title": titulo, "model": modelo_antigravity_escolhido(),
        "tags": ["forge3d-bridge"], "prompt": [{"text": prompt}],
    }
    if proj:
        body["projectId"] = proj

    timeout_req = min(30, max(10, int(timeout_s)))
    criada = _post_conversation_service("CreateConversation", body, timeout_s=timeout_req, item_id=item_id)
    conv = criada.get("conversation", criada)
    conv_id = str(conv.get("id") or "").strip() if isinstance(conv, dict) else ""
    if not conv_id:
        raise erro_provider_run("CreateConversation Antigravity nao retornou conversation.id", id=item_id, modelo=modelo_diag)

    cleanup_ok = True
    try:
        deadline = time.monotonic() + float(max(5, int(timeout_s)))
        idle_ticks = 0
        while True:
            status = _post_conversation_service("GetConversation", {"conversationId": conv_id}, timeout_s=timeout_req, item_id=item_id)
            run_state = str((status.get("state") or {}).get("runState") or "UNKNOWN")
            recibo = _ler_recibo_json(recibo_json)
            if recibo is not None:
                if resgatar_arquivo is not None:
                    _resgatar_imagem_antes_delete(recibo, resgatar_arquivo)
                if recibo.get("ok") is False or resgatar_arquivo is None or resgatar_arquivo.is_file() or run_state == "RUN_STATE_IDLE":
                    return conv_id, recibo

            if run_state == "RUN_STATE_CANCELLING":
                raise erro_provider_run(f"conversa Antigravity {conv_id} cancelada antes do recibo", id=item_id, modelo=modelo_diag)
            if run_state == "RUN_STATE_IDLE":
                idle_ticks = 0 if _subagente_ativo(conv_id, timeout_req, csrf, item_id) else (idle_ticks + 1)
                if idle_ticks >= max(1, int(idle_grace_polls)):
                    raise erro_provider_run(
                        f"conversa Antigravity {conv_id} ficou ociosa sem escrever recibo JSON ({recibo_json.name})",
                        id=item_id, modelo=modelo_diag,
                    )
            else:
                idle_ticks = 0

            restante = deadline - time.monotonic()
            if restante <= 0:
                raise erro_provider_run(f"timeout de {timeout_s}s aguardando recibo Antigravity ({conv_id})", id=item_id, modelo=modelo_diag)
            if poll_s > 0:
                time.sleep(min(float(poll_s), restante))
    finally:
        if os.environ.get(ENV_ANTIGRAVITY_KEEP_CONV, "").strip() != "1":
            try:
                _post_conversation_service("DeleteConversation", {"conversationId": conv_id}, timeout_s=15, item_id=item_id)
            except (ForgeError, urllib.error.URLError, OSError, ValueError) as exc:
                cleanup_ok = False
                _ = cloud_ai._sanitizar_texto_erro(str(exc), [csrf])
        if not cleanup_ok:
            cleanup_ok = False


def _exigir_recibo_ok(recibo: dict[str, Any], csrf: str, contexto: str, modelo_diag: str, item_id: Any = None) -> None:
    from . import cloud_ai

    if recibo.get("ok") is False:
        msg = cloud_ai._sanitizar_texto_erro(str(recibo.get("error") or f"{contexto} falhou"), [csrf])
        raise erro_provider_run(f"falha no conector Antigravity ({contexto}): {msg}", id=item_id, modelo=modelo_diag)


def _prompt_conceito_antigravity(
    texto_prompt: str, destino_png: Path, recibo_json: Path, *,
    largura: int, altura: int, img_model: str, referencia_png: Path | None,
) -> str:
    ar = "square 1:1" if int(largura) == int(altura) else f"aspect ratio {int(largura)}:{int(altura)}"
    linhas_ref = (
        f"2. Read '{referencia_png}' with read_file to inspect exact character design, proportions, clothing and colors, "
        "AND reference that exact path in image-generator's Prompt.\n"
        if referencia_png is not None else ""
    )
    sub_prompt = f"{f'Reference image: {referencia_png}. ' if referencia_png is not None else ''}{texto_prompt}. ({ar} studio composition)."
    return (
        "TASK: Generate ONE game asset image and write the file plus JSON receipt.\nSTRICT RULES:\n"
        "1. Do NOT edit or inspect repository source files.\n"
        + linhas_ref
        + f"3. Call invoke_subagent with TypeName='image-generator', Role='Forge3D Concept Image', Model={json.dumps(img_model)}, Prompt={json.dumps(sub_prompt, ensure_ascii=False)}.\n"
        "4. End your turn to wait for image-generator to reply with the saved file path.\n"
        "5. After image-generator replies, NEVER use write_file outside your own artifact directory; use run_command (python/cp):\n"
        f"   - On SUCCESS: copy generated image bytes verbatim to '{destino_png}' (mkdir parents), then write '{recibo_json}' with JSON "
        f'{{"ok": true, "saved_path": "{destino_png}", "source_path": "<returned path>"}}.\n'
        f"   - On FAILURE / ERROR: do NOT retry capacity/quota errors; immediately write '{recibo_json}' with JSON "
        '{"ok": false, "error": "<exact error message>"}.\n'
        "6. Reply concisely confirming the receipt path."
    )


def gerar_conceito_antigravity(
    prompt: str, negativo: str, seed: int, destino_png: Path, *,
    largura: int = 512, altura: int = 512, timeout_s: int = 180,
    item_id: Any = None, referencia_png: Path | None = None, dicas_composicao: bool = False,
) -> dict[str, Any]:
    from . import LICENCAS, cloud_ai

    cloud_ai.registrar_licencas_cloud()
    _addr, csrf, _proj = _ler_config_antigravity()
    if not _addr or not csrf:
        raise erro_provider_run(
            "conector Antigravity indisponivel (ANTIGRAVITY_LS_ADDRESS/ANTIGRAVITY_CSRF_TOKEN ausentes)",
            id=item_id, modelo="gemini",
        )
    ref_sha: str | None = None
    if referencia_png is not None:
        if not referencia_png.is_file():
            raise erro_provider_run(f"referencia de estilo inexistente: {referencia_png}", id=item_id, modelo="gemini")
        ref_sha = hashlib.sha256(referencia_png.read_bytes()).hexdigest()

    texto_entrada = prompt if not negativo else f"{prompt}. Avoid: {negativo}"
    if dicas_composicao and referencia_png is not None:
        texto_entrada += ". use the attached reference image ONLY for character design/colors, render ONLY the single requested angle"

    img_model = modelo_imagem_antigravity_escolhido()
    recibo_json = destino_png.with_suffix(destino_png.suffix + ".antigravity.json")
    prompt_bridge = _prompt_conceito_antigravity(
        texto_entrada, destino_png, recibo_json, largura=largura, altura=altura,
        img_model=img_model, referencia_png=referencia_png,
    )
    t0 = time.monotonic()
    try:
        _conv_id, recibo = _executar_conversa_efemera(
            prompt_bridge, titulo=f"forge3d concept {item_id or 'item'}", recibo_json=recibo_json,
            timeout_s=_resolver_timeout_s(timeout_s), resgatar_arquivo=destino_png,
            item_id=item_id, modelo_diag="gemini",
        )
        _exigir_recibo_ok(recibo, csrf, f"image-{img_model}", "gemini", item_id=item_id)
        cands = [destino_png] + [
            Path(str(recibo[k]).strip()).expanduser()
            for k in ("saved_path", "source_path") if str(recibo.get(k) or "").strip()
        ]
        img_bytes = next((c.read_bytes() for c in cands if c.is_file()), None)
        if img_bytes is None:
            raise erro_provider_run(f"conector Antigravity concluiu sem gravar imagem em {destino_png}", id=item_id, modelo="gemini")
        ok_img, razao_img = _validar_bytes_imagem(img_bytes)
        if not ok_img:
            raise erro_provider_run(f"imagem Antigravity invalida ({razao_img})", id=item_id, modelo="gemini")
        destino_png.parent.mkdir(parents=True, exist_ok=True)
        destino_png.write_bytes(img_bytes)
    finally:
        if recibo_json.exists():
            recibo_json.unlink()

    return {
        "ok": True, "provider_conceito": "gemini", "backend": "antigravity",
        "modelo": f"gemini/antigravity-image-{img_model}", "revisao": hashlib.sha256(img_bytes).hexdigest()[:12],
        "seed": int(seed), "largura": int(largura), "altura": int(altura),
        "fonte_credencial": FONTE_CREDENCIAL_ANTIGRAVITY, "tempo_s": round(time.monotonic() - t0, 3),
        "licenca": dict(LICENCAS["gemini"]),
        "referencia_estilo": str(referencia_png) if referencia_png is not None else None,
        "referencia_estilo_sha256": ref_sha,
    }


def _rodar_tarefa_json_antigravity(
    prompt_txt: str, *, titulo: str, recibo_json: Path, timeout_s: int,
    chaves_internas: tuple[str, ...], rotulo_err: str, modelo_diag: str, parse_fn: Any,
) -> dict[str, Any]:
    from . import cloud_ai

    _addr, csrf, _proj = _ler_config_antigravity()
    modelo_conv = modelo_antigravity_escolhido()
    try:
        _conv_id, recibo = _executar_conversa_efemera(
            prompt_txt, titulo=titulo, recibo_json=recibo_json,
            timeout_s=_resolver_timeout_s(timeout_s), modelo_diag=modelo_diag,
        )
        _exigir_recibo_ok(recibo, csrf, f"{rotulo_err} {modelo_conv}", modelo_diag)
        interno = next((recibo[c] for c in chaves_internas if isinstance(recibo.get(c), dict)), recibo)
        return parse_fn(json.dumps(interno, ensure_ascii=False))
    except ValueError as exc:
        msg_limpa = cloud_ai._sanitizar_texto_erro(str(exc), [csrf])
        raise erro_provider_run(f"falha ao interpretar {rotulo_err} Antigravity ({modelo_conv}): {msg_limpa}", modelo=modelo_diag) from None
    finally:
        if recibo_json.exists():
            recibo_json.unlink()


def avaliar_qualidade_visual_antigravity(caminho_png: Path, contexto: str = "", *, timeout_s: int = 120) -> dict[str, Any]:
    from .cloud_gemini_media import _parsear_rubrica_qa

    caminho = Path(caminho_png)
    if not caminho.is_file():
        raise erro_provider_run(f"imagem para QA visual ausente: {caminho}", modelo="gemini")
    modelo_conv = modelo_antigravity_escolhido()
    recibo_json = caminho.with_suffix(caminho.suffix + ".qa.antigravity.json")
    ctx_linha = f"\nContext: {contexto.strip()}" if contexto.strip() else ""
    prompt_qa = (
        "TASK: Inspect the image file using read_file and write a visual QA JSON receipt via run_command (NEVER write_file).\n"
        f"1. Read '{caminho}' with read_file.\n"
        "2. Check strictly for: (1) forehead/face smears or dark painted bands, (2) left-right limb/leg asymmetry, "
        f"(3) silhouette clipping or missing parts, (4) material/PBR consistency.{ctx_linha}\n"
        f"3. Use run_command (python) to write '{recibo_json}' containing ONLY valid JSON: "
        '{"ok": true, "resultado": {"aprovado": boolean, "nota": number, "defeitos": string[]}}.'
    )
    avaliacao = _rodar_tarefa_json_antigravity(
        prompt_qa, titulo=f"forge3d qa {caminho.name}", recibo_json=recibo_json, timeout_s=timeout_s,
        chaves_internas=("resultado",), rotulo_err="QA", modelo_diag="gemini", parse_fn=_parsear_rubrica_qa,
    )
    return {
        "ok": True, "aprovado": avaliacao["aprovado"], "nota": avaliacao["nota"],
        "defeitos": avaliacao["defeitos"], "modelo": f"antigravity/{modelo_conv}", "backend": "antigravity",
    }


def planejar_kitbash_antigravity(prompt: str, pecas_catalogo: list[dict[str, Any]], *, timeout: int = 120) -> dict[str, Any]:
    from . import cloud_ai
    from .cloud_gemini_kitbash import _parsear_plano_kitbash_json

    cloud_ai.registrar_licencas_cloud()
    modelo_conv = modelo_antigravity_escolhido()
    dir_tmp = paths.raiz_estado() / "runs" / "antigravity_kitbash"
    dir_tmp.mkdir(parents=True, exist_ok=True)
    recibo_json = dir_tmp / f"kitbash_{hashlib.sha256(f'{prompt}:{time.monotonic_ns()}'.encode()).hexdigest()[:12]}.antigravity.json"
    resumo = [
        {"id": str(p.get("asset_id") or p.get("id") or ""), "nome": str(p.get("nome") or ""),
         "tipo": str(p.get("tipo") or "mesh"), "categoria": str(p.get("categoria") or "prop"), "tags": list(p.get("tags") or [])}
        for p in (pecas_catalogo or []) if isinstance(p, dict)
    ]
    prompt_kb = (
        "TASK: Plan a 3D kitbash assembly and write ONLY JSON to disk via run_command (NEVER write_file).\n"
        f"User prompt: {prompt}\nCatalog: {json.dumps(resumo, ensure_ascii=False)}\n"
        f"Use run_command (python) to write '{recibo_json}' with JSON:\n"
        '{"ok": true, "plano": {"pecas": [{"id": string, "papel": string, "snap_para": string|null, "escala": number, "pbr_zona": string}], '
        '"pbr_zonas": [{"nome": string, "preset": string, "cor_hex": string}], "estilo": string}}'
    )
    plano = _rodar_tarefa_json_antigravity(
        prompt_kb, titulo="forge3d kitbash planner", recibo_json=recibo_json, timeout_s=timeout,
        chaves_internas=("plano", "resultado"), rotulo_err="plano Kitbash", modelo_diag="gemini_kitbash",
        parse_fn=lambda s: _parsear_plano_kitbash_json(s, prompt, pecas_catalogo),
    )
    return {
        "ok": True, "modo": "antigravity_conversation", "backend": "antigravity", "modelo": f"antigravity/{modelo_conv}",
        "prompt": prompt, "estilo": plano["estilo"], "pecas": plano["pecas"], "pbr_zonas": plano["pbr_zonas"],
        "licenca": dict(cloud_ai.LICENCAS_CLOUD["gemini_kitbash"]),
    }
