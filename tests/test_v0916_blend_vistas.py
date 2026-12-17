"""V0916 blend vistas. """

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tests.test_v0916_face_4dof_and_normal_weld_fixes import (
    BLENDER_DIR,
    _python_com_numpy,
    _rodar_blender,
)
from tests.test_v0916_face_4dof_and_normal_weld_fixes import (
    _isolar_ambiente as _isolar_ambiente,
)

_SCRIPT_EXEC_MULTIVIEW_BACK = r"""
import os
import bake_pbr

def _criar_malha_nativa(nome, img_nat):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=2, use_grid_fill=True)
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        fy = f.calc_center_median().y
        u0, u1 = (0.05, 0.45) if fy >= 0.0 else (0.55, 0.95)
        for lp in f.loops:
            co = lp.vert.co
            lp[uv_lay].uv = (u0 + (u1 - u0) * (co.x + 0.5), 0.10 + 0.80 * (co.z + 0.5))
    mesh = bpy.data.meshes.new(f"{nome}_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    cena.collection.objects.link(obj)

    mat = bpy.data.materials.new(f"{nome}_mat")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img_nat
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    obj.data.materials.append(mat)
    return obj

px_nat = 64
img_nat = bpy.data.images.new("nat_teal", width=px_nat, height=px_nat, alpha=False)
img_nat.colorspace_settings.name = "sRGB"
# Uniform dark teal (0.12, 0.35, 0.45)
img_nat.pixels.foreach_set(array("f", [0.12, 0.35, 0.45, 1.0] * (px_nat * px_nat)))

noop_dec = lambda _o, _lim: None
noop_rep = lambda _o: {"aplicado": False}
noop_sm = lambda o: postprocess.suavizar_por_angulo(o)
noop_uv = lambda _o: "uv_existente"

resultados = {}
for tag, tipo_item, mv_back in (
    ("hum_mv_on", "personagem_humanoide", True),
    ("hum_mv_off", "personagem_humanoide", False),
    ("armor_mv_on", "armadura_torso", True),
):
    out_dir = os.path.join(cfg["out_root"], tag)
    obj = _criar_malha_nativa(f"obj_{tag}", img_nat)
    info = bake_pbr.executar_bake_high_low(
        obj, out_dir, tag, 128, 5000,
        noop_rep, noop_dec, noop_sm, noop_uv,
        proteger_superficie=(tipo_item == "personagem_humanoide"),
        vistas_ortograficas={"back": cfg["back_png"]},
        tipo_item=tipo_item,
        multiview_back_nativo=mv_back,
    )
    bc_rel = next(a["caminho"] for a in info["arquivos_textura"] if a["papel"] == "textura")
    resultados[tag] = {
        "vista_back_nativo": info["bake"]["vista_back_nativo"],
        "bc_path": os.path.join(out_dir, bc_rel),
    }

Path(cfg["out_json"]).write_text(json.dumps(resultados), encoding="utf-8")
"""


@pytest.mark.blender
def test_bake_pbr_exec_multiview_back_nativo_skip_e_fallback(tmp_path: Path) -> None:
    back_png = tmp_path / "back_orange.png"
    im_b = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(im_b).rectangle((10, 10, 117, 117), fill=(245, 90, 20, 255))
    im_b.save(back_png)

    out_root = tmp_path / "bakes"
    dados = _rodar_blender(
        tmp_path,
        "exec_mv_back",
        _SCRIPT_EXEC_MULTIVIEW_BACK,
        {"back_png": str(back_png), "out_root": str(out_root)},
    )

    def _mean_back_tile(bc_path: str) -> tuple[float, float, float]:
        with Image.open(bc_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            rs, gs, bs = [], [], []
            for y in range(int(h * 0.25), int(h * 0.75)):
                for x in range(int(w * 0.65), int(w * 0.85)):
                    r, g, b = rgb.getpixel((x, y))
                    rs.append(r / 255.0)
                    gs.append(g / 255.0)
                    bs.append(b / 255.0)
            return sum(rs) / len(rs), sum(gs) / len(gs), sum(bs) / len(bs)

    # 1) Humanoide + multiview_back_nativo=True -> skip back projection, retain native teal
    v_skip = dados["hum_mv_on"]["vista_back_nativo"]
    assert v_skip["vista_back_aplicada"] is False
    assert v_skip["motivo"] == "nativo_multiview_back_trellis"
    r_s, _g_s, b_s = _mean_back_tile(dados["hum_mv_on"]["bc_path"])
    assert r_s < 0.30 and b_s > r_s

    # 2) Humanoide + multiview_back_nativo=False -> back projection runs, turns orange
    assert dados["hum_mv_off"]["vista_back_nativo"]["vista_back_aplicada"] is True
    r_o, _g_o, b_o = _mean_back_tile(dados["hum_mv_off"]["bc_path"])
    assert r_o > 0.55 and r_o > b_o

    # 3) Hard-surface + multiview_back_nativo=True -> back projection still runs
    assert dados["armor_mv_on"]["vista_back_nativo"]["vista_back_aplicada"] is True
    r_a, _g_a, b_a = _mean_back_tile(dados["armor_mv_on"]["bc_path"])
    assert r_a > 0.55 and r_a > b_a


# ------------------------------------------------------------------ 5. y_front_guard, continuous mask graduation, border-hair guard & per-channel gain


_SCRIPT_Y_GUARD_AND_FEATHER = r"""
import bake_pbr_nativo_back as bnb_back

bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_grid_panel(x0, x1, z0, z1, y0, y1, nx, nz, uv_rect, flip=False):
    verts = []
    for iz in range(nz + 1):
        tz = iz / float(nz)
        z = z0 + (z1 - z0) * tz
        row = []
        for ix in range(nx + 1):
            tx = ix / float(nx)
            x = x0 + (x1 - x0) * tx
            y = y0 + (y1 - y0) * tx
            row.append(bm.verts.new((x, y, z)))
        verts.append(row)
    u0, u1, v0, v1 = uv_rect
    for iz in range(nz):
        for ix in range(nx):
            v00, v10, v11, v01 = verts[iz][ix], verts[iz][ix + 1], verts[iz + 1][ix + 1], verts[iz + 1][ix]
            quad = (v00, v10, v11, v01) if flip else (v00, v01, v11, v10)
            f = bm.faces.new(quad)
            f.smooth = False
            for lp in f.loops:
                lx = (lp.vert.co.x - x0) / max(x1 - x0, 1e-6)
                lz = (lp.vert.co.z - z0) / max(z1 - z0, 1e-6)
                lp[uv_lay].uv = (u0 + (u1 - u0) * lx, v0 + (v1 - v0) * lz)

# Body + symmetric hands so cx_head_tx = 0.50
_add_grid_panel(-0.18, 0.18, 0.00, 1.38, 0.10, 0.10, 4, 6, (0.04, 0.24, 0.04, 0.44))
_add_grid_panel(0.32, 0.45, 0.75, 0.90, 0.10, 0.10, 2, 2, (0.28, 0.46, 0.04, 0.44))
_add_grid_panel(-0.45, -0.32, 0.75, 0.90, 0.10, 0.10, 2, 2, (0.28, 0.46, 0.04, 0.44))
# Neck (front at y=+0.05 -> y_front_guard ~ 0.045)
_add_grid_panel(-0.045, 0.045, 1.40, 1.49, 0.05, 0.05, 6, 18, (0.76, 0.94, 0.04, 0.44))
# Narrow lower jaw front [1.50..1.55] leaving x in [0.058..0.080] unoccluded behind y_front_guard
_add_grid_panel(-0.055, 0.055, 1.50, 1.555, 0.115, 0.115, 8, 8, (0.04, 0.46, 0.54, 0.64))
# Main front head face [1.555..1.74] spanning full width [-0.095..+0.095] -> UV [0.04..0.46, 0.64..0.96]
_add_grid_panel(-0.095, 0.095, 1.555, 1.74, 0.115, 0.115, 16, 28, (0.04, 0.46, 0.64, 0.96))
# Unoccluded behind-plane +Y quads at y=-0.04 (< y_front_guard) -> UV [0.54..0.72, 0.04..0.44]
_add_grid_panel(0.058, 0.080, 1.515, 1.552, -0.04, -0.04, 3, 4, (0.54, 0.72, 0.04, 0.44))
_add_grid_panel(-0.080, -0.058, 1.515, 1.552, -0.04, -0.04, 3, 4, (0.54, 0.72, 0.04, 0.44))

mesh = bpy.data.meshes.new("y_guard_mesh")
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("y_guard_obj", mesh)
cena.collection.objects.link(obj)

px = 512
base_rgb = (0.88, 0.78, 0.68)
buf = [base_rgb[0], base_rgb[1], base_rgb[2], 1.0] * (px * px)
for py in range(px):
    v = py / float(px - 1)
    for px_i in range(px):
        u = px_i / float(px - 1)
        if 0.04 <= u <= 0.46 and 0.64 <= v <= 0.96:
            lx = (u - 0.04) / 0.42
            lz = (v - 0.64) / 0.32
            if (abs(lx - 0.38) < 0.08 or abs(lx - 0.62) < 0.08) and abs(lz - 0.48) < 0.07:
                c = (0.20, 0.18, 0.22)
            elif abs(lx - 0.50) < 0.10 and abs(lz - 0.15) < 0.06:
                c = (0.65, 0.28, 0.30)
            else:
                c = base_rgb
            idx = (py * px + px_i) * 4
            buf[idx : idx + 3] = [c[0], c[1], c[2]]

img_bc = bpy.data.images.new("y_guard_bc", width=px, height=px, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", buf))
img_bc.filepath_raw = cfg["path_bc"]
img_bc.file_format = "PNG"
img_bc.save()

res = bnb_back.aplicar_vista_frontal_pbr_nativo(
    cena, obj, img_bc, cfg["path_bc"], px, "y_guard", cfg["front_png"],
    tipo_item="personagem_humanoide", somente_rosto=True,
)
Path(cfg["out_json"]).write_text(json.dumps({"res": res}), encoding="utf-8")
"""


@pytest.mark.blender
def test_aplicar_vista_frontal_pbr_nativo_y_guard_graduacao_continua_e_cabelo_borda(tmp_path: Path) -> None:
    front_png = tmp_path / "front_y_guard.png"
    path_bc = tmp_path / "bc_y_guard.png"
    w, h = 256, 256
    im_cut = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im_cut)
    x0, x1, y0_pil, y1_pil = 16, 239, 12, 243
    dr.rectangle((x0, y0_pil, x1, y1_pil), fill=(210, 175, 150, 255))
    # Upper head zone with distinct cool/aqua tint on center strip so graduation is measurable,
    # and very dark border hair (6, 6, 8) along outer cheek columns (x outside [110..145])
    head_y0 = y0_pil
    head_y1 = int(y1_pil - 0.85 * (y1_pil - y0_pil))
    dr.rectangle((96, head_y0, 160, head_y1), fill=(6, 6, 8, 255))
    dr.rectangle((112, head_y0, 144, head_y1), fill=(115, 195, 220, 255))
    dr.rectangle((116, head_y0 + 12, 122, head_y0 + 17), fill=(25, 30, 55, 255))
    dr.rectangle((134, head_y0 + 12, 140, head_y0 + 17), fill=(25, 30, 55, 255))
    dr.rectangle((121, head_y0 + 23, 135, head_y0 + 27), fill=(160, 45, 55, 255))
    im_cut.save(front_png)

    dados = _rodar_blender(
        tmp_path,
        "y_guard_feather",
        _SCRIPT_Y_GUARD_AND_FEATHER,
        {"front_png": str(front_png), "path_bc": str(path_bc)},
    )
    res = dados["res"]
    assert res["vista_front_aplicada"] is True
    assert res["modo_rosto_4dof"] is True

    base_srgb = (round(0.88 * 255), round(0.78 * 255), round(0.68 * 255))
    with Image.open(path_bc) as im_out:
        rgb = im_out.convert("RGB")
        px_w, px_h = rgb.size

        # 1) Behind-plane +Y quads behind y_front_guard (UV [0.54..0.72, 0.04..0.44]) stay 100% untouched
        max_behind_delta = 0
        for v_i in range(int(0.06 * (px_h - 1)), int(0.42 * (px_h - 1)) + 1):
            y_p = px_h - 1 - v_i
            for u_i in range(int(0.56 * (px_w - 1)), int(0.70 * (px_w - 1)) + 1):
                p = rgb.getpixel((u_i, y_p))
                max_behind_delta = max(max_behind_delta, *(abs(p[c] - base_srgb[c]) for c in range(3)))
        assert max_behind_delta == 0, f"Quads atras de y_front_guard foram alterados: max_delta={max_behind_delta}"

        # 2) Continuous vertical graduation across top forehead feather (v in [0.85..0.95] at u=0.25)
        u_mid = round(0.25 * (px_w - 1))
        col_vals = []
        for v_i in range(int(0.85 * (px_h - 1)), int(0.95 * (px_h - 1)) + 1):
            y_p = px_h - 1 - v_i
            r_v, _g_v, b_v = rgb.getpixel((u_mid, y_p))
            col_vals.append(r_v - b_v)
        total_span = max(col_vals) - min(col_vals)
        assert total_span > 25, f"Esperava transicao clara entre rosto projetado e testa nativa: span={total_span}"
        distinct_levels = len(set(col_vals))
        max_step = max(abs(col_vals[k + 1] - col_vals[k]) for k in range(len(col_vals) - 1))
        assert distinct_levels >= 8, f"Graduacao em degraus (8-bit staircase?): distinct={distinct_levels}"
        assert max_step <= 0.20 * total_span, f"Salto brusco na graduacao: max_step={max_step}, span={total_span}"

        # 3) Dark border hair over outer cheek feather (u ~ 0.09..0.11, v ~ 0.72..0.82) must NOT paint dark spots
        min_r_cheek = 255
        for v_i in range(int(0.72 * (px_h - 1)), int(0.82 * (px_h - 1)) + 1):
            y_p = px_h - 1 - v_i
            for u_i in range(int(0.09 * (px_w - 1)), int(0.11 * (px_w - 1)) + 1):
                min_r_cheek = min(min_r_cheek, rgb.getpixel((u_i, y_p))[0])
        assert min_r_cheek > 170, f"Cabelo escuro de borda manchou bochecha clara: min_r={min_r_cheek}"


_NUMPY_PER_CHANNEL_GAIN_SCRIPT = r"""
import json, sys
from array import array
import numpy as np

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_nativo_back as bnb_back

assert bnb_back.np is not None

px = 32
n_px = px * px

def _run_blend(bc_rgb, vw_rgb, *, ganho_por_canal, gain_min=0.82, gain_max=1.15):
    bc_buf = array("f", [bc_rgb[0], bc_rgb[1], bc_rgb[2], 1.0] * n_px)
    vw_buf = array("f", [vw_rgb[0], vw_rgb[1], vw_rgb[2], 1.0] * n_px)
    w_buf = array("f", [0.85, 0.85, 0.85, 1.0] * n_px)
    gain, n_blend = bnb_back._mesclar_vista_buffers(
        bc_buf, vw_buf, w_buf, px, 0.95, None,
        gain_min=gain_min, gain_max=gain_max, ganho_por_canal=ganho_por_canal,
    )
    return gain, n_blend, [float(bc_buf[0]), float(bc_buf[1]), float(bc_buf[2])]

# Case A: warm peach native (R > G > B) vs cool/pale 2D skin (R < G, lower warmth)
bc_peach = (0.84, 0.71, 0.60)
vw_cool = (0.78, 0.79, 0.67)
g_ch, nb_ch, out_ch = _run_blend(bc_peach, vw_cool, ganho_por_canal=True)
g_lum, nb_lum, out_lum = _run_blend(bc_peach, vw_cool, ganho_por_canal=False)

# Case B: extreme mismatch requiring strict clamping to [0.82, 1.15]
bc_ext = (0.95, 0.25, 0.15)
vw_ext = (0.15, 0.90, 0.95)
g_ext, nb_ext, out_ext = _run_blend(bc_ext, vw_ext, ganho_por_canal=True)

# Expected clamped output in linear space
def _s2l(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def _l2s(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055

exp_ext = [
    _l2s(min(1.0, max(0.0, _s2l(bc_ext[k]) * 0.15 + min(1.0, _s2l(vw_ext[k]) * g_cl) * 0.85)))
    for k, g_cl in enumerate((1.15, 0.82, 0.82))
]

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "g_ch": g_ch, "nb_ch": nb_ch, "out_ch": out_ch,
    "g_lum": g_lum, "nb_lum": nb_lum, "out_lum": out_lum,
    "g_ext": g_ext, "nb_ext": nb_ext, "out_ext": out_ext, "exp_ext": exp_ext,
    "bc_peach": list(bc_peach), "vw_cool": list(vw_cool),
}))
"""


@pytest.mark.recursos
def test_mesclar_vista_buffers_ganho_por_canal_ajusta_tom_e_clampa_extremos(tmp_path: Path) -> None:
    py_np = _python_com_numpy()
    cfg_path = tmp_path / "gain_cfg.json"
    out_json = tmp_path / "gain_out.json"
    script_path = tmp_path / "gain_run.py"
    cfg_path.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
    script_path.write_text(_NUMPY_PER_CHANNEL_GAIN_SCRIPT, encoding="utf-8")
    proc = subprocess.run([py_np, str(script_path), str(cfg_path)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Subprocesso NumPy falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    d = json.loads(out_json.read_text(encoding="utf-8"))

    assert d["nb_ch"] == 1024 and d["nb_ext"] == 1024
    out_ch, out_lum, bc_p, vw_c = d["out_ch"], d["out_lum"], d["bc_peach"], d["vw_cool"]

    # Output with per-channel gain restores warm peach ordering R > G > B
    assert out_ch[0] > out_ch[1] > out_ch[2], f"Esperava tom pessego R>G>B, obteve {out_ch}"

    # Per-channel gain brings R/G and R/B closer to native peach than both raw view and scalar gain
    nat_rg, nat_rb = bc_p[0] / bc_p[1], bc_p[0] / bc_p[2]
    vw_rg, vw_rb = vw_c[0] / vw_c[1], vw_c[0] / vw_c[2]
    ch_rg, ch_rb = out_ch[0] / out_ch[1], out_ch[0] / out_ch[2]
    lum_rg, lum_rb = out_lum[0] / out_lum[1], out_lum[0] / out_lum[2]
    assert abs(ch_rg - nat_rg) < 0.5 * abs(vw_rg - nat_rg)
    assert abs(ch_rb - nat_rb) < 0.5 * abs(vw_rb - nat_rb)
    assert abs(ch_rg - nat_rg) < abs(lum_rg - nat_rg)
    assert abs(ch_rb - nat_rb) < abs(lum_rb - nat_rb)

    # Extreme mismatch clamps each channel strictly within [0.82, 1.15]
    assert 0.82 <= float(d["g_ext"]) <= 1.15
    for got, exp in zip(d["out_ext"], d["exp_ext"]):
        assert abs(got - exp) < 1e-5, f"Clamp extremo incorreto: got={d['out_ext']} exp={d['exp_ext']}"
