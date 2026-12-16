"""Postprocess frente ncc."""

from __future__ import annotations

import importlib
import sys
import math
import os
import tempfile
import bpy
from mathutils import Matrix, Vector
try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback fora do Blender
    np = None  # type: ignore[assignment]

if __package__:
    from .postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        _aplicar_transformes,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        _aplicar_transformes,
    )



def _recentrar_na_origem(obj) -> None:
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    if not xs:
        return
    desloc = Vector((-(min(xs) + max(xs)) / 2.0, -(min(ys) + max(ys)) / 2.0, -min(zs)))
    obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
    _aplicar_transformes(obj)


def _medir_score_frente_humanoide(obj) -> float | None:
    """Metrica identica ao qc._g2_orientacao: (pes - canelas) em Y local / altura_z."""
    zs = [v.co.z for v in obj.data.vertices]
    if not zs:
        return None
    z_min, z_max = min(zs), max(zs)
    altura_z = z_max - z_min
    if altura_z <= 1e-6:
        return None
    pes_ys = [v.co.y for v in obj.data.vertices if v.co.z <= z_min + 0.06 * altura_z]
    canela_ys = [
        v.co.y
        for v in obj.data.vertices
        if z_min + 0.12 * altura_z <= v.co.z <= z_min + 0.30 * altura_z
    ]
    if not pes_ys or not canela_ys:
        return None
    pes_mean = sum(pes_ys) / len(pes_ys)
    pes_mid = 0.5 * (min(pes_ys) + max(pes_ys))
    can_mean = sum(canela_ys) / len(canela_ys)
    can_mid = 0.5 * (min(canela_ys) + max(canela_ys))
    return 0.5 * ((pes_mean - can_mean) + (pes_mid - can_mid)) / altura_z


def _alinhar_frente_humanoide(obj, limiar: float = LIMIAR_SCORE_FRENTE) -> dict:
    """Gira 180 em Z quando score_frente < -limiar (mesmo limiar do G2) e recentra a base."""
    score_frente = _medir_score_frente_humanoide(obj)
    info: dict = {}
    if score_frente is not None:
        info["score_frente"] = round(score_frente, 5)
    girado_frente = False
    if score_frente is not None and score_frente < -limiar:
        obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
        _aplicar_transformes(obj)
        xs = [v.co.x for v in obj.data.vertices]
        ys = [v.co.y for v in obj.data.vertices]
        zs = [v.co.z for v in obj.data.vertices]
        desloc = Vector((-(min(xs) + max(xs)) / 2.0, -(min(ys) + max(ys)) / 2.0, -min(zs)))
        obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
        _aplicar_transformes(obj)
        girado_frente = True
    info["girado_frente"] = girado_frente
    return info


def _extrair_imagem_textura_principal(obj):
    if obj is None or getattr(obj, "data", None) is None:
        return None
    for mat in obj.data.materials:
        if mat is None or not getattr(mat, "use_nodes", False) or mat.node_tree is None:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and bsdf.inputs["Base Color"].is_linked:
            src = bsdf.inputs["Base Color"].links[0].from_node
            if src.type == "TEX_IMAGE" and src.image is not None and src.image.size[0] > 0:
                return src.image
        for node in mat.node_tree.nodes:
            if node.type == "TEX_IMAGE" and node.image is not None and node.image.size[0] > 0:
                return node.image
    return None


def _obj_tem_material_texturizado(obj) -> bool:
    return _extrair_imagem_textura_principal(obj) is not None


def _ncc_ponderado_2d(a, b, w) -> float:
    ws = float(np.sum(w))
    if ws < 16.0:
        return -1.0
    da = a - float(np.sum(a * w) / ws)
    db = b - float(np.sum(b * w) / ws)
    den = math.sqrt(max(1e-12, float(np.sum(w * da * da)) * float(np.sum(w * db * db))))
    return float(np.sum(w * da * db) / den)


def _recortar_e_amostrar_64(rgba, alpha_min: float = 0.45):
    h, w = rgba.shape[:2]
    alpha = rgba[:, :, 3]
    if float(alpha.min()) >= 0.98:
        rgb = rgba[:, :, :3]
        border = np.concatenate([rgb[:, : max(2, w // 16), :], rgb[:, max(0, w - max(2, w // 16)) :, :]], axis=1)
        bg = np.median(border.reshape(-1, 3), axis=0)
        dist = np.linalg.norm(rgb - bg[None, None, :], axis=2)
        alpha = (dist > 0.095).astype(np.float32)
    m = alpha > alpha_min
    ys = np.where(m.any(axis=1))[0]
    xs = np.where(m.any(axis=0))[0]
    if len(xs) < 4 or len(ys) < 4:
        return None
    crop_rgb = rgba[ys[0] : ys[-1] + 1, xs[0] : xs[-1] + 1, :3]
    crop_a = alpha[ys[0] : ys[-1] + 1, xs[0] : xs[-1] + 1]
    yi = np.linspace(0, crop_rgb.shape[0] - 1, 64).astype(np.int32)
    xi = np.linspace(0, crop_rgb.shape[1] - 1, 64).astype(np.int32)
    rgb64 = crop_rgb[np.ix_(yi, xi)]
    a64 = crop_a[np.ix_(yi, xi)]
    lum = 0.299 * rgb64[:, :, 0] + 0.587 * rgb64[:, :, 1] + 0.114 * rgb64[:, :, 2]
    gx = np.zeros_like(lum)
    gy = np.zeros_like(lum)
    gx[:, 1:-1] = 0.5 * (lum[:, 2:] - lum[:, :-2])
    gy[1:-1, :] = 0.5 * (lum[2:, :] - lum[:-2, :])
    grd = np.sqrt(gx * gx + gy * gy)
    return lum.astype(np.float32), grd.astype(np.float32), a64.astype(np.float32)


def _desambiguar_frente_ncc_0_180(obj, concept_path: str, res: int = 96) -> dict:
    """Desambigua frente (+Y) vs costas (-Y) via NCC (luminancia + gradiente) em render 96x96 CPU."""
    if np is None or not concept_path or not os.path.isfile(concept_path):
        return {}
    img_tex = _extrair_imagem_textura_principal(obj)
    if img_tex is None or not obj.data.vertices:
        return {}
    img_con = bpy.data.images.load(concept_path, check_existing=False)
    try:
        cw, ch = int(img_con.size[0]), int(img_con.size[1])
        if cw < 4 or ch < 4:
            return {}
        cbuf = np.empty(cw * ch * 4, dtype=np.float32)
        img_con.pixels.foreach_get(cbuf)
        con_feat = _recortar_e_amostrar_64(cbuf.reshape((ch, cw, 4)))
        if con_feat is None:
            return {}
    finally:
        if img_con.name in bpy.data.images and img_con.users == 0:
            bpy.data.images.remove(img_con)

    cena = bpy.context.scene
    eng_ant = str(cena.render.engine)
    dev_ant = str(cena.cycles.device)
    smp_ant = int(cena.cycles.samples)
    den_ant = bool(cena.cycles.use_denoising)
    rx_ant, ry_ant = int(cena.render.resolution_x), int(cena.render.resolution_y)
    pct_ant = int(cena.render.resolution_percentage)
    ft_ant = bool(cena.render.film_transparent)
    vt_ant = str(cena.view_settings.view_transform)
    fmt_ant = str(cena.render.image_settings.file_format)
    cm_ant = str(cena.render.image_settings.color_mode)
    cam_ant = cena.camera
    fp_ant = str(cena.render.filepath)
    mats_ant = list(obj.data.materials)
    poly_idx = [int(p.material_index) for p in obj.data.polygons]

    mw = obj.matrix_world
    pts = [mw @ v.co for v in obj.data.vertices]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    dims = mx - mn
    cx, cz = 0.5 * (mn.x + mx.x), 0.5 * (mn.z + mx.z)
    span = max(dims.x, dims.z, 1e-4)

    m_em = bpy.data.materials.new("_f3d_ncc_emit")
    m_em.use_nodes = True
    nt = m_em.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    em_n = nt.nodes.new("ShaderNodeEmission")
    tx_n = nt.nodes.new("ShaderNodeTexImage")
    tx_n.image = img_tex
    nt.links.new(tx_n.outputs["Color"], em_n.inputs["Color"])
    nt.links.new(em_n.outputs["Emission"], out_n.inputs["Surface"])

    cdata = bpy.data.cameras.new("_f3d_ncc_cam")
    cdata.type = "ORTHO"
    cdata.ortho_scale = float(span * 1.05)
    cobj = bpy.data.objects.new("_f3d_ncc_cam", cdata)
    cena.collection.objects.link(cobj)

    scores: dict[str, float] = {}
    try:
        cena.render.engine = "CYCLES"
        cena.cycles.device = "CPU"
        cena.cycles.samples = 1
        cena.cycles.use_denoising = False
        cena.render.resolution_x = int(res)
        cena.render.resolution_y = int(res)
        cena.render.resolution_percentage = 100
        cena.render.film_transparent = True
        cena.view_settings.view_transform = "Standard"
        cena.render.image_settings.file_format = "PNG"
        cena.render.image_settings.color_mode = "RGBA"
        cena.camera = cobj
        obj.data.materials.clear()
        obj.data.materials.append(m_em)

        with tempfile.TemporaryDirectory(prefix="f3d_ncc_") as tmpd:
            for tag, pos_y, dir_y in (
                ("0", mx.y + 2.0 * span, -1.0),
                ("180", mn.y - 2.0 * span, 1.0),
            ):
                cobj.location = Vector((cx, pos_y, cz))
                cobj.rotation_euler = Vector((0.0, dir_y, 0.0)).to_track_quat("-Z", "Y").to_euler()
                out_p = os.path.join(tmpd, f"v_{tag}.png")
                cena.render.filepath = out_p
                bpy.ops.render.render(write_still=True)
                im_r = bpy.data.images.load(out_p, check_existing=False)
                try:
                    rw, rh = int(im_r.size[0]), int(im_r.size[1])
                    rbuf = np.empty(rw * rh * 4, dtype=np.float32)
                    im_r.pixels.foreach_get(rbuf)
                    r_feat = _recortar_e_amostrar_64(rbuf.reshape((rh, rw, 4)))
                finally:
                    if im_r.name in bpy.data.images and im_r.users == 0:
                        bpy.data.images.remove(im_r)
                if r_feat is None:
                    scores[tag] = -1.0
                else:
                    w_m = (r_feat[2] > 0.5).astype(np.float32) * (con_feat[2] > 0.4).astype(np.float32)
                    c_lum = _ncc_ponderado_2d(r_feat[0], con_feat[0], w_m)
                    c_grd = _ncc_ponderado_2d(r_feat[1], con_feat[1], w_m)
                    scores[tag] = 0.60 * c_lum + 0.40 * c_grd
    finally:
        obj.data.materials.clear()
        for m in mats_ant:
            obj.data.materials.append(m)
        for p, mi in zip(obj.data.polygons, poly_idx):
            p.material_index = mi
        if cobj.name in bpy.data.objects:
            bpy.data.objects.remove(cobj, do_unlink=True)
        if cdata.name in bpy.data.cameras and cdata.users == 0:
            bpy.data.cameras.remove(cdata)
        if m_em.name in bpy.data.materials and m_em.users == 0:
            bpy.data.materials.remove(m_em)
        cena.camera = cam_ant
        cena.render.engine = eng_ant
        cena.cycles.device = dev_ant
        cena.cycles.samples = smp_ant
        cena.cycles.use_denoising = den_ant
        cena.render.resolution_x, cena.render.resolution_y = rx_ant, ry_ant
        cena.render.resolution_percentage = pct_ant
        cena.render.film_transparent = ft_ant
        cena.view_settings.view_transform = vt_ant
        cena.render.image_settings.file_format = fmt_ant
        cena.render.image_settings.color_mode = cm_ant
        cena.render.filepath = fp_ant

    ncc_0, ncc_180 = float(scores.get("0", -1.0)), float(scores.get("180", -1.0))
    girado = ncc_180 > ncc_0 + 0.05
    if girado:
        obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
        _aplicar_transformes(obj)
        _recentrar_na_origem(obj)
    return {
        "girado_ncc_180": girado,
        "ncc_0": round(ncc_0, 4),
        "ncc_180": round(ncc_180, 4),
    }


def verificar_frente_import_humanoide(
    obj,
    concept_path: str | None = None,
    limiar: float = LIMIAR_SCORE_FRENTE,
) -> dict:
    """Verifica frente humanoide em rota import sem canonicalizacao; so gira com concept via NCC."""
    score = _medir_score_frente_humanoide(obj)
    info: dict = {
        "score_frente": round(score, 5) if score is not None else None,
        "orientacao_ambigua_frente": False,
        "girado_ncc_180": False,
    }
    if score is not None and abs(score) < float(limiar):
        info["orientacao_ambigua_frente"] = True
        info.setdefault("avisos", []).append(
            {
                "codigo": "orientacao_ambigua_frente",
                "score_frente": round(score, 5),
                "limiar": float(limiar),
            }
        )
        if concept_path and os.path.isfile(concept_path) and _obj_tem_material_texturizado(obj):
            res_ncc = _desambiguar_frente_ncc_0_180(obj, concept_path)
            if res_ncc:
                info.update(res_ncc)
    return info
