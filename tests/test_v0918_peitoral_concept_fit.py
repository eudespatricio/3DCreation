"""Independent behavioral Blender 5.2 contract tests for v0.9.18 concept-fit cuirass."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, profiles, qc, qc_geom, qc_uv
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


_V0918_BLENDER_SCRIPT = r'''
import json, math, statistics, sys, traceback
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CFG = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, CFG["blender_dir"])
import autorig, postprocess, postprocess_repair, smart_fit_armadura, smart_fit_contato


def _slice_cy(verts, z_lo, z_hi, x_lim=0.14):
    ys = [v.y for v in verts if z_lo <= v.z <= z_hi and abs(v.x) <= x_lim]
    return 0.5 * (min(ys) + max(ys)) if ys else 0.0


def _build_s_curved_female_glb(glb_path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm = bmesh.new()

    def _box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))

    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1)
        q = (p1 - p0).normalized().to_track_quat("Z", "Y")
        mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid

    # Slender ~1.74 m female S-curve profile: hips(-27mm), waist(+7mm), chest(0), upper back/shoulders(-40mm)
    for c, sz in (
        ((0.0, -0.027, 0.88), (0.27, 0.160, 0.16)),
        ((0.0, -0.008, 0.96), (0.22, 0.145, 0.11)),
        ((0.0, 0.007, 1.06), (0.185, 0.135, 0.16)),
        ((0.0, 0.003, 1.15), (0.225, 0.150, 0.12)),
        ((0.0, 0.0, 1.24), (0.255, 0.165, 0.15)),
        ((0.0, -0.040, 1.375), (0.255, 0.145, 0.11)),
        ((0.0, -0.020, 1.495), (0.075, 0.075, 0.13)),
        ((0.0, -0.005, 1.635), (0.168, 0.188, 0.21)),
    ):
        _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.075, v.co.y * 0.036 - 0.092, v.co.z * 0.110 + 1.430))
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        _seg((s * 0.095, -0.027, 0.86), (s * 0.135, -0.010, 0.44), 0.095, 0.095)
        _seg((s * 0.135, -0.010, 0.46), (s * 0.155, 0.0, 0.055), 0.080, 0.080)
        _box((s * 0.155, 0.055, 0.045), (0.086, 0.205, 0.090))
        sh = Vector((s * 0.175, -0.040, 1.390))
        d_arm = Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        el = sh + d_arm * 0.27
        wr = el + d_arm * 0.25
        tip = wr + d_arm * 0.15
        _seg(sh, el, 0.072, 0.072)
        _seg(el, wr, 0.064, 0.064)
        _seg(wr, tip, 0.056, 0.036)
    me = bpy.data.meshes.new("CorpoFemaleMesh")
    bm.to_mesh(me)
    bm.free()
    corpo = bpy.data.objects.new("CorpoFemale", me)
    bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo
    corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = 0.022
    bpy.ops.object.modifier_apply(modifier=mod.name)
    postprocess_repair.reparar_malha(corpo)

    bm_d = bmesh.new()
    bm_d.from_mesh(corpo.data)
    back_edges = [e for e in bm_d.edges if all(v.co.y < -0.072 and 1.30 <= v.co.z <= 1.55 for v in e.verts)]
    bmesh.ops.subdivide_edges(bm_d, edges=back_edges, cuts=2, use_grid_fill=True)
    bmesh.ops.triangulate(bm_d, faces=list(bm_d.faces))
    min_z = min(v.co.z for v in bm_d.verts)
    for v in bm_d.verts:
        v.co.z -= min_z
    bm_d.to_mesh(corpo.data)
    bm_d.free()
    for p in corpo.data.polygons:
        p.use_smooth = True
    corpo.data.update()

    c_vs = [v.co.copy() for v in corpo.data.vertices]
    back_hair_verts = sum(1 for v in c_vs if v.y < -0.072 and 1.30 <= v.z <= 1.55)
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    corpo.select_set(True)
    postprocess.exportar(
        glb_path, [rig, corpo], com_rig=True, com_animacao=False,
        export_tangents=False, export_image_format="NONE",
    )
    return {
        "ossos": [b.name for b in rig.data.bones],
        "height_m": float(max(v.z for v in c_vs) - min(v.z for v in c_vs)),
        "back_hair_verts": int(back_hair_verts),
        "cy_hips": float(_slice_cy(c_vs, 0.84, 0.91)),
        "cy_waist": float(_slice_cy(c_vs, 1.03, 1.09)),
        "cy_chest": float(_slice_cy(c_vs, 1.20, 1.26)),
        "cy_upper_back": float(_slice_cy(c_vs, 1.35, 1.42, x_lim=0.17)),
    }


def _interp_hourglass(t):
    pts = ((0.0, 0.132, 0.086), (0.35, 0.100, 0.068), (0.72, 0.1395, 0.094), (1.0, 0.125, 0.082))
    for k in range(len(pts) - 1):
        t0, rx0, ry0 = pts[k]
        t1, rx1, ry1 = pts[k + 1]
        if t <= t1:
            u = 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, (t - t0) / (t1 - t0))))
            return rx0 + (rx1 - rx0) * u, ry0 + (ry1 - ry0) * u
    return pts[-1][1], pts[-1][2]


def _make_hourglass_cuirass(nome, scale_xyz=(1.0, 1.0, 1.0), offset_xyz=(0.0, 0.0, 0.0)):
    bm = bmesh.new()
    n_seg, n_z, t_wall = 32, 16, 0.003
    holes = {(i % n_seg, j) for ic in (0, 16) for i in (ic - 2, ic - 1, ic, ic + 1) for j in (10, 11, 12, 13)}
    vi, vo = {}, {}
    for i in range(n_seg):
        ang = 2.0 * math.pi * i / float(n_seg)
        ca, sa = math.cos(ang), math.sin(ang)
        d_front = abs(math.atan2(ca, sa))
        d_back = abs(math.atan2(-ca, -sa))
        v_hem = max(0.0, 1.0 - d_front / (0.45 * math.pi))
        v_nk_f = max(0.0, 1.0 - d_front / (0.42 * math.pi))
        v_nk_b = max(0.0, 1.0 - d_back / (0.42 * math.pi))
        z_lo = -0.20 - 0.06 * v_hem
        z_hi = 0.24 - 0.085 * v_nk_f - 0.045 * v_nk_b
        for j in range(n_z + 1):
            t = j / float(n_z)
            rx, ry = _interp_hourglass(t)
            z = (1.0 - t) * z_lo + t * z_hi
            vi[(i, j)] = bm.verts.new((rx * ca, ry * sa, z))
            vo[(i, j)] = bm.verts.new(((rx + t_wall) * ca, (ry + t_wall) * sa, z))
    for i in range(n_seg):
        i1, im = (i + 1) % n_seg, (i - 1) % n_seg
        for j in range(n_z):
            if (i, j) in holes:
                continue
            c00, c10, c11, c01 = (i, j), (i1, j), (i1, j + 1), (i, j + 1)
            bm.faces.new((vo[c00], vo[c10], vo[c11], vo[c01]))
            bm.faces.new((vi[c00], vi[c01], vi[c11], vi[c10]))
            for a, b, is_bnd in (
                (c00, c10, j == 0 or (i, j - 1) in holes),
                (c10, c11, (i1, j) in holes),
                (c11, c01, j + 1 == n_z or (i, j + 1) in holes),
                (c01, c00, (im, j) in holes),
            ):
                if is_bnd:
                    bm.faces.new((vi[a], vi[b], vo[b], vo[a]))
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    obj.scale = scale_xyz
    obj.location = offset_xyz
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03)
    bpy.ops.object.mode_set(mode="OBJECT")
    mat = bpy.data.materials.new(nome + "_Mat")
    mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=64, height=64)
    img.pixels[:] = [0.45, 0.50, 0.58, 1.0] * (64 * 64)
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    me.materials.append(mat)
    return obj


def _tri_world_bvh(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.normal_update()
    return BVHTree.FromBMesh(bm), bm


def _run_fit_case(tag, corpo_glb, scale_xyz, offset_xyz, folga_m, out_glb=None, decimate_ratio=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_hourglass_cuirass("Cuirass_" + tag, scale_xyz, offset_xyz)
    if decimate_ratio is not None:
        mod = peca.modifiers.new("CoarseDecimate", "DECIMATE")
        mod.ratio = float(decimate_ratio)
        bpy.context.view_layer.objects.active = peca
        peca.select_set(True)
        bpy.ops.object.modifier_apply(modifier=mod.name)
    pre_xs = [v.co.x for v in peca.data.vertices]
    pre_zs = [v.co.z for v in peca.data.vertices]
    pre_aspect = (max(pre_xs) - min(pre_xs)) / max(max(pre_zs) - min(pre_zs), 1e-6)
    pre_max_edge_m = max(((peca.data.vertices[e.vertices[0]].co - peca.data.vertices[e.vertices[1]].co).length for e in peca.data.edges), default=0.0)
    corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(corpo_glb)
    bpy.context.view_layer.update()
    res = smart_fit_armadura.posicionar_peitoral_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=folga_m)
    c_pts = [corpo_obj.matrix_world @ v.co for v in corpo_obj.data.vertices]
    cx = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts))
    cy = 0.5 * (min(p.y for p in c_pts) + max(p.y for p in c_pts))
    mr, bones = rig_obj.matrix_world, rig_obj.data.bones
    sh_z = 0.5 * (float((mr @ bones["Shoulder.L"].head_local).z) + float((mr @ bones["Shoulder.R"].head_local).z))
    sh_half = max(abs(float((mr @ bones["Shoulder.L"].tail_local).x) - cx), abs(float((mr @ bones["Shoulder.R"].tail_local).x) - cx))
    chest_z = 0.5 * (float((mr @ bones["Chest"].head_local).z) + float((mr @ bones["Chest"].tail_local).z))
    neck_y = float((mr @ bones["Neck"].head_local).y)
    neck_top_z = float((mr @ bones["Neck"].tail_local).z)
    bvh_c, bm_c = _tri_world_bvh(corpo_obj)
    bvh_p, bm_p = _tri_world_bvh(peca)
    try:
        pts_w = [v.co.copy() for v in bm_p.verts]
        sds = [
            float((pw - loc).dot(norm))
            for pw in pts_w
            for loc, norm, _f, _d in [bvh_c.find_nearest(pw)]
            if loc is not None and norm is not None
        ]
        tri_overlaps = len(bvh_p.overlap(bvh_c))
        edge_sample_pen = 0
        for e in bm_p.edges:
            p0, p1 = e.verts[0].co, e.verts[1].co
            for t in (0.25, 0.5, 0.75):
                pw = p0.lerp(p1, t)
                loc, norm, _f, _d = bvh_c.find_nearest(pw)
                if loc is not None and norm is not None and float((pw - loc).dot(norm)) < -0.0005:
                    edge_sample_pen += 1
        max_edge_m = max(((e.verts[0].co - e.verts[1].co).length for e in bm_p.edges), default=0.0)
        upper_wall_thicknesses = []
        for f in bm_p.faces:
            c = f.calc_center_median()
            if c.z >= sh_z - 0.08 and f.normal.y > 0.5:
                n = f.normal.normalized()
                loc, _hn, _idx, dist = bvh_p.ray_cast(c - n * 0.0005, -n, 0.030)
                if loc is not None:
                    upper_wall_thicknesses.append(float(dist))
    finally:
        bm_p.free()
        bm_c.free()
    ch_body = [p for p in c_pts if abs(p.z - chest_z) <= 0.06 and abs(p.x - cx) <= 0.16]
    cx_ch = 0.5 * (min(p.x for p in ch_body) + max(p.x for p in ch_body))
    cy_ch = 0.5 * (min(p.y for p in ch_body) + max(p.y for p in ch_body))
    ch_peca = [p for p in pts_w if abs(p.z - chest_z) <= 0.08]
    xs, ys, zs = [p.x for p in pts_w], [p.y for p in pts_w], [p.z for p in pts_w]
    xs_ch = [p.x for p in ch_peca]
    ys_ch = [p.y for p in ch_peca]
    upper_back_sds = [sd for p, sd in zip(pts_w, sds) if p.z >= sh_z - 0.04 and p.y < cy_ch]
    upper_zone_sds = [sd for p, sd in zip(pts_w, sds) if p.z >= sh_z - 0.04]
    upper_chest_sds = [sd for p, sd in zip(pts_w, sds) if p.z >= sh_z - 0.08]
    z_max = max(zs)
    armor_front_y_max = max((p.y for p in pts_w if p.z >= sh_z - 0.08), default=-999.0)
    clav_ys = [
        p.y for p in c_pts
        if (sh_z - 0.08) <= p.z <= z_max and abs(p.x - cx) <= 0.14 and p.y > neck_y - 0.05
    ]
    body_clav_front_y_max = max(clav_ys, default=999.0)
    def _in_sh_corridor(p):
        return 0.55 * sh_half <= abs(p.x - cx) <= 0.82 * sh_half and p.y >= neck_y - 0.065

    body_sh_top = max((p.z for p in c_pts if _in_sh_corridor(p) and (sh_z - 0.04) <= p.z <= (neck_top_z + 0.02)), default=999.0)
    armor_sh_top = max((p.z for p in pts_w if _in_sh_corridor(p)), default=-999.0)
    if out_glb:
        postprocess.exportar(out_glb, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    return {
        "ok": True, "pre_aspect": float(pre_aspect), "pre_max_edge_m": float(pre_max_edge_m), "res": res,
        "span_x": float(max(xs) - min(xs)), "span_z": float(max(zs) - min(zs)),
        "z_min": float(min(zs)), "z_max": float(z_max),
        "min_sd": float(min(sds)), "median_sd": float(statistics.median(sds)),
        "penetrating_lt_minus_0_5mm": sum(1 for s in sds if s < -0.0005),
        "tri_overlaps": int(tri_overlaps), "edge_sample_pen": int(edge_sample_pen),
        "max_edge_m": float(max_edge_m),
        "body_sh_top": float(body_sh_top), "armor_sh_top": float(armor_sh_top),
        "upper_back_cnt": len(upper_back_sds),
        "upper_back_pen": sum(1 for s in upper_back_sds if s < -0.0005),
        "upper_zone_pen": sum(1 for s in upper_zone_sds if s < -0.0005),
        "upper_chest_cnt": len(upper_chest_sds),
        "upper_chest_pen": sum(1 for s in upper_chest_sds if s < -0.0005),
        "upper_wall_count": len(upper_wall_thicknesses),
        "upper_wall_median": float(statistics.median(upper_wall_thicknesses)) if upper_wall_thicknesses else 0.0,
        "armor_front_y_max": float(armor_front_y_max),
        "body_clav_front_y_max": float(body_clav_front_y_max),
        "hip_z": float((mr @ bones["Hips"].head_local).z),
        "neck_head_z": float((mr @ bones["Neck"].head_local).z),
        "sh_z": float(sh_z),
        "wraps_xy": bool(ch_peca and min(xs_ch) < cx_ch < max(xs_ch) and min(ys_ch) < cy_ch < max(ys_ch) and min(xs) < cx < max(xs) and min(ys) < cy < max(ys)),
        "max_abs_x": float(max(abs(x - cx) for x in xs)),
        "lower_arm_x": float(min(abs(float((mr @ bones["LowerArm.L"].head_local).x) - cx), abs(float((mr @ bones["LowerArm.R"].head_local).x) - cx))),
        "glb": out_glb,
    }


out = {}
try:
    out["corpo"] = _build_s_curved_female_glb(CFG["corpo_glb"])
    out["concept"] = _run_fit_case("concept", CFG["corpo_glb"], (1.0, 1.0, 1.0), (0.0, 0.0, 0.0), 0.005, CFG["concept_glb"])
    out["oversized"] = _run_fit_case("over", CFG["corpo_glb"], (1.45, 1.45, 1.45), (0.03, -0.02, 0.08), 0.010)
    out["undersized"] = _run_fit_case("under", CFG["corpo_glb"], (0.70, 0.70, 0.70), (-0.02, 0.02, -0.06), 0.010)
    out["coarse_decimated"] = _run_fit_case("coarse", CFG["corpo_glb"], (1.0, 1.0, 1.0), (0.0, 0.0, 0.0), 0.005, CFG["coarse_glb"], decimate_ratio=0.14)
except Exception:
    out["erro"] = traceback.format_exc()
Path(CFG["out_json"]).write_text(json.dumps(out), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _v0918_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    work = tmp_path_factory.mktemp("v0918_peitoral_concept")
    cfg_p, script_p, out_p = work / "cfg.json", work / "run_v0918.py", work / "out.json"
    cfg_p.write_text(json.dumps({
        "blender_dir": str(_BLENDER_DIR),
        "corpo_glb": str(work / "corpo_s_curve_aa56.glb"),
        "concept_glb": str(work / "cuirass_concept_fit.glb"),
        "coarse_glb": str(work / "cuirass_coarse_decimated.glb"),
        "out_json": str(out_p),
    }), encoding="utf-8")
    script_p.write_text(_V0918_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=240,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    data = json.loads(out_p.read_text(encoding="utf-8"))
    assert "erro" not in data, data.get("erro")
    return data


@pytest.mark.blender
def test_v0918_1_slender_s_curved_female_concept_fit(_v0918_bundle: dict[str, Any]) -> None:
    corpo = _v0918_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and corpo["back_hair_verts"] >= 1000, corpo
    assert 1.70 <= corpo["height_m"] <= 1.78, corpo
    assert corpo["cy_hips"] < -0.015 and corpo["cy_waist"] > 0.0, corpo
    assert abs(corpo["cy_chest"]) <= 0.010 and corpo["cy_upper_back"] < -0.025, corpo

    m = _v0918_bundle["concept"]
    assert 0.52 <= m["pre_aspect"] <= 0.62, m["pre_aspect"]
    assert m["res"]["aplicado"] is True and m["res"]["nao_manifold"] == 0, m["res"]
    assert m["res"]["colisoes_tri"] == 0 and m["res"]["penetracoes_verts"] == 0, m["res"]
    assert m["span_x"] <= 0.34, m
    assert 0.50 <= (m["span_x"] / m["span_z"]) <= 0.68, m
    assert m["min_sd"] >= 0.0045 and m["penetrating_lt_minus_0_5mm"] == 0, m
    assert m["tri_overlaps"] == 0 and m["edge_sample_pen"] == 0, m
    assert m["median_sd"] <= 0.022, m
    assert m["armor_sh_top"] >= m["body_sh_top"] - 0.002, m
    assert m["z_min"] >= m["hip_z"], m
    assert m["z_max"] >= m["neck_head_z"] - 0.005, m
    assert m["span_z"] <= 0.575, m


@pytest.mark.blender
def test_v0918_2_s_curve_upper_back_and_uv_integrity(_v0918_bundle: dict[str, Any]) -> None:
    m = _v0918_bundle["concept"]
    assert m["upper_back_cnt"] > 0 and m["upper_back_pen"] == 0 and m["upper_zone_pen"] == 0, m

    g_p, b_p = qc.ler_glb_bin(Path(m["glb"]))
    topo_p = qc_geom.topologia(g_p, b_p)
    assert topo_p["nao_manifold"] == 0 and topo_p["invertidas"] == 0, topo_p
    assert topo_p["bordas_abertas"] == 0 and topo_p["genus"] == 3 and topo_p["volume_total"] > 0.0, topo_p

    uv_p = qc_uv._uv_status(g_p, b_p)
    assert uv_p["total_uv"] > 0 and uv_p["densidade_extrema"] == 0, uv_p
    assert uv_p["uv_colapsada"] == 0 and uv_p["fora_intervalo"] == 0, uv_p


@pytest.mark.blender
def test_v0918_3_oversized_and_undersized_cuirass_convergence(_v0918_bundle: dict[str, Any]) -> None:
    for tag in ("oversized", "undersized"):
        m = _v0918_bundle[tag]
        assert m["res"]["aplicado"] is True, (tag, m)
        assert m["min_sd"] >= 0.008, (tag, m)
        assert m["penetrating_lt_minus_0_5mm"] == 0, (tag, m)
        assert m["wraps_xy"] is True, (tag, m)
        assert m["max_abs_x"] < m["lower_arm_x"], (tag, m)


@pytest.mark.blender
def test_v0918_4_double_shell_wall_thickness_preserved(_v0918_bundle: dict[str, Any]) -> None:
    m = _v0918_bundle["concept"]
    assert m["upper_wall_count"] >= 8, m
    assert m["upper_wall_median"] >= 0.0020, m
    assert m["upper_chest_cnt"] > 0 and m["upper_chest_pen"] == 0, m
    assert m["armor_front_y_max"] >= m["body_clav_front_y_max"] + 0.003, m


@pytest.mark.blender
def test_v0918_5_coarse_decimated_zero_tri_collision(_v0918_bundle: dict[str, Any]) -> None:
    m = _v0918_bundle["coarse_decimated"]
    assert m["pre_max_edge_m"] >= 0.055 and m["max_edge_m"] >= 0.055, m
    assert m["res"]["aplicado"] is True, m["res"]
    assert m["res"]["colisoes_tri"] == 0 and m["res"]["penetracoes_verts"] == 0, m["res"]
    assert m["res"]["signed_dist_min_m"] >= 0.0045, m["res"]
    assert m["tri_overlaps"] == 0 and m["edge_sample_pen"] == 0 and m["min_sd"] >= 0.0045, m

    g_c, b_c = qc.ler_glb_bin(Path(m["glb"]))
    topo_c = qc_geom.topologia(g_c, b_c)
    assert topo_c["nao_manifold"] == 0 and topo_c["invertidas"] == 0, topo_c
    uv_c = qc_uv._uv_status(g_c, b_c)
    assert uv_c["densidade_extrema"] == 0 and uv_c["uv_colapsada"] == 0 and uv_c["fora_intervalo"] == 0, uv_c


def test_v0918_6_qc_g1_smart_fit_collision_gate(tmp_path: Path) -> None:
    (tmp_path / "m.glb").write_bytes(_glb_bytes())
    perfil = profiles.carregar("godot4")
    item = {"id": "equip.peitoral.01", "tipo": "prop_estatico", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 5000, "colisao": "none"}

    def _eval(sf_payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        medidas = {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0, "smart_fit": sf_payload}
        res = {"medidas": medidas, "arquivos": [{"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12}], "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "teste"}}
        sf = qc_geom.avaliar_smart_fit_colisao(medidas, res)
        rel = qc.verificar(item, perfil, tmp_path, res)
        return sf, rel, next(g for g in rel["gates"] if g["id"] == "G1")

    sf1, rel1, g1_1 = _eval({"posicionar_peitoral": {"colisoes_tri": 3, "penetracoes_verts": 0}})
    assert sf1["aplicavel"] is True and sf1["aprovado"] is False and sf1["colisoes_tri"] == 3 and "smart_fit_colisao_corpo" in sf1["motivos"]
    assert g1_1["status"] == "falhou" and g1_1["codigo"] == "FORGE-E-QC" and "smart_fit_colisao_corpo" in g1_1["medido"]["motivos"]
    assert rel1["aprovado"] is False and rel1["codigo"] == "FORGE-E-QC"

    sf2, rel2, g1_2 = _eval({"posicionar_peitoral": {"colisoes_tri": 0, "penetracoes_verts": 2}})
    assert sf2["aplicavel"] is True and sf2["aprovado"] is False and sf2["penetracoes_verts"] == 2 and "smart_fit_colisao_corpo" in sf2["motivos"]
    assert g1_2["status"] == "falhou" and g1_2["codigo"] == "FORGE-E-QC" and "smart_fit_colisao_corpo" in g1_2["medido"]["motivos"]
    assert rel2["aprovado"] is False and rel2["codigo"] == "FORGE-E-QC"

    sf3, rel3, g1_3 = _eval({"posicionar_peitoral": {"colisoes_tri": 0, "penetracoes_verts": 0}})
    assert sf3["aplicavel"] is True and sf3["aprovado"] is True and sf3["motivos"] == []
    assert g1_3["status"] == "ok" and g1_3["medido"]["smart_fit_colisao"]["aprovado"] is True and rel3["aprovado"] is True

    sf4, rel4, g1_4 = _eval({"aplicado": True, "posicionar_elmo": {"aplicado": True}})
    assert sf4["aplicavel"] is False and sf4["aprovado"] is True
    assert g1_4["status"] == "ok" and "smart_fit_colisao" not in g1_4["medido"] and rel4["aprovado"] is True

    sf_res_only = qc_geom.avaliar_smart_fit_colisao({}, {"smart_fit": {"posicionar_peitoral": {"colisoes_tri": 1, "penetracoes_verts": 0}}})
    assert sf_res_only["aplicavel"] is True and sf_res_only["aprovado"] is False and "smart_fit_colisao_corpo" in sf_res_only["motivos"]
