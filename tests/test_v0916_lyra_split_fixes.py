"""Testes independentes de contrato comportamental (v0.9.16 cut-out, OOM guard, shading, sockets e Smart-Fit)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
TOOLS_DIR = RAIZ / "tools"
BLENDER_DIR = RAIZ / "blender"
POST_IMPORT_RIG_GD = RAIZ / "addons" / "forge3d" / "post_import_rig.gd"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from forge3d import qc_volumetria  # noqa: E402


def _salvar_estudio_png(
    destino: Path,
    size: tuple[int, int],
    caixas: list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]],
    *,
    bg: tuple[int, int, int, int] = (232, 232, 232, 255),
    mode: str = "RGBA",
) -> Path:
    im = Image.new("RGBA", size, bg)
    for (x0, y0, x1, y1), cor in caixas:
        for y in range(max(0, y0), min(size[1], y1)):
            for x in range(max(0, x0), min(size[0], x1)):
                im.putpixel((x, y), cor)
    (im.convert(mode) if mode != "RGBA" else im).save(destino, format="PNG")
    return destino


def _bbox_opaco(img: Image.Image, limiar: int = 160) -> tuple[int, int, int, int] | None:
    mask = img.convert("RGBA").getchannel("A").point(lambda a: 255 if a >= limiar else 0)
    return mask.getbbox()


def _rodar_blender(tmp_path: Path, codigo: str) -> dict:
    blender_bin = shutil.which("blender")
    if not blender_bin:
        pytest.skip("blender ausente no PATH")
    out_json = tmp_path / "blender_result.json"
    script_py = tmp_path / "run_check.py"
    env = dict(os.environ, FORGE3D_OUT_JSON=str(out_json))
    script_py.write_text(
        "import json, os, sys\n"
        f"sys.path.insert(0, {str(BLENDER_DIR)!r})\n"
        "import bpy\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        f"{codigo}\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [blender_bin, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_py)],
        cwd=str(RAIZ), env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, f"Blender falhou ({proc.returncode}):\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


_HELPER_HUMANOIDE_BPY = """
def _criar_humanoide(nome="Humanoide", hand_y_depth=0.05):
    import bmesh
    bm = bmesh.new()
    def _add_box(cx, cy, cz, sx, sy, sz, segs=2):
        sub = bmesh.new()
        bmesh.ops.create_cube(sub, size=1.0)
        if segs > 1:
            bmesh.ops.subdivide_edges(sub, edges=sub.edges[:], cuts=segs - 1, use_grid_fill=True)
        for v in sub.verts:
            v.co.x, v.co.y, v.co.z = cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz
        tmp = bpy.data.meshes.new("_tmp_p")
        sub.to_mesh(tmp); sub.free(); bm.from_mesh(tmp); bpy.data.meshes.remove(tmp)

    _add_box(0.0, 0.0, 1.63, 0.20, 0.20, 0.26, 2)
    _add_box(0.0, 0.0, 1.44, 0.10, 0.10, 0.12, 2)
    _add_box(0.0, 0.0, 1.13, 0.34, 0.22, 0.52, 2)
    _add_box(-0.10, 0.0, 0.43, 0.13, 0.14, 0.86, 3)
    _add_box(0.10, 0.0, 0.43, 0.13, 0.14, 0.86, 3)
    _add_box(-0.29, 0.0, 1.18, 0.24, 0.075, 0.10, 2)
    _add_box(0.29, 0.0, 1.18, 0.24, 0.075, 0.10, 2)
    _add_box(-0.48, 0.0, 0.90, 0.22, hand_y_depth, 0.34, 3)
    _add_box(0.48, 0.0, 0.90, 0.22, hand_y_depth, 0.34, 3)
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    return obj
"""


@pytest.mark.blender
def test_blender_suavizar_por_angulo_e_corrective_smooth_organico(tmp_path: Path):
    res = _rodar_blender(
        tmp_path,
        """
import json, math, os
import postprocess_normals_uv, postprocess_bruto
bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=0.4)
org = bpy.context.active_object
for i, v in enumerate(org.data.vertices):
    v.co.z *= 1.8
    v.co.x += 0.03 * math.sin(v.co.z * 8.0) + (0.004 if i % 2 == 0 else -0.004)
org.data.update()
assert postprocess_bruto._resolver_marcar_sharp({"eh_organico": True, "weighted_normals": False}) is False
assert postprocess_bruto._resolver_marcar_sharp({"eh_organico": False}) is True
cs_res = postprocess_bruto._aplicar_corrective_smooth_organico(org, iteracoes=2, fator=0.30)
norm_org = postprocess_normals_uv.suavizar_por_angulo(org, angulo_graus=65.0, marcar_sharp=postprocess_bruto._resolver_marcar_sharp({"eh_organico": True}))
sharp_attr = org.data.attributes.get("sharp_edge")
sharp_cnt = sum(1 for d in sharp_attr.data if d.value) if sharp_attr is not None else 0
bpy.ops.mesh.primitive_cube_add(size=1.0)
box = bpy.context.active_object
norm_box = postprocess_normals_uv.suavizar_por_angulo(box, angulo_graus=38.0, marcar_sharp=True)
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as f:
    json.dump({"cs": cs_res["aplicado"], "org": norm_org, "sharp_cnt": sharp_cnt, "smooth": all(p.use_smooth for p in org.data.polygons), "box": norm_box}, f)
""",
    )
    assert res["cs"] is True and res["smooth"] is True and res["sharp_cnt"] == 0
    assert res["org"]["marcar_sharp"] is False and res["org"]["arestas_vivas"] == 0
    assert res["box"]["marcar_sharp"] is True and res["box"]["arestas_vivas"] >= 12


@pytest.mark.blender
def test_blender_afinar_maos_e_decimate_protecao_cabeca_maos(tmp_path: Path):
    res = _rodar_blender(
        tmp_path,
        _HELPER_HUMANOIDE_BPY
        + """
import json, os, bmesh
import postprocess_repair
def _bounds(verts, fn):
    sel = [v.co.copy() for v in verts if fn(v.co)]
    return ([min(c.x for c in sel), max(c.x for c in sel)], [min(c.y for c in sel), max(c.y for c in sel)], [min(c.z for c in sel), max(c.z for c in sel)])

grosso = _criar_humanoide("Grosso", hand_y_depth=0.18)
hb0, tb0 = _bounds(grosso.data.vertices, lambda c: c.z >= 1.48), _bounds(grosso.data.vertices, lambda c: 0.90 <= c.z <= 1.38 and abs(c.x) <= 0.16)
sp0 = (min(v.co.x for v in grosso.data.vertices), max(v.co.x for v in grosso.data.vertices), min(v.co.z for v in grosso.data.vertices), max(v.co.z for v in grosso.data.vertices))
res_grosso = postprocess_repair.afinar_maos_protuberantes_humanoide(grosso)
hb1, tb1 = _bounds(grosso.data.vertices, lambda c: c.z >= 1.48), _bounds(grosso.data.vertices, lambda c: 0.90 <= c.z <= 1.38 and abs(c.x) <= 0.16)
sp1 = (min(v.co.x for v in grosso.data.vertices), max(v.co.x for v in grosso.data.vertices), min(v.co.z for v in grosso.data.vertices), max(v.co.z for v in grosso.data.vertices))

fino = _criar_humanoide("Fino", hand_y_depth=0.04)
cos0 = [v.co.copy() for v in fino.data.vertices]
res_fino = postprocess_repair.afinar_maos_protuberantes_humanoide(fino)
max_delta_fino = max((v.co - c0).length for v, c0 in zip(fino.data.vertices, cos0))

bm = bmesh.new()
for cx, cz, r, seg in ((0.0, 1.63, 0.13, 24), (0.0, 1.15, 0.18, 24), (-0.50, 0.90, 0.09, 20), (0.50, 0.90, 0.09, 20), (0.0, 0.05, 0.06, 12)):
    sub = bmesh.new(); bmesh.ops.create_uvsphere(sub, u_segments=seg, v_segments=seg // 2, radius=r)
    for v in sub.verts: v.co.x += cx; v.co.z += cz
    m = bpy.data.meshes.new("_s"); sub.to_mesh(m); sub.free(); bm.from_mesh(m); bpy.data.meshes.remove(m)
me_d = bpy.data.meshes.new("Denso"); bm.to_mesh(me_d); bm.free()
denso = bpy.data.objects.new("Denso", me_d); bpy.context.collection.objects.link(denso)
vg_idx = denso.vertex_groups[postprocess_repair._criar_vg_protecao(denso)].index
h_d, z0_d = 1.76, 0.0
peso_head = [next(g.weight for g in v.groups if g.group == vg_idx) for v in denso.data.vertices if v.co.z >= z0_d + 0.76 * h_d]
peso_mao = [next(g.weight for g in v.groups if g.group == vg_idx) for v in denso.data.vertices if z0_d + 0.30 * h_d <= v.co.z <= z0_d + 0.70 * h_d and abs(v.co.x) >= 0.20 * h_d]
peso_torso = [next(g.weight for g in v.groups if g.group == vg_idx) for v in denso.data.vertices if z0_d + 0.30 * h_d <= v.co.z <= z0_d + 0.70 * h_d and abs(v.co.x) <= 0.15 * h_d]
_cnt = lambda o: {"h": sum(1 for v in o.data.vertices if v.co.z >= 1.40), "m": sum(1 for v in o.data.vertices if abs(v.co.x) >= 0.36), "t": sum(1 for v in o.data.vertices if 0.95 <= v.co.z <= 1.35 and abs(v.co.x) <= 0.25)}
c0 = _cnt(denso)
postprocess_repair.decimar(denso, alvo_tris=int(len(denso.data.polygons) * 0.50), proteger_cabeca_maos=True, eh_organico=True)
c1 = _cnt(denso)
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as f:
    json.dump({"g": res_grosso, "hb": hb0 == hb1, "tb": tb0 == tb1, "sp": max(abs(a - b) for a, b in zip(sp0, sp1)), "f": res_fino, "df": max_delta_fino, "wh": max(peso_head), "wm": max(peso_mao), "wt": min(peso_torso), "rh": c1["h"] / c0["h"], "rm": c1["m"] / c0["m"], "rt": c1["t"] / c0["t"]}, f)
""",
    )
    assert res["g"]["aplicado"] is True and res["g"]["verts_ajustados"] > 0
    assert res["g"]["prof_y_depois_m"] < 0.65 * res["g"]["prof_y_antes_m"]
    assert res["hb"] and res["tb"] and res["sp"] < 1e-5
    assert res["f"]["aplicado"] is False and res["f"]["verts_ajustados"] == 0 and res["df"] < 1e-6
    assert res["wh"] < res["wt"] and res["wm"] < res["wt"]
    assert res["rh"] > res["rt"] and res["rm"] > res["rt"]


@pytest.mark.blender
def test_blender_extrair_sockets_rig56_vs_rig18(tmp_path: Path):
    res = _rodar_blender(
        tmp_path,
        _HELPER_HUMANOIDE_BPY
        + """
import json, os
from mathutils import Matrix, Quaternion, Vector
import autorig, autorig_const, postprocess_scene
corpo = _criar_humanoide("CorpoSockets", hand_y_depth=0.05)
rig56, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess_scene.criar_armadura)
sockets56 = autorig.extrair_sockets(rig56, mesh_obj=corpo, solicitados=["Hand.R", "Hand.L", "Back", "Head", "Shoulder.L", "Shoulder.R"])
por_nome = {s["nome"]: s for s in sockets56}
mat_bl_gltf = Matrix(autorig_const._MAT_BL_PARA_GLTF_LINHAS)
_pos_w = lambda s: rig56.data.bones[s["osso"]].head_local + (rig56.data.bones[s["osso"]].matrix_local.to_3x3().normalized() @ Vector(s["posicao_local"]))
_dir_g = lambda s: ((mat_bl_gltf @ rig56.data.bones[s["osso"]].matrix_local.to_3x3().normalized()).to_quaternion().normalized().to_matrix() @ Quaternion(s["rotacao_quat_wxyz"]).normalized().to_matrix()) @ Vector(s["frente_local"])
cape_w, head_w, shl_w, shr_w = _pos_w(por_nome["Cape"]), _pos_w(por_nome["Head"]), _pos_w(por_nome["Shoulder.L"]), _pos_w(por_nome["Shoulder.R"])
chest_b, neck_b, head_b = rig56.data.bones["Chest"], rig56.data.bones["Neck"], rig56.data.bones["Head"]
nomes18 = [("Root", None, (0,0,0), (0,0,0.05)), ("Hips", "Root", (0,0,0.9), (0,0,1.05)), ("Spine", "Hips", (0,0,1.05), (0,0,1.22)), ("Chest", "Spine", (0,0,1.22), (0,0,1.42)), ("Neck", "Chest", (0,0,1.42), (0,0,1.5)), ("Head", "Neck", (0,0,1.5), (0,0,1.76)), ("Shoulder.L", "Chest", (-0.06,0,1.38), (-0.18,0,1.38)), ("UpperArm.L", "Shoulder.L", (-0.18,0,1.38), (-0.34,0,1.18)), ("LowerArm.L", "UpperArm.L", (-0.34,0,1.18), (-0.48,0,0.96)), ("Hand.L", "LowerArm.L", (-0.48,0,0.96), (-0.56,0,0.84)), ("Shoulder.R", "Chest", (0.06,0,1.38), (0.18,0,1.38)), ("UpperArm.R", "Shoulder.R", (0.18,0,1.38), (0.34,0,1.18)), ("LowerArm.R", "UpperArm.R", (0.34,0,1.18), (0.48,0,0.96)), ("Hand.R", "LowerArm.R", (0.48,0,0.96), (0.56,0,0.84)), ("UpperLeg.L", "Hips", (-0.1,0,0.86), (-0.1,0,0.44)), ("LowerLeg.L", "UpperLeg.L", (-0.1,0,0.44), (-0.1,0,0.04)), ("UpperLeg.R", "Hips", (0.1,0,0.86), (0.1,0,0.44)), ("LowerLeg.R", "UpperLeg.R", (0.1,0,0.44), (0.1,0,0.04))]
rig18 = postprocess_scene.criar_armadura([{"nome": n, "pai": p, "cabeca": h, "cauda": t, "roll": 0.0} for n, p, h, t in nomes18], nome="Armature18")
sockets18 = autorig.extrair_sockets(rig18, solicitados=["Hand.R", "Hand.L", "Back"])
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as f:
    json.dump({"n56": len(rig56.data.bones), "o56": [s["nome"] for s in sockets56], "cape_z": cape_w.z, "cape_y": cape_w.y, "chest_mid_z": 0.5*(chest_b.head_local.z+chest_b.tail_local.z), "chest_top_z": chest_b.tail_local.z, "head_z": head_w.z, "neck_z": neck_b.head_local.z, "head_b0": head_b.head_local.z, "head_b1": head_b.tail_local.z, "shl_x": shl_w.x, "shr_x": shr_w.x, "shl_tz": rig56.data.bones["Shoulder.L"].tail_local.z, "shl_z": shl_w.z, "shr_z": shr_w.z, "dlx": _dir_g(por_nome["Shoulder.L"]).x, "drx": _dir_g(por_nome["Shoulder.R"]).x, "n18": len(rig18.data.bones), "o18": [s["nome"] for s in sockets18]}, f)
""",
    )
    assert res["n56"] == 56 and res["o56"].index("Cape") == res["o56"].index("Back") + 1
    assert res["cape_z"] > res["chest_mid_z"] + 0.03 and res["cape_z"] >= res["chest_top_z"] - 0.10 and res["cape_y"] < -0.10
    assert res["head_z"] > res["head_b0"] + 0.50 * (res["head_b1"] - res["head_b0"]) and res["head_z"] > res["neck_z"] + 0.10
    assert res["shl_x"] < -0.12 and res["shr_x"] > 0.12 and res["shl_z"] >= res["shl_tz"] and res["shr_z"] >= res["shl_tz"]
    assert res["dlx"] < -0.5 and res["drx"] > 0.5
    assert res["n18"] == 18 and set(res["o18"]) == {"Hand.R", "Hand.L", "Back"} and len(res["o18"]) == 3


@pytest.mark.blender
def test_blender_smart_fit_cross_asset_capa_e_ombreiras(tmp_path: Path):
    glb_path = tmp_path / "corpo_rigado.glb"
    res = _rodar_blender(
        tmp_path,
        _HELPER_HUMANOIDE_BPY
        + f"""
import json, os, bmesh
from mathutils.bvhtree import BVHTree
import autorig, postprocess_scene, smart_fit
corpo = _criar_humanoide("CorpoBase", hand_y_depth=0.05)
rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess_scene.criar_armadura)
corpo.parent = rig
leg_min_y = min(v.co.y for v in corpo.data.vertices if v.co.z <= 0.80)
bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
bpy.ops.export_scene.gltf(filepath={str(glb_path)!r}, export_format="GLB", use_selection=True)
def _cx(nome, x0, x1, y0, y1, z0, z1, cuts=4):
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    for v in bm.verts: v.co.x, v.co.y, v.co.z = 0.5*(x0+x1)+v.co.x*(x1-x0), 0.5*(y0+y1)+v.co.y*(y1-y0), 0.5*(z0+z1)+v.co.z*(z1-z0)
    me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(o); return o

bpy.ops.wm.read_factory_settings(use_empty=True)
capa = _cx("CapaSobrep", -0.22, 0.22, -0.02, 0.08, 0.20, 1.38, 5)
res_capa = smart_fit.aplicar_smart_fit_job(capa, {{"parte": "capa", "corpo_glb": {str(glb_path)!r}, "transferir_pesos": True, "folga_m": 0.025}})
capa_vgs = sorted(vg.name for vg in capa.vertex_groups)
capa_low_y = max(v.co.y for v in capa.data.vertices if v.co.z <= 0.80)
capa_top_z = max(v.co.z for v in capa.data.vertices)
leaks_c, imgs_c = [o.name for o in bpy.data.objects if "CorpoBase" in o.name], len(bpy.data.images)

bpy.ops.wm.read_factory_settings(use_empty=True)
corpo_cab = _criar_humanoide("CorpoCabelo", hand_y_depth=0.05)
hair_bx = _cx("HairLock", -0.06, 0.06, -0.19, -0.10, 1.26, 1.52, 2)
bm_m = bmesh.new(); bm_m.from_mesh(corpo_cab.data); me_h = hair_bx.data; bm_m.from_mesh(me_h)
bm_m.to_mesh(corpo_cab.data); bm_m.free(); bpy.data.objects.remove(hair_bx, do_unlink=True); bpy.data.meshes.remove(me_h)
rig_cab, _ = autorig.auto_rigar_humanoide(corpo_cab, "godot-humanoid-aa@1", postprocess_scene.criar_armadura)
capa_cab = _cx("CapaCabelo", -0.22, 0.22, -0.02, 0.08, 0.20, 1.38, 5)
smart_fit.aplicar_smart_fit_job(capa_cab, {{"parte": "capa", "transferir_pesos": True, "folga_m": 0.025}}, corpo_obj=corpo_cab, rig_obj=rig_cab)
capa_collar_y = max(v.co.y for v in capa_cab.data.vertices if v.co.z >= max(v.co.z for v in capa_cab.data.vertices) - 0.10)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath={str(glb_path)!r})
c_bvh = next(o for o in bpy.data.objects if o.type == "MESH")
bvh = BVHTree.FromObject(c_bvh, bpy.context.evaluated_depsgraph_get())
r_b = next(o for o in bpy.data.objects if o.type == "ARMATURE")
mid_biceps_z = 0.5 * (r_b.data.bones["Shoulder.L"].tail_local.z + r_b.data.bones["UpperArm.L"].tail_local.z)

bpy.ops.wm.read_factory_settings(use_empty=True)
omb = _cx("OmbreiraUnica", -0.28, -0.16, -0.07, 0.07, 1.24, 1.40, 3)
res_omb = smart_fit.aplicar_smart_fit_job(omb, {{"parte": "ombreiras", "corpo_glb": {str(glb_path)!r}, "transferir_pesos": True, "folga_m": 0.015}})
vgn = {{vg.index: vg.name for vg in omb.vertex_groups}}
v_l, v_r = [v for v in omb.data.vertices if v.co.x < -0.10], [v for v in omb.data.vertices if v.co.x > 0.10]
r_em_l = any(vgn[g.group].endswith(".R") for v in v_l for g in v.groups if g.weight > 1e-4)
l_em_r = any(vgn[g.group].endswith(".L") for v in v_r for g in v.groups if g.weight > 1e-4)
gaps = [d for v in omb.data.vertices for loc, _n, _i, d in [bvh.find_nearest(v.co)] if loc is not None]
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as f:
    json.dump({{"rc": res_capa, "cvg": capa_vgs, "cly": capa_low_y, "lmy": leg_min_y, "ctz": capa_top_z, "ccy": capa_collar_y, "lc": leaks_c, "ic": imgs_c, "ro": res_omb, "nl": len(v_l), "nr": len(v_r), "rl": r_em_l, "lr": l_em_r, "moz": min(v.co.z for v in omb.data.vertices), "mbz": mid_biceps_z, "mg": max(gaps or [0.0]), "lo": [o.name for o in bpy.data.objects if "CorpoBase" in o.name], "io": len(bpy.data.images)}}, f)
""",
    )
    assert res["rc"]["aplicado"] and res["rc"]["transferir_pesos"]["aplicado"]
    assert set(res["cvg"]) <= {"Cape", "Chest", "Spine", "Spine1", "UpperTorso", "Neck"} and "Cape" in res["cvg"]
    assert res["cly"] <= res["lmy"] - 0.02 + 1e-4 and 1.30 <= res["ctz"] <= 1.55
    assert res["ccy"] >= -0.15, f"cabelo empurrou colarinho demais para tras: {res['ccy']}"
    assert res["lc"] == [] and res["ic"] == 0
    assert res["ro"]["aplicado"] and res["ro"]["transferir_pesos"]["aplicado"]
    assert res["nl"] > 0 and res["nr"] > 0 and not res["rl"] and not res["lr"]
    assert res["moz"] > res["mbz"] and res["mg"] > 0.004 and res["lo"] == [] and res["io"] == 0


@pytest.mark.blender
def test_blender_espuma_uv_unwelded_e_decimate_alvo_tris(tmp_path: Path):
    res = _rodar_blender(
        tmp_path,
        """
import json, os, bpy, bmesh
import bake_pbr_config, postprocess_repair

bm = bmesh.new()
bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.45)
bm_tmp = bm.copy(); bm.free()
me_split = bpy.data.meshes.new("SplitUV")
# Forca vertices desconectados por face (simulando costura UV nao soldada glTF) mantendo casca fechada
bm_sp = bmesh.new()
for f in bm_tmp.faces:
    vs = [bm_sp.verts.new((v.co.x * 0.15, v.co.y * 0.04, v.co.z * 0.90)) for v in f.verts]
    bm_sp.faces.new(vs)
bm_tmp.free(); bm_sp.to_mesh(me_split); bm_sp.free()
obj_sp = bpy.data.objects.new("SplitUV", me_split); bpy.context.collection.objects.link(obj_sp)
f_antes = len(obj_sp.data.polygons)
res_esp = bake_pbr_config.remover_espuma_interna_malha(obj_sp)
f_depois = len(obj_sp.data.polygons)

bm_hs = bmesh.new(); bmesh.ops.create_cube(bm_hs, size=1.0)
bmesh.ops.subdivide_edges(bm_hs, edges=bm_hs.edges[:], cuts=6, use_grid_fill=True)
me_hs = bpy.data.meshes.new("HardBox"); bm_hs.to_mesh(me_hs); bm_hs.free()
obj_hs = bpy.data.objects.new("HardBox", me_hs); bpy.context.collection.objects.link(obj_hs)
postprocess_repair._marcar_arestas_sharp(obj_hs, 38.0)
for f in obj_hs.data.polygons:
    for loop_idx in range(len(f.loop_indices)):
        e = obj_hs.data.edges[obj_hs.data.loops[f.loop_indices[loop_idx]].edge_index]
        e.use_edge_sharp = True
tris_final = postprocess_repair._decimar_progressivo(obj_hs, 240, False, preservar_arestas=True)
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as fp:
    json.dump({"esp": res_esp, "fa": f_antes, "fd": f_depois, "tf": tris_final}, fp)
""",
    )
    assert res["esp"]["aplicado"] is False and res["fd"] == res["fa"]
    assert res["tf"] <= 240


def _malha_placa_capa(fendas: bool) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    pos: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    faces_cubo = ((0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6), (0, 4, 5), (0, 5, 1), (2, 6, 7), (2, 7, 3), (1, 5, 6), (1, 6, 2), (0, 3, 7), (0, 7, 4))
    for ix in range(5):
        for iy in range(6):
            if fendas and ix in (1, 3) and 1 <= iy <= 4:
                continue
            x0, x1 = -0.35 + ix * 0.14, -0.35 + (ix + 1) * 0.14
            y0, y1 = iy * 0.20, (iy + 1) * 0.20
            b = len(pos)
            pos.extend([(x0, y0, -0.02), (x1, y0, -0.02), (x1, y1, -0.02), (x0, y1, -0.02), (x0, y0, 0.02), (x1, y0, 0.02), (x1, y1, 0.02), (x0, y1, 0.02)])
            tris.extend((b + i, b + j, b + k) for i, j, k in faces_cubo)
    return pos, tris


def test_qc_volumetria_capa_sem_vazado_reprova_fendas_laterais():
    item_solido = {"tipo": "prop_estatico", "rota": "i23d", "parte": "capa", "tags": ["capa"]}
    pos_ok, tris_ok = _malha_placa_capa(fendas=False)
    res_ok = qc_volumetria.avaliar_buracos_silhueta_glb(pos_ok, tris_ok, item_solido)
    assert res_ok["aplicavel"] is True and res_ok["aprovado"] is True and res_ok["max_interior_hole_count"] == 0

    pos_fenda, tris_fenda = _malha_placa_capa(fendas=True)
    res_fenda = qc_volumetria.avaliar_buracos_silhueta_glb(pos_fenda, tris_fenda, item_solido)
    assert res_fenda["aplicavel"] is True and res_fenda["aprovado"] is False
    assert "silhueta_buracos_internos" in res_fenda["motivos"]
    assert res_fenda["max_interior_hole_count"] >= 2


@pytest.mark.blender
def test_blender_abrir_capa_tubo_fechado_e_decimar_sem_fendas(tmp_path: Path):
    out_glb = tmp_path / "capa_aberta.glb"
    res = _rodar_blender(
        tmp_path,
        f"""
import json, math, os
import bmesh
import postprocess_repair

# 1) Placa aberta ja plana nao deve ser bissectada
bm_pl = bmesh.new()
bmesh.ops.create_cube(bm_pl, size=1.0)
bmesh.ops.subdivide_edges(bm_pl, edges=bm_pl.edges[:], cuts=6, use_grid_fill=True)
for v in bm_pl.verts:
    v.co.x *= 0.70; v.co.y *= 0.03; v.co.z = (v.co.z + 0.5) * 1.0
me_pl = bpy.data.meshes.new("CapaPlana"); bm_pl.to_mesh(me_pl); bm_pl.free()
obj_pl = bpy.data.objects.new("CapaPlana", me_pl); bpy.context.collection.objects.link(obj_pl)
res_flat = postprocess_repair.abrir_capa_tubo_fechado(obj_pl)
bpy.data.objects.remove(obj_pl, do_unlink=True)

# 2) Tubo oco fechado (casco externo + interno fechado no topo/base) simulando vestido fechado
bm = bmesh.new()
n_ang, n_z = 24, 12
ext_grid, int_grid = [], []
for iz in range(n_z + 1):
    z = iz / float(n_z)
    row_e, row_i = [], []
    for ia in range(n_ang):
        ang = (2.0 * math.pi * ia) / n_ang
        row_e.append(bm.verts.new((0.24 * math.cos(ang), 0.20 * math.sin(ang), z)))
        row_i.append(bm.verts.new((0.15 * math.cos(ang), 0.13 * math.sin(ang), z)))
    ext_grid.append(row_e); int_grid.append(row_i)
for iz in range(n_z):
    for ia in range(n_ang):
        ia2 = (ia + 1) % n_ang
        bm.faces.new((ext_grid[iz][ia], ext_grid[iz][ia2], ext_grid[iz + 1][ia2], ext_grid[iz + 1][ia]))
        bm.faces.new((int_grid[iz][ia2], int_grid[iz][ia], int_grid[iz + 1][ia], int_grid[iz + 1][ia2]))
for ia in range(n_ang):
    ia2 = (ia + 1) % n_ang
    bm.faces.new((int_grid[0][ia], int_grid[0][ia2], ext_grid[0][ia2], ext_grid[0][ia]))
    bm.faces.new((ext_grid[n_z][ia], ext_grid[n_z][ia2], int_grid[n_z][ia2], int_grid[n_z][ia]))
bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
me_tb = bpy.data.meshes.new("CapaTubo"); bm.to_mesh(me_tb); bm.free()
obj_tb = bpy.data.objects.new("CapaTubo", me_tb); bpy.context.collection.objects.link(obj_tb)

max_y_antes = max(v.co.y for v in obj_tb.data.vertices)
res_tubo = postprocess_repair.abrir_capa_tubo_fechado(obj_tb)
flag_pre = int(obj_tb.get("forge3d_capa_tubo_aberto", 0))
tris_pos = postprocess_repair.decimar(obj_tb, 1200, True, eh_organico=True)
postprocess_repair.reparar_malha(obj_tb, False)
flag_pos = int(obj_tb.get("forge3d_capa_tubo_aberto", 0))
max_y_pos = max(v.co.y for v in obj_tb.data.vertices)
bpy.ops.export_scene.gltf(filepath={str(out_glb)!r}, export_format="GLB")
with open(os.environ["FORGE3D_OUT_JSON"], "w", encoding="utf-8") as fp:
    json.dump({{"rf": res_flat, "rt": res_tubo, "f0": flag_pre, "f1": flag_pos, "my0": max_y_antes, "my1": max_y_pos, "tp": tris_pos}}, fp)
""",
    )
    from forge3d.qc_geom import topologia
    from forge3d.qc_glb import ler_glb_bin, malha

    assert res["rf"]["aplicado"] is False
    assert res["rt"]["aplicado"] is True and res["f0"] == 1 and res["f1"] == 0
    assert res["my1"] < res["my0"] - 0.05 and res["tp"] <= 1200
    gltf, binario = ler_glb_bin(out_glb)
    pos, tris = malha(gltf, binario)
    topo = topologia(pos, tris)
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0 and topo["island_count"] == 1
    bur = qc_volumetria.avaliar_buracos_silhueta_glb(pos, tris, {"tipo": "prop_estatico", "rota": "i23d", "parte": "capa"})
    assert bur["aprovado"] is True and bur["max_interior_hole_count"] == 0
