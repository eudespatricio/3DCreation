"""Torso feather. """

from __future__ import annotations

import math
from array import array
from pathlib import Path

import pytest
from PIL import Image

from blender import bake_pbr_nativo_back
from tests.test_torso_decimate_front_feather_sss import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_torso_decimate_front_feather_sss import (
    _rodar_blender,
)

# =====================================================================
# Target 2: Front projection alpha erosion + smoothstep feathering
# =====================================================================


def test_erodir_suavizar_alpha_vista_buf_puro_python() -> None:
    assert bake_pbr_nativo_back.np is None, ".venv test expects pure-Python path without numpy"

    w = h = 32
    fg_rgb = (0.20, 0.45, 0.80)
    bg_rgb = (0.92, 0.92, 0.92)
    buf = array("f")
    for y in range(h):
        for x in range(w):
            if x < 24 and y < 24:
                buf.extend((*fg_rgb, 1.0))
            else:
                buf.extend((*bg_rgb, 0.0))
    orig = array("f", buf)

    out = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(buf, w, h, erode_px=2, feather_px=4)
    assert isinstance(out, array)
    assert buf == orig, "Input buffer must not be mutated in-place"

    def _alpha(x: int, y: int) -> float:
        return float(out[(y * w + x) * 4 + 3])

    for y in range(h):
        for x in range(w):
            o = (y * w + x) * 4
            assert tuple(out[o : o + 3]) == tuple(orig[o : o + 3])

    # Outermost 2px rim bordering transparency (x in {22,23} or y in {22,23}) and outside are zeroed
    for y in range(h):
        for x in range(w):
            if x >= 22 or y >= 22:
                assert _alpha(x, y) == 0.0, f"Expected zero alpha at ({x},{y}), got {_alpha(x, y)}"

    # Smooth monotonically rising smoothstep over feather_px=4 inward along x (at y=10) and y (at x=10)
    ramp_x = [_alpha(22 - step, 10) for step in range(1, 6)]
    ramp_y = [_alpha(10, 22 - step) for step in range(1, 6)]
    for step, (ax, ay) in enumerate(zip(ramp_x, ramp_y), start=1):
        t = min(1.0, step / 5.0)
        exp = t * t * (3.0 - 2.0 * t)
        assert abs(ax - exp) < 1e-5 and abs(ay - exp) < 1e-5
    assert all(0.0 < ramp_x[i] < ramp_x[i + 1] <= 1.0 for i in range(4))
    assert ramp_x[-1] == 1.0 and ramp_y[-1] == 1.0

    # Foreground adjacent to image frame boundaries (x=0 or y=0, away from transparency) stays 1.0
    for x in range(17):
        assert _alpha(x, 0) == 1.0
    for y in range(17):
        assert _alpha(0, y) == 1.0

    # Uniform full-alpha and uniform zero-alpha edge cases
    full = array("f", [0.4, 0.5, 0.6, 1.0] * (8 * 8))
    out_full = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(full, 8, 8, erode_px=2, feather_px=4)
    assert all(abs(out_full[i * 4 + 3] - 1.0) < 1e-6 for i in range(64))

    zero = array("f", [0.4, 0.5, 0.6, 0.0] * (8 * 8))
    out_zero = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(zero, 8, 8, erode_px=2, feather_px=4)
    assert all(out_zero[i * 4 + 3] == 0.0 for i in range(64))


_BLENDER_FRONT_FEATHER_SCRIPT = """
import json, math, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_nativo_back as bnb, bake_pbr_config as bcfg, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene

# Symmetric humanoid-proportioned mesh with:
# - contour strip near x=0.30 (ny=1.0)
# - front interior panel (ny=1.0)
# - lateral chamfer panel (ny=0.50, nx=sqrt(0.75))
# - back panel (ny=-1.0)
# - symmetric left/right/head/bottom closure for head-alignment & valid bbox
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_quad(pts, uv_box):
    vs = [bm.verts.new(p) for p in pts]
    f = bm.faces.new(vs)
    u0, u1, v0, v1 = uv_box
    uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    for lp, uv in zip(f.loops, uvs):
        lp[uv_lay].uv = uv
    return f

ny_lat = 0.50
nx_lat = math.sqrt(1.0 - ny_lat * ny_lat)
# Chamfer displacement from (x1=0.14, y=0.18) along tangent (0.50, -sqrt(0.75), 0) -> outward normal (sqrt(0.75), 0.50, 0)
w_lat = 0.12
x_c0, y_c0 = 0.14, 0.18
x_c1, y_c1 = x_c0 + w_lat * ny_lat, y_c0 - w_lat * nx_lat  # (0.20, 0.07608)

# Dedicated non-overlapping UV islands in UVMap:
# contour_r: [0.04, 0.18] x [0.04, 0.18]
# front_int: [0.24, 0.44] x [0.24, 0.44]
# lat_050:   [0.50, 0.70] x [0.24, 0.44]
# back_face: [0.76, 0.94] x [0.24, 0.44]
f_front = _add_quad([(0.14, 0.18, 0.35), (-0.14, 0.18, 0.35), (-0.14, 0.18, 1.35), (0.14, 0.18, 1.35)], (0.24, 0.44, 0.24, 0.44))
f_lat_r = _add_quad([(x_c1, y_c1, 0.35), (x_c0, y_c0, 0.35), (x_c0, y_c0, 1.35), (x_c1, y_c1, 1.35)], (0.50, 0.70, 0.24, 0.44))
f_lat_l = _add_quad([(-x_c0, y_c0, 0.35), (-x_c1, y_c1, 0.35), (-x_c1, y_c1, 1.35), (-x_c0, y_c0, 1.35)], (0.04, 0.18, 0.50, 0.70))
f_contour_r = _add_quad([(0.300, 0.02, 0.40), (0.298, 0.02, 0.40), (0.298, 0.02, 1.30), (0.300, 0.02, 1.30)], (0.04, 0.18, 0.04, 0.18))
f_contour_l = _add_quad([(-0.298, 0.02, 0.40), (-0.300, 0.02, 0.40), (-0.300, 0.02, 1.30), (-0.298, 0.02, 1.30)], (0.04, 0.18, 0.76, 0.94))
f_back = _add_quad([(-0.14, -0.18, 0.35), (0.14, -0.18, 0.35), (0.14, -0.18, 1.35), (-0.14, -0.18, 1.35)], (0.76, 0.94, 0.24, 0.44))
# Symmetric head & bottom bounding elements (UV tucked in small corner [0.95, 0.99])
_add_quad([(0.10, 0.12, 1.45), (-0.10, 0.12, 1.45), (-0.10, 0.12, 1.80), (0.10, 0.12, 1.80)], (0.95, 0.99, 0.95, 0.99))
_add_quad([(0.10, 0.12, 0.00), (-0.10, 0.12, 0.00), (-0.10, 0.12, 0.25), (0.10, 0.12, 0.25)], (0.95, 0.99, 0.88, 0.92))

bm.normal_update()
ny_check = {
    "front": float(f_front.normal.y),
    "lat_r": float(f_lat_r.normal.y),
    "contour_r": float(f_contour_r.normal.y),
    "back": float(f_back.normal.y),
}

me = bpy.data.meshes.new("FrontFeatherMesh")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("FrontFeatherObj", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj

px = 256
def _s2l(v):
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

init_srgb = 0.16
img_bc = bpy.data.images.new("bc_init", width=px, height=px, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", [init_srgb, init_srgb, init_srgb, 1.0] * (px * px)))

img_hints = bpy.data.images.new("hints_diel", width=px, height=px, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.0, 0.55, 1.0, 1.0] * (px * px)))

res = bnb.aplicar_vista_frontal_pbr_nativo(
    cena, obj, img_bc, cfg["path_bc"], px, "lyra_front", cfg["path_front"],
    img_hints_valid=img_hints, tipo_item="personagem_humanoide",
)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "ny_check": ny_check,
    "res": res,
    "init_srgb_255": int(round(init_srgb * 255)),
}))
"""


@pytest.mark.blender
def test_blender_aplicar_vista_frontal_suprime_halo_e_preserva_lateral_ny050(tmp_path: Path) -> None:
    # Build 512x512 front cutout: transparent outside [64..447], 2px bright #EBEBEB halo on rim,
    # dark textured subject inside [66..445]
    sz = 512
    im_front = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    px_f = im_front.load()
    assert px_f is not None
    for y in range(64, 448):
        for x in range(64, 448):
            if x < 66 or x >= 446 or y < 66 or y >= 446:
                px_f[x, y] = (235, 235, 235, 255)
            else:
                checker = ((x // 16) + (y // 16)) % 2
                px_f[x, y] = (28, 72, 138, 255) if checker == 0 else (46, 102, 178, 255)
    path_front = tmp_path / "front_cutout.png"
    im_front.save(path_front, format="PNG")
    path_bc = tmp_path / "lyra_baseColor.png"

    dados = _rodar_blender(
        tmp_path,
        "front_feather",
        _BLENDER_FRONT_FEATHER_SCRIPT,
        {"path_front": str(path_front), "path_bc": str(path_bc)},
    )
    ny = dados["ny_check"]
    assert abs(ny["front"] - 1.0) < 1e-4
    assert abs(ny["lat_r"] - 0.50) < 1e-3
    assert abs(ny["contour_r"] - 1.0) < 1e-4
    assert abs(ny["back"] + 1.0) < 1e-4

    res = dados["res"]
    assert res["vista_front_aplicada"] is True and res["pixels_mesclados"] > 0
    assert path_bc.is_file()

    with Image.open(path_bc) as im_bc:
        rgb = im_bc.convert("RGB")
        w, h = rgb.size
        base_c = dados["init_srgb_255"]

        def _sample_uv_box(u0: float, u1: float, v0: float, v1: float) -> list[tuple[int, int, int]]:
            xs = range(int(u0 * w) + 2, int(u1 * w) - 1)
            ys = range(int((1.0 - v1) * h) + 2, int((1.0 - v0) * h) - 1)
            return [rgb.getpixel((x, y)) for y in ys for x in xs]

        def _mean_delta(samples: list[tuple[int, int, int]]) -> float:
            return sum(math.sqrt((r - base_c) ** 2 + (g - base_c) ** 2 + (b - base_c) ** 2) for r, g, b in samples) / len(samples)

        contour_px = _sample_uv_box(0.04, 0.18, 0.04, 0.18)
        front_px = _sample_uv_box(0.24, 0.44, 0.24, 0.44)
        lat_px = _sample_uv_box(0.50, 0.70, 0.24, 0.44)
        back_px = _sample_uv_box(0.76, 0.94, 0.24, 0.44)

    # 2px #EBEBEB (235) halo along contour is suppressed (nowhere near 235)
    assert max(max(c) for c in contour_px) <= 80, f"Halo leaked into contour: max={max(max(c) for c in contour_px)}"
    assert _mean_delta(contour_px) < 15.0

    # Crisp interior front projection: large shift + preserved texture modulation
    delta_front = _mean_delta(front_px)
    blue_vals = [b for _, _, b in front_px]
    assert delta_front >= 40.0
    assert (max(blue_vals) - min(blue_vals)) >= 12

    # Lateral ny=0.50 surface keeps delta >= 0.70 * front (ny=1.0) delta
    delta_lat = _mean_delta(lat_px)
    assert delta_lat >= 0.70 * delta_front, f"Lateral delta={delta_lat:.2f} < 0.70 * front={delta_front:.2f}"

    # Back face untouched
    assert _mean_delta(back_px) <= 2.0
