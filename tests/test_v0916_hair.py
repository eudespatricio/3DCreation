"""V0916 hair. """

from __future__ import annotations

import types
from array import array
from pathlib import Path

import bake_pbr_bleed_pele
import bake_pbr_nativo_back
import bake_pbr_sss
import pytest
from PIL import Image, ImageDraw

from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    _rodar_blender_script,
)

# ------------------------------------------------------------------ 3. sRGB Segmentation & Shadow-Preserving Blend


def _buf_solid_block_setup(px: int = 32) -> tuple[array, array, array]:
    hints = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
    bc = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
    sem = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
    return hints, bc, sem


def _pintar_faixa(
    bc: array, sem: array, px: int, y0: int, y1: int, rgb: tuple[float, float, float], sem_rgba: tuple[float, float, float, float]
) -> None:
    for y in range(y0, y1):
        for x in range(px):
            o = (y * px + x) * 4
            bc[o], bc[o + 1], bc[o + 2], bc[o + 3] = rgb[0], rgb[1], rgb[2], 1.0
            sem[o], sem[o + 1], sem[o + 2], sem[o + 3] = sem_rgba


def test_contract3_srgb_segmentation_and_dark_skin_guard_pure_py() -> None:
    px = 32
    # Case 1: Fair skin + dark chestnut hair + dark brown shorts with >= 4px non-UV spacers
    hints, bc, sem = _buf_solid_block_setup(px)
    _pintar_faixa(bc, sem, px, 0, 8, (0.78, 0.63, 0.55), (0.90, 0.0, 1.0, 1.0))  # fair face skin
    _pintar_faixa(bc, sem, px, 12, 20, (0.16, 0.11, 0.09), (0.90, 0.0, 1.0, 1.0))  # dark chestnut hair
    _pintar_faixa(bc, sem, px, 24, 32, (0.27, 0.21, 0.15), (0.48, 0.0, 0.0, 1.0))  # dark brown shorts

    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(
        hints, bc, sem, None, px, px, px, px, bc_linear=False
    )
    assert info["aplicado"] is True
    assert info["pixels_cabelo"] == 8 * px
    assert info["pixels_tecido"] == 8 * px
    assert info["pixels_pele"] == 8 * px

    # Verify metallic, roughness, and SSS values in interior rows of each band
    eps = 1e-5
    for x in range(4, px - 4):
        o_skin = (4 * px + x) * 4
        assert hints[o_skin] == 0.0 and (0.62 - eps) <= hints[o_skin + 1] <= (0.76 + eps)
        assert sss_buf[o_skin] > 0.2

        o_hair = (16 * px + x) * 4
        assert hints[o_hair] == 0.0 and (0.72 - eps) <= hints[o_hair + 1] <= (0.85 + eps)
        assert sss_buf[o_hair] == 0.0

        o_cloth = (28 * px + x) * 4
        assert hints[o_cloth] == 0.0 and (0.82 - eps) <= hints[o_cloth + 1] <= (0.95 + eps)
        assert sss_buf[o_cloth] == 0.0

    # Case 2: Fitzpatrick V-VI adaptive dark-skin guard: face + body dark skin stay skin with SSS > 0.2
    hints_d, bc_d, sem_d = _buf_solid_block_setup(px)
    _pintar_faixa(bc_d, sem_d, px, 2, 12, (0.32, 0.22, 0.16), (0.90, 0.0, 1.0, 1.0))  # dark face skin
    _pintar_faixa(bc_d, sem_d, px, 16, 28, (0.32, 0.22, 0.16), (0.50, 0.0, 0.0, 1.0))  # dark body skin

    sss_d, info_d = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(
        hints_d, bc_d, sem_d, None, px, px, px, px, bc_linear=False
    )
    assert info_d["pixels_cabelo"] == 0
    assert info_d["pixels_tecido"] == 0
    assert info_d["pixels_pele"] == 22 * px
    assert sss_d[(7 * px + 16) * 4] > 0.2
    assert sss_d[(22 * px + 16) * 4] > 0.2


def test_contract3_imagem_bc_pixels_lineares_and_mesclar_vista_pure_py() -> None:
    # _imagem_bc_pixels_lineares checks source/filepath vs colorspace
    img_file_srgb = types.SimpleNamespace(
        source="FILE", filepath="/tmp/a.png", colorspace_settings=types.SimpleNamespace(name="sRGB")
    )
    img_gen_srgb = types.SimpleNamespace(
        source="GENERATED", filepath="", colorspace_settings=types.SimpleNamespace(name="sRGB")
    )
    img_file_noncolor = types.SimpleNamespace(
        source="FILE", filepath="/tmp/b.png", colorspace_settings=types.SimpleNamespace(name="Non-Color")
    )
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_file_srgb) is False
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_gen_srgb) is True
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_file_noncolor) is True

    # _mesclar_vista_buffers (pure-Python path): shadow preservation at gain > 1.0 & darkening at gain < 1.0
    px = 16
    n_px = px * px
    bc_buf = array("f", [0.85, 0.70, 0.60, 1.0] * n_px)
    vw_buf = array("f", [0.68, 0.56, 0.48, 1.0] * n_px)
    w_buf = array("f", [1.0, 0.0, 0.0, 1.0] * n_px)
    # Put deep shadow pixels at row 0..3 (<= 0.12 sRGB / lum < 0.02 linear)
    for idx in range(0, 4 * px):
        o = idx * 4
        bc_buf[o], bc_buf[o + 1], bc_buf[o + 2] = 0.10, 0.10, 0.10
        vw_buf[o], vw_buf[o + 1], vw_buf[o + 2] = 0.10, 0.10, 0.10
    # Put midtone skin pixel at row 8, col 8
    mid_o = (8 * px + 8) * 4
    vw_mid_orig = (vw_buf[mid_o], vw_buf[mid_o + 1], vw_buf[mid_o + 2])

    gain_hi, n_hi = bake_pbr_nativo_back._mesclar_vista_buffers(
        bc_buf, vw_buf, w_buf, px, peso_max=1.0, valid_hints=[True] * n_px
    )
    assert gain_hi > 1.05 and n_hi == n_px
    # Shadow pixel remains un-lifted (< 0.005 of original vw)
    assert abs(bc_buf[0] - 0.10) < 0.005
    assert abs(bc_buf[1] - 0.10) < 0.005
    assert abs(bc_buf[2] - 0.10) < 0.005
    # Midtone skin scales up by gain
    assert bc_buf[mid_o] > vw_mid_orig[0] + 0.03

    # Darker bc -> gain < 1.0 darkens toward bc
    bc_dark = array("f", [0.40, 0.32, 0.28, 1.0] * n_px)
    vw_bright = array("f", [0.75, 0.65, 0.58, 1.0] * n_px)
    gain_lo, _ = bake_pbr_nativo_back._mesclar_vista_buffers(
        bc_dark, vw_bright, w_buf, px, peso_max=1.0, valid_hints=[True] * n_px
    )
    assert gain_lo < 0.90
    assert bc_dark[mid_o] < vw_bright[mid_o] - 0.05


_BLENDER_SSS_AND_BLEND_SCRIPT = r"""
import json, math, sys
from array import array
from pathlib import Path
import bpy, bmesh

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_bleed_pele as bleed
import bake_pbr_nativo_back as bnb_back
import bake_pbr_sss as bsss
import postprocess

assert bsss.np is not None and bnb_back.np is not None

out = {}

# 1. NumPy refinar_orm_e_gerar_sss_buf (fair+hair+shorts & dark-skin guard)
px = 32
hints = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
bc = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
sem = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
for y in range(px):
    for x in range(px):
        o = (y * px + x) * 4
        if 0 <= y < 8:
            bc[o:o+4] = array("f", [0.78, 0.63, 0.55, 1.0])
            sem[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 12 <= y < 20:
            bc[o:o+4] = array("f", [0.16, 0.11, 0.09, 1.0])
            sem[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 24 <= y < 32:
            bc[o:o+4] = array("f", [0.27, 0.21, 0.15, 1.0])
            sem[o:o+4] = array("f", [0.48, 0.0, 0.0, 1.0])

sss_np, info_np = bsss.refinar_orm_e_gerar_sss_buf(hints, bc, sem, None, px, px, px, px, bc_linear=False)
out["np_seg"] = {
    "info": info_np,
    "hair_met": hints[(16 * px + 16) * 4],
    "hair_rough": hints[(16 * px + 16) * 4 + 1],
    "hair_sss": sss_np[(16 * px + 16) * 4],
    "cloth_met": hints[(28 * px + 16) * 4],
    "cloth_rough": hints[(28 * px + 16) * 4 + 1],
    "cloth_sss": sss_np[(28 * px + 16) * 4],
    "skin_sss": sss_np[(4 * px + 16) * 4],
}

hints_d = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
bc_d = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
sem_d = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
for y in range(px):
    for x in range(px):
        o = (y * px + x) * 4
        if 2 <= y < 12:
            bc_d[o:o+4] = array("f", [0.32, 0.22, 0.16, 1.0])
            sem_d[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 16 <= y < 28:
            bc_d[o:o+4] = array("f", [0.32, 0.22, 0.16, 1.0])
            sem_d[o:o+4] = array("f", [0.50, 0.0, 0.0, 1.0])
sss_d_np, info_d_np = bsss.refinar_orm_e_gerar_sss_buf(hints_d, bc_d, sem_d, None, px, px, px, px, bc_linear=False)
out["np_dark_skin"] = {
    "info": info_d_np,
    "face_sss": sss_d_np[(7 * px + 16) * 4],
    "body_sss": sss_d_np[(22 * px + 16) * 4],
}

# 2. NumPy _mesclar_vista_buffers
px_m = 16
n_m = px_m * px_m
bc_m = array("f", [0.85, 0.70, 0.60, 1.0] * n_m)
vw_m = array("f", [0.68, 0.56, 0.48, 1.0] * n_m)
w_m = array("f", [1.0, 0.0, 0.0, 1.0] * n_m)
for idx in range(0, 4 * px_m):
    o = idx * 4
    bc_m[o:o+3] = array("f", [0.10, 0.10, 0.10])
    vw_m[o:o+3] = array("f", [0.10, 0.10, 0.10])
gain_hi, _ = bnb_back._mesclar_vista_buffers(bc_m, vw_m, w_m, px_m, peso_max=1.0, valid_hints=[True] * n_m)

bc_lo = array("f", [0.40, 0.32, 0.28, 1.0] * n_m)
vw_lo = array("f", [0.75, 0.65, 0.58, 1.0] * n_m)
gain_lo, _ = bnb_back._mesclar_vista_buffers(bc_lo, vw_lo, w_m, px_m, peso_max=1.0, valid_hints=[True] * n_m)
out["np_blend"] = {
    "gain_hi": gain_hi,
    "shadow_r": bc_m[0],
    "mid_r": bc_m[(8 * px_m + 8) * 4],
    "mid_orig_r": vw_m[(8 * px_m + 8) * 4],
    "gain_lo": gain_lo,
    "lo_mid_r": bc_lo[(8 * px_m + 8) * 4],
    "lo_orig_r": vw_lo[(8 * px_m + 8) * 4],
}

# 3. Real Blender FILE-backed sRGB vs GENERATED image + full aplicar_orm_semantico_e_sss
postprocess.limpar_cena()
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
obj.name = "humanoide_sss_test"
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=8, use_grid_fill=True)
bmesh.ops.triangulate(bm, faces=list(bm.faces))
for v in bm.verts:
    v.co.x *= 0.36
    v.co.y *= 0.24
    v.co.z = (v.co.z + 0.5) * 1.74
bm.normal_update()
uv_lay = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
for f in bm.faces:
    cz = f.calc_center_median().z / 1.74
    ny = f.normal.y
    for lp in f.loops:
        co = lp.vert.co
        tx = max(0.05, min(0.95, (co.x + 0.18) / 0.36))
        tz = max(0.05, min(0.95, co.z / 1.74))
        if cz >= 0.78 and ny >= -0.1:
            # Quadrant top-left: face skin
            lp[uv_lay].uv = (0.05 + tx * 0.40, 0.55 + (tz - 0.78) / 0.22 * 0.40)
        elif cz >= 0.78 and ny < -0.1:
            # Quadrant top-right: dark chestnut hair (back of head)
            lp[uv_lay].uv = (0.55 + tx * 0.40, 0.55 + (tz - 0.78) / 0.22 * 0.40)
        else:
            # Bottom half: dark brown shorts/body
            lp[uv_lay].uv = (0.05 + tx * 0.90, 0.05 + min(1.0, tz / 0.78) * 0.40)
bm.to_mesh(obj.data)
bm.free()
obj.data.update()

img_bc_file = bpy.data.images.load(cfg["bc_png"])
img_bc_file.colorspace_settings.name = "sRGB"
img_bc_gen = bpy.data.images.new("gen_img", width=16, height=16, alpha=False)
img_bc_gen.colorspace_settings.name = "sRGB"
out["is_lin_file_srgb"] = bleed._imagem_bc_pixels_lineares(img_bc_file)
out["is_lin_gen_srgb"] = bleed._imagem_bc_pixels_lineares(img_bc_gen)

px_sub = 64
img_hints = bpy.data.images.new("hints_tmp", width=px_sub, height=px_sub, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.0, 0.5, 1.0, 1.0] * (px_sub * px_sub)))

info_full = bsss.aplicar_orm_semantico_e_sss(
    bpy.context.scene,
    obj,
    img_hints,
    img_bc_file,
    cfg["saida_dir"],
    "hero_sss",
    px_sub,
    tipo_item="personagem_humanoide",
)
sss_path = Path(cfg["saida_dir"]) / str(info_full.get("caminho", ""))
hair_sss_val = None
if sss_path.is_file():
    im_s = bpy.data.images.load(str(sss_path))
    sw, sh = im_s.size
    buf_s = list(im_s.pixels)
    # Interior of hair quadrant: u in [0.65, 0.85], v in [0.65, 0.85]
    vals = []
    for py in range(int(sh * 0.65), int(sh * 0.85)):
        for px_i in range(int(sw * 0.65), int(sw * 0.85)):
            vals.append(buf_s[(py * sw + px_i) * 4])
    hair_sss_val = max(vals) if vals else None
out["blender_full"] = {"info": info_full, "hair_sss_max": hair_sss_val}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract3_blender_numpy_and_file_srgb_sss(tmp_path: Path) -> None:
    # Build 64x64 sRGB PNG matching the 3 UV regions of the Blender humanoid mesh:
    # PIL y=0 is top (v=1.0); UV v >= 0.55 maps to y < 0.45*64 = 28
    w, h = 64, 64
    bc_im = Image.new("RGB", (w, h), (int(round(0.27 * 255)), int(round(0.21 * 255)), int(round(0.15 * 255))))
    draw = ImageDraw.Draw(bc_im)
    # Top-left (u in [0, 0.5], v in [0.5, 1.0] -> x < 32, y < 32): fair skin
    draw.rectangle((0, 0, 31, 31), fill=(int(round(0.78 * 255)), int(round(0.63 * 255)), int(round(0.55 * 255))))
    # Top-right (u in [0.5, 1.0], v in [0.5, 1.0] -> x >= 32, y < 32): dark chestnut hair
    draw.rectangle((32, 0, 63, 31), fill=(int(round(0.16 * 255)), int(round(0.11 * 255)), int(round(0.09 * 255))))
    bc_png = tmp_path / "hero_baseColor.png"
    bc_im.save(bc_png, format="PNG")
    saida_dir = tmp_path / "out_sss"
    saida_dir.mkdir()

    report = _rodar_blender_script(
        tmp_path,
        _BLENDER_SSS_AND_BLEND_SCRIPT,
        {"bc_png": str(bc_png), "saida_dir": str(saida_dir)},
    )

    seg = report["np_seg"]
    assert seg["info"]["pixels_cabelo"] > 0
    assert seg["info"]["pixels_tecido"] > 0
    assert seg["info"]["pixels_pele"] > 0
    eps = 1e-5
    assert seg["hair_met"] == 0.0 and (0.72 - eps) <= seg["hair_rough"] <= (0.85 + eps) and seg["hair_sss"] == 0.0
    assert seg["cloth_met"] == 0.0 and (0.82 - eps) <= seg["cloth_rough"] <= (0.95 + eps) and seg["cloth_sss"] == 0.0
    assert seg["skin_sss"] > 0.2

    ds = report["np_dark_skin"]
    assert ds["info"]["pixels_cabelo"] == 0
    assert ds["info"]["pixels_tecido"] == 0
    assert ds["info"]["pixels_pele"] > 0
    assert ds["face_sss"] > 0.2 and ds["body_sss"] > 0.2

    bl = report["np_blend"]
    assert bl["gain_hi"] > 1.05
    assert abs(bl["shadow_r"] - 0.10) < 0.005
    assert bl["mid_r"] > bl["mid_orig_r"] + 0.03
    assert bl["gain_lo"] < 0.90
    assert bl["lo_mid_r"] < bl["lo_orig_r"] - 0.05

    assert report["is_lin_file_srgb"] is False
    assert report["is_lin_gen_srgb"] is True

    bf = report["blender_full"]["info"]
    assert bf["aplicado"] is True
    assert bf["pixels_cabelo"] > 0
    assert bf["pixels_tecido"] > 0
    assert bf["pixels_pele"] > 0
    assert bf["sss_gerado"] is True
    assert report["blender_full"]["hair_sss_max"] == 0.0
