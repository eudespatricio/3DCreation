"""Independent clean-room behavioral tests for v0.9.16 4-DOF face registration, normal-preserving high-mesh weld, and multiview_back propagation."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d import config, post
from forge3d.providers import mesh, mesh_diag, mesh_i23d, mesh_trellis
from tests.test_seguranca_e_qc import _glb_bytes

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


def test_registrar_rosto_4dof_ncc_recupera_transformacao_e_guarda_identidade(tmp_path: Path) -> None:
    py_np = _python_com_numpy()
    cfg_path = tmp_path / "ncc_cfg.json"
    out_json = tmp_path / "ncc_out.json"
    script_path = tmp_path / "ncc_run.py"
    cfg_path.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
    script_path.write_text(_NUMPY_4DOF_SCRIPT, encoding="utf-8")
    proc = subprocess.run([py_np, str(script_path), str(cfg_path)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Subprocesso NumPy falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    dados = json.loads(out_json.read_text(encoding="utf-8"))

    reg = dados["reg_ok"]
    assert reg["convergiu"] is True
    assert float(reg["ncc_after"]) > float(reg["ncc_before"]) + 0.05
    assert abs(float(reg["du"]) - 0.006) <= 0.005
    assert abs(float(reg["dv"]) - (-0.014)) <= 0.005
    assert abs(float(reg["su"]) - 1.10) <= 0.06
    assert abs(float(reg["sv"]) - 0.94) <= 0.06

    for key in ("reg_flat", "reg_empty", "reg_aligned", "reg_noise"):
        g = dados[key]
        assert g["convergiu"] is False, f"{key} deveria retornar identidade: {g}"
        assert (g["du"], g["dv"], g["su"], g["sv"]) == (0.0, 0.0, 1.0, 1.0), g


# ------------------------------------------------------------------ 3. aplicar_vista_frontal_pbr_nativo (somente_rosto=True)


_SCRIPT_FRONT_SOMENTE_ROSTO = r"""
import bake_pbr_nativo_back as bnb_back

engine_antes = str(cena.render.engine)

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

# 1) Torso/shorts front panel (tz in [0.0, 0.793] <= 0.80) -> UV [0.04..0.24, 0.04..0.44]
_add_grid_panel(-0.18, 0.18, 0.00, 1.38, 0.10, 0.10, 6, 10, (0.04, 0.24, 0.04, 0.44))
# 2) Outstretched right/left hand panels (tz in [0.43..0.52] <= 0.80) -> UV [0.28..0.46, 0.04..0.44]
_add_grid_panel(0.32, 0.45, 0.75, 0.90, 0.10, 0.10, 3, 3, (0.28, 0.46, 0.04, 0.44))
_add_grid_panel(-0.45, -0.32, 0.75, 0.90, 0.10, 0.10, 3, 3, (0.28, 0.46, 0.04, 0.44))
# 3) Neck column (z in [1.40, 1.49], tz in [0.805..0.856], front y=0.05) -> UV [0.50..0.68, 0.04..0.44]
_add_grid_panel(-0.045, 0.045, 1.40, 1.49, 0.05, 0.05, 6, 20, (0.50, 0.68, 0.04, 0.44))
# 4) Back panel (N.y = -1) -> UV [0.72..0.94, 0.04..0.44]
_add_grid_panel(-0.18, 0.18, 0.00, 1.74, -0.10, -0.10, 4, 8, (0.72, 0.94, 0.04, 0.44), flip=True)
# 5) Head front face (z in [1.50, 1.74], tz in [0.862..1.00], y=0.115 > y_neck+0.018) -> UV [0.04..0.46, 0.54..0.96]
_add_grid_panel(-0.095, 0.095, 1.50, 1.74, 0.115, 0.115, 12, 24, (0.04, 0.46, 0.54, 0.96))
# 6) Grazing jawline / cheek sidewalls (N.y ~ 0.20 < 0.42) -> UV [0.54..0.96, 0.54..0.96]
_add_grid_panel(-0.135, -0.095, 1.51, 1.72, -0.075, 0.115, 3, 10, (0.54, 0.96, 0.54, 0.96))
_add_grid_panel(0.095, 0.135, 1.51, 1.72, 0.115, -0.075, 3, 10, (0.54, 0.96, 0.54, 0.96))

mesh = bpy.data.meshes.new("hum_somente_rosto_mesh")
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("hum_somente_rosto", mesh)
cena.collection.objects.link(obj)

px = 256
# Pre-paint img_bc with baseline grey-tan (0.50, 0.39, 0.31) + soft face landmarks in head UV tile
base_rgb = (0.50, 0.39, 0.31)
buf = [base_rgb[0], base_rgb[1], base_rgb[2], 1.0] * (px * px)
for py in range(px):
    v = py / float(px - 1)
    for px_i in range(px):
        u = px_i / float(px - 1)
        if 0.04 <= u <= 0.46 and 0.54 <= v <= 0.96:
            lx = (u - 0.04) / 0.42
            lz = (v - 0.54) / 0.42
            # Soft eyes & mouth corresponding to 3D face coords
            if (abs(lx - 0.36) < 0.10 or abs(lx - 0.64) < 0.10) and abs(lz - 0.52) < 0.07:
                c = (0.14, 0.12, 0.15)
            elif abs(lx - 0.50) < 0.13 and abs(lz - 0.25) < 0.05:
                c = (0.42, 0.18, 0.19)
            else:
                c = base_rgb
            idx = (py * px + px_i) * 4
            buf[idx : idx + 3] = [c[0], c[1], c[2]]

img_bc = bpy.data.images.new("hum_bc", width=px, height=px, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", buf))
img_bc.filepath_raw = cfg["path_bc"]
img_bc.file_format = "PNG"
img_bc.save()

res = bnb_back.aplicar_vista_frontal_pbr_nativo(
    cena, obj, img_bc, cfg["path_bc"], px, "hum_rosto", cfg["front_png"],
    tipo_item="personagem_humanoide", somente_rosto=True,
)
engine_depois = str(cena.render.engine)
Path(cfg["out_json"]).write_text(json.dumps({
    "res": res,
    "poly_count": len(obj.data.polygons),
    "engine_antes": engine_antes,
    "engine_depois": engine_depois,
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_aplicar_vista_frontal_pbr_nativo_somente_rosto_preserva_corpo_maos_e_laterais(tmp_path: Path) -> None:
    front_png = tmp_path / "front_cutout.png"
    path_bc = tmp_path / "bc.png"
    w, h = 256, 256
    im_cut = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im_cut)
    # Full humanoid foreground bbox covering [0..1] in (x, z)
    x0, x1, y0_pil, y1_pil = 16, 239, 12, 243
    # Torso & hand bright contrasting blocks (magenta & cyan) that must NOT leak onto body/hand!
    dr.rectangle((x0, y0_pil, x1, y1_pil), fill=(245, 30, 220, 255))
    dr.rectangle((180, 110, x1, 160), fill=(20, 245, 245, 255))
    # Upper head region (v in [0.85..1.00] -> y_pil near top) with skin + sharp dark eyes/mouth shifted slightly
    head_y0 = y0_pil
    head_y1 = int(y1_pil - 0.85 * (y1_pil - y0_pil))
    dr.rectangle((96, head_y0, 160, head_y1), fill=(215, 165, 130, 255))
    # Eyes + mouth inside upper head (slightly shifted by ~2px to exercise 4-DOF registration)
    dr.rectangle((112, head_y0 + 10, 121, head_y0 + 16), fill=(15, 20, 45, 255))
    dr.rectangle((137, head_y0 + 10, 146, head_y0 + 16), fill=(15, 20, 45, 255))
    dr.rectangle((119, head_y0 + 21, 139, head_y0 + 26), fill=(175, 35, 45, 255))
    im_cut.save(front_png)

    dados = _rodar_blender(
        tmp_path,
        "front_somente_rosto",
        _SCRIPT_FRONT_SOMENTE_ROSTO,
        {"front_png": str(front_png), "path_bc": str(path_bc)},
    )
    res = dados["res"]
    assert dados["poly_count"] >= 50
    assert dados["engine_antes"] != "CYCLES"
    assert dados["engine_depois"] == dados["engine_antes"]
    assert res["vista_front_aplicada"] is True
    assert res["modo_rosto_4dof"] is True
    assert isinstance(res.get("registro_rosto_4dof"), dict)

    # Note: Blender saves PNG with v=0 at bottom -> PIL y = h - 1 - round(v * (h - 1))
    base_srgb = (round(0.50 * 255), round(0.39 * 255), round(0.31 * 255))
    with Image.open(path_bc) as im_out:
        rgb = im_out.convert("RGB")
        px_w, px_h = rgb.size

        def _tile_max_delta(u_lo: float, u_hi: float, v_lo: float, v_hi: float) -> float:
            max_d = 0.0
            for v_i in range(int(v_lo * (px_h - 1)), int(v_hi * (px_h - 1)) + 1):
                y_p = px_h - 1 - v_i
                for u_i in range(int(u_lo * (px_w - 1)), int(u_hi * (px_w - 1)) + 1):
                    p = rgb.getpixel((u_i, y_p))
                    max_d = max(max_d, *(abs(p[c] - base_srgb[c]) / 255.0 for c in range(3)))
            return max_d

        # Interior frontal face (around mouth/eyes in head tile [0.04..0.46, 0.54..0.96])
        face_delta = _tile_max_delta(0.16, 0.34, 0.65, 0.86)
        assert face_delta > 0.05, f"Esperava detalhe projetado no rosto interior, obteve {face_delta}"

        # Torso, outstretched hand, neck, and grazing jawline sidewalls stay untouched
        tol = 2.0 / 255.0 + 1e-6
        assert _tile_max_delta(0.06, 0.22, 0.06, 0.42) <= tol, "Torso foi alterado indevidamente"
        assert _tile_max_delta(0.30, 0.44, 0.06, 0.42) <= tol, "Mao/palma estendida foi alterada"
        assert _tile_max_delta(0.52, 0.66, 0.06, 0.42) <= tol, "Pescoco foi alterado"
        assert _tile_max_delta(0.56, 0.94, 0.56, 0.94) <= tol, "Lateral rasante (N.y < 0.42) foi alterada"


# ------------------------------------------------------------------ 4. multiview_back propagation & skip


def test_mesh_i23d_propaga_multiview_back_em_modelo_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v_f = tmp_path / "front.png"
    v_b = tmp_path / "back.png"
    Image.new("RGBA", (32, 32), (180, 120, 90, 255)).save(v_f)
    Image.new("RGBA", (32, 32), (90, 130, 180, 255)).save(v_b)
    cmeta = {"vistas": {"front": str(v_f), "back": str(v_b)}}
    state = {"mv_back": True}

    def _fake_trellis(_it, dest: Path, _im: Path, _env: dict[str, str], **_kw: Any):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "modelo.glb").write_bytes(_glb_bytes())
        return {"ok": True, "provedor": "trellis2_local", **({"multiview_back": True} if state["mv_back"] else {})}

    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", _fake_trellis)
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {"report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []}  # noqa: E731

    d_true = tmp_path / "mv_true"
    mesh_i23d.executar_i23d_step(
        {"id": "lyra.mv.01", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4},
        d_true, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    modelo_true = json.loads((d_true / "modelo.json").read_text(encoding="utf-8"))
    assert modelo_true.get("multiview_back") is True
    assert "back" in (modelo_true.get("vistas_ortograficas") or {})

    state["mv_back"] = False
    d_false = tmp_path / "mv_false"
    mesh_i23d.executar_i23d_step(
        {"id": "lyra.mv.02", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4},
        d_false, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    modelo_false = json.loads((d_false / "modelo.json").read_text(encoding="utf-8"))
    assert modelo_false.get("multiview_back") is not True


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
