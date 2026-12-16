"""Passes Cycles (BaseColor, Normal, AO, Hints) e helpers de preparacao de cena para bake PBR."""

from __future__ import annotations

import math
import os
import sys
from array import array

try:
    import bmesh
    import bpy
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_emissive as _emissive
    from . import bake_pbr_maps as _maps
    from . import bake_pbr_nativo as _nat
    from . import bake_pbr_proj as _proj
    from . import bake_pbr_shaders as _sh
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_config as _cfg
    import bake_pbr_emissive as _emissive
    import bake_pbr_maps as _maps
    import bake_pbr_nativo as _nat
    import bake_pbr_proj as _proj
    import bake_pbr_shaders as _sh


def _margem_bake_px(px: int, *, submapa: bool = False) -> int:
    """Margem proporcional de sangria de ilhas UV para evitar costuras/seams em mipmaps."""
    return max(4 if submapa else 6, min(16, int(px) // 128))


def _calcular_passo_zona_x(mesh) -> float:
    if mesh is None or not getattr(mesh, "vertices", None):
        return 6.0
    max_abs_x = max((abs(v.co.x) for v in mesh.vertices), default=0.0)
    return max(6.0, float(math.ceil(max_abs_x * 2.0 + 4.0)))


def _deslocar_zonas_uv(obj, pbr_zonas: list[dict] | None, passo_zona_x: float = 6.0) -> bool:
    if not pbr_zonas or not obj.data.uv_layers:
        return False
    bm_z = bmesh.new()
    zonas_deslocadas = False
    try:
        bm_z.from_mesh(obj.data)
        bm_z.verts.ensure_lookup_table()
        uv_z = bm_z.loops.layers.uv.active
        if uv_z is None:
            return False
        vis_z: set = set()
        comps_z: list[list] = []
        for v0 in bm_z.verts:
            if v0 in vis_z:
                continue
            pilha_z, comp_z = [v0], []
            vis_z.add(v0)
            while pilha_z:
                vc = pilha_z.pop()
                comp_z.append(vc)
                for ed in vc.link_edges:
                    vn = ed.other_vert(vc)
                    if vn not in vis_z:
                        vis_z.add(vn)
                        pilha_z.append(vn)
            comps_z.append(comp_z)
        if len(comps_z) <= 1:
            return False
        for comp_z in comps_z:
            us_c = [lp[uv_z].uv.x for v in comp_z for lp in v.link_loops]
            vs_c = [lp[uv_z].uv.y for v in comp_z for lp in v.link_loops]
            if not us_c:
                continue
            u_m = sum(us_c) / float(len(us_c))
            v_m = sum(vs_c) / float(len(vs_c))
            z_escolhida, melhor_dist = 0, 1e9
            for idx_z, z_cfg in enumerate(pbr_zonas):
                faixa = z_cfg.get("uv_faixa") if isinstance(z_cfg, dict) else None
                if isinstance(faixa, (list, tuple)) and len(faixa) == 4:
                    u0, v0_f, u1, v1_f = float(faixa[0]), float(faixa[1]), float(faixa[2]), float(faixa[3])
                    du = 0.0 if u0 <= u_m <= u1 else min(abs(u_m - u0), abs(u_m - u1))
                    dv = 0.0 if v0_f <= v_m <= v1_f else min(abs(v_m - v0_f), abs(v_m - v1_f))
                    if du + dv < melhor_dist:
                        melhor_dist = du + dv
                        z_escolhida = idx_z
            dx_z = float(z_escolhida) * passo_zona_x
            if abs(dx_z) > 1e-6:
                for v in comp_z:
                    v.co.x += dx_z
                zonas_deslocadas = True
        if zonas_deslocadas:
            bm_z.to_mesh(obj.data)
            obj.data.update()
        return zonas_deslocadas
    finally:
        bm_z.free()


def _preparar_projecao_high(
    high_obj,
    nome_base: str,
    colecao,
    tem_zonas: bool,
    img_origem,
    img_met,
    img_rough,
    imgs_vistas: dict[str, object],
    imgs_hints_vistas: dict[str, tuple[object | None, object | None]] | None = None,
):
    """Projeta UVs ortograficas 4-vistas ou 1-vista (fallback) + oclusao BVH em ``high_obj``."""
    cam_obj = cam_data = nome_visivel = None
    vistas_dados: list[tuple[str, object, str, str | None, tuple[float, float, float]]] = []
    if tem_zonas:
        return cam_obj, cam_data, nome_visivel, vistas_dados

    precisa_hints = img_met is not None or img_rough is not None or bool(imgs_hints_vistas)
    if imgs_vistas or imgs_hints_vistas:
        min_v, max_v = _cfg._calcular_bbox_mundo(high_obj)
        cam_obj, cam_data = _proj._criar_camera_ortografica_frontal(
            f"{nome_base}_cam_proj_tmp", min_v, max_v, colecao
        )
        chaves_proj = list(dict.fromkeys([*imgs_vistas.keys(), *(imgs_hints_vistas or {}).keys()]))
        uvs_necessarias = [
            _proj._VISTAS_ORTO_DEF[vk]["uv"] for vk in chaves_proj if vk in _proj._VISTAS_ORTO_DEF
        ]
        if precisa_hints and "UV_Camera_Front" not in uvs_necessarias:
            uvs_necessarias.append("UV_Camera_Front")
        _proj._podar_uv_layers_high(high_obj, uvs_necessarias)
        for vista_key in chaves_proj:
            if vista_key not in _proj._VISTAS_ORTO_DEF:
                continue
            meta_v = _proj._VISTAS_ORTO_DEF[vista_key]
            img_v = imgs_vistas.get(vista_key)
            uv_bbox = (
                _proj._detectar_bbox_uv_foreground(img_v)
                if img_v is not None
                else (0.0, 1.0, 0.0, 1.0)
            )
            _proj._projetar_uv_ortografica_bmesh(high_obj, vista_key, min_v, max_v, uv_bbox, meta_v["uv"])
            vis_attr = _proj._calcular_oclusao_direcao_bmesh(high_obj, meta_v["dir"], meta_v["vis"])
            if vista_key == "front":
                nome_visivel = vis_attr
            if img_v is not None:
                vistas_dados.append((vista_key, img_v, meta_v["uv"], vis_attr, meta_v["dir"]))
        if precisa_hints and "front" not in chaves_proj:
            _proj._projetar_uv_frontal_bmesh(
                high_obj, min_v, max_v, (0.0, 1.0, 0.0, 1.0), "UV_Camera_Front"
            )
            nome_visivel = _proj._calcular_oclusao_frontal_bmesh(high_obj)
        return cam_obj, cam_data, nome_visivel, vistas_dados

    if img_origem is not None or precisa_hints:
        min_v, max_v = _cfg._calcular_bbox_mundo(high_obj)
        cam_obj, cam_data = _proj._criar_camera_ortografica_frontal(
            f"{nome_base}_cam_proj_tmp", min_v, max_v, colecao
        )
        _proj._podar_uv_layers_high(high_obj, ["UV_Camera_Front"])
        uv_bbox = (
            _proj._detectar_bbox_uv_foreground(img_origem)
            if img_origem is not None
            else (0.0, 1.0, 0.0, 1.0)
        )
        _proj._projetar_uv_frontal_bmesh(high_obj, min_v, max_v, uv_bbox, "UV_Camera_Front")
        nome_visivel = _proj._calcular_oclusao_frontal_bmesh(high_obj)
    return cam_obj, cam_data, nome_visivel, vistas_dados


def _montar_vistas_hints_dados(
    high_obj,
    imgs_vistas: dict[str, object],
    imgs_hints_vistas: dict[str, tuple[object | None, object | None]] | None,
) -> list:
    """Emparelha hints PBR por vista com UV ortografica, atributo de oclusao e direcao."""
    if not imgs_hints_vistas or high_obj is None or getattr(high_obj, "data", None) is None:
        return []
    saida: list = []
    for vk, par_h in imgs_hints_vistas.items():
        if vk not in _proj._VISTAS_ORTO_DEF:
            continue
        im_m, im_r = par_h
        if im_m is None and im_r is None:
            continue
        meta_v = _proj._VISTAS_ORTO_DEF[vk]
        vis_attr = (
            meta_v["vis"]
            if high_obj.data.color_attributes.get(meta_v["vis"]) is not None
            else None
        )
        saida.append((vk, im_m, im_r, meta_v["uv"], vis_attr, meta_v["dir"], imgs_vistas.get(vk)))
    return saida


def _configurar_high_material(
    high_obj,
    nome_base: str,
    nome_cor: str,
    tem_cor_vertice: bool,
    tem_zonas: bool,
    tem_procedural: bool,
    preset_proc: str,
    pbr_zonas: list[dict] | None,
    detalhe_alto: dict | None,
    proteger_superficie: bool,
    img_origem,
    nome_visivel: str | None,
    vistas_dados: list,
):
    proc_mod = None
    usar_emit_proc = False
    met_escalar_orig = 0.0
    rough_escalar_orig: float | None = None

    if tem_zonas:
        proc_mod = __import__("procedural_pbr")
        usar_emit_proc = True
        ao_forca = float((detalhe_alto or {}).get("ao_cavidade_forca", 0.35) if isinstance(detalhe_alto, dict) else 0.35)
        high_mat = proc_mod.construir_shader_pbr_zonas_blender(
            f"{nome_base}_high_zonas_tmp",
            list(pbr_zonas or []),
            presets_pbr=proc_mod.PRESETS_PBR,
            img_paleta=img_origem,
            nome_cor_vertice=nome_cor if tem_cor_vertice else None,
            ao_cavidade_forca=ao_forca,
        )
    elif tem_procedural:
        proc_mod = __import__("procedural_pbr")
        usar_emit_proc = True
        high_mat = proc_mod.criar_material_procedural(preset_proc, nome_mat=f"{nome_base}_high_proc_tmp")
    elif vistas_dados:
        mat_src = high_obj.data.materials[0] if high_obj.data.materials else None
        if not tem_cor_vertice and mat_src is not None:
            met_escalar_orig, rough_escalar_orig = _maps._extrair_escalares_pbr_material(mat_src)
        high_mat = _sh._criar_material_high_multivista(
            f"{nome_base}_high_4v_tmp",
            vistas_dados,
            nome_cor=nome_cor if tem_cor_vertice else None,
            calibrar_vc=proteger_superficie,
        )
    elif tem_cor_vertice:
        high_mat = _sh._criar_material_high_vc(
            f"{nome_base}_high_bake_tmp",
            nome_cor,
            img_origem=img_origem,
            nome_uv="UV_Camera_Front",
            calibrar_vc=proteger_superficie,
            nome_visivel=nome_visivel,
        )
    else:
        mat_src = high_obj.data.materials[0] if high_obj.data.materials else None
        met_escalar_orig, rough_escalar_orig = _maps._extrair_escalares_pbr_material(mat_src)
        if mat_src is not None:
            high_mat = mat_src.copy()
            high_mat.name = f"{nome_base}_high_mat_tmp"
        elif img_origem is not None:
            high_mat = bpy.data.materials.new(f"{nome_base}_high_tex_tmp")
            high_mat.use_nodes = True
            nt_h = high_mat.node_tree
            bsdf_h = nt_h.nodes.get("Principled BSDF")
            tex_h = nt_h.nodes.new("ShaderNodeTexImage")
            tex_h.image = img_origem
            nt_h.links.new(tex_h.outputs["Color"], bsdf_h.inputs["Base Color"])
        else:
            high_mat = bpy.data.materials.new(f"{nome_base}_high_def_tmp")
            high_mat.use_nodes = True

    high_obj.data.materials.clear()
    high_obj.data.materials.append(high_mat)
    return high_mat, proc_mod, usar_emit_proc, met_escalar_orig, rough_escalar_orig


def _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_alvo, samples: int, margem: int) -> None:
    tex_bake.image = img_alvo
    tex_bake.select = True
    low_bake_mat.node_tree.nodes.active = tex_bake
    cena.cycles.samples = samples
    cena.render.bake.margin = margem
    _cfg._selecionar_high_para_low(high_obj, obj)


def _executar_passes_cycles(
    cena, obj, high_obj, high_mat, low_bake_mat, tex_bake, saida_dir: str, nome_base: str,
    px: int, px_sub: int, samples_bake: int, samples_ao: int, cage_extrusion: float, max_ray_dist: float,
    usar_emit_proc: bool, proc_mod, img_met, img_rough, img_origem, nome_cor: str, tem_cor_vertice: bool,
    nome_visivel: str | None, vistas_hints: list | None = None, usar_pbr_nativo: bool = False,
    high_mats_nativos: list | None = None, emissive_ativo_nativo: bool | None = None,
):
    cena.cycles.use_denoising = False
    cena.render.bake.use_selected_to_active = True
    cena.render.bake.use_cage = True
    cena.render.bake.cage_object = None
    cena.render.bake.cage_extrusion = cage_extrusion
    cena.render.bake.max_ray_distance = max_ray_dist
    cena.render.bake.use_clear = True
    _cfg._configurar_render_png_linear(cena)

    margem_bc = _margem_bake_px(px, submapa=False)
    margem_sub = _margem_bake_px(px_sub, submapa=True)
    img_bc_tmp = img_bc = img_nm_tmp = img_nm = img_ao_tmp = img_hints_tmp = high_hints_mat = img_em_nativo = None
    try:
        # 1. BaseColor em `px`
        nome_bc = f"{nome_base}_baseColor.png"
        path_bc = os.path.join(saida_dir, nome_bc)
        img_bc_tmp = bpy.data.images.new(f"{nome_base}_bc_tmp", width=px, height=px, alpha=False)
        img_bc_tmp.colorspace_settings.name = "sRGB"
        _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_bc_tmp, samples_bake, margem_bc)
        if usar_pbr_nativo and high_mats_nativos:
            tokens_bc = _nat.configurar_saida_basecolor_emit_nativos(high_mats_nativos)
            try:
                _cfg._executar_bake_seguro(cena, mapa="baseColor", type="EMIT")
            finally:
                _nat.restaurar_saidas_nativos(tokens_bc)
        elif usar_emit_proc and proc_mod is not None:
            proc_mod.configurar_saida_albedo_emit(high_mat)
            _cfg._executar_bake_seguro(cena, mapa="baseColor", type="EMIT")
            proc_mod.configurar_saida_pbr_bsdf(high_mat)
        else:
            bsdf_h = high_mat.node_tree.nodes.get("Principled BSDF") if high_mat else None
            met_ant = None
            if bsdf_h is not None and "Metallic" in bsdf_h.inputs:
                met_ant = float(bsdf_h.inputs["Metallic"].default_value)
                bsdf_h.inputs["Metallic"].default_value = 0.0
            cena.render.bake.use_pass_direct = False
            cena.render.bake.use_pass_indirect = False
            cena.render.bake.use_pass_color = True
            _cfg._executar_bake_seguro(cena, mapa="baseColor", type="DIFFUSE")
            if bsdf_h is not None and met_ant is not None:
                bsdf_h.inputs["Metallic"].default_value = met_ant
        img_bc = _maps._salvar_e_recarregar_png(img_bc_tmp, path_bc, "sRGB", cena)
        img_bc_tmp = None

        # 2. Normal (TANGENT) em `px_sub` (sem contaminacao Sobel do BaseColor)
        nome_nm = f"{nome_base}_normal.png"
        path_nm = os.path.join(saida_dir, nome_nm)
        img_nm_tmp = bpy.data.images.new(f"{nome_base}_nm_tmp", width=px_sub, height=px_sub, alpha=False)
        img_nm_tmp.colorspace_settings.name = "Non-Color"
        cena.render.bake.normal_space = "TANGENT"
        cena.render.bake.normal_r, cena.render.bake.normal_g, cena.render.bake.normal_b = "POS_X", "POS_Y", "POS_Z"
        _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_nm_tmp, samples_bake, margem_sub)
        _cfg._executar_bake_seguro(cena, mapa="normal", type="NORMAL")
        _maps._corrigir_normais_invertidas(img_nm_tmp, px_sub)
        img_nm = _maps._salvar_e_recarregar_png(img_nm_tmp, path_nm, "Non-Color", cena)
        img_nm_tmp = None

        # 3. ORM via AO + hints opcionais/procedurais em `px_sub`
        img_ao_tmp = bpy.data.images.new(f"{nome_base}_ao_tmp", width=px_sub, height=px_sub, alpha=False)
        img_ao_tmp.colorspace_settings.name = "Non-Color"
        _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_ao_tmp, samples_ao, margem_sub)
        _cfg._executar_bake_seguro(cena, mapa="ao", type="AO")

        if usar_pbr_nativo and high_mats_nativos:
            img_hints_tmp = bpy.data.images.new(f"{nome_base}_hints_tmp", width=px_sub, height=px_sub, alpha=False)
            img_hints_tmp.colorspace_settings.name = "Non-Color"
            _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_hints_tmp, samples_bake, margem_sub)
            tokens_orm = _nat.configurar_saida_orm_emit_nativos(high_mats_nativos)
            try:
                _cfg._executar_bake_seguro(cena, mapa="orm", type="EMIT")
            finally:
                _nat.restaurar_saidas_nativos(tokens_orm)
            em_nat_ok = (
                bool(emissive_ativo_nativo)
                if emissive_ativo_nativo is not None
                else _nat.objeto_tem_emissive_nativo(high_mats_nativos)
            )
            if em_nat_ok:
                img_em_nativo = bpy.data.images.new(f"{nome_base}_em_nativo_tmp", width=px_sub, height=px_sub, alpha=False)
                img_em_nativo.colorspace_settings.name = "sRGB"
                _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_em_nativo, samples_bake, margem_sub)
                tokens_em = _nat.configurar_saida_emissive_emit_nativos(high_mats_nativos)
                try:
                    _cfg._executar_bake_seguro(cena, mapa="emissive", type="EMIT")
                finally:
                    _nat.restaurar_saidas_nativos(tokens_em)
        elif usar_emit_proc and proc_mod is not None:
            proc_mod.configurar_saida_orm_hints_emit(high_mat)
            img_hints_tmp = bpy.data.images.new(f"{nome_base}_hints_tmp", width=px_sub, height=px_sub, alpha=False)
            img_hints_tmp.colorspace_settings.name = "Non-Color"
            _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_hints_tmp, samples_bake, margem_sub)
            _cfg._executar_bake_seguro(cena, mapa="orm", type="EMIT")
            proc_mod.configurar_saida_pbr_bsdf(high_mat)
        elif img_met is not None or img_rough is not None or bool(vistas_hints):
            high_hints_mat = _sh._criar_material_high_hints_emit(
                f"{nome_base}_high_hints_tmp",
                img_met,
                img_rough,
                nome_uv="UV_Camera_Front",
                nome_cor=nome_cor if tem_cor_vertice else None,
                img_origem=img_origem,
                nome_visivel=nome_visivel,
                vistas_hints=vistas_hints,
            )
            high_obj.data.materials.clear()
            high_obj.data.materials.append(high_hints_mat)
            img_hints_tmp = bpy.data.images.new(f"{nome_base}_hints_tmp", width=px_sub, height=px_sub, alpha=False)
            img_hints_tmp.colorspace_settings.name = "Non-Color"
            _preparar_pass_bake(cena, obj, high_obj, low_bake_mat, tex_bake, img_hints_tmp, 1, margem_sub)
            _cfg._executar_bake_seguro(cena, mapa="orm", type="EMIT")
    except Exception:
        tex_bake.image = None
        if high_hints_mat is not None:
            high_obj.data.materials.clear()
            if high_hints_mat.name in bpy.data.materials and high_hints_mat.users == 0:
                bpy.data.materials.remove(high_hints_mat)
        for img_tmp in (img_bc_tmp, img_bc, img_nm_tmp, img_nm, img_ao_tmp, img_hints_tmp, img_em_nativo):
            if img_tmp is not None and img_tmp.name in bpy.data.images and img_tmp.users == 0:
                bpy.data.images.remove(img_tmp)
        raise

    return (nome_bc, path_bc, img_bc, nome_nm, path_nm, img_nm, img_ao_tmp, img_hints_tmp, high_hints_mat, img_em_nativo)


def _assar_emissive_cycles(
    cena, obj, saida_dir: str, nome_base: str, px: int, px_sub: int,
    img_emissive_hint, img_origem, img_bc, path_bc: str, img_em_nativo=None,
):
    """Consome ``img_emissive_hint`` (UV0) ou empacota emissive nativo em memoria para o GLB."""
    if img_emissive_hint is not None:
        img_em_hint, img_bc_out, em_ok = _emissive.assar_e_aplicar_emissive_uv0(
            cena, obj, saida_dir, nome_base, px, px_sub, img_emissive_hint, img_origem, img_bc, path_bc
        )
        if em_ok:
            if img_em_nativo is not None and img_em_nativo.name in bpy.data.images and img_em_nativo.users == 0:
                bpy.data.images.remove(img_em_nativo)
            return img_em_hint, img_bc_out, True

    if img_em_nativo is not None:
        sz = getattr(img_em_nativo, "size", ())
        w, h = (int(sz[0]), int(sz[1])) if len(sz) >= 2 else (0, 0)
        total_f = w * h * 4
        if w > 0 and h > 0 and len(getattr(img_em_nativo, "pixels", ())) == total_f:
            em_buf = array("f", [0.0]) * total_f
            img_em_nativo.pixels.foreach_get(em_buf)
            ativos = 0
            for i in range(0, total_f, 4):
                er, eg, eb = em_buf[i], em_buf[i + 1], em_buf[i + 2]
                if max(er, eg, eb) > 0.02:
                    ativos += 1
                    em_buf[i] = min(1.0, max(0.0, er))
                    em_buf[i + 1] = min(1.0, max(0.0, eg))
                    em_buf[i + 2] = min(1.0, max(0.0, eb))
                else:
                    em_buf[i] = em_buf[i + 1] = em_buf[i + 2] = 0.0
                em_buf[i + 3] = 1.0
            if ativos > 0:
                img_em_nativo.pixels.foreach_set(em_buf)
                tmp_pack = os.path.join(saida_dir, f".{nome_base}_em_nat_pack_tmp.png")
                estado_cena = _cfg._capturar_estado_cena(cena)
                try:
                    _cfg._configurar_render_png_linear(cena)
                    cena.render.image_settings.compression = 90
                    img_em_nativo.save_render(filepath=tmp_pack, scene=cena)
                    if img_em_nativo.name in bpy.data.images and img_em_nativo.users == 0:
                        bpy.data.images.remove(img_em_nativo)
                    img_em_final = bpy.data.images.load(tmp_pack, check_existing=False)
                    img_em_final.name = f"{nome_base}_emissive"
                    img_em_final.colorspace_settings.name = "sRGB"
                    img_em_final.pack()
                    img_em_final.filepath, img_em_final.filepath_raw = "", ""
                    return img_em_final, img_bc, True
                finally:
                    _cfg._restaurar_estado_cena(cena, estado_cena)
                    if os.path.isfile(tmp_pack):
                        os.remove(tmp_pack)
        if img_em_nativo.name in bpy.data.images and img_em_nativo.users == 0:
            bpy.data.images.remove(img_em_nativo)

    return None, img_bc, False
