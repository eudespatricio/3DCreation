"""Registro 4-DOF NCC e mascara facial suave para projecao ortografica frontal restrita ao rosto."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
from array import array
from typing import Any

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]

try:
    import bmesh
    import bpy
    from mathutils import Vector
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment,misc]

if __package__:
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_maps as _maps
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_config as _cfg
    import bake_pbr_maps as _maps


def _srgb_to_lin(arr):
    c = np.clip(arr, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _smoothstep(edge0, edge1, x):
    diff = edge1 - edge0
    if isinstance(diff, (int, float)):
        if abs(diff) < 1e-8:
            return (x >= edge1).astype(np.float32)
        t = np.clip((x - edge0) / diff, 0.0, 1.0)
    else:
        t = np.clip((x - edge0) / np.where(np.abs(diff) < 1e-8, 1.0, diff), 0.0, 1.0)
        t = np.where(np.abs(diff) < 1e-8, (x >= edge1).astype(np.float32), t)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _bilinear_sample_rgba(arr, u, v):
    h, w = arr.shape[:2]
    x = np.clip(u, 0.0, 1.0) * max(w - 1, 1)
    y = np.clip(v, 0.0, 1.0) * max(h - 1, 1)
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    return (arr[y0, x0] * (1.0 - fx) + arr[y0, x1] * fx) * (1.0 - fy) + (arr[y1, x0] * (1.0 - fx) + arr[y1, x1] * fx) * fy


def _box_blur_2d(arr, radius: int = 2, passes: int = 2):
    out = arr.astype(np.float32, copy=True)
    if radius <= 0:
        return out
    k = 2 * radius + 1
    for _ in range(max(1, passes)):
        pad_x = np.pad(out, ((0, 0), (radius, radius)) + ((0, 0),) * (out.ndim - 2), mode="edge")
        horiz = sum(pad_x[:, i : i + out.shape[1]] for i in range(k)) / float(k)
        pad_y = np.pad(horiz, ((radius, radius), (0, 0)) + ((0, 0),) * (out.ndim - 2), mode="edge")
        out = sum(pad_y[i : i + out.shape[0], :] for i in range(k)) / float(k)
    return out


def _grad_mag_2d(luma):
    gx, gy = np.zeros_like(luma), np.zeros_like(luma)
    gx[:, 1:-1] = 0.5 * (luma[:, 2:] - luma[:, :-2])
    gy[1:-1, :] = 0.5 * (luma[2:, :] - luma[:-2, :])
    return np.sqrt(gx * gx + gy * gy)


def _ncc_weighted(a, b, w) -> float:
    ws = float(np.sum(w))
    if ws <= 1e-6:
        return 0.0
    da, db = a - float(np.sum(a * w) / ws), b - float(np.sum(b * w) / ws)
    denom = float(np.sqrt(max(0.0, float(np.sum(w * da * da)) * float(np.sum(w * db * db)))))
    return float(np.sum(w * da * db) / denom) if denom > 1e-8 else 0.0


def _detectar_chin_neck_z_3d(obj, min_v, max_v) -> tuple[float, float, float, float, float, float, float]:
    """Detecta ``(z_neck, z_chin, cx_head_tx, head_half_tx, y_front_guard, jaw_half_tx, eye_half_tx)``."""
    dx = max(float(max_v.x - min_v.x), 1e-6)
    dz = max(float(max_v.z - min_v.z), 1e-6)
    cx_mid = 0.5 * float(min_v.x + max_v.x)
    mw = obj.matrix_world
    pts = np.array([(mw @ v.co)[:] for v in obj.data.vertices], dtype=np.float64)
    z_frac = (pts[:, 2] - float(min_v.z)) / dz
    z_lo_n, z_hi_n = 0.815, 0.858
    vg_head = getattr(obj, "vertex_groups", None)
    if vg_head and "Head" in vg_head:
        h_idx = vg_head["Head"].index
        h_zs = [float(z_frac[v.index]) for v in obj.data.vertices if any(g.group == h_idx and g.weight >= 0.5 for g in v.groups)]
        if len(h_zs) >= 8:
            z_lo_n, z_hi_n = max(0.75, min(h_zs) - 0.025), min(0.90, min(h_zs) + 0.030)

    neck_best = (1e9, 0.5 * (z_lo_n + z_hi_n))
    profile: list[tuple[float, float]] = []
    for i in range(max(740, int(z_lo_n * 1000) - 10), 906, 2):
        f = i / 1000.0
        m = (np.abs(z_frac - f) <= 0.004) & (np.abs(pts[:, 0] - cx_mid) <= 0.14 * dz)
        if int(np.count_nonzero(m)) < 4:
            continue
        w_n = float(pts[m, 0].max() - pts[m, 0].min())
        front_y = float(np.percentile(pts[m, 1], 98))
        profile.append((f, front_y))
        if z_lo_n <= f <= z_hi_n and w_n < neck_best[0]:
            neck_best = (w_n, f)

    z_neck = float(neck_best[1])
    y_neck = next((fy for f, fy in profile if abs(f - z_neck) < 0.005), float(np.percentile(pts[:, 1], 75)))
    m_neck_y = (np.abs(z_frac - z_neck) <= 0.006) & (np.abs(pts[:, 0] - cx_mid) <= 0.14 * dz)
    y_neck_p90 = float(np.percentile(pts[m_neck_y, 1], 90)) if int(np.count_nonzero(m_neck_y)) >= 6 else float(np.percentile(pts[:, 1], 70))
    y_front_guard = y_neck_p90 - 0.005 * (dz / 1.74)

    passo_queixo = 0.018 * (dz / 1.74)
    z_chin = min(0.895, z_neck + 0.035)
    for f, fy in profile:
        if f > z_neck + 0.015 and (fy - y_neck) >= passo_queixo:
            z_chin = float(f)
            break
    z_chin = max(0.840, min(0.900, z_chin))

    head_m = (z_frac >= max(z_chin + 0.006, 0.880)) & (z_frac <= 0.955) & (np.abs(pts[:, 0] - cx_mid) <= 0.16 * dz)
    if int(np.count_nonzero(head_m)) >= 12:
        hx = pts[head_m, 0]
        cx_h = 0.5 * (float(np.percentile(hx, 2)) + float(np.percentile(hx, 98)))
        hw = 0.5 * (float(np.percentile(hx, 98)) - float(np.percentile(hx, 2)))
        cx_head_tx = max(0.25, min(0.75, (float(max_v.x) - cx_h) / dx))
        head_half_tx = max(0.045, min(0.140, hw / dx))
    else:
        cx_head_tx, head_half_tx = 0.50, 0.072

    def _half_tx_faixa(z_tgt: float, lo: float, hi: float, padrao: float) -> float:
        mf = (np.abs(z_frac - z_tgt) <= 0.006) & (pts[:, 1] >= y_front_guard) & (np.abs(pts[:, 0] - cx_mid) <= 0.13 * dz)
        if int(np.count_nonzero(mf)) < 8:
            return padrao
        fx = pts[mf, 0]
        return max(lo, min(hi, 0.5 * (float(np.percentile(fx, 98)) - float(np.percentile(fx, 2))) / dx))

    jaw_half_tx = _half_tx_faixa(min(0.94, z_chin + 0.008), 0.024, 0.065, min(0.042, head_half_tx * 0.58))
    eye_half_tx = _half_tx_faixa(min(0.96, z_chin + 0.048), 0.040, 0.090, min(0.058, head_half_tx * 0.84))
    eye_half_tx = max(eye_half_tx, jaw_half_tx + 0.008)
    return (round(z_neck, 4), round(z_chin, 4), round(cx_head_tx, 5), round(head_half_tx, 5),
            round(y_front_guard, 5), round(jaw_half_tx, 5), round(eye_half_tx, 5))


def registrar_rosto_4dof_ncc(
    nat_head_rgba, src_2d_rgba, uv_bbox: tuple[float, float, float, float],
    tx_lo: float, tx_hi: float, tz_lo: float, tz_hi: float, *, tx_piv: float = 0.50, tz_piv: float = 0.915,
) -> dict:
    """Registra recorte 2D sobre render ortografico nativo da cabeca em ``(du, dv, su, sv)`` via NCC."""
    ident = {
        "tx_piv": float(tx_piv), "tz_piv": float(tz_piv),
        "du": 0.0, "dv": 0.0, "su": 1.0, "sv": 1.0,
        "ncc_before": 0.0, "ncc_after": 0.0, "convergiu": False,
    }
    if np is None or nat_head_rgba is None or src_2d_rgba is None:
        return ident
    u0, u1, v0, v1 = [float(x) for x in uv_bbox]
    du_box, dv_box = u1 - u0, v1 - v0
    tx_span, tz_span = tx_hi - tx_lo, tz_hi - tz_lo
    if du_box <= 1e-4 or dv_box <= 1e-4 or tx_span <= 1e-4 or tz_span <= 1e-4:
        return ident

    gx0, gx1 = max(tx_lo, tx_piv - 0.075), min(tx_hi, tx_piv + 0.075)
    gz0, gz1 = max(tz_lo, 0.870), min(tz_hi, 0.962)
    if gx1 - gx0 <= 0.02 or gz1 - gz0 <= 0.02:
        return ident

    gx = np.linspace(gx0, gx1, 64, dtype=np.float32)
    gz = np.linspace(gz0, gz1, 64, dtype=np.float32)
    g_tx, g_tz = np.meshgrid(gx, gz)

    nat_samp = _bilinear_sample_rgba(nat_head_rgba, (g_tx - tx_lo) / tx_span, (g_tz - tz_lo) / tz_span)
    nat_lin = _srgb_to_lin(nat_samp[:, :, :3])
    nat_lum = 0.2126 * nat_lin[:, :, 0] + 0.7152 * nat_lin[:, :, 1] + 0.0722 * nat_lin[:, :, 2]
    nat_grad = _grad_mag_2d(nat_lum)
    nat_a = nat_samp[:, :, 3] >= 0.65
    if int(np.count_nonzero(nat_a)) < 64:
        return ident
    nat_w = np.where(nat_a, np.where(nat_lum > 0.06, 1.0, 0.45), 0.0).astype(np.float32)

    src_blur = _box_blur_2d(_srgb_to_lin(src_2d_rgba[:, :, :3]), radius=2, passes=2)
    src_reg = np.dstack([src_blur, np.clip(src_2d_rgba[:, :, 3], 0.0, 1.0)])

    def _eval(du: float, dv: float, su: float, sv: float) -> float:
        u2n = tx_piv + su * (g_tx - tx_piv) + du
        v2n = tz_piv + sv * (g_tz - tz_piv) + dv
        samp = _bilinear_sample_rgba(src_reg, u0 + u2n * du_box, v0 + v2n * dv_box)
        lum2 = 0.2126 * samp[:, :, 0] + 0.7152 * samp[:, :, 1] + 0.0722 * samp[:, :, 2]
        w_eff = nat_w * (samp[:, :, 3] >= 0.45)
        if int(np.count_nonzero(w_eff > 0.0)) < 48:
            return -1.0
        reg_iso = -0.04 * (su - sv) ** 2
        return 0.62 * _ncc_weighted(lum2, nat_lum, w_eff) + 0.38 * _ncc_weighted(_grad_mag_2d(lum2), nat_grad, w_eff) + reg_iso

    ncc_before = _eval(0.0, 0.0, 1.0, 1.0)
    best = (ncc_before, 0.0, 0.0, 1.0, 1.0)

    for su in np.linspace(0.90, 1.24, 7):
        for sv in np.linspace(0.88, 1.20, 7):
            for du in np.linspace(-0.018, 0.018, 7):
                for dv in np.linspace(-0.032, 0.012, 9):
                    sc = _eval(float(du), float(dv), float(su), float(sv))
                    if sc > best[0]:
                        best = (sc, float(du), float(dv), float(su), float(sv))

    for span_t, span_s in ((0.006, 0.06), (0.0025, 0.025)):
        _, bdu, bdv, bsu, bsv = best
        for su in np.linspace(max(0.86, bsu - span_s), min(1.24, bsu + span_s), 7):
            for sv in np.linspace(max(0.86, bsv - span_s), min(1.24, bsv + span_s), 7):
                sc = _eval(bdu, bdv, float(su), float(sv))
                if sc > best[0]:
                    best = (sc, bdu, bdv, float(su), float(sv))
        _, bdu, bdv, bsu, bsv = best
        for du in np.linspace(max(-0.020, bdu - span_t), min(0.020, bdu + span_t), 9):
            for dv in np.linspace(max(-0.032, bdv - span_t), min(0.015, bdv + span_t), 9):
                sc = _eval(float(du), float(dv), bsu, bsv)
                if sc > best[0]:
                    best = (sc, float(du), float(dv), bsu, bsv)

    if best[0] < 0.25 or best[0] <= ncc_before + 0.005:
        ident["ncc_before"] = round(float(ncc_before), 4)
        ident["ncc_after"] = round(float(ncc_before), 4)
        return ident
    return {
        "tx_piv": round(float(tx_piv), 5),
        "tz_piv": round(float(tz_piv), 5),
        "du": round(float(best[1]), 5),
        "dv": round(float(best[2]), 5),
        "su": round(float(best[3]), 4),
        "sv": round(float(best[4]), 4),
        "ncc_before": round(float(ncc_before), 4),
        "ncc_after": round(float(best[0]), 4),
        "convergiu": True,
    }


def _restaurar_obj_mat_uv(obj, mats_ant: list, poly_idx: list[int], uv0_nome: str, mat_tmp=None, img_tmp=None) -> None:
    """Restaura materiais, indices e UV ativa de ``obj`` e remove temporarios nao usados."""
    obj.data.materials.clear()
    for m in mats_ant:
        obj.data.materials.append(m)
    for poly, idx_m in zip(obj.data.polygons, poly_idx):
        poly.material_index = idx_m
    if uv0_nome in obj.data.uv_layers:
        obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
        obj.data.uv_layers[uv0_nome].active_render = True
    if mat_tmp is not None and mat_tmp.name in bpy.data.materials and mat_tmp.users == 0:
        bpy.data.materials.remove(mat_tmp)
    if img_tmp is not None and img_tmp.name in bpy.data.images and img_tmp.users == 0:
        bpy.data.images.remove(img_tmp)


def _renderizar_cabeca_nativa_orto(
    cena, obj, img_bc, min_v, max_v, cx_head_tx: float, *, res: int = 256,
) -> tuple[Any, tuple[float, float, float, float]]:
    """Renderiza recorte ortografico frontal da cabeca de ``img_bc`` com restauracao completa da cena."""
    dx = max(float(max_v.x - min_v.x), 1e-6)
    dz = max(float(max_v.z - min_v.z), 1e-6)
    ortho_scale = 0.16 * dz
    tz_lo, tz_hi = 0.84, 1.00
    cx, cz = float(max_v.x) - float(cx_head_tx) * dx, float(min_v.z) + 0.5 * (tz_lo + tz_hi) * dz
    tx_span = ortho_scale / dx
    bounds = (float(cx_head_tx) - 0.5 * tx_span, float(cx_head_tx) + 0.5 * tx_span, tz_lo, tz_hi)

    mats_ant, poly_idx = list(obj.data.materials), [int(p.material_index) for p in obj.data.polygons]
    uv0_nome, est = str(obj.data.uv_layers[0].name), _cfg._capturar_estado_cena(cena)
    cam_ant, world_ant, engine_ant = cena.camera, cena.world, str(cena.render.engine)
    rx_ant, ry_ant, rp_ant = int(cena.render.resolution_x), int(cena.render.resolution_y), int(cena.render.resolution_percentage)
    film_ant, fp_ant = bool(cena.render.film_transparent), str(cena.render.filepath)
    smp_ant, den_ant = int(cena.cycles.samples), bool(cena.cycles.use_denoising)
    escondidos, obj_hide_ant = [(o, bool(o.hide_render)) for o in cena.objects if o is not obj], bool(obj.hide_render)
    mat_em = cam_data = cam_obj = img_tmp = tmp_png = None
    try:
        for o, _ in escondidos:
            o.hide_render = True
        obj.hide_render = False
        mat_em = bpy.data.materials.new("_f3d_head_ref_emit")
        mat_em.use_nodes = True
        nt = mat_em.node_tree
        nt.nodes.clear()
        out_n, uv_n = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeUVMap")
        uv_n.uv_map = uv0_nome
        tex_n, em_n = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeEmission")
        tex_n.image, em_n.inputs["Strength"].default_value = img_bc, 1.0
        nt.links.new(uv_n.outputs["UV"], tex_n.inputs["Vector"])
        nt.links.new(tex_n.outputs["Color"], em_n.inputs["Color"])
        nt.links.new(em_n.outputs["Emission"], out_n.inputs["Surface"])

        obj.data.materials.clear()
        obj.data.materials.append(mat_em)
        obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
        obj.data.uv_layers[uv0_nome].active_render = True

        cam_data = bpy.data.cameras.new("_f3d_head_ref_cam")
        cam_data.type, cam_data.sensor_fit, cam_data.ortho_scale = "ORTHO", "VERTICAL", ortho_scale
        cam_obj = bpy.data.objects.new("_f3d_head_ref_cam", cam_data)
        bpy.context.collection.objects.link(cam_obj)
        cam_obj.location = Vector((cx, float(max_v.y) + max(dx, dz) + 1.0, cz))
        cam_obj.rotation_euler = Vector((0.0, -1.0, 0.0)).to_track_quat("-Z", "Y").to_euler()

        if cena.render.engine != "CYCLES":
            _cfg._configurar_dispositivo_cycles(cena, preferir_gpu=True)
        _cfg._configurar_render_png_linear(cena)
        cena.render.image_settings.color_mode = "RGBA"
        cena.render.film_transparent, cena.world, cena.camera = True, None, cam_obj
        cena.cycles.samples, cena.cycles.use_denoising = 1, False
        cena.render.resolution_x, cena.render.resolution_y, cena.render.resolution_percentage = res, res, 100

        fd, tmp_png = tempfile.mkstemp(prefix="f3d_head_ref_", suffix=".png")
        os.close(fd)
        cena.render.filepath = tmp_png
        bpy.ops.render.render(write_still=True)

        img_tmp = bpy.data.images.load(tmp_png, check_existing=False)
        img_tmp.colorspace_settings.name = "sRGB"
        w_r, h_r = int(img_tmp.size[0]), int(img_tmp.size[1])
        buf = array("f", [0.0]) * (w_r * h_r * 4)
        img_tmp.pixels.foreach_get(buf)
        return np.frombuffer(buf, dtype=np.float32).reshape(h_r, w_r, 4).copy(), bounds
    finally:
        if tmp_png and os.path.isfile(tmp_png):
            os.remove(tmp_png)
        for o, h_val in escondidos:
            o.hide_render = h_val
        obj.hide_render = obj_hide_ant
        _restaurar_obj_mat_uv(obj, mats_ant, poly_idx, uv0_nome, mat_tmp=mat_em, img_tmp=img_tmp)
        for ob_rm, col_rm in ((cam_obj, bpy.data.objects), (cam_data, bpy.data.cameras)):
            if ob_rm is not None:
                col_rm.remove(ob_rm)
        cena.camera, cena.world, cena.render.engine = cam_ant, world_ant, engine_ant
        cena.render.resolution_x, cena.render.resolution_y, cena.render.resolution_percentage = rx_ant, ry_ant, rp_ant
        cena.render.film_transparent, cena.render.filepath = film_ant, fp_ant
        cena.cycles.samples, cena.cycles.use_denoising = smp_ant, den_ant
        _cfg._restaurar_estado_cena(cena, est)


def _projetar_uv_rosto_4dof_bmesh(
    obj, min_v, max_v, uv_bbox: tuple[float, float, float, float], nome_uv: str, reg: dict,
) -> None:
    u0, u1, v0, v1 = uv_bbox
    dx, dz = max(float(max_v.x - min_v.x), 1e-6), max(float(max_v.z - min_v.z), 1e-6)
    du_b, dv_b = max(u1 - u0, 1e-6), max(v1 - v0, 1e-6)
    tx_p, tz_p, du, dv, su, sv = float(reg["tx_piv"]), float(reg["tz_piv"]), float(reg["du"]), float(reg["dv"]), float(reg["su"]), float(reg["sv"])
    mw, bm = obj.matrix_world, bmesh.new()
    try:
        bm.from_mesh(obj.data)
        uv_l = bm.loops.layers.uv.get(nome_uv) or bm.loops.layers.uv.new(nome_uv)
        for face in bm.faces:
            for lp in face.loops:
                co = mw @ lp.vert.co
                tx, tz = (float(max_v.x) - float(co.x)) / dx, (float(co.z) - float(min_v.z)) / dz
                lp[uv_l].uv = (max(0.0, min(1.0, u0 + (tx_p + su * (tx - tx_p) + du) * du_b)),
                               max(0.0, min(1.0, v0 + (tz_p + sv * (tz - tz_p) + dv) * dv_b)))
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def _computar_mascara_rosto_np(geo, z_chin_3d: float, cx_head_tx: float, jaw_half_tx: float, eye_half_tx: float):
    tx, tz, ny = geo[:, :, 0], geo[:, :, 1], geo[:, :, 2]
    dx_c = np.abs(tx - cx_head_tx)
    half_w = jaw_half_tx + (eye_half_tx - jaw_half_tx) * np.clip((tz - z_chin_3d) / 0.048, 0.0, 1.0)
    m_z = _smoothstep(z_chin_3d + 0.001, z_chin_3d + 0.014, tz) * _smoothstep(0.972, 0.946, tz)
    m_x = 1.0 - _smoothstep(half_w * 0.56, half_w * 0.90, dx_c)
    w_core = (1.0 - _smoothstep(eye_half_tx * 0.25, eye_half_tx * 0.45, dx_c)) * (
        _smoothstep(z_chin_3d + 0.008, z_chin_3d + 0.014, tz) * (1.0 - _smoothstep(z_chin_3d + 0.050, z_chin_3d + 0.058, tz))
    )
    ny_lo, ny_hi = 0.42 - 0.24 * w_core, 0.72 - 0.24 * w_core
    ny_t = np.clip((ny - ny_lo) / np.maximum(ny_hi - ny_lo, 1e-4), 0.0, 1.0)
    return (m_z * m_x * (ny_t * ny_t * (3.0 - 2.0 * ny_t))).astype(np.float32)


def _assar_mascara_rosto_interior(
    cena, obj, min_v, max_v, px: int, z_chin_3d: float, cx_head_tx: float,
    y_front_guard: float, jaw_half_tx: float, eye_half_tx: float,
):
    uv0_nome, uv_geo = str(obj.data.uv_layers[0].name), "_UV_AB_FaceGeo_Tmp"
    dx, dz = max(float(max_v.x - min_v.x), 1e-6), max(float(max_v.z - min_v.z), 1e-6)
    mw, bm = obj.matrix_world, bmesh.new()
    try:
        bm.from_mesh(obj.data)
        uv_l = bm.loops.layers.uv.get(uv_geo) or bm.loops.layers.uv.new(uv_geo)
        for face in bm.faces:
            for lp in face.loops:
                co = mw @ lp.vert.co
                lp[uv_l].uv = (max(0.0, min(1.0, (float(max_v.x) - float(co.x)) / dx)),
                               max(0.0, min(1.0, (float(co.z) - float(min_v.z)) / dz)))
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    mats_ant, poly_idx = list(obj.data.materials), [int(p.material_index) for p in obj.data.polygons]
    obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
    obj.data.uv_layers[uv0_nome].active_render = True
    s2a_ant, clr_ant = bool(cena.render.bake.use_selected_to_active), bool(cena.render.bake.use_clear)
    smp_ant, mrg_ant, eng_ant = int(cena.cycles.samples), int(cena.render.bake.margin), str(cena.render.engine)
    act_ant = bpy.context.view_layer.objects.active
    mat_g = tex_g = img_g = None
    try:
        if cena.render.engine != "CYCLES":
            _cfg._configurar_dispositivo_cycles(cena, preferir_gpu=True)
        mat_g, tex_g = _maps._criar_material_alvo_bake("_f3d_face_geo_mat")
        nt = mat_g.node_tree
        if (bsdf := nt.nodes.get("Principled BSDF")) is not None:
            nt.nodes.remove(bsdf)
        out_n = nt.nodes.get("Material Output") or nt.nodes.new("ShaderNodeOutputMaterial")
        ug, sep = nt.nodes.new("ShaderNodeUVMap"), nt.nodes.new("ShaderNodeSeparateXYZ")
        ug.uv_map = uv_geo
        nt.links.new(ug.outputs["UV"], sep.inputs["Vector"])
        geo_n, dot_n = nt.nodes.new("ShaderNodeNewGeometry"), nt.nodes.new("ShaderNodeVectorMath")
        dot_n.operation, dot_n.inputs[1].default_value = "DOT_PRODUCT", (0.0, 1.0, 0.0)
        cl, sep_pos = nt.nodes.new("ShaderNodeClamp"), nt.nodes.new("ShaderNodeSeparateXYZ")
        mr_y, mul_ny = nt.nodes.new("ShaderNodeMapRange"), nt.nodes.new("ShaderNodeMath")
        mr_y.interpolation_type, mr_y.clamp = "SMOOTHSTEP", True
        s_h = dz / 1.74
        mr_y.inputs["From Min"].default_value = y_front_guard - 0.008 * s_h
        mr_y.inputs["From Max"].default_value = y_front_guard + 0.012 * s_h
        mul_ny.operation, mul_ny.use_clamp = "MULTIPLY", True
        comb, em = nt.nodes.new("ShaderNodeCombineColor"), nt.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = 1.0
        for a_s, b_d in (
            (geo_n.outputs["Normal"], dot_n.inputs[0]), (dot_n.outputs["Value"], cl.inputs["Value"]),
            (geo_n.outputs["Position"], sep_pos.inputs["Vector"]), (sep_pos.outputs["Y"], mr_y.inputs["Value"]),
            (cl.outputs["Result"], mul_ny.inputs[0]), (mr_y.outputs["Result"], mul_ny.inputs[1]),
            (sep.outputs["X"], comb.inputs[0]), (sep.outputs["Y"], comb.inputs[1]),
            (mul_ny.outputs["Value"], comb.inputs[2]), (comb.outputs["Color"], em.inputs["Color"]),
            (em.outputs["Emission"], out_n.inputs["Surface"]),
        ):
            nt.links.new(a_s, b_d)

        img_g = bpy.data.images.new("_f3d_face_geo_img", width=px, height=px, alpha=False, float_buffer=True)
        img_g.colorspace_settings.name = "Non-Color"
        tex_g.image, tex_g.select, nt.nodes.active = img_g, True, tex_g
        obj.data.materials.clear()
        obj.data.materials.append(mat_g)
        cena.render.bake.use_selected_to_active, cena.render.bake.use_clear = False, True
        cena.cycles.samples, cena.render.bake.margin = 1, max(6, min(16, int(px) // 128))
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        _cfg._executar_bake_seguro(cena, type="EMIT")
        buf = array("f", [0.0]) * (px * px * 4)
        img_g.pixels.foreach_get(buf)
        return _computar_mascara_rosto_np(np.frombuffer(buf, dtype=np.float32).reshape(px, px, 4), z_chin_3d, cx_head_tx, jaw_half_tx, eye_half_tx)
    finally:
        if tex_g is not None:
            tex_g.image = None
        if uv_geo in obj.data.uv_layers:
            obj.data.uv_layers.remove(obj.data.uv_layers[uv_geo])
        _restaurar_obj_mat_uv(obj, mats_ant, poly_idx, uv0_nome, mat_tmp=mat_g, img_tmp=img_g)
        cena.render.bake.use_selected_to_active, cena.render.bake.use_clear = s2a_ant, clr_ant
        cena.cycles.samples, cena.render.bake.margin, cena.render.engine = smp_ant, mrg_ant, eng_ant
        bpy.context.view_layer.objects.active = act_ant


def preparar_projecao_rosto_4dof(
    cena, obj, img_bc, img_vista, min_v, max_v, uv_bbox: tuple[float, float, float, float],
    uv_tmp_nome: str, px: int,
) -> tuple[Any, dict]:
    """Registra rosto 2D sobre nativo 3D em 4-DOF, projeta ``uv_tmp_nome`` e assa mascara facial."""
    if np is None or bpy is None or bmesh is None or img_bc is None or img_vista is None:
        return None, {"aplicado": False, "motivo": "dependencia_ausente"}
    sz = getattr(img_vista, "size", ())
    if len(sz) < 2 or int(sz[0]) < 8 or int(sz[1]) < 8:
        return None, {"aplicado": False, "motivo": "vista_vazia"}
    vw, vh = int(sz[0]), int(sz[1])
    v_buf = array("f", [0.0]) * (vw * vh * 4)
    img_vista.pixels.foreach_get(v_buf)
    src_rgba = np.frombuffer(v_buf, dtype=np.float32).reshape(vh, vw, 4)

    z_neck_3d, z_chin_3d, cx_head_tx, head_half_tx, y_fg, jaw_ht, eye_ht = _detectar_chin_neck_z_3d(obj, min_v, max_v)
    nat_head, (tx_lo, tx_hi, tz_lo, tz_hi) = _renderizar_cabeca_nativa_orto(cena, obj, img_bc, min_v, max_v, cx_head_tx, res=256)
    reg = registrar_rosto_4dof_ncc(nat_head, src_rgba, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi, tx_piv=cx_head_tx, tz_piv=0.915)
    _projetar_uv_rosto_4dof_bmesh(obj, min_v, max_v, uv_bbox, uv_tmp_nome, reg)
    mask_hw = _assar_mascara_rosto_interior(cena, obj, min_v, max_v, px, z_chin_3d, cx_head_tx, y_fg, jaw_ht, eye_ht)
    return mask_hw, {
        **reg, "aplicado": True, "z_neck_3d": z_neck_3d, "z_chin_3d": z_chin_3d,
        "cx_head_tx": cx_head_tx, "head_half_tx": head_half_tx, "y_front_guard": y_fg,
        "jaw_half_tx": jaw_ht, "eye_half_tx": eye_ht, "mask_pixels_gt05": int(np.count_nonzero(mask_hw >= 0.5)),
    }
