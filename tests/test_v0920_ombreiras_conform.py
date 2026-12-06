"""Independent black-box behavioral tests for v0.9.20 pauldron deltoid conform."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_geom, qc_uv

_RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = _RAIZ / "blender"

_V0920_BLENDER_SCRIPT = r'''
import bmesh, bpy, json, math, statistics, sys, traceback
from collections import deque
from pathlib import Path
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CFG = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, CFG["blender_dir"])
import postprocess_repair, smart_fit_contato


def _p25(vals):
    s = sorted(vals); pos = 0.25 * (len(s) - 1); lo = int(pos)
    return s[lo] + (pos - lo) * (s[min(lo + 1, len(s) - 1)] - s[lo])


def _build_body_and_save(blend_path):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def _box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y")
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * (p1 - p0).length)) + (p0 + p1) * 0.5
    for c, sz in (
        ((0, -0.02, 0.88), (0.27, 0.16, 0.16)), ((0, -0.005, 0.96), (0.22, 0.145, 0.11)), ((0, 0.006, 1.06), (0.185, 0.135, 0.16)), ((0, 0.002, 1.15), (0.225, 0.15, 0.12)),
        ((0, 0.0, 1.24), (0.255, 0.165, 0.15)), ((0, -0.022, 1.375), (0.265, 0.145, 0.105)), ((0, -0.015, 1.495), (0.075, 0.075, 0.13)), ((0, -0.005, 1.635), (0.168, 0.188, 0.21)),
    ): _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.095, v.co.y * 0.108 - 0.005, v.co.z * 0.115 + 1.645))
    aa = math.radians(39.0); d_ua = 0.20 / math.cos(aa)
    for s in (1.0, -1.0):
        _seg((s * 0.095, -0.02, 0.86), (s * 0.13, -0.008, 0.44), 0.095, 0.095)
        _seg((s * 0.13, -0.008, 0.46), (s * 0.15, 0.0, 0.055), 0.08, 0.08); _box((s * 0.15, 0.055, 0.045), (0.086, 0.205, 0.09))
        _seg((s * 0.055, -0.018, 1.425), (s * 0.185, -0.022, 1.385), 0.068, 0.08)
        for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]:
            v.co = Vector((v.co.x * 0.050 + s * 0.188, v.co.y * 0.055 - 0.022, v.co.z * 0.064 + 1.368))
        sh, d_arm = Vector((s * 0.19, -0.022, 1.37)), Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        _seg(sh, sh + d_arm * d_ua, 0.072, 0.072); _seg(sh + d_arm * d_ua, sh + d_arm * (d_ua + 0.24), 0.060, 0.060); _seg(sh + d_arm * (d_ua + 0.24), sh + d_arm * (d_ua + 0.38), 0.050, 0.036)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoFemaleAPose", me); bpy.context.collection.objects.link(corpo); bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode, mod.voxel_size = "VOXEL", 0.018; bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    min_z = min(v.co.z for v in corpo.data.vertices)
    for v in corpo.data.vertices: v.co.z -= min_z
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update()
    arm = bpy.data.armatures.new("RigArm"); rig = bpy.data.objects.new("Rig", arm); bpy.context.collection.objects.link(rig); bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT"); eb = arm.edit_bones
    bone_defs = [("Hips", (0, -0.015, 0.90), (0, -0.015, 1.02), None), ("Spine", (0, -0.01, 1.02), (0, -0.01, 1.18), "Hips"), ("Chest", (0, -0.015, 1.18), (0, -0.02, 1.42), "Spine"), ("Neck", (0, -0.015, 1.42), (0, -0.015, 1.54), "Chest"), ("Head", (0, -0.01, 1.54), (0, -0.01, 1.74), "Neck")]
    for side, s in (("L", 1.0), ("R", -1.0)):
        sh, d_arm = Vector((s * 0.190, -0.022, 1.370)), Vector((s * math.sin(aa), 0.0, -math.cos(aa))); el = sh + d_arm * d_ua
        bone_defs += [(f"Shoulder.{side}", (s * 0.055, -0.02, 1.375), sh, "Chest"), (f"UpperArm.{side}", sh, el, f"Shoulder.{side}"), (f"LowerArm.{side}", el, sh + d_arm * (d_ua + 0.24), f"UpperArm.{side}")]
    for nm, h, t, par in bone_defs:
        b = eb.new(nm); b.head, b.tail = Vector(h), Vector(t)
        if par: b.parent = eb[par]
    bpy.ops.object.mode_set(mode="OBJECT"); corpo.parent = rig; bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    c_pts = [corpo.matrix_world @ v.co for v in corpo.data.vertices]; cx = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts)); mr, bones = rig.matrix_world, rig.data.bones
    sh_z = 0.5 * float((mr @ bones["UpperArm.L"].head_local).z + (mr @ bones["UpperArm.R"].head_local).z)
    sh_half = max(abs(float((mr @ bones["UpperArm.L"].head_local).x) - cx), abs(float((mr @ bones["UpperArm.R"].head_local).x) - cx))
    elbow_z = 0.5 * float((mr @ bones["UpperArm.L"].tail_local).z + (mr @ bones["UpperArm.R"].tail_local).z)
    ua_deg = math.degrees(math.acos(max(-1.0, min(1.0, float((-((mr @ bones["UpperArm.L"].tail_local) - (mr @ bones["UpperArm.L"].head_local)).normalized()).z)))))
    delt = [[p.y for p in c_pts if (sh_z - 0.07) <= p.z <= (sh_z + 0.05) and s * (p.x - cx) >= 0.85 * sh_half] for s in (1.0, -1.0)]
    return {"bones": [b.name for b in bones], "height_m": float(max(p.z for p in c_pts) - min(p.z for p in c_pts)), "cx": float(cx), "sh_z": float(sh_z), "sh_half": float(sh_half), "elbow_z": float(elbow_z), "upper_arm_deg": float(ua_deg), "deltoid_y_span": 0.5 * float(sum(max(d) - min(d) for d in delt))}


def _make_wide_pauldron(nome, *, bridge=False):
    bm = bmesh.new(); uv_layer = bm.loops.layers.uv.new("UVMap"); face_uvs, ports = [], {}
    nt, nu, thick, tilt = 10, 12, 0.014, math.radians(39.0)
    add_f = lambda vs, uvs: face_uvs.append((bm.faces.new(vs), uvs))
    for s in (-1.0, 1.0):
        e_down, e_rad, origin = Vector((s * math.sin(tilt), 0.0, -math.cos(tilt))), Vector((s * math.cos(tilt), 0.0, math.sin(tilt))), Vector((s * 0.190, -0.022, 1.370))
        p_in = [[origin + (-0.055 + 0.165 * (it / nt)) * e_down + ((0.086 - 0.036 * ((it / nt) ** 1.6) + 0.010 * math.sin(math.pi * it / nt)) * (max(0.0, math.cos((-0.50 + iu / nu) * math.pi)) ** 0.45)) * e_rad + Vector((0.0, 0.078 * (0.90 + 0.10 * math.sin(math.pi * it / nt)) * math.sin((-0.50 + iu / nu) * math.pi), 0.0)) for iu in range(nu + 1)] for it in range(nt + 1)]
        vi, vo = [], []
        for it in range(nt + 1):
            ri, ro = [], []
            for iu in range(nu + 1):
                p0 = p_in[it][iu]; n_out = (s * (p_in[min(nt, it + 1)][iu] - p_in[max(0, it - 1)][iu]).cross(p_in[it][min(nu, iu + 1)] - p_in[it][max(0, iu - 1)])).normalized()
                if (p0 - origin).dot(n_out) < 0.0: n_out = -n_out
                ri.append(bm.verts.new(p0)); ro.append(bm.verts.new(p0 + thick * n_out))
            vi.append(ri); vo.append(ro)
        u0, du_uv, dv_uv, rim = (0.04 if s < 0 else 0.60), 0.36 / nu, 0.36 / nt, 0.015
        uvo, uvi = (lambda ii, jj: (u0 + jj * du_uv, 0.06 + ii * dv_uv)), (lambda ii, jj: (u0 + jj * du_uv, 0.56 + ii * dv_uv))
        for it in range(nt):
            for iu in range(nu):
                add_f((vo[it][iu], vo[it + 1][iu], vo[it + 1][iu + 1], vo[it][iu + 1]), [uvo(it, iu), uvo(it + 1, iu), uvo(it + 1, iu + 1), uvo(it, iu + 1)])
                add_f((vi[it][iu], vi[it][iu + 1], vi[it + 1][iu + 1], vi[it + 1][iu]), [uvi(it, iu), uvi(it, iu + 1), uvi(it + 1, iu + 1), uvi(it + 1, iu)])
        for iu in range(nu):
            a, b = uvo(0, iu), uvo(0, iu + 1)
            if not (bridge and iu < 4): add_f((vi[0][iu], vo[0][iu], vo[0][iu + 1], vi[0][iu + 1]), [(a[0], a[1] - rim), a, b, (b[0], b[1] - rim)])
            a, b = uvo(nt, iu), uvo(nt, iu + 1); add_f((vo[nt][iu], vi[nt][iu], vi[nt][iu + 1], vo[nt][iu + 1]), [a, (a[0], a[1] + rim), (b[0], b[1] + rim), b])
        for it in range(nt):
            a, b = uvo(it, 0), uvo(it + 1, 0); add_f((vo[it][0], vi[it][0], vi[it + 1][0], vo[it + 1][0]), [a, (a[0] - rim, a[1]), (b[0] - rim, b[1]), b])
            a, b = uvo(it, nu), uvo(it + 1, nu); add_f((vi[it][nu], vo[it][nu], vo[it + 1][nu], vi[it + 1][nu]), [(a[0] + rim, a[1]), a, b, (b[0] + rim, b[1])])
        if bridge: ports[s] = [vi[0][i] for i in range(5)] + [vo[0][i] for i in range(4, -1, -1)]
    if bridge:
        pl, pr = ports[1.0], ports[-1.0]
        rings = [pl] + [[bm.verts.new(Vector(((1 - f) * a.co.x + f * b.co.x, (1 - f) * a.co.y + f * b.co.y - (0.032 if idx < 5 else 0.068) * math.sin(math.pi * f), max(1.430, (1 - f) * a.co.z + f * b.co.z) + (0.005 if idx < 5 else 0.048) * math.sin(math.pi * f)))) for idx, (a, b) in enumerate(zip(pl, pr))] for f in (0.15, 0.38, 0.50, 0.62, 0.85)] + [pr]
        for ri in range(len(rings) - 1):
            a, b, ua, ub = rings[ri], rings[ri + 1], 0.44 + 0.12 * (ri / (len(rings) - 1)), 0.44 + 0.12 * ((ri + 1) / (len(rings) - 1))
            for k in range(10):
                k2 = (k + 1) % 10; add_f((a[k], b[k], b[k2], a[k2]), [(ua, 0.06 + 0.36 * (k / 10)), (ub, 0.06 + 0.36 * (k / 10)), (ub, 0.06 + 0.36 * ((k + 1) / 10)), (ua, 0.06 + 0.36 * ((k + 1) / 10))])
    for face, uvs in face_uvs:
        for loop, uv in zip(face.loops, uvs): loop[uv_layer].uv = uv
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces)); me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj)
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=8, height=8); img.pixels[:] = [0.46, 0.51, 0.58, 1.0] * 64
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"]); me.materials.append(mat)
    return obj


def _audit_world(peca, corpo, cx, sh_half, sh_z):
    bm_c = bmesh.new(); bm_c.from_mesh(corpo.data); bmesh.ops.transform(bm_c, matrix=corpo.matrix_world, verts=bm_c.verts); bmesh.ops.triangulate(bm_c, faces=list(bm_c.faces)); bm_c.normal_update(); bvh_c = BVHTree.FromBMesh(bm_c)
    bm_p = bmesh.new(); bm_p.from_mesh(peca.data); bmesh.ops.transform(bm_p, matrix=peca.matrix_world, verts=bm_p.verts); bmesh.ops.triangulate(bm_p, faces=list(bm_p.faces)); bm_p.normal_update(); bvh_p = BVHTree.FromBMesh(bm_p)
    try:
        sds, delt_sds = [], []
        for v in bm_p.verts:
            loc, norm, _f, _d = bvh_c.find_nearest(v.co)
            if loc is None or norm is None: continue
            sd = float((v.co - loc).dot(norm)); sds.append(sd)
            if v.normal.dot(norm) < 0.25 and 0.85 * sh_half <= abs(v.co.x - cx) <= 1.35 * sh_half and v.co.z >= sh_z - 0.03: delt_sds.append(sd)
        seen, islands = set(), []; bm_p.verts.ensure_lookup_table()
        for v in bm_p.verts:
            if v.index in seen: continue
            comp, q = set(), deque([v]); seen.add(v.index)
            while q:
                cur = q.popleft(); comp.add(cur.index)
                for nb in (e.other_vert(cur) for e in cur.link_edges):
                    if nb.index not in seen: seen.add(nb.index); q.append(nb)
            islands.append(comp)
        istats = []
        for comp in islands:
            ips = [bm_p.verts[i].co for i in comp]; ctr = sum(ips, Vector((0.0, 0.0, 0.0))) / len(ips)
            vol = sum((f.verts[0].co - ctr).dot((f.verts[1].co - ctr).cross(f.verts[2].co - ctr)) / 6.0 for f in bm_p.faces if f.verts[0].index in comp)
            up = [abs(p.x - cx) for p in ips if p.z >= sh_z + 0.02]
            istats.append({"signed_volume": float(vol), "y_span": float(max(p.y for p in ips) - min(p.y for p in ips)), "upper_medial_abs_x": float(min(up)) if up else 0.0})
        pts = [v.co for v in bm_p.verts]
        return {"tri_overlaps": len(bvh_p.overlap(bvh_c)), "pen_verts": sum(1 for s in sds if s < 0.0), "min_sd": float(min(sds)), "delt_count": len(delt_sds), "delt_median_sd": float(statistics.median(delt_sds)) if delt_sds else 9.9, "delt_p25_sd": float(_p25(delt_sds)) if delt_sds else 9.9, "island_count": len(istats), "non_manifold": sum(1 for e in bm_p.edges if len(e.link_faces) != 2), "span_x": float(max(p.x for p in pts) - min(p.x for p in pts)), "islands": istats}
    finally:
        bm_p.free(); bm_c.free()


def _run_case(tag, blend_path, meta, folga_m, out_glb, *, bridge=False):
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    corpo, rig = next(o for o in bpy.data.objects if o.type == "MESH"), next(o for o in bpy.data.objects if o.type == "ARMATURE")
    peca = _make_wide_pauldron("Omb_" + tag, bridge=bridge); bpy.context.view_layer.update()
    pre = _audit_world(peca, corpo, meta["cx"], meta["sh_half"], meta["sh_z"])
    res = smart_fit_contato.posicionar_ombreiras_anatomico(peca, corpo, rig_obj=rig, folga_m=folga_m)
    post_aud = _audit_world(peca, corpo, meta["cx"], meta["sh_half"], meta["sh_z"])
    bpy.ops.object.select_all(action="DESELECT"); peca.select_set(True); bpy.context.view_layer.objects.active = peca
    bpy.ops.export_scene.gltf(filepath=out_glb, export_format="GLB", use_selection=True)
    return {"res": res, "pre": pre, "post": post_aud, "out_glb": out_glb}


out = {}
try:
    meta = _build_body_and_save(CFG["blend_path"]); out["corpo"] = meta
    for k, fm, br in (("c1_3mm", 0.003, False), ("c2_5mm", 0.005, False), ("c2_10mm", 0.010, False), ("c3_yoke", 0.006, True)):
        out[k] = _run_case(k, CFG["blend_path"], meta, fm, CFG[k + "_glb"], bridge=br)
except Exception:
    out["erro"] = traceback.format_exc()
Path(CFG["out_json"]).write_text(json.dumps(out), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _v0920_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    work = tmp_path_factory.mktemp("v0920_ombreiras_conform")
    cfg_p, script_p, out_p = work / "cfg.json", work / "run_v0920.py", work / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "blend_path": str(work / "base_body.blend"), "c1_3mm_glb": str(work / "c1.glb"), "c2_5mm_glb": str(work / "c2_5.glb"), "c2_10mm_glb": str(work / "c2_10.glb"), "c3_yoke_glb": str(work / "c3.glb"), "out_json": str(out_p)}), encoding="utf-8")
    script_p.write_text(_V0920_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)], cwd=str(_RAIZ), capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    data = json.loads(out_p.read_text(encoding="utf-8"))
    assert "erro" not in data, data.get("erro")
    return data


def _assert_fit_and_qc(m: dict[str, Any], *, min_sd: float, expected_islands: int) -> None:
    res, post_aud = m["res"], m["post"]
    assert res["aplicado"] is True and res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0 and res["signed_dist_min_m"] >= min_sd, res
    assert post_aud["tri_overlaps"] == 0 and post_aud["pen_verts"] == 0 and post_aud["min_sd"] >= min_sd, post_aud
    assert post_aud["island_count"] == expected_islands and post_aud["non_manifold"] == 0, post_aud
    assert all(isl["signed_volume"] > 1e-6 for isl in post_aud["islands"]), post_aud
    sf = qc_geom.avaliar_smart_fit_colisao({"smart_fit": {"posicionar_ombreiras": res}})
    assert sf["aplicavel"] is True and sf["aprovado"] is True, sf
    g, b = qc.ler_glb_bin(Path(m["out_glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["island_count"] == expected_islands and topo["nao_manifold"] == 0 and topo["invertidas"] == 0, topo
    uv = qc_uv._uv_status(g, b, forcar_area=True)
    assert uv["total_uv"] > 0 and uv["densidade_extrema"] == 0 and uv["uv_colapsada"] == 0 and uv["fora_intervalo"] == 0, uv


@pytest.mark.blender
def test_v0920_1_flat_dome_wide_y_39deg_apose_folga_3mm(_v0920_bundle: dict[str, Any]) -> None:
    corpo, m = _v0920_bundle["corpo"], _v0920_bundle["c1_3mm"]
    assert 1.70 <= corpo["height_m"] <= 1.78 and 38.0 <= corpo["upper_arm_deg"] <= 40.0 and {"UpperArm.L", "UpperArm.R", "Neck"} <= set(corpo["bones"]), corpo
    assert 0.18 <= corpo["sh_half"] <= 0.20 and 1.35 <= corpo["sh_z"] <= 1.39 and 1.15 <= corpo["elbow_z"] <= 1.19, corpo
    pre, post_aud = m["pre"], m["post"]
    assert all(isl["y_span"] >= 1.50 * corpo["deltoid_y_span"] for isl in pre["islands"]) and pre["delt_median_sd"] >= 0.028, (pre, corpo)
    _assert_fit_and_qc(m, min_sd=0.0028, expected_islands=2)
    assert post_aud["delt_count"] >= 8 and post_aud["delt_median_sd"] <= 0.018 and post_aud["delt_p25_sd"] <= 0.012, post_aud
    assert all(isl["upper_medial_abs_x"] >= 0.72 * corpo["sh_half"] for isl in post_aud["islands"]), post_aud


@pytest.mark.blender
@pytest.mark.parametrize(("key", "folga_m"), [("c2_5mm", 0.005), ("c2_10mm", 0.010)])
def test_v0920_2_folga_5mm_and_10mm_respect(_v0920_bundle: dict[str, Any], key: str, folga_m: float) -> None:
    corpo, m = _v0920_bundle["corpo"], _v0920_bundle[key]
    _assert_fit_and_qc(m, min_sd=folga_m - 0.0005, expected_islands=2)
    assert all(isl["upper_medial_abs_x"] >= 0.75 * corpo["sh_half"] for isl in m["post"]["islands"]), m["post"]


@pytest.mark.blender
def test_v0920_3_connected_single_yoke_non_regression(_v0920_bundle: dict[str, Any]) -> None:
    corpo, m = _v0920_bundle["corpo"], _v0920_bundle["c3_yoke"]
    assert m["pre"]["island_count"] == 1 and m["pre"]["span_x"] >= 0.75 * 2.0 * corpo["sh_half"], (m["pre"], corpo)
    _assert_fit_and_qc(m, min_sd=0.0055, expected_islands=1)
    assert m["post"]["span_x"] >= 0.75 * 2.0 * corpo["sh_half"], (m["post"], corpo)
