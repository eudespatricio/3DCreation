"""Motor geometrico Smart-Fit (camada L3 fachada publica).

Reexporta a API matematica pura (``smart_fit_math``), contato BVH e
``SURFACE_DEFORM`` (``smart_fit_contato``) e oclusao/grip (``smart_fit_oclusao_grip``),
adicionando auto-deteccao de corpo na cena, skinning cross-asset e despachante JSON-driven.
"""

from __future__ import annotations

import os
import sys
from typing import Any

if __package__:
    from .smart_fit_armadura import (  # noqa: F401
        filtrar_pares_lado_lr, ossos_permitidos_parte, posicionar_botas_anatomico, posicionar_calcas_anatomico,
        posicionar_luvas_anatomico, posicionar_peitoral_anatomico, sign_lado_esquerdo_rig,
    )
    from .smart_fit_contato import (  # noqa: F401
        HAS_BPY, BVHTree, Euler, Matrix, Vector, _amostrar_vertices_mundo, _aplicar_identidade_peca,
        _aplicar_surface_deform_cage, _bvh_mundo, _detectar_esqueleto_rig, _exigir_bpy, _importar_corpo_glb,
        _limites_corpo_e_rig, _limpar_import_corpo, _limpar_topologia_smart_fit, _mover_objeto_mundo,
        _nao_manifold_bmesh, _peca_envolve_corpo_xy, _resolver_caminho_corpo_glb, bmesh, bpy,
        conformar_anatomico, encaixar_contato_bvh, posicionar_e_limpar_capa, posicionar_ombreiras_anatomico,
    )
    from .smart_fit_elmo import posicionar_e_moldar_elmo  # noqa: F401
    from .smart_fit_math import (  # noqa: F401
        FOLGA_CONTATO_PADRAO_M, _add, _as_vec3, _canonicalizar_eixo, _dot, _norm, _normalize, _pca_3x3,
        _scale, _sub, calcular_angulos_punho_cilindrico, calcular_deslocamento_contato, calcular_pca_cilindro,
    )
    from .smart_fit_oclusao_grip import (  # noqa: F401
        _extrair_loops_borda, _preencher_loop_fan, auto_grip_cilindrico, conformar_punho_ao_cabo, recortar_oclusao_interna,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_armadura import (  # noqa: F401
        filtrar_pares_lado_lr, ossos_permitidos_parte, posicionar_botas_anatomico, posicionar_calcas_anatomico,
        posicionar_luvas_anatomico, posicionar_peitoral_anatomico, sign_lado_esquerdo_rig,
    )
    from smart_fit_contato import (  # noqa: F401
        HAS_BPY, BVHTree, Euler, Matrix, Vector, _amostrar_vertices_mundo, _aplicar_identidade_peca,
        _aplicar_surface_deform_cage, _bvh_mundo, _detectar_esqueleto_rig, _exigir_bpy, _importar_corpo_glb,
        _limites_corpo_e_rig, _limpar_import_corpo, _limpar_topologia_smart_fit, _mover_objeto_mundo,
        _nao_manifold_bmesh, _peca_envolve_corpo_xy, _resolver_caminho_corpo_glb, bmesh, bpy,
        conformar_anatomico, encaixar_contato_bvh, posicionar_e_limpar_capa, posicionar_ombreiras_anatomico,
    )
    from smart_fit_elmo import posicionar_e_moldar_elmo  # noqa: F401
    from smart_fit_math import (  # noqa: F401
        FOLGA_CONTATO_PADRAO_M, _add, _as_vec3, _canonicalizar_eixo, _dot, _norm, _normalize, _pca_3x3,
        _scale, _sub, calcular_angulos_punho_cilindrico, calcular_deslocamento_contato, calcular_pca_cilindro,
    )
    from smart_fit_oclusao_grip import (  # noqa: F401
        _extrair_loops_borda, _preencher_loop_fan, auto_grip_cilindrico, conformar_punho_ao_cabo, recortar_oclusao_interna,
    )

_aplicar_identidade_obj = _aplicar_identidade_peca

__all__ = [
    "HAS_BPY", "FOLGA_CONTATO_PADRAO_M", "calcular_pca_cilindro",
    "calcular_angulos_punho_cilindrico", "calcular_deslocamento_contato",
    "encaixar_contato_bvh", "conformar_anatomico", "posicionar_e_limpar_capa",
    "posicionar_ombreiras_anatomico", "posicionar_e_moldar_elmo",
    "posicionar_peitoral_anatomico", "posicionar_calcas_anatomico",
    "posicionar_botas_anatomico", "posicionar_luvas_anatomico",
    "recortar_oclusao_interna", "auto_grip_cilindrico", "conformar_punho_ao_cabo", "aplicar_smart_fit_job",
]

_PREFIXOS_EXCLUIDOS = ("_", "UCX_", "UBX_", "USP_", "UCP_", "SmartFit", "Cage")
_SUFIXOS_EXCLUIDOS = ("_high", "_low", "_cage", "_col", "_lod0", "_lod1", "_lod2", "_lod3")
_TOKENS_HELPER = ("cage", "collider", "colisor", "helper", "gizmo", "camera", "proxy")
_TOKENS_EQUIP = (
    "armor", "chestplate", "peitoral", "elmo", "helmet", "luva", "glove", "bota", "boot",
    "escudo", "shield", "espada", "sword", "arma", "weapon", "placa", "stage", "floor",
    "ground", "pedestal", "pauldron", "cape", "cloak", "gauntlet", "greave", "belt",
    "buckle", "cuirass", "prop",
)
_TOKENS_CORPO_EXATOS = {
    "herobody", "template_body", "basebody", "humanbody", "characterbody",
    "body", "corpo", "human", "humano",
}
_TOKENS_CORPO = ("body", "corpo", "human", "humano", "mannequin", "avatar", "character", "personagem")


def _resolver_objeto_cena(ref: Any):
    if ref is None or not isinstance(ref, str):
        return ref
    return bpy.data.objects.get(ref)


def _detectar_corpo_cena(peca_obj=None, rig_obj=None):
    """Detecta automaticamente uma malha de corpo na cena quando ``corpo_obj`` nao e informado."""
    if not HAS_BPY or bpy is None:
        return None
    melhor_obj, melhor_score = None, -1.0
    for obj in bpy.data.objects:
        if obj is None or obj is peca_obj or getattr(obj, "type", None) != "MESH":
            continue
        data = getattr(obj, "data", None)
        if data is None or len(getattr(data, "vertices", ())) == 0:
            continue
        nome = str(getattr(obj, "name", ""))
        nome_low = nome.lower()
        if nome.startswith(_PREFIXOS_EXCLUIDOS) or nome_low.endswith(_SUFIXOS_EXCLUIDOS):
            continue
        if any(tok in nome_low for tok in _TOKENS_HELPER):
            continue
        if any(tok in nome_low for tok in _TOKENS_EQUIP) and nome_low not in _TOKENS_CORPO_EXATOS:
            continue

        has_body_token, score = False, 0.0
        if nome_low in _TOKENS_CORPO_EXATOS or "herobody" in nome_low or "template_body" in nome_low:
            score, has_body_token = 100.0, True
        elif any(tok in nome_low for tok in _TOKENS_CORPO):
            score, has_body_token = 50.0, True
        is_rig_child = rig_obj is not None and (
            obj.parent is rig_obj
            or any(getattr(m, "type", None) == "ARMATURE" and getattr(m, "object", None) is rig_obj for m in getattr(obj, "modifiers", ()))
        )
        if not has_body_token and not is_rig_child:
            continue

        mw = obj.matrix_world
        cantos = [mw @ Vector(c) for c in obj.bound_box]
        z_span = max(c.z for c in cantos) - min(c.z for c in cantos)
        diag = (
            Vector((max(c.x for c in cantos), max(c.y for c in cantos), max(c.z for c in cantos)))
            - Vector((min(c.x for c in cantos), min(c.y for c in cantos), min(c.z for c in cantos)))
        ).length
        if is_rig_child:
            score += 25.0 if (has_body_token or diag >= 0.9) else 24.0
        if score < 25.0:
            continue
        score += z_span * 0.1 + diag * 0.01
        if score > melhor_score:
            melhor_score, melhor_obj = score, obj
    return melhor_obj


def _dist_seg(p: Vector, a: Vector, b: Vector) -> float:
    ab = b - a
    c2 = ab.length_squared
    if c2 <= 1e-12:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / c2))
    return (p - (a + ab * t)).length


def _top4_norm(pares: list[tuple[str, float]]) -> list[tuple[str, float]]:
    filtrados = sorted(((n, float(w)) for n, w in pares if w > 1e-6), key=lambda x: x[1], reverse=True)[:4]
    soma = sum(w for _, w in filtrados)
    return [(n, w / soma) for n, w in filtrados] if soma > 1e-8 else []


def _transferir_pesos_cross_asset(
    obj, corpo_obj, corpo_rig, *, parte: str = "", podar_rig: bool = True,
) -> dict[str, Any]:
    """Transfere pesos do corpo para a peca, filtra subconjunto valido e poda rig para G6."""
    _aplicar_identidade_peca(obj)
    esq_detectado = _detectar_esqueleto_rig(corpo_rig)
    bones_rig = {b.name for b in corpo_rig.data.bones}
    permitidos = ossos_permitidos_parte(parte, bones_rig)
    sign_l = sign_lado_esquerdo_rig(corpo_rig)

    obj.vertex_groups.clear()
    for mod in list(obj.modifiers):
        if mod.type == "ARMATURE":
            obj.modifiers.remove(mod)

    if len(corpo_obj.vertex_groups) > 0:
        mod = obj.modifiers.new(name="SmartFitDataTransfer", type="DATA_TRANSFER")
        mod.object, mod.use_vert_data = corpo_obj, True
        mod.data_types_verts = {"VGROUP_WEIGHTS"}
        mod.vert_mapping = "POLYINTERP_NEAREST"
        mod.layers_vgroup_select_src, mod.layers_vgroup_select_dst = "ALL", "NAME"
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.datalayout_transfer(modifier=mod.name)
        bpy.ops.object.modifier_apply(modifier=mod.name)
        obj.select_set(False)

    for vg in list(obj.vertex_groups):
        if vg.name not in permitidos:
            obj.vertex_groups.remove(vg)

    vgs = {vg.name: vg for vg in obj.vertex_groups}
    for bname in sorted(permitidos):
        vgs.setdefault(bname, obj.vertex_groups.new(name=bname))
    idx_para_nome = {vg.index: vg.name for vg in obj.vertex_groups}

    mw_r = corpo_rig.matrix_world
    segs = [(b.name, mw_r @ b.head_local, mw_r @ b.tail_local) for b in corpo_rig.data.bones if b.name in permitidos]

    if parte == "capa" and "Cape" in permitidos and obj.data.vertices:
        zs = [v.co.z for v in obj.data.vertices]
        z_top, span = max(zs), max(max(zs) - min(zs), 0.25)
        chest_b = next((n for n in ("Chest", "UpperTorso") if n in permitidos), None)
        spine_b = next((n for n in ("Spine", "Spine1") if n in permitidos), None)
        for v in obj.data.vertices:
            for g in list(v.groups):
                if g.group in idx_para_nome:
                    vgs[idx_para_nome[g.group]].remove([v.index])
            t = max(0.0, min(1.0, (z_top - v.co.z) / span))
            pares: list[tuple[str, float]] = []
            if chest_b:
                if t <= 0.10:
                    w_chest, w_cape, w_sp = 0.92, 0.08, 0.0
                elif t < 0.45:
                    s = (t - 0.10) / 0.35
                    w_sp = (0.10 * s * (1.0 - s)) if spine_b else 0.0
                    w_chest = 0.92 * (1.0 - s) + 0.10 * s
                    w_cape = max(0.0, 1.0 - w_chest - w_sp)
                else:
                    w_cape = 0.88 + 0.12 * ((t - 0.45) / 0.55)
                    w_chest, w_sp = 1.0 - w_cape, 0.0
                pares.extend([("Cape", w_cape), (chest_b, w_chest)])
                if spine_b and w_sp > 1e-4:
                    pares.append((spine_b, w_sp))
            else:
                pares.append(("Cape", 1.0))
            for bn, wb in _top4_norm(pares):
                vgs[bn].add([v.index], wb, "REPLACE")
    else:
        mw_c = corpo_obj.matrix_world
        c_xs = [(mw_c @ v.co).x for v in corpo_obj.data.vertices] if corpo_obj.data.vertices else []
        body_cx = 0.5 * (min(c_xs) + max(c_xs)) if c_xs else 0.0
        for v in obj.data.vertices:
            pares = [(idx_para_nome[g.group], float(g.weight)) for g in v.groups if g.group in idx_para_nome and g.weight > 1e-6]
            pares = filtrar_pares_lado_lr(parte, v.co.x, body_cx, pares, sign_l=sign_l)
            if not pares and segs:
                cands_s = filtrar_pares_lado_lr(parte, v.co.x, body_cx, segs, sign_l=sign_l) or segs
                cands = sorted(((_dist_seg(v.co, a, b), n) for n, a, b in cands_s), key=lambda x: x[0])[:4]
                pares = [(n, 1.0 / ((d + 0.01) ** 4)) for d, n in cands]
            for g in list(v.groups):
                if g.group in idx_para_nome:
                    vgs[idx_para_nome[g.group]].remove([v.index])
            for bn, wb in _top4_norm(pares):
                vgs[bn].add([v.index], wb, "REPLACE")

        if parte == "ombreiras" and obj.data.vertices:
            chest_fb = next((n for n in ("Chest", "UpperTorso") if n in permitidos), None)
            min_dom = max(1, int(0.01 * len(obj.data.vertices)) + 1)
            for lado, pfx in (("L", "Left"), ("R", "Right")):
                ua_b = next((n for n in (f"UpperArm.{lado}", f"{pfx}UpperArm") if n in permitidos), None)
                lado_vs = [v for v in obj.data.vertices if v.co.x * (-1.0 if lado == "L" else 1.0) > 0.02]
                if ua_b is None or not lado_vs:
                    continue
                sh_b = next((n for n in (f"Shoulder.{lado}",) if n in permitidos), None)
                ua_head = mw_r @ corpo_rig.data.bones[ua_b].head_local
                lat_vs = [v for v in lado_vs if abs(v.co.x) >= 0.85 * abs(float(ua_head.x)) and v.co.z <= float(ua_head.z) + 0.08]
                if len(lat_vs) < min_dom:
                    lado_vs_ord = sorted(lado_vs, key=lambda v: abs(v.co.x), reverse=True)
                    lat_vs = lado_vs_ord[: max(min_dom, len(lado_vs_ord) // 4)]
                sec_b = sh_b or chest_fb
                for v in lat_vs:
                    for g in list(v.groups):
                        if g.group in idx_para_nome:
                            vgs[idx_para_nome[g.group]].remove([v.index])
                    if sec_b:
                        vgs[ua_b].add([v.index], 0.62, "REPLACE")
                        vgs[sec_b].add([v.index], 0.38, "REPLACE")
                    else:
                        vgs[ua_b].add([v.index], 1.0, "REPLACE")

    usados = {idx_para_nome[g.group] for v in obj.data.vertices for g in v.groups if g.weight > 1e-6 and g.group in idx_para_nome}
    for vg in list(obj.vertex_groups):
        if vg.name not in usados:
            obj.vertex_groups.remove(vg)

    keep_bones = set(usados)
    for bn in list(usados):
        cur = corpo_rig.data.bones.get(bn)
        while cur is not None:
            keep_bones.add(cur.name)
            cur = cur.parent
    if podar_rig and keep_bones:
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = corpo_rig
        corpo_rig.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        for eb in list(corpo_rig.data.edit_bones):
            if eb.name not in keep_bones:
                corpo_rig.data.edit_bones.remove(eb)
        bpy.ops.object.mode_set(mode="OBJECT")
        corpo_rig.select_set(False)

    obj.parent = corpo_rig
    obj.matrix_parent_inverse = Matrix.Identity(4)
    mod_arm = obj.modifiers.new("armature", "ARMATURE")
    mod_arm.object, mod_arm.use_vertex_groups, mod_arm.use_deform_preserve_volume = corpo_rig, True, True
    return {
        "aplicado": True, "ossos_ativos": sorted(usados), "ossos_rig": len(corpo_rig.data.bones),
        "esqueleto": esq_detectado, "vertices": len(obj.data.vertices),
    }


def _alvo_op(ref: Any, fallback: Any):
    if (isinstance(ref, str) and ref.strip()) or (ref is not None and not isinstance(ref, str)):
        return _resolver_objeto_cena(ref)
    return fallback


_POSICIONADORES_ARMADURA: dict[str, tuple[str, Any, float]] = {
    "peitoral": ("posicionar_peitoral", posicionar_peitoral_anatomico, 0.010),
    "calcas": ("posicionar_calcas", posicionar_calcas_anatomico, 0.009),
    "botas": ("posicionar_botas", posicionar_botas_anatomico, 0.008),
    "luvas": ("posicionar_luvas", posicionar_luvas_anatomico, 0.007),
}


def _registrar_op(resultados: dict[str, Any], chave: str, res: dict[str, Any]) -> None:
    resultados[chave] = res
    if res.get("aplicado"):
        resultados["operacoes"].append(chave)
        resultados["aplicado"] = True


def aplicar_smart_fit_job(obj, job: dict[str, Any], corpo_obj=None, rig_obj=None) -> dict[str, Any]:
    """Despachante JSON-driven para operacoes Smart-Fit no pipeline Blender."""
    _exigir_bpy()
    if not isinstance(job, dict):
        return {"aplicado": False, "motivo": "job_invalido"}

    item_cfg = job.get("item") if isinstance(job.get("item"), dict) else {}
    cfg = job.get("smart_fit")
    if not isinstance(cfg, dict):
        cfg = item_cfg.get("smart_fit") if isinstance(item_cfg.get("smart_fit"), dict) else None
    if cfg is None:
        chaves = (
            "encaixar_contato", "contato_bvh", "conformar_anatomico", "conformar",
            "recortar_oclusao", "recortar_oclusao_interna", "auto_grip",
            "auto_grip_cilindrico", "folga_m", "corpo_glb", "transferir_pesos",
        )
        cfg = job if any(k in job for k in chaves) else {}
    if not cfg:
        return {"aplicado": False, "operacoes": []}
    if cfg.get("ativo") is False:
        return {"aplicado": False, "operacoes": [], "motivo": "desativado"}

    parte = str(cfg.get("parte") or item_cfg.get("parte") or job.get("parte") or "").strip().lower()
    if parte == "calças":
        parte = "calcas"
    transferir_pesos = (
        bool(cfg["transferir_pesos"])
        if "transferir_pesos" in cfg
        else bool(parte in ("capa", "ombreiras", *_POSICIONADORES_ARMADURA) and (cfg.get("skinned") or item_cfg.get("skinned") or job.get("skinned")))
    )

    raw_folga = cfg.get("folga_m")
    folga_padrao = float(raw_folga) if raw_folga is not None else FOLGA_CONTATO_PADRAO_M
    rig_ref = rig_obj or _resolver_objeto_cena(cfg.get("rig")) or (
        obj.parent if obj is not None and getattr(obj.parent, "type", None) == "ARMATURE" else None
    )
    corpo_explicit = cfg.get("corpo") or cfg.get("alvo")
    corpo_ref = corpo_obj or (
        _resolver_objeto_cena(corpo_explicit) if corpo_explicit is not None else _detectar_corpo_cena(peca_obj=obj, rig_obj=rig_ref)
    )

    perfil_cfg = job.get("perfil") if isinstance(job.get("perfil"), dict) else {}
    escala_saida = float(cfg.get("escala_saida") or (perfil_cfg.get("unidades") or {}).get("escala_saida", 1.0) or 1.0)
    raw_corpo_glb = cfg.get("corpo_glb") or job.get("corpo_glb") or item_cfg.get("corpo_glb")
    import_prev: dict[str, Any] = {}
    corpo_rig_imp, corpo_glb_ausente = None, False
    if corpo_ref is None and raw_corpo_glb:
        caminho_glb = _resolver_caminho_corpo_glb(raw_corpo_glb, job)
        if caminho_glb is not None:
            corpo_ref, corpo_rig_imp, import_prev = _importar_corpo_glb(caminho_glb, escala_saida=escala_saida)
            if rig_ref is None and corpo_rig_imp is not None:
                rig_ref = corpo_rig_imp
        else:
            corpo_glb_ausente = True

    resultados: dict[str, Any] = {"aplicado": False, "operacoes": []}
    alvo_ausente, manter_rig_final = False, None
    conf_cfg = cfg.get("conformar_anatomico") or cfg.get("conformar")
    contato_cfg = cfg.get("encaixar_contato") or cfg.get("contato_bvh")
    ocl_cfg = cfg.get("recortar_oclusao") or cfg.get("recortar_oclusao_interna")
    grip_cfg = cfg.get("auto_grip") or cfg.get("auto_grip_cilindrico")

    try:
        if parte == "capa" and obj is not None and corpo_ref is not None and cfg.get("posicionar", True):
            _registrar_op(resultados, "posicionar_capa", posicionar_e_limpar_capa(
                obj, corpo_ref, rig_obj=rig_ref,
                folga_m=float(raw_folga) if raw_folga is not None else 0.025,
                manter_no_mundo=bool(transferir_pesos and rig_ref is not None),
                pivot_regra=str(item_cfg.get("pivot") or "topo"),
            ))
        elif parte == "ombreiras" and obj is not None and corpo_ref is not None and cfg.get("posicionar", True):
            sobre_paths = [p for r in (cfg.get("sobre_glbs") or ()) if (p := _resolver_caminho_corpo_glb(r, job))]
            _registrar_op(resultados, "posicionar_ombreiras", posicionar_ombreiras_anatomico(
                obj, corpo_ref, rig_obj=rig_ref,
                folga_m=float(raw_folga) if raw_folga is not None else 0.010,
                sobre_glbs=sobre_paths, folga_sobre_m=float(cfg.get("folga_sobre_m", 0.002)),
            ))
        elif parte in _POSICIONADORES_ARMADURA and obj is not None and corpo_ref is not None and cfg.get("posicionar", True):
            op_nome, fn_pos, folga_def = _POSICIONADORES_ARMADURA[parte]
            lim_l = cfg.get("limite_triangulos") or item_cfg.get("limite_triangulos") or job.get("limite_triangulos")
            sobre_p = [p for r in (cfg.get("sobre_glbs") or ()) if (p := _resolver_caminho_corpo_glb(r, job))]
            sob_p = [p for r in (cfg.get("sob_glbs") or ()) if (p := _resolver_caminho_corpo_glb(r, job))]
            kw_extra = {"sob_glbs": sob_p, "folga_sob_m": float(cfg.get("folga_sob_m", 0.0025))} if parte == "calcas" else ({"sobre_glbs": sobre_p, "folga_sobre_m": float(cfg.get("folga_sobre_m", 0.0025)), **({"limite_triangulos": int(lim_l)} if lim_l else {})} if parte == "botas" else ({"limite_triangulos": int(lim_l)} if parte == "luvas" and lim_l else {}))
            _registrar_op(resultados, op_nome, fn_pos(
                obj, corpo_ref, rig_obj=rig_ref,
                folga_m=float(raw_folga) if raw_folga is not None else folga_def, **kw_extra,
            ))
        elif parte == "elmo" and obj is not None and cfg.get("posicionar", True):
            _registrar_op(resultados, "posicionar_elmo", posicionar_e_moldar_elmo(
                obj, corpo_obj=corpo_ref, rig_obj=rig_ref,
                folga_m=float(raw_folga) if raw_folga is not None else None,
                subtipo_elmo=str(cfg.get("subtipo_elmo") or "auto"),
                cabeca_ref_m=cfg.get("cabeca_ref_m"), escala_saida=escala_saida,
                manter_pivo_socket=bool(cfg.get("manter_pivo_socket", True)),
                somente_se_fora_faixa=bool(cfg.get("auto_elmo_generico", False)),
            ))

        if contato_cfg and obj is not None and parte not in ("capa", "ombreiras", *_POSICIONADORES_ARMADURA) and "posicionar_elmo" not in resultados["operacoes"]:
            c_dict = contato_cfg if isinstance(contato_cfg, dict) else {}
            alvo = _alvo_op(c_dict.get("alvo"), corpo_ref)
            if alvo is None:
                alvo_ausente = True
            else:
                raw_fc = c_dict.get("folga_m")
                resultados["encaixar_contato"] = encaixar_contato_bvh(
                    obj, alvo, direcao=c_dict.get("direcao"),
                    folga_m=float(raw_fc) if raw_fc is not None else folga_padrao,
                )
                resultados["operacoes"].append("encaixar_contato")
                resultados["aplicado"] = True

        if conf_cfg and obj is not None and parte != "capa" and "posicionar_elmo" not in resultados["operacoes"]:
            cf_dict = conf_cfg if isinstance(conf_cfg, dict) else {}
            alvo_cf = _alvo_op(cf_dict.get("corpo") or cf_dict.get("alvo"), corpo_ref)
            if alvo_cf is None:
                alvo_ausente = True
            else:
                raw_fcf = cf_dict.get("folga_m")
                res_cf = conformar_anatomico(
                    obj, alvo_cf,
                    folga_m=float(raw_fcf) if raw_fcf is not None else folga_padrao,
                    usar_surface_deform=bool(cf_dict.get("usar_surface_deform", True)),
                )
                resultados["conformar_anatomico"] = res_cf
                if res_cf.get("aplicado"):
                    resultados["operacoes"].append("conformar_anatomico")
                    resultados["aplicado"] = True

        if ocl_cfg:
            oc_dict = ocl_cfg if isinstance(ocl_cfg, dict) else {}
            alvo_corpo = _alvo_op(oc_dict.get("corpo"), corpo_ref or obj)
            raw_cob = oc_dict.get("pecas_cobertura") or oc_dict.get("coberturas") or []
            cob_list = raw_cob if isinstance(raw_cob, (list, tuple)) else [raw_cob]
            coberturas = [c for c in (_resolver_objeto_cena(x) for x in cob_list) if c is not None]
            if not coberturas and corpo_ref is not None and obj is not None and obj is not corpo_ref:
                coberturas = [obj]
            if alvo_corpo is not None and coberturas:
                resultados["recortar_oclusao"] = recortar_oclusao_interna(
                    alvo_corpo, coberturas,
                    dist_max_m=float(oc_dict.get("dist_max_m", 0.035)),
                    limiar_cobertura=float(oc_dict.get("limiar_cobertura", 0.85)),
                )
                resultados["operacoes"].append("recortar_oclusao")
                resultados["aplicado"] = True

        if grip_cfg and obj is not None:
            g_dict = grip_cfg if isinstance(grip_cfg, dict) else {}
            frac = tuple(g_dict.get("fracao_cabo") or (0.05, 0.35))
            res_g = auto_grip_cilindrico(obj, fracao_cabo=(float(frac[0]), float(frac[1])))
            resultados["auto_grip"] = res_g
            resultados["operacoes"].append("auto_grip")
            resultados["aplicado"] = True
            if rig_ref is not None and bool(g_dict.get("aplicar_no_rig", True)):
                resultados["conformar_punho"] = conformar_punho_ao_cabo(rig_ref, lado=str(g_dict.get("lado") or "R"), grip_info=res_g)
                resultados["operacoes"].append("conformar_punho")

        if transferir_pesos and obj is not None and corpo_ref is not None and rig_ref is not None:
            outros_no_rig = any(
                o is not obj and o is not corpo_ref and o.type == "MESH"
                and (o.parent is rig_ref or any(m.type == "ARMATURE" and m.object is rig_ref for m in o.modifiers))
                for o in bpy.data.objects
            )
            rig_tem_corpo = corpo_rig_imp is None and (
                corpo_ref.parent is rig_ref or any(m.type == "ARMATURE" and m.object is rig_ref for m in corpo_ref.modifiers)
            )
            res_pesos = _transferir_pesos_cross_asset(
                obj, corpo_ref, rig_ref, parte=parte,
                podar_rig=(rig_ref is corpo_rig_imp) or (not outros_no_rig and not rig_tem_corpo),
            )
            resultados["transferir_pesos"] = res_pesos
            if res_pesos.get("esqueleto"):
                resultados["esqueleto"] = res_pesos["esqueleto"]
            resultados["operacoes"].append("transferir_pesos")
            resultados["aplicado"] = True
            manter_rig_final = rig_ref
    finally:
        if import_prev:
            _limpar_import_corpo(import_prev, obj_peca=obj, manter_rig=manter_rig_final)

    if not resultados["aplicado"] and not cfg.get("auto_elmo_generico") and (conf_cfg or contato_cfg or raw_corpo_glb) and (corpo_ref is None or alvo_ausente):
        resultados["motivo"] = "corpo_glb_nao_encontrado" if corpo_glb_ausente else "corpo_nao_encontrado"
    return resultados
