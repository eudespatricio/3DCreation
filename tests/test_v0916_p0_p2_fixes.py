"""Independent RED-phase behavioral tests for Forge3D v0.9.16 P0-P2 fixes."""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
import types
from array import array
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from blender import bake_pbr_bleed_pele
from forge3d import animacao, config, post, profiles, publish, sync
from forge3d.canonical import sha256_arquivo
from forge3d.providers import mesh, mesh_diag, mesh_i23d, mesh_trellis
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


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


class _Vec3:
    def __init__(self, xyz=(0.0, 0.0, 0.0)) -> None:
        self.x, self.y, self.z = float(xyz[0]), float(xyz[1]), float(xyz[2])

    def __getitem__(self, idx: int) -> float: return (self.x, self.y, self.z)[idx]
    def __sub__(self, other: _Vec3) -> _Vec3: return _Vec3((self.x - other.x, self.y - other.y, self.z - other.z))
    def __add__(self, other: _Vec3) -> _Vec3: return _Vec3((self.x + other.x, self.y + other.y, self.z + other.z))
    def __mul__(self, k: float) -> _Vec3: return _Vec3((self.x * k, self.y * k, self.z * k))
    def __truediv__(self, k: float) -> _Vec3: return _Vec3((self.x / k, self.y / k, self.z / k))
    def __iter__(self): return iter((self.x, self.y, self.z))
    def dot(self, other: _Vec3) -> float: return self.x * other.x + self.y * other.y + self.z * other.z
    def copy(self) -> _Vec3: return _Vec3((self.x, self.y, self.z))
    @property
    def length_squared(self) -> float: return self.x * self.x + self.y * self.y + self.z * self.z
    @property
    def length(self) -> float: return self.length_squared ** 0.5


def _rodar_blender_script(tmp_path: Path, script_code: str, cfg_payload: dict[str, Any]) -> dict[str, Any]:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    out_json = tmp_path / "out.json"
    cfg_path = tmp_path / "cfg.json"
    script_path = tmp_path / "run.py"
    cfg_path.write_text(json.dumps({**cfg_payload, "blender_dir": str(_BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
    script_path.write_text(script_code, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
        capture_output=True, text=True, timeout=240, check=False,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout[-2000:]}\nSTDERR={proc.stderr[-2000:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. P0-1 Rear Boot Hips=1.0 & sem_alcance Leg Preservation


def test_p0_1_pesos_ilha_geodesicos_sem_alcance_rear_boot_vs_back_cape(monkeypatch: pytest.MonkeyPatch) -> None:
    if "mathutils" not in sys.modules:
        mod_mu = types.ModuleType("mathutils")
        mod_mu.Vector = _Vec3  # type: ignore[attr-defined]
        mod_mu.Matrix = object  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "mathutils", mod_mu)
    if "bpy" not in sys.modules:
        monkeypatch.setitem(sys.modules, "bpy", types.ModuleType("bpy"))

    from blender import autorig_pesos_geo, autorig_pesos_limites

    h = 1.74
    m = {
        "z_min": 0.0, "z_max": h, "altura": h, "cy": 0.0, "torso_hw": 0.17, "neck_hw": 0.06,
        "leg_top_z": 0.76, "hip_z": 0.85, "spine_z": 0.94, "spine1_z": 1.04, "chest_z": 1.14,
        "chest_top_z": 1.32, "neck_z": 1.44, "head_top_z": h, "knee_z": 0.43, "ankle_z": 0.11,
        "leg_x_L": -0.14, "leg_x_R": 0.14, "foot_x_L": -0.14, "foot_x_R": 0.14, "foot_y": 0.14, "toe_y": 0.19,
        "shoulder_z": 1.28, "shoulder_x_L": -0.22, "shoulder_x_R": 0.22, "elbow_x_L": -0.36, "elbow_x_R": 0.36,
        "braco_L": {"shoulder": _Vec3((-0.22, 0.0, 1.28)), "elbow": _Vec3((-0.36, 0.0, 1.02)), "wrist": _Vec3((-0.46, 0.02, 0.76)), "tip": _Vec3((-0.50, 0.02, 0.66))},
        "braco_R": {"shoulder": _Vec3((0.22, 0.0, 1.28)), "elbow": _Vec3((0.36, 0.0, 1.02)), "wrist": _Vec3((0.46, 0.02, 0.76)), "tip": _Vec3((0.50, 0.02, 0.66))},
    }
    ossos = [
        {"nome": n, "pai": p, "cabeca": c, "cauda": t}
        for n, p, c, t in (
            ("Root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.1)),
            ("Hips", "Root", (0.0, 0.0, 0.85), (0.0, 0.0, 0.94)),
            ("Spine", "Hips", (0.0, 0.0, 0.94), (0.0, 0.0, 1.14)),
            ("Chest", "Spine", (0.0, 0.0, 1.14), (0.0, 0.0, 1.32)),
            ("Neck", "Chest", (0.0, 0.0, 1.32), (0.0, 0.0, 1.44)),
            ("Head", "Neck", (0.0, 0.0, 1.44), (0.0, 0.0, h)),
            ("Shoulder.L", "Chest", (-0.06, 0.0, 1.28), (-0.22, 0.0, 1.28)),
            ("UpperArm.L", "Shoulder.L", (-0.22, 0.0, 1.28), (-0.36, 0.0, 1.02)),
            ("Shoulder.R", "Chest", (0.06, 0.0, 1.28), (0.22, 0.0, 1.28)),
            ("UpperArm.R", "Shoulder.R", (0.22, 0.0, 1.28), (0.36, 0.0, 1.02)),
            ("UpperLeg.L", "Hips", (-0.14, 0.0, 0.82), (-0.14, 0.0, 0.43)),
            ("LowerLeg.L", "UpperLeg.L", (-0.14, 0.0, 0.43), (-0.14, 0.0, 0.11)),
            ("Foot.L", "LowerLeg.L", (-0.14, 0.0, 0.11), (-0.14, 0.14, 0.03)),
            ("UpperLeg.R", "Hips", (0.14, 0.0, 0.82), (0.14, 0.0, 0.43)),
            ("LowerLeg.R", "UpperLeg.R", (0.14, 0.0, 0.43), (0.14, 0.0, 0.11)),
            ("Foot.R", "LowerLeg.R", (0.14, 0.0, 0.11), (0.14, 0.14, 0.03)),
        )
    ]
    pts = [
        (0.0, -0.02, 0.88), (0.0, 0.02, 0.90), (0.0, 0.0, 1.05), (0.0, -0.03, 1.24),
        (0.0, 0.0, 1.38), (0.0, 0.0, 1.56), (-0.18, 0.0, 1.28), (0.18, 0.0, 1.28),
        (-0.14, 0.0, 0.60), (-0.14, -0.03, 0.27), (-0.14, 0.0, 0.06),
        (0.14, 0.0, 0.60), (0.14, -0.03, 0.39), (0.14, -0.03, 0.32), (0.14, -0.03, 0.25),
        (0.14, -0.03, 0.18), (0.14, 0.0, 0.06),
        (0.14, -0.062 * h, 0.155 * h), (0.14, -0.064 * h, 0.15 * h), (0.14, -0.065 * h, 0.14 * h), (0.14, -0.066 * h, 0.135 * h),  # 17..20 rear boot cuff -> sem_alcance
        (0.12, -0.06 * h, 1.30), (0.12, -0.085 * h, 0.14 * h),       # 21..22 back cape from shoulder top
    ]
    coords = [_Vec3(p) for p in pts]
    coords_xyz = [tuple(p) for p in pts]
    adj: list[list[tuple[int, float]]] = [[] for _ in pts]

    def link(u: int, v: int, dist: float | None = None) -> None:
        w = (coords[u] - coords[v]).length if dist is None else dist
        adj[u].append((v, w))
        adj[v].append((u, w))

    for u, v in ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (3, 6), (3, 7), (0, 8), (8, 9), (9, 10), (0, 11), (11, 12), (12, 13), (13, 14), (14, 15), (15, 16), (3, 21)):
        link(u, v)
    for u, v, d in ((14, 17, 0.50 * h), (17, 18, 0.02 * h), (18, 19, 0.02 * h), (19, 20, 0.02 * h), (21, 22, 0.32 * h)):
        link(u, v, d)

    b = autorig_pesos_limites._limites_anatomicos(m, tem_neck=True)
    vi_boot, vi_cape = 20, 22
    assert coords_xyz[vi_boot][2] < m["knee_z"] + 0.02 * h and coords_xyz[vi_boot][1] < m["cy"] - 0.055 * h
    assert abs(coords_xyz[vi_boot][0]) > b["x_tol_leg"]

    pesos = autorig_pesos_geo._pesos_ilha_geodesicos(
        list(range(len(pts))), adj, coords, coords_xyz, ossos, m, bracos_baixos=True
    )
    assert pesos is not None
    w_boot, w_cape = dict(pesos[vi_boot]), dict(pesos[vi_cape])
    leg_bones = ("UpperLeg.R", "LowerLeg.R", "Foot.R", "UpperLeg.L", "LowerLeg.L", "Foot.L")
    assert w_boot.get("Hips", 0.0) < 0.5, f"Rear boot in sem_alcance received Hips dominance: {w_boot}"
    assert sum(w_boot.get(n, 0.0) for n in ("UpperLeg.R", "LowerLeg.R", "Foot.R")) > 0.5, w_boot
    assert sum(w_cape.get(n, 0.0) for n in leg_bones) == pytest.approx(0.0), f"Back cape leaked leg weight: {w_cape}"


_BLENDER_MESH_HELPERS = r"""
def box(bm, c, sz):
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))

def seg(bm, p0, p1, w, d):
    p0, p1 = Vector(p0), Vector(p1)
    q = (p1 - p0).normalized().to_track_quat("Z", "Y")
    mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid

def weld(bm, nome, vs):
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    mod = obj.modifiers.new("V", "REMESH")
    mod.mode = "VOXEL"; mod.voxel_size = vs
    bpy.ops.object.modifier_apply(modifier=mod.name)
    postprocess.reparar_malha(obj)
    return obj
"""

_REAR_BOOT_SCRIPT = (
    "import json, sys\nimport bpy, bmesh\nfrom mathutils import Vector\n"
    "cfg = json.loads(open(sys.argv[-1], encoding='utf-8').read())\n"
    "sys.path.insert(0, cfg['blender_dir'])\n"
    "import autorig, autorig_marcos, autorig_pesos_limites, postprocess, postprocess_deform\n"
    + _BLENDER_MESH_HELPERS
    + r"""
bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()
for s in (-1.0, 1.0):
    box(bm, (s * 0.14, 0.04, 0.04), (0.11, 0.22, 0.08))
    seg(bm, (s * 0.14, 0.0, 0.08), (s * 0.14, 0.0, 0.44), 0.075, 0.075)
    seg(bm, (s * 0.14, 0.0, 0.42), (s * 0.14, 0.0, 0.85), 0.095, 0.095)
    seg(bm, (s * 0.14, -0.04, 0.82), (s * 0.14, -0.112, 0.78), 0.09, 0.025)
    seg(bm, (s * 0.14, -0.112, 0.79), (s * 0.14, -0.112, 0.215), 0.09, 0.025)
    sh, el, wr, tip = Vector((s * 0.22, 0.0, 1.32)), Vector((s * 0.36, 0.0, 1.06)), Vector((s * 0.46, 0.02, 0.80)), Vector((s * 0.50, 0.02, 0.70))
    seg(bm, sh, el, 0.10, 0.10); seg(bm, el, wr, 0.08, 0.08); seg(bm, wr, tip, 0.06, 0.04)
box(bm, (0.0, 0.0, 0.84), (0.36, 0.18, 0.18))
box(bm, (0.0, 0.0, 1.12), (0.34, 0.20, 0.42))
box(bm, (0.0, 0.0, 1.40), (0.12, 0.12, 0.14))
box(bm, (0.0, 0.0, 1.60), (0.20, 0.22, 0.28))

obj = weld(bm, "RearBootHum", 0.018)
marcos = autorig_marcos.estimar_marcos(obj)
lim = autorig_pesos_limites._limites_anatomicos(marcos, tem_neck=True)
rig, _ = autorig.auto_rigar_humanoide(obj, "godot-humanoid-aa@1", postprocess.criar_armadura)
ger = autorig.aplicar_animacoes_multi(rig, cfg["clipes_aa"])
deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

h_est, cy = float(marcos["altura"]), float(marcos.get("cy", 0.0))
knee_z, x_tol_leg = float(marcos["knee_z"]), float(lim["x_tol_leg"])
vg_h = obj.vertex_groups.get("Hips")
idx_h = vg_h.index if vg_h else -1
checked = rear_checked = hips_ge_05 = hips_eq_1 = 0
for v in obj.data.vertices:
    if v.co.z < knee_z + 0.02 * h_est and abs(v.co.x) > x_tol_leg and v.co.y >= cy - 0.08 * h_est:
        checked += 1
        rear_checked += int(v.co.y < cy - 0.055 * h_est)
        wh = next((float(g.weight) for g in v.groups if g.group == idx_h), 0.0)
        hips_ge_05 += int(wh >= 0.5)
        hips_eq_1 += int(wh >= 0.999)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "max_stretch": float(deform["max_stretch"]) if deform else 999.0,
    "checked": checked, "rear_checked": rear_checked, "hips_ge_05": hips_ge_05, "hips_eq_1": hips_eq_1,
}))
"""
)


@pytest.mark.blender
def test_blender_p0_1_rear_boot_hips_regression_and_stretch(tmp_path: Path) -> None:
    clipes_aa = animacao.clipes(profiles.carregar("godot4-aa"), "godot-humanoid-aa@1", ["ride_idle", "walk"])
    res = _rodar_blender_script(tmp_path, _REAR_BOOT_SCRIPT, {"clipes_aa": clipes_aa})
    assert int(res["checked"]) > 0 and int(res["rear_checked"]) > 0, res
    assert int(res["hips_eq_1"]) == 0, f"Hips==1.0 regression on rear lower-leg/boot: {res}"
    assert int(res["hips_ge_05"]) == 0, f"Hips>=0.5 leak on lower-leg/boot: {res}"
    assert float(res["max_stretch"]) <= 8.5, f"G16 stretch > 8.5 in ride_idle/walk: {res}"


# ------------------------------------------------------------------ 2. P0-2 Broad-Shouldered Posterior Axilla Seam


_AXILLA_SEAM_SCRIPT = (
    "import json, sys\nimport bpy, bmesh\nfrom mathutils import Vector\n"
    "cfg = json.loads(open(sys.argv[-1], encoding='utf-8').read())\n"
    "sys.path.insert(0, cfg['blender_dir'])\n"
    "import autorig, autorig_marcos, autorig_pesos_limites, postprocess, postprocess_deform\n"
    + _BLENDER_MESH_HELPERS
    + r"""
bpy.ops.wm.read_factory_settings(use_empty=True)
h = 2.40
bm = bmesh.new()
for s in (-1.0, 1.0):
    box(bm, (s * 0.22, 0.05, 0.05), (0.18, 0.30, 0.10))
    seg(bm, (s * 0.22, 0.0, 0.10), (s * 0.22, 0.0, 0.58), 0.16, 0.16)
    seg(bm, (s * 0.22, 0.0, 0.54), (s * 0.22, 0.0, 1.15), 0.22, 0.22)
    sh, el, wr, tip = Vector((s * 0.45, 0.0, 1.76)), Vector((s * 0.64, 0.0, 1.34)), Vector((s * 0.76, 0.04, 1.00)), Vector((s * 0.82, 0.04, 0.88))
    box(bm, (s * 0.44, -0.02, 1.74), (0.24, 0.38, 0.24))
    box(bm, (s * 0.42, -0.14, 1.56), (0.30, 0.20, 0.22))
    seg(bm, sh, el, 0.20, 0.22); seg(bm, el, wr, 0.15, 0.15); seg(bm, wr, tip, 0.10, 0.06)
box(bm, (0.0, 0.0, 1.15), (0.52, 0.46, 0.22))
box(bm, (0.0, 0.0, 1.37), (0.22 * h, 0.20 * h, 0.30))
box(bm, (0.0, 0.0, 1.56), (0.28 * h, 0.20 * h, 0.12))
box(bm, (0.0, 0.0, 1.66), (0.34 * h, 0.20 * h, 0.14))
box(bm, (0.0, 0.0, 1.79), (0.37 * h, 0.20 * h, 0.18))
box(bm, (0.0, 0.0, 1.96), (0.18, 0.18, 0.18))
box(bm, (0.0, 0.0, 2.22), (0.28, 0.30, 0.36))

obj = weld(bm, "BroadAxilla", 0.032)
marcos = autorig_marcos.estimar_marcos(obj)
lim = autorig_pesos_limites._limites_anatomicos(marcos, tem_neck=True)
rig, _ = autorig.auto_rigar_humanoide(obj, "godot-humanoid-aa@1", postprocess.criar_armadura)
ger = autorig.aplicar_animacoes_multi(rig, cfg["clipes_aa"])
deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

def vw(bone):
    vg = obj.vertex_groups.get(bone)
    if vg is None:
        return {}
    idx = vg.index
    return {v.index: next((float(g.weight) for g in v.groups if g.group == idx), 0.0) for v in obj.data.vertices}

wc, wul, wur = vw("Chest"), vw("UpperArm.L"), vw("UpperArm.R")
h_est, cy = float(marcos["altura"]), float(marcos.get("cy", 0.0))
z_lo, z_hi = lim["arm_z_cut_lo"] - 0.02 * h_est, lim["arm_z_cut"] + 0.05 * h_est
x_lo, x_hi = lim["arm_root_x"], lim["tronco_max_x"]

checked_edges = abrupt_flips = 0
max_pair = [0.0, 0.0]
for e in obj.data.edges:
    v0, v1 = obj.data.vertices[e.vertices[0]], obj.data.vertices[e.vertices[1]]
    if v0.co.y < cy - 0.02 * h_est and v1.co.y < cy - 0.02 * h_est and z_lo <= v0.co.z <= z_hi and z_lo <= v1.co.z <= z_hi and x_lo <= abs(v0.co.x) <= x_hi and x_lo <= abs(v1.co.x) <= x_hi:
        checked_edges += 1
        wu = wul if (v0.co.x + v1.co.x) < 0.0 else wur
        dc, da = abs(wc.get(v0.index, 0.0) - wc.get(v1.index, 0.0)), abs(wu.get(v0.index, 0.0) - wu.get(v1.index, 0.0))
        if dc > 0.45 and da > 0.45:
            abrupt_flips += 1
            if min(dc, da) > min(max_pair):
                max_pair = [round(dc, 4), round(da, 4)]

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "max_stretch": float(deform["max_stretch"]) if deform else 999.0,
    "arms_abducted": float(lim.get("arms_abducted", 0.0)),
    "elbow_below_cut": float(marcos["braco_R"]["elbow"][2]) < float(lim["arm_z_cut"]),
    "bracos_baixos": float(marcos["braco_R"]["tip"][2]) < float(marcos["shoulder_z"]) - 0.12 * h_est,
    "checked_edges": checked_edges, "abrupt_flips": abrupt_flips, "max_pair": max_pair,
}))
"""
)


@pytest.mark.blender
def test_blender_p0_2_broad_shoulder_posterior_axilla_no_abrupt_seam(tmp_path: Path) -> None:
    clipes_aa = animacao.clipes(profiles.carregar("godot4-aa"), "godot-humanoid-aa@1", ["jump", "slash_combo", "cast"])
    res = _rodar_blender_script(tmp_path, _AXILLA_SEAM_SCRIPT, {"clipes_aa": clipes_aa})
    assert res["arms_abducted"] == 1.0 and res["elbow_below_cut"] and res["bracos_baixos"], res
    assert int(res["checked_edges"]) > 0, res
    assert float(res["max_stretch"]) <= 8.5, f"G16 stretch > 8.5 on broad-shoulder axilla: {res}"
    assert int(res["abrupt_flips"]) == 0, f"Abrupt Chest<->UpperArm edge flip in posterior axilla: {res}"


# ------------------------------------------------------------------ 3. P1-1 sync --limpar Orphan .png.import Cleanup


def test_p1_1_sync_limpar_removes_orphan_import_sidecars_and_preserves_valid(tmp_path: Path) -> None:
    asset_id = "hero.sync.01"
    origem, staging = tmp_path / "origem_ext4", tmp_path / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    glb = _glb_bytes(no_nome=asset_id)
    (staging / f"{asset_id}.glb").write_bytes(glb)
    tex_name = f"{asset_id}_baseColor.png"
    Image.new("RGB", (64, 64), (160, 120, 90)).save(staging / tex_name)

    man = {
        "schema": "forge3d/manifest@3", "asset_id": asset_id, "projeto": "demo", "perfil": "godot4",
        "rota": "mesh", "tags": ["sync"], "spec_hash": "sha256:" + "a" * 64, "pipeline_version": "0.9.16",
        "determinism": "D2", "providers": {"geometry": {"name": "mesh", "version": "0.1.12", "license": "MIT", "seed": 1}},
        "geometry": {"triangulos": 12, "vertices": 8, "bbox_m": [1.0, 1.0, 1.0], "materiais": 1},
        "unidades_export": {"metros_por_unidade": 1.0, "escala_saida": 1.0}, "animacoes": [], "rig": None,
        "lod": [{"nivel": 0, "triangulos": 12, "arquivo": f"{asset_id}.glb"}], "colisao": {"tipo": "none", "partes": 0},
        "files": [
            {"caminho": f"{asset_id}.glb", "papel": "mesh", "sha256": sha256_arquivo(staging / f"{asset_id}.glb"), "bytes": len(glb)},
            {"caminho": tex_name, "papel": "textura", "sha256": sha256_arquivo(staging / tex_name), "bytes": (staging / tex_name).stat().st_size},
        ],
        "qc": {"aprovado": True, "gates": [
            {"id": "G2", "status": "ok", "medido": {"esperado_m": 1.0, "pivo_regra": "base"}},
            {"id": "G9", "status": "ok", "medido": {"triangulos": 12, "limite": 500}},
        ]},
        "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "fixture"},
        "origem_spec": {"arquivo": "lote.yaml", "hash": "sha256:" + "a" * 64},
        "run_id": "run-sync-p1-1", "created_at": "2026-11-30T00:00:00Z",
    }
    publish.publicar(staging, origem, man, "run-sync-p1-1")

    alvo = tmp_path / "godot_alvo"
    (alvo / ".godot").mkdir(parents=True)
    (alvo / "project.godot").write_text('[application]\nconfig/name="test"\n', encoding="utf-8")
    (alvo / ".godot" / "uid_cache.bin").write_bytes(b"uidcache")
    orphans = [f"old_boss_{i}.png.import" for i in range(4)] + ["old_boss_extra.png", "old_boss_extra.png.import", "old_boss.glb.import"]
    for name in orphans:
        (alvo / name).write_text("[remap]\n", encoding="utf-8")
    valid_sidecars = [f"{asset_id}_baseColor.png.import", f"{asset_id}.glb.import", f"{asset_id}.glb.uid", "forge3d_assets.gd.uid"]
    for name in valid_sidecars:
        (alvo / name).write_text("uid://keep\n" if name.endswith(".uid") else "[remap]\n", encoding="utf-8")

    rel = sync.executar(origem, alvo, limpar=True)
    assert rel["ok"] is True
    removidos = set(rel["removidos"])
    for name in orphans:
        assert not (alvo / name).exists(), f"Orphan not removed: {name}"
        assert name in removidos, f"Orphan missing from rel['removidos']: {name}"
    for name in valid_sidecars + ["forge3d_assets.gd", "project.godot"]:
        assert (alvo / name).is_file(), f"Valid file lost: {name}"
    assert (alvo / ".godot" / "uid_cache.bin").is_file()


# ------------------------------------------------------------------ 4. P1-2 Closed Metallic Helmet vs Uncovered Face Lock


def _executar_casos_p1_2(mod):
    px = 16
    face_idxs = [y * px + x for y in range(4, 12) for x in range(4, 12)]
    crown_idxs = [y * px + x for y in range(12, 16) for x in range(2, 14)]
    collar_idxs = [y * px + x for y in range(2, 4) for x in range(2, 14)]
    head_idxs = [y * px + x for y in range(2, 16) for x in range(2, 14)]
    face_mask = [i in set(face_idxs) for i in range(px * px)]
    crown_mask = [i in set(crown_idxs) for i in range(px * px)]
    head_mask = [i in set(head_idxs) for i in range(px * px)]

    def _put(arr, idxs, val):
        for i in idxs:
            arr[i * 4 : i * 4 + 4] = array("f", val)

    hints_a = array("f", [0.88, 0.28, 1.0, 1.0] * (px * px))
    bc_a = array("f", [0.06, 0.06, 0.07, 1.0] * (px * px))
    _put(bc_a, face_idxs[:21], [0.26, 0.16, 0.13, 1.0])
    _put(hints_a, face_idxs[58:] + crown_idxs[44:], [0.10, 0.55, 1.0, 1.0])
    res_a = mod.aplicar_trava_metalico_rosto_buf(hints_a, bc_a, face_mask, head_mask, px, px, px, crown_mask_sub=crown_mask)

    hints_b = array("f", [0.05, 0.60, 1.0, 1.0] * (px * px))
    bc_b = array("f", [0.25, 0.25, 0.28, 1.0] * (px * px))
    _put(bc_b, face_idxs, [0.55, 0.36, 0.27, 1.0])
    _put(hints_b, face_idxs[54:], [0.85, 0.25, 1.0, 1.0])
    _put(bc_b, crown_idxs, [0.02, 0.018, 0.015, 1.0])
    _put(hints_b, crown_idxs, [0.85, 0.25, 1.0, 1.0])
    _put(bc_b, collar_idxs, [0.45, 0.48, 0.52, 1.0])
    _put(hints_b, collar_idxs, [0.85, 0.25, 1.0, 1.0])
    res_b = mod.aplicar_trava_metalico_rosto_buf(hints_b, bc_b, face_mask, head_mask, px, px, px, crown_mask_sub=crown_mask)

    return res_a, res_b, [float(hints_a[i * 4]) for i in face_idxs[:58] + crown_idxs[:44]], [
        float(min(hints_b[i * 4] for i in collar_idxs)),
        float(max(hints_b[i * 4] for i in face_idxs)),
        float(max(hints_b[i * 4] for i in crown_idxs)),
    ]


def _assert_casos_p1_2(res_a: dict[str, Any], res_b: dict[str, Any], helm_mets: list[float], open_stats: list[float]) -> None:
    assert res_a["rosto_descoberto"] is False and res_a["aplicado"] is False, res_a
    assert res_a["pixels_travados"] == 0 and res_a["pixels_cabelo_travados"] == 0, res_a
    assert min(helm_mets) >= 0.85, f"Metallic helmet clobbered: min={min(helm_mets)}"
    assert res_b["rosto_descoberto"] is True and res_b["aplicado"] is True, res_b
    assert res_b["pixels_travados"] > 0 and res_b["pixels_cabelo_travados"] > 0, res_b
    collar_min, face_max, crown_max = open_stats
    assert face_max == pytest.approx(0.0)
    assert crown_max <= 0.12 + 1e-6
    assert collar_min >= 0.80


def test_p1_2_trava_metalico_pure_python_path(monkeypatch: pytest.MonkeyPatch) -> None:
    orig_np = bake_pbr_bleed_pele.np
    if orig_np is not None:
        _assert_casos_p1_2(*_executar_casos_p1_2(bake_pbr_bleed_pele))
    monkeypatch.setattr(bake_pbr_bleed_pele, "np", None)
    _assert_casos_p1_2(*_executar_casos_p1_2(bake_pbr_bleed_pele))


@pytest.mark.blender
def test_blender_p1_2_trava_metalico_numpy_path(tmp_path: Path) -> None:
    script = (
        "import json, sys\nfrom array import array\n"
        "cfg = json.loads(open(sys.argv[-1], encoding='utf-8').read())\n"
        "sys.path.insert(0, cfg['blender_dir'])\nimport bake_pbr_bleed_pele\n"
        "assert bake_pbr_bleed_pele.np is not None\n"
        + inspect.getsource(_executar_casos_p1_2)
        + "\nres_a, res_b, helm_mets, open_stats = _executar_casos_p1_2(bake_pbr_bleed_pele)\n"
        "open(cfg['out_json'], 'w', encoding='utf-8').write(json.dumps({'res_a': res_a, 'res_b': res_b, 'helm_mets': helm_mets, 'open_stats': open_stats}))\n"
    )
    res = _rodar_blender_script(tmp_path, script, {})
    _assert_casos_p1_2(res["res_a"], res["res_b"], res["helm_mets"], res["open_stats"])


# ------------------------------------------------------------------ 5. P2-1 multiview_back Cleared Single-View Ignored Flag


def test_p2_1_mesh_i23d_multiview_back_clears_single_view_ignored_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _rgba(name: str) -> Path:
        p = tmp_path / name
        Image.new("RGBA", (32, 32), (180, 90, 70, 255)).save(p)
        return p

    v_f, v_b, v_l, v_r = _rgba("f.png"), _rgba("b.png"), _rgba("l.png"), _rgba("r.png")
    cmeta_2 = {"vistas": {"front": str(v_f), "back": str(v_b)}}
    cmeta_4 = {"vistas": {"front": str(v_f), "back": str(v_b), "left": str(v_l), "right": str(v_r)}}
    mv_flag = {"on": True}

    def _fake_tr(_it, dest: Path, _im: Path, _env: dict[str, str], **_kw: Any):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "modelo.glb").write_bytes(_glb_bytes())
        return {"ok": True, "provedor": "trellis2_local", **({"multiview_back": True} if mv_flag["on"] else {})}

    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", _fake_tr)
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {"report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []}  # noqa: E731

    d_a = tmp_path / "case_a"
    mesh_i23d.executar_i23d_step({"id": "hero.mv.01", "tipo": "personagem_humanoide", "rota": "i23d"}, d_a, v_f, cmeta_2, {}, 0.0, noop_pg, noop_dl)
    res_a = json.loads((d_a / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res_a.get("multiview_back") is True and res_a.get("vistas_extras_ignoradas_single_view") is not True, res_a

    d_b = tmp_path / "case_b"
    mesh_i23d.executar_i23d_step({"id": "hero.mv.02", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4}, d_b, v_f, cmeta_4, {}, 0.0, noop_pg, noop_dl)
    res_b = json.loads((d_b / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res_b.get("multiview_back") is True and res_b.get("vistas_extras_ignoradas_single_view") is not True, res_b

    mv_flag["on"] = False
    d_c = tmp_path / "case_c"
    mesh_i23d.executar_i23d_step({"id": "hero.sv.03", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4}, d_c, v_f, cmeta_4, {}, 0.0, noop_pg, noop_dl)
    res_c = json.loads((d_c / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res_c.get("vistas_extras_ignoradas_single_view") is True, res_c
