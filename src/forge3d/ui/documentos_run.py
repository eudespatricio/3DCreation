"""Leitura dos registros completos de execução. Um plano pode existir sem relatório."""

import json
from pathlib import Path


def ler_documento(arquivo: Path) -> dict | None:
    try:
        doc = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("run_id") != arquivo.parent.name:
        return None
    if not isinstance(doc.get("resumo"), dict):
        return None
    if arquivo.name == "plano.json":
        if doc.get("schema") == "forge3d/plano@1" and isinstance(doc.get("tarefas"), list):
            return doc
    elif (doc.get("schema") == "forge3d/report@1" and type(doc.get("exit")) is int
          and isinstance(doc.get("itens"), list)):
        return doc
    return None
