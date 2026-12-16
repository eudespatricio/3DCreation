"""Vault licencas."""

from __future__ import annotations

import hashlib
import math
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from . import paths
from .errors import erro_licenca, erro_path, erro_recurso


LICENCAS_PERMITIDAS: tuple[str, ...] = (
    "CC0-1.0",
    "CC0",
    "Public Domain",
    "MIT",
)

_MAPA_LICENCAS_CANONICAS: dict[str, str] = {
    "cc0-1.0": "CC0-1.0",
    "cc0 1.0": "CC0-1.0",
    "cc0": "CC0",
    "public domain": "Public Domain",
    "public_domain": "Public Domain",
    "pd": "Public Domain",
    "mit": "MIT",
    "mit license": "MIT",
}

ORIGENS_PERMITIDAS: tuple[str, ...] = (
    "polyhaven",
    "ambientcg",
    "kenney",
    "quaternius",
    "mpfb2_cc0",
    "forge3d_procedural_cc0",
    "local_cc0",
)

PADROES_LICENCA_BLOQUEADOS: tuple[str, ...] = (
    "by-nc",
    "cc-by-nc",
    "noncommercial",
    "non-commercial",
    "gpl",
    "agpl",
    "lgpl",
    "by-sa",
    "cc-by-sa",
    "unknown",
    "proprietary",
    "all rights reserved",
    "hunyuan",
)

_RE_TOKEN_NC = re.compile(r"(?:^|[^a-z0-9])nc(?:$|[^a-z0-9])", re.IGNORECASE)
_RE_MNT_WINDOWS = re.compile(r"^/mnt/[a-zA-Z](?:/|$)")

_SINONIMOS_KITBASH: dict[str, tuple[str, ...]] = {
    "espada": ("sword", "blade", "lamina", "weapon", "arma", "hilt", "guard", "pommel"),
    "sword": ("espada", "blade", "lamina", "weapon", "arma", "hilt", "guard", "pommel"),
    "lamina": ("blade", "sword", "espada", "edge", "steel", "aco"),
    "blade": ("lamina", "sword", "espada", "edge", "steel", "aco"),
    "cabo": ("grip", "handle", "hilt", "punho", "leather", "couro"),
    "punho": ("grip", "handle", "hilt", "cabo", "leather", "couro"),
    "grip": ("cabo", "punho", "handle", "hilt", "leather", "couro"),
    "handle": ("cabo", "punho", "grip", "hilt"),
    "guarda": ("guard", "crossguard", "hilt", "bronze", "steel"),
    "guard": ("guarda", "crossguard", "hilt"),
    "crossguard": ("guarda", "guard", "hilt"),
    "pomo": ("pommel", "counterweight", "hilt", "stone", "gem"),
    "pommel": ("pomo", "hilt", "stone", "gem"),
    "escudo": ("shield", "buckler", "boss", "defesa", "armor"),
    "shield": ("escudo", "buckler", "boss", "armor"),
    "machado": ("axe", "hatchet", "blade", "weapon", "arma"),
    "axe": ("machado", "hatchet", "blade", "weapon", "arma"),
    "armadura": ("armor", "plate", "pauldron", "chestplate", "steel", "aco"),
    "armor": ("armadura", "plate", "pauldron", "chestplate", "steel", "aco"),
    "ombreira": ("pauldron", "shoulder", "armor", "armadura"),
    "pauldron": ("ombreira", "shoulder", "armor", "armadura"),
    "aco": ("steel", "metal", "iron", "forged", "forjado"),
    "steel": ("aco", "metal", "iron", "forged", "forjado"),
    "couro": ("leather", "saddle", "strap", "grip", "cabo"),
    "leather": ("couro", "saddle", "strap", "grip", "cabo"),
    "bronze": ("gold", "ouro", "brass", "filigree", "ornate", "metal"),
    "ouro": ("gold", "bronze", "filigree", "ornate"),
    "gold": ("ouro", "bronze", "filigree", "ornate"),
    "tecido": ("linen", "cloth", "tunic", "fabric", "linho"),
    "linen": ("tecido", "cloth", "tunic", "fabric", "linho"),
    "madeira": ("wood", "timber", "oak", "staff", "handle"),
    "wood": ("madeira", "timber", "oak", "staff", "handle"),
    "pedra": ("stone", "rock", "granite", "moss", "musgo"),
    "stone": ("pedra", "rock", "granite", "moss", "musgo"),
}


def _agora_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _validar_caminho_ext4(caminho: Path, contexto: str = "vault") -> Path:
    resolvido = caminho.expanduser().resolve()
    if _RE_MNT_WINDOWS.match(str(resolvido)):
        raise erro_path(
            f"{contexto} deve residir em filesystem ext4 nativo (I12), nunca em {resolvido}",
            caminho=str(resolvido),
        )
    return resolvido


def dir_vault(vault_dir: Path | str | None = None) -> Path:
    """Resolve o diretorio do Vault CC0 (padrao: ``paths.raiz_estado() / 'vault'``)."""
    if vault_dir is not None and str(vault_dir).strip():
        alvo = Path(vault_dir)
    else:
        env_dir = os.environ.get("FORGE3D_VAULT_DIR", "").strip()
        alvo = Path(env_dir) if env_dir else (paths.raiz_estado() / "vault")
    return _validar_caminho_ext4(alvo, contexto="vault_dir")


def sha256_arquivo(caminho: Path | str) -> str:
    """Calcula ``sha256:<hex>`` de um arquivo em disco."""
    arq = Path(caminho)
    if not arq.is_file():
        raise erro_recurso(f"arquivo ausente para calculo de SHA256: {arq}", caminho=str(arq))
    h = hashlib.sha256()
    with arq.open("rb") as fh:
        while True:
            bloco = fh.read(65536)
            if not bloco:
                break
            h.update(bloco)
    return f"sha256:{h.hexdigest()}"


def validar_licenca_cc0(licenca: str, origem: str = "", modelo: str = "") -> dict[str, Any]:
    """Valida se a licenca, origem e modelo atendem ao gate comercial estrito (I7, D18).

    Apenas ``CC0-1.0``, ``CC0``, ``Public Domain`` e ``MIT`` de origens comerciais limpas
    sao aceitos. Qualquer mencao a ``NC``, ``BY-NC``, ``GPL``, ``unknown`` ou ``hunyuan`` dispara
    ``erro_licenca`` (``FORGE-E-LICENCA``). ``pixal3d`` deixou o bloqueio em 18/11/2026
    (D112: a LICENSE oficial do repo e MIT pura, verificada no GitHub).
    """
    lic_raw = (licenca or "").strip()
    orig_raw = (origem or "").strip()
    mod_raw = (modelo or "").strip()

    combinado_lower = f"{lic_raw} {orig_raw} {mod_raw}".lower()
    for proibido in PADROES_LICENCA_BLOQUEADOS:
        if proibido in combinado_lower:
            raise erro_licenca(
                f"ativo bloqueado pela politica comercial (I7/D18): padrao proibido '{proibido}' "
                f"detectado (licenca={lic_raw!r}, origem={orig_raw!r}, modelo={mod_raw!r})",
                licenca=lic_raw,
                origem=orig_raw,
                modelo=mod_raw,
            )

    if _RE_TOKEN_NC.search(lic_raw) or _RE_TOKEN_NC.search(orig_raw) or _RE_TOKEN_NC.search(mod_raw):
        raise erro_licenca(
            f"ativo bloqueado pela politica comercial (I7/D18): restricao Non-Commercial (NC) "
            f"detectada (licenca={lic_raw!r}, origem={orig_raw!r}, modelo={mod_raw!r})",
            licenca=lic_raw,
            origem=orig_raw,
            modelo=mod_raw,
        )

    if not lic_raw:
        raise erro_licenca(
            "licenca ausente: o Vault CC0 exige licenca explicita (CC0-1.0, CC0, Public Domain ou MIT)",
            licenca=lic_raw,
            origem=orig_raw,
        )

    lic_canonica = _MAPA_LICENCAS_CANONICAS.get(lic_raw.lower())
    if lic_canonica is None or lic_canonica not in LICENCAS_PERMITIDAS:
        raise erro_licenca(
            f"licenca '{lic_raw}' fora da allowlist comercial do Vault (I7/D18). "
            f"Permitidas: {', '.join(LICENCAS_PERMITIDAS)}",
            licenca=lic_raw,
            origem=orig_raw,
        )

    orig_norm = orig_raw.lower() if orig_raw else "local_cc0"
    if orig_norm not in ORIGENS_PERMITIDAS:
        raise erro_licenca(
            f"origem '{orig_raw}' fora da allowlist de origens curadas (I7/D18). "
            f"Permitidas: {', '.join(ORIGENS_PERMITIDAS)}",
            licenca=lic_canonica,
            origem=orig_raw,
        )

    return {
        "ok": True,
        "licenca": lic_canonica,
        "origem": orig_norm,
        "modelo": mod_raw,
        "uso_comercial": True,
    }


def normalizar_vetor_l2(vetor: list[float] | tuple[float, ...]) -> list[float]:
    """Normaliza um vetor numérico na norma L2."""
    if not vetor:
        raise ValueError("vetor de embedding nao pode ser vazio")
    floats = [float(x) for x in vetor]
    norma = math.sqrt(sum(x * x for x in floats))
    if norma <= 1e-12:
        return floats
    return [x / norma for x in floats]


def similaridade_cosseno(v1: list[float] | tuple[float, ...], v2: list[float] | tuple[float, ...]) -> float:
    """Calcula a similaridade de cosseno entre dois vetores de mesma dimensao."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(float(a) * float(a) for a in v1))
    n2 = math.sqrt(sum(float(b) * float(b) for b in v2))
    if n1 <= 1e-12 or n2 <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, dot / (n1 * n2)))


def _tokenizar(texto: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", (texto or "").lower())
    return [t for t in tokens if len(t) >= 2]


def _expandir_tokens_consulta(tokens: list[str]) -> list[str]:
    expandidos: list[str] = []
    vistos: set[str] = set()
    for tok in tokens:
        if tok not in vistos:
            vistos.add(tok)
            expandidos.append(tok)
        for sin in _SINONIMOS_KITBASH.get(tok, ()):
            if sin not in vistos:
                vistos.add(sin)
                expandidos.append(sin)
    return expandidos


def _pontuar_bm25(
    tokens_query: list[str],
    ativos: list[dict[str, Any]],
) -> dict[str, float]:
    if not ativos or not tokens_query:
        return {a["asset_id"]: 0.0 for a in ativos}

    docs_tokens: dict[str, list[str]] = {}
    df: dict[str, int] = {t: 0 for t in set(tokens_query)}

    for ativo in ativos:
        partes = [
            ativo["asset_id"].replace(".", " ").replace("_", " "),
            ativo["nome"].replace("_", " "),
            ativo["tipo"],
            ativo["categoria"],
            " ".join(ativo.get("tags", [])),
            ativo.get("descricao", ""),
        ]
        toks = _tokenizar(" ".join(partes))
        docs_tokens[ativo["asset_id"]] = toks
        conjunto = set(toks)
        for qt in df:
            if qt in conjunto or any(qt in tok or tok in qt for tok in conjunto):
                df[qt] += 1

    n_docs = len(ativos)
    avgdl = max(1.0, sum(len(v) for v in docs_tokens.values()) / float(n_docs))
    k1 = 1.5
    b = 0.75

    scores: dict[str, float] = {}
    for ativo in ativos:
        aid = ativo["asset_id"]
        toks = docs_tokens[aid]
        dl = float(len(toks))
        score = 0.0
        for qt in tokens_query:
            tf_exato = sum(1 for tok in toks if tok == qt)
            tf_parcial = sum(0.45 for tok in toks if tok != qt and (qt in tok or tok in qt))
            tf = float(tf_exato) + tf_parcial
            if tf <= 0.0:
                continue
            n_q = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((tf * (k1 + 1.0)) / denom)
        scores[aid] = score

    max_s = max(scores.values(), default=0.0)
    if max_s > 1e-9:
        return {k: v / max_s for k, v in scores.items()}
    return scores
