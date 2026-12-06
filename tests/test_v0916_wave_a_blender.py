"""Independent RED-phase Blender 5.2 behavioral tests for Forge3D Wave A (v0.9.16)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import animacao, config, post, profiles

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


def _rodar_blender_script(tmp_path: Path, script_code: str, cfg_payload: dict[str, Any]) -> dict[str, Any]:
    blender = _exigir_blender()
    out_json = tmp_path / "out.json"
    cfg_path = tmp_path / "cfg.json"
    script_path = tmp_path / "run.py"
    payload = {**cfg_payload, "blender_dir": str(_BLENDER_DIR), "out_json": str(out_json)}
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    script_path.write_text(script_code, encoding="utf-8")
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
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout[-2500:]}\nSTDERR={proc.stderr[-2500:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. P0-1 Broad Shoulders & Scapula Weight Parity


_BROAD_SHOULDER_SCRIPT = r"""
import json, sys, traceback
import bpy, bmesh
from mathutils import Vector

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import autorig, autorig_marcos, autorig_pesos_limites, postprocess, postprocess_deform

def box(bm, c, sz):
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))

def seg(bm, p0, p1, w, d):
    p0, p1 = Vector(p0), Vector(p1)
    q = (p1 - p0).normalized().to_track_quat("Z", "Y")
    mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid

bpy.ops.wm.read_factory_settings(use_empty=True)
h = 2.40
bm = bmesh.new()
for s in (-1.0, 1.0):
    box(bm, (s * 0.22, 0.05, 0.05), (0.18, 0.30, 0.10))
    seg(bm, (s * 0.22, 0.0, 0.10), (s * 0.22, 0.0, 0.58), 0.16, 0.16)
    seg(bm, (s * 0.22, 0.0, 0.54), (s * 0.22, 0.0, 1.15), 0.22, 0.22)
    sh = Vector((s * 0.45, 0.0, 1.76))
    el = Vector((s * 0.62, 0.02, 1.36))
    wr = Vector((s * 0.74, 0.04, 1.02))
    tip = Vector((s * 0.80, 0.04, 0.90))
    box(bm, (s * 0.44, -0.02, 1.74), (0.22, 0.38, 0.24))
    seg(bm, sh, el, 0.18, 0.20)
    seg(bm, el, wr, 0.14, 0.14)
    seg(bm, wr, tip, 0.10, 0.06)

# Narrow waist w=0.11*h (total 0.22*h) up to 0.63*h -> smooth broad full-depth chest w=0.18*h (total 0.36*h) at 0.68..0.78*h
box(bm, (0.0, 0.0, 1.15), (0.52, 0.46, 0.22))
box(bm, (0.0, 0.0, 1.37), (0.22 * h, 0.20 * h, 0.30))
box(bm, (0.0, 0.0, 1.56), (0.26 * h, 0.20 * h, 0.08))
box(bm, (0.0, 0.0, 1.66), (0.32 * h, 0.20 * h, 0.12))
box(bm, (0.0, 0.0, 1.79), (0.37 * h, 0.20 * h, 0.18))
box(bm, (0.0, 0.0, 1.96), (0.18, 0.18, 0.18))
box(bm, (0.0, 0.0, 2.22), (0.28, 0.30, 0.36))

me = bpy.data.meshes.new("BroadGodotAA")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("BroadGodotAA", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
mod = obj.modifiers.new("VoxelWeld", "REMESH")
mod.mode = "VOXEL"
mod.voxel_size = 0.032
bpy.ops.object.modifier_apply(modifier=mod.name)
postprocess.reparar_malha(obj)

marcos = autorig_marcos.estimar_marcos(obj)
lim = autorig_pesos_limites._limites_anatomicos(marcos, tem_neck=True)
rig, _grupos = autorig.auto_rigar_humanoide(obj, "godot-humanoid-aa@1", postprocess.criar_armadura)
ger = autorig.aplicar_animacoes_multi(rig, cfg["clipes_aa"])
deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

vg_chest = obj.vertex_groups.get("Chest")
w_chest = {}
if vg_chest is not None:
    idx_c = vg_chest.index
    for v in obj.data.vertices:
        w = 0.0
        for g in v.groups:
            if g.group == idx_c:
                w = float(g.weight)
                break
        w_chest[v.index] = w

h_est = float(marcos["altura"])
tronco_max_x = float(lim["tronco_max_x"])
x_lim = max(tronco_max_x, abs(float(marcos["shoulder_x_R"]))) + 0.08 * h_est

max_edge_dw = 0.0
binary_cliffs = 0
checked_edges = 0
for e in obj.data.edges:
    v0, v1 = obj.data.vertices[e.vertices[0]], obj.data.vertices[e.vertices[1]]
    if v0.co.y < -0.02 * h_est and v1.co.y < -0.02 * h_est:
        if 0.64 * h_est <= v0.co.z <= 0.78 * h_est and 0.64 * h_est <= v1.co.z <= 0.78 * h_est:
            if 0.10 * h_est <= abs(v0.co.x) <= x_lim and 0.10 * h_est <= abs(v1.co.x) <= x_lim:
                wu, wv = w_chest.get(v0.index, 0.0), w_chest.get(v1.index, 0.0)
                dw = abs(wu - wv)
                checked_edges += 1
                if dw > max_edge_dw:
                    max_edge_dw = dw
                if min(wu, wv) < 0.05 and max(wu, wv) > 0.75:
                    binary_cliffs += 1

chest_scapula_verts = sum(
    1 for v in obj.data.vertices
    if v.co.y < -0.02 * h_est and 0.64 * h_est <= v.co.z <= 0.78 * h_est and w_chest.get(v.index, 0.0) > 0.05
)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "max_stretch": float(deform["max_stretch"]) if deform else 999.0,
    "torso_hw": float(marcos["torso_hw"]),
    "tronco_max_x": tronco_max_x,
    "checked_edges": checked_edges,
    "chest_scapula_verts": chest_scapula_verts,
    "max_edge_dw": round(max_edge_dw, 4),
    "binary_cliffs": binary_cliffs,
}))
"""


@pytest.mark.blender
def test_blender_p0_1_broad_shoulders_g16_and_scapula_chest_smooth(tmp_path: Path) -> None:
    perfil_aa = profiles.carregar("godot4-aa")
    clipes_aa = animacao.clipes(perfil_aa, "godot-humanoid-aa@1", ["slash_combo", "walk", "run"])
    res = _rodar_blender_script(tmp_path, _BROAD_SHOULDER_SCRIPT, {"clipes_aa": clipes_aa})
    assert float(res["max_stretch"]) <= 8.5, f"G16 stretch > 8.5 on broad-shoulder mesh: {res}"
    assert int(res["checked_edges"]) > 0 and int(res["chest_scapula_verts"]) > 0, res
    assert int(res["binary_cliffs"]) == 0, f"Binary 0->1 Chest weight cliff on posterior scapula: {res}"
    assert float(res["max_edge_dw"]) <= 0.70, f"Sharp Chest weight jump on posterior scapula: {res}"


# ------------------------------------------------------------------ 2. P1-3 Splayed A-pose Foot Marcos & Adduction


_SPLAYED_APOSE_SCRIPT = r"""
import json, sys
import bpy, bmesh
from mathutils import Vector

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import autorig, autorig_marcos, autorig_pose_natural, postprocess

def box(bm, c, sz):
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))

def seg(bm, p0, p1, w, d):
    p0, p1 = Vector(p0), Vector(p1)
    q = (p1 - p0).normalized().to_track_quat("Z", "Y")
    mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid

bpy.ops.wm.read_factory_settings(use_empty=True)
h = 1.80
bm = bmesh.new()
box(bm, (0.0, 0.0, 0.88), (0.46, 0.24, 0.18))
box(bm, (0.0, 0.0, 1.18), (0.38, 0.22, 0.46))
box(bm, (0.0, 0.0, 1.46), (0.12, 0.12, 0.12))
box(bm, (0.0, 0.0, 1.66), (0.22, 0.24, 0.28))
for s in (-1.0, 1.0):
    # Hips at +-0.10*h (0.18), splayed legs down to feet at +-0.15*h (0.27)
    seg(bm, (s * 0.10 * h, 0.0, 0.48 * h), (s * 0.13 * h, 0.0, 0.25 * h), 0.13, 0.13)
    seg(bm, (s * 0.13 * h, 0.0, 0.25 * h), (s * 0.15 * h, 0.0, 0.05 * h), 0.10, 0.10)
    box(bm, (s * 0.15 * h, 0.04, 0.045), (0.12, 0.24, 0.09))
    sh, el, wr = Vector((s * 0.20, 0.0, 1.36)), Vector((s * 0.44, 0.0, 1.12)), Vector((s * 0.64, 0.0, 0.88))
    seg(bm, sh, el, 0.10, 0.10)
    seg(bm, el, wr, 0.08, 0.08)
    seg(bm, wr, Vector((s * 0.70, 0.0, 0.80)), 0.07, 0.05)

me = bpy.data.meshes.new("SplayedHeroine")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("SplayedHeroine", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
mod = obj.modifiers.new("VoxelWeld", "REMESH")
mod.mode = "VOXEL"
mod.voxel_size = 0.030
bpy.ops.object.modifier_apply(modifier=mod.name)
postprocess.reparar_malha(obj)

marcos = autorig_marcos.estimar_marcos(obj)
rig, _ = autorig.auto_rigar_humanoide(obj, "godot-humanoid-aa@1", postprocess.criar_armadura)
ad_walk = autorig_pose_natural.calcular_aducao_perna_rig(rig, aducao_base_graus=4.5)
ad_run = autorig_pose_natural.calcular_aducao_perna_rig(rig, aducao_base_graus=6.0)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "altura": float(marcos["altura"]),
    "leg_x_L": float(marcos["leg_x_L"]),
    "leg_x_R": float(marcos["leg_x_R"]),
    "foot_x_L": marcos.get("foot_x_L"),
    "foot_x_R": marcos.get("foot_x_R"),
    "bone_foot_L_x": float(rig.data.bones["Foot.L"].head_local.x),
    "bone_foot_R_x": float(rig.data.bones["Foot.R"].head_local.x),
    "bone_upperleg_R_x": float(rig.data.bones["UpperLeg.R"].head_local.x),
    "ad_walk": ad_walk,
    "ad_run": ad_run,
}))
"""


@pytest.mark.blender
def test_blender_p1_3_splayed_apose_foot_marcos_and_adduction(tmp_path: Path) -> None:
    res = _rodar_blender_script(tmp_path, _SPLAYED_APOSE_SCRIPT, {})
    h = float(res["altura"])
    assert res["foot_x_L"] is not None and res["foot_x_R"] is not None, res
    fx_l, fx_r = float(res["foot_x_L"]), float(res["foot_x_R"])
    assert fx_l < 0.0 and fx_r > 0.0, res
    assert abs(fx_r) > abs(float(res["leg_x_R"])) + 0.015 * h, res

    assert abs(float(res["bone_foot_L_x"]) - fx_l) <= 0.025 * h, res
    assert abs(float(res["bone_foot_R_x"]) - fx_r) <= 0.025 * h, res
    assert abs(float(res["bone_foot_R_x"])) > abs(float(res["bone_upperleg_R_x"])) + 0.015 * h, res

    assert float(res["ad_walk"]["extra_graus"]) > 6.0, res
    assert float(res["ad_run"]["extra_graus"]) < float(res["ad_walk"]["extra_graus"]), res


# ------------------------------------------------------------------ 3. P1-2 Hair Crown Metallic Lock


_HAIR_CROWN_SCRIPT = r"""
import json, sys
from array import array
import bpy, bmesh
from mathutils import Matrix, Vector

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_bleed_pele, postprocess

bpy.ops.wm.read_factory_settings(use_empty=True)
h = 1.80
bm = bmesh.new()
# Head sphere at z in [1.44, 1.80] (0.80*h .. 1.00*h)
bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=24, radius=0.18, matrix=Matrix.Translation((0.0, 0.0, 1.62)))
# Subdivided chestplate & legs boxes for >= 400 polygons
ret_chest = bmesh.ops.create_cube(bm, size=1.0)
for v in ret_chest["verts"]:
    v.co = Vector((v.co.x * 0.44, v.co.y * 0.26, v.co.z * 0.49 + 1.195))
bmesh.ops.subdivide_edges(bm, edges=list({e for v in ret_chest["verts"] for e in v.link_edges}), cuts=4, use_grid_fill=True)

ret_legs = bmesh.ops.create_cube(bm, size=1.0)
for v in ret_legs["verts"]:
    v.co = Vector((v.co.x * 0.32, v.co.y * 0.20, v.co.z * 0.95 + 0.475))
bmesh.ops.subdivide_edges(bm, edges=list({e for v in ret_legs["verts"] for e in v.link_edges}), cuts=4, use_grid_fill=True)

bm.normal_update()
uv_lay = bm.loops.layers.uv.new("UVMap")

def map_quad(face, u0, u1, v0, v1):
    pts = [
        (u0, v0), (u1, v0), (u1, v1), (u0, v1),
    ]
    for i, lp in enumerate(face.loops):
        lp[uv_lay].uv = pts[i % len(pts)]

for f in bm.faces:
    c, n = f.calc_center_median(), f.normal
    if c.z >= 0.80 * h and n.z > 0.4:
        map_quad(f, 0.05, 0.45, 0.55, 0.95)  # top-left: dark hair crown
    elif 0.58 * h <= c.z <= 0.72 * h:
        map_quad(f, 0.55, 0.95, 0.55, 0.95)  # top-right: steel chestplate
    elif c.z >= 0.84 * h and n.y > 0.12 and n.z <= 0.4:
        map_quad(f, 0.05, 0.45, 0.05, 0.45)  # bottom-left: face skin
    else:
        map_quad(f, 0.55, 0.95, 0.05, 0.45)  # bottom-right: rest

bmesh.ops.triangulate(bm, faces=list(bm.faces))
bm.normal_update()

me = bpy.data.meshes.new("HairCrownHum")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("HairCrownHum", me)
bpy.context.collection.objects.link(obj)

px = 64
def make_img(name, cs, q_tl, q_tr, q_bl, q_br):
    img = bpy.data.images.new(name, width=px, height=px, alpha=False)
    img.colorspace_settings.name = cs
    buf = [0.0] * (px * px * 4)
    for y in range(px):
        for x in range(px):
            if y >= px // 2:
                val = q_tl if x < px // 2 else q_tr
            else:
                val = q_bl if x < px // 2 else q_br
            o = (y * px + x) * 4
            buf[o : o + 4] = val
    img.pixels.foreach_set(array("f", buf))
    return img

img_bc = make_img(
    "hc_bc", "sRGB",
    [0.03, 0.025, 0.02, 1.0],
    [0.45, 0.48, 0.52, 1.0],
    [0.62, 0.26, 0.16, 1.0],
    [0.25, 0.25, 0.28, 1.0],
)
img_hints = make_img(
    "hc_hints", "Non-Color",
    [0.85, 0.20, 1.0, 1.0],
    [0.85, 0.25, 1.0, 1.0],
    [0.85, 0.20, 1.0, 1.0],
    [0.10, 0.70, 1.0, 1.0],
)
img_dl = make_img(
    "hc_dl", "Non-Color",
    [0.05, 0.78, 1.0, 1.0],
    [0.85, 0.25, 1.0, 1.0],
    [0.05, 0.70, 1.0, 1.0],
    [0.10, 0.70, 1.0, 1.0],
)

res = bake_pbr_bleed_pele.travar_metalico_rosto_pele(
    bpy.context.scene, obj, img_hints, img_bc, px, "hair_crown",
    tipo_item="personagem_humanoide", img_dl_hints=img_dl,
)
out_buf = array("f", [0.0]) * (px * px * 4)
img_hints.pixels.foreach_get(out_buf)

def quad_stats(x0, x1, y0, y1):
    ms, rs = [], []
    for y in range(y0, y1):
        for x in range(x0, x1):
            o = (y * px + x) * 4
            ms.append(float(out_buf[o]))
            rs.append(float(out_buf[o + 1]))
    return sum(ms) / len(ms), sum(rs) / len(rs)

crown_m, crown_r = quad_stats(10, 22, 42, 54)
chest_m, chest_r = quad_stats(42, 54, 42, 54)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "res": res,
    "crown_met": crown_m,
    "crown_rough": crown_r,
    "chest_met": chest_m,
    "chest_rough": chest_r,
}))
"""


@pytest.mark.blender
def test_blender_p1_2_hair_crown_metallic_lock_preserves_steel_chestplate(tmp_path: Path) -> None:
    res = _rodar_blender_script(tmp_path, _HAIR_CROWN_SCRIPT, {})
    info = res["res"]
    assert info.get("aplicado") is True, res
    assert int(info["pixels_cabelo_travados"]) > 0, res
    assert float(res["crown_met"]) <= 0.15, f"Crown hair metallic not clamped: {res}"
    assert float(res["crown_rough"]) >= 0.45, f"Crown hair roughness not raised: {res}"
    assert float(res["chest_met"]) >= 0.70, f"Steel chestplate metallic clobbered: {res}"


# ------------------------------------------------------------------ 4. P0-2 Emissive Bilateral Regression Guard


_EMISSIVE_GUARD_SCRIPT = r"""
import json, sys
from array import array
import bpy, bmesh
from mathutils import Matrix

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_emissive

def build_cube():
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0.0, 0.0, 0.5)))
    bm.normal_update()
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        if f.normal.y > 0.5:
            pts = [(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45)]
        elif f.normal.y < -0.5:
            pts = [(0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)]
        else:
            pts = [(0.55, 0.05), (0.95, 0.05), (0.95, 0.45), (0.55, 0.45)]
        for i, lp in enumerate(f.loops):
            lp[uv_lay].uv = pts[i % len(pts)]
    me = bpy.data.meshes.new("EmCube")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new("EmCube", me)
    bpy.context.collection.objects.link(obj)
    return obj

px = 64
def solid_img(name, cs, rgba):
    im = bpy.data.images.new(name, width=px, height=px, alpha=True)
    im.colorspace_settings.name = cs
    im.pixels.foreach_set(array("f", rgba * (px * px)))
    return im

def island_mean_max(img, x0, x1, y0, y1):
    buf = array("f", [0.0]) * (px * px * 4)
    img.pixels.foreach_get(buf)
    vals = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            o = (y * px + x) * 4
            vals.append(max(buf[o], buf[o + 1], buf[o + 2]))
    return sum(vals) / len(vals), max(vals)

def run_case(bilateral):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_cube()
    img_em_hint = solid_img("em_hint", "Non-Color", [0.95, 0.95, 0.95, 1.0])
    img_origem = solid_img("orig", "sRGB", [0.20, 0.90, 1.00, 1.0])
    img_bc = solid_img("bc", "sRGB", [0.10, 0.10, 0.10, 1.0])
    img_out, _, ok = bake_pbr_emissive.assar_e_aplicar_emissive_uv0(
        bpy.context.scene, obj, cfg["saida_dir"], f"em_{int(bilateral)}", px, px,
        img_em_hint, img_origem, img_bc, None, bilateral=bilateral,
    )
    front_mean, _ = island_mean_max(img_out, 10, 22, 10, 22)
    back_mean, back_max = island_mean_max(img_out, 42, 54, 42, 54)
    return {"ok": bool(ok), "front_mean": front_mean, "back_mean": back_mean, "back_max": back_max}

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "single": run_case(False),
    "bilateral": run_case(True),
}))
"""


@pytest.mark.blender
def test_blender_p0_2_emissive_bilateral_false_vs_true_regression_guard(tmp_path: Path) -> None:
    res = _rodar_blender_script(tmp_path, _EMISSIVE_GUARD_SCRIPT, {"saida_dir": str(tmp_path)})
    single, bilat = res["single"], res["bilateral"]
    assert single["ok"] is True and bilat["ok"] is True, res
    assert float(single["front_mean"]) > 0.2, single
    assert float(single["back_mean"]) < 0.02 and float(single["back_max"]) < 0.02, single
    assert float(bilat["front_mean"]) > 0.2 and float(bilat["back_mean"]) > 0.2, bilat
