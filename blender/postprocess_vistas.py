"""Postprocess vistas."""

from __future__ import annotations

import json
import os


def jload(caminho: str) -> dict:
    with open(caminho, encoding="utf-8") as fh:
        return json.load(fh)


def jsave(caminho: str, obj: dict) -> None:
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, sort_keys=True, indent=1)
        fh.write("\n")


def _resolver_opcional_bruto(bruto_dir: str, relativo: str | None) -> str | None:
    if not relativo:
        return None
    caminho = str(relativo)
    if not os.path.isabs(caminho):
        caminho = os.path.join(bruto_dir, caminho)
    return caminho if os.path.isfile(caminho) else None


def _resolver_vistas_ortograficas(
    bruto_dir: str,
    bruto: dict,
    job: dict,
    item: dict,
) -> dict[str, str] | None:
    concept_raw = bruto.get("concept")
    concept_vistas = concept_raw.get("vistas") if isinstance(concept_raw, dict) else None
    candidatos = (
        bruto.get("vistas_ortograficas"),
        concept_vistas,
        job.get("vistas_ortograficas"),
        item.get("vistas_ortograficas"),
    )
    bruto_vistas = next((c for c in candidatos if isinstance(c, dict) and c), None)
    if not bruto_vistas:
        return None
    resolvidas: dict[str, str] = {}
    for chave, val in bruto_vistas.items():
        if not isinstance(val, str) or not val.strip():
            continue
        caminho = _resolver_opcional_bruto(bruto_dir, val.strip())
        if caminho:
            resolvidas[str(chave).strip()] = caminho
    return resolvidas or None


def _resolver_closeups(
    bruto_dir: str,
    bruto: dict,
    job: dict,
    item: dict,
) -> dict[str, str] | None:
    """Resolve caminhos de ``closeups`` (rosto, torso_frente, torso_costas) relativos a ``bruto_dir``."""
    candidatos = (
        bruto.get("closeups"),
        job.get("closeups"),
        item.get("closeups"),
    )
    bruto_closeups = next((c for c in candidatos if isinstance(c, dict) and c), None)
    if not bruto_closeups:
        return None
    resolvidos: dict[str, str] = {}
    for chave, val in bruto_closeups.items():
        if not isinstance(val, str) or not val.strip():
            continue
        caminho = _resolver_opcional_bruto(bruto_dir, val.strip())
        if caminho:
            resolvidos[str(chave).strip()] = caminho
    return resolvidos or None


def _resolver_multiview_back_nativo(bruto_dir: str, bruto: dict) -> bool:
    if bruto.get("multiview_back") is True:
        return True
    if bruto_dir:
        i23d_res_p = os.path.join(bruto_dir, "i23d_resultado.json")
        if os.path.isfile(i23d_res_p):
            try:
                return jload(i23d_res_p).get("multiview_back") is True
            except (OSError, ValueError):
                return False
    return False


def _escrever_concept_sidecar(saida_dir: str, nome_base: str, concept: dict) -> dict | None:
    """Grava sidecar de proveniencia do concept (D-06) e devolve o item de arquivo."""
    campos = (
        "prompt_final", "negativo", "modelo", "seed", "revisao", "versao",
        "provider_conceito", "largura_real", "altura_real",
        "referencia_estilo", "referencia_estilo_sha256",
    )
    dado = {c: concept[c] for c in campos if c in concept}
    if not dado:
        return None
    nome = f"{nome_base}_concept.json"
    jsave(os.path.join(saida_dir, nome), dado)
    return {
        "caminho": nome,
        "papel": "concept",
        "bytes": os.path.getsize(os.path.join(saida_dir, nome)),
    }
