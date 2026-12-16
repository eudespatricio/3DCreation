"""Armor texturas."""

from __future__ import annotations

import os
import sys
import bpy


def _criar_imagem_tinta(
    nome: str,
    tint: tuple[float, float, float],
    accent: tuple[float, float, float] | None = None,
    tamanho: int = 256,
) -> "bpy.types.Image":
    """Gera textura RGBA empacotada deterministica com variacao metalica sutil."""
    img = bpy.data.images.new(name=nome, width=tamanho, height=tamanho, alpha=True)
    r0, g0, b0 = tint
    r1, g1, b1 = accent if accent is not None else (min(1.0, r0 * 1.18), min(1.0, g0 * 1.18), min(1.0, b0 * 1.18))
    buf = [1.0] * (tamanho * tamanho * 4)
    for y in range(tamanho):
        fy = y / max(1, tamanho - 1)
        borda = fy < 0.08 or fy > 0.92
        for x in range(tamanho):
            fx = x / max(1, tamanho - 1)
            rib = 0.92 + 0.08 * (((x * 7 + y * 13) % 17) / 16.0)
            if borda or fx < 0.06 or fx > 0.94:
                cr, cg, cb = r1, g1, b1
            else:
                cr, cg, cb = r0 * rib, g0 * rib, b0 * rib
            idx = (y * tamanho + x) * 4
            buf[idx] = max(0.0, min(1.0, cr))
            buf[idx + 1] = max(0.0, min(1.0, cg))
            buf[idx + 2] = max(0.0, min(1.0, cb))
            buf[idx + 3] = 1.0
    img.pixels.foreach_set(buf)
    img.pack()
    return img


def _tingir_imagem(
    src_img: "bpy.types.Image",
    nome: str,
    tint: tuple[float, float, float],
    accent: tuple[float, float, float] | None = None,
) -> "bpy.types.Image":
    """Cria copia empacotada de textura existente aplicando tonalizacao sem perder detalhe."""
    work = src_img.copy()
    w, h = work.size
    if w <= 0 or h <= 0:
        bpy.data.images.remove(work)
        return _criar_imagem_tinta(nome, tint, accent)
    max_dim = max(w, h)
    if max_dim > 512:
        escala = 512.0 / float(max_dim)
        work.scale(max(1, int(round(w * escala))), max(1, int(round(h * escala))))
        w, h = work.size

    px = list(work.pixels)
    bpy.data.images.remove(work)

    tr, tg, tb = tint
    n = w * h
    for i in range(0, n * 4, 4):
        r, g, b, a = px[i], px[i + 1], px[i + 2], px[i + 3]
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        fator = 0.35 + 0.75 * lum
        # Preserva 20% da variacao original mantendo a cor alvo dominante
        px[i] = max(0.0, min(1.0, 0.80 * tr * fator + 0.20 * r))
        px[i + 1] = max(0.0, min(1.0, 0.80 * tg * fator + 0.20 * g))
        px[i + 2] = max(0.0, min(1.0, 0.80 * tb * fator + 0.20 * b))
        px[i + 3] = a if a > 0.0 else 1.0

    out = bpy.data.images.new(name=nome, width=w, height=h, alpha=True)
    out.pixels.foreach_set(px)
    out.pack()
    return out


_TEXTURA_POR_ZONA = {
    "leather": "leather_saddle_albedo.png",
    "couro": "leather_saddle_albedo.png",
    "saddle": "leather_saddle_albedo.png",
    "linen": "linen_tunic_albedo.png",
    "cloth": "linen_tunic_albedo.png",
    "capa": "linen_tunic_albedo.png",
    "bedroll": "linen_tunic_albedo.png",
    "steel": "steel_forged_albedo.png",
    "aco": "steel_forged_albedo.png",
    "blade": "steel_forged_albedo.png",
    "gold": "bronze_filigree_albedo.png",
    "brass": "bronze_filigree_albedo.png",
    "bronze": "bronze_filigree_albedo.png",
    "ouro": "bronze_filigree_albedo.png",
    "clasp": "bronze_filigree_albedo.png",
    "obsidian": "obsidian_runestone_albedo.png",
    "runestone": "obsidian_runestone_albedo.png",
    "pedra": "obsidian_runestone_albedo.png",
    "crystal": "arcane_crystal_albedo.png",
    "cristal": "arcane_crystal_albedo.png",
    "arcane": "arcane_crystal_albedo.png",
}


def _carregar_textura_pbr_local(nome_arquivo: str):
    """Carrega textura sRGB de ``blender/textures_pbr/<nome_arquivo>`` se disponivel em disco."""
    if not nome_arquivo:
        return None
    pasta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures_pbr")
    caminho = os.path.join(pasta, nome_arquivo)
    if not os.path.isfile(caminho):
        return None
    try:
        img = bpy.data.images.load(caminho, check_existing=True)
        try:
            img.colorspace_settings.name = "sRGB"
        except (TypeError, ValueError, AttributeError, RuntimeError) as exc:
            print(f"[modular_armor] colorspace sRGB indisponivel ({nome_arquivo}): {exc}", file=sys.stderr)
        return img
    except (RuntimeError, OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"[modular_armor] falha ao carregar textura local ({nome_arquivo}): {exc}", file=sys.stderr)
        return None


def _vincular_micro_relevo_bsdf(
    nt,
    bsdf,
    bump_strength: float,
    noise_scale: float,
) -> None:
    """Conecta micro-relevo procedural sutil ao ``Normal`` sem invalidar glTF."""
    if bump_strength <= 0.0:
        return
    normal_inp = bsdf.inputs.get("Normal")
    if normal_inp is None or normal_inp.is_linked:
        return
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-680, -240)
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = float(noise_scale)
    nz.inputs["Detail"].default_value = 6.0
    nz.location = (-480, -240)
    bmp = nt.nodes.new("ShaderNodeBump")
    bmp.inputs["Strength"].default_value = float(bump_strength)
    bmp.inputs["Distance"].default_value = 0.004
    bmp.location = (-260, -240)
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    nt.links.new(nz.outputs["Fac"], bmp.inputs["Height"])
    nt.links.new(bmp.outputs["Normal"], normal_inp)


def _tingir_textura_preservando_trama(
    src_img,
    nome: str,
    cor_srgb: tuple[float, float, float],
    forca: float = 0.88,
):
    """Tinge textura em nova imagem GENERATED (para .pack() nao reler PNG original do disco)."""
    src_work = src_img.copy()
    if int(src_work.size[0]) > 512 or int(src_work.size[1]) > 512:
        src_work.scale(min(int(src_work.size[0]), 512), min(int(src_work.size[1]), 512))
    w, h = int(src_work.size[0]), int(src_work.size[1])
    px = list(src_work.pixels)
    bpy.data.images.remove(src_work)
    n_px = max(1, len(px) // 4)
    avg_lum = max(
        0.05,
        sum(0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2] for i in range(0, len(px), 4))
        / float(n_px),
    )
    tr, tg, tb = cor_srgb
    s = float(forca)
    for k in range(0, len(px), 4):
        lum = 0.2126 * px[k] + 0.7152 * px[k + 1] + 0.0722 * px[k + 2]
        rel = max(0.38, min(1.55, lum / avg_lum))
        cr = min(1.0, tr * (0.26 + 0.74 * rel))
        cg = min(1.0, tg * (0.26 + 0.74 * rel))
        cb = min(1.0, tb * (0.26 + 0.74 * rel))
        px[k] = max(0.0, min(1.0, px[k] * (1.0 - s) + cr * s))
        px[k + 1] = max(0.0, min(1.0, px[k + 1] * (1.0 - s) + cg * s))
        px[k + 2] = max(0.0, min(1.0, px[k + 2] * (1.0 - s) + cb * s))
        px[k + 3] = 1.0
    novo = bpy.data.images.new(name=f"_tmp_{nome}", width=w, height=h, alpha=True)
    novo.pixels.foreach_set(px)
    import tempfile

    fd_t, tmp_png = tempfile.mkstemp(prefix="f3d_tint_", suffix=".png")
    os.close(fd_t)
    try:
        sc = bpy.context.scene
        ant_cm = sc.render.image_settings.color_mode
        sc.render.image_settings.color_mode = "RGBA"
        novo.filepath_raw = tmp_png
        novo.file_format = "PNG"
        novo.save()
        sc.render.image_settings.color_mode = ant_cm
        bpy.data.images.remove(novo)
        carregada = bpy.data.images.load(tmp_png)
        carregada.name = nome
        try:
            carregada.colorspace_settings.name = "sRGB"
        except (TypeError, ValueError, AttributeError, RuntimeError) as exc:
            print(f"[modular_armor] colorspace sRGB indisponivel ({nome}): {exc}", file=sys.stderr)
        carregada.pack()
    finally:
        if os.path.exists(tmp_png):
            os.unlink(tmp_png)
    return carregada


def _vincular_textura_base_color(nt, bsdf, img, uv_scale: float = 1.0) -> None:
    """Conecta ``img`` ao ``Base Color`` reutilizando ou criando ``ShaderNodeTexImage``."""
    bc_inp = bsdf.inputs.get("Base Color")
    if bc_inp is None:
        return
    tex_node = next((n for n in nt.nodes if n.type == "TEX_IMAGE"), None)
    if tex_node is None:
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.location = (-360, 220)
    tex_node.image = img
    if abs(float(uv_scale) - 1.0) > 1e-4:
        mp_node = next((n for n in nt.nodes if n.type == "MAPPING"), None)
        tc_node = next((n for n in nt.nodes if n.type == "TEX_COORD" and n.location[1] > 0), None)
        if tc_node is None:
            tc_node = nt.nodes.new("ShaderNodeTexCoord")
            tc_node.location = (-780, 220)
        if mp_node is None:
            mp_node = nt.nodes.new("ShaderNodeMapping")
            mp_node.location = (-580, 220)
        sc_v = float(uv_scale)
        mp_node.inputs["Scale"].default_value = (sc_v, sc_v, sc_v)
        for lk in list(mp_node.inputs["Vector"].links):
            nt.links.remove(lk)
        for lk in list(tex_node.inputs["Vector"].links):
            nt.links.remove(lk)
        nt.links.new(tc_node.outputs["UV"], mp_node.inputs["Vector"])
        nt.links.new(mp_node.outputs["Vector"], tex_node.inputs["Vector"])
    for lk in list(bc_inp.links):
        nt.links.remove(lk)
    nt.links.new(tex_node.outputs["Color"], bc_inp)


def _criar_material_pbr_zona(
    nome: str,
    base_color: tuple[float, float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.5,
    textura_arquivo: str | None = None,
    accent_color: tuple[float, float, float, float] | None = None,
    emission_color: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
    transmission: float = 0.0,
    ior: float = 1.45,
    alpha: float = 1.0,
    blend_method: str | None = None,
    bump_strength: float = 0.14,
    noise_scale: float = 42.0,
    backface_culling: bool = True,
    zona_tag: str = "",
    uv_scale: float = 1.0,
    tint_srgb: tuple[float, float, float] | None = None,
):
    """Constroi material PBR por zona usando textura local quando existir e fallback procedural."""
    mat = bpy.data.materials.new(name=nome)
    mat.use_nodes = True
    mat.use_backface_culling = bool(backface_culling)
    if blend_method and hasattr(mat, "blend_method"):
        mat.blend_method = str(blend_method)
    if zona_tag:
        mat["forge3d_zona_pbr"] = zona_tag
    if textura_arquivo:
        mat["forge3d_textura_local"] = textura_arquivo
    if abs(float(uv_scale) - 1.0) > 1e-4:
        mat["forge3d_uv_scale"] = float(uv_scale)

    nt = mat.node_tree
    nt.nodes.clear()
    out_node = nt.nodes.new("ShaderNodeOutputMaterial")
    out_node.location = (320, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (0, 0)
    nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    if "Base Color" in bsdf.inputs:
        bsdf.inputs["Base Color"].default_value = tuple(base_color)
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = float(metallic)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = float(roughness)
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = float(alpha)
    if "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = float(ior)
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = float(transmission)
    if emission_color is not None and "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = tuple(emission_color)
    if "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)

    # Materiais refrativos ou emissivos preservam Base Color escalar exato no glTF
    if transmission <= 0.0 and emission_strength <= 0.0:
        img_local = _carregar_textura_pbr_local(textura_arquivo or "")
        if img_local is not None:
            if tint_srgb is not None:
                img_use = _tingir_textura_preservando_trama(img_local, f"Tinted_{nome}", tint_srgb)
                mat["forge3d_ja_tingido"] = True
            else:
                img_use = img_local
            _vincular_textura_base_color(nt, bsdf, img_use, uv_scale=uv_scale)
        else:
            acc = accent_color[:3] if accent_color else None
            img_proc = _criar_imagem_tinta(f"ZoneTex_{nome}", base_color[:3], acc)
            _vincular_textura_base_color(nt, bsdf, img_proc, uv_scale=uv_scale)
        _vincular_micro_relevo_bsdf(nt, bsdf, bump_strength, noise_scale)

    return mat
