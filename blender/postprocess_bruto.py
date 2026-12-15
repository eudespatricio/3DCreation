"""Camada L3 de postprocess: preparo de esquemas bruto-extrude e bruto-arquivo."""

from __future__ import annotations

from array import array
import inspect
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

if __package__:
    from . import autorig, bake_pbr, extrude_2d, organic_sculpt
    from . import bake_pbr_config as _bake_cfg
    from . import kitbash_weld_helper as _kbw
    from . import postprocess_canon as _pc
    from . import postprocess_normals_uv as _nuv
    from . import postprocess_repair as _rp
    from . import postprocess_uv_boost as _uvb
    from .postprocess_canon import _alinhar_frente_humanoide, canonicalizar
    from .postprocess_normals_uv import aplicar_weighted_normal, suavizar_por_angulo
    from .postprocess_repair import reparar_malha
    from .postprocess_scene import (
        TIPOS_ORGANICOS, _aplicar_transformes, _detectar_esqueleto_pelos_ossos,
        _resolver_opcional_bruto, criar_armadura, importar_fonte, malha_triangulada,
        objetos_colisao_ucx, unir_malhas,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import autorig
    import bake_pbr
    import bake_pbr_config as _bake_cfg
    import extrude_2d
    import kitbash_weld_helper as _kbw
    import organic_sculpt
    import postprocess_canon as _pc
    import postprocess_normals_uv as _nuv
    import postprocess_repair as _rp
    import postprocess_uv_boost as _uvb
    from postprocess_canon import _alinhar_frente_humanoide, canonicalizar
    from postprocess_normals_uv import aplicar_weighted_normal, suavizar_por_angulo
    from postprocess_repair import reparar_malha
    from postprocess_scene import (
        TIPOS_ORGANICOS, _aplicar_transformes, _detectar_esqueleto_pelos_ossos,
        _resolver_opcional_bruto, criar_armadura, importar_fonte, malha_triangulada,
        objetos_colisao_ucx, unir_malhas,
    )


def _chamar_compat(fn, *args, **kwargs):
    """Chama ``fn`` repassando apenas kwargs aceitos por sua assinatura (compat mocks 1/2-arg)."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)
    aceitos = {
        k: v
        for k, v in kwargs.items()
        if (p := params.get(k)) is not None
        and p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return fn(*args, **aceitos)


def _uv_densidade_extrema(obj, limiar: float = 950.0) -> bool:
    """Detecta razao extrema de densidade texel (G3) ou UV colapsada antes do export."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return False
    me = obj.data
    if not me.uv_layers or not me.loops:
        return False
    uv_act = me.uv_layers.active or me.uv_layers[0]
    buf = array("f", [0.0] * (len(me.loops) * 2))
    uv_act.data.foreach_get("uv", buf)
    r_min, r_max, col = _uvb._metricas_densidade_uv_buf(me, buf, None)
    return bool(col > 0 or (r_max > 0.0 and (r_min <= 0.0 or (r_max / r_min) > limiar)))


def _resolver_marcar_sharp(cfg_suav: dict) -> bool:
    if "marcar_sharp" in cfg_suav and cfg_suav["marcar_sharp"] is not None:
        return bool(cfg_suav["marcar_sharp"])
    return not (bool(cfg_suav.get("eh_organico", False)) and not bool(cfg_suav.get("weighted_normals", False)))


def _sincronizar_flag_sem_sharp(obj, marcar_sharp: bool) -> None:
    """Propaga opt-out de sharp edges no objeto e na malha para reparo/LOD pos-escala."""
    for alvo in (obj, getattr(obj, "data", None)):
        if alvo is None or not hasattr(alvo, "__setitem__"):
            continue
        if marcar_sharp:
            if hasattr(alvo, "__contains__") and "_forge3d_sem_sharp" in alvo:
                del alvo["_forge3d_sem_sharp"]
        else:
            alvo["_forge3d_sem_sharp"] = 1


def _aplicar_corrective_smooth_organico(
    obj, *, iteracoes: int = 2, fator: float = 0.30, proteger_rosto: bool = False
) -> dict:
    """Relaxa facetas pos-decimate via LENGTH_WEIGHTED sem encolher silhueta antes do bake."""
    vg_cs_name: str | None = None
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None or not obj.data.vertices:
        return {"aplicado": False, "iteracoes": 0, "rosto_protegido": False}
    if not hasattr(obj, "modifiers") or not hasattr(bpy, "ops"):
        return {"aplicado": False, "iteracoes": 0, "rosto_protegido": False}
    iters = max(1, min(int(iteracoes), 12))
    fac = max(0.05, min(float(fator), 1.0))
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    if getattr(obj, "mode", "OBJECT") != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    backup = obj.data.copy()
    try:
        if proteger_rosto and hasattr(obj, "vertex_groups"):
            coords = [obj.matrix_world @ v.co for v in obj.data.vertices]
            z_min = min(c.z for c in coords)
            h = max(c.z for c in coords) - z_min
            if h > 1e-6:
                vg_temp = obj.vertex_groups.new(name="forge3d_csmooth_peso")
                vg_cs_name = vg_temp.name
                baixo, alto = [], []
                for v, co in zip(obj.data.vertices, coords):
                    tz = (co.z - z_min) / h
                    if tz <= 0.78:
                        baixo.append(v.index)
                    elif tz >= 0.84:
                        alto.append(v.index)
                    else:
                        vg_temp.add([v.index], 1.0 - 0.75 * ((tz - 0.78) / 0.06), "REPLACE")
                if baixo:
                    vg_temp.add(baixo, 1.0, "REPLACE")
                if alto:
                    vg_temp.add(alto, 0.25, "REPLACE")
        mod = obj.modifiers.new(name="Forge3DCorrectiveSmoothLow", type="CORRECTIVE_SMOOTH")
        if hasattr(mod, "smooth_type"):
            mod.smooth_type = "LENGTH_WEIGHTED"
        mod.factor = fac
        mod.iterations = iters
        if hasattr(mod, "use_only_smooth"):
            mod.use_only_smooth = True
        if hasattr(mod, "use_pin_boundary"):
            mod.use_pin_boundary = True
        if vg_cs_name is not None and hasattr(mod, "vertex_group"):
            mod.vertex_group = vg_cs_name
        bpy.ops.object.modifier_apply(modifier=mod.name)
        if len(obj.data.vertices) < 4 or len(obj.data.polygons) < 4:
            raise RuntimeError("corrective_smooth_low zerou malha")
        obj.data.update()
        bpy.data.meshes.remove(backup)
        return {
            "aplicado": True,
            "modo": "corrective_smooth_length_weighted",
            "iteracoes": iters,
            "fator": fac,
            "rosto_protegido": bool(vg_cs_name is not None),
        }
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        print(f"[postprocess] aviso corrective_smooth low em {obj.name}: {exc}", file=sys.stderr)
        antiga = obj.data
        obj.data = backup
        if antiga is not None and antiga.users == 0:
            bpy.data.meshes.remove(antiga)
        return {
            "aplicado": False,
            "modo": "corrective_smooth_falhou",
            "iteracoes": 0,
            "erro": str(exc),
            "rosto_protegido": bool(vg_cs_name is not None),
        }
    finally:
        if vg_cs_name is not None and hasattr(obj, "vertex_groups"):
            vg_ref = obj.vertex_groups.get(vg_cs_name)
            if vg_ref is not None:
                obj.vertex_groups.remove(vg_ref)


def _inspecionar_ou_podar_ilhas_organicas(obj) -> tuple[bool, int]:
    """Retorna ``(deve_soldar_voxel, faces_ruido_removidas)`` via BFS de faces em bmesh."""
    if obj is None or obj.type != "MESH" or not obj.data or not obj.data.polygons:
        return False, 0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        total = len(bm.faces)
        if total <= 1:
            return False, 0
        vistos: set[int] = set()
        comps: list[list] = []
        for f0 in bm.faces:
            if f0.index in vistos:
                continue
            comp, pilha = [f0], [f0]
            vistos.add(f0.index)
            while pilha:
                fc = pilha.pop()
                for v in fc.verts:
                    for fn in v.link_faces:
                        if fn.index not in vistos:
                            vistos.add(fn.index)
                            comp.append(fn)
                            pilha.append(fn)
            comps.append(comp)
        if len(comps) <= 1:
            return False, 0
        maior_frac = max(len(c) for c in comps) / float(total)
        substanciais = sum(1 for c in comps if len(c) >= 0.05 * total)
        if substanciais >= 2 and maior_frac < 0.90:
            return True, 0
        ruido = [f for c in comps if len(c) < 0.02 * total for f in c]
        if ruido:
            bmesh.ops.delete(bm, geom=ruido, context="FACES")
            soltos = [v for v in bm.verts if not v.link_faces]
            if soltos:
                bmesh.ops.delete(bm, geom=soltos, context="VERTS")
            bm.normal_update()
            bm.to_mesh(obj.data)
            obj.data.update()
        return False, len(ruido)
    finally:
        bm.free()


def _processar_bruto_extrude(
    bruto: dict, bruto_dir: str, saida_dir: str, nome_base: str, item: dict, perfil: dict,
    cfg_suav: dict, qualidade_item: str, alpha_cards_ativo: bool, textura_max_perfil: int,
    info_gerada: dict, texturas_geradas: list[dict], decimar_fn,
) -> tuple:
    imagem_path = _resolver_opcional_bruto(
        bruto_dir, bruto.get("origem_textura")
    ) or os.path.join(bruto_dir, bruto["imagem"])
    modo = str(bruto.get("modo", "arma"))
    obj = extrude_2d.construir_malha_2d(
        imagem_path, modo=modo, nome=nome_base, saida_dir=saida_dir,
        pivot=str(item.get("pivot") or "empunhadura"),
    )
    base_tex_path = os.path.join(saida_dir, f"{nome_base}_baseColor.png")
    if os.path.isfile(base_tex_path):
        texturas_geradas.append(
            {"caminho": f"{nome_base}_baseColor.png", "papel": "textura", "bytes": os.path.getsize(base_tex_path)}
        )
    info_gerada["extrude_2d"] = {"modo": modo, "triangulos_iniciais": malha_triangulada(obj)}
    info_gerada["reparo_inicial"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    limite_tris = int(item["limite_triangulos"])
    if malha_triangulada(obj) > limite_tris:
        _chamar_compat(
            decimar_fn, obj, limite_tris,
            eh_organico=bool(cfg_suav.get("eh_organico", False)),
            angulo_sharp_graus=float(cfg_suav.get("angulo_graus", 38.0)),
        )
        info_gerada["reparo_pos_decimate"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    angulo_smooth = float(cfg_suav["angulo_graus"])
    marcar_sharp = _resolver_marcar_sharp(cfg_suav)
    _sincronizar_flag_sem_sharp(obj, marcar_sharp)
    info_gerada["smooth"] = _chamar_compat(
        suavizar_por_angulo, obj, angulo_graus=angulo_smooth, marcar_sharp=marcar_sharp
    )
    weighted = False
    if cfg_suav["weighted_normals"]:
        info_gerada["weighted_normal"] = aplicar_weighted_normal(obj)
        weighted = True
    met_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("metallic_hint"))
    rough_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("roughness_hint"))
    em_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("emissive_hint"))
    if met_hint or rough_hint or em_hint:
        px_ext, _ = bake_pbr.px_bake_recomendado(
            qualidade_item, bruto.get("textura_px"), teto_perfil=textura_max_perfil or None
        )
        res_hints = bake_pbr.aplicar_hints_orm_em_material(
            obj, saida_dir, nome_base, px_ext,
            metallic_hint_png=met_hint, roughness_hint_png=rough_hint,
            emissive_hint=em_hint,
            perfil_nome=str(perfil.get("perfil") or item.get("perfil") or ""),
        )
        if res_hints:
            texturas_geradas.extend(res_hints["arquivos_textura"])
    return obj, {}, True, angulo_smooth, weighted


def _preparar_bruto_arquivo(
    job: dict, bruto: dict, bruto_dir: str, item: dict, cfg_suav: dict, qualidade_item: str,
    alpha_cards_ativo: bool, textura_max_perfil: int, detalhe_alto_cfg, pbr_zonas_cfg,
    info_gerada: dict,
) -> dict:
    importar_fonte(os.path.join(bruto_dir, bruto["arquivo"]))
    obj = unir_malhas()
    colisao_modo = str(item.get("colisao") or "none").strip().lower()
    for ucx_obj in objetos_colisao_ucx():
        if colisao_modo == "ucx":
            _aplicar_transformes(ucx_obj)
        else:
            bpy.data.objects.remove(ucx_obj, do_unlink=True)
    rig_obj = None
    grupos: dict = {}
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if armatures:
        rig_obj = armatures[0]
        _aplicar_transformes(rig_obj)
        grupos = {vg.name: vg for vg in obj.vertex_groups}
    if bruto.get("canonicalizar"):
        origem_ref = _resolver_opcional_bruto(bruto_dir, bruto.get("origem_textura"))
        info_gerada["canonicalizacao"] = _chamar_compat(
            canonicalizar,
            obj,
            item.get("tipo"),
            frente_origem=bruto.get("frente_origem"),
            concept_path=origem_ref,
        )
    elif (
        bruto.get("rota_origem") == "import"
        and item.get("tipo") == "personagem_humanoide"
        and rig_obj is None
        and callable(fn_verif := getattr(_pc, "verificar_frente_import_humanoide", None))
    ):
        origem_ref = _resolver_opcional_bruto(bruto_dir, bruto.get("origem_textura"))
        info_gerada["verificacao_frente_import"] = fn_verif(obj, concept_path=origem_ref)
    eh_template_ou_armadura = bruto.get("arquivo") == "template_body.glb" or bool(bruto.get("armadura_modular"))
    if (
        str(item.get("parte") or "").strip().lower() == "capa"
        and getattr(obj, "type", None) == "MESH"
        and rig_obj is None
        and not eh_template_ou_armadura
        and callable(fn_abrir_capa := getattr(_rp, "abrir_capa_tubo_fechado", None))
    ):
        info_gerada["abrir_capa_tubo"] = fn_abrir_capa(obj)

    mat_proc = str(job.get("material_procedural") or item.get("material_procedural") or bruto.get("material_procedural") or "").strip()
    if bruto.get("arquivo") == "template_body.glb" and mat_proc == "pele_humana":
        mat_proc = ""
    retopologia_pedida = str(item.get("retopologia") or bruto.get("retopologia") or "padrao").strip().lower()
    quadriflow_faces = int(item.get("quadriflow_faces") or bruto.get("quadriflow_faces") or 0)
    item_bake_check = dict(item)
    if mat_proc:
        item_bake_check["material_procedural"] = mat_proc
    if detalhe_alto_cfg:
        item_bake_check["detalhe_alto"] = detalhe_alto_cfg
    if pbr_zonas_cfg:
        item_bake_check["pbr_zonas"] = pbr_zonas_cfg
    if retopologia_pedida:
        item_bake_check["retopologia"] = retopologia_pedida
    if eh_template_ou_armadura and not (mat_proc or pbr_zonas_cfg or detalhe_alto_cfg):
        item_bake_check.pop("material", None)
    tem_pbr_nativo = bake_pbr.objeto_tem_pbr_nativo(obj)
    frente_neg_y = str(bruto.get("frente_origem") or "").strip().upper() == "-Y"
    usar_bake_high_low = bake_pbr.deve_ativar_bake_high_low(
        item_bake_check,
        tem_cor_vertice=bool(obj.data.color_attributes),
        tem_uv=bool(obj.data.uv_layers),
        tem_materiais=bool(obj.data.materials),
    )
    if (
        not usar_bake_high_low
        and tem_pbr_nativo
        and frente_neg_y
        and not eh_template_ou_armadura
        and malha_triangulada(obj) > int(item["limite_triangulos"])
    ):
        usar_bake_high_low = True
    permitir_vazado_item = bool(item.get("permitir_vazado") or job.get("permitir_vazado"))
    if permitir_vazado_item and rig_obj is None and getattr(obj, "type", None) == "MESH":
        obj["_forge3d_permitir_vazado"] = 1
        info_gerada["kitbash_weld"] = _kbw.sellar_costuras_kitbash(obj, permitir_vazado=True)
    adiar_reparo_high = (malha_triangulada(obj) > int(item["limite_triangulos"]) or frente_neg_y) and tem_pbr_nativo and usar_bake_high_low
    if adiar_reparo_high:
        info_gerada["reparo_inicial"] = {"adiado_high_pbr_nativo": True, "faces_antes": len(obj.data.polygons)}
    else:
        info_gerada["reparo_inicial"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)

    deve_soldar = bool(cfg_suav["soldar_componentes_organicos"]) or bool(
        bruto.get("soldar_componentes_organicos")
    )
    if (
        not deve_soldar
        and not adiar_reparo_high
        and cfg_suav["eh_organico"]
        and rig_obj is None
        and item.get("tipo") in ("criatura", "criatura_quadrupede", "criatura_alada", "montaria")
        and (bool(mat_proc) or bool(obj.data.color_attributes))
        and organic_sculpt.contar_componentes(obj) > 1
    ):
        if bool(obj.data.color_attributes):
            deve_soldar, ruido_rem = _inspecionar_ou_podar_ilhas_organicas(obj)
            if ruido_rem > 0:
                info_gerada["ilhas_ruido_removidas"] = ruido_rem
        else:
            deve_soldar = True
    if deve_soldar and not adiar_reparo_high and rig_obj is None and bruto.get("arquivo") != "template_body.glb":
        info_solda = organic_sculpt.soldar_componentes_organicos(obj)
        info_gerada["soldagem_organica"] = info_solda
        if info_solda.get("soldado"):
            info_gerada["reparo_pos_solda"] = reparar_malha(
                obj, permitir_bordas_abertas=alpha_cards_ativo
            )

    tipo_item = str(job.get("tipo") or item.get("tipo") or "").strip()
    if (
        tipo_item == "personagem_humanoide"
        and getattr(obj, "type", None) == "MESH"
        and rig_obj is None
        and not eh_template_ou_armadura
        and callable(fn_afinar := getattr(_rp, "afinar_maos_protuberantes_humanoide", None))
    ):
        info_gerada["afinar_maos"] = fn_afinar(obj)
    _sincronizar_flag_sem_sharp(obj, _resolver_marcar_sharp(cfg_suav))

    proteger = bool(bruto.get("proteger_decimate", False)) or cfg_suav["eh_organico"]
    angulo_smooth = float(cfg_suav["angulo_graus"])
    limite_tris = int(item["limite_triangulos"])
    px, px_sub = bake_pbr.px_bake_recomendado(
        qualidade_item,
        bruto.get("textura_px"),
        teto_perfil=textura_max_perfil or None,
    )
    return {
        "obj": obj,
        "rig_obj": rig_obj,
        "grupos": grupos,
        "mat_proc": mat_proc,
        "retopologia_pedida": retopologia_pedida,
        "quadriflow_faces": quadriflow_faces,
        "proteger": proteger,
        "angulo_smooth": angulo_smooth,
        "limite_tris": limite_tris,
        "px": px,
        "px_sub": px_sub,
        "qualidade_item": str(qualidade_item or "").strip().lower(),
        "tipo_item": tipo_item,
        "parte": str(item.get("parte") or "").strip().lower(),
        "eh_armadura_modular": bool(bruto.get("armadura_modular")),
        "item_bake_check": item_bake_check,
        "usar_bake_high_low": usar_bake_high_low,
        "alpha_cards_ativo": bool(alpha_cards_ativo),
        "tem_pbr_nativo": bool(tem_pbr_nativo),
        "tem_zonas": bool(pbr_zonas_cfg),
    }


def _reduzir_low(
    alvo_o, lim_t: int, ctx: dict, cfg_suav: dict, info_gerada: dict, retopo_fn, decimar_fn
) -> tuple[int, bool]:
    qf_aplicado = False
    retopo, qf_faces, proteger = ctx["retopologia_pedida"], ctx["quadriflow_faces"], ctx["proteger"]
    eh_org = bool(cfg_suav.get("eh_organico", proteger))
    ang_sharp = float(ctx.get("angulo_smooth", 38.0))
    if callable(fn_retry := getattr(_rp, "aplicar_voxel_solidify_retry", None)):
        if (rep_vr := fn_retry(alvo_o, alpha_cards_ativo=bool(ctx.get("alpha_cards_ativo", False)), eh_organico=eh_org)) is not None:
            info_gerada["retry_voxel_solidify"] = True
            info_gerada["reparo_pos_voxel_retry"] = rep_vr
    if retopo == "quadriflow":
        if _chamar_compat(
            retopo_fn, alvo_o, lim_t, alvo_faces=qf_faces, eh_organico=eh_org,
            angulo_sharp_graus=ang_sharp, qualidade=ctx.get("qualidade_item", "standard"),
            forcar_hard_surface=True,
        ):
            qf_aplicado = True
            info_gerada["retopologia"] = "quadriflow"
    if malha_triangulada(alvo_o) > lim_t:
        _chamar_compat(
            decimar_fn, alvo_o, lim_t, proteger_cabeca_maos=proteger,
            eh_organico=eh_org, angulo_sharp_graus=ang_sharp,
            permitir_bordas_abertas=bool(ctx.get("alpha_cards_ativo", False)),
        )
    if not ctx.get("usar_bake_high_low") and cfg_suav["corrective_smooth"] and malha_triangulada(alvo_o) >= 120:
        info_gerada["corrective_smooth"] = organic_sculpt.aplicar_corrective_smooth(
            alvo_o, iteracoes=2, fator=0.35
        )
    return malha_triangulada(alvo_o), qf_aplicado


def _reduzir_e_suavizar_sem_bake(
    obj, rig_obj, bruto: dict, ctx: dict, cfg_suav: dict, alpha_cards_ativo: bool,
    info_gerada: dict, retopo_fn, decimar_fn, uv_fn,
) -> tuple[bool, bool, bool]:
    if not obj.data.uv_layers:
        raise RuntimeError("malha importada sem UV e sem cor por vertice: nao ha como assar textura")
    limite_tris, proteger, angulo_smooth = ctx["limite_tris"], ctx["proteger"], ctx["angulo_smooth"]
    eh_org = bool(cfg_suav.get("eh_organico", proteger))
    fn_uv_ov = getattr(_nuv, "tem_uv_sobreposta", None)
    qf_aplicado = False
    info_gerada["triangulos_antes_decimate"] = malha_triangulada(obj)
    if callable(fn_retry := getattr(_rp, "aplicar_voxel_solidify_retry", None)):
        if (rep_vr := fn_retry(obj, alpha_cards_ativo=alpha_cards_ativo, eh_organico=eh_org)) is not None:
            info_gerada["retry_voxel_solidify"] = True
            info_gerada["reparo_pos_voxel_retry"] = rep_vr
    if ctx["retopologia_pedida"] == "quadriflow":
        if _chamar_compat(
            retopo_fn, obj, limite_tris, alvo_faces=ctx["quadriflow_faces"], eh_organico=eh_org,
            angulo_sharp_graus=angulo_smooth, qualidade=ctx.get("qualidade_item", "standard"),
            forcar_hard_surface=True,
        ):
            qf_aplicado = True
            info_gerada["retopologia"] = "quadriflow"
            _chamar_compat(uv_fn, obj, eh_organico=eh_org, tipo_item=ctx.get("tipo_item"))
    if malha_triangulada(obj) > limite_tris:
        _chamar_compat(
            decimar_fn, obj, limite_tris, proteger_cabeca_maos=proteger,
            eh_organico=eh_org, angulo_sharp_graus=angulo_smooth,
            permitir_bordas_abertas=alpha_cards_ativo,
        )
        info_gerada["reparo_pos_decimate"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
        if cfg_suav["corrective_smooth"] and malha_triangulada(obj) >= 120:
            info_gerada["corrective_smooth"] = organic_sculpt.aplicar_corrective_smooth(
                obj, iteracoes=2, fator=0.35
            )
        if not obj.data.uv_layers or (callable(fn_uv_ov) and fn_uv_ov(obj)) or _uv_densidade_extrema(obj):
            info_gerada["uv"] = _chamar_compat(uv_fn, obj, eh_organico=eh_org, tipo_item=ctx.get("tipo_item"))
    elif bruto.get("armadura_modular"):
        info_gerada["reparo_pos_decimate"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    if not obj.data.uv_layers:
        info_gerada["uv"] = _chamar_compat(uv_fn, obj, eh_organico=eh_org, tipo_item=ctx.get("tipo_item"))
    marcar_sharp = _resolver_marcar_sharp(cfg_suav)
    _sincronizar_flag_sem_sharp(obj, marcar_sharp)
    info_gerada["smooth"] = _chamar_compat(
        suavizar_por_angulo, obj, angulo_graus=angulo_smooth, marcar_sharp=marcar_sharp
    )
    weighted = False
    if rig_obj is None and (cfg_suav["weighted_normals"] or ctx.get("tipo_item") == "prop_equipavel") and not bruto.get("armadura_modular"):
        info_gerada["weighted_normal"] = aplicar_weighted_normal(obj)
        weighted = True
    info_gerada["triangulos_pos_decimate"] = malha_triangulada(obj)
    return True, weighted, qf_aplicado


def _resolver_esqueleto_auto_rig(job: dict, item: dict, perfil: dict) -> tuple[str, str] | None:
    if not (bool(item.get("auto_rig")) and item.get("tipo") in TIPOS_ORGANICOS):
        return None
    tipo_item = str(job.get("tipo") or item.get("tipo") or "personagem_humanoide")
    esq_padrao = (perfil.get("rig") or {}).get("esqueleto_padrao") or "godot-humanoid@1"
    if not item.get("esqueleto"):
        mapas_rig = (perfil.get("rig") or {}).get("mapas") or {}
        if tipo_item == "criatura_quadrupede" and (
            "quadruped@1" in mapas_rig or str(perfil.get("perfil", "")).startswith("godot")
        ):
            esq_padrao = "quadruped@1"
        elif tipo_item in ("criatura_alada", "montaria") and (
            "winged_mount@1" in mapas_rig or str(perfil.get("perfil", "")).startswith("godot")
        ):
            esq_padrao = "winged_mount@1"
    return tipo_item, str(item.get("esqueleto") or esq_padrao)


def _prealinhar_se_criatura_rig(obj, job: dict, item: dict, perfil: dict, *, autorig_mod=None) -> None:
    ar = autorig_mod if autorig_mod is not None else autorig
    res = _resolver_esqueleto_auto_rig(job, item, perfil)
    if res is None:
        return
    tipo_item, esq = res
    humanos = set(getattr(ar, "_ESQUELETOS_HUMANOS", ("godot-humanoid@1", "godot-humanoid-aa@1", "r15@1")))
    criaturas = set(getattr(ar, "_ESQUELETOS_CRIATURA", ("quadruped@1", "winged_mount@1")))
    if esq in humanos:
        return
    if esq in criaturas or tipo_item in ("criatura", "criatura_quadrupede", "criatura_alada", "montaria"):
        fn_align = getattr(ar, "_alinhar_orientacao_criatura", None)
        if callable(fn_align):
            fn_align(obj, com_asas=(esq == "winged_mount@1" or tipo_item == "criatura_alada"))


def _clonar_high_nao_linkado(obj, nome_base: str):
    high_mesh = obj.data.copy()
    high_mesh.name = f"{nome_base}_high_src_mesh"
    high_obj = bpy.data.objects.new(f"{nome_base}_high_src", high_mesh)
    high_obj.matrix_world = obj.matrix_world.copy()
    return high_obj


def _preparar_low_antes_escala(
    obj, ctx: dict, info_gerada: dict, alpha_cards_ativo: bool, bruto: dict,
    rig_obj, cfg_suav: dict, retopo_fn, decimar_fn, uv_fn,
) -> tuple[bool, bool, bool]:
    info_gerada["triangulos_antes_decimate"] = malha_triangulada(obj)
    info_espuma_low: dict = {}
    if (
        ctx.get("tem_pbr_nativo")
        and not ctx.get("tem_zonas")
        and os.environ.get("FORGE3D_POST_RETRY", "").strip() != "1"
        and os.environ.get("FORGE3D_SKIP_ESPUMA_INTERNA", "").strip() != "1"
    ):
        eh_corpo_solido = (
            (ctx.get("tipo_item") in TIPOS_ORGANICOS)
            and (ctx.get("parte", "") in ("", "corpo"))
            and (not ctx.get("eh_armadura_modular"))
        )
        info_espuma_low = _bake_cfg.remover_espuma_interna_malha(
            obj, preservar_casca_fina=not eh_corpo_solido
        )
        info_gerada["casca_interna_low_removida"] = info_espuma_low
        if info_espuma_low.get("aplicado"):
            info_gerada["triangulos_antes_decimate"] = malha_triangulada(obj)
    lim_t = int(ctx["limite_tris"])
    eh_org = bool(cfg_suav.get("eh_organico", ctx["proteger"]))
    ang_sharp = float(ctx.get("angulo_smooth", 38.0))
    _, qf_ok = _reduzir_low(obj, lim_t, ctx, cfg_suav, info_gerada, retopo_fn, decimar_fn)
    info_reparo = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    if malha_triangulada(obj) > lim_t:
        _chamar_compat(
            decimar_fn, obj, max(50, int(lim_t * 0.97)),
            proteger_cabeca_maos=ctx["proteger"], eh_organico=eh_org, angulo_sharp_graus=ang_sharp,
            permitir_bordas_abertas=alpha_cards_ativo,
        )
        info_reparo = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    if (
        info_espuma_low.get("aplicado")
        and not alpha_cards_ativo
        and eh_org
        and any(x > 0 for x in _rp._contar_topo_bm(obj, weld_dist=0.0))
    ):
        if _rp._remesh_voxel_preservando_partes(obj, eh_organico=True):
            _chamar_compat(
                decimar_fn, obj, lim_t,
                proteger_cabeca_maos=ctx["proteger"], eh_organico=eh_org,
                angulo_sharp_graus=ang_sharp, permitir_bordas_abertas=False,
            )
            info_reparo = reparar_malha(obj, permitir_bordas_abertas=False)
            if malha_triangulada(obj) > lim_t:
                _chamar_compat(
                    decimar_fn, obj, max(50, int(lim_t * 0.97)),
                    proteger_cabeca_maos=ctx["proteger"], eh_organico=eh_org,
                    angulo_sharp_graus=ang_sharp, permitir_bordas_abertas=False,
                )
                info_reparo = reparar_malha(obj, permitir_bordas_abertas=False)
            info_gerada["reparo_pos_espuma_voxel"] = True
    info_gerada["reparo_pos_decimate"] = info_reparo
    info_gerada["triangulos_pos_decimate"] = malha_triangulada(obj)
    if ctx.get("usar_bake_high_low") and cfg_suav["corrective_smooth"] and malha_triangulada(obj) >= 120:
        info_gerada["corrective_smooth"] = _aplicar_corrective_smooth_organico(
            obj, iteracoes=2, fator=0.30, proteger_rosto=(ctx.get("tipo_item") == "personagem_humanoide")
        )
    marcar_sharp = _resolver_marcar_sharp(cfg_suav)
    _sincronizar_flag_sem_sharp(obj, marcar_sharp)
    info_gerada["smooth"] = _chamar_compat(
        suavizar_por_angulo, obj, angulo_graus=ctx["angulo_smooth"], marcar_sharp=marcar_sharp
    )
    info_gerada["uv"] = _chamar_compat(uv_fn, obj, eh_organico=eh_org, tipo_item=ctx.get("tipo_item"))
    weighted = False
    if rig_obj is None and (cfg_suav["weighted_normals"] or ctx.get("tipo_item") == "prop_equipavel") and not bruto.get("armadura_modular"):
        info_gerada["weighted_normal"] = aplicar_weighted_normal(obj)
        weighted = True
    return True, weighted, qf_ok


def _sincronizar_high_pos_rig(
    high_obj_src,
    obj,
    info_gerada: dict,
    rig_criado_agora: bool,
) -> None:
    alinh = info_gerada.get("alinhamento_frente_pos_decimate")
    girado = isinstance(alinh, dict) and bool(alinh.get("girado_frente"))
    if girado:
        rot_z = Matrix.Rotation(math.pi, 4, "Z")
        for v in high_obj_src.data.vertices:
            v.co = rot_z @ v.co
        high_obj_src.data.update()
    if (girado or rig_criado_agora) and high_obj_src.data.vertices and obj.data.vertices:
        xs_o = [v.co.x for v in obj.data.vertices]
        ys_o = [v.co.y for v in obj.data.vertices]
        zs_o = [v.co.z for v in obj.data.vertices]
        xs_h = [v.co.x for v in high_obj_src.data.vertices]
        ys_h = [v.co.y for v in high_obj_src.data.vertices]
        zs_h = [v.co.z for v in high_obj_src.data.vertices]
        dx = 0.5 * (min(xs_o) + max(xs_o)) - 0.5 * (min(xs_h) + max(xs_h))
        dy = 0.5 * (min(ys_o) + max(ys_o)) - 0.5 * (min(ys_h) + max(ys_h))
        dz = min(zs_o) - min(zs_h)
        if abs(dx) > 1e-6 or abs(dy) > 1e-6 or abs(dz) > 1e-6:
            delta = Vector((dx, dy, dz))
            for v in high_obj_src.data.vertices:
                v.co += delta
            high_obj_src.data.update()


def _transformar_high_escala(high_obj_src, escala: float, deslocamento: Vector) -> None:
    for v in high_obj_src.data.vertices:
        v.co = (v.co * escala) + deslocamento
    high_obj_src.data.update()


def _aplicar_rig_bruto_arquivo(
    obj, rig_obj, grupos: dict, job: dict, item: dict, perfil: dict, bruto: dict,
    info_gerada: dict, esqueleto_pedido: str | None, esqueleto_efetivo: str | None, *, autorig_mod=None,
) -> tuple:
    ar = autorig_mod if autorig_mod is not None else autorig
    if (
        bruto.get("canonicalizar")
        and item.get("tipo") == "personagem_humanoide"
        and str(bruto.get("frente_origem") or "").strip().upper() not in ("-Y", "+Y", "-Z", "+Z")
    ):
        info_gerada["alinhamento_frente_pos_decimate"] = _alinhar_frente_humanoide(obj)
    res_esq = _resolver_esqueleto_auto_rig(job, item, perfil)
    if res_esq is not None:
        tipo_item, esq = res_esq
        esqueleto_pedido = esq
        esqueleto_efetivo = esq
        fn_rig_tipo = getattr(ar, "auto_rigar_por_tipo", None)
        if callable(fn_rig_tipo):
            rig_obj, grupos = fn_rig_tipo(obj, esq, criar_armadura, tipo=tipo_item)
        else:
            rig_obj, grupos = ar.auto_rigar_humanoide(obj, esq, criar_armadura)
        if rig_obj is not None:
            detectado = _detectar_esqueleto_pelos_ossos(rig_obj)
            if detectado is not None:
                esqueleto_efetivo = detectado
    return rig_obj, grupos, esqueleto_pedido, esqueleto_efetivo
