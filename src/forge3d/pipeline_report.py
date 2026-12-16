"""Medicao G11 de itens staged e agregacao/resumo de relatorios do pipeline."""

from __future__ import annotations

import json
import logging
import struct
from pathlib import Path

from . import qc
from .errors import EXIT_OK, EXIT_PARCIAL, PRECEDENCIA, ForgeError

logger = logging.getLogger(__name__)


def _escrever_json(caminho: Path, obj: dict) -> None:
    import os
    from tempfile import NamedTemporaryFile
    from .publicacao import _sincronizar

    with NamedTemporaryFile("w", dir=caminho.parent, delete=False, encoding="utf-8") as tmp:
        try:
            json.dump(obj, tmp, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, caminho)
            _sincronizar(caminho.parent)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _contar_primitivas_glb(caminho: Path) -> int:
    try:
        gltf, _ = qc.ler_glb_bin(caminho)
        meshes = gltf.get("meshes") or []
        return max(1, sum(len(m.get("primitives") or []) for m in meshes))
    except (ForgeError, OSError, ValueError, struct.error, IndexError, KeyError, TypeError, AttributeError) as exc:
        logger.debug("fallback primitivas=1 em %s: %s", caminho, exc)
        return 1


def _medir_item_g11(item: dict, staging: dict) -> dict:
    """Extrai metricas reais do item staged para avaliacao do Gate G11 (inclui partes[] F07)."""
    from .verify_g11 import _medir_manifesto_g11

    resultado = staging["resultado"]
    origem = staging["origem"]
    man = {"asset_id": item["id"], "files": resultado.get("arquivos", []),
           "quantidade_cena": item.get("quantidade_cena", 1),
           "partes": resultado.get("partes") or item.get("partes"), **staging["manifesto"]}
    prim = sum(_contar_primitivas_glb(origem / a["caminho"]) for a in man["files"] if a["papel"] == "parte")
    return _medir_manifesto_g11(man, origem, staging["relatorio_qc"], item, prim)


def medir_cena(destino, staged, itens, perfil, limpar):
    from .verify import _avaliar
    from .verify_g11 import _verificar_g11_destino

    avaliados: list[tuple[dict, dict, dict]] = []
    erros = []
    if not limpar and destino.is_dir():
        excluir = {f"{s['id']}.manifest.json" for s in staged}
        erros = _avaliar(destino, mantidos=avaliados, excluir=excluir)["erros"]
    for s in staged:
        dados = s["_staging"]
        avaliados.append((dados["manifesto"], perfil, _medir_item_g11(itens[s["id"]], dados)))
    avaliados.sort(key=lambda a: a[0]["asset_id"])
    rel = _verificar_g11_destino(avaliados, destino.name, [])
    if erros:
        rel.update(status="falhou", codigo="FORGE-E-QC-SCENE", erros_mantidos=erros)
    return rel


def _estado_por_codigo(codigo: str) -> str:
    if codigo in ("FORGE-E-PROVIDER", "FORGE-E-RECURSO", "FORGE-E-LICENCA"):
        return "bloqueado"
    if codigo == "FORGE-E-QC":
        return "reprovado"
    return "falhou"


def _agregar(codigos: list[int], itens: list[dict]) -> int:
    """Nada publicado => exit da causa mais grave; mistura => parcial (docs/contratos.md §5)."""
    publicados = sum(
        1 for i in itens if i["estado"] in ("publicado", "cache_hit", "aprovado_nao_publicado")
    )
    erros = [c for c in codigos if c != EXIT_OK]
    if not erros:
        return EXIT_OK
    if publicados == 0:
        for code in PRECEDENCIA:
            if code in erros and code != EXIT_OK:
                return code
        return erros[0]
    return EXIT_PARCIAL


def _resumo(itens: list[dict], resumo_plano: dict) -> dict:
    def contar(estado: str) -> int:
        return sum(1 for i in itens if i["estado"] == estado)

    return {
        "total": len(itens),
        "publicados": contar("publicado"),
        "cache_hits": contar("cache_hit"),
        "reprovados": contar("reprovado"),
        "bloqueados": contar("bloqueado"),
        "falhas": contar("falhou"),
        "trabalho_executado": sum(1 for i in itens if i.get("trabalho_executado")),
        "segundos_estimados": resumo_plano.get("segundos_estimados", 0),
    }
