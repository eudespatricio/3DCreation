"""Regras de origem externa de spec: MakeHuman (B18-B21), base_externa (B22) e animacoes MoCap (I7/I12/B14/B22)."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .errors import erro_input_tampered, erro_path


def validar_makehuman_item(
    item: dict,
    iid: str,
    parte: str | None,
    perfil: dict,
    erros: list[dict],
) -> None:
    mh_cabelo = item.get("makehuman_cabelo")
    raw_origem = str(item.get("origem") or "").strip()
    eh_mh_uri = raw_origem.startswith("makehuman://")
    if (mh_cabelo or eh_mh_uri) and item.get("rota") not in ("mesh", "template"):
        erros.append(
            {
                "id": iid,
                "regra": "B18",
                "mensagem": "makehuman_cabelo / origem makehuman:// so sao suportados nas rotas mesh e template",
            }
        )
    if eh_mh_uri:
        uri_corpo = raw_origem[len("makehuman://"):].strip("/")
        eh_hair = uri_corpo.startswith("hair/")
        eh_clothes = uri_corpo.startswith("clothes/")
        if parte == "cabelo":
            estilo_uri = uri_corpo[len("hair/"):].strip("/") if eh_hair else uri_corpo
            if (
                not uri_corpo
                or uri_corpo == "hair"
                or not eh_hair
                or "/" in estilo_uri
                or not estilo_uri
            ):
                erros.append(
                    {
                        "id": iid,
                        "regra": "B21",
                        "mensagem": f"origem MakeHuman invalida: '{raw_origem}' (esperado makehuman://hair/<estilo>)",
                    }
                )
        else:
            item_uri = (
                uri_corpo[len("clothes/"):].strip("/")
                if eh_clothes
                else (uri_corpo[len("hair/"):].strip("/") if eh_hair else uri_corpo)
            )
            if (
                not uri_corpo
                or uri_corpo in ("hair", "clothes")
                or not (eh_hair or eh_clothes)
                or not item_uri
            ):
                erros.append(
                    {
                        "id": iid,
                        "regra": "B21",
                        "mensagem": (
                            f"origem MakeHuman invalida: '{raw_origem}' "
                            "(esperado makehuman://clothes/<peca> ou makehuman://hair/<estilo>)"
                        ),
                    }
                )
    if mh_cabelo and parte and parte not in ("cabelo", "corpo"):
        erros.append(
            {
                "id": iid,
                "regra": "B19",
                "mensagem": f"makehuman_cabelo exige parte 'cabelo' ou 'corpo' (recebeu '{parte}')",
            }
        )
    if eh_mh_uri:
        uri_corpo_clean = raw_origem[len("makehuman://"):].strip("/")
        if uri_corpo_clean.startswith("hair/"):
            if (
                (parte and parte not in ("cabelo", "corpo"))
                or (item.get("tipo") == "personagem_humanoide" and parte != "cabelo")
            ):
                erros.append(
                    {
                        "id": iid,
                        "regra": "B19",
                        "mensagem": f"origem MakeHuman '{raw_origem}' exige parte 'cabelo' (ou prop_estatico)",
                    }
                )
        elif uri_corpo_clean.startswith("clothes/"):
            partes_roupa_validas = (
                "elmo",
                "peitoral",
                "ombreiras",
                "luvas",
                "calcas",
                "botas",
                "escudo",
                "capa",
            )
            if not parte or parte not in partes_roupa_validas:
                erros.append(
                    {
                        "id": iid,
                        "regra": "B19",
                        "mensagem": (
                            f"origem MakeHuman '{raw_origem}' exige parte de armadura/vestuario "
                            f"({', '.join(partes_roupa_validas)})"
                        ),
                    }
                )
    if mh_cabelo and (parte == "corpo" or (item.get("tipo") == "personagem_humanoide" and parte != "cabelo")):
        materiais_max = int((perfil.get("validacao") or {}).get("materiais_max") or 8)
        if materiais_max < 2:
            erros.append(
                {
                    "id": iid,
                    "regra": "B20",
                    "mensagem": (
                        f"perfil '{perfil.get('perfil')}' limita materiais_max={materiais_max}; "
                        "use item separado com parte: 'cabelo' no osso Head/HatAttachment"
                    ),
                }
            )


def validar_requisicao_externa(doc: dict, erros: list[dict]) -> None:
    req = doc.get("requisicao")
    if isinstance(req, dict) and req.get("isolamento") == "estrito" and "base_externa" not in req:
        for item in doc["lote"]:
            item_orig = str(item.get("origem") or "").strip()
            if item_orig and not item_orig.startswith("makehuman://"):
                raise erro_input_tampered(
                    f"item '{item.get('id')}' referencia origem externa nao selada '{item_orig}' "
                    "sem bloco requisicao.base_externa sob isolamento estrito",
                    id=item.get("id"),
                    origem=item_orig,
                    regra="B22",
                )
    if isinstance(req, dict) and "base_externa" in req:
        base_ext = req["base_externa"]
        if isinstance(base_ext, dict):
            origem_raw = str(base_ext.get("origem", "")).strip()
            p = Path(origem_raw).expanduser()
            if not p.is_file():
                raise erro_input_tampered(
                    f"base externa declarada inexistente: {origem_raw}",
                    origem=origem_raw,
                    regra="B22",
                )
            from .canonical import sha256_arquivo

            hash_real = sha256_arquivo(p).removeprefix("sha256:").lower()
            hash_esperado = str(base_ext.get("sha256", "")).removeprefix("sha256:").lower()
            if hash_real != hash_esperado:
                raise erro_input_tampered(
                    f"base externa adulterada ou divergente do hash registrado: esperado {hash_esperado}, obtido {hash_real}",
                    origem=origem_raw,
                    esperado=hash_esperado,
                    obtido=hash_real,
                    regra="B22",
                )
            isolamento = str(req.get("isolamento", "padrao")).strip()
            p_res = p.resolve(strict=False)
            for item in doc.get("lote") or []:
                item_orig = str(item.get("origem") or "").strip()
                if not item_orig or "://" in item_orig:
                    continue
                item_p = Path(item_orig).expanduser().resolve(strict=False)
                if item_p == p_res:
                    if "tipo" in base_ext and base_ext["tipo"] != item.get("tipo"):
                        erros.append(
                            {
                                "id": item.get("id"),
                                "regra": "B22",
                                "mensagem": (
                                    f"tipo do item '{item.get('tipo')}' diverge do tipo da "
                                    f"base_externa '{base_ext['tipo']}'"
                                ),
                            }
                        )
                elif isolamento == "estrito":
                    raise erro_input_tampered(
                        f"item '{item.get('id')}' referencia origem externa nao selada '{item_orig}' fora de base_externa sob isolamento estrito",
                        id=item.get("id"),
                        origem=item_orig,
                        base_externa=origem_raw,
                        regra="B22",
                    )


def _caminho_proibido_i12(bruto: str) -> bool:
    return (
        bruto == "/mnt"
        or bruto.startswith("/mnt/")
        or "\\\\wsl" in bruto.lower()
        or bruto.startswith("\\\\")
        or bruto.startswith("//")
    )


def validar_animacoes_item(
    item: dict,
    iid: str,
    doc: dict,
    erros: list[dict],
) -> None:
    """Valida entradas `item.animacoes[]` (B14, I12, faixa_s, B22 sha256/estrito e I7 licenca)."""
    anims = item.get("animacoes")
    if not isinstance(anims, list) or not anims:
        return

    tem_rig = bool(
        item.get("auto_rig")
        or str((item.get("rig") or {}).get("modo") or "") in ("motor6d", "skinned")
    )
    if not tem_rig:
        erros.append(
            {
                "id": iid,
                "regra": "B14",
                "mensagem": "animacoes exige auto_rig ou rig.modo ('motor6d'/'skinned'): sem rig nao ha o que animar",
            }
        )

    isolamento = str((doc.get("requisicao") or {}).get("isolamento") or "padrao").strip()
    from .canonical import sha256_arquivo
    from .motion_clip import validar_licenca_animacao

    nomes_vistos: set[str] = set()
    for anim in anims:
        if not isinstance(anim, dict):
            continue
        nome_a = str(anim.get("nome") or "").strip()
        if nome_a in nomes_vistos:
            erros.append(
                {
                    "id": iid,
                    "regra": "B14",
                    "mensagem": f"animacao duplicada no item: '{nome_a}'",
                }
            )
        nomes_vistos.add(nome_a)

        formato = str(anim.get("formato") or "keyframe").strip().lower()
        faixa = anim.get("faixa_s")
        if faixa is not None:
            if (
                not isinstance(faixa, list)
                or len(faixa) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) for v in faixa)
                or float(faixa[0]) < 0.0
                or float(faixa[1]) <= float(faixa[0])
            ):
                erros.append(
                    {
                        "id": iid,
                        "regra": "B14",
                        "mensagem": f"animacao '{nome_a}': faixa_s invalida {faixa!r} (exige 0 <= inicio < fim)",
                    }
                )

        if anim.get("licenca") is not None:
            validar_licenca_animacao(anim["licenca"])

        origem = str(anim.get("origem") or "").strip()
        if formato in ("bvh", "motion_clip") and not origem:
            erros.append(
                {
                    "id": iid,
                    "regra": "B3",
                    "mensagem": f"animacao '{nome_a}' com formato '{formato}' exige 'origem'",
                }
            )
            continue
        if not origem:
            continue

        if _caminho_proibido_i12(origem):
            raise erro_path(
                f"animacao '{nome_a}' aponta para caminho proibido por I12: {origem}. Use ext4 sob /home.",
                id=iid,
                animacao=nome_a,
                campo="animacoes.origem",
                regra="I12",
            )

        sha_esp = str(anim.get("sha256") or "").strip()
        if isolamento == "estrito" and not sha_esp:
            raise erro_input_tampered(
                f"animacao '{nome_a}' referencia origem externa '{origem}' sem 'sha256' sob isolamento estrito",
                id=iid,
                animacao=nome_a,
                origem=origem,
                regra="B22",
            )

        p = Path(origem).expanduser()
        if not p.is_file():
            if sha_esp or isolamento == "estrito":
                raise erro_input_tampered(
                    f"origem de animacao '{nome_a}' inexistente: {origem}",
                    id=iid,
                    animacao=nome_a,
                    origem=origem,
                    regra="B22",
                )
            erros.append(
                {
                    "id": iid,
                    "regra": "B3",
                    "mensagem": f"origem de animacao '{nome_a}' inexistente: {p}",
                }
            )
            continue

        if formato == "bvh" and p.suffix.lower() != ".bvh":
            erros.append(
                {
                    "id": iid,
                    "regra": "B3",
                    "mensagem": f"animacao '{nome_a}' formato 'bvh' exige extensao .bvh (recebido '{p.suffix}')",
                }
            )
        elif formato == "motion_clip" and p.suffix.lower() != ".json":
            erros.append(
                {
                    "id": iid,
                    "regra": "B3",
                    "mensagem": f"animacao '{nome_a}' formato 'motion_clip' exige extensao .json (recebido '{p.suffix}')",
                }
            )

        if sha_esp:
            esp = sha_esp.removeprefix("sha256:").lower()
            real = sha256_arquivo(p).removeprefix("sha256:").lower()
            if real != esp:
                raise erro_input_tampered(
                    f"origem de animacao '{nome_a}' adulterada ou divergente do hash: esperado {esp}, obtido {real}",
                    id=iid,
                    animacao=nome_a,
                    origem=origem,
                    esperado=esp,
                    obtido=real,
                    regra="B22",
                )

        if formato == "motion_clip" and p.suffix.lower() == ".json":
            try:
                clip_doc = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                erros.append(
                    {
                        "id": iid,
                        "regra": "B3",
                        "mensagem": f"motion_clip '{nome_a}' ilegivel ({p}): {exc}",
                    }
                )
                continue
            if isinstance(clip_doc, dict) and isinstance(clip_doc.get("proveniencia"), dict):
                prov = clip_doc["proveniencia"]
                validar_licenca_animacao(prov.get("licenca"), extrator=prov.get("extrator"))


def validar_texturas_auxiliares_item(item: dict, iid: str, erros: list[dict]) -> None:
    """Valida existencia e I12 para caminhos opcionais de textura/vistas/closeups do item."""
    pares: list[tuple[str, str]] = []
    for campo in ("origem_textura", "vista_back", "emissive_hint"):
        val = item.get(campo)
        if isinstance(val, str) and val.strip():
            pares.append((campo, val.strip()))
    for campo_map in ("vistas_ortograficas", "closeups"):
        mapa = item.get(campo_map)
        if isinstance(mapa, dict):
            for k, val in mapa.items():
                if isinstance(val, str) and val.strip():
                    pares.append((f"{campo_map}.{k}", val.strip()))

    for nome_campo, caminho_raw in pares:
        if _caminho_proibido_i12(caminho_raw):
            erros.append(
                {
                    "id": iid,
                    "regra": "I12",
                    "mensagem": f"{nome_campo} aponta para caminho proibido por I12: {caminho_raw}",
                }
            )
            continue
        p = Path(caminho_raw).expanduser()
        if not p.is_file():
            erros.append(
                {
                    "id": iid,
                    "regra": "B3",
                    "mensagem": f"{nome_campo} inexistente: {p}",
                }
            )
