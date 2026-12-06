"""Projecao ortografica 1-vista e 4-vistas (+Y/-Y/-X/+X) e oclusao BVH em high-mesh."""

from __future__ import annotations

import importlib
import math
import os
import sys
from array import array

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]

try:
    import bmesh
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment,misc]
    BVHTree = None  # type: ignore[assignment,misc]

if __package__:
    from . import bake_pbr_shaders as _sh
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_shaders as _sh

_criar_nodos_fator_vista = _sh._criar_nodos_fator_vista
_criar_nodos_fator_frontal = _sh._criar_nodos_fator_frontal
_criar_material_high_vc = _sh._criar_material_high_vc
_criar_material_high_multivista = _sh._criar_material_high_multivista
_criar_material_high_hints_emit = _sh._criar_material_high_hints_emit

_VISTAS_ORTO_DEF: dict[str, dict] = {
    "front": {
        "aliases": ("front", "frente"),
        "dir": (0.0, 1.0, 0.0),
        "uv": "UV_Camera_Front",
        "vis": "visivel_frente",
    },
    "back": {
        "aliases": ("back", "costas", "traseira"),
        "dir": (0.0, -1.0, 0.0),
        "uv": "UV_Camera_Back",
        "vis": "visivel_back",
    },
    "right": {
        "aliases": ("right", "direita"),
        "dir": (-1.0, 0.0, 0.0),
        "uv": "UV_Camera_Right",
        "vis": "visivel_right",
    },
    "left": {
        "aliases": ("left", "esquerda"),
        "dir": (1.0, 0.0, 0.0),
        "uv": "UV_Camera_Left",
        "vis": "visivel_left",
    },
}


def _normalizar_vistas_ortograficas(
    vistas_ortograficas: dict[str, str] | None,
    origem_textura: str | None = None,
) -> dict[str, str]:
    """Normaliza chaves de vistas 4-ortograficas para ``front/back/right/left`` existentes."""
    if not isinstance(vistas_ortograficas, dict) or not vistas_ortograficas:
        return {}
    norm: dict[str, str] = {}
    for chave_raw, cam in vistas_ortograficas.items():
        if not cam:
            continue
        cam_str = str(cam)
        if not os.path.isfile(cam_str):
            continue
        k_low = str(chave_raw or "").strip().lower()
        for vista_canon, meta in _VISTAS_ORTO_DEF.items():
            if k_low in meta["aliases"]:
                norm[vista_canon] = cam_str
                break
    if norm and "front" not in norm and origem_textura and os.path.isfile(origem_textura):
        norm["front"] = str(origem_textura)
    return norm


def _podar_uv_layers_high(high_obj, uvs_necessarias: list[str]) -> None:
    """Remove UVs nao utilizadas apenas em ``high_obj`` para respeitar o limite de 8 UVs do Blender."""
    if high_obj is None or getattr(high_obj, "data", None) is None:
        return
    uvs = high_obj.data.uv_layers
    existentes = [uv.name for uv in uvs]
    faltantes = [n for n in uvs_necessarias if n not in existentes]
    if len(existentes) + len(faltantes) <= 8:
        return

    preservar = set(uvs_necessarias)
    if uvs.active is not None:
        preservar.add(uvs.active.name)
    for nome in [uv.name for uv in uvs if uv.name not in preservar]:
        if len(uvs) + len(faltantes) <= 8:
            break
        layer = uvs.get(nome)
        if layer is not None:
            uvs.remove(layer)
    if len(uvs) + len(faltantes) > 8:
        for nome in [uv.name for uv in uvs if uv.name not in uvs_necessarias]:
            if len(uvs) + len(faltantes) <= 8:
                break
            layer = uvs.get(nome)
            if layer is not None:
                uvs.remove(layer)


def _imagem_tem_alpha_valido(img) -> bool:
    """Retorna True se ``img`` possui canal alfa com mistura de transparencia e opacidade."""
    if img is None or not getattr(img, "size", None):
        return False
    w, h = int(img.size[0]), int(img.size[1])
    if w <= 0 or h <= 0:
        return False
    px_len = w * h * 4
    try:
        if len(getattr(img, "pixels", ())) != px_len:
            return False
        buf = array("f", [0.0]) * px_len
        img.pixels.foreach_get(buf)
    except (RuntimeError, ValueError, TypeError) as exc:
        sys.stderr.write(f"[bake_pbr_proj] aviso alpha indisponivel em imagem: {exc}\n")
        return False
    gw, gh = min(w, 64), min(h, 64)
    tem_transp = False
    tem_opaco = False
    for gy in range(gh):
        py = min(h - 1, int((gy + 0.5) * h / gh))
        row_off = py * w * 4
        for gx in range(gw):
            px_i = min(w - 1, int((gx + 0.5) * w / gw))
            a = buf[row_off + px_i * 4 + 3]
            if a < 0.98:
                tem_transp = True
            if a >= 0.45:
                tem_opaco = True
            if tem_transp and tem_opaco:
                return True
    return False


def _bbox_px_para_uv(
    min_x: int,
    max_x: int,
    min_y: int,
    max_y: int,
    w: int,
    h: int,
    min_span: float,
    exigir_span_gt: bool = False,
) -> tuple[float, float, float, float] | None:
    """Converte limites inteiros de pixel ``[min_x..max_x, min_y..max_y]`` para UV ``[0, 1]``."""
    valido = (max_x > min_x and max_y > min_y) if exigir_span_gt else (max_x >= min_x and max_y >= min_y)
    if not valido:
        return None
    if (max_x - min_x + 1) / w < min_span or (max_y - min_y + 1) / h < min_span:
        return None
    return (
        max(0.0, min_x / w),
        min(1.0, (max_x + 1) / w),
        max(0.0, min_y / h),
        min(1.0, (max_y + 1) / h),
    )


def _bbox_mask_np(fg) -> tuple[int, int, int, int, int]:
    """Extrai contagem e limites ``(fg_count, min_x, max_x, min_y, max_y)`` de mascara booleana 2D."""
    fg_count = int(np.count_nonzero(fg))
    if fg_count == 0:
        return 0, 0, -1, 0, -1
    ys = np.flatnonzero(fg.any(axis=1))
    xs = np.flatnonzero(fg.any(axis=0))
    return fg_count, int(xs[0]), int(xs[-1]), int(ys[0]), int(ys[-1])


def _scan_bbox_pixels_py(
    buf: array,
    w: int,
    h: int,
    *,
    bg: tuple[float, float, float] | None = None,
    limiar_sq: float = 0.0,
) -> tuple[int, int, int, int, int]:
    """Varre ``buf`` em Python puro por alpha (``bg is None``) ou distancia RGB."""
    min_x, max_x, min_y, max_y, fg_count = w, -1, h, -1, 0
    for py in range(h):
        row_off = py * w * 4
        for px_i in range(w):
            idx = row_off + px_i * 4
            if bg is None:
                eh_fg = buf[idx + 3] >= 0.45
            else:
                dr, dg, db = buf[idx] - bg[0], buf[idx + 1] - bg[1], buf[idx + 2] - bg[2]
                eh_fg = (dr * dr + dg * dg + db * db) > limiar_sq
            if eh_fg:
                fg_count += 1
                if px_i < min_x:
                    min_x = px_i
                if px_i > max_x:
                    max_x = px_i
                if py < min_y:
                    min_y = py
                if py > max_y:
                    max_y = py
    return fg_count, min_x, max_x, min_y, max_y


def _detectar_bbox_uv_foreground(img) -> tuple[float, float, float, float]:
    """Detecta bbox normalizado ``(u0, u1, v0, v1)`` do primeiro plano em resolucao exata de pixel."""
    sz = getattr(img, "size", None) if img is not None else None
    if not sz or len(sz) < 2:
        return (0.0, 1.0, 0.0, 1.0)
    w, h = int(sz[0]), int(sz[1])
    if w < 4 or h < 4:
        return (0.0, 1.0, 0.0, 1.0)
    total = w * h
    buf = array("f", [0.0]) * (total * 4)
    img.pixels.foreach_get(buf)

    if np is not None:
        arr = np.frombuffer(buf, dtype=np.float32).reshape(h, w, 4)
        if float(arr[:, :, 3].min()) < 0.98:
            fg_count, min_x, max_x, min_y, max_y = _bbox_mask_np(arr[:, :, 3] >= 0.45)
            if fg_count >= max(4, int(0.005 * total)):
                bbox = _bbox_px_para_uv(min_x, max_x, min_y, max_y, w, h, 0.02)
                if bbox is not None:
                    return bbox
            return (0.0, 1.0, 0.0, 1.0)

        cantos = np.stack((arr[0, 0, :3], arr[0, -1, :3], arr[-1, 0, :3], arr[-1, -1, :3]))
        bg = np.mean(cantos, axis=0)
        canto_spread = float(np.sqrt(np.sum((cantos - bg) ** 2, axis=1)).max())
        if canto_spread < 0.08:
            fg_count, min_x, max_x, min_y, max_y = _bbox_mask_np(
                np.sum((arr[:, :, :3] - bg) ** 2, axis=2) > 0.09 * 0.09
            )
            if 0.05 * total <= fg_count <= 0.90 * total:
                bbox = _bbox_px_para_uv(min_x, max_x, min_y, max_y, w, h, 0.05, exigir_span_gt=True)
                if bbox is not None:
                    return bbox
        return (0.0, 1.0, 0.0, 1.0)

    if any(buf[i + 3] < 0.98 for i in range(0, total * 4, 4)):
        fg_count, min_x, max_x, min_y, max_y = _scan_bbox_pixels_py(buf, w, h)
        if fg_count >= max(4, int(0.005 * total)):
            bbox = _bbox_px_para_uv(min_x, max_x, min_y, max_y, w, h, 0.02)
            if bbox is not None:
                return bbox
        return (0.0, 1.0, 0.0, 1.0)

    c_offs = (0, (w - 1) * 4, (h - 1) * w * 4, (total - 1) * 4)
    cantos = [(buf[o], buf[o + 1], buf[o + 2]) for o in c_offs]
    bg_py = (
        sum(c[0] for c in cantos) * 0.25,
        sum(c[1] for c in cantos) * 0.25,
        sum(c[2] for c in cantos) * 0.25,
    )
    canto_spread = max(
        math.sqrt((c[0] - bg_py[0]) ** 2 + (c[1] - bg_py[1]) ** 2 + (c[2] - bg_py[2]) ** 2)
        for c in cantos
    )
    if canto_spread < 0.08:
        fg_count, min_x, max_x, min_y, max_y = _scan_bbox_pixels_py(
            buf, w, h, bg=bg_py, limiar_sq=0.09 * 0.09
        )
        if 0.05 * total <= fg_count <= 0.90 * total:
            bbox = _bbox_px_para_uv(min_x, max_x, min_y, max_y, w, h, 0.05, exigir_span_gt=True)
            if bbox is not None:
                return bbox
    return (0.0, 1.0, 0.0, 1.0)


def _calcular_deslocamento_uv_cabeca(
    obj,
    img_vista,
    min_v: Vector,
    max_v: Vector,
    uv_bbox: tuple[float, float, float, float],
    *,
    max_shift_frac: float = 0.025,
) -> tuple[float, float]:
    """Estima deslocamento horizontal de UV na regiao da cabeca comparando fatias 2D e 3D."""
    if obj is None or getattr(obj, "data", None) is None or not getattr(obj.data, "vertices", None):
        return (0.0, 0.0)
    sz = getattr(img_vista, "size", None) if img_vista is not None else None
    if not sz or len(sz) < 2:
        return (0.0, 0.0)
    w, h = int(sz[0]), int(sz[1])
    if w < 4 or h < 4:
        return (0.0, 0.0)

    u0, u1, v0, v1 = uv_bbox
    dx = float(max_v.x - min_v.x)
    dz = float(max_v.z - min_v.z)
    du_box = float(u1 - u0)
    dv_box = float(v1 - v0)
    if dx <= 1e-6 or dz <= 1e-6 or du_box <= 1e-4 or dv_box <= 1e-4:
        return (0.0, 0.0)

    buf = array("f", [0.0]) * (w * h * 4)
    img_vista.pixels.foreach_get(buf)
    arr_a = np.frombuffer(buf, dtype=np.float32).reshape(h, w, 4)[:, :, 3] if np is not None else None

    mw = obj.matrix_world
    verts_xz = [(float(co.x), float(co.z)) for co in (mw @ v.co for v in obj.data.vertices)]

    dus: list[float] = []
    for f in (0.88, 0.90, 0.92, 0.94, 0.96):
        py = min(h - 1, max(0, int(round((v0 + f * dv_box) * (h - 1)))))
        if arr_a is not None:
            xs_np = np.flatnonzero(arr_a[py] >= 0.45)
            if len(xs_np) < 4:
                continue
            u_2d = 0.5 * (int(xs_np[0]) + int(xs_np[-1]) + 1) / float(w)
        else:
            row_off = py * w * 4
            xs_py = [px_i for px_i in range(w) if buf[row_off + px_i * 4 + 3] >= 0.45]
            if len(xs_py) < 4:
                continue
            u_2d = 0.5 * (xs_py[0] + xs_py[-1] + 1) / float(w)

        sl_x = [vx for vx, vz in verts_xz if abs((vz - min_v.z) / dz - f) <= 0.015]
        if len(sl_x) < 4:
            continue
        cx_3d = 0.5 * (min(sl_x) + max(sl_x))
        tx_3d = (max_v.x - cx_3d) / dx
        u_3d = u0 + tx_3d * du_box
        dus.append(u_2d - u_3d)

    if len(dus) < 3:
        return (0.0, 0.0)
    dus.sort()
    mid = len(dus) // 2
    du_med = dus[mid] if len(dus) % 2 == 1 else 0.5 * (dus[mid - 1] + dus[mid])
    lim = max(0.0, float(max_shift_frac)) * du_box
    du = max(-lim, min(lim, du_med))
    return (float(du), 0.0)


def _criar_camera_ortografica_frontal(
    nome: str, min_v: Vector, max_v: Vector, colecao
):
    """Cria camera ortografica alinhada a frente ``+Y`` (convencao canonical/render_preview)."""
    cx = 0.5 * (min_v.x + max_v.x)
    cz = 0.5 * (min_v.z + max_v.z)
    dx = max(max_v.x - min_v.x, 1e-4)
    dy = max(max_v.y - min_v.y, 1e-4)
    dz = max(max_v.z - min_v.z, 1e-4)

    cam_data = bpy.data.cameras.new(nome)
    cam_data.type = "ORTHO"
    cam_data.sensor_fit = "HORIZONTAL" if dx >= dz else "VERTICAL"
    cam_data.ortho_scale = max(dx, dz)

    cam_obj = bpy.data.objects.new(nome, cam_data)
    colecao.objects.link(cam_obj)
    cam_obj.location = Vector((cx, max_v.y + max(dx, dy, dz) * 2.0 + 1.0, cz))
    cam_obj.rotation_euler = Vector((0.0, -1.0, 0.0)).to_track_quat("-Z", "Y").to_euler()
    return cam_obj, cam_data


def _projetar_uv_ortografica_bmesh(
    obj,
    vista_key: str,
    min_v: Vector,
    max_v: Vector,
    uv_bbox: tuple[float, float, float, float],
    nome_uv: str,
    uv_shift_cabeca: tuple[float, float] = (0.0, 0.0),
) -> None:
    """Projeta UVs ortograficas para ``front`` (+Y), ``back`` (-Y), ``right`` (-X) ou ``left`` (+X)."""
    u0, u1, v0, v1 = uv_bbox
    dx = max(max_v.x - min_v.x, 1e-6)
    dy = max(max_v.y - min_v.y, 1e-6)
    dz = max(max_v.z - min_v.z, 1e-6)
    mw = obj.matrix_world
    du_c, dv_c = float(uv_shift_cabeca[0]), float(uv_shift_cabeca[1])
    aplicar_shift_cabeca = (vista_key == "front") and (abs(du_c) > 1e-6 or abs(dv_c) > 1e-6)

    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        uv_layer = bm.loops.layers.uv.get(nome_uv) or bm.loops.layers.uv.new(nome_uv)
        for face in bm.faces:
            for loop in face.loops:
                co = mw @ loop.vert.co
                if vista_key == "back":
                    tx = (co.x - min_v.x) / dx
                elif vista_key == "right":
                    tx = (max_v.y - co.y) / dy
                elif vista_key == "left":
                    tx = (co.y - min_v.y) / dy
                else:
                    tx = (max_v.x - co.x) / dx
                tz = (co.z - min_v.z) / dz
                u_raw = u0 + tx * (u1 - u0)
                v_raw = v0 + tz * (v1 - v0)
                if aplicar_shift_cabeca:
                    t = max(0.0, min(1.0, (tz - 0.78) / 0.08))
                    w_head = t * t * (3.0 - 2.0 * t)
                    u_raw += w_head * du_c
                    v_raw += w_head * dv_c
                u = max(0.0, min(1.0, u_raw))
                v = max(0.0, min(1.0, v_raw))
                loop[uv_layer].uv = (u, v)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def _projetar_uv_frontal_bmesh(
    obj,
    min_v: Vector,
    max_v: Vector,
    uv_bbox: tuple[float, float, float, float],
    nome_uv: str = "UV_Camera_Front",
) -> None:
    """Projeta UVs ortograficas frontais (+Y olhando -Y) diretamente em ``bmesh``."""
    _projetar_uv_ortografica_bmesh(obj, "front", min_v, max_v, uv_bbox, nome_uv)


def _calcular_oclusao_direcao_bmesh(
    obj,
    dir_mundo: tuple[float, float, float],
    nome_attr: str,
) -> str | None:
    """Marca vertices visiveis ao longo de ``dir_mundo`` via raycast BVHTree."""
    if obj is None or obj.type != "MESH" or not obj.data.vertices:
        return None
    mw = obj.matrix_world
    inv_rot = mw.to_3x3().inverted_safe()
    dir_local = (inv_rot @ Vector(dir_mundo)).normalized()
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    diag = math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)
    eps = max(1e-4, diag * 0.004)
    if diag <= 1e-6:
        return None

    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bvh = BVHTree.FromBMesh(bm)
        attr = obj.data.color_attributes.get(nome_attr)
        if attr is not None:
            obj.data.color_attributes.remove(attr)
        attr = obj.data.color_attributes.new(name=nome_attr, type="BYTE_COLOR", domain="POINT")
        for idx, v in enumerate(bm.verts):
            hit, _loc, _norm, _fidx = bvh.ray_cast(v.co + dir_local * eps, dir_local, diag * 2.0)
            val = 0.0 if hit is not None else 1.0
            attr.data[idx].color = (val, val, val, 1.0)
        obj.data.update()
        return nome_attr
    finally:
        bm.free()


def _calcular_oclusao_frontal_bmesh(obj, nome_attr: str = "visivel_frente") -> str | None:
    """Marca vertices visiveis ao longo da direcao frontal (+Y) via raycast BVHTree."""
    return _calcular_oclusao_direcao_bmesh(obj, (0.0, 1.0, 0.0), nome_attr)
