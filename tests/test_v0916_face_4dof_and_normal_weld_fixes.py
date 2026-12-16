"""Independent clean-room behavioral tests for v0.9.16 4-DOF face registration, normal-preserving high-mesh weld, and multiview_back propagation."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
VENV_I23D_PY = Path.home() / ".cache/forge3d/venv-i23d/bin/python"
_ANTIGRAVITY_BLENDER = Path.home() / ".gemini/antigravity/bin/blender"


@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    monkeypatch.delenv("FORGE3D_MODELO_MESH", raising=False)
    monkeypatch.delenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raising=False)
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    env_bin = _ANTIGRAVITY_BLENDER
    if env_bin.is_file():
        return str(env_bin)
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict[str, Any]) -> dict[str, Any]:
    blender = _exigir_blender()
    cfg_path = tmp_path / f"{nome}_cfg.json"
    script_path = tmp_path / f"{nome}_run.py"
    out_json = tmp_path / f"{nome}_out.json"
    cfg_path.write_text(
        json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json), **payload}),
        encoding="utf-8",
    )
    preamble = (
        "import json, math, sys, bpy, bmesh\n"
        "from array import array\n"
        "from pathlib import Path\n"
        "cfg = json.loads(Path(sys.argv[-1]).read_text(encoding='utf-8'))\n"
        "sys.path.insert(0, cfg['blender_dir'])\n"
        "import postprocess\n"
        "postprocess.limpar_cena()\n"
        "cena = bpy.context.scene\n"
    )
    script_path.write_text(preamble + script, encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            str(cfg_path),
        ],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout[-2500:]}\nSTDERR={proc.stderr[-2500:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


def _python_com_numpy() -> str:
    if importlib.util.find_spec("numpy") is not None:
        return sys.executable
    if VENV_I23D_PY.is_file():
        return str(VENV_I23D_PY)
    pytest.skip("Interpretador Python com NumPy nao disponivel")
    return ""


# ------------------------------------------------------------------ 1. soldar_high_preservando_uv


_SCRIPT_WELD_SEAM = r"""
import bake_pbr_config as cfg_mod, bake_pbr_maps as maps_mod

bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1.0)
low = bpy.context.active_object
low.name = "low_sphere"

bm_low = bmesh.new()
bm_low.from_mesh(low.data)
uv_low = bm_low.loops.layers.uv.active or bm_low.loops.layers.uv.new("UVMap")
for f in bm_low.faces:
    fy = f.calc_center_median().y
    for lp in f.loops:
        co = lp.vert.co
        if fy > 0.0:
            lp[uv_low].uv = (0.50 + 0.40 * co.x, 0.50 + 0.40 * co.z)
        else:
            lp[uv_low].uv = (0.04 + 0.40 * (co.x + 1.0), 0.02 + 0.02 * (co.z + 1.0))
bm_low.to_mesh(low.data)
bm_low.free()
low.data.update()

high_base = bpy.data.objects.new("high_base", low.data.copy())
cena.collection.objects.link(high_base)
bm_hi = bmesh.new()
bm_hi.from_mesh(high_base.data)
uv_hi = bm_hi.loops.layers.uv.active or bm_hi.loops.layers.uv.new("UVMap")
quad_map = {}
for f in bm_hi.faces:
    fc = f.calc_center_median()
    q = (1 if fc.x >= 0.0 else 0, 1 if fc.z >= 0.0 else 0)
    quad_map[f] = q
    ox = 0.54 if q[0] else 0.06
    oz = 0.54 if q[1] else 0.06
    for lp in f.loops:
        lp[uv_hi].uv = (ox + 0.19 * (lp.vert.co.x + 1.0), oz + 0.19 * (lp.vert.co.z + 1.0))
seam_edges = [e for e in bm_hi.edges if len(e.link_faces) == 2 and quad_map[e.link_faces[0]] != quad_map[e.link_faces[1]]]
bmesh.ops.split_edges(bm_hi, edges=seam_edges)
bm_hi.normal_update()
bm_hi.to_mesh(high_base.data)
bm_hi.free()

def _snap_uv(obj):
    bm_u = bmesh.new()
    bm_u.from_mesh(obj.data)
    lay = bm_u.loops.layers.uv.active
    out = {}
    for f in bm_u.faces:
        fc = f.calc_center_median()
        fk = (round(fc.x, 4), round(fc.y, 4), round(fc.z, 4))
        for lp in f.loops:
            vk = (round(lp.vert.co.x, 4), round(lp.vert.co.y, 4), round(lp.vert.co.z, 4))
            out[(fk, vk)] = (float(lp[lay].uv.x), float(lp[lay].uv.y))
    nf = len(bm_u.faces)
    bm_u.free()
    return out, nf

uv_antes, faces_antes = _snap_uv(high_base)
postprocess.suavizar_por_angulo(low)

high_unwelded = bpy.data.objects.new("high_unwelded", high_base.data.copy())
cena.collection.objects.link(high_unwelded)
postprocess.suavizar_por_angulo(high_unwelded)

high_welded = bpy.data.objects.new("high_welded", high_base.data.copy())
cena.collection.objects.link(high_welded)
res_weld = cfg_mod.soldar_high_preservando_uv(high_welded)
uv_depois, faces_depois = _snap_uv(high_welded)
max_uv_delta = max(max(abs(uv_depois[k][0] - v[0]), abs(uv_depois[k][1] - v[1])) for k, v in uv_antes.items() if k in uv_depois)
postprocess.suavizar_por_angulo(high_welded)

px = 128
cfg_mod._configurar_dispositivo_cycles(cena, preferir_gpu=True)
cena.cycles.use_denoising = False
cena.cycles.samples = 4
cena.render.bake.use_selected_to_active = True
cena.render.bake.use_cage = True
cena.render.bake.use_clear = True
cena.render.bake.cage_object = None
cena.render.bake.cage_extrusion = 0.05
cena.render.bake.max_ray_distance = 0.12
cena.render.bake.margin = 4
cena.render.bake.normal_space = "TANGENT"
cena.render.bake.normal_r = "POS_X"
cena.render.bake.normal_g = "POS_Y"
cena.render.bake.normal_b = "POS_Z"
cfg_mod._configurar_render_png_linear(cena)
low_mat, tex_bake = maps_mod._criar_material_alvo_bake("low_nm_mat")
low.data.materials.clear()
low.data.materials.append(low_mat)

def _bake_normal(hi, out_png, tag):
    img_nm = bpy.data.images.new(f"nm_{tag}", width=px, height=px, alpha=False)
    img_nm.colorspace_settings.name = "Non-Color"
    tex_bake.image = img_nm
    tex_bake.select = True
    low_mat.node_tree.nodes.active = tex_bake
    cfg_mod._selecionar_high_para_low(hi, low)
    cfg_mod._executar_bake_seguro(cena, type="NORMAL")
    cena.render.image_settings.compression = 90
    img_nm.save_render(filepath=out_png, scene=cena)
    bpy.data.images.remove(img_nm)

high_welded.hide_render = True
_bake_normal(high_unwelded, cfg["png_unwelded"], "unwelded")
high_welded.hide_render = False
high_unwelded.hide_render = True
_bake_normal(high_welded, cfg["png_welded"], "welded")

Path(cfg["out_json"]).write_text(json.dumps({
    "res_weld": res_weld,
    "faces_antes": faces_antes,
    "faces_depois": faces_depois,
    "uv_keys_matched": len(set(uv_antes) & set(uv_depois)),
    "uv_keys_total": len(uv_antes),
    "max_uv_delta": max_uv_delta,
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_soldar_high_preservando_uv_solda_costura_e_elimina_artefato_normal(tmp_path: Path) -> None:
    png_unwelded = tmp_path / "unwelded_nm.png"
    png_welded = tmp_path / "welded_nm.png"
    dados = _rodar_blender(
        tmp_path,
        "weld_seam",
        _SCRIPT_WELD_SEAM,
        {"png_unwelded": str(png_unwelded), "png_welded": str(png_welded)},
    )
    rw = dados["res_weld"]
    assert rw["aplicado"] is True
    assert rw["verts_depois"] < rw["verts_antes"]
    assert rw["bordas_abertas_antes"] > 0
    assert rw["bordas_abertas_depois"] == 0
    assert rw["pares_normais_opostas_preservados"] == 0
    assert dados["faces_depois"] == dados["faces_antes"]
    assert dados["uv_keys_matched"] == dados["uv_keys_total"]
    assert float(dados["max_uv_delta"]) < 1e-6

    def _medir_costura(path_png: Path) -> tuple[float, float, float]:
        with Image.open(path_png) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            cx = w // 2
            jumps, devs, min_z = [], [], 1.0
            for y in range(int(h * 0.35), int(h * 0.65)):
                pl, pr = rgb.getpixel((cx - 2, y)), rgb.getpixel((cx + 2, y))
                jumps.append(max(abs(pl[c] - pr[c]) for c in range(3)))
                for x in range(cx - 4, cx + 5):
                    px_v = rgb.getpixel((x, y))
                    devs.append(max(abs(px_v[0] - 128), abs(px_v[1] - 128), abs(px_v[2] - 255)))
                    min_z = min(min_z, px_v[2] / 255.0)
            return sum(jumps) / len(jumps), sum(devs) / len(devs), min_z

    jump_u, dev_u, _ = _medir_costura(png_unwelded)
    jump_w, dev_w, min_z_w = _medir_costura(png_welded)
    assert jump_u > 15.0
    assert jump_w < 0.25 * jump_u
    assert dev_w < 0.25 * dev_u
    assert min_z_w > 0.90


_SCRIPT_THIN_PALM = r"""
import bake_pbr_config as cfg_mod, bake_pbr_maps as maps_mod

def _criar_grade_lamina(bm, uv_lay, y_base, flip_normal, split_seam):
    nx, nz = 8, 8
    verts = []
    for iz in range(nz + 1):
        row = []
        tz = iz / float(nz)
        z = -0.30 + 0.60 * tz
        for ix in range(nx + 1):
            tx = ix / float(nx)
            x = -0.30 + 0.60 * tx
            bowl = -0.015 * ((2.0 * tx - 1.0) ** 2 + (2.0 * tz - 1.0) ** 2)
            row.append(bm.verts.new((x, y_base + bowl, z)))
        verts.append(row)
    faces = []
    for iz in range(nz):
        for ix in range(nx):
            v00, v10, v11, v01 = verts[iz][ix], verts[iz][ix + 1], verts[iz + 1][ix + 1], verts[iz + 1][ix]
            quad = (v00, v10, v11, v01) if flip_normal else (v00, v01, v11, v10)
            f = bm.faces.new(quad)
            f.smooth = True
            for lp in f.loops:
                u = 0.10 + 0.80 * ((lp.vert.co.x + 0.30) / 0.60)
                v = 0.10 + 0.80 * ((lp.vert.co.z + 0.30) / 0.60)
                lp[uv_lay].uv = (u, v)
            faces.append(f)
    if split_seam:
        mid_edges = [
            e for e in bm.edges
            if len(e.link_faces) == 2
            and e.verts[0].co.x == 0.0 and e.verts[1].co.x == 0.0
            and abs(e.verts[0].co.y - y_base) < 0.03
        ]
        if mid_edges:
            bmesh.ops.split_edges(bm, edges=mid_edges)
    return faces

# 1) Pure opposite-normal sheets (within weld_dist) + front seam split
bm_hi = bmesh.new()
uv_hi = bm_hi.loops.layers.uv.new("UVMap")
_criar_grade_lamina(bm_hi, uv_hi, +2.5e-6, flip_normal=False, split_seam=True)
_criar_grade_lamina(bm_hi, uv_hi, -2.5e-6, flip_normal=True, split_seam=False)
bm_hi.normal_update()
mesh_hi = bpy.data.meshes.new("thin_palm_hi_mesh")
bm_hi.to_mesh(mesh_hi)
bm_hi.free()
high_palm = bpy.data.objects.new("thin_palm_hi", mesh_hi)
cena.collection.objects.link(high_palm)

res_palm = cfg_mod.soldar_high_preservando_uv(high_palm)
postprocess.suavizar_por_angulo(high_palm)
high_palm.data.update()

front_ny = [v.normal.y for v in high_palm.data.vertices if v.normal.y >= 0.0]
back_ny = [v.normal.y for v in high_palm.data.vertices if v.normal.y < 0.0]

# Low-poly clean front palm surface slightly ahead of front sheet
bm_low = bmesh.new()
uv_low = bm_low.loops.layers.uv.new("UVMap")
_criar_grade_lamina(bm_low, uv_low, +0.002, flip_normal=False, split_seam=False)
bm_low.normal_update()
mesh_low = bpy.data.meshes.new("thin_palm_low_mesh")
bm_low.to_mesh(mesh_low)
bm_low.free()
low_palm = bpy.data.objects.new("thin_palm_low", mesh_low)
cena.collection.objects.link(low_palm)
postprocess.suavizar_por_angulo(low_palm)

px = 128
cfg_mod._configurar_dispositivo_cycles(cena, preferir_gpu=True)
cena.cycles.use_denoising = False
cena.cycles.samples = 4
cena.render.bake.use_selected_to_active = True
cena.render.bake.use_cage = True
cena.render.bake.use_clear = True
cena.render.bake.cage_object = None
cena.render.bake.cage_extrusion = 0.02
cena.render.bake.max_ray_distance = 0.05
cena.render.bake.margin = 4
cena.render.bake.normal_space = "TANGENT"
cena.render.bake.normal_r = "POS_X"
cena.render.bake.normal_g = "POS_Y"
cena.render.bake.normal_b = "POS_Z"
cfg_mod._configurar_render_png_linear(cena)
low_mat, tex_bake = maps_mod._criar_material_alvo_bake("palm_nm_mat")
low_palm.data.materials.clear()
low_palm.data.materials.append(low_mat)

img_nm = bpy.data.images.new("palm_nm", width=px, height=px, alpha=False)
img_nm.colorspace_settings.name = "Non-Color"
tex_bake.image = img_nm
tex_bake.select = True
low_mat.node_tree.nodes.active = tex_bake
cfg_mod._selecionar_high_para_low(high_palm, low_palm)
cfg_mod._executar_bake_seguro(cena, type="NORMAL")
buf = array("f", [0.0]) * (px * px * 4)
img_nm.pixels.foreach_get(buf)

nm_zs = []
for py in range(int(px * 0.16), int(px * 0.84)):
    for px_i in range(int(px * 0.16), int(px * 0.84)):
        nm_zs.append(float(buf[(py * px + px_i) * 4 + 2]))

Path(cfg["out_json"]).write_text(json.dumps({
    "res_palm": res_palm,
    "n_front": len(front_ny),
    "n_back": len(back_ny),
    "min_front_ny": min(front_ny) if front_ny else -1.0,
    "max_back_ny": max(back_ny) if back_ny else +1.0,
    "min_nm_z": min(nm_zs),
    "mean_nm_z": sum(nm_zs) / len(nm_zs),
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_soldar_high_preservando_uv_preserva_lamina_fina_normais_opostas(tmp_path: Path) -> None:
    dados = _rodar_blender(tmp_path, "thin_palm", _SCRIPT_THIN_PALM, {})
    rp = dados["res_palm"]
    assert rp["aplicado"] is True
    assert rp["pares_normais_opostas_preservados"] > 0
    assert dados["n_front"] >= 70 and dados["n_back"] >= 70
    assert float(dados["min_front_ny"]) > 0.50
    assert float(dados["max_back_ny"]) < -0.50
    assert float(dados["min_nm_z"]) > 0.90, f"Crescent/inverted normal detected: min_nm_z={dados['min_nm_z']}"


# ------------------------------------------------------------------ 2. registrar_rosto_4dof_ncc (Pure NumPy)


_NUMPY_4DOF_SCRIPT = r"""
import json, sys
import numpy as np

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_rosto_proj as rosto_proj

assert rosto_proj.np is not None

def _synth_face(tx_grid, tz_grid):
    # Elliptical head centered at (0.50, 0.915)
    rx = (tx_grid - 0.50) / 0.068
    rz = (tz_grid - 0.915) / 0.062
    in_head = (rx * rx + rz * rz) <= 1.0
    rgb = np.zeros(tx_grid.shape + (3,), dtype=np.float32)
    rgb[:] = np.array([0.82, 0.66, 0.56], dtype=np.float32)

    # Eyebrows (dark brown)
    for sx in (-0.022, +0.022):
        brow = ((np.abs(tx_grid - (0.50 + sx)) <= 0.013) & (np.abs(tz_grid - 0.938) <= 0.0035))
        rgb[brow] = np.array([0.16, 0.10, 0.08], dtype=np.float32)
        # Sclera + iris
        eye_w = (((tx_grid - (0.50 + sx)) / 0.010) ** 2 + ((tz_grid - 0.925) / 0.0055) ** 2) <= 1.0
        rgb[eye_w] = np.array([0.96, 0.96, 0.97], dtype=np.float32)
        iris = (((tx_grid - (0.50 + sx)) / 0.005) ** 2 + ((tz_grid - 0.925) / 0.0045) ** 2) <= 1.0
        rgb[iris] = np.array([0.12, 0.24, 0.42], dtype=np.float32)

    # Nose bridge highlight & nostrils shadow
    nose_hi = (np.abs(tx_grid - 0.50) <= 0.0045) & (tz_grid >= 0.903) & (tz_grid <= 0.926)
    rgb[nose_hi] = np.array([0.92, 0.78, 0.68], dtype=np.float32)
    nose_tip = (((tx_grid - 0.50) / 0.008) ** 2 + ((tz_grid - 0.900) / 0.004) ** 2) <= 1.0
    rgb[nose_tip] = np.array([0.52, 0.36, 0.30], dtype=np.float32)

    # Mouth bar
    mouth = ((np.abs(tx_grid - 0.50) <= 0.016) & (np.abs(tz_grid - 0.884) <= 0.004))
    rgb[mouth] = np.array([0.64, 0.22, 0.24], dtype=np.float32)

    # Cheek blush
    for sx in (-0.032, +0.032):
        cheek = (((tx_grid - (0.50 + sx)) / 0.014) ** 2 + ((tz_grid - 0.902) / 0.009) ** 2) <= 1.0
        rgb[cheek] = 0.72 * rgb[cheek] + 0.28 * np.array([0.88, 0.42, 0.40], dtype=np.float32)

    alpha = np.where(in_head, 1.0, 0.0).astype(np.float32)
    return np.dstack([rgb, alpha])

tx_lo, tx_hi = 0.40, 0.60
tz_lo, tz_hi = 0.85, 0.98
tx_piv, tz_piv = 0.50, 0.915

# Native head render (blurred slightly, mimicking TRELLIS.2 ortho render)
nx_n = np.linspace(tx_lo, tx_hi, 192, dtype=np.float32)
nz_n = np.linspace(tz_lo, tz_hi, 192, dtype=np.float32)
gnx, gnz = np.meshgrid(nx_n, nz_n)
nat_raw = _synth_face(gnx, gnz)
nat_blur = np.dstack([rosto_proj._box_blur_2d(nat_raw[:, :, :3], radius=1, passes=2), nat_raw[:, :, 3]])

# 2D cutout warped with ground-truth (du, dv, su, sv) at realistic portrait resolution
du_true, dv_true, su_true, sv_true = +0.006, -0.014, 1.10, 0.94
uv_bbox = (0.12, 0.88, 0.06, 0.94)
u0, u1, v0, v1 = uv_bbox
w2, h2 = 1024, 1024
u_lin = np.linspace(0.0, 1.0, w2, dtype=np.float32)
v_lin = np.linspace(0.0, 1.0, h2, dtype=np.float32)
ug, vg = np.meshgrid(u_lin, v_lin)
u2n = (ug - u0) / (u1 - u0)
v2n = (vg - v0) / (v1 - v0)
tx_src = tx_piv + (u2n - du_true - tx_piv) / su_true
tz_src = tz_piv + (v2n - dv_true - tz_piv) / sv_true
src_rgba = _synth_face(tx_src, tz_src)

reg_ok = rosto_proj.registrar_rosto_4dof_ncc(
    nat_blur, src_rgba, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi, tx_piv=tx_piv, tz_piv=tz_piv
)

# Identity guard: flat uniform, transparent empty, already-aligned, and uncorrelated noise
src_flat = np.ones((128, 128, 4), dtype=np.float32) * 0.5
reg_flat = rosto_proj.registrar_rosto_4dof_ncc(nat_blur, src_flat, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi)

src_empty = np.zeros((128, 128, 4), dtype=np.float32)
reg_empty = rosto_proj.registrar_rosto_4dof_ncc(nat_blur, src_empty, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi)

src_aligned = _synth_face(tx_piv + (u2n - tx_piv), tz_piv + (v2n - tz_piv))
reg_aligned = rosto_proj.registrar_rosto_4dof_ncc(
    nat_raw, src_aligned, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi, tx_piv=tx_piv, tz_piv=tz_piv
)

rng = np.random.default_rng(42)
src_noise = np.dstack([rng.random((128, 128, 3), dtype=np.float32), np.ones((128, 128), dtype=np.float32)])
reg_noise = rosto_proj.registrar_rosto_4dof_ncc(nat_blur, src_noise, uv_bbox, tx_lo, tx_hi, tz_lo, tz_hi)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "reg_ok": reg_ok,
    "reg_flat": reg_flat,
    "reg_empty": reg_empty,
    "reg_aligned": reg_aligned,
    "reg_noise": reg_noise,
}))
"""
