"""Independent black-box contract tests for paired armor smart-fit (botas & ombreiras)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_geom, qc_uv

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


def _rodar_blender_script(tmp_path: Path, codigo: str, tag: str = "pares") -> dict[str, Any]:
    blender = _blender_bin()
    out_json, script = tmp_path / f"out_{tag}.json", tmp_path / f"run_{tag}.py"
    script.write_text(codigo, encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(out_json)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=240,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


_BLENDER_PARES_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector

sys.path.insert(0, __BLENDER_DIR__)
import autorig, postprocess, postprocess_repair, smart_fit_armadura, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))

def _apply_uv_and_material(obj, nome):
    bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True); bpy.context.view_layer.objects.active = obj
    me = obj.data
    me.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
    mat = bpy.data.materials.new(f"{nome}_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(f"{nome}_Tex", width=64, height=64); img.pixels[:] = [0.44, 0.50, 0.58, 1.0] * (64 * 64)
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    me.materials.append(mat)

def _bvh_min_signed_dist(peca, corpo):
    bvh, bm_c = smart_fit_armadura._bvh_mundo(corpo)
    try:
        sds = [
            float((pw - loc).dot(norm))
            for v in peca.data.vertices
            for pw in [peca.matrix_world @ v.co]
            for loc, norm, _fi, _d in [bvh.find_nearest(pw)]
            if loc is not None and norm is not None
        ]
    finally:
        bm_c.free()
    return min(sds) if sds else -999.0

def _build_corpo_glb(glb_path):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y")
        mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.34,.20,.18)), ((0,0,1.05),(.30,.18,.16)), ((0,0,1.27),(.36,.21,.30)), ((0,0,1.48),(.10,.10,.12)), ((0,0,1.63),(.20,.22,.24))):
        box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.125, v.co.y * 0.135 - 0.01, v.co.z * 0.145 + 1.64))
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        box((s * 0.115, -0.01, 1.61), (0.04, 0.05, 0.07))
        seg((s*.13, 0, .88), (s*.17, 0, .45), .12, .12); seg((s*.17, 0, .47), (s*.20, 0, .06), .10, .10)
        box((s*.20, .075, .045), (.10, .24, .09))
        sh = Vector((s*.21, 0, 1.38)); d_arm = Vector((s*math.sin(aa), 0, -math.cos(aa)))
        el = sh + d_arm * 0.28; wr = el + d_arm * 0.26; tip = wr + d_arm * 0.16
        seg(sh, el, .095, .095); seg(el, wr, .085, .085); seg(wr, tip, .075, .045)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBase", me); bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.028
    bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    for p in corpo.data.polygons:
        p.use_smooth = True
    corpo.data.update()
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    mr, bones = rig.matrix_world, rig.data.bones
    return {
        "ossos": [b.name for b in bones],
        "head_max_z": max((corpo.matrix_world @ v.co).z for v in corpo.data.vertices),
        "sh_z": float((mr @ bones["Shoulder.L"].head_local).z),
        "neck_head_z": float((mr @ bones["Neck"].head_local).z),
        "neck_z": float((mr @ bones["Neck"].tail_local).z),
        "mid_biceps_z": 0.5 * float((mr @ bones["Shoulder.L"].tail_local).z + (mr @ bones["UpperArm.L"].tail_local).z),
        "foot_l_toe_y": float((mr @ bones["Toe.L"].tail_local).y),
        "foot_l_heel_y": float((mr @ bones["Foot.L"].head_local).y),
    }

def _make_bridged_boots_with_fin():
    bm, n_seg = bmesh.new(), 16
    prof = ((.000,.055,-.175,.055), (.005,.055,-.175,.055), (.020,.055,-.175,.055), (.050,.055,-.170,.055),
            (.095,.055,-.095,.052), (.150,.052,-.052,.050), (.220,.052,-.052,.052), (.300,.055,-.055,.055))
    def _loft(cx, skip_side):
        rings = []
        for z, yb, yf, hw in prof:
            yc, hy = 0.5 * (yb + yf), 0.5 * (yb - yf)
            rings.append([bm.verts.new((cx + hw * math.cos(2.0 * math.pi * (ia + 0.5) / n_seg), yc + hy * math.sin(2.0 * math.pi * (ia + 0.5) / n_seg), z)) for ia in range(n_seg)])
        for ir in range(len(rings) - 1):
            for ia in range(n_seg):
                if (ir, ia) not in skip_side:
                    ib = (ia + 1) % n_seg
                    bm.faces.new((rings[ir][ia], rings[ir][ib], rings[ir + 1][ib], rings[ir + 1][ia]))
        for k in range((n_seg // 2) - 1):
            bm.faces.new((rings[0][k], rings[0][n_seg - 1 - k], rings[0][n_seg - 2 - k], rings[0][k + 1]))
            bm.faces.new((rings[-1][k], rings[-1][k + 1], rings[-1][n_seg - 2 - k], rings[-1][n_seg - 1 - k]))
        return rings
    r_l = _loft(-0.11, {(1, 15)})
    r_r = _loft(0.11, {(1, 7), (1, 14), (1, 15), (1, 0)})
    port_l = [r_l[1][15], r_l[1][0], r_l[2][0], r_l[2][15]]
    port_r = [r_r[1][8], r_r[1][7], r_r[2][7], r_r[2][8]]
    mid_ring = [bm.verts.new((0.0, 0.5 * (vl.co.y + vr.co.y), vl.co.z)) for vl, vr in zip(port_l, port_r)]
    for a, b in ((port_l, mid_ring), (mid_ring, port_r)):
        for k in range(4):
            k2 = (k + 1) % 4
            bm.faces.new((a[k], a[k2], b[k2], b[k]))
    prev = [r_r[1][14], r_r[1][15], r_r[1][0], r_r[1][1], r_r[2][1], r_r[2][0], r_r[2][15], r_r[2][14]]
    for x_ext in (0.24, 0.34):
        nxt = [bm.verts.new((x_ext, v.co.y, v.co.z)) for v in prev]
        for k in range(8):
            k2 = (k + 1) % 8
            bm.faces.new((prev[k], prev[k2], nxt[k2], nxt[k]))
        prev = nxt
    for k in range(3):
        bm.faces.new((prev[k], prev[k + 1], prev[6 - k], prev[7 - k]))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new("BotasPonteBarbatana"); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new("BotasPonteBarbatana", me); bpy.context.collection.objects.link(obj)
    _apply_uv_and_material(obj, "Botas")
    return obj

def _make_hollow_pauldrons_pair():
    bm, nt, nu, thick = bmesh.new(), 8, 12, 0.018
    for s in (-1.0, 1.0):
        vi, vo = [], []
        for it in range(nt + 1):
            t = it / float(nt); r_xy = 0.095 - 0.040 * (t ** 1.6); sx = -s * 0.045 * (t ** 1.3)
            z_in = -0.12 + 0.226 * t; z_out = z_in + thick * (0.35 + 0.55 * t) * t
            ri, ro = [], []
            for iu in range(nu + 1):
                ang = (-0.60 + 1.20 * (iu / float(nu))) * math.pi; dx, dy = s * math.cos(ang), math.sin(ang)
                ri.append(bm.verts.new((s * 0.19 + sx + r_xy * dx, r_xy * 1.15 * dy, z_in)))
                ro.append(bm.verts.new((s * 0.19 + sx + (r_xy + thick) * dx, (r_xy + thick) * 1.15 * dy, z_out)))
            vi.append(ri); vo.append(ro)
        for it in range(nt):
            for iu in range(nu):
                bm.faces.new((vo[it][iu], vo[it][iu + 1], vo[it + 1][iu + 1], vo[it + 1][iu]))
                bm.faces.new((vi[it][iu + 1], vi[it][iu], vi[it + 1][iu], vi[it + 1][iu + 1]))
        for iu in range(nu):
            bm.faces.new((vi[0][iu], vi[0][iu + 1], vo[0][iu + 1], vo[0][iu]))
            bm.faces.new((vo[nt][iu], vo[nt][iu + 1], vi[nt][iu + 1], vi[nt][iu]))
        for it in range(nt):
            bm.faces.new((vi[it][0], vo[it][0], vo[it + 1][0], vi[it + 1][0]))
            bm.faces.new((vo[it][nu], vi[it][nu], vi[it + 1][nu], vo[it + 1][nu]))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new("OmbreirasPares"); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new("OmbreirasPares", me); bpy.context.collection.objects.link(obj)
    _apply_uv_and_material(obj, "Ombreiras")
    return obj

corpo_meta = _build_corpo_glb(CFG["corpo_glb"])

bpy.ops.wm.read_factory_settings(use_empty=True)
botas_obj = _make_bridged_boots_with_fin()
postprocess.exportar(CFG["botas_in_glb"], [botas_obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
corpo_a, rig_a, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
bpy.context.view_layer.update()
res_botas = smart_fit_armadura.posicionar_botas_anatomico(botas_obj, corpo_a, rig_obj=rig_a, folga_m=0.008)
min_sd_botas = _bvh_min_signed_dist(botas_obj, corpo_a)
postprocess.exportar(CFG["botas_out_glb"], [botas_obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")

bpy.ops.wm.read_factory_settings(use_empty=True)
omb_obj = _make_hollow_pauldrons_pair()
postprocess.exportar(CFG["omb_in_glb"], [omb_obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
corpo_b, rig_b, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
bpy.context.view_layer.update()
res_omb = smart_fit_contato.posicionar_ombreiras_anatomico(omb_obj, corpo_b, rig_obj=rig_b, folga_m=0.012)
min_sd_omb = _bvh_min_signed_dist(omb_obj, corpo_b)
omb_zs = [(omb_obj.matrix_world @ v.co).z for v in omb_obj.data.vertices]
postprocess.exportar(CFG["omb_out_glb"], [omb_obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")

Path(sys.argv[-1]).write_text(json.dumps({
    "corpo": corpo_meta,
    "botas": {"res": res_botas, "min_sd": min_sd_botas},
    "omb": {"res": res_omb, "min_sd": min_sd_omb, "z_min": min(omb_zs), "z_max": max(omb_zs)},
}), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _pares_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    work = tmp_path_factory.mktemp("smart_fit_pares")
    paths = {
        "corpo_glb": str(work / "corpo_aa56.glb"),
        "botas_in_glb": str(work / "botas_in.glb"), "botas_out_glb": str(work / "botas_out.glb"),
        "omb_in_glb": str(work / "omb_in.glb"), "omb_out_glb": str(work / "omb_out.glb"),
    }
    cfg_path = work / "cfg.json"
    cfg_path.write_text(json.dumps(paths), encoding="utf-8")
    script = _BLENDER_PARES_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(work, script, tag="pares")
    data["_paths"] = paths
    return data


@pytest.mark.blender
def test_blender_contrato_a_botas_ponte_barbatana_e_uv(_pares_bundle: dict[str, Any]) -> None:
    corpo = _pares_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and corpo["foot_l_toe_y"] > corpo["foot_l_heel_y"] + 0.02
    paths = _pares_bundle["_paths"]
    g_body, b_body = qc.ler_glb_bin(Path(paths["corpo_glb"]))
    topo_body = qc_geom.topologia(g_body, b_body)
    assert topo_body["nao_manifold"] == 0 and topo_body["invertidas"] == 0, topo_body

    g_in, b_in = qc.ler_glb_bin(Path(paths["botas_in_glb"]))
    topo_in = qc_geom.topologia(g_in, b_in)
    pos_in, _ = qc.malha(g_in, b_in)
    assert topo_in["island_count"] == 1 and topo_in["nao_manifold"] == 0 and topo_in["invertidas"] == 0, topo_in
    assert any(abs(p[0]) < 0.04 for p in pos_in) and max(p[0] for p in pos_in) >= 0.30

    g_out, b_out = qc.ler_glb_bin(Path(paths["botas_out_glb"]))
    topo_out = qc_geom.topologia(g_out, b_out)
    pos_out, _ = qc.malha(g_out, b_out)
    uv_out = qc_uv._uv_status(g_out, b_out)
    assert topo_out["island_count"] == 2 and topo_out["nao_manifold"] == 0 and topo_out["invertidas"] == 0, topo_out
    assert _pares_bundle["botas"]["min_sd"] >= 0.006, _pares_bundle["botas"]
    assert sum(1 for p in pos_out if abs(p[0]) < 0.04) == 0, "vertices residuais na fenda |X| < 0.04"
    assert min(p[0] for p in pos_out) < -0.04 and max(p[0] for p in pos_out) > 0.04
    assert uv_out["total_uv"] > 0 and uv_out["densidade_extrema"] == 0 and uv_out["uv_colapsada"] == 0 and uv_out["fora_intervalo"] == 0, uv_out


@pytest.mark.blender
def test_blender_contrato_b_ombreiras_deltoide_cabeca_e_uv(_pares_bundle: dict[str, Any]) -> None:
    corpo = _pares_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and "Neck" in corpo["ossos"]
    assert corpo["head_max_z"] >= corpo["sh_z"] + 0.28 and corpo["head_max_z"] > corpo["neck_head_z"]
    paths = _pares_bundle["_paths"]

    g_in, b_in = qc.ler_glb_bin(Path(paths["omb_in_glb"]))
    topo_in = qc_geom.topologia(g_in, b_in)
    pos_in, _ = qc.malha(g_in, b_in)
    h_in = max(p[1] for p in pos_in) - min(p[1] for p in pos_in)
    assert topo_in["island_count"] == 2 and topo_in["nao_manifold"] == 0 and topo_in["invertidas"] == 0, topo_in
    assert 0.20 <= h_in <= 0.28, h_in

    g_out, b_out = qc.ler_glb_bin(Path(paths["omb_out_glb"]))
    topo_out = qc_geom.topologia(g_out, b_out)
    pos_out, _ = qc.malha(g_out, b_out)
    uv_out = qc_uv._uv_status(g_out, b_out)
    z_min, z_max = min(p[1] for p in pos_out), max(p[1] for p in pos_out)
    omb = _pares_bundle["omb"]
    assert abs(z_min - omb["z_min"]) <= 1e-3 and abs(z_max - omb["z_max"]) <= 1e-3
    assert z_max <= corpo["neck_head_z"] + 0.12, (z_max, corpo["neck_head_z"])
    assert z_min > corpo["mid_biceps_z"], (z_min, corpo["mid_biceps_z"])
    assert topo_out["nao_manifold"] == 0 and topo_out["invertidas"] == 0 and topo_out["island_count"] == 2, topo_out
    assert omb["min_sd"] >= 0.010, omb
    assert uv_out["total_uv"] > 0 and uv_out["densidade_extrema"] == 0 and uv_out["uv_colapsada"] == 0 and uv_out["fora_intervalo"] == 0, uv_out
