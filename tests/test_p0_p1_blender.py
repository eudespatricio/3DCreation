"""Testes independentes P1 (@pytest.mark.blender, RED phase) — blender/stress_poses.py no Blender 5.2."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


def _exigir_blender() -> str:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


_STRESS_BLENDER_SCRIPT = """
import json, sys, traceback
import bpy, bmesh

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])

out = {}
try:
    import postprocess
    import stress_poses

    def _add_subdivided_box(bm, cx, cy, cz, sx, sy, sz, cuts=2):
        ret = bmesh.ops.create_cube(bm, size=1.0)
        verts = ret["verts"]
        for v in verts:
            v.co.x = cx + v.co.x * sx
            v.co.y = cy + v.co.y * sy
            v.co.z = cz + v.co.z * sz
        edges = [e for e in bm.edges if all(v in verts for v in e.verts)]
        bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)

    def _build_rig_and_mesh(prefix, roblox=False, bad_seam=False):
        postprocess.limpar_cena()
        arm_data = bpy.data.armatures.new(f"{prefix}_Arm")
        rig = bpy.data.objects.new(f"{prefix}_Rig", arm_data)
        bpy.context.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        eb = arm_data.edit_bones
        b_hips = eb.new("HumanoidRootPart" if roblox else "Hips")
        b_hips.head, b_hips.tail = (0.0, 0.0, 0.85), (0.0, 0.0, 1.05)

        names = (
            ("LeftUpperArm", "RightUpperArm", "LeftUpperLeg", "RightUpperLeg")
            if roblox
            else ("UpperArm.L", "UpperArm.R", "UpperLeg.L", "UpperLeg.R")
        )
        specs = [
            (names[0], (-0.22, 0.0, 1.40), (-0.65, 0.0, 1.35)),
            (names[1], (0.22, 0.0, 1.40), (0.65, 0.0, 1.35)),
            (names[2], (-0.12, 0.0, 0.85), (-0.12, 0.0, 0.35)),
            (names[3], (0.12, 0.0, 0.85), (0.12, 0.0, 0.35)),
        ]
        for bname, head, tail in specs:
            b = eb.new(bname)
            b.head, b.tail = head, tail
            b.parent = b_hips
        bpy.ops.object.mode_set(mode="OBJECT")

        bm = bmesh.new()
        _add_subdivided_box(bm, 0.0, 0.0, 1.15, 0.36, 0.20, 0.60, cuts=2)
        _add_subdivided_box(bm, -0.44, 0.0, 1.37, 0.44, 0.12, 0.12, cuts=2)
        _add_subdivided_box(bm, 0.44, 0.0, 1.37, 0.44, 0.12, 0.12, cuts=2)
        _add_subdivided_box(bm, -0.12, 0.0, 0.55, 0.14, 0.14, 0.50, cuts=2)
        _add_subdivided_box(bm, 0.12, 0.0, 0.55, 0.14, 0.14, 0.50, cuts=2)
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        me = bpy.data.meshes.new(f"{prefix}_Mesh")
        bm.to_mesh(me)
        bm.free()
        me.update()

        obj = bpy.data.objects.new(f"{prefix}_Obj", me)
        bpy.context.collection.objects.link(obj)
        obj.parent = rig
        mod = obj.modifiers.new(name="Armature", type="ARMATURE")
        mod.object = rig

        bone_names = ["HumanoidRootPart" if roblox else "Hips", *names]
        vgs = {n: obj.vertex_groups.new(name=n) for n in bone_names}
        for idx, v in enumerate(obj.data.vertices):
            x, z = v.co.x, v.co.z
            if x < -0.22 and z > 1.25:
                if bad_seam and x > -0.45:
                    vgs[bone_names[0]].add([idx], 1.0, "REPLACE")
                else:
                    vgs[names[0]].add([idx], 1.0, "REPLACE")
            elif x > 0.22 and z > 1.25:
                vgs[names[1]].add([idx], 1.0, "REPLACE")
            elif x < 0.0 and z <= 0.85:
                vgs[names[2]].add([idx], 1.0, "REPLACE")
            elif x >= 0.0 and z <= 0.85:
                vgs[names[3]].add([idx], 1.0, "REPLACE")
            else:
                vgs[bone_names[0]].add([idx], 1.0, "REPLACE")
        return obj, rig

    def _snapshot_pose(rig):
        return {
            pb.name: (
                pb.rotation_mode,
                [float(x) for x in pb.location],
                [float(x) for x in pb.rotation_quaternion],
                [float(x) for x in pb.rotation_euler],
                [float(x) for x in pb.scale],
            )
            for pb in rig.pose.bones
        }

    # 1) Metadata das poses canonicas
    poses_padrao = stress_poses.POSES_STRESS_PADRAO
    out["poses_is_tuple"] = isinstance(poses_padrao, tuple)
    out["poses_count"] = len(poses_padrao)
    out["poses_dump"] = json.loads(json.dumps(list(poses_padrao), default=str))

    # 2) Unskinned retorna None
    postprocess.limpar_cena()
    bm_u = bmesh.new()
    bmesh.ops.create_cube(bm_u, size=0.5)
    me_u = bpy.data.meshes.new("unskinned")
    bm_u.to_mesh(me_u)
    bm_u.free()
    obj_u = bpy.data.objects.new("unskinned_obj", me_u)
    bpy.context.collection.objects.link(obj_u)
    out["unskinned_ret"] = stress_poses.medir_stress_poses(obj_u, None)

    # 3) Godot rig limpo + grupos orfaos + restauracao de pose
    obj_g, rig_g = _build_rig_and_mesh("Godot", roblox=False, bad_seam=False)
    orf_ok = stress_poses.auditar_grupos_orfaos_blender(obj_g, rig_g)
    obj_g.vertex_groups.new(name="Fantasma.L")
    orf_bad = stress_poses.auditar_grupos_orfaos_blender(obj_g, rig_g)
    obj_g.vertex_groups.remove(obj_g.vertex_groups["Fantasma.L"])

    antes_g = _snapshot_pose(rig_g)
    vp_antes_g = [m.show_viewport for m in obj_g.modifiers if m.type == "ARMATURE"]
    res_g = stress_poses.medir_stress_poses(obj_g, rig_g)
    depois_g = _snapshot_pose(rig_g)
    vp_depois_g = [m.show_viewport for m in obj_g.modifiers if m.type == "ARMATURE"]

    # 4) Godot rig com costura ruim (deve esticar > 1.5x)
    obj_bad, rig_bad = _build_rig_and_mesh("GodotBad", roblox=False, bad_seam=True)
    res_bad = stress_poses.medir_stress_poses(obj_bad, rig_bad)

    # 5) Roblox rig (Left/Right) + restauracao
    obj_r, rig_r = _build_rig_and_mesh("Roblox", roblox=True, bad_seam=True)
    antes_r = _snapshot_pose(rig_r)
    res_r = stress_poses.medir_stress_poses(obj_r, rig_r)
    depois_r = _snapshot_pose(rig_r)

    out.update({
        "ok": True,
        "orf_ok": orf_ok,
        "orf_bad": orf_bad,
        "res_g": res_g,
        "pose_restored_g": antes_g == depois_g,
        "vp_restored_g": vp_antes_g == vp_depois_g,
        "res_bad": res_bad,
        "res_r": res_r,
        "pose_restored_r": antes_r == depois_r,
    })
except Exception:
    out["ok"] = False
    out["erro"] = traceback.format_exc()

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out))
"""


@pytest.fixture(scope="module")
def _dados_stress_blender(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    pasta = tmp_path_factory.mktemp("p0p1_stress_blender")
    mp = pytest.MonkeyPatch()
    mp.setenv("FORGE3D_HOME", str(pasta / "forge_home"))
    mp.setenv("FORGE3D_CONFIG", str(pasta / "forge_cfg"))
    config.adicionar(pasta)
    try:
        cfg_path, script_path, out_json = pasta / "cfg.json", pasta / "run_stress.py", pasta / "out.json"
        cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
        script_path.write_text(_STRESS_BLENDER_SCRIPT, encoding="utf-8")
        proc = subprocess.run(
            [blender, "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(script_path), "--", str(cfg_path)],
            capture_output=True, text=True, timeout=180,
        )
        assert proc.returncode == 0, f"Blender stress_poses falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
        return json.loads(out_json.read_text(encoding="utf-8"))
    finally:
        mp.undo()


@pytest.mark.blender
def test_p1_blender_stress_poses_padrao_e_grupos_orfaos(_dados_stress_blender: dict[str, Any]) -> None:
    d = _dados_stress_blender
    assert d["ok"] is True, d.get("erro")
    assert d["poses_is_tuple"] is True
    assert d["poses_count"] == 6
    dump_str = json.dumps(d["poses_dump"])
    assert "UpperArm.L" in dump_str or ".L" in dump_str
    assert "LeftUpperArm" in dump_str or "Left" in dump_str

    assert d["unskinned_ret"] is None
    assert d["orf_ok"]["ok"] is True and d["orf_ok"]["grupos_orfaos"] == []
    assert d["orf_ok"]["total_grupos"] == 5
    assert d["orf_bad"]["ok"] is False and "Fantasma.L" in d["orf_bad"]["grupos_orfaos"]


@pytest.mark.blender
def test_p1_blender_medir_stress_poses_godot_roblox_e_restauracao(_dados_stress_blender: dict[str, Any]) -> None:
    d = _dados_stress_blender
    assert d["ok"] is True, d.get("erro")

    for res in (d["res_g"], d["res_bad"], d["res_r"]):
        assert isinstance(res, dict)
        assert res["fonte"] == "blender_stress"
        assert res["arestas_avaliadas"] > 0
        assert len(res["poses"]) == 6
        assert isinstance(res["clipe_pico"], str) and res["clipe_pico"]
        assert isinstance(res["grupos_orfaos"], (dict, list))
        for chave in ("max_stretch", "p99_stretch", "arestas_gt_15", "arestas_gt_20", "arestas_gt_30",
                      "frac_gt_20", "frac_gt_30"):
            assert chave in res

    assert d["res_bad"]["max_stretch"] > 1.5
    assert d["res_r"]["max_stretch"] > 1.5
    assert d["pose_restored_g"] is True and d["vp_restored_g"] is True
    assert d["pose_restored_r"] is True
