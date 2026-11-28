"""Upload de modelo via Open Cloud Assets API (free, API key).

O tipo ``Model`` aceita ``.glb`` e importa como package de MeshParts. A key nunca entra no repo:
o comando lê ``FORGE3D_ROBLOX_API_KEY``, ``FORGE3D_ROBLOX_API_KEY_FILE`` ou
``~/.config/forge3d/roblox.key``. ``--dry-run`` monta o request sem rede e sem key.
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .errors import erro_recurso, erro_upload
from .upload_glb import (
    _CHUNK_BIN,
    _CHUNK_JSON,
    _GLB_MAGIC,
    _SUFIXOS_PBR_CANAL,
    inferir_papel_textura_roblox,
    remover_imagens_embutidas_glb,
)
from .upload_ledger import (
    TIPOS_ANIMACAO,
    TIPOS_IMAGEM,
    TIPOS_MODEL,
    _extrair_entradas_ledger,
    _inferir_role_e_base,
    asset_ids_do_ledger,
    formatar_rbxassetid,
    resolver_ledger,
)

API_PADRAO = "https://apis.roblox.com"
TAMANHO_MAX = 20 * 1024 * 1024
CDN_WAIT_PADRAO_S = 20.0
_ESTADOS_APROVADOS = frozenset({"MODERATION_STATE_APPROVED", "Approved", "MODERATION_APPROVED"})
_ESTADOS_REJEITADOS = frozenset({"MODERATION_STATE_REJECTED", "Rejected", "MODERATION_REJECTED"})

__all__ = [
    "CDN_WAIT_PADRAO_S",
    "aguardar_aprovacao_asset",
    "asset_ids_do_ledger",
    "chave_api",
    "executar",
    "formatar_rbxassetid",
    "inferir_papel_textura_roblox",
    "remover_imagens_embutidas_glb",
    "resolver_ledger",
]

# Re-exports internos mantidos para compatibilidade com callers/testes legados.
_COMPAT_INTERNOS = (
    _CHUNK_BIN,
    _CHUNK_JSON,
    _GLB_MAGIC,
    _SUFIXOS_PBR_CANAL,
    _extrair_entradas_ledger,
    _inferir_role_e_base,
)


def _arquivo_chave() -> Path | None:
    caminho = os.environ.get("FORGE3D_ROBLOX_API_KEY_FILE")
    if caminho:
        return Path(caminho).expanduser()
    padrao = Path.home() / ".config" / "forge3d" / "roblox.key"
    return padrao if padrao.is_file() else None


def chave_api(exigir: bool = True) -> str | None:
    valor = (os.environ.get("FORGE3D_ROBLOX_API_KEY") or "").strip()
    if valor:
        return valor
    caminho = _arquivo_chave()
    if caminho is not None:
        if not caminho.is_file():
            raise erro_upload(f"arquivo da key nao existe: {caminho}")
        if os.name == "posix" and (caminho.stat().st_mode & 0o077) != 0:
            raise erro_upload(
                f"permissao insegura em {caminho} (use chmod 600)", arquivo=str(caminho)
            )
        valor = caminho.read_text(encoding="utf-8").strip()
        if valor:
            return valor
    if exigir:
        raise erro_upload(
            "defina FORGE3D_ROBLOX_API_KEY, FORGE3D_ROBLOX_API_KEY_FILE "
            "ou ~/.config/forge3d/roblox.key"
        )
    return None


def _criador(creator_id: str | None, creator_type: str | None) -> dict:
    creator_id = creator_id or os.environ.get("FORGE3D_ROBLOX_CREATOR_ID")
    creator_type = creator_type or os.environ.get("FORGE3D_ROBLOX_CREATOR_TYPE") or "user"
    if not creator_id:
        raise erro_upload("defina FORGE3D_ROBLOX_CREATOR_ID ou --creator-id")
    creator_type = str(creator_type).lower()
    if creator_type not in ("user", "group"):
        raise erro_upload("creator-type precisa ser user ou group")
    chave = "userId" if creator_type == "user" else "groupId"
    return {chave: str(creator_id)}


def _multipart(
    request_json: str,
    arquivo: Path,
    content_type: str,
    *,
    conteudo_bytes: bytes | None = None,
) -> tuple[str, bytes]:
    boundary = "----forge3d" + uuid.uuid4().hex
    payload = arquivo.read_bytes() if conteudo_bytes is None else conteudo_bytes
    partes = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"request\"\r\n\r\n".encode(),
        request_json.encode("utf-8"),
        b"\r\n",
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"fileContent\"; "
            f"filename=\"{arquivo.name}\"\r\nContent-Type: {content_type}\r\n\r\n"
        ).encode(),
        payload,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    return boundary, b"".join(partes)


def _http(
    url: str,
    key: str,
    dados: bytes | None = None,
    content_type: str | None = None,
    *,
    tentativas: int = 3,
) -> dict:
    tentativas = max(1, int(tentativas))
    for tentativa in range(tentativas):
        req = urllib.request.Request(
            url, data=dados, method="POST" if dados is not None else "GET"
        )
        req.add_header("x-api-key", key)
        if content_type:
            req.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(req, timeout=90) as resposta:
                return json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            corpo = exc.read().decode("utf-8", "replace")[:600]
            if exc.code in (429, 500, 502, 503, 504) and tentativa + 1 < tentativas:
                espera = float(2**tentativa)
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                if retry_after:
                    try:
                        espera = min(10.0, max(0.1, float(retry_after)))
                    except ValueError:
                        espera = float(2**tentativa)
                time.sleep(espera)
                continue
            if exc.code == 429:
                raise erro_recurso(f"Open Cloud rate limit (HTTP 429): {corpo}") from exc
            raise erro_upload(f"Open Cloud HTTP {exc.code}: {corpo}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            if tentativa + 1 < tentativas:
                time.sleep(float(2**tentativa))
                continue
            raise erro_upload(f"falha de rede no Open Cloud: {exc.reason}") from exc
    raise erro_upload("Open Cloud: tentativas esgotadas")


def _resolver_cdn_wait_s(cdn_wait_s: float | None) -> float:
    if cdn_wait_s is not None:
        try:
            eff = float(cdn_wait_s)
        except (TypeError, ValueError) as exc:
            raise erro_upload(f"cdn-wait invalido: {cdn_wait_s!r}") from exc
    else:
        raw_env = (os.environ.get("FORGE3D_UPLOAD_CDN_WAIT_S") or "").strip()
        if raw_env:
            try:
                eff = float(raw_env)
            except ValueError as exc:
                raise erro_upload(
                    f"FORGE3D_UPLOAD_CDN_WAIT_S invalido: {raw_env!r}"
                ) from exc
        else:
            eff = CDN_WAIT_PADRAO_S
    if not math.isfinite(eff) or eff < 0:
        raise erro_upload(f"cdn-wait precisa ser >= 0 (recebido: {eff})")
    return eff


def aguardar_aprovacao_asset(
    base: str,
    asset_id: str,
    key: str,
    *,
    intervalo: float = 2.0,
    max_espera: float = 300.0,
    cdn_wait_s: float = CDN_WAIT_PADRAO_S,
    estado_inicial: str | None = None,
) -> dict[str, Any]:
    """Aguarda moderacao Approved no Open Cloud e propagacao CDN antes de retornar."""
    if intervalo <= 0 or max_espera <= 0:
        raise erro_upload("intervalo e max-espera precisam ser > 0")
    if not math.isfinite(cdn_wait_s) or cdn_wait_s < 0:
        raise erro_upload(f"cdn-wait precisa ser >= 0 (recebido: {cdn_wait_s})")

    mod_state = estado_inicial
    if mod_state in _ESTADOS_REJEITADOS:
        raise erro_upload(f"asset {asset_id} rejeitado pela moderacao Roblox ({mod_state})")

    polled = False
    polls = 0
    base_norm = base.rstrip("/")
    asset_url = f"{base_norm}/assets/v1/assets/{urllib.parse.quote(str(asset_id), safe='')}"
    if mod_state not in _ESTADOS_APROVADOS:
        polled = True
        inicio = time.time()
        while True:
            polls += 1
            info = _http(asset_url, key)
            mod_state = (info.get("moderationResult") or {}).get("moderationState")
            if mod_state in _ESTADOS_REJEITADOS:
                raise erro_upload(
                    f"asset {asset_id} rejeitado pela moderacao Roblox ({mod_state})"
                )
            if mod_state in _ESTADOS_APROVADOS:
                break
            if time.time() - inicio > max_espera:
                raise erro_upload(
                    f"moderacao do asset {asset_id} nao aprovou em {max_espera:.0f}s "
                    f"(ultimo estado: {mod_state})"
                )
            time.sleep(intervalo)

    if cdn_wait_s > 0:
        time.sleep(float(cdn_wait_s))

    return {
        "moderation": mod_state,
        "polled": polled,
        "polls": polls,
        "cdn_wait_s": float(cdn_wait_s),
    }


def executar(
    arquivo: str | Path,
    *,
    asset_type: str = "Model",
    nome: str | None = None,
    descricao: str | None = None,
    creator_id: str | None = None,
    creator_type: str | None = None,
    api_url: str | None = None,
    key: str | None = None,
    dry_run: bool = False,
    intervalo: float = 2.0,
    max_espera: float = 300.0,
    strip_embedded_textures: bool = False,
    wait_approved: bool = True,
    cdn_wait_s: float | None = None,
) -> dict:
    caminho = Path(arquivo).expanduser()
    if not caminho.is_file():
        raise erro_upload(f"GLB nao encontrado: {caminho}")
    if caminho.stat().st_size > TAMANHO_MAX:
        raise erro_upload(f"arquivo maior que 20 MB: {caminho.stat().st_size} B")
    if asset_type == "Model":
        content_type = TIPOS_MODEL.get(caminho.suffix.lower())
        if content_type is None:
            raise erro_upload(f"formato nao suportado para Model: {caminho.suffix}")
    elif asset_type in ("Image", "Decal"):
        content_type = TIPOS_IMAGEM.get(caminho.suffix.lower())
        if content_type is None:
            raise erro_upload(f"formato nao suportado para {asset_type}: {caminho.suffix}")
    elif asset_type == "Animation":
        content_type = TIPOS_ANIMACAO.get(caminho.suffix.lower())
        if content_type is None:
            raise erro_upload(f"formato nao suportado para Animation: {caminho.suffix}")
    else:
        raise erro_upload(f"asset_type nao suportado: {asset_type}")
    if intervalo <= 0 or max_espera <= 0:
        raise erro_upload("intervalo e max-espera precisam ser > 0")
    eff_cdn = _resolver_cdn_wait_s(cdn_wait_s)

    payload_bytes: bytes | None = None
    strip_info: dict[str, Any] | None = None
    if strip_embedded_textures and asset_type == "Model" and caminho.suffix.lower() == ".glb":
        try:
            payload_bytes, strip_info = remover_imagens_embutidas_glb(caminho.read_bytes())
        except ValueError as exc:
            raise erro_upload(f"falha ao remover texturas embutidas do GLB: {exc}") from exc

    bytes_envio = len(payload_bytes) if payload_bytes is not None else caminho.stat().st_size
    creator = _criador(creator_id, creator_type)
    nome = nome or caminho.stem
    padrao = {
        "Model": "Modelo gerado pelo Forge3D (R15/blocky).",
        "Image": "Textura gerado pelo Forge3D.",
        "Decal": "Textura gerada pelo Forge3D.",
        "Animation": "Animacao gerada pelo Forge3D (clipe base).",
    }
    descricao = descricao or padrao.get(asset_type, "Asset gerado pelo Forge3D.")
    request = {
        "assetType": asset_type,
        "displayName": nome,
        "description": descricao,
        "creationContext": {"creator": creator},
    }
    request_json = json.dumps(request, separators=(",", ":"))
    base = (api_url or os.environ.get("FORGE3D_ROBLOX_API_URL") or API_PADRAO).rstrip("/")
    partes_url = urllib.parse.urlsplit(base)
    if partes_url.scheme != "https" and not (
        partes_url.scheme == "http" and partes_url.hostname in ("127.0.0.1", "localhost", "::1")
    ):
        raise erro_upload(f"URL Open Cloud exige https:// (recebido: {base})")
    url = f"{base}/assets/v1/assets"
    if dry_run:
        res_dry: dict[str, Any] = {
            "ok": True,
            "dry_run": True,
            "url": url,
            "arquivo": str(caminho),
            "bytes": bytes_envio,
            "content_type": content_type,
            "asset_type": asset_type,
            "creator": creator,
            "nome": nome,
            "request": request,
            "key_presente": bool(chave_api(exigir=False)),
            "wait_approved": bool(wait_approved),
            "cdn_wait_s": eff_cdn,
        }
        if strip_info is not None:
            res_dry["strip_embedded_textures"] = strip_info
        return res_dry

    key = key or chave_api()
    assert key is not None
    boundary, corpo = _multipart(
        request_json,
        caminho,
        content_type,
        conteudo_bytes=payload_bytes,
    )
    resposta = _http(url, key, corpo, f"multipart/form-data; boundary={boundary}")
    operacao = str(resposta.get("path") or "")
    if not operacao.startswith("operations/"):
        raise erro_upload(f"resposta sem operation: {resposta}")
    op_id = operacao.split("/", 1)[1]
    inicio = time.time()
    while True:
        op = _http(f"{base}/assets/v1/operations/{op_id}", key)
        if op.get("done"):
            break
        if time.time() - inicio > max_espera:
            raise erro_upload(f"upload nao terminou em {max_espera:.0f}s (operation {op_id})")
        time.sleep(intervalo)

    if op.get("error"):
        raise erro_upload(f"upload falhou: {op['error']}")
    asset = op.get("response") or {}
    mod_state = (asset.get("moderationResult") or {}).get("moderationState")
    if mod_state in _ESTADOS_REJEITADOS:
        raise erro_upload(f"asset rejeitado pela moderacao Roblox ({mod_state})")
    asset_id = asset.get("assetId")
    if not asset_id:
        raise erro_upload(f"operation sem assetId: {op}")
    res_ok: dict[str, Any] = {
        "ok": True,
        "dry_run": False,
        "asset_id": str(asset_id),
        "operation": op_id,
        "moderation": mod_state,
        "bytes": bytes_envio,
        "asset_type": asset_type,
        "nome": nome,
        "creator": creator,
        "url": url,
    }
    if wait_approved:
        info_mod = aguardar_aprovacao_asset(
            base,
            str(asset_id),
            key,
            intervalo=intervalo,
            max_espera=max_espera,
            cdn_wait_s=eff_cdn,
            estado_inicial=mod_state,
        )
        res_ok["moderation"] = info_mod["moderation"]
        res_ok["wait_approved"] = True
        res_ok["cdn_wait_s"] = eff_cdn
        res_ok["moderation_polls"] = info_mod["polls"]
    else:
        res_ok["wait_approved"] = False
        res_ok["cdn_wait_s"] = 0.0
    if strip_info is not None:
        res_ok["strip_embedded_textures"] = strip_info
    return res_ok
