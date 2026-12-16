"""Exportacao de ``KeyframeSequence`` (.rbxmx) com arvore R15 de ``Pose`` e parser ``ler_place``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from . import animacao, config, motion_clip, paths, profiles, spec
from .errors import erro_spec
from .rbx_r15_rig import _carregar_manifesto_r15


from .rbx_sequencia import (  # noqa: F401
    _PRIORIDADE_CLIPE,
    _NAO_LOOP_CLIPES,
    _PARTES_Z_INVERTIDO_MOTOR6D,
    _R15_SEMANTICO_DISTAL,
    _R15_FILHO_CADEIA,
    _R15_BRACOS,
    _R15_PERNAS,
    _v_norm3,
    _v_cross3,
    _quats_rest_r15_bone,
    _conjugar_delta_r15,
    _sequencia_xml,
)

def _resolver_ancoras_anim(
    ancoras: Mapping[str, Sequence[float]] | None,
    manifesto: Mapping[str, Any] | str | Path | None,
    doc: Mapping[str, Any],
    item: Mapping[str, Any],
    item_id: str,
) -> Mapping[str, Sequence[float]] | None:
    """Resolve ``rig.ancoras`` via argumento explicito, ``manifesto`` ou autodiscover nao-blocky."""
    if isinstance(ancoras, Mapping) and ancoras:
        return ancoras
    eh_blocky = str(item.get("rota") or "") == "blocky"
    man_eff, _ = _carregar_manifesto_r15(manifesto, None, doc, item_id, usar_destino_exportacao=not eh_blocky)
    if not isinstance(man_eff, Mapping):
        return None
    raw_rig = man_eff.get("rig")
    raw_anc = raw_rig.get("ancoras") if isinstance(raw_rig, Mapping) else None
    if isinstance(raw_anc, Mapping) and raw_anc:
        return raw_anc
    raw_partes = man_eff.get("partes")
    if isinstance(raw_partes, list):
        extraidas = {
            str(p["nome"]): p["ancora"]
            for p in raw_partes
            if isinstance(p, Mapping) and p.get("nome") and isinstance(p.get("ancora"), (list, tuple)) and len(p["ancora"]) == 3
        }
        if extraidas:
            return extraidas
    return None


def _resolver_clipes_item_roblox(
    item: Mapping[str, Any],
    perfil: Mapping[str, Any],
    esqueleto: str,
    pedidos: Sequence[str] | None = None,
    *,
    seed: int | None = None,
) -> list[dict]:
    """Resolve clipes procedurais e entradas MoCap (`bvh`/`motion_clip` em `item['animacoes']`) em CPU (0 GPU)."""
    entries = [a for a in (item.get("animacoes") or []) if isinstance(a, Mapping) and a.get("nome")]
    mocap_map = {
        str(a["nome"]).strip(): a
        for a in entries
        if str(a.get("formato") or "").strip().lower() in ("bvh", "motion_clip")
    }
    decl_map = {str(a["nome"]).strip(): a for a in entries if str(a["nome"]).strip() not in mocap_map}
    if pedidos is None:
        nomes = list(
            dict.fromkeys(
                [
                    *(str(c) for c in (item.get("animacoes_base") or []) if c),
                    *(str(c) for c in (item.get("clipes") or []) if c),
                    *(str(a["nome"]).strip() for a in entries),
                ]
            )
        )
    else:
        nomes = list(dict.fromkeys(str(p).strip() for p in pedidos if str(p).strip()))
    if not nomes:
        return []

    perfil_d = dict(perfil)
    saida: list[dict] = []
    for nome in nomes:
        if nome in mocap_map:
            saida.append(motion_clip.carregar_clipe_animacao_item(mocap_map[nome], perfil_d, esqueleto))
            continue
        gerados = animacao.clipes(
            perfil_d, esqueleto, [nome], seed=seed, postura_preset=item.get("postura_preset")
        )
        for g in gerados:
            g_out = dict(g)
            if nome in decl_map:
                decl = decl_map[nome]
                if "loop" in decl and decl["loop"] is not None:
                    g_out["loop"] = bool(decl["loop"])
                g_out["origem_animacao"] = str(decl.get("formato") or "keyframe")
            else:
                g_out.setdefault("origem_animacao", "procedural")
            saida.append(g_out)
    return saida


def exportar_motion_clip_rbxmx(
    clip: dict,
    saida: str | Path,
    *,
    modo_rig: str = "motor6d",
    ancoras: Mapping[str, Sequence[float]] | None = None,
    mps: float = 0.28,
) -> dict:
    """Exporta `motion_clip@1` diretamente para `.rbxmx` (`KeyframeSequence` R15, 0 GPU)."""
    if modo_rig not in ("motor6d", "bone"):
        raise erro_spec(f"exportar_motion_clip_rbxmx: modo_rig invalido '{modo_rig}' (use motor6d ou bone)")
    motion_clip.validar_motion_clip(clip)
    prov = clip["proveniencia"]
    motion_clip.validar_licenca_animacao(prov.get("licenca"), extrator=prov.get("extrator"))

    raw_p = Path(str(saida)).expanduser()
    config.validar_caminho(raw_p, campo="saida")
    destino = config.normalizar(raw_p)
    config.validar_caminho(destino, campo="saida")

    clipe_pipe = motion_clip.converter_para_clipe_pipeline(clip, profiles.carregar("roblox-r15"), "r15@1")
    seq, _ = _sequencia_xml(clipe_pipe, 0, mps=mps, ancoras=ancoras, modo_rig=modo_rig)
    xml = "\n".join(['<?xml version="1.0" encoding="utf-8"?>', '<roblox version="4">', *seq, "</roblox>"]) + "\n"
    ElementTree.fromstring(xml)

    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    tmp.write_text(xml, encoding="utf-8")
    tmp.replace(destino)
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipe": clipe_pipe["nome"],
        "duracao_s": clipe_pipe["duracao_s"],
        "keyframes": len(clip["frames"]),
        "loop": bool(clipe_pipe["loop"]),
        "modo_rig": modo_rig,
        "ancoras_aplicadas": bool(ancoras),
    }


def _gerar_rbxmx_animacoes(
    lote: str | Path,
    item_id: str,
    pedidos: list[str],
    saida: str | Path | None,
    sufixo_padrao: str,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> tuple[Path, list[dict], bool]:
    if modo_rig not in ("motor6d", "bone"):
        raise erro_spec(f"export-anim: modo_rig invalido '{modo_rig}' (use motor6d ou bone)")
    doc = spec.carregar_arquivo(lote)
    doc, perfil, _avisos = spec.preparar(doc)
    item = next((i for i in doc["lote"] if i.get("id") == item_id), None)
    if item is None:
        raise erro_spec(f"export-anim: item '{item_id}' nao existe no lote")
    seed_eff = seed if seed is not None else (item.get("seed") if item.get("rota") != "blocky" else None)
    esq = str(item.get("esqueleto") or (item.get("rig") or {}).get("esqueleto") or "r15@1")
    clipes = _resolver_clipes_item_roblox(item, perfil, esq, pedidos, seed=seed_eff)
    gerados_nomes = {str(c["nome"]) for c in clipes}
    faltantes = [p for p in pedidos if p not in gerados_nomes]
    if not clipes or faltantes:
        raise erro_spec(
            f"export-anim: '{', '.join(faltantes or pedidos)}' nao tem gerador ou o item nao pede animacao "
            f"(animacoes_base={item.get('animacoes_base')})"
        )
    ancoras_eff = _resolver_ancoras_anim(ancoras, manifesto, doc, item, item_id)
    mps = float((perfil.get("unidades") or {}).get("metros_por_stud", 0.28))
    itens: list[str] = []
    referent = 0
    for escolhido in clipes:
        seq, referent = _sequencia_xml(
            escolhido, referent, mps=mps, ancoras=ancoras_eff, modo_rig=modo_rig
        )
        itens += seq
    xml = "\n".join(
        ['<?xml version="1.0" encoding="utf-8"?>', '<roblox version="4">']
        + itens
        + ["</roblox>"]
    ) + "\n"
    ElementTree.fromstring(xml)

    if saida is None:
        destino = paths.dir_saida() / "r15" / f"{item_id}_{sufixo_padrao}.rbxmx"
    else:
        destino = Path(saida).expanduser()
        if str(destino).startswith("/mnt/") or str(destino).startswith("//"):
            raise erro_spec("export-anim: nao escreve em /mnt ou UNC")
        destino = config.normalizar(destino)
        config.validar_destino(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(xml, encoding="utf-8")
    return destino, clipes, bool(ancoras_eff)


def exportar_animacao(
    lote: str | Path,
    item_id: str,
    clipe: str | list[str] | tuple[str, ...] = "idle",
    saida: str | Path | None = None,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> dict:
    """Gera um ``.rbxmx`` com KeyframeSequence (``idle``, ``walk``, ``run``, ``jump``)."""
    if isinstance(clipe, (list, tuple)):
        return exportar_animacoes(
            lote, item_id, list(clipe), saida=saida,
            ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
        )
    if isinstance(clipe, str) and "," in clipe:
        lista = [c.strip() for c in clipe.split(",") if c.strip()]
        if not lista:
            raise erro_spec("export-anim: informe ao menos um clipe")
        if len(lista) > 1:
            return exportar_animacoes(
                lote, item_id, lista, saida=saida,
                ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
            )
        clipe = lista[0]
    destino, clipes, anc_ok = _gerar_rbxmx_animacoes(
        lote, item_id, [str(clipe)], saida, str(clipe),
        ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
    )
    escolhido = clipes[0]
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipe": escolhido["nome"],
        "duracao_s": escolhido["duracao_s"],
        "keyframes": len(escolhido.get("chaves") or []),
        "modo_rig": modo_rig,
        "ancoras_aplicadas": anc_ok,
    }


def exportar_animacoes(
    lote: str | Path,
    item_id: str,
    clipes: list[str] | tuple[str, ...] | None = None,
    saida: str | Path | None = None,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> dict:
    """Gera um ``.rbxmx`` multi-clipe com todas as KeyframeSequence pedidas (D69 / Fase B)."""
    doc = spec.carregar_arquivo(lote)
    doc, _perfil, _avisos = spec.preparar(doc)
    item = next((i for i in doc["lote"] if i.get("id") == item_id), None)
    if item is None:
        raise erro_spec(f"export-anim: item '{item_id}' nao existe no lote")
    nomes_item_anim = [
        str(a["nome"]).strip()
        for a in (item.get("animacoes") or [])
        if isinstance(a, Mapping) and a.get("nome")
    ]
    padrao_item = list(
        dict.fromkeys(
            [
                *(str(c) for c in (item.get("animacoes_base") or []) if c),
                *(str(c) for c in (item.get("clipes") or []) if c),
                *nomes_item_anim,
            ]
        )
    )
    pedidos = [str(c) for c in (clipes or padrao_item or ["idle", "walk", "run", "jump"])]
    destino, gerados, anc_ok = _gerar_rbxmx_animacoes(
        lote, item_id, pedidos, saida, "anims",
        ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
    )
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipes": [c["nome"] for c in gerados],
        "duracoes_s": {c["nome"]: c["duracao_s"] for c in gerados},
        "keyframes": {c["nome"]: len(c.get("chaves") or []) for c in gerados},
        "modo_rig": modo_rig,
        "ancoras_aplicadas": anc_ok,
    }


def ler_place(caminho: str | Path) -> dict:
    """Le o place gerado: Partes, Motor6D, clipes (KeyframeSequence), SurfaceAppearance e Accessories."""
    raiz = ElementTree.parse(Path(caminho)).getroot()
    nomes: dict[str, str] = {}
    partes: dict[str, dict] = {}
    motores: list[dict] = []
    clipes: list[dict] = []
    surface_appearances: list[dict] = []
    acessorios: list[dict] = []

    def _ler_cf(node) -> list[float]:
        return [float(node.findtext(e)) for e in ("X", "Y", "Z")]

    def _content_url(props, nome_campo: str) -> str | None:
        node = props.find(f"Content[@name='{nome_campo}']")
        if node is None:
            return None
        url = node.findtext("url")
        return url if url else None

    def _ler_surface(sa_node, parte: str | None) -> dict | None:
        sa_props = sa_node.find("Properties")
        if sa_props is None:
            return None
        return {
            "parte": parte,
            "nome": sa_props.findtext("string[@name='Name']") or "",
            "ColorMap": _content_url(sa_props, "ColorMap"),
            "NormalMap": _content_url(sa_props, "NormalMap"),
            "RoughnessMap": _content_url(sa_props, "RoughnessMap"),
            "MetalnessMap": _content_url(sa_props, "MetalnessMap"),
        }

    for sa in raiz.findall("Item[@class='SurfaceAppearance']"):
        lido_sa = _ler_surface(sa, None)
        if lido_sa is not None:
            surface_appearances.append(lido_sa)

    for item in raiz.iter("Item"):
        classe = item.get("class")
        props = item.find("Properties")
        if props is None:
            continue
        if classe in ("Part", "MeshPart"):
            nome = props.findtext("string[@name='Name']") or ""
            if nome == "Baseplate":
                continue
            nomes[item.get("referent") or ""] = nome
            size = props.find("Vector3[@name='size']")
            cf = props.find("CoordinateFrame[@name='CFrame']")
            if size is not None and cf is not None:
                partes[nome] = {
                    "size": [float(size.findtext(e) or 0.0) for e in ("X", "Y", "Z")],
                    "cframe": _ler_cf(cf),
                }
            for sa in item.findall("Item[@class='SurfaceAppearance']"):
                lido_sa = _ler_surface(sa, nome)
                if lido_sa is not None:
                    surface_appearances.append(lido_sa)
        elif classe == "Accessory":
            handle = item.find("Item[@class='MeshPart']")
            h_props = handle.find("Properties") if handle is not None else None
            atts = (
                [
                    att.findtext("Properties/string[@name='Name']") or ""
                    for att in handle.findall("Item[@class='Attachment']")
                ]
                if handle is not None
                else []
            )
            acessorios.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "handle": (
                        h_props.findtext("string[@name='Name']") or ""
                        if h_props is not None
                        else ""
                    ),
                    "mesh_id": _content_url(h_props, "MeshId") if h_props is not None else None,
                    "attachments": atts,
                }
            )
    for item in raiz.iter("Item"):
        classe = item.get("class")
        props = item.find("Properties")
        if props is None:
            continue
        if classe == "Motor6D":
            motores.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "part0": nomes.get(props.findtext("Ref[@name='Part0']") or "", ""),
                    "part1": nomes.get(props.findtext("Ref[@name='Part1']") or "", ""),
                    "c0": _ler_cf(props.find("CoordinateFrame[@name='C0']")),
                    "c1": _ler_cf(props.find("CoordinateFrame[@name='C1']")),
                }
            )
        elif classe == "KeyframeSequence":
            chaves = []
            for keyframe in item.findall("Item[@class='Keyframe']"):
                poses = []
                for pose in keyframe.findall(".//Item[@class='Pose']"):
                    cf = pose.find("Properties/CoordinateFrame[@name='CFrame']")
                    poses.append(
                        {
                            "osso": pose.findtext("Properties/string[@name='Name']") or "",
                            "cframe": (
                                [float(cf.findtext(e) or 0.0) for e in ("X", "Y", "Z")]
                                + [
                                    float(cf.findtext(f"R{i}{j}") or 0.0)
                                    for i in range(3)
                                    for j in range(3)
                                ]
                                if cf is not None
                                else []
                            ),
                        }
                    )
                chaves.append(
                    {
                        "tempo": float(
                            keyframe.findtext("Properties/float[@name='Time']") or 0.0
                        ),
                        "poses": poses,
                    }
                )
            clipes.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "loop": (props.findtext("bool[@name='Loop']") or "false") == "true",
                    "priority": int(props.findtext("token[@name='Priority']") or 0),
                    "chaves": chaves,
                }
            )
    return {
        "partes": partes,
        "motores": motores,
        "clipes": clipes,
        "surface_appearances": surface_appearances,
        "acessorios": acessorios,
    }
