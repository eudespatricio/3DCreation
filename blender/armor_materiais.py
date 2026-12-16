"""Armor materiais."""

from __future__ import annotations

import os
import sys
import bpy

if __package__:
    from .armor_estilo import (
        _resolver_estilo_visual,
    )
    from .armor_uv import (
        _garantir_uv,
    )
    from .armor_texturas import (
        _criar_imagem_tinta,
        _tingir_imagem,
        _TEXTURA_POR_ZONA,
        _carregar_textura_pbr_local,
        _vincular_micro_relevo_bsdf,
        _vincular_textura_base_color,
    )
else:
    from armor_estilo import (
        _resolver_estilo_visual,
    )
    from armor_uv import (
        _garantir_uv,
    )
    from armor_texturas import (
        _criar_imagem_tinta,
        _tingir_imagem,
        _TEXTURA_POR_ZONA,
        _carregar_textura_pbr_local,
        _vincular_micro_relevo_bsdf,
        _vincular_textura_base_color,
    )


def _inferir_arquivo_textura_slot(mat, job: dict | None = None) -> str | None:
    """Resolve arquivo esperado em ``textures_pbr`` a partir de tag, nome do material ou job."""
    if mat is not None:
        explicito = mat.get("forge3d_textura_local") if hasattr(mat, "get") else None
        if explicito:
            return str(explicito)
        nome_low = str(getattr(mat, "name", "") or "").lower()
        for chave, arq in _TEXTURA_POR_ZONA.items():
            if chave in nome_low:
                return arq
    if isinstance(job, dict):
        prompt_low = str(job.get("prompt") or "").lower()
        parte_low = str(job.get("parte") or "").strip().lower()
        for chave, arq in _TEXTURA_POR_ZONA.items():
            if chave in prompt_low:
                return arq
        if parte_low in ("luvas", "peitoral", "elmo", "ombreiras", "escudo"):
            return "steel_forged_albedo.png"
        if parte_low == "botas":
            return "leather_saddle_albedo.png"
        if parte_low in ("calcas", "calças", "capa"):
            return "linen_tunic_albedo.png"
    return None


_NOMES_VAZADOS_MAKEHUMAN = (
    "casualsuit",
    "worksuit",
    "elegantsuit",
    "sportsuit",
    "fedora",
    "shoes",
)


def _nome_material_vaza_origem(nome: str) -> bool:
    low = (nome or "").strip().lower()
    return low.startswith("human.") or low.startswith("armor_mat") or any(k in low for k in _NOMES_VAZADOS_MAKEHUMAN)


def _aplicar_estilo_visual(obj, job: dict) -> None:
    """Aplica estilo/texturas PBR preservando slots multi-zona ja construidos."""
    _garantir_uv(obj)

    if len(obj.data.materials) > 1:
        for mat in list(obj.data.materials):
            if mat is None or not getattr(mat, "use_nodes", False) or mat.node_tree is None:
                continue
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is None:
                continue
            tw = bsdf.inputs.get("Transmission Weight")
            es = bsdf.inputs.get("Emission Strength")
            if (tw and tw.default_value > 0.0) or (es and es.default_value > 0.0):
                continue
            if hasattr(mat, "get") and mat.get("forge3d_ja_tingido"):
                continue
            arq_tex = _inferir_arquivo_textura_slot(mat)
            if arq_tex:
                img_local = _carregar_textura_pbr_local(arq_tex)
                if img_local is not None:
                    sc_uv = float(mat.get("forge3d_uv_scale", 1.0)) if hasattr(mat, "get") else 1.0
                    _vincular_textura_base_color(mat.node_tree, bsdf, img_local, uv_scale=sc_uv)
                    _vincular_micro_relevo_bsdf(mat.node_tree, bsdf, 0.14, 42.0)
        return

    estilo = _resolver_estilo_visual(job)
    textura_path = str(job.get("textura") or "").strip()
    if not textura_path:
        origem_cand = str(job.get("origem") or "").strip()
        if origem_cand and os.path.splitext(origem_cand)[1].lower() in (".png", ".jpg", ".jpeg", ".webp"):
            if os.path.isfile(origem_cand):
                textura_path = origem_cand

    if not obj.data.materials:
        mat_novo = bpy.data.materials.new(name="Armor_Mat")
        mat_novo.use_nodes = True
        obj.data.materials.append(mat_novo)

    concept_img = None
    if textura_path and os.path.isfile(textura_path):
        concept_img = bpy.data.images.load(os.path.abspath(textura_path), check_existing=True)
        try:
            concept_img.pack()
        except (RuntimeError, OSError, AttributeError) as exc:
            print(f"[modular_armor] concept_img.pack() ignorado ({textura_path}): {exc}", file=sys.stderr)

    tint_default = estilo["tint"] or (0.55, 0.58, 0.62)

    parte_limpa = str(job.get("parte") or "piece").strip().lower() or "piece"
    if parte_limpa == "calças":
        parte_limpa = "calcas"

    for idx_m, mat in enumerate(list(obj.data.materials)):
        nome_canonico = f"armor_{parte_limpa}_pbr" if idx_m == 0 else f"armor_{parte_limpa}_pbr_{idx_m}"
        if mat is None:
            mat = bpy.data.materials.new(name=nome_canonico)
            obj.data.materials[idx_m] = mat
        elif _nome_material_vaza_origem(mat.name):
            mat.name = nome_canonico
        if hasattr(mat, "blend_method"):
            mat.blend_method = "OPAQUE"
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            nt.nodes.clear()
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            out_node = nt.nodes.new("ShaderNodeOutputMaterial")
            nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = estilo["metallic"]
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = estilo["roughness"]
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.0

        # Remove normal map vazado de traje MakeHuman (ex.: male_casualsuit01_normal)
        normal_inp = bsdf.inputs.get("Normal")
        if normal_inp is not None and normal_inp.is_linked:
            nodos_remover = []
            for n_cand in list(nt.nodes):
                if n_cand.type == "TEX_IMAGE" and n_cand.image is not None:
                    nm_im = str(getattr(n_cand.image, "name", "") or "").lower()
                    fp_im = str(getattr(n_cand.image, "filepath", "") or "").lower()
                    if any(k in nm_im or k in fp_im for k in _NOMES_VAZADOS_MAKEHUMAN) and (
                        "normal" in nm_im or "normal" in fp_im or n_cand != bsdf.inputs.get("Base Color")
                    ):
                        if any(lk.from_node == n_cand or lk.to_socket == normal_inp for lk in normal_inp.links):
                            nodos_remover.append(n_cand)
                        elif "normal" in nm_im or "normal" in fp_im:
                            nodos_remover.append(n_cand)
            if nodos_remover:
                for lk in list(normal_inp.links):
                    nt.links.remove(lk)
                for n_rm in nodos_remover:
                    nt.nodes.remove(n_rm)

        # Localiza TEX_IMAGE ligado ao Base Color (se houver)
        tex_node = None
        bc_input = bsdf.inputs.get("Base Color")
        if bc_input and bc_input.is_linked:
            from_node = bc_input.links[0].from_node
            if from_node.type == "TEX_IMAGE":
                tex_node = from_node
            else:
                for n in nt.nodes:
                    if n.type == "TEX_IMAGE" and n.image is not None:
                        tex_node = n
                        break
        if tex_node is None:
            tex_node = next((n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image is not None), None)

        arq_local = _inferir_arquivo_textura_slot(mat, job)
        img_local = _carregar_textura_pbr_local(arq_local or "")
        if concept_img is not None:
            img_final = (
                _tingir_imagem(concept_img, f"ArmorConcept_{idx_m}", estilo["tint"], estilo["accent"])
                if estilo["tint"] is not None
                else concept_img
            )
        elif img_local is not None:
            if estilo["tint"] is not None:
                img_final = _tingir_imagem(img_local, f"{nome_canonico}_albedo", estilo["tint"], estilo["accent"])
            else:
                img_final = img_local
                try:
                    img_final.pack()
                except (RuntimeError, OSError, AttributeError) as exc:
                    print(f"[modular_armor] img_local.pack() ignorado ({arq_local}): {exc}", file=sys.stderr)
        elif tex_node is not None and tex_node.image is not None:
            if estilo["tint"] is not None:
                img_final = _tingir_imagem(tex_node.image, f"ArmorTint_{idx_m}", estilo["tint"], estilo["accent"])
            else:
                img_final = tex_node.image
                try:
                    img_final.pack()
                except (RuntimeError, OSError, AttributeError) as exc:
                    print(
                        f"[modular_armor] tex_node.image.pack() ignorado ({getattr(img_final, 'name', '')}): {exc}",
                        file=sys.stderr,
                    )
        else:
            img_final = _criar_imagem_tinta(f"ArmorBase_{idx_m}", tint_default, estilo["accent"])

        if tex_node is None:
            tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.image = img_final
        if bc_input:
            for lk in list(bc_input.links):
                nt.links.remove(lk)
            nt.links.new(tex_node.outputs["Color"], bc_input)
        _vincular_micro_relevo_bsdf(nt, bsdf, 0.14, 42.0)
