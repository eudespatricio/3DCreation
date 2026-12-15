"""Publicacao: a **unica** escrita no destino (I3), manifesto, indice e ledger.

Regras: arquivo entra por ``rename`` dentro do proprio destino (atomico no mesmo filesystem);
o manifesto e escrito por ultimo, para que sua presenca signifique "o asset esta completo".
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__, locks, profiles
from .cache import _dir_cache, ler_cache, salvar_cache  # noqa: F401
from .errors import ForgeError, erro_manifesto
from .index import _conexao, _indice_remover, _indice_upsert, consultar, registrar_ledger  # noqa: F401
from .verify import (  # noqa: F401
    _VERSAO_POR_SCHEMA,
    CAMPOS_PROVENIENCIA,
    MANIFEST_SCHEMA_CACHE,
    VERIFY_ASPECTOS,
    _faltando_proveniencia,
    _pedidos_verificar,
    _schema_manifesto,
    verificar,
)

__all__ = [
    "consultar",
    "expurgar_orfaos_destino",
    "ler_cache",
    "montar_manifesto",
    "publicar",
    "registrar_ledger",
    "salvar_cache",
    "verificar",
]


_ANEXOS_POR_PARTE: dict[str, dict[str, Any]] = {
    "capa": {"parte": "capa", "osso": "Chest", "attachment_roblox": "BodyBackAttachment", "skinned": False},
    "cabelo": {"parte": "cabelo", "osso": "Head", "attachment_roblox": "HatAttachment", "skinned": False},
    "arma": {"parte": "arma", "osso": "Hand.R", "attachment_roblox": "RightGripAttachment", "skinned": False},
    "corpo": {"parte": "corpo", "osso": "Root", "attachment_roblox": "HumanoidRootPart", "skinned": True},
    "elmo": {"parte": "elmo", "osso": "Head", "attachment_roblox": "HatAttachment", "skinned": False},
    "ombreiras": {"parte": "ombreiras", "osso": "Shoulder.L", "attachment_roblox": "LeftCollarAttachment", "skinned": True},
    "peitoral": {"parte": "peitoral", "osso": "Chest", "attachment_roblox": "BodyFrontAttachment", "skinned": True},
    "luvas": {"parte": "luvas", "osso": "Hand.R", "attachment_roblox": "RightGripAttachment", "skinned": True},
    "calcas": {"parte": "calcas", "osso": "Hips", "attachment_roblox": "WaistCenterAttachment", "skinned": True},
    "botas": {"parte": "botas", "osso": "Foot.R", "attachment_roblox": "RightFootAttachment", "skinned": True},
    "escudo": {"parte": "escudo", "osso": "LowerArm.L", "attachment_roblox": "LeftGripAttachment", "skinned": False},
    "mochila": {"parte": "mochila", "osso": "Chest", "attachment_roblox": "BodyBackAttachment", "skinned": False},
    "orbe": {"parte": "orbe", "osso": "Hand.L", "attachment_roblox": "LeftGripAttachment", "skinned": False},
    "sela": {"parte": "sela", "osso": "MountSeat", "attachment_roblox": "BodyFrontAttachment", "skinned": False},
    "asas": {"parte": "asas", "osso": "Chest", "attachment_roblox": "BodyBackAttachment", "skinned": False},
}

_OSSO_GODOT_PARA_R15: dict[str, str] = {
    "Root": "HumanoidRootPart",
    "Hips": "LowerTorso",
    "Chest": "UpperTorso",
    "Hand.R": "RightHand",
    "Hand.L": "LeftHand",
    "LowerArm.L": "LeftLowerArm",
    "Foot.R": "RightFoot",
    "Shoulder.L": "UpperTorso",
    "Head": "Head",
}

_SEMANTICO_GODOT: dict[str, str] = {
    "Chest": "tronco",
    "Head": "cabeca",
    "LowerArm.L": "antebraco_e",
}


_RE_PARTE_EQUIPAVEL: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("escudo", re.compile(r"\b(?:escudos?|shields?|bucklers?|aegis)\b", re.I)),
    ("orbe", re.compile(r"\b(?:orbes?|orbs?|esferas?|focus)\b", re.I)),
    ("elmo", re.compile(r"\b(?:elmos?|capacetes?|helms?|helmets?|crowns?|coroas?)\b", re.I)),
    ("capa", re.compile(r"\b(?:capas?|mantos?|cloaks?|capes?)\b", re.I)),
    ("mochila", re.compile(r"\b(?:mochilas?|backpacks?|quivers?|aljavas?)\b", re.I)),
    ("asas", re.compile(r"\b(?:asas|wings)\b", re.I)),
    ("sela", re.compile(r"\b(?:selas?|saddles?)\b", re.I)),
    ("ombreiras", re.compile(r"\b(?:ombreiras?|pauldrons?)\b", re.I)),
    ("peitoral", re.compile(r"\b(?:peitorai[s]?|coura[cç]as?|chestplates?|cuirass(?:es)?)\b", re.I)),
    ("luvas", re.compile(r"\b(?:luvas?|manoplas?|gauntlets?|gloves?)\b", re.I)),
    ("botas", re.compile(r"\b(?:botas?|grevas?|boots?|greaves)\b", re.I)),
    ("calcas", re.compile(r"\b(?:cal[cç]as?|leggings)\b", re.I)),
)


def _inferir_parte_equipavel(item: dict) -> str | None:
    """Resolve `parte` explicita ou infere anexo canonico para `prop_equipavel`."""
    parte = item.get("parte")
    if isinstance(parte, str) and parte.strip():
        limpa = parte.strip().lower()
        return "calcas" if limpa == "calças" else limpa
    if str(item.get("tipo") or "").strip() != "prop_equipavel":
        return None
    texto = " ".join(
        [
            str(item.get("id") or "").replace("_", " ").replace(".", " "),
            " ".join(str(t) for t in (item.get("tags") or [])),
            str(item.get("prompt") or ""),
        ]
    )
    for nome_parte, padrao in _RE_PARTE_EQUIPAVEL:
        if padrao.search(texto):
            return nome_parte
    return "arma"


def _traduzir_osso_anexo(osso: str, esqueleto: str, perfil: dict | None) -> str:
    """Traduz osso canonico Godot para o esqueleto alvo quando o perfil nao e Godot."""
    if not esqueleto or esqueleto.startswith("godot-humanoid"):
        return osso
    retarget = (((perfil or {}).get("rig") or {}).get("retarget") or {}).get(esqueleto) or {}
    if osso in retarget:
        return str(retarget[osso])
    semantico = _SEMANTICO_GODOT.get(osso)
    if semantico and semantico in retarget:
        return str(retarget[semantico])
    if esqueleto.startswith("r15@"):
        return _OSSO_GODOT_PARA_R15.get(osso, osso)
    return osso


def _agora() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _unidades_export(perfil: dict, medidas: dict) -> dict:
    """Unidade do arquivo exportado (D62): fator efetivo do QC + unidade declarada no perfil."""
    unidades = perfil.get("unidades") or {}
    escala = float(medidas.get("escala_saida") or unidades.get("escala_saida", 1.0))
    metros = float(unidades.get("metros_por_unidade", 1.0 / escala))
    return {"metros_por_unidade": metros, "escala_saida": escala}


def montar_manifesto(
    *,
    item: dict,
    spec_doc: dict,
    spec_hash: str,
    perfil_nome: str,
    perfil: dict | None = None,
    provider: dict,
    resultado: dict,
    relatorio_qc: dict,
    licenca: dict,
    run_id: str,
    created_at: str | None = None,
) -> dict:
    """Monta o dicionario canonico de manifesto@8 a partir de item, resultado e QC."""
    arquivos = [
        {
            "caminho": arq["caminho"],
            "papel": arq["papel"],
            "sha256": arq["sha256"],
            "bytes": arq["bytes"],
        }
        for arq in resultado.get("arquivos", [])
    ]
    medidas = relatorio_qc["medidas"]
    unidades_export = _unidades_export(perfil or {}, medidas)
    lods = [
        {"nivel": a["nivel"], "triangulos": a["triangulos"], "arquivo": a["caminho"]}
        for a in resultado.get("arquivos", [])
        if a["papel"] in ("mesh", "lod")
    ]
    colisao = next((a for a in resultado.get("arquivos", []) if a["papel"] == "colisor"), None)

    providers = {
        "geometry": {
            "name": provider["nome"],
            "version": provider["versao"],
            "license": licenca["modelo"],
            **({"seed": int(item["seed"])} if "seed" in item else {}),
        }
    }
    licenca_manifesto = {
        "modelo": licenca["modelo"],
        "uso_comercial": bool(licenca["uso_comercial"]),
        "notice": licenca["notice"],
    }
    concept = resultado.get("concept")
    if concept:
        c_lic = concept.get("licenca") or {}
        versao_concept = str(concept.get("versao", "0.1.0"))
        revisao = str(concept.get("revisao", "") or "")
        if revisao:
            versao_concept = f"{versao_concept}+{revisao[:12]}"
        ref_sha = str(concept.get("referencia_estilo_sha256", "") or "")
        if ref_sha:
            versao_concept = f"{versao_concept}+ref{ref_sha[:12]}"
        detalhe = "{w}x{h}s{passos}g{guidance}".format(
            # D-05: dimensoes REAIS do PNG publicado (largura_real/altura_real), com fallback
            # para as requisitadas quando o provider antigo ainda nao registrava o real.
            w=concept.get("largura_real", concept.get("largura", "?")),
            h=concept.get("altura_real", concept.get("altura", "?")),
            passos=concept.get("passos", "?"),
            guidance=concept.get("guidance", "?"),
        )
        versao_concept = f"{versao_concept}+{detalhe}"
        if concept.get("device"):
            dev = str(concept["device"]).replace(":", "").replace("/", "_")
            versao_concept = f"{versao_concept}+{dev}"
        nome_modelo = str(concept.get("modelo", "sd15")).rstrip("/").split("/")[-1]
        providers["texture"] = {
            "name": f"concept/{nome_modelo}",
            "version": versao_concept,
            "license": str(c_lic.get("modelo", "Stable Diffusion 1.5")),
            "seed": int(concept.get("seed", item.get("seed", 0))),
        }
        if c_lic.get("notice"):
            licenca_manifesto["notice"] = (
                licenca_manifesto["notice"].rstrip() + " Concept: " + c_lic["notice"]
            ).strip()

    esqueleto_alvo = str(
        medidas.get("esqueleto")
        or profiles.esqueleto_para_item(perfil or {"rig": {"esqueleto_padrao": "godot-humanoid@1"}}, item)
    )

    parte = _inferir_parte_equipavel(item)
    anexo = None
    if isinstance(parte, str) and parte in _ANEXOS_POR_PARTE:
        anexo = dict(_ANEXOS_POR_PARTE[parte])
        if item.get("skinned") is not None:
            anexo["skinned"] = bool(item["skinned"])
        if item.get("osso"):
            anexo["osso"] = str(item["osso"])
        else:
            anexo["osso"] = _traduzir_osso_anexo(anexo["osso"], esqueleto_alvo, perfil)
        if item.get("attachment_roblox"):
            anexo["attachment_roblox"] = str(item["attachment_roblox"])

    rig = None
    if item.get("auto_rig") and medidas.get("ossos"):
        rig = {"esqueleto": esqueleto_alvo, "ossos": int(medidas["ossos"])}
    elif (item.get("skinned") or (anexo and anexo.get("skinned"))) and medidas.get("ossos"):
        rig = {"esqueleto": esqueleto_alvo, "ossos": int(medidas["ossos"])}
    if rig is not None:
        modo_rig = item.get("modo_rig_roblox") or medidas.get("modo_rig_roblox")
        if modo_rig in ("motor6d", "bone"):
            rig["modo_rig_roblox"] = str(modo_rig)

    # F2: modo de rig pedido + ancoras medidas por parte (o consumidor monta por junta)
    modo_pedido = str((item.get("rig") or {}).get("modo") or "")
    if modo_pedido:
        if rig is None:
            rig = {"esqueleto": esqueleto_alvo, "ossos": max(1, int(medidas.get("ossos") or 0))}
        rig["modo"] = modo_pedido
    ancoras = resultado.get("ancoras")
    if rig is not None and isinstance(ancoras, dict) and ancoras:
        rig["ancoras"] = {
            str(k): [float(v[0]), float(v[1]), float(v[2])] for k, v in ancoras.items()
        }
    if rig is not None and resultado.get("partes_combinadas"):
        rig["partes_combinadas"] = str(resultado["partes_combinadas"])

    orientacao_export = resultado.get("orientacao_export") or medidas.get("orientacao_export")
    orientacao_enriquecida: dict[str, Any] | None = None
    if isinstance(orientacao_export, dict) and orientacao_export:
        from .qc_orientacao import eixos_orientacao_motores

        orientacao_enriquecida = dict(orientacao_export)
        for chave_eixo, valor_eixo in eixos_orientacao_motores(perfil, orientacao_export).items():
            orientacao_enriquecida.setdefault(chave_eixo, valor_eixo)
    sockets_meta = (
        resultado.get("sockets") if "sockets" in resultado else medidas.get("sockets")
    )
    sombreamento = resultado.get("sombreamento") or medidas.get("sombreamento")

    anims_item_por_nome = {
        str(a.get("nome")): a
        for a in (item.get("animacoes") or [])
        if isinstance(a, dict) and a.get("nome")
    }
    animacoes_manifesto: list[dict[str, Any]] = []
    for c in medidas.get("animacoes") or []:
        nome_c = str(c["nome"])
        ent_c: dict[str, Any] = {
            "nome": nome_c,
            "duracao_s": float(c["duracao_s"]),
            "ossos": [str(o) for o in c.get("ossos") or []],
        }
        spec_a = anims_item_por_nome.get(nome_c) or {}
        if "loop" in c:
            ent_c["loop"] = bool(c["loop"])
        elif "loop" in spec_a:
            ent_c["loop"] = bool(spec_a["loop"])
        orig_anim = c.get("origem_animacao") or spec_a.get("formato")
        if orig_anim in ("procedural", "keyframe", "glb_clip", "bvh", "motion_clip"):
            ent_c["origem_animacao"] = str(orig_anim)
        animacoes_manifesto.append(ent_c)

    return {
        "schema": "forge3d/manifest@8",
        "asset_id": item["id"],
        "projeto": spec_doc["projeto"],
        "perfil": perfil_nome,
        **({"tipo": str(item["tipo"])} if item.get("tipo") else {}),
        "rota": item["rota"],
        "tags": list(item.get("tags") or []),
        "spec_hash": spec_hash,
        "pipeline_version": __version__,
        "determinism": resultado.get("determinism", provider["determinism"]),
        **({"qualidade": str(item["qualidade"])} if item.get("qualidade") else {}),
        **({"alpha_cards": bool(item["alpha_cards"])} if "alpha_cards" in item else {}),
        **({"permitir_vazado": bool(item["permitir_vazado"])} if "permitir_vazado" in item else {}),
        **({"quantidade_cena": int(item["quantidade_cena"])} if "quantidade_cena" in item else {}),
        **(
            {"orcamento_cena": dict(spec_doc["orcamento_cena"])}
            if isinstance(spec_doc.get("orcamento_cena"), dict)
            else {}
        ),
        **(
            {"pbr_zonas": list(item["pbr_zonas"])}
            if isinstance(item.get("pbr_zonas"), list) and item["pbr_zonas"]
            else {}
        ),
        **(
            {"detalhe_alto": dict(item["detalhe_alto"])}
            if isinstance(item.get("detalhe_alto"), dict)
            else {}
        ),
        **(
            {"smart_fit": dict(item["smart_fit"])}
            if isinstance(item.get("smart_fit"), dict)
            else {}
        ),
        "providers": providers,
        "geometry": {
            "triangulos": int(medidas["triangulos"]),
            "vertices": int(medidas["vertices"]),
            "bbox_m": [max(0.0001, float(v)) for v in medidas["bbox_m"]],
            "materiais": max(1, int(medidas["materiais"])),
            **({"tangentes": bool(medidas["tangentes"])} if "tangentes" in medidas else {}),
            **({"uv_lightmap": bool(medidas["uv_lightmap"])} if "uv_lightmap" in medidas else {}),
        },
        # D62: o glb do roblox-r15 sai em studs; quem consome le a unidade aqui, nunca supoe metro
        "unidades_export": unidades_export,
        **(
            {"orientacao_export": orientacao_enriquecida}
            if orientacao_enriquecida
            else {}
        ),
        **(
            {"sockets": list(sockets_meta)}
            if isinstance(sockets_meta, list) and sockets_meta
            else {}
        ),
        **(
            {"sombreamento": dict(sombreamento)}
            if isinstance(sombreamento, dict) and sombreamento
            else {}
        ),
        # D66: clipes embutidos no glb (nome, duracao, ossos animados + loop/origem_animacao em @8)
        "animacoes": animacoes_manifesto,
        "rig": rig,
        **({"partes": list(resultado["partes"])} if resultado.get("partes") else {}),
        **({"anexo": anexo} if anexo is not None else {}),
        "lod": lods,
        "colisao": {
            "tipo": item.get("colisao", "none"),
            "partes": int(medidas.get("partes_colisao", 0)),
            **({"arquivo": colisao["caminho"]} if colisao else {}),
        },
        "files": arquivos,
        "qc": {"aprovado": bool(relatorio_qc["aprovado"]), "gates": relatorio_qc["gates"]},
        "licenca": licenca_manifesto,
        "origem_spec": {"arquivo": spec_doc.get("_arquivo", "?"), "hash": spec_hash},
        "run_id": run_id,
        "created_at": created_at or _agora(),
    }


def _caminho_seguro(raiz: Path, nome: str) -> Path:
    """Resolve ``nome`` dentro de ``raiz`` e recusa traversal / caminho absoluto."""
    bruto = str(nome or "")
    if not bruto or "\\" in bruto:
        raise erro_manifesto(f"caminho invalido no manifesto: {nome!r}", arquivo=bruto)
    rel = Path(bruto)
    if rel.is_absolute() or ".." in rel.parts:
        raise erro_manifesto(f"caminho fora do destino: {nome!r}", arquivo=bruto)
    raiz_res = raiz.resolve(strict=False)
    alvo = (raiz_res / rel).resolve(strict=False)
    if not alvo.is_relative_to(raiz_res) or alvo == raiz_res:
        raise erro_manifesto(f"caminho fora do destino: {nome!r}", arquivo=bruto)
    return alvo


def _fsync_dir(pasta: Path) -> None:
    try:
        fd = os.open(pasta, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _coletar_orfaos(destino: Path, manifesto: dict) -> list[Path]:
    """Identifica arquivos do manifesto ANTERIOR ausentes no novo, garantindo escopo no destino."""
    anterior = destino / f"{manifesto['asset_id']}.manifest.json"
    if not anterior.is_file():
        return []
    try:
        antigo = json.loads(anterior.read_text(encoding="utf-8"))
    except ValueError:
        return []
    novos = {a["caminho"] for a in manifesto.get("files", [])}
    orfaos: list[Path] = []
    for arq in antigo.get("files", []):
        nome = arq.get("caminho", "")
        if nome and nome not in novos:
            orfaos.append(_caminho_seguro(destino, nome))
    return orfaos


def _escrever_texto_atomico(alvo: Path, tmp: Path, conteudo: str) -> None:
    try:
        with open(tmp, "w", encoding="utf-8") as fsai:
            fsai.write(conteudo)
            fsai.flush()
            os.fsync(fsai.fileno())
        os.replace(tmp, alvo)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def publicar(origem: Path, destino: Path, manifesto: dict, run_id: str) -> list[dict]:
    """Copia staging->destino por rename, grava manifesto com fsync e remove orfaos por ultimo."""
    with locks.lock_destino(destino, run_id):
        destino.mkdir(parents=True, exist_ok=True)
        orfaos = _coletar_orfaos(destino, manifesto)
        publicados = []
        for arq in manifesto["files"]:
            nome = arq["caminho"]
            origem_arq = _caminho_seguro(origem, nome)
            alvo = _caminho_seguro(destino, nome)
            if not origem_arq.is_file():
                raise erro_manifesto(f"arquivo ausente no staging: {nome}", arquivo=nome)
            alvo.parent.mkdir(parents=True, exist_ok=True)
            tmp = alvo.parent / f".{alvo.name}.{run_id}.tmp"
            try:
                with open(origem_arq, "rb") as fent, open(tmp, "wb") as fsai:
                    shutil.copyfileobj(fent, fsai)
                    fsai.flush()
                    os.fsync(fsai.fileno())
                os.replace(tmp, alvo)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
            publicados.append(
                {"id": manifesto["asset_id"], "caminho": nome, "sha256": arq["sha256"]}
            )

        nome_manifesto = f"{manifesto['asset_id']}.manifest.json"
        alvo_manifesto = _caminho_seguro(destino, nome_manifesto)
        tmp_manifesto = destino / f".{nome_manifesto}.{run_id}.tmp"
        _escrever_texto_atomico(
            alvo_manifesto,
            tmp_manifesto,
            json.dumps(manifesto, sort_keys=True, indent=1, ensure_ascii=False) + "\n",
        )

        for orfao in orfaos:
            if orfao.is_file():
                orfao.unlink()
        _fsync_dir(destino)
        _indice_upsert(manifesto, destino)
        return publicados


def expurgar_orfaos_destino(
    destino: Path, manifestos_publicados: list[dict], run_id: str
) -> list[str]:
    """Remove manifestos legados e seus arquivos nao pertencentes ao lote atual no destino."""
    removidos: list[str] = []
    with locks.lock_destino(destino, run_id):
        mantidos: set[Path] = set()
        for man in manifestos_publicados:
            try:
                mantidos.add(_caminho_seguro(destino, f"{man['asset_id']}.manifest.json"))
            except ForgeError:
                pass
            for f in man.get("files", []):
                try:
                    mantidos.add(_caminho_seguro(destino, f["caminho"]))
                except ForgeError:
                    pass

        for man_path in sorted(destino.glob("*.manifest.json")):
            if man_path in mantidos or man_path.name.startswith("."):
                continue
            try:
                antigo = json.loads(man_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                antigo = {}

            # Apaga arquivos pertencentes ao manifesto legado
            for arq in antigo.get("files", []):
                caminho_str = arq.get("caminho")
                if caminho_str:
                    try:
                        p = _caminho_seguro(destino, caminho_str)
                        if p not in mantidos and p.is_file():
                            p.unlink()
                            removidos.append(str(p.relative_to(destino)))
                    except ForgeError:
                        pass

            # Apaga o proprio manifesto legado
            man_path.unlink(missing_ok=True)
            removidos.append(man_path.name)

            old_id = antigo.get("asset_id") or man_path.stem.removesuffix(".manifest")
            if old_id:
                _indice_remover(old_id, destino)

        ext_ativo = {".glb", ".gltf", ".bin", ".png", ".jpg", ".jpeg", ".webp"}
        mantidos_res = {p.resolve(strict=False) for p in mantidos}
        for item_arq in sorted(destino.iterdir()):
            if not item_arq.is_file() or item_arq.name.startswith("."):
                continue
            if item_arq.suffix.lower() not in ext_ativo:
                continue
            if item_arq.resolve(strict=False) not in mantidos_res:
                item_arq.unlink(missing_ok=True)
                removidos.append(item_arq.name)

        _fsync_dir(destino)
    return removidos
