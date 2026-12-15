"""Independent behavioral contract tests for Blender 5.2.5 glTF Material Output node-group."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc_glb
from forge3d.errors import ForgeError

pytestmark = pytest.mark.blender

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"
_EXPECTED_SOCKETS = [
    "Occlusion",
    "Thickness",
    "Dispersion",
    "Iridescence Factor",
    "Iridescence Thickness Minimum",
]
_EXPECTED_DEFAULTS = {
    "Occlusion": 1.0,
    "Thickness": 0.0,
    "Dispersion": 0.0,
    "Iridescence Factor": 0.0,
    "Iridescence Thickness Minimum": 100.0,
}

_BLENDER_PRELUDE = r"""
import json, sys
from pathlib import Path
import bpy, bmesh

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_maps

def inspect_ng(ng):
    if ng is None:
        return None
    inputs = [
        {
            "name": it.name,
            "socket_type": getattr(it, "socket_type", None),
            "default_value": float(it.default_value),
        }
        for it in ng.interface.items_tree
        if getattr(it, "in_out", None) == "INPUT"
    ]
    return {
        "name": ng.name,
        "bl_idname": ng.bl_idname,
        "node_types": sorted({n.type for n in ng.nodes}),
        "inputs": inputs,
    }

out = {}
"""


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (ForgeError, OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


def _run_blender(tmp_path: Path, body: str, extra_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    blender = _blender_bin()
    out_json = tmp_path / "out.json"
    cfg_path = tmp_path / "cfg.json"
    script_path = tmp_path / "run.py"
    payload = {"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), **(extra_cfg or {})}
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    tail = "\nPath(cfg['out_json']).write_text(json.dumps(out), encoding='utf-8')\n"
    script_path.write_text(_BLENDER_PRELUDE + body + tail, encoding="utf-8")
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
        cwd=str(RAIZ),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


def _assert_ng_contract(info: dict[str, Any] | None) -> None:
    assert info is not None
    assert info["name"] == "glTF Material Output"
    assert info["bl_idname"] == "ShaderNodeTree"
    assert {"GROUP_INPUT", "GROUP_OUTPUT"} <= set(info["node_types"])
    inputs = info["inputs"]
    assert [s["name"] for s in inputs] == _EXPECTED_SOCKETS
    assert all(s["socket_type"] == "NodeSocketFloat" for s in inputs)
    for sock in inputs:
        assert sock["default_value"] == pytest.approx(_EXPECTED_DEFAULTS[sock["name"]])


def test_fresh_creation_sockets_defaults_and_fallback(tmp_path: Path) -> None:
    """Calling _obter_grupo_gltf_occlusion on an empty scene creates all 5 sockets in exact order."""
    res = _run_blender(
        tmp_path,
        r"""
bpy.ops.wm.read_factory_settings(use_empty=True)
before_present = "glTF Material Output" in bpy.data.node_groups
ng = bake_pbr_maps._obter_grupo_gltf_occlusion()
fresh_info = inspect_ng(ng)
mat = bpy.data.materials.new("ProbeMat")
if not mat.use_nodes:
    mat.use_nodes = True
grp = mat.node_tree.nodes.new("ShaderNodeGroup")
grp.node_tree = ng
node_inputs = [[s.name, float(s.default_value)] for s in grp.inputs]

bpy.ops.wm.read_factory_settings(use_empty=True)
blocked = (
    "io_scene_gltf2",
    "io_scene_gltf2.blender",
    "io_scene_gltf2.blender.com",
    "io_scene_gltf2.blender.com.material_helpers",
)
saved = {k: sys.modules.get(k) for k in blocked}
try:
    for k in blocked:
        sys.modules[k] = None
    ng_fb = bake_pbr_maps._obter_grupo_gltf_occlusion()
    fallback_info = inspect_ng(ng_fb)
finally:
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v

out = {
    "before_present": before_present,
    "fresh": fresh_info,
    "node_inputs": node_inputs,
    "fallback": fallback_info,
}
""",
    )
    assert res["before_present"] is False
    _assert_ng_contract(res["fresh"])
    _assert_ng_contract(res["fallback"])
    assert [n for n, _ in res["node_inputs"]] == _EXPECTED_SOCKETS
    assert res["node_inputs"][0][1] == pytest.approx(1.0)


def test_legacy_partial_upgrade_and_idempotency(tmp_path: Path) -> None:
    """Pre-existing Occlusion-only or 0.0-default node group upgrades idempotently without duplicates."""
    res = _run_blender(
        tmp_path,
        r"""
bpy.ops.wm.read_factory_settings(use_empty=True)
legacy = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
legacy.nodes.new("NodeGroupOutput")
legacy.nodes.new("NodeGroupInput").location = (-200, 0)
occ = legacy.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
occ.default_value = 0.25

ng1 = bake_pbr_maps._obter_grupo_gltf_occlusion()
ng2 = bake_pbr_maps._obter_grupo_gltf_occlusion()
ng3 = bake_pbr_maps._obter_grupo_gltf_occlusion()
same_ptr = len({legacy.as_pointer(), ng1.as_pointer(), ng2.as_pointer(), ng3.as_pointer()}) == 1
group_count = sum(1 for g in bpy.data.node_groups if g.name.startswith("glTF Material Output"))
after_a = inspect_ng(ng3)

bpy.ops.wm.read_factory_settings(use_empty=True)
bare = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
bare.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
ng_b = bake_pbr_maps._obter_grupo_gltf_occlusion()
after_b = inspect_ng(ng_b)

bpy.ops.wm.read_factory_settings(use_empty=True)
from io_scene_gltf2.blender.com.material_helpers import create_settings_group
csg = create_settings_group("glTF Material Output")
pre_csg_occ = float(next(
    it.default_value
    for it in csg.interface.items_tree
    if getattr(it, "in_out", None) == "INPUT" and it.name == "Occlusion"
))
ng_c1 = bake_pbr_maps._obter_grupo_gltf_occlusion()
ng_c2 = bake_pbr_maps._obter_grupo_gltf_occlusion()
same_c = csg.as_pointer() == ng_c1.as_pointer() == ng_c2.as_pointer()
after_c = inspect_ng(ng_c2)

out = {
    "same_ptr": same_ptr,
    "group_count": group_count,
    "after_a": after_a,
    "after_b": after_b,
    "pre_csg_occ": pre_csg_occ,
    "same_c": same_c,
    "after_c": after_c,
}
""",
    )
    assert res["same_ptr"] is True
    assert res["group_count"] == 1
    assert res["same_c"] is True
    assert res["pre_csg_occ"] == pytest.approx(0.0)
    _assert_ng_contract(res["after_a"])
    _assert_ng_contract(res["after_b"])
    _assert_ng_contract(res["after_c"])


def test_same_process_glb_roundtrip_bake_then_import(tmp_path: Path) -> None:
    """Exporting AO-linked GLB, resetting, calling _obter_grupo_gltf_occlusion, then importing succeeds."""
    glb_path = tmp_path / "baked_ao.glb"
    tex_dir = tmp_path / "tex"
    tex_dir.mkdir()
    res = _run_blender(
        tmp_path,
        r"""
def make_png(name, rgba, colorspace):
    img = bpy.data.images.new(name, width=8, height=8, alpha=True)
    img.colorspace_settings.name = colorspace
    img.pixels.foreach_set([c for _ in range(64) for c in rgba])
    fpath = str(Path(cfg["tex_dir"]) / f"{name}.png")
    img.filepath_raw = fpath
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    reloaded = bpy.data.images.load(fpath, check_existing=False)
    reloaded.colorspace_settings.name = colorspace
    reloaded.pack()
    return reloaded

bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=0.6)
uv_lay = bm.loops.layers.uv.verify()
for f in bm.faces:
    for loop, uv in zip(f.loops, ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))):
        loop[uv_lay].uv = uv
me = bpy.data.meshes.new("RoundtripMesh")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("RoundtripObj", me)
bpy.context.scene.collection.objects.link(obj)

img_bc = make_png("bc", (0.7, 0.45, 0.25, 1.0), "sRGB")
img_orm = make_png("orm", (0.55, 0.72, 0.20, 1.0), "Non-Color")

mat = bpy.data.materials.new("BakedMat")
mat.use_nodes = True
nt = mat.node_tree
bsdf = nt.nodes.get("Principled BSDF")
tex_bc = nt.nodes.new("ShaderNodeTexImage")
tex_bc.image = img_bc
nt.links.new(tex_bc.outputs["Color"], bsdf.inputs["Base Color"])

tex_orm = nt.nodes.new("ShaderNodeTexImage")
tex_orm.image = img_orm
sep = nt.nodes.new("ShaderNodeSeparateColor")
sep.mode = "RGB"
nt.links.new(tex_orm.outputs["Color"], sep.inputs["Color"])
nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])

gltf_out = nt.nodes.new("ShaderNodeGroup")
gltf_out.node_tree = bake_pbr_maps._obter_grupo_gltf_occlusion()
nt.links.new(sep.outputs["Red"], gltf_out.inputs["Occlusion"])
obj.data.materials.append(mat)

bpy.ops.export_scene.gltf(filepath=cfg["glb_path"], export_format="GLB")

bpy.ops.wm.read_factory_settings(use_empty=True)
clean_after_reset = (
    len(bpy.data.objects) == 0
    and "glTF Material Output" not in bpy.data.node_groups
)

ng_pre = bake_pbr_maps._obter_grupo_gltf_occlusion()
pre_ptr = ng_pre.as_pointer()
pre_import = inspect_ng(ng_pre)

bpy.ops.import_scene.gltf(filepath=cfg["glb_path"])

mesh_objs = [
    {"name": o.name, "verts": len(o.data.vertices), "faces": len(o.data.polygons)}
    for o in bpy.data.objects
    if o.type == "MESH"
]
mat_checks = []
for m in bpy.data.materials:
    if not m.use_nodes or m.node_tree is None:
        continue
    has_bsdf = any(n.type == "BSDF_PRINCIPLED" for n in m.node_tree.nodes)
    grp_nodes = [
        n for n in m.node_tree.nodes
        if n.type == "GROUP" and n.node_tree is not None and n.node_tree.name == "glTF Material Output"
    ]
    occ_linked = any(
        "Occlusion" in g.inputs and g.inputs["Occlusion"].is_linked
        for g in grp_nodes
    )
    mat_checks.append({
        "name": m.name,
        "has_bsdf": has_bsdf,
        "has_gltf_group": bool(grp_nodes),
        "occ_linked": occ_linked,
    })

ng_post = bpy.data.node_groups.get("glTF Material Output")
out = {
    "clean_after_reset": clean_after_reset,
    "pre_import": pre_import,
    "post_import": inspect_ng(ng_post),
    "same_ng_reused": ng_post is not None and ng_post.as_pointer() == pre_ptr,
    "mesh_objs": mesh_objs,
    "mat_checks": mat_checks,
}
""",
        extra_cfg={"glb_path": str(glb_path), "tex_dir": str(tex_dir)},
    )

    assert glb_path.is_file()
    gltf_json, _ = qc_glb.ler_glb_bin(glb_path.read_bytes())
    assert gltf_json.get("meshes"), gltf_json
    assert any("occlusionTexture" in m for m in gltf_json.get("materials", [])), gltf_json.get("materials")

    assert res["clean_after_reset"] is True
    assert res["same_ng_reused"] is True
    _assert_ng_contract(res["pre_import"])
    _assert_ng_contract(res["post_import"])
    assert len(res["mesh_objs"]) == 1
    assert res["mesh_objs"][0]["verts"] >= 8
    assert res["mesh_objs"][0]["faces"] >= 6
    assert any(
        mc["has_bsdf"] and mc["has_gltf_group"] and mc["occ_linked"]
        for mc in res["mat_checks"]
    ), res["mat_checks"]
