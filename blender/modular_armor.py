"""Modulo de geracao e transferencia de pesos para sets modulares e armaduras (bpy puro, I9).

Suporta 2 categorias fisicas:
1. Skinned Deformavel (peitoral, calcas, botas, luvas):
   Carrega vestuario (.mhclo MakeHuman CC0 ou malha), alinha ao corpo base de 23 ossos
   (godot-humanoid@1), transfere pesos de vertex groups via modificador DATA_TRANSFER e
   exporta GLB game-ready com esqueleto e pesos perfeitamente mapeados sem rasgos nas juncoes.
2. Acessorios Socket Rigidos (elmo, ombreiras, escudo):
   Ajusta pivo/origem para o encaixe articular do osso alvo (Head, Shoulder.L, LowerArm.L)
   e exporta GLB estanque sem deformacao esqueletica para fixacao via BoneAttachment3D ou
   Attachment R15 (HatAttachment, LeftCollarAttachment, LeftGripAttachment).

Uso: blender -b --python blender/modular_armor.py -- <job.json>
"""

from __future__ import annotations

import json
import math
import os
import sys
from typing import Any

import bpy
from mathutils import Vector

_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_DIR)
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

try:
    import autorig
    import smart_fit
except ImportError:
    from blender import autorig, smart_fit

MACRO_PADRAO = {
    "gender": 0.0,
    "age": 0.45,
    "muscle": 0.55,
    "weight": 0.48,
    "height": 0.45,
    "cupsize": 0.55,
    "firmness": 0.5,
    "proportions": 0.8,
    "race": {"asian": 0.1, "caucasian": 0.5, "african": 0.4},
}



if __package__:
    from .armor_transferencia import (  # noqa: F401
        _OSSOS_SOCKET_PADRAO,
        _OSSOS_R15_PADRAO,
        _OSSOS_AA_PADRAO,
        _OSSOS_POR_ESQUELETO,
        _osso_socket,
        _SKINNED_PADRAO,
        _encontrar_mhclo,
        _criar_armadura,
        _transferir_pesos_esqueleto,
    )
    from .armor_estilo import (  # noqa: F401
        _CORES_PROMPT,
        _parse_cor_hex,
        _resolver_estilo_visual,
    )
    from .armor_uv import (  # noqa: F401
        _UV_GRID_ARMOR,
        _area_tri_2d_uv,
        _area_tri_3d_vec,
        _orientar_ccw_2d,
        _clip_tri_2d_area,
        _grupo_uv_sobreposto,
        _uv_saudavel,
        _empacotar_shelves_uv,
        _fallback_uv_disjunto_bmesh,
        _garantir_uv,
    )
    from .armor_texturas import (  # noqa: F401
        _criar_imagem_tinta,
        _tingir_imagem,
        _TEXTURA_POR_ZONA,
        _carregar_textura_pbr_local,
        _vincular_micro_relevo_bsdf,
        _tingir_textura_preservando_trama,
        _vincular_textura_base_color,
        _criar_material_pbr_zona,
    )
    from .armor_materiais import (  # noqa: F401
        _inferir_arquivo_textura_slot,
        _NOMES_VAZADOS_MAKEHUMAN,
        _nome_material_vaza_origem,
        _aplicar_estilo_visual,
    )
    from .armor_escudo import (  # noqa: F401
        _criar_escudo_procedural,
    )
    from .armor_primitivas import (  # noqa: F401
        _adicionar_caixa_chanfrada,
        _atribuir_mat_novas_faces,
        _adicionar_loft_fechado_bm,
        _adicionar_toro_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _aplicar_suavizacao_modular,
        _bmesh_criar_objeto_multimat,
    )
    from .armor_mochila_capa import (  # noqa: F401
        _criar_mochila_procedural,
        _criar_capa_procedural,
        _criar_mochila_capa_procedural,
    )
    from .armor_acessorios import (  # noqa: F401
        _criar_orbe_arcano_procedural,
        _criar_espada_arcana_procedural,
        _criar_sela_montaria_procedural,
    )
    from .armor_manifold import (  # noqa: F401
        _fechar_ciclos_borda_fan_armor,
        _corrigir_orientacao_componentes_bm,
        _limpar_malha_manifold,
    )
    from .armor_socket import (  # noqa: F401
        _aplicar_transformes,
        _MAT_GLTF_PARA_BL_LINHAS,
        _ajustar_pivo_socket,
    )
    from .armor_finalizacao import (  # noqa: F401
        _limpar_helpers_humano,
        _tem_normal_map,
        _medir_geometria,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from armor_transferencia import (  # noqa: F401
        _OSSOS_SOCKET_PADRAO,
        _OSSOS_R15_PADRAO,
        _OSSOS_AA_PADRAO,
        _OSSOS_POR_ESQUELETO,
        _osso_socket,
        _SKINNED_PADRAO,
        _encontrar_mhclo,
        _criar_armadura,
        _transferir_pesos_esqueleto,
    )
    from armor_estilo import (  # noqa: F401
        _CORES_PROMPT,
        _parse_cor_hex,
        _resolver_estilo_visual,
    )
    from armor_uv import (  # noqa: F401
        _UV_GRID_ARMOR,
        _area_tri_2d_uv,
        _area_tri_3d_vec,
        _orientar_ccw_2d,
        _clip_tri_2d_area,
        _grupo_uv_sobreposto,
        _uv_saudavel,
        _empacotar_shelves_uv,
        _fallback_uv_disjunto_bmesh,
        _garantir_uv,
    )
    from armor_texturas import (  # noqa: F401
        _criar_imagem_tinta,
        _tingir_imagem,
        _TEXTURA_POR_ZONA,
        _carregar_textura_pbr_local,
        _vincular_micro_relevo_bsdf,
        _tingir_textura_preservando_trama,
        _vincular_textura_base_color,
        _criar_material_pbr_zona,
    )
    from armor_materiais import (  # noqa: F401
        _inferir_arquivo_textura_slot,
        _NOMES_VAZADOS_MAKEHUMAN,
        _nome_material_vaza_origem,
        _aplicar_estilo_visual,
    )
    from armor_escudo import (  # noqa: F401
        _criar_escudo_procedural,
    )
    from armor_primitivas import (  # noqa: F401
        _adicionar_caixa_chanfrada,
        _atribuir_mat_novas_faces,
        _adicionar_loft_fechado_bm,
        _adicionar_toro_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _aplicar_suavizacao_modular,
        _bmesh_criar_objeto_multimat,
    )
    from armor_mochila_capa import (  # noqa: F401
        _criar_mochila_procedural,
        _criar_capa_procedural,
        _criar_mochila_capa_procedural,
    )
    from armor_acessorios import (  # noqa: F401
        _criar_orbe_arcano_procedural,
        _criar_espada_arcana_procedural,
        _criar_sela_montaria_procedural,
    )
    from armor_manifold import (  # noqa: F401
        _fechar_ciclos_borda_fan_armor,
        _corrigir_orientacao_componentes_bm,
        _limpar_malha_manifold,
    )
    from armor_socket import (  # noqa: F401
        _aplicar_transformes,
        _MAT_GLTF_PARA_BL_LINHAS,
        _ajustar_pivo_socket,
    )
    from armor_finalizacao import (  # noqa: F401
        _limpar_helpers_humano,
        _tem_normal_map,
        _medir_geometria,
    )

def gerar_modular_armor(job: dict) -> dict[str, Any]:
    """Processa peca do set (skinned ou socket) e grava template_armor.glb + relatorio.json."""
    saida = str(job.get("saida") or ".").strip()
    os.makedirs(saida, exist_ok=True)

    parte = str(job.get("parte") or "peitoral").strip().lower()
    if parte == "calças":
        parte = "calcas"

    esqueleto = str(job.get("esqueleto") or "godot-humanoid@1").strip()
    osso_alvo = str(job.get("osso") or _osso_socket(parte, esqueleto))

    if job.get("skinned") is not None:
        skinned = bool(job["skinned"])
    else:
        skinned = _SKINNED_PADRAO.get(parte, False)

    limite_tri = int(job.get("limite_triangulos") or 10000)
    origem_raw = str(job.get("origem") or job.get("mhclo") or "").strip()
    if origem_raw and os.path.splitext(origem_raw)[1].lower() in (".png", ".jpg", ".jpeg", ".webp"):
        if os.path.isfile(origem_raw) and not job.get("textura"):
            job = dict(job, textura=origem_raw)
        origem_raw = ""

    # Limpa cena inicial
    bpy.ops.wm.read_factory_settings(use_empty=True)

    subpasta = "clothes"
    if parte in ("cabelo", "capa") and "hair" in origem_raw:
        subpasta = "hair"
    mhclo_path = _encontrar_mhclo(origem_raw, subpasta=subpasta) if origem_raw else None

    eh_procedural = False
    human = None
    cloth = None
    if not mhclo_path and not skinned and parte in ("escudo", "mochila", "capa", "asas", "orbe", "arma", "sela"):
        eh_procedural = True
        if parte == "escudo":
            cloth = _criar_escudo_procedural()
            mhclo_path = "procedural://escudo"
        elif parte == "mochila":
            cloth = _criar_mochila_procedural()
            mhclo_path = "procedural://mochila"
        elif parte in ("capa", "asas"):
            cloth = _criar_capa_procedural()
            mhclo_path = f"procedural://{parte}"
        elif parte == "orbe":
            cloth = _criar_orbe_arcano_procedural()
            mhclo_path = "procedural://orbe"
        elif parte == "arma":
            cloth = _criar_espada_arcana_procedural()
            mhclo_path = "procedural://arma"
        elif parte == "sela":
            cloth = _criar_sela_montaria_procedural()
            mhclo_path = "procedural://sela"
    else:
        from bl_ext.user_default.mpfb.services.humanservice import HumanService
        from bl_ext.user_default.mpfb.services.targetservice import TargetService

        # 1. Cria humano base com macro CC0 para alinhamento anatomico (+Y frente canonica)
        macro = TargetService.get_default_macro_info_dict()
        macro.update(MACRO_PADRAO)
        if isinstance(job.get("macro"), dict):
            macro.update(job["macro"])
        human = HumanService.create_human(scale=0.1, macro_detail_dict=macro)

        # 2. Localiza e carrega vestuario .mhclo ANTES de bake_targets para casar proporcoes exatas
        if not mhclo_path:
            if parte in ("elmo", "capacete"):
                mhclo_path = _encontrar_mhclo("fedora01", subpasta="clothes")
                cloth = HumanService.add_mhclo_asset(
                    mhclo_path, human, asset_type="Clothes", subdiv_levels=0, set_up_rigging=False
                )
            elif parte in ("botas", "shoes"):
                mhclo_path = _encontrar_mhclo("shoes01", subpasta="clothes")
                cloth = HumanService.add_mhclo_asset(
                    mhclo_path, human, asset_type="Clothes", subdiv_levels=0, set_up_rigging=False
                )
            else:
                mhclo_path = _encontrar_mhclo("male_casualsuit01", subpasta="clothes")
                cloth = HumanService.add_mhclo_asset(
                    mhclo_path, human, asset_type="Clothes", subdiv_levels=0, set_up_rigging=False
                )
        else:
            cloth = HumanService.add_mhclo_asset(
                mhclo_path, human, asset_type="Clothes", subdiv_levels=0, set_up_rigging=False
            )

        if cloth is None or cloth.type != "MESH":
            raise RuntimeError(f"falha ao carregar peca de vestuario '{mhclo_path}'")

        TargetService.bake_targets(human)
        _limpar_helpers_humano(human)

        # Desvincula de human e orienta MPFB2 (-Y) para frente canonica (+Y) antes de auto-rig
        cloth.parent = None
        if not eh_procedural:
            human.rotation_euler.z = math.pi
            cloth.rotation_euler.z = math.pi
        _aplicar_transformes(human)

    if cloth is None or cloth.type != "MESH":
        raise RuntimeError(f"falha ao carregar peca de vestuario '{mhclo_path}'")
    _aplicar_transformes(cloth)

    rig_obj = None
    cabeca_osso = None
    matriz_osso = None
    if skinned and human is not None:
        rig_obj, _ = autorig.auto_rigar_humanoide(human, esqueleto, _criar_armadura)
        if osso_alvo in rig_obj.data.bones:
            bone = rig_obj.data.bones[osso_alvo]
            matriz_osso = bone.matrix_local.copy()
            cabeca_osso = bone.head_local.copy()
    elif human is not None:
        rig_tmp, _ = autorig.auto_rigar_humanoide(human, esqueleto, _criar_armadura)
        if osso_alvo in rig_tmp.data.bones:
            bone = rig_tmp.data.bones[osso_alvo]
            matriz_osso = bone.matrix_local.copy()
            if parte == "orbe":
                # Centro da palma da mao, nunca punho/joelhos
                cabeca_osso = (bone.head_local + bone.tail_local) * 0.5
                matriz_osso.translation = cabeca_osso
            elif parte in ("capa", "mochila", "asas"):
                cabeca_osso = (bone.head_local + bone.tail_local) * 0.5 + Vector((0.0, -0.10, 0.0))
                matriz_osso.translation = cabeca_osso
            else:
                cabeca_osso = bone.head_local.copy()
        bpy.data.objects.remove(rig_tmp, do_unlink=True)

    # Fecha bordas abertas antes do decimate para estabilizar orcamento de triangulos e UVs
    _limpar_malha_manifold(cloth)
    for _ in range(3):
        tris_atuais, _, _ = _medir_geometria(cloth)
        if tris_atuais <= limite_tri or tris_atuais <= 0:
            break
        ratio = max(0.02, min(0.98, float(max(4, limite_tri - 4)) / float(tris_atuais)))
        mod_dec = cloth.modifiers.new(name="DecimateArmor", type="DECIMATE")
        mod_dec.ratio = ratio
        bpy.context.view_layer.objects.active = cloth
        bpy.ops.object.modifier_apply(modifier="DecimateArmor")
        _limpar_malha_manifold(cloth)
    angulo_pos = cloth.get("forge3d_angulo_suave") if hasattr(cloth, "get") else None
    if angulo_pos is None and eh_procedural:
        angulo_pos = {"arma": 36.0, "capa": 65.0, "asas": 65.0}.get(parte, 48.0)
    if angulo_pos is not None:
        _aplicar_suavizacao_modular(cloth, float(angulo_pos))
    _aplicar_estilo_visual(cloth, job)

    sf_cfg = job.get("smart_fit")
    smart_fit_res: dict[str, Any] = {}
    grip_info: dict[str, Any] | None = None
    if parte == "arma" or (isinstance(sf_cfg, dict) and sf_cfg.get("auto_grip")):
        if smart_fit.HAS_BPY:
            frac_cabo = tuple(sf_cfg.get("fracao_cabo") or (0.05, 0.35)) if isinstance(sf_cfg, dict) else (0.05, 0.35)
            grip_info = smart_fit.auto_grip_cilindrico(
                cloth, fracao_cabo=(float(frac_cabo[0]), float(frac_cabo[1]))
            )

    if sf_cfg and smart_fit.HAS_BPY and human is not None:
        sf_dict = sf_cfg if isinstance(sf_cfg, dict) else {}
        folga_m = float(sf_dict.get("folga_m") or smart_fit.FOLGA_CONTATO_PADRAO_M)
        if sf_cfg is True or sf_dict.get("encaixar_contato", True):
            smart_fit_res["encaixar_contato"] = smart_fit.encaixar_contato_bvh(
                cloth,
                human,
                direcao=sf_dict.get("direcao"),
                folga_m=folga_m,
            )
            _aplicar_transformes(cloth)
        if sf_dict.get("conformar_anatomico"):
            smart_fit_res["conformar_anatomico"] = smart_fit.conformar_anatomico(
                cloth,
                human,
                folga_m=folga_m,
                usar_surface_deform=bool(sf_dict.get("usar_surface_deform", True)),
            )
            _limpar_malha_manifold(cloth)
        if sf_dict.get("recortar_oclusao"):
            smart_fit_res["recortar_oclusao"] = smart_fit.recortar_oclusao_interna(
                human,
                [cloth],
                dist_max_m=float(sf_dict.get("dist_max_m", 0.035)),
                limiar_cobertura=float(sf_dict.get("limiar_cobertura", 0.85)),
            )
        if "conformar_anatomico" in smart_fit_res or "recortar_oclusao" in smart_fit_res:
            _garantir_uv(cloth, forcar=True)

    if skinned and rig_obj is not None and human is not None:
        _aplicar_transformes(rig_obj)
        _transferir_pesos_esqueleto(human, cloth, rig_obj, parte=parte)
        if isinstance(sf_cfg, dict) and sf_cfg.get("conformar_punho") and smart_fit.HAS_BPY:
            smart_fit_res["conformar_punho"] = smart_fit.conformar_punho_ao_cabo(
                rig_obj,
                lado=str(sf_cfg.get("lado") or "R"),
                grip_info=sf_cfg.get("grip_info") or grip_info,
            )
        bpy.data.objects.remove(human, do_unlink=True)
        rig_obj.location = Vector((0.0, 0.0, 0.0))
        rig_obj.scale = Vector((1.0, 1.0, 1.0))
        cloth.location = Vector((0.0, 0.0, 0.0))
        cloth.scale = Vector((1.0, 1.0, 1.0))
    else:
        if human is not None:
            bpy.data.objects.remove(human, do_unlink=True)
        _ajustar_pivo_socket(cloth, parte, osso_alvo, cabeca_osso, matriz_osso=matriz_osso)

    tris_final, verts_final, bbox_m = _medir_geometria(cloth)

    # Exporta GLB
    nome_glb = "template_armor.glb"
    caminho_glb = os.path.join(saida, nome_glb)

    bpy.ops.object.select_all(action="DESELECT")
    if skinned and rig_obj is not None:
        rig_obj.select_set(True)
        cloth.select_set(True)
        bpy.context.view_layer.objects.active = cloth
    else:
        cloth.select_set(True)
        bpy.context.view_layer.objects.active = cloth

    export_kwargs: dict[str, Any] = {
        "filepath": caminho_glb,
        "use_selection": True,
        "export_format": "GLB",
        "export_animations": False,
    }
    if _tem_normal_map(cloth):
        export_kwargs["export_tangents"] = True
    bpy.ops.export_scene.gltf(**export_kwargs)

    escala_preservada = bool(skinned and float(job.get("altura_metros", 1.72)) >= 1.2)
    relatorio: dict[str, Any] = {
        "ok": True,
        "armadura_modular": True,
        "parte": parte,
        "skinned": skinned,
        "escala_preservada": escala_preservada,
        "esqueleto": esqueleto if skinned else None,
        "ossos": len(rig_obj.data.bones) if (skinned and rig_obj is not None) else 0,
        "osso": osso_alvo,
        "mhclo": mhclo_path,
        "triangulos": tris_final,
        "vertices": verts_final,
        "bbox_m": bbox_m,
        "arquivo": nome_glb,
    }
    if grip_info is not None:
        relatorio["grip_cilindrico"] = grip_info
    if smart_fit_res:
        relatorio["smart_fit"] = smart_fit_res

    caminho_rel = os.path.join(saida, "relatorio.json")
    with open(caminho_rel, "w", encoding="utf-8") as f:
        json.dump(relatorio, f, indent=2, ensure_ascii=False)

    return relatorio


def main() -> int:
    if "--" not in sys.argv:
        print("uso: blender -b --python blender/modular_armor.py -- <job.json>", file=sys.stderr)
        return 1
    job_file = sys.argv[sys.argv.index("--") + 1]
    with open(job_file, encoding="utf-8") as f:
        job = json.load(f)
    gerar_modular_armor(job)
    return 0


if __name__ == "__main__":
    main()
