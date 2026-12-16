"""Verificacao de integridade pos-publicacao: manifestos, hashes e reexecucao G1-G10."""

from __future__ import annotations

import json
import re
from .errors import erro_spec

from . import paths
MANIFEST_SCHEMA_CACHE: dict[str, dict] = {}

#: versao do contrato por `schema`; `manifest@1..@7` continuam aceitos na leitura (D62)
_VERSAO_POR_SCHEMA = {
    "forge3d/manifest@1": "1",
    "forge3d/manifest@2": "2",
    "forge3d/manifest@3": "3",
    "forge3d/manifest@4": "4",
    "forge3d/manifest@5": "5",
    "forge3d/manifest@6": "6",
    "forge3d/manifest@7": "7",
    "forge3d/manifest@8": "8",
}

#: aspectos que o `verify --only` sabe recortar (I8/I10)
VERIFY_ASPECTOS = ("manifesto", "hash", "escala", "pivo", "gates")

#: campos de proveniencia que o I10 exige nao-nulos
CAMPOS_PROVENIENCIA = ("spec_hash", "pipeline_version", "determinism", "created_at", "run_id")


def _schema_manifesto(versao: str = "1") -> dict:
    if versao not in MANIFEST_SCHEMA_CACHE:
        arq = paths.raiz_dados() / "schemas" / f"manifest.v{versao}.schema.json"
        MANIFEST_SCHEMA_CACHE[versao] = json.loads(arq.read_text(encoding="utf-8"))
    return MANIFEST_SCHEMA_CACHE[versao]


def _versao_maior_igual(atual: str | None, minima: str) -> bool:
    """Compara versao semantica prefixada (ex.: '0.6.1' >= '0.6.1'); ausente/invalida -> False."""
    if not atual:
        return False
    m_at = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(atual).strip())
    m_min = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(minima).strip())
    if not m_at or not m_min:
        return False
    tup_at = tuple(int(x or 0) for x in m_at.groups())
    tup_min = tuple(int(x or 0) for x in m_min.groups())
    return tup_at >= tup_min


def _pedidos_verificar(only: str | None) -> set[str] | None:
    """Aspectos pedidos em ``--only``; ``None`` = verificacao completa."""
    if not only:
        return None
    pedidos = {t.strip().lower() for t in str(only).split(",") if t.strip()}
    desconhecidos = sorted(pedidos - set(VERIFY_ASPECTOS))
    if desconhecidos:
        raise erro_spec(
            f"--only com aspecto desconhecido: {', '.join(desconhecidos)} "
            f"(aceitos: {', '.join(VERIFY_ASPECTOS)})",
            aceitos=list(VERIFY_ASPECTOS),
        )
    return pedidos or None


def _faltando_proveniencia(man: dict) -> list[str]:
    """Campos de proveniencia ausentes ou vazios no manifesto (I10)."""
    ausentes = [campo for campo in CAMPOS_PROVENIENCIA if not str(man.get(campo) or "").strip()]
    geometria = (man.get("providers") or {}).get("geometry") or {}
    for campo in ("name", "version"):
        if not str(geometria.get(campo) or "").strip():
            ausentes.append(f"providers.geometry.{campo}")
    if man.get("determinism") == "D2" and geometria.get("seed") is None:
        ausentes.append("providers.geometry.seed")
    licenca = man.get("licenca") or {}
    for campo in ("modelo", "notice"):
        if not str(licenca.get(campo) or "").strip():
            ausentes.append(f"licenca.{campo}")
    return ausentes
