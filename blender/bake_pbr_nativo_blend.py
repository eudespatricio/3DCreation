"""Modulacao estatistica e projecao de hints Delight sobre PBR nativo (TRELLIS.2)."""

from __future__ import annotations

import math
import os
import sys
from array import array

try:
    import bpy
except ImportError:  # pragma: no cover - permite import puro fora do Blender
    bpy = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_maps as _maps
    from . import bake_pbr_proj as _proj
    from . import bake_pbr_shaders as _sh
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_config as _cfg
    import bake_pbr_maps as _maps
    import bake_pbr_proj as _proj
    import bake_pbr_shaders as _sh


def assar_hints_delight_uv0(cena, obj, px_sub: int, nome_base: str, img_origem, img_met, img_rough):
    """Projeta ``metallic_hint`` e ``roughness_hint`` em UV0 sem tocar nos materiais de ``high_obj``."""
    if (img_met is None and img_rough is None) or obj is None or not obj.data.uv_layers:
        return None
    uv0_nome = str(obj.data.uv_layers[0].name)
    uv_tmp_nome, vis_tmp_nome = "_UV_Cam_Nat_Tmp", "_vis_nat_tmp"
    mats_ant = list(obj.data.materials)
    s2a_ant = bool(cena.render.bake.use_selected_to_active)
    samples_ant = int(cena.cycles.samples)
    margin_ant = int(cena.render.bake.margin)
    mat_dl = tex_dl = img_dl = None
    try:
        min_v, max_v = _cfg._calcular_bbox_mundo(obj)
        uv_bbox = _proj._detectar_bbox_uv_foreground(img_origem) if img_origem is not None else (0.0, 1.0, 0.0, 1.0)
        _proj._projetar_uv_frontal_bmesh(obj, min_v, max_v, uv_bbox, uv_tmp_nome)
        vis_attr = _proj._calcular_oclusao_direcao_bmesh(obj, (0.0, 1.0, 0.0), vis_tmp_nome)
        obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
        obj.data.uv_layers[uv0_nome].active_render = True

        mat_dl, tex_dl = _maps._criar_material_alvo_bake(f"{nome_base}_nat_dl_mat_tmp")
        nt = mat_dl.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        if bsdf is not None:
            nt.nodes.remove(bsdf)
        out = nt.nodes.get("Material Output")
        uv_node, fator_frente = _sh._criar_nodos_fator_vista(nt, (0.0, 1.0, 0.0), uv_tmp_nome, nome_visivel=vis_attr)
        fator_w = fator_frente
        if img_origem is not None:
            tex_o = nt.nodes.new("ShaderNodeTexImage")
            tex_o.image = img_origem
            tex_o.extension = "EXTEND"
            nt.links.new(uv_node.outputs["UV"], tex_o.inputs["Vector"])
            mul_a = nt.nodes.new("ShaderNodeMath")
            mul_a.operation = "MULTIPLY"
            mul_a.use_clamp = True
            nt.links.new(fator_frente, mul_a.inputs[0])
            nt.links.new(tex_o.outputs["Alpha"], mul_a.inputs[1])
            fator_w = mul_a.outputs["Value"]

        comb = nt.nodes.new("ShaderNodeCombineColor")
        comb.mode = "RGB"
        for idx_c, im_h, padrao in ((0, img_met, 0.0), (1, img_rough, 0.78)):
            if im_h is not None:
                tx = nt.nodes.new("ShaderNodeTexImage")
                tx.image = im_h
                tx.extension = "EXTEND"
                nt.links.new(uv_node.outputs["UV"], tx.inputs["Vector"])
                nt.links.new(tx.outputs["Color"], comb.inputs[idx_c])
            else:
                comb.inputs[idx_c].default_value = padrao
        nt.links.new(fator_w, comb.inputs[2])
        emit = nt.nodes.new("ShaderNodeEmission")
        emit.inputs["Strength"].default_value = 1.0
        nt.links.new(comb.outputs["Color"], emit.inputs["Color"])
        nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])

        img_dl = bpy.data.images.new(f"{nome_base}_nat_dl_tmp", width=px_sub, height=px_sub, alpha=False)
        img_dl.colorspace_settings.name = "Non-Color"
        tex_dl.image = img_dl
        tex_dl.select = True
        nt.nodes.active = tex_dl
        obj.data.materials.clear()
        obj.data.materials.append(mat_dl)
        cena.render.bake.use_selected_to_active = False
        cena.cycles.samples = 1
        cena.render.bake.margin = max(4, px_sub // 128)
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        _cfg._executar_bake_seguro(cena, type="EMIT")
        return img_dl
    finally:
        if tex_dl is not None:
            tex_dl.image = None
        obj.data.materials.clear()
        for m_ant in mats_ant:
            obj.data.materials.append(m_ant)
        uv_rm = obj.data.uv_layers.get(uv_tmp_nome)
        if uv_rm is not None:
            obj.data.uv_layers.remove(uv_rm)
        if uv0_nome in obj.data.uv_layers:
            obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
            obj.data.uv_layers[uv0_nome].active_render = True
        ca_rm = obj.data.color_attributes.get(vis_tmp_nome)
        if ca_rm is not None:
            obj.data.color_attributes.remove(ca_rm)
        if mat_dl is not None and mat_dl.name in bpy.data.materials and mat_dl.users == 0:
            bpy.data.materials.remove(mat_dl)
        cena.render.bake.use_selected_to_active = s2a_ant
        cena.cycles.samples = samples_ant
        cena.render.bake.margin = margin_ant


def _sstep_c(x: float) -> float:
    t = 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)
    return t * t * (3.0 - 2.0 * t)


def _lin_to_srgb_c(v: float) -> float:
    c = 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def _ler_bc_srgb(img_bc, px_sub: int) -> tuple[object | None, int, int, bool]:
    if img_bc is None:
        return None, 0, 0, False
    bc_sz = getattr(img_bc, "size", None)
    if bc_sz and int(bc_sz[0]) > 0 and int(bc_sz[1]) > 0:
        bc_w, bc_h = int(bc_sz[0]), int(bc_sz[1])
    else:
        pix_obj = getattr(img_bc, "pixels", None)
        raw_buf = getattr(pix_obj, "_buf", pix_obj)
        pix_len = len(raw_buf) // 4 if raw_buf is not None and hasattr(raw_buf, "__len__") else (px_sub * px_sub)
        side = max(1, int(round(math.sqrt(max(1, pix_len)))))
        bc_w, bc_h = (side, side) if side * side == pix_len else (px_sub, px_sub)
    try:
        bc_buf = array("f", [0.0]) * (bc_w * bc_h * 4)
        img_bc.pixels.foreach_get(bc_buf)
    except (RuntimeError, TypeError, ValueError, AttributeError):
        return None, 0, 0, False
    cs = str(getattr(getattr(img_bc, "colorspace_settings", None), "name", ""))
    bc_linear = (cs == "sRGB") and (str(getattr(img_bc, "source", "")) != "FILE") and not str(getattr(img_bc, "filepath", "") or "").strip()
    return bc_buf, bc_w, bc_h, bc_linear


def modular_hints_pbr_nativo(img_nat_hints, img_ao, px_sub: int, img_dl_hints=None, img_bc=None) -> dict:
    """Calibra ORM nativo (TRELLIS.2) com hints Delight projetados e acoplamento suave de AO."""
    total_f = px_sub * px_sub * 4
    nat_buf = array("f", [0.0]) * total_f
    ao_buf = array("f", [0.0]) * total_f
    img_nat_hints.pixels.foreach_get(nat_buf)
    img_ao.pixels.foreach_get(ao_buf)
    dl_buf = None
    if img_dl_hints is not None:
        dl_buf = array("f", [0.0]) * total_f
        img_dl_hints.pixels.foreach_get(dl_buf)

    validos = [i for i in range(0, total_f, 4) if nat_buf[i + 2] > 0.5] or list(range(0, total_f, 4))
    amostra = validos[:: max(1, len(validos) // 16384)]
    mets = sorted(max(0.0, min(1.0, nat_buf[i])) for i in amostra)
    roughs = [max(0.04, min(1.0, nat_buf[i + 1])) for i in amostra]
    p50_met = mets[len(mets) // 2]
    p90_met = mets[int(0.90 * (len(mets) - 1))]
    media_r = sum(roughs) / float(len(roughs))
    std_rough = math.sqrt(sum((r - media_r) ** 2 for r in roughs) / float(len(roughs)))

    dl_frente = [i for i in amostra if dl_buf is not None and dl_buf[i + 2] >= 0.25]
    frac_dl_met = (sum(1 for i in dl_frente if dl_buf[i] >= 0.50) / float(len(dl_frente))) if dl_frente else 0.0
    ferro_lamacento = (p50_met < 0.55) and (p90_met >= 0.70)
    eh_met_sat = (p50_met > 0.85) or (p50_met > 0.72 and dl_buf is not None and frac_dl_met < 0.35)
    saturado_ou_plano = eh_met_sat or (std_rough < 0.03)
    nativo_saudavel = (not saturado_ou_plano) and (not ferro_lamacento)

    stats = {"p50_met": round(p50_met, 4), "p90_met": round(p90_met, 4), "std_rough": round(std_rough, 4)}
    if nativo_saudavel:
        return {"delight_hints_aplicados": False, "nativo_puro_preservado": True, **stats}

    if dl_buf is None:
        if std_rough < 0.03:
            for i in validos:
                ao_c = max(0.0, min(1.0, ao_buf[i]))
                nat_buf[i + 1] = max(0.04, min(1.0, nat_buf[i + 1] + 0.05 * (0.65 - ao_c)))
            img_nat_hints.pixels.foreach_set(nat_buf)
        return {"delight_hints_aplicados": False, "nativo_puro_preservado": False, **stats}

    if (p50_met > 0.85 and frac_dl_met < 0.05) or (0.72 < p50_met <= 0.85 and frac_dl_met < 0.35):
        bc_buf, bc_w, bc_h, bc_lin = _ler_bc_srgb(img_bc, px_sub)
        for i in validos:
            nm, nr, ao_c = max(0.0, min(1.0, nat_buf[i])), max(0.04, min(1.0, nat_buf[i + 1])), max(0.0, min(1.0, ao_buf[i]))
            m_gold = min(0.92, max(0.84, nm * 0.90))
            if bc_buf is None:
                m_out, r_out = m_gold, max(0.22, min(0.48, nr * 0.70 + 0.14 * (1.0 - ao_c)))
            else:
                pix_idx = i // 4
                bx = min(bc_w - 1, ((pix_idx % px_sub) * bc_w) // px_sub)
                by = min(bc_h - 1, ((pix_idx // px_sub) * bc_h) // px_sub)
                boff = (by * bc_w + bx) * 4
                r, g, b = bc_buf[boff], bc_buf[boff + 1], bc_buf[boff + 2]
                if bc_lin:
                    r, g, b = _lin_to_srgb_c(r), _lin_to_srgb_c(g), _lin_to_srgb_c(b)
                r, g, b = max(0.0, min(1.0, r)), max(0.0, min(1.0, g)), max(0.0, min(1.0, b))
                mx, mn = max(r, g, b), min(r, g, b)
                sat, lum = (mx - mn) / max(mx, 1e-4), 0.299 * r + 0.587 * g + 0.114 * b
                w_gem = _sstep_c((b - r - 0.03) / 0.05) * _sstep_c((sat - 0.18) / 0.10)
                w_pale = _sstep_c((lum - 0.67) / 0.04) * _sstep_c((0.265 - sat) / 0.030) * (1.0 - w_gem)
                w_met = max(0.0, 1.0 - w_pale - w_gem)
                r_gold = max(0.22, min(0.46, 0.28 + 0.16 * (1.0 - ao_c)))
                r_leath = max(0.46, min(0.72, 0.54 + 0.14 * (1.0 - ao_c)))
                m_out = w_met * m_gold + w_pale * 0.06 + w_gem * 0.05
                r_out = w_met * r_gold + w_pale * r_leath + w_gem * 0.14
            nat_buf[i], nat_buf[i + 1], nat_buf[i + 2] = max(0.0, min(1.0, m_out)), max(0.04, min(1.0, r_out)), 1.0
        img_nat_hints.pixels.foreach_set(nat_buf)
        return {"delight_hints_aplicados": True, "nativo_puro_preservado": False, "metal_saturado_calibrado": True, **stats}

    fb_met = 0.80 * frac_dl_met + 0.10 * (1.0 - frac_dl_met)
    fb_rough = 0.32 * frac_dl_met + 0.76 * (1.0 - frac_dl_met)
    for i in validos:
        nm = max(0.0, min(1.0, nat_buf[i]))
        nr = max(0.04, min(1.0, nat_buf[i + 1]))
        ao_c = max(0.0, min(1.0, ao_buf[i]))
        dm = max(0.0, min(1.0, dl_buf[i]))
        dr = max(0.04, min(1.0, dl_buf[i + 1]))
        dw = max(0.0, min(1.0, dl_buf[i + 2]))

        if ferro_lamacento:
            # Exige presenca metalica nativa minima para evitar contaminar pele/tecido com falsos positivos 2D.
            dm_eff = (dm * dw) if nm >= 0.20 else 0.0
            forca = max(0.0, min(1.0, max((nm - 0.35) / 0.45, dm_eff)))
            m_hi = min(0.895, max(nm, 0.755 + 0.140 * forca))
            r_hi = max(0.225, min(0.375, 0.35 - 0.11 * forca + 0.05 * (1.0 - ao_c)))
            m_lo = min(nm, 0.20)
            r_lo = max(0.56, min(0.92, nr * (1.0 - 0.5 * dw) + max(0.56, dr) * (0.5 * dw) + 0.08 * (1.0 - ao_c)))
            t_m = max(0.0, min(1.0, (forca - 0.22) / 0.18))
            m_out, r_out = m_lo + (m_hi - m_lo) * t_m, r_lo + (r_hi - r_lo) * t_m
        elif saturado_ou_plano:
            wf = min(1.0, dw * 1.25)
            tm, tr = dm * wf + fb_met * (1.0 - wf), dr * wf + fb_rough * (1.0 - wf)
            m_out = (0.18 * nm + 0.82 * tm) if p50_met > 0.85 else (nm * (1.0 - 0.55 * dw) + dm * (0.55 * dw))
            wr = 0.80 if std_rough < 0.03 else (0.55 * wf + 0.25)
            r_out = nr * (1.0 - wr) + tr * wr + 0.10 * (0.65 - ao_c)
        else:
            w = 0.30 * dw
            m_out = nm * (1.0 - w) + dm * w
            r_out = nr * (1.0 - w) + dr * w + 0.05 * (0.65 - ao_c)

        nat_buf[i] = max(0.0, min(1.0, m_out))
        nat_buf[i + 1] = max(0.04, min(1.0, r_out))
        nat_buf[i + 2] = 1.0

    img_nat_hints.pixels.foreach_set(nat_buf)
    return {"delight_hints_aplicados": True, "nativo_puro_preservado": False, **stats}
