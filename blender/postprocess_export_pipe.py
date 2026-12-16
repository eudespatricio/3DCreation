"""Camada L3 de postprocess: pos-escala, sockets, medidas LOD0, export de LODs e colisores."""

from __future__ import annotations

import os
import sys


if __package__:
    from . import autorig
    from .postprocess_lod_col import (
        exportar,
    )
    from .postprocess_normals_uv import (
        aplicar_weighted_normal,
        suavizar_por_angulo,
    )
    from .postprocess_repair import reparar_malha
    from .postprocess_scene import (
        _detectar_esqueleto_pelos_ossos, animar, medir_geometria, recentrar_apos_pose_natural,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import autorig
    from postprocess_lod_col import exportar
    from postprocess_normals_uv import aplicar_weighted_normal, suavizar_por_angulo
    from postprocess_repair import reparar_malha
    from postprocess_scene import (
        _detectar_esqueleto_pelos_ossos, animar, medir_geometria, recentrar_apos_pose_natural,
    )



if __package__:
    from .postprocess_arquivos import (  # noqa: F401
        _montar_medidas_lod0,
        _exportar_lods,
        _finalizar_colisor_e_resultado,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from postprocess_arquivos import (  # noqa: F401
        _montar_medidas_lod0,
        _exportar_lods,
        _finalizar_colisor_e_resultado,
    )

def _reparar_e_suavizar_pos_escala(
    obj,
    rig_obj,
    escala: float,
    alpha_cards_ativo: bool,
    smooth_normals_aplicado: bool,
    angulo_smooth_final: float,
    weighted_normals_aplicado: bool,
    info_gerada: dict,
    *,
    rig_pre_existente: bool | None = None,
) -> None:
    geom_pos_escala = medir_geometria(obj, permitir_bordas_abertas=alpha_cards_ativo)
    if (
        geom_pos_escala["nao_manifold"] > 0
        or geom_pos_escala["degeneradas"] > 0
        or escala < 0.999
    ):
        info_gerada["reparo_pos_escala"] = reparar_malha(
            obj, permitir_bordas_abertas=alpha_cards_ativo
        )
        if smooth_normals_aplicado:
            info_gerada["smooth_pos_escala"] = suavizar_por_angulo(
                obj, angulo_graus=angulo_smooth_final
            )
            pode_weighted = (
                (not rig_pre_existente)
                if rig_pre_existente is not None
                else (rig_obj is None)
            )
            if weighted_normals_aplicado and pode_weighted:
                arm_mods = [
                    (m, m.show_viewport, m.show_render)
                    for m in obj.modifiers
                    if m.type == "ARMATURE"
                ]
                for m, _vp, _rn in arm_mods:
                    m.show_viewport = False
                    m.show_render = False
                try:
                    info_gerada["weighted_normal"] = aplicar_weighted_normal(obj)
                finally:
                    for m, vp, rn in arm_mods:
                        m.show_viewport = vp
                        m.show_render = rn


def _pos_escala_rig_e_animacao(
    obj,
    rig_obj,
    grupos: dict,
    job: dict,
    item: dict,
    bruto: dict,
    escala: float,
    alpha_cards_ativo: bool,
    smooth_normals_aplicado: bool,
    angulo_smooth_final: float,
    weighted_normals_aplicado: bool,
    info_gerada: dict,
    *,
    autorig_mod=None,
    pular_reparo_pos_escala: bool = False,
    perfil: dict | None = None,
    saida_dir: str | None = None,
    retornar_rig: bool = False,
) -> tuple:
    ar = autorig_mod if autorig_mod is not None else autorig
    if not pular_reparo_pos_escala:
        _reparar_e_suavizar_pos_escala(
            obj,
            rig_obj,
            escala,
            alpha_cards_ativo,
            smooth_normals_aplicado,
            angulo_smooth_final,
            weighted_normals_aplicado,
            info_gerada,
        )

    smart_fit_cfg = job.get("smart_fit") or item.get("smart_fit") or bruto.get("smart_fit")
    sf_desativado = isinstance(smart_fit_cfg, dict) and smart_fit_cfg.get("ativo") is False
    if not smart_fit_cfg and not sf_desativado:
        if job.get("corpo_glb") or item.get("corpo_glb") or bruto.get("corpo_glb"):
            smart_fit_cfg = {
                "corpo_glb": job.get("corpo_glb") or item.get("corpo_glb") or bruto.get("corpo_glb"),
            }
        elif (
            str(item.get("parte") or "").strip().lower() == "elmo"
            and str(item.get("rota") or "").strip() in ("i23d", "mesh")
            and not bruto.get("escala_preservada")
        ):
            smart_fit_cfg = {"auto_elmo_generico": True}
    if smart_fit_cfg and not sf_desativado:
        try:
            if __package__:
                from . import smart_fit
            else:
                import smart_fit  # type: ignore[import-not-found]
        except ImportError:
            info_gerada["smart_fit"] = {"aplicado": False, "motivo": "modulo_ausente"}
        else:
            fn_sf = getattr(smart_fit, "aplicar_smart_fit_job", None)
            if callable(fn_sf):
                job_sf = dict(job)
                job_sf.setdefault("smart_fit", smart_fit_cfg)
                if perfil is not None and "perfil" not in job_sf:
                    job_sf["perfil"] = perfil
                if item and "item" not in job_sf:
                    job_sf["item"] = item
                corpo_obj = None
                if isinstance(smart_fit_cfg, dict):
                    ref_corpo = (
                        smart_fit_cfg.get("corpo")
                        or smart_fit_cfg.get("alvo")
                        or job.get("corpo_obj")
                        or bruto.get("corpo_obj")
                        or bruto.get("corpo")
                    )
                    fn_res = getattr(smart_fit, "_resolver_objeto_cena", None)
                    if ref_corpo is not None and callable(fn_res):
                        corpo_obj = fn_res(ref_corpo)
                if corpo_obj is None and not (
                    isinstance(smart_fit_cfg, dict)
                    and (smart_fit_cfg.get("corpo_glb") or smart_fit_cfg.get("auto_elmo_generico") or job.get("corpo_glb") or item.get("corpo_glb"))
                ):
                    fn_det = getattr(smart_fit, "_detectar_corpo_cena", None)
                    if callable(fn_det):
                        corpo_obj = fn_det(peca_obj=obj, rig_obj=rig_obj)
                if corpo_obj is obj:
                    corpo_obj = None
                saida_eff = saida_dir if saida_dir is not None else (job.get("saida_dir") if isinstance(job, dict) else None)
                if (
                    saida_eff
                    and (item.get("rota") in ("mesh", "i23d") or bruto.get("concept"))
                    and isinstance(smart_fit_cfg, dict)
                    and (smart_fit_cfg.get("corpo_glb") or job.get("corpo_glb") or item.get("corpo_glb"))
                    and "g15_apose_ref" not in info_gerada
                ):
                    exportar(os.path.join(saida_eff, "_g15_apose_ref.glb"), [obj], False, com_animacao=False, export_tangents=False, export_image_format="NONE")
                    info_gerada["g15_apose_ref"] = "_g15_apose_ref.glb"
                info_sf = fn_sf(obj, job_sf, corpo_obj=corpo_obj, rig_obj=rig_obj)
                if isinstance(info_sf, dict):
                    info_gerada["smart_fit"] = info_sf
                if rig_obj is None and obj is not None:
                    rig_vinc = (
                        obj.parent
                        if obj.parent is not None and getattr(obj.parent, "type", None) == "ARMATURE"
                        else next(
                            (m.object for m in obj.modifiers if m.type == "ARMATURE" and m.object is not None),
                            None,
                        )
                    )
                    if rig_vinc is not None:
                        rig_obj = rig_vinc
                        if not grupos:
                            grupos.update({vg.name: vg for vg in obj.vertex_groups})

    if rig_obj is not None and grupos:
        if obj.parent is not rig_obj:
            obj.parent = rig_obj
        if not any(m.type == "ARMATURE" for m in obj.modifiers):
            mod = obj.modifiers.new("armature", "ARMATURE")
            mod.object = rig_obj

    perfil_eff = perfil if perfil is not None else (job.get("perfil") if isinstance(job, dict) else None)
    saida_eff = saida_dir if saida_dir is not None else (job.get("saida_dir") if isinstance(job, dict) else None)
    if (
        rig_obj is not None
        and bruto.get("schema") != "forge3d/bruto-blocky@1"
        and str(item.get("tipo") or "") != "prop_equipavel"
        and not bool(((info_gerada.get("smart_fit") or {}).get("transferir_pesos") or {}).get("aplicado"))
    ):
        fn_res_post = getattr(ar, "resolver_postura_perfil", None)
        if callable(fn_res_post):
            cfg_post = fn_res_post(perfil_eff, item)
            if cfg_post.get("modo_rest") == "natural_relaxada":
                if saida_eff and (item.get("rota") in ("mesh", "i23d") or bruto.get("concept")):
                    exportar(os.path.join(saida_eff, "_g15_apose_ref.glb"), [obj], False, com_animacao=False, export_tangents=False, export_image_format="NONE")
                    info_gerada["g15_apose_ref"] = "_g15_apose_ref.glb"
                if callable(fn_assar := getattr(ar, "assar_pose_rest_natural", None)):
                    raw_seed = item.get("seed") if "seed" in item else job.get("seed")
                    seed_eff = raw_seed if (raw_seed is not None and cfg_post.get("variacao_seed", True)) else None
                    pose_info = fn_assar(
                        obj, rig_obj,
                        angulo_alvo_graus=float(cfg_post.get("angulo_braco_graus", 14.0)),
                        seed=seed_eff,
                        postura_preset=cfg_post.get("preset"),
                    )
                    pivot_regra = str(item.get("pivot") or "base")
                    if (
                        isinstance(pose_info, dict)
                        and pose_info.get("aplicado")
                        and not bruto.get("escala_preservada")
                        and not (bruto.get("pivos") or {}).get(pivot_regra)
                    ):
                        pose_info["recentralizacao_pivo"] = recentrar_apos_pose_natural(obj, rig_obj, pivot_regra)
                    info_gerada["pose_natural"] = pose_info

    animacoes_geradas: list[dict] = []
    if rig_obj is not None and job.get("clipes"):
        if __package__:
            from .anatomia_pos import animar_com_apoio
        else:
            from anatomia_pos import animar_com_apoio
        animacoes_geradas = animar_com_apoio(obj, rig_obj, job, perfil_eff, animar)

    sockets_extraidos: list[dict] = []
    if rig_obj is not None:
        fn_sockets = getattr(ar, "extrair_sockets", None)
        if callable(fn_sockets):
            solicitados_sockets = job.get("sockets") or item.get("sockets")
            try:
                sockets_extraidos = list(
                    fn_sockets(rig_obj, mesh_obj=obj, solicitados=solicitados_sockets) or []
                )
            except TypeError:
                sockets_extraidos = list(fn_sockets(rig_obj) or [])
        if callable(fn_anc := getattr(ar, "extrair_ancoras", None)):
            if isinstance(ancoras := fn_anc(rig_obj), dict) and ancoras:
                info_gerada["ancoras"] = ancoras
    elif (
        str(item.get("tipo") or "").strip() == "prop_equipavel"
        or str(item.get("parte") or "").strip() == "arma"
        or str(item.get("pivot") or "").strip() == "empunhadura"
    ):
        solicitados_sockets = job.get("sockets") or item.get("sockets")
        if not solicitados_sockets or "Grip" in solicitados_sockets:
            sockets_extraidos = [
                {
                    "nome": "Grip",
                    "osso": str(obj.name),
                    "posicao_local": [0.0, 0.0, 0.0],
                    "rotacao_quat_wxyz": [1.0, 0.0, 0.0, 0.0],
                    "frente_local": [0.0, 0.0, -1.0],
                }
            ]

    if retornar_rig:
        return animacoes_geradas, sockets_extraidos, rig_obj
    return animacoes_geradas, sockets_extraidos


def _sincronizar_pos_smart_fit(
    obj,
    rig_obj,
    grupos: dict,
    info_gerada: dict,
    esqueleto_efetivo: str | None,
    escala_preservada: bool,
) -> tuple[dict, str | None, bool]:
    sf = info_gerada.get("smart_fit") if isinstance(info_gerada.get("smart_fit"), dict) else {}
    elmo_ok = bool((sf.get("posicionar_elmo") or {}).get("aplicado"))
    if rig_obj is None:
        return grupos, esqueleto_efetivo, bool(escala_preservada or elmo_ok)
    grupos_out = grupos if grupos else {vg.name: vg for vg in obj.vertex_groups}
    det = _detectar_esqueleto_pelos_ossos(rig_obj) or sf.get("esqueleto")
    tp = sf.get("transferir_pesos") if isinstance(sf.get("transferir_pesos"), dict) else {}
    return grupos_out, det or esqueleto_efetivo, bool(escala_preservada or tp.get("aplicado") or elmo_ok)
