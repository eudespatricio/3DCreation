"""Projecao ortografica regional H2b em A-pose (frente +Y, costas -Y, closeups e micro-normal)."""

from __future__ import annotations

import importlib, math, os, sys, tempfile  # noqa: E401
from typing import Any

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback fora do Blender
    np = None  # type: ignore[assignment]
try:
    import bpy
    from mathutils import Vector
except ImportError:  # pragma: no cover - permite import puro numpy fora do Blender
    bpy = Vector = None  # type: ignore[assignment,misc]

if __package__:
    from . import bake_pbr_bleed_pele as _bleed_pele, bake_pbr_config as _cfg, bake_pbr_maps as _maps
    from . import bake_pbr_rosto_proj as _rpj, bake_pbr_semantico as _sem
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_bleed_pele as _bleed_pele, bake_pbr_config as _cfg, bake_pbr_maps as _maps  # noqa: E401
    import bake_pbr_rosto_proj as _rpj, bake_pbr_semantico as _sem  # noqa: E401

_VG_UA = frozenset({"UpperArm.L", "UpperArm.R", "LeftUpperArm", "RightUpperArm"})
_VG_LA = frozenset({"LowerArm.L", "LowerArm.R", "LeftLowerArm", "RightLowerArm"})
_VG_UL = frozenset({"UpperLeg.L", "UpperLeg.R", "LeftUpperLeg", "RightUpperLeg"})
_VG_LL = frozenset({"LowerLeg.L", "LowerLeg.R", "LeftLowerLeg", "RightLowerLeg"})
_VG_LEGS = _VG_UL | _VG_LL | frozenset({"Foot.L", "Foot.R", "LeftFoot", "RightFoot"})


def erodir_alpha_px(alpha_2d, px: int) -> np.ndarray:
    """Erosao morfologica 2D de ``alpha_2d`` por ``px`` pixels usando minimo separavel."""
    arr, r = np.asarray(alpha_2d, dtype=np.float32), int(px)
    if r <= 0 or arr.ndim != 2 or arr.size == 0:
        return arr.copy()
    k = 2 * r + 1
    mx = np.lib.stride_tricks.sliding_window_view(np.pad(arr, ((0, 0), (r, r)), mode="constant"), k, axis=1).min(axis=-1)
    return np.asarray(np.lib.stride_tricks.sliding_window_view(np.pad(mx, ((r, r), (0, 0)), mode="constant"), k, axis=0).min(axis=-1), dtype=np.float32)


def registrar_camada_4dof(
    nat_rgba, src_rgba, src_bbox, region_x: tuple[float, float] = (0.0, 1.0), region_z: tuple[float, float] = (0.0, 1.0), *,
    grid_n: int = 96, min_score: float = 0.50, max_aspect_err: float = 0.12,
) -> dict:
    """Alinha ``src_rgba`` sobre ``nat_rgba`` em 4-DOF (du, dv, su, sv) com portao de score e aspecto."""
    nat, src = np.asarray(nat_rgba, dtype=np.float32), np.asarray(src_rgba, dtype=np.float32)
    u0, u1, v0, v1 = (float(x) for x in src_bbox)
    du_b, dv_b = max(u1 - u0, 1e-4), max(v1 - v0, 1e-4)
    rx0, rx1, rz0, rz1 = float(region_x[0]), float(region_x[1]), float(region_z[0]), float(region_z[1])
    uu, vv = np.meshgrid(np.linspace(rx0, rx1, int(grid_n), dtype=np.float32), np.linspace(rz0, rz1, int(grid_n), dtype=np.float32))
    ns = _rpj._bilinear_sample_rgba(nat, uu, vv)
    na = (ns[:, :, 3] > 0.5).astype(np.float32)
    nl = 0.299 * ns[:, :, 0] + 0.587 * ns[:, :, 1] + 0.114 * ns[:, :, 2]
    ng = _rpj._grad_mag_2d(nl)
    sl = 0.299 * src[:, :, 0] + 0.587 * src[:, :, 1] + 0.114 * src[:, :, 2]
    spack = np.stack([sl, _rpj._grad_mag_2d(_rpj._box_blur_2d(sl, radius=2, passes=1)), src[:, :, 3]], axis=-1)
    un, vn = (uu - rx0) / max(rx1 - rx0, 1e-4), (vv - rz0) / max(rz1 - rz0, 1e-4)

    def _eval(du: float, dv: float, su: float, sv: float) -> tuple[float, float]:
        us, vs = u0 + (0.5 + su * (un - 0.5) + du) * du_b, v0 + (0.5 + sv * (vn - 0.5) + dv) * dv_b
        sp = _rpj._bilinear_sample_rgba(spack, us, vs)
        sa = sp[:, :, 2] * ((us >= 0.0) & (us <= 1.0) & (vs >= 0.0) & (vs <= 1.0)).astype(np.float32)
        iou = float(np.sum((na > 0.5) & (sa > 0.5))) / max(float(np.sum((na > 0.5) | (sa > 0.5))), 1.0)
        w = na * (sa > 0.4).astype(np.float32)
        return 0.45 * iou + 0.35 * _rpj._ncc_weighted(nl, sp[:, :, 0], w) + 0.20 * _rpj._ncc_weighted(ng, sp[:, :, 1], w), iou

    best, (best_s, best_iou) = (0.0, 0.0, 1.0, 1.0), _eval(0.0, 0.0, 1.0, 1.0)
    for du in (-0.06, -0.03, 0.0, 0.03, 0.06):
        for dv in (-0.06, -0.03, 0.0, 0.03, 0.06):
            for s in (0.90, 0.96, 1.0, 1.05, 1.12):
                if (res_e := _eval(du, dv, s, s))[0] > best_s:
                    best_s, best_iou, best = res_e[0], res_e[1], (du, dv, s, s)
    for st_t, st_s in ((0.015, 0.025), (0.006, 0.012), (0.002, 0.005)):
        improved = True
        while improved:
            improved, b0 = False, list(best)
            for idx, d in ((0, st_t), (0, -st_t), (1, st_t), (1, -st_t), (2, st_s), (2, -st_s), (3, st_s), (3, -st_s)):
                c = [*b0]
                c[idx] += d
                if 0.72 <= c[2] <= 1.35 and 0.72 <= c[3] <= 1.35 and (res_e := _eval(*c))[0] > best_s + 1e-4:
                    best_s, best_iou, best, improved = res_e[0], res_e[1], tuple(c), True
    aerr = abs((best[2] / max(best[3], 1e-6)) - 1.0)
    ok = (best_s >= float(min_score)) and (aerr <= float(max_aspect_err))
    return {
        "du": round(best[0], 5), "dv": round(best[1], 5), "su": round(best[2], 5), "sv": round(best[3], 5),
        "score": round(best_s, 4), "iou": round(best_iou, 4), "aspect_err": round(aerr, 5), "aceito": bool(ok),
        "motivo": "ok" if ok else ("aspect_err_alto" if aerr > float(max_aspect_err) else "score_baixo"),
        "src_bbox": [round(x, 5) for x in (u0, u1, v0, v1)], "region_x": [round(rx0, 5), round(rx1, 5)], "region_z": [round(rz0, 5), round(rz1, 5)],
    }


def mascara_torso_por_ossos(w_torso, w_arms, w_legs, w_hands) -> np.ndarray:
    """Mascara de torso guiada por ossos: estritamente 0 onde bracos+pernas+maos >= 0.30."""
    w_out = np.asarray(w_arms, dtype=np.float32) + np.asarray(w_legs, dtype=np.float32) + np.asarray(w_hands, dtype=np.float32)
    mask = _rpj._smoothstep(0.35, 0.70, np.asarray(w_torso, dtype=np.float32)) * (1.0 - _rpj._smoothstep(0.10, 0.30, w_out))
    return np.where(w_out >= 0.30, 0.0, mask).astype(np.float32)


def aplicar_micro_normal_scharr_whiteout(
    base_nrm_01, bc_srgb, valid_mask, proj_weight, *,
    m_face, m_torso, m_limbs, w_joints, near_closeup_edge=None,
    face_str: float = 0.14, torso_str: float = 0.35, limbs_str: float = 0.18, joint_str: float = 0.06, min_proj_weight: float = 0.40,
) -> np.ndarray:
    """Sintetiza micro-relevo Scharr passa-alta em UV e mistura via Whiteout com normal OpenGL +Y."""
    base, bc, pw = np.asarray(base_nrm_01, dtype=np.float32), np.asarray(bc_srgb, dtype=np.float32), np.asarray(proj_weight, dtype=np.float32)
    mf, mt, ml, wj = (np.clip(np.asarray(x, dtype=np.float32), 0.0, 1.0) for x in (m_face, m_torso, m_limbs, w_joints))
    lum = 0.299 * bc[:, :, 0] + 0.587 * bc[:, :, 1] + 0.114 * bc[:, :, 2]
    p = np.pad(lum - _rpj._box_blur_2d(lum, radius=6, passes=2), 1, mode="edge")
    gx = (3.0 * p[:-2, 2:] + 10.0 * p[1:-1, 2:] + 3.0 * p[2:, 2:] - 3.0 * p[:-2, :-2] - 10.0 * p[1:-1, :-2] - 3.0 * p[2:, :-2]) / 32.0
    gy = (3.0 * p[2:, :-2] + 10.0 * p[2:, 1:-1] + 3.0 * p[2:, 2:] - 3.0 * p[:-2, :-2] - 10.0 * p[:-2, 1:-1] - 3.0 * p[:-2, 2:]) / 32.0
    eroded = (erodir_alpha_px(np.asarray(valid_mask, dtype=np.float32), 3) > 0.98).astype(np.float32)
    w_reg = mf + mt + ml
    s_reg = np.where(w_reg > 1e-4, (mf * face_str + mt * torso_str + ml * limbs_str) / np.maximum(w_reg, 1e-4), float(limbs_str))
    edge_g = (1.0 - np.clip(np.asarray(near_closeup_edge, dtype=np.float32), 0.0, 1.0)) if near_closeup_edge is not None else 1.0
    ds = 8.0 * (s_reg * (1.0 - wj) + float(joint_str) * wj) * np.where(pw >= float(min_proj_weight), pw, 0.0).astype(np.float32) * eroded * edge_g
    n2x, n2y, n2z = -gx * ds, -gy * ds, np.ones_like(gx, dtype=np.float32)
    n2l = np.sqrt(n2x * n2x + n2y * n2y + n2z * n2z)
    rx, ry, rz = base[:, :, 0] * 2.0 - 1.0 + n2x / n2l, base[:, :, 1] * 2.0 - 1.0 + n2y / n2l, np.maximum(base[:, :, 2] * 2.0 - 1.0, 0.05) * (n2z / n2l)
    rl = np.sqrt(np.maximum(rx * rx + ry * ry + rz * rz, 1e-8))
    return np.clip(np.stack([rx / rl * 0.5 + 0.5, ry / rl * 0.5 + 0.5, rz / rl * 0.5 + 0.5], axis=-1), 0.0, 1.0).astype(np.float32)


def _ler_img_np(path: str, cs: str) -> np.ndarray:
    im = bpy.data.images.load(path, check_existing=False)
    try:
        im.colorspace_settings.name = cs
        return _sem._img_para_np(im)
    finally:
        if im.name in bpy.data.images and im.users == 0:
            bpy.data.images.remove(im)


def _amostrar_reg(src: np.ndarray, reg: dict, um: np.ndarray, vm: np.ndarray) -> np.ndarray:
    u0, u1, v0, v1, (rx0, rx1), (rz0, rz1) = *reg["src_bbox"], reg["region_x"], reg["region_z"]
    us = u0 + (0.5 + reg["su"] * ((um - rx0) / max(rx1 - rx0, 1e-5) - 0.5) + reg["du"]) * (u1 - u0)
    vs = v0 + (0.5 + reg["sv"] * ((vm - rz0) / max(rz1 - rz0, 1e-5) - 0.5) + reg["dv"]) * (v1 - v0)
    s = _rpj._bilinear_sample_rgba(src, us, vs)
    s[:, :, 3] *= ((us >= 0.0) & (us <= 1.0) & (vs >= 0.0) & (vs <= 1.0)).astype(np.float32)
    return s


def _misturar(proj_rgb: np.ndarray, proj_w: np.ndarray, rgb: np.ndarray, w: np.ndarray, base: np.ndarray, valid: np.ndarray, s: float = 0.30):
    m = valid & (w > 0.15) & (w < 0.78)
    if int(np.count_nonzero(m)) >= 200:
        g = np.clip(base[m].mean(axis=0) / np.maximum(rgb[m].mean(axis=0), 0.05), 0.85, 1.18)
        rgb = np.clip(rgb * (1.0 + s * (g - 1.0))[None, None, :], 0.0, 1.0)
    return proj_rgb * (1.0 - w[..., None]) + rgb * w[..., None], np.maximum(proj_w, w)


def _carregar_concept_rgba(path: str, bg_thresh: float = 0.095) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    arr = _ler_img_np(path, "sRGB")
    rgb, (h, w) = arr[:, :, :3], arr.shape[:2]
    if float(arr[:, :, 3].min()) < 0.5:
        alpha = arr[:, :, 3]
    else:
        bw = max(4, min(24, w // 12))
        dist = np.linalg.norm(rgb - np.median(np.concatenate([rgb[:, 2:bw, :], rgb[:, w - bw : w - 2, :]], axis=1), axis=1, keepdims=True), axis=2)
        fg = (dist > bg_thresh) | (((rgb.max(axis=2) - rgb.min(axis=2)) > 0.08) & (dist > bg_thresh * 0.55))
        fg[:4, :], fg[-4:, :], fg[:, :4], fg[:, -4:] = False, False, False, False
        alpha = _rpj._box_blur_2d(fg.astype(np.float32), radius=1, passes=1)
    ys, xs = np.where((alpha > 0.45).sum(axis=1) >= 4)[0], np.where((alpha > 0.45).sum(axis=0) >= 4)[0]
    bb = (0.0, 1.0, 0.0, 1.0) if (len(xs) < 16 or len(ys) < 16) else (float(xs[0]) / (w - 1), float(xs[-1]) / (w - 1), float(ys[0]) / (h - 1), float(ys[-1]) / (h - 1))
    return np.concatenate([rgb, alpha[..., None]], axis=-1), bb


def _assar_canais_uv(cena, obj, mn: np.ndarray, mx: np.ndarray, res: int):
    dims, uv0 = np.maximum(mx - mn, 1e-6), str(obj.data.uv_layers[0].name)
    mw, nmat, vg_idx = obj.matrix_world, obj.matrix_world.to_3x3(), {vg.index: vg.name for vg in getattr(obj, "vertex_groups", ())}

    def _bake_pts(nm: str, fn_col, m_px: int = 8) -> np.ndarray:
        if nm in obj.data.color_attributes:
            obj.data.color_attributes.remove(obj.data.color_attributes[nm])
        at = obj.data.color_attributes.new(name=nm, type="FLOAT_COLOR", domain="POINT")
        for v in obj.data.vertices:
            at.data[v.index].color = fn_col(v)
        arr = _sem._assar_emit_attr(cena, obj, res, uv0, nm, m_px)
        obj.data.color_attributes.remove(obj.data.color_attributes[nm])
        return arr

    mn0, mn1, mn2, inv_d = float(mn[0]), float(mn[1]), float(mn[2]), (1.0 / float(dims[0]), 1.0 / float(dims[1]), 1.0 / float(dims[2]))
    pos_n = _bake_pts("_f3d_pos", lambda v: (((w := mw @ v.co).x - mn0) * inv_d[0], (w.y - mn1) * inv_d[1], (w.z - mn2) * inv_d[2], 1.0), 10)
    nrm_w = _bake_pts("_f3d_nrm", lambda v: (*(((nmat @ v.normal).normalized() * 0.5) + Vector((0.5, 0.5, 0.5))), 1.0), 10) * 2.0 - 1.0
    valid = _sem._assar_emit_attr(cena, obj, res, uv0, None, 0)[:, :, 0] > 0.5
    masks: dict[str, np.ndarray] = {}
    if vg_idx:
        for nm, g_sets, ks in (("_f3d_wa", (_sem._VG_HEAD, _sem._VG_TORSO, _sem._VG_ARMS), ("w_head", "w_torso", "w_arms")), ("_f3d_wb", (_VG_LEGS, _sem._VG_HANDS, None), ("w_legs", "w_hands", "w_joints"))):
            def _vcol(v, gs=g_sets):
                ws = [sum(float(g.weight) for g in v.groups if gs[i] is not None and vg_idx.get(g.group, "") in gs[i]) for i in range(3)]
                if gs[2] is None:
                    sw = lambda s: sum(float(g.weight) for g in v.groups if vg_idx.get(g.group, "") in s)  # noqa: E731
                    ws[2] = min(1.0, min(1.0, 2.0 * min(sw(_VG_UA), sw(_VG_LA))) + min(1.0, 2.0 * min(sw(_VG_UL), sw(_VG_LL))))
                return (min(1.0, ws[0]), min(1.0, ws[1]), min(1.0, ws[2]), 1.0)
            aw = _bake_pts(nm, _vcol, 6)
            masks.update({ks[0]: aw[:, :, 0], ks[1]: aw[:, :, 1], ks[2]: aw[:, :, 2]})
    else:
        xn, zn = pos_n[:, :, 0], pos_n[:, :, 2]
        wh = _rpj._smoothstep(0.80, 0.84, zn) * (1.0 - _rpj._smoothstep(0.18, 0.25, np.abs(xn - 0.5)))
        whd = _rpj._smoothstep(0.40, 0.45, zn) * (1.0 - _rpj._smoothstep(0.54, 0.59, zn)) * _rpj._smoothstep(0.30, 0.35, np.abs(xn - 0.5))
        wa = _rpj._smoothstep(0.42, 0.48, zn) * (1.0 - _rpj._smoothstep(0.80, 0.85, zn)) * _rpj._smoothstep(0.18, 0.24, np.abs(xn - 0.5))
        wl = 1.0 - _rpj._smoothstep(0.44, 0.52, zn)
        masks = {"w_head": wh, "w_hands": whd, "w_arms": wa, "w_legs": wl, "w_torso": np.clip(1.0 - wh - wa - wl - whd, 0.0, 1.0), "w_joints": np.zeros_like(zn, dtype=np.float32)}
    return pos_n, nrm_w, valid, masks


def _render_orto_canonico(cena, obj, mn: np.ndarray, mx: np.ndarray, img_bc, side: str, tmpd: str, res: int = 512):
    dims, cx, cz = np.maximum(mx - mn, 1e-5), 0.5 * float(mn[0] + mx[0]), 0.5 * float(mn[2] + mx[2])
    cena.render.resolution_x, cena.render.resolution_y, cena.render.resolution_percentage = max(192, int(round(res * dims[0] / dims[2]))), int(res), 100
    cena.render.film_transparent, cena.cycles.device, cena.cycles.samples, cena.cycles.use_denoising = True, "CPU", 1, False
    cena.view_settings.view_transform, cena.view_settings.look, cena.view_settings.exposure = "Standard", "None", 0.0
    cdata = bpy.data.cameras.new("_f3d_orto_cam")
    cdata.type, cdata.sensor_fit, cdata.ortho_scale = "ORTHO", "VERTICAL", float(dims[2])
    cobj = bpy.data.objects.new("_f3d_orto_cam", cdata)
    cena.collection.objects.link(cobj)
    cena.camera = cobj
    cobj.location = Vector((cx, float(mx[1] + 2.0 * dims[2]) if side == "front" else float(mn[1] - 2.0 * dims[2]), cz))
    cobj.rotation_euler = Vector((0.0, -1.0 if side == "front" else 1.0, 0.0)).to_track_quat("-Z", "Y").to_euler()
    m_rgb, nt, e1 = _sem._novo_mat_emit("_f3d_o_rgb")
    (tx := nt.nodes.new("ShaderNodeTexImage")).image = img_bc
    nt.links.new(tx.outputs["Color"], e1.inputs["Color"])
    m_dep, nt2, e2 = _sem._novo_mat_emit("_f3d_o_dep")
    geo, sep, mr = nt2.nodes.new("ShaderNodeNewGeometry"), nt2.nodes.new("ShaderNodeSeparateXYZ"), nt2.nodes.new("ShaderNodeMapRange")
    mr.clamp, mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = True, float(mn[1]), float(mx[1])
    for s_o, d_i in ((geo.outputs["Position"], sep.inputs["Vector"]), (sep.outputs["Y"], mr.inputs["Value"]), (mr.outputs["Result"], e2.inputs["Color"])):
        nt2.links.new(s_o, d_i)
    hidden = [(o, o.hide_render) for o in bpy.data.objects if o.type == "MESH" and o is not obj]
    for o, _ in hidden:
        o.hide_render = True
    try:
        out = []
        for mat_c, fmt, col_k, cs, ext in ((m_rgb, "PNG", ("color_mode", "RGBA"), "sRGB", "png"), (m_dep, "OPEN_EXR", ("color_depth", "32"), "Non-Color", "exr")):
            obj.data.materials.clear()
            obj.data.materials.append(mat_c)
            cena.render.image_settings.file_format, cena.render.filepath = fmt, (p_out := os.path.join(tmpd, f"o_{side}.{ext}"))
            setattr(cena.render.image_settings, col_k[0], col_k[1])
            bpy.ops.render.render(write_still=True)
            out.append(_ler_img_np(p_out, cs))
        return out[0], out[1][:, :, 0], out[1][:, :, 3]
    finally:
        for o, prev in hidden:
            if o.name in bpy.data.objects:
                o.hide_render = prev
        for col, item in ((bpy.data.objects, cobj), (bpy.data.cameras, cdata), (bpy.data.materials, m_rgb), (bpy.data.materials, m_dep)):
            col.remove(item, do_unlink=True) if col is bpy.data.objects else col.remove(item)


def _avaliar_guarda_membros(nat_f: np.ndarray, cf_rgba: np.ndarray, reg_f: dict, u_f: np.ndarray, zn: np.ndarray, rig_obj=None) -> tuple[np.ndarray, dict]:
    atten, info = np.ones_like(u_f, dtype=np.float32), {}
    bones = getattr(getattr(rig_obj, "data", None), "bones", None) if rig_obj is not None else None

    def _ang(mask: np.ndarray) -> float | None:
        ys, xs = np.where(mask)
        if len(xs) < 12:
            return None
        ev, ec = np.linalg.eigh(np.cov(np.stack([xs - xs.mean(), ys - ys.mean()], axis=-1), rowvar=False))
        return float(math.degrees(math.atan2(ec[1, int(np.argmax(ev))], ec[0, int(np.argmax(ev))])))

    for nome, (rx, rz, b_up, b_lo) in (
        ("RightArm", ((0.00, 0.32), (0.42, 0.80), ("RightUpperArm", "UpperArm.R"), ("RightLowerArm", "LowerArm.R"))),
        ("LeftArm", ((0.68, 1.00), (0.42, 0.80), ("LeftUpperArm", "UpperArm.L"), ("LeftLowerArm", "LowerArm.L"))),
        ("RightLeg", ((0.20, 0.50), (0.02, 0.46), ("RightUpperLeg", "UpperLeg.R"), ("RightLowerLeg", "LowerLeg.R"))),
        ("LeftLeg", ((0.50, 0.80), (0.02, 0.46), ("LeftUpperLeg", "UpperLeg.L"), ("LeftLowerLeg", "LowerLeg.L"))),
    ):
        uu, vv = np.meshgrid(np.linspace(rx[0], rx[1], 48, dtype=np.float32), np.linspace(rz[0], rz[1], 48, dtype=np.float32))
        na, sa = _rpj._bilinear_sample_rgba(nat_f, uu, vv)[:, :, 3] > 0.5, _amostrar_reg(cf_rgba, reg_f, uu, vv)[:, :, 3] > 0.5
        iou = float(np.sum(na & sa)) / max(float(np.sum(na | sa)), 1.0)
        ang_n, ang_s = _ang(na), _ang(sa)
        if bones is not None:
            bu, bl = next((bones[n] for n in b_up if n in bones), None), next((bones[n] for n in b_lo if n in bones), None)
            if bu is not None and bl is not None:
                ang_n = float(math.degrees(math.atan2((bl.tail_local - bu.head_local).z, -(bl.tail_local - bu.head_local).x)))
        ang_d = abs(((ang_n - ang_s + 90.0) % 180.0) - 90.0) if (ang_n is not None and ang_s is not None) else 0.0
        loc_ok = False
        if ang_d > 5.0 and iou < 0.78:
            u0, u1, v0, v1, su, sv, du, dv = *reg_f["src_bbox"], reg_f["su"], reg_f["sv"], reg_f["du"], reg_f["dv"]
            _m = lambda a, b, s, d, r: max(0.0, min(1.0, a + (0.5 + s * (r - 0.5) + d) * (b - a)))  # noqa: E731
            sub_bb = (_m(u0, u1, su, du, rx[0]), _m(u0, u1, su, du, rx[1]), _m(v0, v1, sv, dv, rz[0]), _m(v0, v1, sv, dv, rz[1]))
            if sub_bb[1] - sub_bb[0] > 0.02 and sub_bb[3] - sub_bb[2] > 0.02:
                rl = registrar_camada_4dof(nat_f, cf_rgba, sub_bb, region_x=rx, region_z=rz, grid_n=48, min_score=0.50)
                if rl["aceito"] and float(rl["iou"]) >= 0.78:
                    iou, loc_ok = float(rl["iou"]), True
        fator = float(_rpj._smoothstep(0.45, 0.72, iou)) if (not loc_ok and iou < 0.72) else 1.0
        if fator < 1.0:
            atten = np.where((u_f >= rx[0]) & (u_f <= rx[1]) & (zn >= rz[0]) & (zn <= rz[1]), np.minimum(atten, fator), atten)
        info[nome] = {"iou_local": round(iou, 4), "angle_delta_deg": round(ang_d, 2), "local_align_aceito": loc_ok, "fator_peso": round(fator, 4)}
    return atten, info


def aplicar_projecao_regioes_apose(
    cena, obj, img_bc, path_bc: str, img_nm, path_nm: str, px: int, px_sub: int, nome_base: str, *,
    front_path: str | None = None, back_path: str | None = None, closeups: dict[str, str] | None = None,
    rig_obj=None, multiview_back_nativo: bool = False, img_hints_valid=None,
) -> tuple[Any, Any, dict, dict]:
    """Projeta vistas front/back e closeups em espaco canonico (+Y frente) com micro-normal Whiteout."""
    _ = px_sub, img_hints_valid
    skip: dict[str, Any] = {"aplicado": False, "motivo": "precondicao_ausente", "camadas": {}, "membros": {}}
    if bpy is None or obj is None or img_bc is None or not getattr(obj.data, "uv_layers", None):
        return img_bc, img_nm, skip, {}
    cu_d = closeups if isinstance(closeups, dict) else {}
    tf, tb = bool(front_path and os.path.isfile(front_path)), bool(back_path and os.path.isfile(back_path))
    if not (tf or tb or any(bool(v and os.path.isfile(v)) for v in cu_d.values())):
        return img_bc, img_nm, {**skip, "motivo": "sem_imagens"}, {}

    mw = obj.matrix_world
    pts = np.array([(mw @ v.co)[:] for v in obj.data.vertices], dtype=np.float64)
    mn, mx = pts.min(axis=0), pts.max(axis=0)
    estado, cam_ant = _cfg._capturar_estado_cena(cena), cena.camera
    mats_ant, poly_idx = list(obj.data.materials), [int(p.material_index) for p in obj.data.polygons]
    bc_lin = _bleed_pele._imagem_bc_pixels_lineares(img_bc)
    try:
        braw = _sem._img_para_np(img_bc)[:, :, :3]
        base_bc = _bleed_pele._linear_para_srgb_np(braw) if bc_lin else np.clip(braw, 0.0, 1.0)
        if base_bc.shape[:2] != (px, px):
            base_bc = base_bc[np.ix_(np.linspace(0, base_bc.shape[0] - 1, px).astype(np.int32), np.linspace(0, base_bc.shape[1] - 1, px).astype(np.int32))]
        pos_n, nrm_w, valid, b_masks = _assar_canais_uv(cena, obj, mn, mx, px)
        yn, zn, ny, u_f, u_b = pos_n[:, :, 1], pos_n[:, :, 2], nrm_w[:, :, 1], 1.0 - pos_n[:, :, 0], pos_n[:, :, 0]
        proj_rgb, proj_w, near_cu, camadas, membros = base_bc.copy(), np.zeros((px, px), dtype=np.float32), np.zeros((px, px), dtype=np.float32), {}, {}
        with tempfile.TemporaryDirectory(prefix=f"f3d_proj_{nome_base}_") as tmpd:
            nat_f, dfy, dfa = _render_orto_canonico(cena, obj, mn, mx, img_bc, "front", tmpd)
            vis_f = ((yn >= _rpj._bilinear_sample_rgba(dfy[..., None], u_f, zn)[:, :, 0] - 0.085) & (_rpj._bilinear_sample_rgba(dfa[..., None], u_f, zn)[:, :, 0] > 0.5)).astype(np.float32)
            cf_vis, nat_b, cb_vis = _rpj._smoothstep(0.28, 0.72, +ny) * vis_f, None, np.zeros_like(vis_f)
            if tb or (cu_d.get("torso_costas") and os.path.isfile(str(cu_d["torso_costas"]))):
                nat_b, dby, dba = _render_orto_canonico(cena, obj, mn, mx, img_bc, "back", tmpd)
                cb_vis = _rpj._smoothstep(0.28, 0.72, -ny) * ((yn <= _rpj._bilinear_sample_rgba(dby[..., None], u_b, zn)[:, :, 0] + 0.085) & (_rpj._bilinear_sample_rgba(dba[..., None], u_b, zn)[:, :, 0] > 0.5)).astype(np.float32)
            if tf and front_path:
                cf, cfb = _carregar_concept_rgba(front_path)
                camadas["front"] = rf = registrar_camada_4dof(nat_f, cf, cfb)
                if rf["aceito"]:
                    att, membros = _avaliar_guarda_membros(nat_f, cf, rf, u_f, zn, rig_obj=rig_obj)
                    sf = _amostrar_reg(cf, rf, u_f, zn)
                    proj_rgb, proj_w = _misturar(proj_rgb, proj_w, sf[:, :, :3], cf_vis * sf[:, :, 3] * att * 0.90, base_bc, valid, 0.35)
            if tb and back_path and nat_b is not None:
                cb, cbb = _carregar_concept_rgba(back_path)
                camadas["back"] = rb = registrar_camada_4dof(nat_b, cb, cbb)
                if rb["aceito"]:
                    sb = _amostrar_reg(cb, rb, u_b, zn)
                    proj_rgb, proj_w = _misturar(proj_rgb, proj_w, sb[:, :, :3], cb_vis * sb[:, :, 3] * (0.65 if multiview_back_nativo else 0.90), proj_rgb, valid, 0.35)
            vg_n, dx_m, dz_m = {vg.index: vg.name for vg in getattr(obj, "vertex_groups", ())}, max(float(mx[0] - mn[0]), 1e-6), max(float(mx[2] - mn[2]), 1e-6)
            mesh_asp = max(dx_m / dz_m, 1e-6)

            def _reg_vg(vset: frozenset[str], fbz: tuple[float, float], pz_lo: float, pz_hi: float, zmin: float, w_min: float = 0.5):
                pts_v = [(1.0 - (float((w := mw @ v.co).x) - float(mn[0])) / dx_m, (float(w.z) - float(mn[2])) / dz_m) for v in obj.data.vertices if sum(float(g.weight) for g in v.groups if vg_n.get(g.group, "") in vset) > w_min]
                if len(pts_v) < 8:
                    return 0.5, fbz, fbz[0]
                us, zs = [p[0] for p in pts_v], [p[1] for p in pts_v]
                return 0.5 * (min(us) + max(us)), (max(zmin, min(zs) - pz_lo), min(1.0, max(zs) + pz_hi)), min(zs)

            def _rx_iso(arr_c: np.ndarray, cbb: tuple, uc_mid: float, rz: tuple[float, float]) -> tuple[float, float]:
                sp = max(0.08, min(1.0, (((cbb[1] - cbb[0]) * float(arr_c.shape[1])) / max((cbb[3] - cbb[2]) * float(arr_c.shape[0]), 1e-6)) * (rz[1] - rz[0]) / mesh_asp))
                lo = max(0.0, min(1.0 - sp, uc_mid - 0.5 * sp))
                return (lo, min(1.0, lo + sp))

            t_uc, t_rz, _ = _reg_vg(frozenset({"UpperTorso", "Chest", "UpperChest", "Spine1", "Spine2"}), (0.435, 0.858), 0.09, 0.02, 0.42)
            m_torso_b = mascara_torso_por_ossos(b_masks["w_torso"], b_masks["w_arms"], b_masks["w_legs"], b_masks["w_hands"])
            for ck, nref, uc, vw, uc_c in (("torso_frente", nat_f, u_f, cf_vis, t_uc), ("torso_costas", nat_b, u_b, cb_vis, 1.0 - t_uc)):
                cp = cu_d.get(ck)
                if cp and os.path.isfile(cp) and nref is not None:
                    ca, cbb = _carregar_concept_rgba(cp)
                    ra = ca[:, :, 3].copy()
                    camadas[ck] = rt = registrar_camada_4dof(nref, ca, cbb, region_x=_rx_iso(ca, cbb, uc_c, t_rz), region_z=t_rz)
                    if rt["aceito"]:
                        ca[:, :, 3] = erodir_alpha_px(ra, 10)
                        st = _amostrar_reg(ca, rt, uc, zn)
                        rs = _amostrar_reg(np.dstack([ca[:, :, :3], ra]), rt, uc, zn)[:, :, 3]
                        e14 = _amostrar_reg(np.dstack([ca[:, :, :3], erodir_alpha_px(ra, 14)]), rt, uc, zn)[:, :, 3]
                        near_cu = np.maximum(near_cu, ((rs > 0.05) & (e14 < 0.95)).astype(np.float32) * vw)
                        proj_rgb, proj_w = _misturar(proj_rgb, proj_w, st[:, :, :3], vw * m_torso_b * st[:, :, 3], proj_rgb, valid, 0.25)
            if (rp := cu_d.get("rosto")) and os.path.isfile(rp):
                hr, hbb = _carregar_concept_rgba(rp)
                h_uc, h_rz, hz_min = _reg_vg(frozenset({"Head"}), (0.77, 1.0), 0.03, 0.0, 0.765, w_min=0.70)
                camadas["rosto"] = rh = registrar_camada_4dof(nat_f, hr, hbb, region_x=_rx_iso(hr, hbb, h_uc, (h_rz[0], 1.0)), region_z=(h_rz[0], 1.0))
                if rh["aceito"]:
                    sh = _amostrar_reg(hr, rh, u_f, zn)
                    proj_rgb, proj_w = _misturar(proj_rgb, proj_w, sh[:, :, :3], _rpj._smoothstep(0.30, 0.72, +ny) * vis_f * _rpj._smoothstep(hz_min + 0.01, hz_min + 0.035, zn) * b_masks["w_head"] * sh[:, :, 3], proj_rgb, valid, 0.25)
        ok = any(bool(v.get("aceito")) for v in camadas.values())
        if ok:
            bo = _rpj._srgb_to_lin(proj_rgb) if bc_lin else proj_rgb
            img_bc.pixels.foreach_set(np.concatenate([np.clip(bo, 0.0, 1.0), np.ones((px, px, 1), dtype=np.float32)], axis=-1).astype(np.float32, copy=False).ravel())
            _cfg._configurar_render_png_linear(cena)
            img_bc = _maps._salvar_e_recarregar_png(img_bc, path_bc, "sRGB", cena)
            if img_nm is not None and path_nm:
                base_nm = _sem._img_para_np(img_nm)[:, :, :3]
                nh, nw = base_nm.shape[:2]
                idx = np.ix_(np.linspace(0, px - 1, nh).astype(np.int32), np.linspace(0, px - 1, nw).astype(np.int32))
                nm_new = aplicar_micro_normal_scharr_whiteout(base_nm, proj_rgb[idx], valid[idx], proj_w[idx], m_face=(b_masks["w_head"] * cf_vis)[idx], m_torso=m_torso_b[idx], m_limbs=np.clip(b_masks["w_arms"] + b_masks["w_legs"] + b_masks["w_hands"], 0.0, 1.0)[idx], w_joints=b_masks["w_joints"][idx], near_closeup_edge=near_cu[idx])
                img_nm.pixels.foreach_set(np.concatenate([nm_new, np.ones((nh, nw, 1), dtype=np.float32)], axis=-1).astype(np.float32, copy=False).ravel())
                img_nm = _maps._salvar_e_recarregar_png(img_nm, path_nm, "Non-Color", cena)
        return img_bc, img_nm, {"aplicado": ok, "motivo": "ok" if ok else "camadas_rejeitadas", "camadas": camadas, "membros": membros}, {**b_masks, "valid": valid}
    finally:
        obj.data.materials.clear()
        for m in mats_ant:
            obj.data.materials.append(m)
        obj.data.polygons.foreach_set("material_index", poly_idx)
        cena.camera = cam_ant
        _cfg._restaurar_estado_cena(cena, estado)
