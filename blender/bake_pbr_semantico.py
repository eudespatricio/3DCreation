"""Mascara e calibracao PBR semantica H1 (dieletrico/metalico) para humanoides hero/ultra."""

from __future__ import annotations

import importlib
import os
import sys

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback fora do Blender
    np = None  # type: ignore[assignment]

try:
    import bpy
except ImportError:  # pragma: no cover - permite import puro numpy fora do Blender
    bpy = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_bleed_pele as _bleed_pele
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_rosto_proj as _rpj
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_bleed_pele as _bleed_pele
    import bake_pbr_config as _cfg
    import bake_pbr_rosto_proj as _rpj

_VG_HEAD = frozenset({"Head", "Neck"})
_VG_TORSO = frozenset({"UpperTorso", "LowerTorso", "Spine", "Spine1", "Spine2", "Chest", "UpperChest", "Hips", "Shoulder.L", "Shoulder.R"})
_VG_ARMS = frozenset({"UpperArm.L", "UpperArm.R", "LowerArm.L", "LowerArm.R", "LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm"})
_VG_HANDS = frozenset({"Hand.L", "Hand.R", "LeftHand", "RightHand"}) | frozenset(
    f"{nome}{i}.{lado}" for nome in ("Thumb", "Index", "Middle", "Ring", "Little")
    for i in (1, 2, 3) for lado in "LR"
)


def _rgb_to_hsv_np(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    df = mx - mn
    h = np.zeros_like(mx)
    mr = (df > 1e-6) & (mx == r)
    mg = (df > 1e-6) & (mx == g) & (~mr)
    mb = (df > 1e-6) & (~mr) & (~mg)
    h[mr] = (((g[mr] - b[mr]) / df[mr]) % 6.0) / 6.0
    h[mg] = (((b[mg] - r[mg]) / df[mg]) + 2.0) / 6.0
    h[mb] = (((r[mb] - g[mb]) / df[mb]) + 4.0) / 6.0
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    return h.astype(np.float32), s.astype(np.float32), mx.astype(np.float32)


def calcular_pbr_semantico_np(
    bc_srgb, met_cur, rgh_cur, valid_mask, *,
    w_head, w_hands, w_arms, w_torso, dl_met=None, elmo_fechado: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Calibra BaseColor, Metallic e Roughness por classe semantica (pele/cabelo/marfim/couro/ouro/aco)."""
    bc = np.clip(np.asarray(bc_srgb, dtype=np.float32), 0.0, 1.0).copy()
    met_in, rgh_in = np.clip(np.asarray(met_cur, dtype=np.float32), 0.0, 1.0), np.clip(np.asarray(rgh_cur, dtype=np.float32), 0.0, 1.0)
    if elmo_fechado:
        return bc, met_in.copy(), rgh_in.copy(), {"aplicado": False, "motivo": "elmo_fechado"}
    valid = np.asarray(valid_mask, dtype=bool)
    wh, whd, wa, wt = (np.clip(np.asarray(x, dtype=np.float32), 0.0, 1.0) for x in (w_head, w_hands, w_arms, w_torso))

    hue, sat, val = _rgb_to_hsv_np(bc)
    luma = 0.299 * bc[:, :, 0] + 0.587 * bc[:, :, 1] + 0.114 * bc[:, :, 2]
    chroma_rb = bc[:, :, 0] - bc[:, :, 2]
    is_head, is_hand, is_arm, is_torso = wh > 0.35, whd > 0.35, wa > 0.35, wt > 0.35
    h_skin, h_gold = (hue <= 0.098) | (hue >= 0.92), (hue >= 0.075) & (hue <= 0.160)

    m_hair = is_head & (val < 0.38) & (bc[:, :, 0] >= bc[:, :, 2] * 0.92)
    m_skin = (is_head | is_hand) & (~m_hair) & ((h_skin & (sat >= 0.09) & (val >= 0.28)) | (is_head & (val >= 0.38) & (sat <= 0.55)))
    # P1 arm leather guard: em bracos (w_arms > 0.35), apenas luma < 0.12 e couro; marfim sombreado (0.12..0.20) fica marfim
    m_arm_leather = is_arm & (~m_skin) & (~m_hair) & (luma < 0.12)

    dl_ok = (np.asarray(dl_met, dtype=np.float32) >= 0.45) if dl_met is not None else np.zeros_like(val, dtype=bool)
    m_steel = (~m_skin) & (~m_hair) & (~m_arm_leather) & (met_in >= 0.70) & (dl_ok | ((sat < 0.18) & (val >= 0.14)))
    m_gold = (
        (~m_skin) & (~m_hair) & (~m_arm_leather) & (~m_steel)
        & h_gold & (sat >= 0.27) & (val >= 0.22) & (chroma_rb >= 0.12) & (~((val > 0.68) & (sat < 0.28)))
    )
    m_leather = (~m_skin) & (~m_hair) & (~m_gold) & (~m_steel) & (m_arm_leather | ((~is_arm) & (luma < 0.20)))
    m_ivory = (~m_skin) & (~m_hair) & (~m_gold) & (~m_steel) & (~m_leather)

    w_skin = _rpj._box_blur_2d(m_skin.astype(np.float32), radius=2, passes=2)
    w_hair = _rpj._box_blur_2d(m_hair.astype(np.float32), radius=2, passes=2)
    w_gold = _rpj._box_blur_2d(m_gold.astype(np.float32), radius=1, passes=2)
    w_steel = _rpj._box_blur_2d(m_steel.astype(np.float32), radius=1, passes=2)
    w_leather = _rpj._box_blur_2d(m_leather.astype(np.float32), radius=2, passes=2)
    w_ivory = _rpj._box_blur_2d(m_ivory.astype(np.float32), radius=2, passes=2)
    w_sum = np.maximum(w_skin + w_hair + w_gold + w_steel + w_leather + w_ivory, 1e-6)
    w_skin, w_hair, w_gold, w_steel, w_leather, w_ivory = (x / w_sum for x in (w_skin, w_hair, w_gold, w_steel, w_leather, w_ivory))

    r_skin = np.clip(0.50 - 0.02 * (val - 0.60), 0.48, 0.52)
    r_ivory = np.clip(0.41 - 0.03 * np.clip(val - 0.65, -0.3, 0.3), 0.38, 0.44)
    r_leather = np.clip(0.75 + 0.03 * (0.25 - val), 0.72, 0.78)
    r_gold = np.clip(0.30 + 0.04 * np.clip(0.55 - val, -0.2, 0.25), 0.28, 0.34)
    r_steel = np.clip(rgh_in, 0.24, 0.48)

    met_cal = w_gold * np.clip(0.78 + 0.04 * val, 0.78, 0.82) + w_steel * np.clip(met_in, 0.70, 0.95)
    dielectric = m_skin | m_hair | m_ivory | m_leather | m_arm_leather | ((w_skin + w_hair) > 0.20)
    met_cal = np.clip(np.where(dielectric, 0.0, met_cal), 0.0, 1.0).astype(np.float32)
    rgh_cal = np.clip(w_skin * r_skin + w_hair * 0.62 + w_ivory * r_ivory + w_leather * r_leather + w_gold * r_gold + w_steel * r_steel, 0.22, 0.85).astype(np.float32)

    # Tecidos escuros frios com resposta fosca na fonte. Manter couro quente
    # e metais intactos. A máscara não deduz a classe só pela luminância.
    tecido = valid & m_leather & (chroma_rb < -.015) & (met_in < .1) & (rgh_in > .62)
    mistura = _rpj._box_blur_2d(tecido.astype(np.float32), radius=1, passes=2)
    rgh_cal += tecido * mistura * (np.clip(rgh_in, .78, .85) - rgh_cal)

    ivory_nbr = _rpj._box_blur_2d(m_ivory.astype(np.float32), radius=5, passes=2)
    blotch = valid & (is_torso | is_arm) & (val < 0.09) & (ivory_nbr > 0.45)
    n_blotch = int(np.count_nonzero(blotch))
    if n_blotch > 0:
        bc[blotch] = np.maximum(bc[blotch], np.array([0.22, 0.20, 0.18], dtype=np.float32))

    met_out = np.where(valid, met_cal, met_in).astype(np.float32)
    rgh_out = np.where(valid, rgh_cal, rgh_in).astype(np.float32)
    vc = max(int(np.count_nonzero(valid)), 1)
    stats = {
        "aplicado": True,
        "frac_skin": round(float(np.count_nonzero(m_skin & valid)) / vc, 4),
        "frac_hair": round(float(np.count_nonzero(m_hair & valid)) / vc, 4),
        "frac_gold": round(float(np.count_nonzero(m_gold & valid)) / vc, 4),
        "frac_steel": round(float(np.count_nonzero(m_steel & valid)) / vc, 4),
        "frac_tecido": round(float(np.count_nonzero(tecido)) / vc, 4),
        "frac_leather": round(float(np.count_nonzero(m_leather & valid)) / vc, 4),
        "frac_ivory": round(float(np.count_nonzero(m_ivory & valid)) / vc, 4),
        "blotches_levantados": n_blotch,
        "metallic_skin_max": round(float(met_out[m_skin & valid].max()), 4) if np.any(m_skin & valid) else 0.0,
        "metallic_gold_mean": round(float(met_out[m_gold & valid].mean()), 4) if np.any(m_gold & valid) else 0.0,
    }
    return bc, met_out, rgh_out, stats


def _img_para_np(im) -> np.ndarray:
    buf = np.empty(int(im.size[0]) * int(im.size[1]) * 4, dtype=np.float32)
    im.pixels.foreach_get(buf)
    return buf.reshape((int(im.size[1]), int(im.size[0]), 4)).copy()


def _novo_mat_emit(nome: str):
    mat = bpy.data.materials.new(nome)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    o_n, em = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeEmission")
    nt.links.new(em.outputs["Emission"], o_n.inputs["Surface"])
    return mat, nt, em


def _assar_emit_attr(cena, obj, res: int, uv0: str, attr_nm: str | None, margin_px: int = 8) -> np.ndarray:
    mat, nt, em = _novo_mat_emit("_f3d_emit_bake")
    if attr_nm is None:
        em.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    else:
        vc = nt.nodes.new("ShaderNodeVertexColor")
        vc.layer_name = attr_nm
        nt.links.new(vc.outputs["Color"], em.inputs["Color"])
    tx, img = nt.nodes.new("ShaderNodeTexImage"), bpy.data.images.new("_f3d_emit_img", width=res, height=res, alpha=False, float_buffer=True)
    img.colorspace_settings.name, tx.image, nt.nodes.active = "Non-Color", img, tx
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj.data.uv_layers.active, obj.data.uv_layers[uv0].active_render = obj.data.uv_layers[uv0], True
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    cena.render.bake.use_selected_to_active, cena.render.bake.use_clear, cena.render.bake.margin, cena.cycles.samples = False, True, margin_px, 1
    _cfg._executar_bake_seguro(cena, type="EMIT")
    arr = _img_para_np(img)[:, :, :3]
    bpy.data.images.remove(img)
    bpy.data.materials.remove(mat)
    return arr


def _assar_mascaras_fallback(cena, obj, px_sub: int) -> dict[str, np.ndarray]:
    vg_idx = {vg.index: vg.name for vg in getattr(obj, "vertex_groups", ())}
    if not vg_idx or not getattr(obj.data, "uv_layers", None):
        z = np.zeros((px_sub, px_sub), dtype=np.float32)
        return {"w_head": z, "w_hands": z, "w_arms": z, "w_torso": np.ones_like(z)}
    uv0 = str(obj.data.uv_layers[0].name)
    mats_ant, poly_idx = list(obj.data.materials), [int(p.material_index) for p in obj.data.polygons]
    estado = _cfg._capturar_estado_cena(cena)

    def _bake_3ch(attr_nm: str, g_sets) -> np.ndarray:
        if attr_nm in obj.data.color_attributes:
            obj.data.color_attributes.remove(obj.data.color_attributes[attr_nm])
        attr = obj.data.color_attributes.new(name=attr_nm, type="FLOAT_COLOR", domain="POINT")
        for v in obj.data.vertices:
            ws = [sum(float(g.weight) for g in v.groups if g_sets[i] is not None and vg_idx.get(g.group, "") in g_sets[i]) for i in range(3)]
            attr.data[v.index].color = (min(1.0, ws[0]), min(1.0, ws[1]), min(1.0, ws[2]), 1.0)
        arr = _assar_emit_attr(cena, obj, px_sub, uv0, attr_nm, 4)
        obj.data.color_attributes.remove(obj.data.color_attributes[attr_nm])
        return arr

    try:
        a1 = _bake_3ch("_f3d_sem_a", (_VG_HEAD, _VG_HANDS, _VG_ARMS))
        a2 = _bake_3ch("_f3d_sem_b", (_VG_TORSO, None, None))
        return {"w_head": a1[:, :, 0], "w_hands": a1[:, :, 1], "w_arms": a1[:, :, 2], "w_torso": a2[:, :, 0]}
    finally:
        obj.data.materials.clear()
        for m in mats_ant:
            obj.data.materials.append(m)
        for p, mi in zip(obj.data.polygons, poly_idx):
            p.material_index = mi
        _cfg._restaurar_estado_cena(cena, estado)


def _redim_2d(arr: np.ndarray, h: int, w: int) -> np.ndarray:
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    return arr[np.ix_(np.linspace(0, arr.shape[0] - 1, h).astype(np.int32), np.linspace(0, arr.shape[1] - 1, w).astype(np.int32))]


def aplicar_pbr_semantico(
    cena, obj, img_hints_tmp, img_bc, px_sub: int, nome_base: str, *,
    elmo_fechado: bool = False, baked_masks: dict | None = None, img_dl_hints=None,
) -> dict:
    """Aplica calibracao PBR semantica H1 sobre ``img_hints_tmp`` (R=metallic, G=roughness, B=valid)."""
    _ = nome_base
    if elmo_fechado:
        return {"aplicado": False, "motivo": "elmo_fechado"}
    if bpy is None or obj is None or img_hints_tmp is None or img_bc is None or px_sub <= 0:
        return {"aplicado": False, "motivo": "precondicao_ausente"}
    hw, hh, bw, bh = int(img_hints_tmp.size[0]), int(img_hints_tmp.size[1]), int(img_bc.size[0]), int(img_bc.size[1])
    if min(hw, hh, bw, bh) <= 0:
        return {"aplicado": False, "motivo": "imagem_vazia"}

    h_buf = np.empty(hw * hh * 4, dtype=np.float32)
    img_hints_tmp.pixels.foreach_get(h_buf)
    h_arr = h_buf.reshape((hh, hw, 4)).copy()
    bc_buf = np.empty(bw * bh * 4, dtype=np.float32)
    img_bc.pixels.foreach_get(bc_buf)
    bc_arr = bc_buf.reshape((bh, bw, 4))
    bc_linear = _bleed_pele._imagem_bc_pixels_lineares(img_bc)
    bc_srgb_full = _bleed_pele._linear_para_srgb_np(bc_arr[:, :, :3]) if bc_linear else np.clip(bc_arr[:, :, :3], 0.0, 1.0)
    bc_srgb = _redim_2d(bc_srgb_full, hh, hw)

    dl_met = None
    if img_dl_hints is not None and getattr(img_dl_hints, "size", None):
        dw, dh = int(img_dl_hints.size[0]), int(img_dl_hints.size[1])
        if dw > 0 and dh > 0 and len(getattr(img_dl_hints, "pixels", ())) == dw * dh * 4:
            dl_b = np.empty(dw * dh * 4, dtype=np.float32)
            img_dl_hints.pixels.foreach_get(dl_b)
            dl_met = _redim_2d(dl_b.reshape((dh, dw, 4))[:, :, 0], hh, hw)

    ms = baked_masks if isinstance(baked_masks, dict) and "w_head" in baked_masks else _assar_mascaras_fallback(cena, obj, hh)
    valid = (h_arr[:, :, 2] > 0.5) | (_redim_2d(ms["valid"], hh, hw) if isinstance(ms.get("valid"), np.ndarray) else False)

    bc_out, met_out, rgh_out, stats = calcular_pbr_semantico_np(
        bc_srgb, h_arr[:, :, 0], h_arr[:, :, 1], valid,
        w_head=_redim_2d(ms["w_head"], hh, hw), w_hands=_redim_2d(ms["w_hands"], hh, hw),
        w_arms=_redim_2d(ms["w_arms"], hh, hw), w_torso=_redim_2d(ms["w_torso"], hh, hw),
        dl_met=dl_met, elmo_fechado=False,
    )
    h_arr[:, :, 0], h_arr[:, :, 1] = met_out, rgh_out
    img_hints_tmp.pixels.foreach_set(h_arr.ravel())
    if stats.get("blotches_levantados", 0) > 0:
        mudou = _redim_2d(np.any(bc_out > bc_srgb, axis=2), bh, bw)
        bc_new_full = bc_srgb_full.copy()
        bc_new_full[mudou] = np.maximum(bc_srgb_full[mudou], _redim_2d(bc_out, bh, bw)[mudou])
        bc_write = _rpj._srgb_to_lin(bc_new_full) if bc_linear else bc_new_full
        img_bc.pixels.foreach_set(np.concatenate([np.clip(bc_write, 0.0, 1.0), bc_arr[:, :, 3:4]], axis=-1).astype(np.float32).ravel())
    return stats


def visibilidade_suave(atraso, alfa):
    """Atenua gradualmente no limite de oclusão da câmera ortográfica."""
    return (1.0 - _rpj._smoothstep(.045, .085, atraso)) * _rpj._smoothstep(.5, .95, alfa)


def persistir_cor(cena, img_bc, caminho, stats):
    """A correção deve sobreviver mesmo que a etapa de bleed não escreva."""
    if not stats.get("blotches_levantados"):
        return img_bc
    if __package__:
        from . import bake_pbr_maps as maps
    else:
        import bake_pbr_maps as maps
    anterior = _cfg._capturar_estado_cena(cena)
    try:
        _cfg._configurar_render_png_linear(cena)
        return maps._salvar_e_recarregar_png(img_bc, caminho, "sRGB", cena)
    finally:
        _cfg._restaurar_estado_cena(cena, anterior)
