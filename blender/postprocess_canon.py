"""Camada L1 de postprocess: canonicalizacao de orientacao e alinhamento de frente."""

from __future__ import annotations

import importlib
import math
import os
import sys
import tempfile

import bpy
from mathutils import Matrix, Vector

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback fora do Blender
    np = None  # type: ignore[assignment]

_FRENTES_EXPLICITAS = frozenset({"-Y", "+Y", "-Z", "+Z"})

if __package__:
    from .postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        TIPOS_ORGANICOS,
        _aplicar_transformes,
        bbox_local,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        TIPOS_ORGANICOS,
        _aplicar_transformes,
        bbox_local,
    )


def _extensao_faixa(obj, z0: float, z1: float) -> float:
    """Area da faixa horizontal [z0,z1] no plano XY: cabeca fina vs base larga."""
    xs: list[float] = []
    ys: list[float] = []
    for v in obj.data.vertices:
        co = obj.matrix_world @ v.co
        if z0 <= co.z <= z1:
            xs.append(co.x)
            ys.append(co.y)
    if not xs:
        return 0.0
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def _recentrar_na_origem(obj) -> None:
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    if not xs:
        return
    desloc = Vector((-(min(xs) + max(xs)) / 2.0, -(min(ys) + max(ys)) / 2.0, -min(zs)))
    obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
    _aplicar_transformes(obj)


def _alinhar_yaw_prop_por_silhueta(obj, concept_path: str, tamanho: int = 64, margem: int = 4) -> dict:
    """Desambigua giro de 180 graus em Z para prop_equipavel comparando silhueta frontal contra o concept."""
    if not concept_path or not os.path.isfile(concept_path) or not getattr(obj, "data", None) or not obj.data.vertices:
        return {}
    img = bpy.data.images.load(concept_path, check_existing=False)
    try:
        w, h = int(img.size[0]), int(img.size[1])
        if w <= 0 or h <= 0:
            return {}
        px, passo = list(img.pixels[:]), max(1, max(w, h) // 256)
        usar_alpha = any(a < 0.99 for a in px[3::4][:: max(1, (len(px) // 4) // 256)])
        r0, g0, b0 = px[0], px[1], px[2]
        fg_pts = [
            (x, y)
            for y in range(0, h, passo)
            for x in range(0, w, passo)
            if (lambda i: (px[i + 3] > 0.5) if usar_alpha else (abs(px[i] - r0) + abs(px[i + 1] - g0) + abs(px[i + 2] - b0) > 0.20))(y * w * 4 + x * 4)
        ]
        if len(fg_pts) < 8:
            return {}
        x0, x1 = min(p[0] for p in fg_pts), max(p[0] for p in fg_pts)
        y0, y1 = min(p[1] for p in fg_pts), max(p[1] for p in fg_pts)
        cw, ch, inner = max(x1 - x0 + passo, 1), max(y1 - y0 + passo, 1), max(1, tamanho - 2 * margem)
        sc_c = inner / float(max(cw, ch))
        ox_c, oy_c = 0.5 * (tamanho - cw * sc_c), 0.5 * (tamanho - ch * sc_c)
        mc = {(max(0, min(tamanho - 1, int(ox_c + (px_x - x0) * sc_c))), max(0, min(tamanho - 1, int(oy_c + (px_y - y0) * sc_c)))) for px_x, px_y in fg_pts}
        xs = [float(v.co.x) for v in obj.data.vertices]
        zs = [float(v.co.z) for v in obj.data.vertices]
        min_x, max_x, min_z, max_z = min(xs), max(xs), min(zs), max(zs)
        bw, bh = max(max_x - min_x, 1e-6), max(max_z - min_z, 1e-6)
        sc_m = inner / float(max(bw, bh))
        ox_m, oy_m = 0.5 * (tamanho - bw * sc_m), 0.5 * (tamanho - bh * sc_m)

        def _grid(inv_x: bool) -> set[tuple[int, int]]:
            u0 = min_x if inv_x else -max_x
            grade: set[tuple[int, int]] = set()
            for poly in obj.data.polygons:
                if len(poly.vertices) < 3:
                    continue
                gxs = [max(0, min(tamanho - 1, int(ox_m + ((xs[vi] if inv_x else -xs[vi]) - u0) * sc_m))) for vi in poly.vertices]
                gzs = [max(0, min(tamanho - 1, int(oy_m + (zs[vi] - min_z) * sc_m))) for vi in poly.vertices]
                for ix in range(min(gxs), max(gxs) + 1):
                    for iz in range(min(gzs), max(gzs) + 1):
                        grade.add((ix, iz))
            return grade

        m0, m180 = _grid(False), _grid(True)
        iou_0 = len(mc & m0) / float(len(mc | m0) or 1)
        iou_180 = len(mc & m180) / float(len(mc | m180) or 1)
        if iou_180 > iou_0 + 0.04:
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            return {"girado_silhueta_180": True, "iou_0": round(iou_0, 4), "iou_180": round(iou_180, 4)}
        return {"girado_silhueta_180": False, "iou_0": round(iou_0, 4), "iou_180": round(iou_180, 4)}
    finally:
        if img.name in bpy.data.images and img.users == 0:
            bpy.data.images.remove(img)


def canonicalizar(
    obj,
    tipo: str | None = None,
    frente_origem: str | None = None,
    concept_path: str | None = None,
) -> dict:
    """Altura em Z, largura em X, profundidade em Y, base em Z=0 (tools/normalize_mesh.py)."""
    minimo, maximo = bbox_local()
    extensao = maximo - minimo
    frente_norm = str(frente_origem or "").strip().upper()
    frente_explicita = frente_norm in _FRENTES_EXPLICITAS
    ordem = sorted(range(3), key=lambda i: extensao[i])
    profundidade = ordem[0]
    quadrupede = (not frente_explicita) and (
        tipo in ("criatura", "criatura_quadrupede", "montaria")
        and extensao[2] >= 0.30 * max(extensao)
        and max(extensao[0], extensao[1]) > 1.15 * extensao[2]
    )
    criatura_alada = (
        (not frente_explicita)
        and tipo == "criatura_alada"
        and extensao[2] >= 0.30 * max(extensao)
    )
    if frente_explicita or tipo in ("prop_estatico", "modulo_cenario"):
        largura, profundidade, altura = 0, 1, 2
    elif quadrupede:
        altura = 2
        profundidade = max((0, 1), key=lambda i: extensao[i])
        largura = 1 - profundidade
    elif criatura_alada:
        altura = 2
        largura, profundidade = 0, 1
    elif (
        tipo in TIPOS_ORGANICOS
        and profundidade == 1
        and extensao[2] >= 0.55 * extensao[0]
    ):
        altura, largura = 2, 0
    else:
        largura, altura = ordem[1], ordem[2]
    destinos = (largura, profundidade, altura)
    linhas = []
    for origem in destinos:
        linha = [0.0, 0.0, 0.0]
        linha[origem] = 1.0
        linhas.append(linha)
    det_neg = Matrix(linhas).determinant() < 0
    if det_neg:
        # permutacao impar espelharia a malha (logo/texto invertido)
        linhas[1] = [-v for v in linhas[1]]
    rot = Matrix(linhas).to_4x4()
    obj.matrix_world = rot @ obj.matrix_world
    _aplicar_transformes(obj)
    minimo, maximo = bbox_local()
    desloc = Vector(
        (-(minimo.x + maximo.x) / 2.0, -(minimo.y + maximo.y) / 2.0, -minimo.z)
    )
    obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
    _aplicar_transformes(obj)

    info: dict = {
        "altura_eixo": "XYZ"[altura],
        "largura_eixo": "XYZ"[largura],
        "profundidade_eixo": "XYZ"[profundidade],
    }
    if quadrupede:
        info["invertido"] = False
        info["girado_frente"] = False
        info["quadrupede"] = True
        return info

    if tipo in ("personagem_humanoide", "criatura") and not frente_explicita:
        minimo, maximo = bbox_local()
        altura_z = maximo.z - minimo.z
        n = 12
        areas = []
        for i in range(n):
            z0 = minimo.z + altura_z * i / n
            z1 = minimo.z + altura_z * (i + 1) / n
            areas.append(_extensao_faixa(obj, z0, z1))
        total = sum(areas)
        centro = (
            sum(a * (i + 0.5) for i, a in enumerate(areas)) / total if total else 0.0
        )
        info["centro_area"] = round(centro, 3)
        info["areas"] = [round(a, 6) for a in areas]
        razao_ends = (areas[-1] / areas[0]) if areas and areas[0] > 0 else 0.0
        info["razao_topo_base"] = round(razao_ends, 3)
        fatia = max(altura_z * 0.02, 1e-6)
        area_base_fina = _extensao_faixa(obj, minimo.z, minimo.z + fatia)
        area_topo_fina = _extensao_faixa(obj, maximo.z - fatia, maximo.z)
        invertido_contato = area_base_fina > 0 and area_topo_fina > 3.0 * area_base_fina
        upright_contato = area_topo_fina > 0 and area_base_fina > 3.0 * area_topo_fina
        info["contato_base"] = round(area_base_fina, 6)
        info["contato_topo"] = round(area_topo_fina, 6)
        info["invertido_contato"] = invertido_contato
        deve_inverter = invertido_contato or (
            not upright_contato
            and (razao_ends > 1.5 or (centro < n * 0.48 and razao_ends >= 0.5))
        )
        if total > 0 and deve_inverter:
            # rotacao pura 180 deg em X (det=+1): preserva lateralidade e winding sem espelhar
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "X") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["invertido"] = True
        else:
            info["invertido"] = False
    elif frente_explicita:
        info["invertido"] = False

    if frente_explicita:
        y_invertido = bool(det_neg) ^ bool(info.get("invertido"))
        if frente_norm == "-Y":
            if not y_invertido:
                obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
                _aplicar_transformes(obj)
                _recentrar_na_origem(obj)
                info["girado_frente"] = True
            else:
                info["girado_frente"] = False
        elif frente_norm == "+Y":
            if y_invertido:
                obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
                _aplicar_transformes(obj)
                _recentrar_na_origem(obj)
                info["girado_frente"] = True
            else:
                info["girado_frente"] = False
        elif frente_norm == "-Z":
            obj.matrix_world = Matrix.Rotation(math.pi / 2.0, 4, "X") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["girado_frente"] = True
        elif frente_norm == "+Z":
            rot_pz = Matrix.Rotation(math.pi, 4, "Z") @ Matrix.Rotation(math.pi / 2.0, 4, "X")
            obj.matrix_world = rot_pz @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["girado_frente"] = True
        info["frente_origem"] = frente_norm
        if tipo in ("personagem_humanoide", "criatura"):
            sf = _medir_score_frente_humanoide(obj)
            if sf is not None:
                info["score_frente"] = round(sf, 5)
    elif tipo in ("personagem_humanoide", "criatura"):
        info.update(_alinhar_frente_humanoide(obj))
        sf_amb = _medir_score_frente_humanoide(obj)
        if tipo == "personagem_humanoide" and sf_amb is not None and abs(sf_amb) < LIMIAR_SCORE_FRENTE:
            info["orientacao_ambigua_frente"] = True
            info.setdefault("avisos", []).append(
                {
                    "codigo": "orientacao_ambigua_frente",
                    "score_frente": round(sf_amb, 5),
                    "limiar": LIMIAR_SCORE_FRENTE,
                }
            )
            if concept_path and os.path.isfile(concept_path) and _obj_tem_material_texturizado(obj):
                res_ncc = _desambiguar_frente_ncc_0_180(obj, concept_path)
                if res_ncc:
                    info.update(res_ncc)
                    if res_ncc.get("girado_ncc_180"):
                        info["girado_frente"] = True
    if tipo == "prop_equipavel" and concept_path:
        info.update(_alinhar_yaw_prop_por_silhueta(obj, concept_path))
    return info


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
