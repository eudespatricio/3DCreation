"""Refino semantico de ORM (pele/olhos/labios/cabelo/tecido) e mapa de espessura SSS."""

from __future__ import annotations

import importlib
import os
import sys
from array import array
from typing import Any

try:
    import bpy
except ImportError:  # pragma: no cover - permite import puro fora do Blender
    bpy = None  # type: ignore[assignment]

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_bleed_pele as _bleed
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_heal as _heal
    from . import bake_pbr_maps as _maps
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_bleed_pele as _bleed
    import bake_pbr_config as _cfg
    import bake_pbr_heal as _heal
    import bake_pbr_maps as _maps


def _maior_pot_ate(valor: int, teto: int = 1024) -> int:
    alvo = max(32, min(int(valor), int(teto)))
    pot = 1
    while (pot << 1) <= alvo:
        pot <<= 1
    return pot


def _box_blur_3x3_np(mask_f, passos: int = 2):
    out = mask_f.astype(np.float32, copy=True)
    for _ in range(max(1, int(passos))):
        px_p = np.pad(out, ((0, 0), (1, 1)), mode="edge")
        horiz = (px_p[:, :-2] + px_p[:, 1:-1] + px_p[:, 2:]) * np.float32(1.0 / 3.0)
        py_p = np.pad(horiz, ((1, 1), (0, 0)), mode="edge")
        out = (py_p[:-2, :] + py_p[1:-1, :] + py_p[2:, :]) * np.float32(1.0 / 3.0)
    return out


def _reamostrar_mask_np(mask_bool, px_src: int, px_dst: int):
    src_f = mask_bool.astype(np.float32)
    if px_src == px_dst:
        return src_f
    if px_src > px_dst and px_src % px_dst == 0:
        f = px_src // px_dst
        return src_f.reshape(px_dst, f, px_dst, f).mean(axis=(1, 3))
    sy = np.minimum(px_src - 1, (np.arange(px_dst) * px_src) // px_dst)
    sx = np.minimum(px_src - 1, (np.arange(px_dst) * px_src) // px_dst)
    return src_f[sy[:, None], sx[None, :]]


def _refinar_orm_e_sss_py(
    hints_buf, bc_buf, sem_buf, thick_buf, px_sub: int, bw: int, bh: int, px_sss: int, bc_linear: bool
) -> tuple[Any, dict]:
    ys = [min(bh - 1, (y * bh) // px_sub) for y in range(px_sub)]
    xs = [min(bw - 1, (x * bw) // px_sub) for x in range(px_sub)]
    skin_sss = [False] * (px_sub * px_sub)
    n_valid = n_skin = n_eyes = n_lips = n_hair = n_cloth = 0
    face_front_lums: list[float] = []
    face_lums: list[float] = []
    all_lums: list[float] = []
    amostras: list[tuple[int, int, float, float, float, float, float, float, float, float, float, float, bool]] = []

    for py, by in enumerate(ys):
        for px_i, bx in enumerate(xs):
            p = py * px_sub + px_i
            off = p * 4
            sem_r, sem_g, sem_b, sem_a = float(sem_buf[off]), float(sem_buf[off + 1]), float(sem_buf[off + 2]), float(sem_buf[off + 3])
            if sem_a < 0.5:
                continue
            n_valid += 1
            met_c, rough_c = float(hints_buf[off]), float(hints_buf[off + 1])
            bi = (by * bw + bx) * 4
            r, g, b = float(bc_buf[bi]), float(bc_buf[bi + 1]), float(bc_buf[bi + 2])
            if bc_linear:
                r, g, b = _bleed._linear_para_srgb_val(r), _bleed._linear_para_srgb_val(g), _bleed._linear_para_srgb_val(b)
            cmax, cmin = max(r, g, b), min(r, g, b)
            sat = (cmax - cmin) / max(cmax, 1e-4)
            luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
            raw_skin = (met_c < 0.35) and _bleed._eh_pele_srgb_py(r, g, b)
            if raw_skin:
                all_lums.append(luma)
                if 0.10 <= sem_g < 0.35:
                    face_front_lums.append(luma)
                if sem_r >= 0.84:
                    face_lums.append(luma)
            amostras.append((p, off, sem_r, sem_g, sem_b, met_c, rough_c, r, g, b, luma, sat, raw_skin))

    if len(face_front_lums) >= 8:
        pool_f = sorted(face_front_lums)
        skin_luma_ref = pool_f[int(0.75 * (len(pool_f) - 1))]
    elif len(face_lums) >= 8:
        pool_h = sorted(face_lums)
        skin_luma_ref = pool_h[int(0.90 * (len(pool_h) - 1))]
    elif all_lums:
        pool_a = sorted(all_lums)
        skin_luma_ref = pool_a[int(0.75 * (len(pool_a) - 1))]
    else:
        skin_luma_ref = 0.55
    lim_hair = min(0.32, 0.55 * skin_luma_ref)
    lim_cloth = min(0.36, 0.58 * skin_luma_ref)

    for p, off, sem_r, sem_g, sem_b, met_c, rough_c, r, g, b, luma, sat, raw_skin in amostras:
        dark_hair = (sem_b >= 0.5) and (met_c < 0.25) and (luma < lim_hair)
        dark_cloth = (0.35 <= sem_r <= 0.78) and (sem_b < 0.5) and (met_c < 0.20) and (luma < lim_cloth)
        bright_cloth = (sem_r < 0.82) and (sem_b < 0.5) and (met_c < 0.20) and (luma > 0.76) and (sat < 0.16)
        eh_skin = raw_skin and (not dark_hair) and (not dark_cloth) and (not bright_cloth)
        eh_eye = (not eh_skin) and (sem_g >= 0.75) and (met_c < 0.35)
        eh_lip = (0.35 <= sem_g < 0.75) and (met_c < 0.35) and (r > g * 1.12) and (r > b * 1.15)
        eh_hair = (not eh_skin) and (not eh_eye) and (not eh_lip) and (sem_b >= 0.5) and (met_c < 0.25) and (luma < 0.78)
        eh_cloth = (not eh_skin) and (not eh_hair) and (not eh_eye) and (not eh_lip) and (sem_r < 0.82) and (met_c < 0.20)
        if eh_skin or eh_lip:
            skin_sss[p] = True
        if eh_eye:
            hints_buf[off], hints_buf[off + 1] = 0.0, max(0.10, min(rough_c, 0.22))
            n_eyes += 1
        elif eh_lip:
            hints_buf[off], hints_buf[off + 1] = 0.0, min(0.46, max(0.34, rough_c))
            n_lips += 1
        elif eh_skin:
            hints_buf[off], hints_buf[off + 1] = 0.0, min(0.76, max(0.62, rough_c))
            n_skin += 1
        elif eh_hair:
            hints_buf[off], hints_buf[off + 1] = 0.0, min(0.85, max(0.72, rough_c))
            n_hair += 1
        elif eh_cloth:
            hints_buf[off], hints_buf[off + 1] = 0.0, min(0.95, max(0.82, rough_c))
            n_cloth += 1
        if eh_eye or eh_lip or eh_skin or eh_hair or eh_cloth:
            hints_buf[off + 2] = max(float(hints_buf[off + 2]), 1.0)

    n_sss_tot = px_sss * px_sss
    skin_sub = [1.0 if skin_sss[min(px_sub - 1, (y * px_sub) // px_sss) * px_sub + min(px_sub - 1, (x * px_sub) // px_sss)] else 0.0 for y in range(px_sss) for x in range(px_sss)]
    for _ in range(2):
        h_l = [(skin_sub[y * px_sss + max(0, x - 1)] + skin_sub[y * px_sss + x] + skin_sub[y * px_sss + min(px_sss - 1, x + 1)]) / 3.0 for y in range(px_sss) for x in range(px_sss)]
        skin_sub = [(h_l[max(0, y - 1) * px_sss + x] + h_l[y * px_sss + x] + h_l[min(px_sss - 1, y + 1) * px_sss + x]) / 3.0 for y in range(px_sss) for x in range(px_sss)]

    tem_tk = thick_buf is not None and len(thick_buf) == n_sss_tot * 4
    sss_buf = array("f", [0.0]) * (n_sss_tot * 4)
    th_vals: list[float] = []
    for p in range(n_sss_tot):
        tk = max(0.0, min(1.0, 1.0 - float(thick_buf[p * 4]))) if tem_tk else 0.5
        if skin_sub[p] >= 0.5:
            th_vals.append(tk)
        val = max(0.0, min(1.0, skin_sub[p] * min(1.0, 0.35 + 0.65 * (tk ** 0.75))))
        o = p * 4
        sss_buf[o], sss_buf[o + 1], sss_buf[o + 2], sss_buf[o + 3] = val, val, val, 1.0

    n_skin_sss = sum(1 for v in skin_sss if v)
    skin_frac = (n_skin_sss / float(n_valid)) if n_valid > 0 else 0.0
    th_vals.sort()
    th_mean = (sum(th_vals) / float(len(th_vals))) if th_vals else 0.0
    th_p95 = th_vals[min(len(th_vals) - 1, int(0.95 * (len(th_vals) - 1)))] if th_vals else 0.0
    return sss_buf, {
        "aplicado": (n_skin + n_eyes + n_lips + n_hair + n_cloth) > 0,
        "sss_gerado": skin_frac >= 0.015,
        "skin_frac": round(skin_frac, 4),
        "pixels_pele": n_skin, "pixels_olhos": n_eyes, "pixels_labios": n_lips,
        "pixels_cabelo": n_hair, "pixels_tecido": n_cloth,
        "thinness_media_pele": round(th_mean, 4), "thinness_p95_pele": round(th_p95, 4),
    }


def refinar_orm_e_gerar_sss_buf(
    hints_buf, bc_buf, sem_buf, thick_buf, px_sub: int, bw: int, bh: int, px_sss: int, *,
    bc_linear: bool = True,
) -> tuple[Any, dict]:
    """Refina metallic/roughness por classe semantica no ``hints_buf`` e gera mapa RGBA linear SSS."""
    vazio = {"aplicado": False, "sss_gerado": False, "skin_frac": 0.0,
             "pixels_pele": 0, "pixels_olhos": 0, "pixels_labios": 0,
             "pixels_cabelo": 0, "pixels_tecido": 0,
             "thinness_media_pele": 0.0, "thinness_p95_pele": 0.0}
    if px_sub <= 0 or bw <= 0 or bh <= 0 or px_sss <= 0 or hints_buf is None or bc_buf is None or sem_buf is None:
        return None, vazio
    if np is None:
        return _refinar_orm_e_sss_py(hints_buf, bc_buf, sem_buf, thick_buf, px_sub, bw, bh, px_sss, bc_linear)

    h_arr = np.asarray(hints_buf, dtype=np.float32).reshape(px_sub, px_sub, 4).copy()
    bc_arr = np.asarray(bc_buf, dtype=np.float32).reshape(bh, bw, 4)
    sem_arr = np.asarray(sem_buf, dtype=np.float32).reshape(px_sub, px_sub, 4)

    sy = np.minimum(bh - 1, (np.arange(px_sub) * bh) // px_sub)
    sx = np.minimum(bw - 1, (np.arange(px_sub) * bw) // px_sub)
    rgb = bc_arr[sy[:, None], sx[None, :], :3]
    rgb_srgb = _bleed._linear_para_srgb_np(rgb) if bc_linear else np.clip(rgb, 0.0, 1.0)
    r, g, b = rgb_srgb[:, :, 0], rgb_srgb[:, :, 1], rgb_srgb[:, :, 2]
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    sat = np.where(cmax > 1e-4, (cmax - cmin) / np.maximum(cmax, 1e-4), 0.0)
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b

    met_cur, rough_cur = h_arr[:, :, 0], h_arr[:, :, 1]
    sem_r, sem_g, sem_b, valid_uv = sem_arr[:, :, 0], sem_arr[:, :, 1], sem_arr[:, :, 2], sem_arr[:, :, 3] >= 0.5

    raw_skin = valid_uv & _bleed._eh_pele_srgb_np(rgb_srgb) & (met_cur < 0.35)
    face_front = raw_skin & (sem_g >= 0.10) & (sem_g < 0.35)
    face_raw = raw_skin & (sem_r >= 0.84)
    if int(np.count_nonzero(face_front)) >= 8:
        skin_luma_ref = float(np.percentile(luma[face_front], 75))
    elif int(np.count_nonzero(face_raw)) >= 8:
        skin_luma_ref = float(np.percentile(luma[face_raw], 90))
    elif np.any(raw_skin):
        skin_luma_ref = float(np.percentile(luma[raw_skin], 75))
    else:
        skin_luma_ref = 0.55
    dark_hair = valid_uv & (sem_b >= 0.5) & (met_cur < 0.25) & (luma < min(0.32, 0.55 * skin_luma_ref))
    dark_cloth = valid_uv & (sem_r >= 0.35) & (sem_r <= 0.78) & (sem_b < 0.5) & (met_cur < 0.20) & (luma < min(0.36, 0.58 * skin_luma_ref))
    bright_cloth = valid_uv & (sem_r < 0.82) & (sem_b < 0.5) & (met_cur < 0.20) & (luma > 0.76) & (sat < 0.16)

    skin_mask = raw_skin & (~dark_hair) & (~dark_cloth) & (~bright_cloth)
    eye_mask = valid_uv & (sem_g >= 0.75) & (~skin_mask) & (met_cur < 0.35)
    lip_mask = valid_uv & (sem_g >= 0.35) & (sem_g < 0.75) & (met_cur < 0.35) & (r > g * 1.12) & (r > b * 1.15)
    skin_body = skin_mask & (~eye_mask) & (~lip_mask)
    hair_mask = valid_uv & (sem_b >= 0.5) & (~skin_mask) & (~eye_mask) & (~lip_mask) & (met_cur < 0.25) & (luma < 0.78)
    cloth_mask = valid_uv & (sem_r < 0.82) & (~skin_mask) & (~hair_mask) & (~eye_mask) & (~lip_mask) & (met_cur < 0.20)

    if np.any(eye_mask):
        h_arr[eye_mask, 0] = 0.0
        h_arr[eye_mask, 1] = np.clip(np.minimum(rough_cur[eye_mask], 0.22), 0.10, 0.22)
    if np.any(lip_mask):
        h_arr[lip_mask, 0] = 0.0
        h_arr[lip_mask, 1] = np.clip(rough_cur[lip_mask], 0.34, 0.46)
    if np.any(skin_body):
        h_arr[skin_body, 0] = 0.0
        h_arr[skin_body, 1] = np.clip(rough_cur[skin_body], 0.62, 0.76)
    if np.any(hair_mask):
        h_arr[hair_mask, 0] = 0.0
        h_arr[hair_mask, 1] = np.clip(rough_cur[hair_mask], 0.72, 0.85)
    if np.any(cloth_mask):
        h_arr[cloth_mask, 0] = 0.0
        h_arr[cloth_mask, 1] = np.clip(rough_cur[cloth_mask], 0.82, 0.95)

    ref_any = eye_mask | lip_mask | skin_body | hair_mask | cloth_mask
    if np.any(ref_any):
        h_arr[ref_any, 2] = np.maximum(h_arr[ref_any, 2], 1.0)
        if isinstance(hints_buf, np.ndarray):
            hints_buf[...] = h_arr.reshape(hints_buf.shape).astype(hints_buf.dtype, copy=False)
        else:
            _heal._escrever_buf_saida(hints_buf, h_arr)

    skin_sss = skin_mask | lip_mask
    skin_resamp = _reamostrar_mask_np(skin_sss, px_sub, px_sss)
    skin_soft = _box_blur_3x3_np(skin_resamp, passos=2)

    if thick_buf is not None and len(thick_buf) == px_sss * px_sss * 4:
        tk_arr = np.asarray(thick_buf, dtype=np.float32).reshape(px_sss, px_sss, 4)
        thinness = np.clip(1.0 - tk_arr[:, :, 0], 0.0, 1.0)
    else:
        thinness = np.full((px_sss, px_sss), 0.5, dtype=np.float32)

    sss_val = np.clip(skin_soft * np.clip(0.35 + 0.65 * (np.maximum(thinness, 0.0) ** 0.75), 0.0, 1.0), 0.0, 1.0)
    sss_rgba = np.empty((px_sss, px_sss, 4), dtype=np.float32)
    sss_rgba[:, :, 0] = sss_val
    sss_rgba[:, :, 1] = sss_val
    sss_rgba[:, :, 2] = sss_val
    sss_rgba[:, :, 3] = 1.0

    out_buf = array("f")
    out_buf.frombytes(np.ascontiguousarray(sss_rgba, dtype=np.float32).tobytes())

    n_valid = int(np.count_nonzero(valid_uv))
    skin_frac = (float(np.count_nonzero(skin_sss)) / float(n_valid)) if n_valid > 0 else 0.0
    skin_px_sub = skin_resamp >= 0.5
    th_mean = float(np.mean(thinness[skin_px_sub])) if np.any(skin_px_sub) else 0.0
    th_p95 = float(np.percentile(thinness[skin_px_sub], 95)) if np.any(skin_px_sub) else 0.0
    return out_buf, {
        "aplicado": bool(np.any(ref_any)),
        "sss_gerado": skin_frac >= 0.015,
        "skin_frac": round(skin_frac, 4),
        "pixels_pele": int(np.count_nonzero(skin_body)),
        "pixels_olhos": int(np.count_nonzero(eye_mask)),
        "pixels_labios": int(np.count_nonzero(lip_mask)),
        "pixels_cabelo": int(np.count_nonzero(hair_mask)),
        "pixels_tecido": int(np.count_nonzero(cloth_mask)),
        "thinness_media_pele": round(th_mean, 4),
        "thinness_p95_pele": round(th_p95, 4),
    }


def _decodificar_sem_bake_cycles(sem_buf, px_sub: int) -> None:
    """Converte encoding ``R = 0.05 + 0.95*z_frac`` para contrato ``(z_frac, eye/lip, head, valid_uv)``."""
    if np is not None:
        arr = np.asarray(sem_buf, dtype=np.float32).reshape(px_sub, px_sub, 4)
        mapped = (arr[:, :, 0] >= 0.025) | (arr[:, :, 1] >= 0.025) | (arr[:, :, 2] >= 0.025)
        arr[:, :, 0] = np.where(mapped, np.clip((arr[:, :, 0] - 0.05) / 0.95, 0.0, 1.0), 0.0)
        arr[:, :, 3] = np.where(mapped, 1.0, 0.0)
        _heal._escrever_buf_saida(sem_buf, arr)
        return
    for off in range(0, px_sub * px_sub * 4, 4):
        r, g, b = float(sem_buf[off]), float(sem_buf[off + 1]), float(sem_buf[off + 2])
        if r >= 0.025 or g >= 0.025 or b >= 0.025:
            sem_buf[off] = max(0.0, min(1.0, (r - 0.05) / 0.95))
            sem_buf[off + 3] = 1.0
        else:
            sem_buf[off], sem_buf[off + 3] = 0.0, 0.0


def aplicar_orm_semantico_e_sss(
    cena, obj, img_hints_tmp, img_bc, saida_dir: str, nome_base: str, px_sub: int, *,
    tipo_item: str | None = None, elmo_fechado: bool = False, rosto_descoberto: bool = True,
) -> dict:
    """Assa mascara semantica + espessura AO invertida em Cycles, refina ORM e salva ``_sss.png``."""
    skip = {"aplicado": False, "sss_gerado": False, "motivo": "nao_aplicavel"}
    if tipo_item and str(tipo_item).strip() != "personagem_humanoide":
        return skip
    if elmo_fechado or not rosto_descoberto:
        return {"aplicado": False, "sss_gerado": False, "motivo": "elmo_ou_rosto_coberto"}
    if bpy is None or obj is None or getattr(obj, "data", None) is None or img_hints_tmp is None or img_bc is None:
        return skip
    if not obj.data.uv_layers or len(obj.data.polygons) < 400 or not obj.data.vertices or px_sub <= 0:
        return skip

    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    w_m, d_m, z_min, h_m = max(xs) - min(xs), max(ys) - min(ys), min(zs), max(zs) - min(zs)
    if h_m <= 1e-6 or h_m < 0.80 * max(w_m, d_m) or d_m > 0.72 * h_m:
        return skip

    cx_mid = 0.5 * (min(xs) + max(xs))
    top_xs = [v.co.x for v in obj.data.vertices if v.co.z >= z_min + 0.86 * h_m and abs(v.co.x - cx_mid) <= 0.16 * h_m]
    cx_h = (sum(top_xs) / float(len(top_xs))) if top_xs else cx_mid

    px_sss = _maior_pot_ate(px_sub, 1024)
    uv0_nome, attr_nome = str(obj.data.uv_layers[0].name), "_f3d_sem_mask_tmp"
    mats_ant, poly_mat_indices = list(obj.data.materials), [int(p.material_index) for p in obj.data.polygons]
    estado_cena = _cfg._capturar_estado_cena(cena)
    engine_ant = str(cena.render.engine)
    s2a_ant, clear_ant = bool(cena.render.bake.use_selected_to_active), bool(cena.render.bake.use_clear)
    margin_ant, samples_ant = int(cena.render.bake.margin), int(cena.cycles.samples)
    active_ant = bpy.context.view_layer.objects.active
    mat_sem = tex_sem = img_sem = mat_tk = tex_tk = img_tk = img_sss = None

    try:
        if attr_nome in obj.data.color_attributes:
            obj.data.color_attributes.remove(obj.data.color_attributes[attr_nome])
        attr = obj.data.color_attributes.new(name=attr_nome, type="FLOAT_COLOR", domain="CORNER")
        for poly in obj.data.polygons:
            c, n = poly.center, poly.normal
            zf = max(0.0, min(1.0, (c.z - z_min) / h_m))
            dx_h = abs(c.x - cx_h)
            if 0.900 <= zf <= 0.948 and (0.006 * h_m) <= dx_h <= (0.058 * h_m) and n.y > 0.30:
                zone_fg = 1.0
            elif 0.860 <= zf <= 0.895 and dx_h <= (0.036 * h_m) and n.y > 0.40:
                zone_fg = 0.5
            elif 0.845 <= zf <= 0.955 and dx_h <= (0.085 * h_m) and n.y > 0.35:
                zone_fg = 0.20
            else:
                zone_fg = 0.0
            head_hair = 1.0 if ((zf >= 0.78 and dx_h <= 0.16 * h_m) or (zf >= 0.62 and dx_h <= 0.15 * h_m and n.y < -0.15)) else 0.0
            col = (0.05 + 0.95 * zf, zone_fg, head_hair, 1.0)
            for li in poly.loop_indices:
                attr.data[li].color = col

        if cena.render.engine != "CYCLES":
            _cfg._configurar_dispositivo_cycles(cena, preferir_gpu=True)
        obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
        obj.data.uv_layers[uv0_nome].active_render = True
        cena.render.bake.use_selected_to_active, cena.render.bake.use_clear = False, True

        # Passe 1: mascara semantica UV0
        mat_sem, tex_sem = _maps._criar_material_alvo_bake(f"{nome_base}_sem_mask_mat_tmp")
        nt_s = mat_sem.node_tree
        if (bsdf := nt_s.nodes.get("Principled BSDF")) is not None:
            nt_s.nodes.remove(bsdf)
        out_s = nt_s.nodes.get("Material Output") or nt_s.nodes.new("ShaderNodeOutputMaterial")
        vc_s = nt_s.nodes.new("ShaderNodeVertexColor")
        vc_s.layer_name = attr_nome
        em_s = nt_s.nodes.new("ShaderNodeEmission")
        em_s.inputs["Strength"].default_value = 1.0
        nt_s.links.new(vc_s.outputs["Color"], em_s.inputs["Color"])
        nt_s.links.new(em_s.outputs["Emission"], out_s.inputs["Surface"])

        img_sem = bpy.data.images.new(f"{nome_base}_sem_mask_tmp", width=px_sub, height=px_sub, alpha=False)
        img_sem.colorspace_settings.name = "Non-Color"
        tex_sem.image, tex_sem.select, nt_s.nodes.active = img_sem, True, tex_sem
        obj.data.materials.clear()
        obj.data.materials.append(mat_sem)
        cena.render.bake.margin, cena.cycles.samples = max(4, px_sub // 256), 1
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        _cfg._executar_bake_seguro(cena, type="EMIT")

        # Passe 2: AO com normais invertidas (espessura fisica local para SSS)
        mat_tk, tex_tk = _maps._criar_material_alvo_bake(f"{nome_base}_thick_mat_tmp")
        nt_t = mat_tk.node_tree
        if (bsdf_t := nt_t.nodes.get("Principled BSDF")) is not None:
            nt_t.nodes.remove(bsdf_t)
        out_t = nt_t.nodes.get("Material Output") or nt_t.nodes.new("ShaderNodeOutputMaterial")
        ao_n = nt_t.nodes.new("ShaderNodeAmbientOcclusion")
        ao_n.samples = 8
        ao_n.inside = True
        if hasattr(ao_n, "only_local"):
            ao_n.only_local = True
        if "Distance" in ao_n.inputs:
            ao_n.inputs["Distance"].default_value = max(0.02, 0.075 * h_m)
        em_t = nt_t.nodes.new("ShaderNodeEmission")
        em_t.inputs["Strength"].default_value = 1.0
        nt_t.links.new(ao_n.outputs["AO"], em_t.inputs["Color"])
        nt_t.links.new(em_t.outputs["Emission"], out_t.inputs["Surface"])

        img_tk = bpy.data.images.new(f"{nome_base}_thick_tmp", width=px_sss, height=px_sss, alpha=False)
        img_tk.colorspace_settings.name = "Non-Color"
        tex_tk.image, tex_tk.select, nt_t.nodes.active = img_tk, True, tex_tk
        obj.data.materials.clear()
        obj.data.materials.append(mat_tk)
        cena.render.bake.margin, cena.cycles.samples = max(4, px_sss // 128), 8
        _cfg._executar_bake_seguro(cena, type="EMIT")

        bw, bh = int(img_bc.size[0]), int(img_bc.size[1])
        sem_buf = _heal._ler_buf_imagem(img_sem, px_sub, px_sub)
        _decodificar_sem_bake_cycles(sem_buf, px_sub)
        h_buf = _heal._ler_buf_imagem(img_hints_tmp, px_sub, px_sub)
        bc_buf = _heal._ler_buf_imagem(img_bc, bw, bh)
        tk_buf = _heal._ler_buf_imagem(img_tk, px_sss, px_sss)
        sss_rgba, info = refinar_orm_e_gerar_sss_buf(
            h_buf, bc_buf, sem_buf, tk_buf, px_sub, bw, bh, px_sss,
            bc_linear=_bleed._imagem_bc_pixels_lineares(img_bc),
        )
        if info.get("aplicado"):
            img_hints_tmp.pixels.foreach_set(h_buf)
        if info.get("sss_gerado") and sss_rgba is not None:
            nome_sss = f"{nome_base}_sss.png"
            path_sss = os.path.join(saida_dir, nome_sss)
            img_sss = bpy.data.images.new(f"{nome_base}_sss_out_tmp", width=px_sss, height=px_sss, alpha=False)
            img_sss.colorspace_settings.name = "Non-Color"
            img_sss.pixels.foreach_set(sss_rgba)
            _cfg._configurar_render_png_linear(cena)
            cena.render.image_settings.compression = 90
            img_sss.save_render(filepath=path_sss, scene=cena)
            info["caminho"] = nome_sss
            info["px"] = px_sss
            info["bytes"] = int(os.path.getsize(path_sss))
        return info
    finally:
        for tex_t in (tex_sem, tex_tk):
            if tex_t is not None:
                tex_t.image = None
        for im_t in (img_sem, img_tk, img_sss):
            if im_t is not None and im_t.name in bpy.data.images and im_t.users == 0:
                bpy.data.images.remove(im_t)
        _heal._restaurar_materiais_e_indices(obj, mats_ant, poly_mat_indices)
        if attr_nome in obj.data.color_attributes:
            obj.data.color_attributes.remove(obj.data.color_attributes[attr_nome])
        if uv0_nome in obj.data.uv_layers:
            obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
            obj.data.uv_layers[uv0_nome].active_render = True
        for mat_t in (mat_sem, mat_tk):
            if mat_t is not None and mat_t.name in bpy.data.materials and mat_t.users == 0:
                bpy.data.materials.remove(mat_t)
        cena.render.bake.use_selected_to_active, cena.render.bake.use_clear = s2a_ant, clear_ant
        cena.render.bake.margin, cena.cycles.samples, cena.render.engine = margin_ant, samples_ant, engine_ant
        _cfg._restaurar_estado_cena(cena, estado_cena)
        if active_ant is not None:
            bpy.context.view_layer.objects.active = active_ant
