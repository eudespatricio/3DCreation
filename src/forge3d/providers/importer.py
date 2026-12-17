"""Rota ``import`` — asset feito a mao entra no mesmo trilho (P1).

Existe porque o asset mais importante do jogo e o que o artista fez a mao, e ele nao pode ficar
fora do QC, da escala padronizada e do manifesto.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .base import RawAsset

VERSAO = "0.1.2"
EXTENSOES = {".glb", ".gltf", ".obj", ".fbx", ".blend"}


class ImportProvider:
    nome = "import"
    versao = VERSAO
    determinism = "D1"
    usa_gpu = False
    licenca = {
        "modelo": "entrada externa sem cessao presumida",
        "uso_comercial": True,
        "notice": "Asset fornecido pelo projeto; autoria e licenca sao responsabilidade do projeto.",
    }

    def capabilities(self) -> set[str]:
        return {"import", "manual"}

    def custo(self, item: dict, perfil: dict) -> dict:
        return {"segundos_estimados": 4.0, "vram_mb": 0, "disco_mb": 2}

    def preflight(self) -> tuple[bool, str]:
        return True, "pronto"

    def gerar(self, item: dict, perfil: dict, destino: Path) -> RawAsset:
        from ..errors import erro_provider

        origem = Path(item["origem"]).expanduser()
        if not origem.is_file():
            raise erro_provider(f"origem inexistente: {origem}", origem=str(origem))
        if origem.suffix.lower() not in EXTENSOES:
            raise erro_provider(
                f"extensao nao suportada: {origem.suffix} (aceitas: {', '.join(sorted(EXTENSOES))})",
                origem=str(origem),
            )

        destino.mkdir(parents=True, exist_ok=True)
        nome = f"fonte{origem.suffix.lower()}"
        shutil.copyfile(origem, destino / nome)
        arquivos_copiados: list[Path] = [destino / nome]

        def _copiar_aux(caminho_raw: str, prefixo: str) -> str:
            p_aux = Path(caminho_raw).expanduser()
            if not p_aux.is_file():
                raise erro_provider(f"{prefixo} inexistente: {p_aux}", origem=str(p_aux))
            ext = p_aux.suffix.lower() or ".png"
            nome_rel = f"{prefixo}{ext}"
            dst = destino / nome_rel
            shutil.copyfile(p_aux, dst)
            arquivos_copiados.append(dst)
            return nome_rel

        modelo: dict[str, Any] = {
            "schema": "forge3d/bruto-arquivo@1",
            "arquivo": nome,
            "origem_nome": origem.name,
            "rota_origem": "import",
            "pivos": {},
        }
        frente_raw = item.get("frente_origem")
        if isinstance(frente_raw, str) and frente_raw.strip():
            modelo["frente_origem"] = frente_raw.strip().upper()
            modelo["canonicalizar"] = True

        for campo in ("origem_textura", "vista_back", "emissive_hint"):
            val = item.get(campo)
            if isinstance(val, str) and val.strip():
                modelo[campo] = _copiar_aux(val.strip(), campo)

        vistas_raw = item.get("vistas_ortograficas")
        vistas_copiadas: dict[str, str] = {}
        if isinstance(vistas_raw, dict):
            for k_v, v_v in vistas_raw.items():
                if isinstance(v_v, str) and v_v.strip():
                    k_limpo = str(k_v).strip()
                    vistas_copiadas[k_limpo] = _copiar_aux(v_v.strip(), f"vista_{k_limpo}")
        if vistas_copiadas or "vista_back" in modelo:
            if "back" not in vistas_copiadas and "vista_back" in modelo:
                vistas_copiadas["back"] = str(modelo["vista_back"])
            if "front" not in vistas_copiadas and "origem_textura" in modelo:
                vistas_copiadas["front"] = str(modelo["origem_textura"])
            modelo["vistas_ortograficas"] = vistas_copiadas

        closeups_raw = item.get("closeups")
        if isinstance(closeups_raw, dict):
            closeups_copiados: dict[str, str] = {}
            for k_c, v_c in closeups_raw.items():
                if isinstance(v_c, str) and v_c.strip():
                    k_limpo = str(k_c).strip()
                    closeups_copiados[k_limpo] = _copiar_aux(v_c.strip(), f"closeup_{k_limpo}")
            if closeups_copiados:
                modelo["closeups"] = closeups_copiados

        arq = destino / "modelo.json"
        arq.write_text(
            json.dumps(modelo, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return RawAsset(
            dir=destino,
            schema=str(modelo["schema"]),
            determinism=self.determinism,
            arquivos=[arq, *arquivos_copiados],
            meta={"origem": str(origem)},
        )
