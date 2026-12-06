"""Testes independentes de migracao para Blender 5.2.5 LTS (Slotted Actions, RNA UV, pin)."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from forge3d import post, qc_glb, qc_uv
from forge3d.providers import mesh_diag

RAIZ = Path(__file__).resolve().parents[1]

_SCRIPT_ANIM = """
import json, sys
import bmesh, bpy
from bpy_extras import anim_utils
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, argv[0])
glb_path, out_json = argv[1], argv[2]
import autorig_anim_sockets as anim_mod
import postprocess_deform as deform_mod

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
arm = bpy.data.armatures.new("MigArm")
rig = bpy.data.objects.new("MigArm", arm)
bpy.context.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for nome, pai, head, tail in (
    ("Hips", None, (0, 0, 0), (0, 0, 0.5)),
    ("Spine", "Hips", (0, 0, 0.5), (0, 0, 1.0)),
    ("UpperArm.L", "Spine", (0.1, 0, 1.0), (0.5, 0, 1.0)),
):
    eb = arm.edit_bones.new(nome)
    eb.head, eb.tail = Vector(head), Vector(tail)
    if pai:
        eb.parent = arm.edit_bones[pai]
bpy.ops.object.mode_set(mode="OBJECT")

me = bpy.data.meshes.new("MigMesh")
bm = bmesh.new()
coords = ((0.05, -0.1, 0.8), (0.05, 0.1, 0.8), (0.05, -0.1, 1.2), (0.05, 0.1, 1.2), (0.5, -0.1, 1.0), (0.5, 0.1, 1.0))
vs = [bm.verts.new(c) for c in coords]
for fvs in ((0, 1, 3, 2), (2, 3, 5, 4), (0, 4, 5, 1), (0, 2, 4), (1, 5, 3)):
    bm.faces.new(tuple(vs[i] for i in fvs))
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("MigMesh", me)
bpy.context.collection.objects.link(obj)
obj.parent = rig
obj.vertex_groups.new(name="Spine").add([0, 1, 2, 3], 1.0, "REPLACE")
obj.vertex_groups.new(name="UpperArm.L").add([4, 5], 1.0, "REPLACE")
obj.modifiers.new("Armature", "ARMATURE").object = rig

clip = {
    "nome": "swing_test", "fps": 24, "duracao_s": 0.5, "loop": False, "ossos": ["Spine", "UpperArm.L"],
    "chaves": [
        {"frame": 1, "segundos": 0.0, "poses": [{"osso": "UpperArm.L", "eixo": "Y", "graus": 0.0}]},
        {"frame": 13, "segundos": 0.5, "poses": [
            {"osso": "UpperArm.L", "eixo": "Y", "graus": 90.0}, {"osso": "Spine", "eixo": "Z", "graus": 25.0},
        ]},
    ],
}
geradas = anim_mod.aplicar_animacoes_multi(rig, [clip], aplicar_caimento_natural=False, aplicar_ground_clamp=False)
acao = bpy.data.actions["swing_test"]
fcs = [fc for slot in acao.slots for cb in [anim_utils.action_get_channelbag_for_slot(acao, slot)] if cb for fc in cb.fcurves]
all_bezier_auto = bool(fcs) and all(
    kp.interpolation == "BEZIER" and kp.handle_left_type == "AUTO_CLAMPED" and kp.handle_right_type == "AUTO_CLAMPED"
    for fc in fcs for kp in fc.keyframe_points
)
strips = [st for tr in rig.animation_data.nla_tracks for st in tr.strips]
nla_slot_bound = bool(strips) and all(getattr(st, "action_slot", None) is not None for st in strips)

orig_action = bpy.data.actions.new("OrigAction")
orig_slot = orig_action.slots.new(id_type="OBJECT", name=rig.name)
rig.animation_data.action, rig.animation_data.action_slot = orig_action, orig_slot
deform = deform_mod.medir_deformacao_animacao(obj, rig, geradas)
restored_action = rig.animation_data.action == orig_action
restored_slot = rig.animation_data.action_slot == orig_slot

bpy.ops.object.select_all(action="DESELECT")
rig.select_set(True)
obj.select_set(True)
bpy.context.view_layer.objects.active = rig
props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
kw = {
    "filepath": glb_path, "export_format": "GLB", "use_selection": True,
    "export_apply": False, "export_skins": True, "export_animations": True, "export_animation_mode": "ACTIONS",
}
bpy.ops.export_scene.gltf(**{k: v for k, v in kw.items() if k in props})
with open(out_json, "w", encoding="utf-8") as f:
    json.dump({
        "fcurve_count": len(fcs), "all_bezier_auto": all_bezier_auto, "nla_strips": len(strips),
        "nla_slot_bound": nla_slot_bound, "max_stretch": deform["max_stretch"] if deform else 0.0,
        "restored_action": restored_action, "restored_slot": restored_slot,
    }, f)
"""

_SCRIPT_UV = """
import json, os, sys
import bmesh, bpy

argv = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, argv[0])
saida, out_json = argv[1], argv[2]
os.makedirs(saida, exist_ok=True)
import template_body_uv as uv_mod
import template_body_layers_mat as layers_mod

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
src_img = bpy.data.images.new("SrcTex", width=32, height=32, alpha=True)
src_img.pixels[:] = [0.8, 0.4, 0.2, 0.9] * (32 * 32)
src_img.filepath_raw, src_img.file_format = os.path.join(saida, "src_tex.png"), "PNG"
src_img.save()

def _make_cube(name: str, mats: list):
    me, bm = bpy.data.meshes.new(name), bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for idx, f in enumerate(bm.faces):
        f.material_index = idx % len(mats)
        for lp, uv in zip(f.loops, ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))):
            lp[uv_lay].uv = uv
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    for m in mats:
        obj.data.materials.append(m)
    return obj

def _make_mat(name: str, with_clip: bool):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = src_img
    bsdf = nt.nodes["Principled BSDF"]
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if with_clip:
        mat.blend_method = "CLIP"
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    return mat

m1 = _make_mat("MatClean", False)
obj1 = _make_cube("CubeUV", [m1])
out_clean = uv_mod.assar_textura_uv_limpa(obj1, m1, saida, 64, png_nome="clean_uv.png", com_alfa=True)
uv1 = obj1.data.uv_layers.active.name if obj1.data.uv_layers.active else None

obj2 = _make_cube("CubeAtlas", [_make_mat("MatA", False), _make_mat("MatB", True)])
out_atlas = layers_mod._unificar_atlas_multicamadas(obj2, saida, 64)
uv2 = obj2.data.uv_layers.active.name if obj2.data.uv_layers.active else None
with open(out_json, "w", encoding="utf-8") as f:
    json.dump({"clean_png": out_clean, "atlas_png": out_atlas, "uv1": uv1, "uv2": uv2}, f)
"""

_SCRIPT_EXTRUDE = """
import json, sys
import bmesh, bpy

argv = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, argv[0])
png_path, saida, glb_path, out_json = argv[1], argv[2], argv[3], argv[4]
import extrude_2d

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
obj = extrude_2d.construir_malha_2d(png_path, modo="arma", nome="mig_sword", saida_dir=saida, pivot="empunhadura")
bm = bmesh.new()
try:
    bm.from_mesh(obj.data)
    open_edges = sum(1 for e in bm.edges if e.is_boundary)
    zero_area_faces = sum(1 for f in bm.faces if f.calc_area() < 1e-9)
    face_count = len(bm.faces)
finally:
    bm.free()

bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
kw = {"filepath": glb_path, "export_format": "GLB", "use_selection": True, "export_apply": True, "export_materials": "EXPORT"}
bpy.ops.export_scene.gltf(**{k: v for k, v in kw.items() if k in props})
with open(out_json, "w", encoding="utf-8") as f:
    json.dump({"open_edges": open_edges, "zero_area_faces": zero_area_faces, "face_count": face_count}, f)
"""


def test_preflight_version_pin_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    assert post.VERSAO_MIN == (5, 2) and post.VERSAO_MAX == (5, 3)
    for ok_ver in ((5, 2, 0), (5, 2, 5)):
        monkeypatch.setattr(post, "versao", lambda v=ok_ver: v)
        ok, msg = post.preflight()
        assert ok is True and f"{ok_ver[0]}.{ok_ver[1]}.{ok_ver[2]}" in msg
    for bad_ver in ((4, 2, 0), (5, 1, 0), (5, 3, 0)):
        monkeypatch.setattr(post, "versao", lambda v=bad_ver: v)
        ok, msg = post.preflight()
        assert ok is False and "5.2.x" in msg


def test_mpfb2_cc0_disponivel_resolves_blender_52_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_home, xdg_root = tmp_path / "home", tmp_path / "xdg"
    fake_home.mkdir()
    zip_path = tmp_path / "makehuman_system_assets_cc0.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("skins/stub.txt", "ok")

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_root))
    monkeypatch.setenv("FORGE3D_MPFB_DIR", "")
    monkeypatch.setenv("FORGE3D_MPFB_ASSETS_ZIP", str(zip_path))

    ext_42 = xdg_root / "blender" / "4.2" / "extensions" / "user_default" / "mpfb"
    ext_42.mkdir(parents=True)
    (ext_42 / "__init__.py").write_text("# 4.2 only\n", encoding="utf-8")
    ok_42, msg_42 = mesh_diag.mpfb2_cc0_disponivel()
    assert ok_42 is False and "5.2" in msg_42

    shutil.rmtree(xdg_root / "blender" / "4.2")
    assert not (xdg_root / "blender" / "4.2").exists()
    ext_52 = xdg_root / "blender" / "5.2" / "extensions" / "user_default" / "mpfb"
    ext_52.mkdir(parents=True)
    (ext_52 / "__init__.py").write_text("# 5.2 ok\n", encoding="utf-8")
    ok_52, msg_52 = mesh_diag.mpfb2_cc0_disponivel()
    assert ok_52 is True and "MPFB2" in msg_52


def _run_blender_script(script_src: str, tmp_path: Path, stem: str, args: list[str]) -> dict:
    ok_bl, msg_bl = post.preflight()
    if not ok_bl:
        pytest.skip(msg_bl)
    script, out_json = tmp_path / f"{stem}.py", tmp_path / f"{stem}.json"
    script.write_text(script_src, encoding="utf-8")
    proc = subprocess.run(
        [post.binario(), "--background", "--python-exit-code", "1", "--python", str(script),
         "--", str(RAIZ / "blender"), *args, str(out_json)],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    return json.loads(out_json.read_text(encoding="utf-8"))


@pytest.mark.blender
def test_blender_52_slotted_actions_deform_and_glb_export(tmp_path: Path) -> None:
    glb_path = tmp_path / "anim_out.glb"
    res = _run_blender_script(_SCRIPT_ANIM, tmp_path, "run_anim", [str(glb_path)])
    assert res["fcurve_count"] > 0 and res["all_bezier_auto"] is True
    assert res["nla_strips"] >= 1 and res["nla_slot_bound"] is True
    assert res["max_stretch"] > 1.0 and res["restored_action"] is True and res["restored_slot"] is True
    raw = glb_path.read_bytes()
    assert struct.unpack_from("<III", raw, 0)[:2] == (0x46546C67, 2)
    jlen, jtype = struct.unpack_from("<II", raw, 12)
    assert jtype == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    assert isinstance(gltf.get("animations"), list) and len(gltf["animations"]) >= 1


@pytest.mark.blender
def test_blender_52_uv_editmode_bmesh_no_stale_rna(tmp_path: Path) -> None:
    res = _run_blender_script(_SCRIPT_UV, tmp_path, "run_uv", [str(tmp_path / "uv_out")])
    for key in ("clean_png", "atlas_png"):
        png = Path(res[key])
        assert png.is_file() and png.stat().st_size > 0
    assert res["uv1"] == "UVMap" and res["uv2"] == "UVMap"


@pytest.mark.blender
def test_blender_52_extrude_2d_collinear_crossguard_no_holes(tmp_path: Path) -> None:
    png_path, out_dir, glb_path = tmp_path / "sword.png", tmp_path / "ext_out", tmp_path / "sword.glb"
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.ellipse([(116, 10), (140, 28)], fill=(215, 175, 55, 255))
    draw.rectangle([(120, 26), (136, 60)], fill=(115, 65, 30, 255))
    draw.rectangle([(76, 58), (180, 72)], fill=(215, 175, 55, 255))
    draw.polygon([(114, 72), (142, 72), (138, 204), (128, 246), (118, 204)], fill=(205, 215, 230, 255))
    im.save(png_path)
    res = _run_blender_script(_SCRIPT_EXTRUDE, tmp_path, "run_extrude", [str(png_path), str(out_dir), str(glb_path)])
    assert res["face_count"] > 0 and res["open_edges"] == 0 and res["zero_area_faces"] == 0
    gltf, bin_data = qc_glb.ler_glb_bin(glb_path)
    uv_st = qc_uv._uv_status(gltf, bin_data)
    assert uv_st["total_uv"] > 0 and uv_st["uv_colapsada"] == 0 and uv_st["uv_sobreposta"] == 0
