"""Torso sss. """

from __future__ import annotations

from array import array
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from blender import bake_pbr_sss
from tests.test_torso_decimate_front_feather_sss import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_torso_decimate_front_feather_sss import (
    _rodar_blender,
    _srgb_to_linear,
)

# =====================================================================
# Target 3: Semantic ORM + SSS (pure Python, Blender numpy, Cycles, budget)
# =====================================================================


def _construir_fixture_orm_sss(px: int = 32) -> tuple[array, array, array, array, dict[str, list[tuple[int, int, tuple[float, ...]]]]]:
    """Builds deterministic spatially-separated semantic test patches for refinar_orm_e_gerar_sss_buf."""
    n_px = px * px
    hints = array("f", [0.05, 0.50, 0.25, 1.0] * n_px)
    bc = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
    sem = array("f", [0.88, 0.0, 0.0, 0.0] * n_px)
    thick = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
    pontos: dict[str, list[tuple[int, int, tuple[float, ...]]]] = {
        "skin_thin": [],
        "skin_thick": [],
        "eyes": [],
        "lips": [],
        "hair": [],
        "hair_bright": [],
        "cloth": [],
        "metal_skin": [],
        "invalid_uv": [],
    }

    def _fill_block(x0: int, y0: int, bw_b: int, bh_b: int, tag: str, srgb: tuple[float, float, float], sem_rgba: tuple[float, float, float, float], met: float, rough_list: list[float], fw: float, tk_val: float) -> None:
        for dy in range(bh_b):
            for dx in range(bw_b):
                x, y = x0 + dx, y0 + dy
                off = (y * px + x) * 4
                r_c = rough_list[(dy * bw_b + dx) % len(rough_list)]
                hints[off : off + 4] = array("f", [met, r_c, fw, 1.0])
                bc[off : off + 4] = array("f", [_srgb_to_linear(srgb[0]), _srgb_to_linear(srgb[1]), _srgb_to_linear(srgb[2]), 1.0])
                sem[off : off + 4] = array("f", sem_rgba)
                thick[off : off + 4] = array("f", [tk_val, tk_val, tk_val, 1.0])
                if 1 <= dx <= bw_b - 2 and 1 <= dy <= bh_b - 2:
                    pontos[tag].append((x, y, (met, r_c, fw)))

    _fill_block(0, 0, 5, 5, "skin_thin", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.25, [0.15, 0.68, 0.90], 0.20, 0.12)
    _fill_block(7, 0, 5, 5, "skin_thick", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.10, [0.62, 0.68, 0.76], 0.40, 0.88)
    _fill_block(16, 0, 5, 5, "eyes", (0.92, 0.94, 0.96), (0.90, 0.85, 1.0, 1.0), 0.20, [0.02, 0.15, 0.75], 0.30, 0.20)
    _fill_block(24, 0, 5, 5, "lips", (0.70, 0.30, 0.30), (0.90, 0.50, 1.0, 1.0), 0.10, [0.10, 0.40, 0.75], 0.20, 0.25)
    _fill_block(0, 16, 5, 5, "hair", (0.15, 0.14, 0.18), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.76, 0.90], 0.15, 0.20)
    _fill_block(8, 16, 5, 5, "hair_bright", (0.90, 0.90, 0.90), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.50, 0.80], 0.35, 0.20)
    _fill_block(16, 16, 5, 5, "cloth", (0.15, 0.25, 0.55), (0.45, 0.0, 0.0, 1.0), 0.10, [0.30, 0.86, 0.98], 0.10, 0.20)
    _fill_block(24, 16, 5, 5, "metal_skin", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.65, [0.31, 0.62, 0.88], 0.40, 0.20)
    _fill_block(0, 24, 5, 5, "invalid_uv", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 0.0), 0.12, [0.33, 0.61, 0.77], 0.20, 0.20)
    return hints, bc, sem, thick, pontos


def _verificar_contrato_orm_sss(hints_out: Any, sss_buf: Any, info: dict[str, Any], pontos: dict[str, list[tuple[int, int, tuple[float, ...]]]], px: int = 32) -> None:
    assert info["aplicado"] is True and info["sss_gerado"] is True
    assert info["pixels_pele"] == 50 and info["pixels_olhos"] == 25 and info["pixels_labios"] == 25
    assert info["pixels_cabelo"] == 25 and info["pixels_tecido"] == 25

    def _h(x: int, y: int) -> tuple[float, float, float]:
        o = (y * px + x) * 4
        return float(hints_out[o]), float(hints_out[o + 1]), float(hints_out[o + 2])

    def _sss(x: int, y: int) -> float:
        return float(sss_buf[(y * px + x) * 4])

    eps = 1e-5
    for x, y, _ in pontos["skin_thin"] + pontos["skin_thick"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.62 - eps) <= rgh <= (0.76 + eps) and fw >= 1.0
        assert _sss(x, y) > 0.20

    # Thin skin SSS exceeds thick skin SSS
    cx_t, cy_t, _ = pontos["skin_thin"][len(pontos["skin_thin"]) // 2]
    cx_k, cy_k, _ = pontos["skin_thick"][len(pontos["skin_thick"]) // 2]
    assert _sss(cx_t, cy_t) > _sss(cx_k, cy_k) + 0.15

    for x, y, _ in pontos["eyes"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.10 - eps) <= rgh <= (0.22 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, _ in pontos["lips"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.34 - eps) <= rgh <= (0.46 + eps) and fw >= 1.0
        assert _sss(x, y) > 0.20

    for x, y, _ in pontos["hair"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.72 - eps) <= rgh <= (0.85 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, orig in pontos["hair_bright"]:
        met, rgh, fw = _h(x, y)
        assert abs(met - orig[0]) < 1e-5 and abs(rgh - orig[1]) < 1e-5 and abs(fw - orig[2]) < 1e-5

    for x, y, _ in pontos["cloth"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.82 - eps) <= rgh <= (0.95 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, orig in pontos["metal_skin"] + pontos["invalid_uv"]:
        met, rgh, fw = _h(x, y)
        assert abs(met - orig[0]) < 1e-5 and abs(rgh - orig[1]) < 1e-5 and abs(fw - orig[2]) < 1e-5
        assert _sss(x, y) == 0.0


def test_refinar_orm_e_gerar_sss_buf_pure_python_e_limiar() -> None:
    assert bake_pbr_sss.np is None, ".venv test expects pure-Python path without numpy"
    hints, bc, sem, thick, pontos = _construir_fixture_orm_sss(32)
    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(hints, bc, sem, thick, 32, 32, 32, 32, bc_linear=True)
    _verificar_contrato_orm_sss(hints, sss_buf, info, pontos, 32)

    # Exact sss_gerado threshold: skin_frac >= 0.015 on 20x20 (400 valid UV pixels)
    for n_skin, expected_sss in ((5, False), (6, True)):
        n_px = 20 * 20
        h_t = array("f", [0.0, 0.5, 1.0, 1.0] * n_px)
        b_t = array("f", [_srgb_to_linear(0.15), _srgb_to_linear(0.25), _srgb_to_linear(0.55), 1.0] * n_px)
        s_t = array("f", [0.45, 0.0, 0.0, 1.0] * n_px)
        for i in range(n_skin):
            o = i * 4
            b_t[o : o + 4] = array("f", [_srgb_to_linear(0.78), _srgb_to_linear(0.56), _srgb_to_linear(0.45), 1.0])
            s_t[o : o + 4] = array("f", [0.50, 0.0, 0.0, 1.0])
        _, inf_t = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(h_t, b_t, s_t, None, 20, 20, 20, 20, bc_linear=True)
        assert inf_t["sss_gerado"] is expected_sss


_BLENDER_SSS_SCRIPT = """
import json, math, os, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_sss as bsss, bake_pbr_config as bcfg, postprocess

def _s2l(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

# 1. Parity check of numpy path inside Blender
px = 32
n_px = px * px
h_np = array("f", [0.05, 0.50, 0.25, 1.0] * n_px)
bc_np = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
sem_np = array("f", [0.88, 0.0, 0.0, 0.0] * n_px)
tk_np = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)

def _fill(x0, y0, bw_b, bh_b, srgb, sem_rgba, met, rlist, fw, tk_v):
    for dy in range(bh_b):
        for dx in range(bw_b):
            o = ((y0 + dy) * px + (x0 + dx)) * 4
            rc = rlist[(dy * bw_b + dx) % len(rlist)]
            h_np[o : o + 4] = array("f", [met, rc, fw, 1.0])
            bc_np[o : o + 4] = array("f", [_s2l(srgb[0]), _s2l(srgb[1]), _s2l(srgb[2]), 1.0])
            sem_np[o : o + 4] = array("f", sem_rgba)
            tk_np[o : o + 4] = array("f", [tk_v, tk_v, tk_v, 1.0])

_fill(0, 0, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.25, [0.15, 0.68, 0.90], 0.20, 0.12)
_fill(7, 0, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.10, [0.62, 0.68, 0.76], 0.40, 0.88)
_fill(16, 0, 5, 5, (0.92, 0.94, 0.96), (0.90, 0.85, 1.0, 1.0), 0.20, [0.02, 0.15, 0.75], 0.30, 0.20)
_fill(24, 0, 5, 5, (0.70, 0.30, 0.30), (0.90, 0.50, 1.0, 1.0), 0.10, [0.10, 0.40, 0.75], 0.20, 0.25)
_fill(0, 16, 5, 5, (0.15, 0.14, 0.18), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.76, 0.90], 0.15, 0.20)
_fill(8, 16, 5, 5, (0.90, 0.90, 0.90), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.50, 0.80], 0.35, 0.20)
_fill(16, 16, 5, 5, (0.15, 0.25, 0.55), (0.45, 0.0, 0.0, 1.0), 0.10, [0.30, 0.86, 0.98], 0.10, 0.20)
_fill(24, 16, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.65, [0.31, 0.62, 0.88], 0.40, 0.20)
_fill(0, 24, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 0.0), 0.12, [0.33, 0.61, 0.77], 0.20, 0.20)

sss_np, info_np = bsss.refinar_orm_e_gerar_sss_buf(h_np, bc_np, sem_np, tk_np, px, px, px, px, bc_linear=True)
th_checks = []
for n_s in (5, 6):
    ht = array("f", [0.0, 0.5, 1.0, 1.0] * 400)
    bt = array("f", [_s2l(0.15), _s2l(0.25), _s2l(0.55), 1.0] * 400)
    st = array("f", [0.45, 0.0, 0.0, 1.0] * 400)
    for i in range(n_s):
        bt[i * 4 : i * 4 + 4] = array("f", [_s2l(0.78), _s2l(0.56), _s2l(0.45), 1.0])
        st[i * 4 : i * 4 + 4] = array("f", [0.50, 0.0, 0.0, 1.0])
    _, inf = bsss.refinar_orm_e_gerar_sss_buf(ht, bt, st, None, 20, 20, 20, 20, bc_linear=True)
    th_checks.append(bool(inf["sss_gerado"]))

# 2. Full Blender integration test of aplicar_orm_semantico_e_sss
postprocess.limpar_cena()
cena = bpy.context.scene
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_subdiv_box(min_xyz, max_xyz, cuts, uv_quad):
    ret = bmesh.ops.create_cube(bm, size=1.0)
    verts = ret["verts"]
    faces = list({f for v in verts for f in v.link_faces})
    edges = list({e for f in faces for e in f.edges})
    cx = 0.5 * (min_xyz[0] + max_xyz[0])
    cy = 0.5 * (min_xyz[1] + max_xyz[1])
    cz = 0.5 * (min_xyz[2] + max_xyz[2])
    sx = max_xyz[0] - min_xyz[0]
    sy = max_xyz[1] - min_xyz[1]
    sz = max_xyz[2] - min_xyz[2]
    for v in verts:
        v.co = (v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz)
    sub = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)
    all_faces = list({g for g in sub["geom"] if isinstance(g, bmesh.types.BMFace)} | set(faces))
    u0, u1, v0, v1 = uv_quad
    for f in all_faces:
        if not f.is_valid:
            continue
        for lp in f.loops:
            # Map face local coords cleanly inside its UV quadrant
            fx = (lp.vert.co.x - min_xyz[0]) / max(sx, 1e-6)
            fz = (lp.vert.co.z - min_xyz[2]) / max(sz, 1e-6)
            fy = (lp.vert.co.y - min_xyz[1]) / max(sy, 1e-6)
            uu = u0 + (0.65 * fx + 0.35 * fy) * (u1 - u0)
            vv = v0 + (0.65 * fz + 0.35 * fy) * (v1 - v0)
            lp[uv_lay].uv = (max(u0, min(u1, uu)), max(v0, min(v1, vv)))

# Lower cloth band (z=0..0.75) in UV [0.05, 0.42] x [0.05, 0.42]
_add_subdiv_box((-0.22, -0.18, 0.00), (0.22, 0.18, 0.75), cuts=4, uv_quad=(0.05, 0.42, 0.05, 0.42))
# Thick skin torso/head (z=0.75..1.80, thickness 0.36 > 2*0.135) in UV [0.55, 0.92] x [0.05, 0.42]
_add_subdiv_box((-0.20, -0.18, 0.75), (0.20, 0.18, 1.80), cuts=4, uv_quad=(0.55, 0.92, 0.05, 0.42))
# Thin skin ear slab (y thickness = 0.018 << 0.135) in UV [0.05, 0.42] x [0.55, 0.92]
_add_subdiv_box((0.22, -0.009, 1.44), (0.29, 0.009, 1.66), cuts=4, uv_quad=(0.05, 0.42, 0.55, 0.92))

bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
me = bpy.data.meshes.new("HumanSssMesh")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("HumanSssObj", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj

px_sub = 192
skin_lin = (_s2l(0.78), _s2l(0.56), _s2l(0.45), 1.0)
cloth_lin = (_s2l(0.15), _s2l(0.25), _s2l(0.55), 1.0)
img_bc = bpy.data.images.new("hum_bc", width=px_sub, height=px_sub, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
bc_pix = array("f", list(cloth_lin) * (px_sub * px_sub))
for y in range(px_sub):
    for x in range(px_sub):
        if x >= px_sub // 2 or y >= px_sub // 2:
            o = (y * px_sub + x) * 4
            bc_pix[o : o + 4] = array("f", skin_lin)
img_bc.pixels.foreach_set(bc_pix)

img_hints = bpy.data.images.new("hum_hints", width=px_sub, height=px_sub, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.10, 0.50, 1.0, 1.0] * (px_sub * px_sub)))

info_elmo = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["skip_dir"], "lyra_elmo", px_sub,
    tipo_item="personagem_humanoide", elmo_fechado=True,
)
info_prop = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["skip_dir"], "lyra_prop", px_sub,
    tipo_item="prop_estatico",
)
info_ok = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["out_dir"], "lyra_sss_ok", px_sub,
    tipo_item="personagem_humanoide",
)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "np_loaded": bsss.np is not None,
    "np_hints": list(h_np),
    "np_sss": list(sss_np),
    "np_info": info_np,
    "th_checks": th_checks,
    "poly_count": len(obj.data.polygons),
    "info_elmo": info_elmo,
    "info_prop": info_prop,
    "info_ok": info_ok,
}))
"""


@pytest.mark.blender
def test_blender_refinar_orm_numpy_e_aplicar_orm_semantico_sss(tmp_path: Path) -> None:
    out_dir = tmp_path / "sss_out"
    skip_dir = tmp_path / "sss_skip"
    out_dir.mkdir()
    skip_dir.mkdir()
    dados = _rodar_blender(
        tmp_path,
        "orm_sss",
        _BLENDER_SSS_SCRIPT,
        {"out_dir": str(out_dir), "skip_dir": str(skip_dir)},
    )
    assert dados["np_loaded"] is True
    _, _, _, _, pontos = _construir_fixture_orm_sss(32)
    _verificar_contrato_orm_sss(dados["np_hints"], dados["np_sss"], dados["np_info"], pontos, 32)
    assert dados["th_checks"] == [False, True]

    assert dados["poly_count"] >= 400
    assert dados["info_elmo"]["sss_gerado"] is False and dados["info_elmo"]["aplicado"] is False
    assert dados["info_prop"]["sss_gerado"] is False and dados["info_prop"]["aplicado"] is False
    assert not (skip_dir / "lyra_elmo_sss.png").exists()
    assert not (skip_dir / "lyra_prop_sss.png").exists()

    info_ok = dados["info_ok"]
    assert info_ok["aplicado"] is True and info_ok["sss_gerado"] is True
    sss_path = out_dir / "lyra_sss_ok_sss.png"
    assert sss_path.is_file() and info_ok["caminho"] == "lyra_sss_ok_sss.png"

    with Image.open(sss_path) as im_sss:
        w, h = im_sss.size
        assert w == h and w > 0 and (w & (w - 1)) == 0, f"SSS size must be POT, got {(w, h)}"
        assert w == 128, f"Expected px_sub=192 clamped down to POT 128, got {w}"
        gray = im_sss.convert("L")

        def _mean_quad(u0: float, u1: float, v0: float, v1: float) -> float:
            xs = range(int(u0 * w) + 4, int(u1 * w) - 4)
            ys = range(int((1.0 - v1) * h) + 4, int((1.0 - v0) * h) - 4)
            vals = [gray.getpixel((x, y)) / 255.0 for y in ys for x in xs]
            return sum(vals) / len(vals)

        cloth_sss = _mean_quad(0.05, 0.42, 0.05, 0.42)
        torso_sss = _mean_quad(0.55, 0.92, 0.05, 0.42)
        ear_sss = _mean_quad(0.05, 0.42, 0.55, 0.92)

    assert cloth_sss <= 0.02, f"Cloth should have ~0 SSS, got {cloth_sss:.4f}"
    assert torso_sss >= 0.25, f"Thick skin torso should have nonzero SSS, got {torso_sss:.4f}"
    assert ear_sss > torso_sss + 0.12, f"Thin ear slab ({ear_sss:.4f}) must exceed thick torso ({torso_sss:.4f})"
