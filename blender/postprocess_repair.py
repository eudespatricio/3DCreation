"""Camada L1 de postprocess: reparo de malha, suavizacao bmesh e decimate."""

from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy

if __package__:
    from . import kitbash_weld_helper as _kbw
    from .postprocess_scene import _selecionar, malha_triangulada
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import kitbash_weld_helper as _kbw
    from postprocess_scene import _selecionar, malha_triangulada



if __package__:
    from .postprocess_topologia import (  # noqa: F401
        _limpar_soltos_bm,
        _componentes_faces_bm,
        _remover_ilhas_de_uma_face,
        _fechar_ciclos_borda_fan,
        _preencher_bordas_e_triangular,
        _colapsar_faces_degeneradas,
        _podar_micro_ilhas_residuais_bm,
        reparar_malha,
        _garantir_orientacao_externa_bm,
        _media_vizinhos,
        _tem_conflito_winding_bm,
    )
    from .postprocess_voxel import (  # noqa: F401
        _suavizar_taubin_bm,
        _relaxar_arestas_dobradas_bm,
        _contar_topo_bm,
        _contar_nao_manifold,
        _aabb_fill_e_comps_bm,
        _aplicar_mod,
        _extensoes_mesh,
        _marcar_voxel_retry_feito,
        _consumir_voxel_retry_feito,
        aplicar_voxel_solidify_retry,
        _eh_casca_fina_oca,
        _rodar_tentativa_voxel,
        _trocar_mesh_seguro,
        _remesh_voxel_preservando_partes as _remesh_com_guarda,
    )
    from .postprocess_protecao import (  # noqa: F401
        _criar_vg_protecao,
        _smoothstep,
        _medir_bins_y_externo,
        _interpolar_perfil_z,
        afinar_maos_protuberantes_humanoide,
    )
    from .postprocess_vazados import (  # noqa: F401
        _garantir_orientacao_mesh,
        abrir_capa_tubo_fechado,
        _solidificar_capa_aberta_low,
        _remesh_voxel_partes_vazadas,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from postprocess_topologia import (  # noqa: F401
        _limpar_soltos_bm,
        _componentes_faces_bm,
        _remover_ilhas_de_uma_face,
        _fechar_ciclos_borda_fan,
        _preencher_bordas_e_triangular,
        _colapsar_faces_degeneradas,
        _podar_micro_ilhas_residuais_bm,
        reparar_malha,
        _garantir_orientacao_externa_bm,
        _media_vizinhos,
        _tem_conflito_winding_bm,
    )
    from postprocess_voxel import (  # noqa: F401
        _suavizar_taubin_bm,
        _relaxar_arestas_dobradas_bm,
        _contar_topo_bm,
        _contar_nao_manifold,
        _aabb_fill_e_comps_bm,
        _aplicar_mod,
        _extensoes_mesh,
        _marcar_voxel_retry_feito,
        _consumir_voxel_retry_feito,
        aplicar_voxel_solidify_retry,
        _eh_casca_fina_oca,
        _rodar_tentativa_voxel,
        _trocar_mesh_seguro,
        _remesh_voxel_preservando_partes as _remesh_com_guarda,
    )
    from postprocess_protecao import (  # noqa: F401
        _criar_vg_protecao,
        _smoothstep,
        _medir_bins_y_externo,
        _interpolar_perfil_z,
        afinar_maos_protuberantes_humanoide,
    )
    from postprocess_vazados import (  # noqa: F401
        _garantir_orientacao_mesh,
        abrir_capa_tubo_fechado,
        _solidificar_capa_aberta_low,
        _remesh_voxel_partes_vazadas,
    )

def _marcar_arestas_sharp(obj, angulo_graus: float) -> None:
    if obj is None or getattr(obj, "data", None) is None:
        return
    _selecionar(obj)
    if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
        bpy.ops.object.mode_set(mode="OBJECT")
    if hasattr(obj.data, "set_sharp_from_angle"):
        obj.data.set_sharp_from_angle(angle=math.radians(float(angulo_graus)))
        obj.data.update()


def _aplicar_decimate_passo(obj, ratio: float, vg_name: str | None = None, vg_factor: float = 0.65, *, preservar_arestas: bool = False) -> None:
    mod = obj.modifiers.new("forge3d_decimate", "DECIMATE")
    mod.ratio = max(0.01, min(1.0, float(ratio)))
    if preservar_arestas and hasattr(mod, "delimit"):
        mod.delimit = {"SHARP", "SEAM"}
    if vg_name is not None:
        mod.vertex_group, mod.invert_vertex_group = vg_name, False
        if hasattr(mod, "vertex_group_factor"):
            mod.vertex_group_factor = vg_factor
    _aplicar_mod(obj, mod)


def _area_media_face_mundo(obj) -> float:
    polys = getattr(getattr(obj, "data", None), "polygons", None)
    if not polys:
        return 1e-4
    det = abs(obj.matrix_world.determinant())
    escala_area = det ** (2.0 / 3.0) if det > 1e-12 else 1.0
    area_tot = sum(float(p.area) for p in polys) * escala_area
    return max(1e-8, area_tot / float(len(polys)))


def _decimar_progressivo(obj, alvo_tris: int, proteger_cabeca_maos: bool, *, preservar_arestas: bool = False) -> int:
    for _passo in range(10):
        if (cur := malha_triangulada(obj)) <= alvo_tris or cur <= 4:
            break
        frac = (alvo_tris * 0.985) / float(cur)
        baixo_ratio = (alvo_tris / float(cur)) < 0.35
        ratio = max(0.45, frac) if baixo_ratio else frac
        if proteger_cabeca_maos and cur <= alvo_tris * 6.0:
            vg_name = _criar_vg_protecao(obj)
            # No Blender 5.2 DECIMATE Collapse, vertex_group_factor soma offset ao erro quadrico (~area media da face).
            # Escalar pela area media mundial mantem invariancia exata a escala (s^2) e adapta-se a densidade da malha.
            a_med = _area_media_face_mundo(obj)
            escala_vg = 8.0 if baixo_ratio else 13.5
            vg_fator = max(1e-5, min(1.0, escala_vg * a_med))
        else:
            vg_name = None
            vg_fator = 0.0
        try:
            _aplicar_decimate_passo(obj, ratio, vg_name=vg_name, vg_factor=vg_fator, preservar_arestas=preservar_arestas)
        finally:
            if vg_name is not None and (vg_ref := obj.vertex_groups.get(vg_name)) is not None:
                obj.vertex_groups.remove(vg_ref)
        if malha_triangulada(obj) >= cur:
            break
    tris_pos = malha_triangulada(obj)
    for _passo_fb in range(3):
        if tris_pos <= alvo_tris or tris_pos <= 4:
            break
        _aplicar_decimate_passo(obj, (alvo_tris * 0.985) / float(tris_pos), preservar_arestas=preservar_arestas)
        if (novo_tris := malha_triangulada(obj)) >= tris_pos:
            break
        tris_pos = novo_tris
    if preservar_arestas:
        for _passo_relax in range(2):
            if tris_pos <= alvo_tris or tris_pos <= 4:
                break
            _aplicar_decimate_passo(obj, (alvo_tris * 0.985) / float(tris_pos), preservar_arestas=False)
            if (novo_tris := malha_triangulada(obj)) >= tris_pos:
                break
            tris_pos = novo_tris
    return tris_pos


def _remesh_voxel_preservando_partes(
    obj, *, eh_organico=True, max_encolhimento_h=0.10, aplicar_csmooth=True, permitir_solidify=True
):
    """Mantém a injeção da tentativa de voxel pela fachada de reparo."""
    return _remesh_com_guarda(
        obj, eh_organico=eh_organico, max_encolhimento_h=max_encolhimento_h,
        aplicar_csmooth=aplicar_csmooth, permitir_solidify=permitir_solidify,
        tentativa=_rodar_tentativa_voxel,
    )


def _tentar_voxel_pre_dec(
    obj, backup_pre_dec, *, aplicar_csmooth: bool, permitir_solidify: bool = True, tentar_partes_vazadas: bool = False
) -> tuple[bool, None]:
    """Restaura backup pre-decimate, tenta voxel remesh e cai para a malha decimada se falhar."""
    dec_backup = obj.data.copy() if backup_pre_dec is not None else None
    if backup_pre_dec is not None:
        _trocar_mesh_seguro(obj, backup_pre_dec)
    if (tentar_partes_vazadas and _remesh_voxel_partes_vazadas(obj)) or _remesh_voxel_preservando_partes(
        obj, eh_organico=True, aplicar_csmooth=aplicar_csmooth, permitir_solidify=permitir_solidify
    ):
        if dec_backup is not None and dec_backup.users == 0:
            bpy.data.meshes.remove(dec_backup)
        return True, None
    if dec_backup is not None:
        _trocar_mesh_seguro(obj, dec_backup)
    return False, None


def decimar(obj, alvo_tris: int, proteger_cabeca_maos: bool = False, *, taubin_fn=None, eh_organico: bool | None = None, angulo_sharp_graus: float = 38.0, permitir_bordas_abertas: bool = False, permitir_vazado: bool | None = None) -> int:
    _ = taubin_fn
    if (not permitir_bordas_abertas) and bool(obj.get("forge3d_capa_tubo_aberto")):
        if _solidificar_capa_aberta_low(obj):
            if alvo_tris > 0 and malha_triangulada(obj) > alvo_tris:
                _decimar_progressivo(obj, alvo_tris, False)
            _garantir_orientacao_mesh(obj)
            return malha_triangulada(obj)
    ja_voxel_retry = _consumir_voxel_retry_feito(obj)
    forcar_voxel_retry = (
        not ja_voxel_retry
        and not permitir_bordas_abertas
        and os.environ.get("FORGE3D_RETRY_VOXEL_SOLIDIFY", "").strip() == "1"
    )
    if alvo_tris <= 0 or (tris := malha_triangulada(obj)) <= alvo_tris:
        if forcar_voxel_retry:
            eh_org_flag = bool(proteger_cabeca_maos) if eh_organico is None else bool(eh_organico)
            _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=eh_org_flag)
            if alvo_tris > 0 and malha_triangulada(obj) > alvo_tris:
                _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos and eh_org_flag, preservar_arestas=not eh_org_flag)
        return malha_triangulada(obj)
    permitir_vazado_eff = bool(permitir_vazado) if permitir_vazado is not None else bool(hasattr(obj, "get") and obj.get("_forge3d_permitir_vazado"))
    vazado_estanque = False
    if permitir_vazado_eff and not permitir_bordas_abertas:
        nm_vz, _nv_vz, bnd_vz = _contar_topo_bm(obj, weld_dist=0.0)
        vazado_estanque = (bnd_vz == 0 and nm_vz == 0 and not _tem_conflito_winding_bm(obj))
    casca_vai_voxel = False
    if not permitir_bordas_abertas and not vazado_estanque:
        raw_nm, _rv, raw_open = _contar_topo_bm(obj, weld_dist=0.0)
        w_nm, _wv, w_open = _contar_topo_bm(obj, weld_dist=1.8e-5)
        exts_pre = _extensoes_mesh(obj.data)
        vs_pre = max(0.001, min(0.004, (max(exts_pre) if exts_pre else 1.0) / 420.0))
        # Casca dupla fina precisa ir intacta para Solidify+Voxel; reparar_malha antes costura/esmaga as duas paredes.
        casca_vai_voxel = (w_open >= 20 or w_nm >= 20) and _eh_casca_fina_oca(obj, vs_pre)
        if not casca_vai_voxel and ((raw_open - w_open) >= 16 or (raw_nm - w_nm) >= 16):
            reparar_malha(obj, permitir_bordas_abertas=False)
            tris = malha_triangulada(obj)
            if tris <= alvo_tris:
                return tris
    if not (bool(proteger_cabeca_maos) if eh_organico is None else bool(eh_organico)):
        exts_hs = _extensoes_mesh(obj.data)
        espesso_hs = max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.035
        tem_conflito_pre = (not permitir_bordas_abertas) and _tem_conflito_winding_bm(obj)
        precisa_voxel_hs = (not vazado_estanque) and (
            forcar_voxel_retry or casca_vai_voxel or (espesso_hs and tem_conflito_pre) or (
                max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.08 and _contar_topo_bm(obj, weld_dist=1.8e-5)[2] >= 20
            )
        )
        voxel_hs = (
            (
                (permitir_vazado_eff and _remesh_voxel_partes_vazadas(obj))
                or _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=False, permitir_solidify=True)
            )
            if (not permitir_bordas_abertas and precisa_voxel_hs)
            else False
        )
        backup_hs = obj.data.copy() if (not permitir_bordas_abertas and not voxel_hs and obj.data is not None) else None
        try:
            _marcar_arestas_sharp(obj, angulo_sharp_graus)
            _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
            if permitir_vazado_eff and not permitir_bordas_abertas:
                nm_pd, _nv_pd, bnd_pd = _contar_topo_bm(obj, weld_dist=0.0)
                if nm_pd > 0 or bnd_pd > 0:
                    _kbw.sellar_costuras_kitbash(obj, permitir_vazado=True)
            nm_fin_hs, _nv_fhs, bnd_fin_hs = _contar_topo_bm(obj, weld_dist=1.8e-5)
            precisa_fb_hs = (
                (nm_fin_hs > 0 or bnd_fin_hs > 0 or _tem_conflito_winding_bm(obj))
                if permitir_vazado_eff
                else (espesso_hs and (tem_conflito_pre or _tem_conflito_winding_bm(obj) or bnd_fin_hs > 0))
            )
            if (not permitir_bordas_abertas) and (not voxel_hs) and precisa_fb_hs:
                ok_fb, backup_hs = _tentar_voxel_pre_dec(
                    obj, backup_hs, aplicar_csmooth=False, permitir_solidify=True, tentar_partes_vazadas=permitir_vazado_eff
                )
                if ok_fb:
                    _marcar_arestas_sharp(obj, angulo_sharp_graus)
                    _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
        finally:
            if backup_hs is not None and backup_hs.users == 0:
                bpy.data.meshes.remove(backup_hs)
        if not permitir_bordas_abertas:
            _garantir_orientacao_mesh(obj)
        return malha_triangulada(obj)
    tem_conflito_org = (not permitir_bordas_abertas) and _tem_conflito_winding_bm(obj)
    if (voxel_tentado := (not permitir_bordas_abertas and (forcar_voxel_retry or casca_vai_voxel or tem_conflito_org or (tris > max(alvo_tris * 2, 40_000) and _contar_nao_manifold(obj, weld_dist=1e-6)[0] >= 20)))):
        _remesh_voxel_preservando_partes(obj)
    backup_pre_dec = obj.data.copy() if (not permitir_bordas_abertas and not voxel_tentado and obj.data is not None) else None
    try:
        tris_pos = _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
        if (not permitir_bordas_abertas) and not voxel_tentado and (
            (proteger_cabeca_maos and (tris_pos > alvo_tris or _contar_nao_manifold(obj)[0] >= 20))
            or _tem_conflito_winding_bm(obj)
        ):
            ok_org, backup_pre_dec = _tentar_voxel_pre_dec(obj, backup_pre_dec, aplicar_csmooth=True)
            if ok_org:
                _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
    finally:
        if backup_pre_dec is not None and backup_pre_dec.users == 0:
            bpy.data.meshes.remove(backup_pre_dec)
    if proteger_cabeca_maos and obj.data.vertices:
        bm_pos = bmesh.new()
        bm_pos.from_mesh(obj.data)
        _relaxar_arestas_dobradas_bm(bm_pos, passadas=4)
        bm_pos.to_mesh(obj.data)
        bm_pos.free()
        obj.data.update()
    if not permitir_bordas_abertas:
        _garantir_orientacao_mesh(obj)
    return malha_triangulada(obj)
