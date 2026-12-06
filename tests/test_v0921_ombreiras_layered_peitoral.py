"""Independent black-box behavioral tests for v0.9.21 layered pauldrons over hollow peitoral."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_geom, qc_uv

_RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = _RAIZ / "blender"

_V0921_BLENDER_SCRIPT = r'''
import bmesh, bpy, json, math, sys, traceback
from collections import deque
from pathlib import Path
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CFG = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8")); sys.path.insert(0, CFG["blender_dir"])
import postprocess_repair, smart_fit_contato

def _add_mat(obj, nome, rgba):
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True; img = bpy.data.images.new(nome + "_Tex", width=8, height=8); img.pixels[:] = rgba * 64
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img; mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"]); obj.data.materials.append(mat)

def _build_body_and_save(blend_path):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    _box = lambda c, sz: [setattr(v, "co", Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))) for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]]
    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y")
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]: v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * (p1 - p0).length)) + (p0 + p1) * 0.5
    for c, sz in (((0, -0.02, 0.88), (0.27, 0.16, 0.16)), ((0, -0.005, 0.96), (0.22, 0.145, 0.11)), ((0, 0.006, 1.06), (0.185, 0.135, 0.16)), ((0, 0.002, 1.15), (0.225, 0.15, 0.12)), ((0, 0.0, 1.24), (0.255, 0.165, 0.15)), ((0, -0.022, 1.375), (0.265, 0.145, 0.105)), ((0, -0.015, 1.495), (0.075, 0.075, 0.13)), ((0, -0.005, 1.635), (0.168, 0.188, 0.21))): _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]: v.co = Vector((v.co.x * 0.095, v.co.y * 0.108 - 0.005, v.co.z * 0.115 + 1.645))
    aa = math.radians(39.0); d_ua = 0.20 / math.cos(aa)
    for s in (1.0, -1.0):
        _seg((s * 0.095, -0.02, 0.86), (s * 0.13, -0.008, 0.44), 0.095, 0.095); _seg((s * 0.13, -0.008, 0.46), (s * 0.15, 0.0, 0.055), 0.08, 0.08); _box((s * 0.15, 0.055, 0.045), (0.086, 0.205, 0.09))
        _seg((s * 0.055, -0.018, 1.425), (s * 0.185, -0.022, 1.385), 0.068, 0.08)
        for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]: v.co = Vector((v.co.x * 0.050 + s * 0.188, v.co.y * 0.055 - 0.022, v.co.z * 0.064 + 1.368))
        sh, d_arm = Vector((s * 0.19, -0.022, 1.37)), Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        _seg(sh, sh + d_arm * d_ua, 0.072, 0.072); _seg(sh + d_arm * d_ua, sh + d_arm * (d_ua + 0.24), 0.060, 0.060); _seg(sh + d_arm * (d_ua + 0.24), sh + d_arm * (d_ua + 0.38), 0.050, 0.036)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoFemaleAPose", me); bpy.context.collection.objects.link(corpo); bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode, mod.voxel_size = "VOXEL", 0.018; bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    min_z = min(v.co.z for v in corpo.data.vertices)
    for v in corpo.data.vertices: v.co.z -= min_z
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update(); arm = bpy.data.armatures.new("RigArm"); rig = bpy.data.objects.new("Rig", arm); bpy.context.collection.objects.link(rig); bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT"); eb = arm.edit_bones
    bone_defs = [("Hips", (0, -0.015, 0.90), (0, -0.015, 1.02), None), ("Spine", (0, -0.01, 1.02), (0, -0.01, 1.18), "Hips"), ("Chest", (0, -0.015, 1.18), (0, -0.02, 1.42), "Spine"), ("Neck", (0, -0.015, 1.42), (0, -0.015, 1.54), "Chest"), ("Head", (0, -0.01, 1.54), (0, -0.01, 1.74), "Neck")]
    for side, s in (("L", 1.0), ("R", -1.0)):
        sh, d_arm = Vector((s * 0.190, -0.022, 1.370)), Vector((s * math.sin(aa), 0.0, -math.cos(aa))); el = sh + d_arm * d_ua
        bone_defs += [(f"Shoulder.{side}", (s * 0.055, -0.02, 1.375), sh, "Chest"), (f"UpperArm.{side}", sh, el, f"Shoulder.{side}"), (f"LowerArm.{side}", el, sh + d_arm * (d_ua + 0.24), f"UpperArm.{side}")]
    for nm, h, t, par in bone_defs: b = eb.new(nm); b.head, b.tail = Vector(h), Vector(t); (setattr(b, "parent", eb[par]) if par else None)
    bpy.ops.object.mode_set(mode="OBJECT"); corpo.parent = rig; bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    c_pts = [corpo.matrix_world @ v.co for v in corpo.data.vertices]; cx = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts)); mr, bones = rig.matrix_world, rig.data.bones
    sh_z, sh_half = 0.5 * float((mr @ bones["UpperArm.L"].head_local).z + (mr @ bones["UpperArm.R"].head_local).z), max(abs(float((mr @ bones["UpperArm.L"].head_local).x) - cx), abs(float((mr @ bones["UpperArm.R"].head_local).x) - cx))
    ua_deg = math.degrees(math.acos(max(-1.0, min(1.0, float((-((mr @ bones["UpperArm.L"].tail_local) - (mr @ bones["UpperArm.L"].head_local)).normalized()).z)))))
    return {"bones": [b.name for b in bones], "height_m": float(max(p.z for p in c_pts) - min(p.z for p in c_pts)), "cx": float(cx), "sh_z": float(sh_z), "sh_half": float(sh_half), "upper_arm_deg": float(ua_deg)}

def _make_hollow_peitoral(nome="Peitoral"):
    bm_s = bmesh.new(); n_seg, n_z, n_strap, j_arm, wall = 24, 6, 6, 3, 0.010
    z_lvls, rx_lvls, ry_lvls, cy_lvls = (1.03, 1.11, 1.19, 1.26, 1.32, 1.35, 1.368), (0.118, 0.134, 0.148, 0.150, 0.148, 0.148, 0.148), (0.094, 0.098, 0.106, 0.110, 0.108, 0.104, 0.100), (0.004, 0.002, -0.002, -0.010, -0.016, -0.019, -0.020)
    x_top, grid = {1: 0.148, 2: 0.127, 3: 0.106, 4: 0.086, 5: 0.044, 6: 0.0}, {}
    for j, z in enumerate(z_lvls):
        for i in range(n_seg):
            if j > j_arm and i in (0, 12): continue
            ang = 2.0 * math.pi * i / n_seg; ca, sa = math.cos(ang), math.sin(ang); x, y, zz = rx_lvls[j] * math.copysign(abs(ca) ** 0.52, ca), cy_lvls[j] + ry_lvls[j] * math.copysign(abs(sa) ** 0.52, sa), z
            if j > j_arm:
                f, idx_sym = (j - j_arm) / (n_z - j_arm), (i if i <= 6 else (12 - i if i <= 11 else (24 - i if i >= 18 else i - 12)))
                xt, yt, zt = (1.0 if (i <= 6 or i >= 18) else -1.0) * x_top[idx_sym], ((0.076 + 0.018 * (1.0 - idx_sym / 6.0)) if (1 <= i <= 11) else (-0.114 - 0.010 * (1.0 - idx_sym / 6.0))), (1.365 if idx_sym <= 4 else (1.335 if idx_sym == 5 else 1.325))
                x, y, zz = (1 - f) * x + f * xt, (1 - f) * y + f * yt, (1 - f) * z + f * zt
            grid[(i, j)] = bm_s.verts.new((x, y, zz))
    for j in range(n_z):
        for i in range(n_seg):
            if all((k, l) in grid for k in (i, (i + 1) % n_seg) for l in (j, j + 1)): bm_s.faces.new((grid[(i, j)], grid[((i + 1) % n_seg, j)], grid[((i + 1) % n_seg, j + 1)], grid[(i, j + 1)]))
    for f_cols, b_cols in (((1, 2, 3, 4), (23, 22, 21, 20)), ((8, 9, 10, 11), (16, 15, 14, 13))):
        rings = [[grid[(i, n_z)] for i in f_cols]] + [[bm_s.verts.new((0.5 * (grid[(fi, n_z)].co.x + grid[(bi, n_z)].co.x), 0.5 * (grid[(fi, n_z)].co.y + grid[(bi, n_z)].co.y) + math.copysign(abs(math.cos(math.pi * k / n_strap)) ** 0.55, math.cos(math.pi * k / n_strap)) * 0.5 * (grid[(fi, n_z)].co.y - grid[(bi, n_z)].co.y), 0.5 * (grid[(fi, n_z)].co.z + grid[(bi, n_z)].co.z) + 0.095 * (math.sin(math.pi * k / n_strap) ** 0.40))) for fi, bi in zip(f_cols, b_cols)] for k in range(1, n_strap)] + [[grid[(i, n_z)] for i in b_cols]]
        for k in range(n_strap):
            for c in range(3): bm_s.faces.new((rings[k][c], rings[k][c + 1], rings[k + 1][c + 1], rings[k + 1][c]))
    bm_s.verts.ensure_lookup_table(); bm_s.normal_update(); bmesh.ops.recalc_face_normals(bm_s, faces=list(bm_s.faces))
    if max(bm_s.faces, key=lambda f: f.calc_center_median().y).normal.y < 0: bmesh.ops.reverse_faces(bm_s, faces=list(bm_s.faces)); bm_s.normal_update()
    bm = bmesh.new(); uv_layer = bm.loops.layers.uv.new("UVMap"); vi, vo = {v.index: bm.verts.new(v.co) for v in bm_s.verts}, {v.index: bm.verts.new(v.co + wall * v.normal) for v in bm_s.verts}
    for f in bm_s.faces:
        idxs = [v.index for v in f.verts]
        for fo_i, ou in ((bm.faces.new([vo[k] for k in idxs]), 0.0), (bm.faces.new([vi[k] for k in reversed(idxs)]), 0.48)):
            for lp in fo_i.loops: lp[uv_layer].uv = (0.04 + ou + 0.42 * ((lp.vert.co.x + 0.18) / 0.36), 0.04 + 0.92 * ((lp.vert.co.z - 1.00) / 0.50))
    for e in bm_s.edges:
        if len(e.link_faces) == 1:
            le = next(lp for lp in e.link_faces[0].loops if lp.edge == e); a, b = le.vert.index, le.link_loop_next.vert.index
            for lp, uv in zip(bm.faces.new((vi[a], vi[b], vo[b], vo[a])).loops, ((0.02, 0.02), (0.03, 0.02), (0.03, 0.03), (0.02, 0.03))): lp[uv_layer].uv = uv
    bm_s.free(); bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces)); me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj); _add_mat(obj, nome, [0.35, 0.38, 0.44, 1.0]); return obj

def _make_wide_pauldron(nome, *, perturb_l_xz=(0.0, 0.0)):
    bm = bmesh.new(); uv_layer = bm.loops.layers.uv.new("UVMap"); face_uvs, nt, nu, thick, tilt = [], 10, 12, 0.014, math.radians(39.0)
    add_f = lambda vs, uvs: face_uvs.append((bm.faces.new(vs), uvs))
    for s in (-1.0, 1.0):
        e_down, e_rad, origin = Vector((s * math.sin(tilt), 0.0, -math.cos(tilt))), Vector((s * math.cos(tilt), 0.0, math.sin(tilt))), Vector((s * 0.190 + (perturb_l_xz[0] if s > 0 else 0.0), -0.022, 1.370 + (perturb_l_xz[1] if s > 0 else 0.0)))
        p_in = [[origin + (-0.055 + 0.165 * (it / nt)) * e_down + ((0.086 - 0.036 * ((it / nt) ** 1.6) + 0.010 * math.sin(math.pi * it / nt)) * (max(0.0, math.cos((-0.50 + iu / nu) * math.pi)) ** 0.45)) * e_rad + Vector((0.0, 0.078 * (0.90 + 0.10 * math.sin(math.pi * it / nt)) * math.sin((-0.50 + iu / nu) * math.pi), 0.0)) for iu in range(nu + 1)] for it in range(nt + 1)]
        vi, vo = [], []
        for it in range(nt + 1):
            ri, ro = [], []
            for iu in range(nu + 1):
                p0 = p_in[it][iu]; n_out = (s * (p_in[min(nt, it + 1)][iu] - p_in[max(0, it - 1)][iu]).cross(p_in[it][min(nu, iu + 1)] - p_in[it][max(0, iu - 1)])).normalized()
                if (p0 - origin).dot(n_out) < 0.0: n_out = -n_out
                ri.append(bm.verts.new(p0)); ro.append(bm.verts.new(p0 + thick * n_out))
            vi.append(ri); vo.append(ro)
        u0, du_uv, dv_uv, rim = (0.04 if s < 0 else 0.60), 0.36 / nu, 0.36 / nt, 0.015; uvo, uvi = (lambda ii, jj: (u0 + jj * du_uv, 0.06 + ii * dv_uv)), (lambda ii, jj: (u0 + jj * du_uv, 0.56 + ii * dv_uv))
        for it in range(nt):
            for iu in range(nu): add_f((vo[it][iu], vo[it + 1][iu], vo[it + 1][iu + 1], vo[it][iu + 1]), [uvo(it, iu), uvo(it + 1, iu), uvo(it + 1, iu + 1), uvo(it, iu + 1)]); add_f((vi[it][iu], vi[it][iu + 1], vi[it + 1][iu + 1], vi[it + 1][iu]), [uvi(it, iu), uvi(it, iu + 1), uvi(it + 1, iu + 1), uvi(it + 1, iu)])
        for iu in range(nu):
            a, b = uvo(0, iu), uvo(0, iu + 1); add_f((vi[0][iu], vo[0][iu], vo[0][iu + 1], vi[0][iu + 1]), [(a[0], a[1] - rim), a, b, (b[0], b[1] - rim)]); a, b = uvo(nt, iu), uvo(nt, iu + 1); add_f((vo[nt][iu], vi[nt][iu], vi[nt][iu + 1], vo[nt][iu + 1]), [a, (a[0], a[1] + rim), (b[0], b[1] + rim), b])
        for it in range(nt):
            a, b = uvo(it, 0), uvo(it + 1, 0); add_f((vo[it][0], vi[it][0], vi[it + 1][0], vo[it + 1][0]), [a, (a[0] - rim, a[1]), (b[0] - rim, b[1]), b]); a, b = uvo(it, nu), uvo(it + 1, nu); add_f((vi[it][nu], vo[it][nu], vo[it + 1][nu], vi[it + 1][nu]), [(a[0] + rim, a[1]), a, b, (b[0] + rim, b[1])])
    for face, uvs in face_uvs:
        for loop, uv in zip(face.loops, uvs): loop[uv_layer].uv = uv
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces)); me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free(); obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj); _add_mat(obj, nome, [0.46, 0.51, 0.58, 1.0]); return obj

def _to_world_bm(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data); bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts); bmesh.ops.triangulate(bm, faces=list(bm.faces)); bm.normal_update(); return bm

def _islands(bm_m):
    seen, comps = set(), []; bm_m.verts.ensure_lookup_table()
    for v in bm_m.verts:
        if v.index in seen: continue
        comp, q = set(), deque([v]); seen.add(v.index)
        while q:
            cur = q.popleft(); comp.add(cur.index)
            for nb in (e.other_vert(cur) for e in cur.link_edges):
                if nb.index not in seen: seen.add(nb.index); q.append(nb)
        comps.append(comp)
    return comps

def _audit_world(peca, corpo, cx, sh_z, *, bm_peit=None):
    bm_c, bm_p = _to_world_bm(corpo), _to_world_bm(peca); bvh_c, bvh_p = BVHTree.FromBMesh(bm_c), BVHTree.FromBMesh(bm_p)
    try:
        sds = [float((v.co - loc).dot(norm)) for v in bm_p.verts for loc, norm, _f, _d in (bvh_c.find_nearest(v.co),) if loc is not None and norm is not None]
        islands, istats = _islands(bm_p), {}
        for comp in islands:
            ips = [bm_p.verts[i].co for i in comp]; ctr = sum(ips, Vector((0.0, 0.0, 0.0))) / len(ips)
            vol = sum((f.verts[0].co - ctr).dot((f.verts[1].co - ctr).cross(f.verts[2].co - ctr)) / 6.0 for f in bm_p.faces if f.verts[0].index in comp)
            up = [abs(p.x - cx) for p in ips if p.z >= sh_z + 0.04]; istats["L" if ctr.x > cx else "R"] = {"signed_volume": float(vol), "upper_med_abs_x": float(min(up)) if up else 9.9}
        res = {"body_tri_overlaps": len(bvh_p.overlap(bvh_c)), "body_pen_verts": sum(1 for s in sds if s < 0.0), "body_min_sd": float(min(sds)), "island_count": len(islands), "non_manifold": sum(1 for e in bm_p.edges if len(e.link_faces) != 2), "islands": istats}
        if bm_peit is not None:
            bvh_peit = BVHTree.FromBMesh(bm_peit); p_pts = [v.co for v in bm_peit.verts]
            res.update({"peit_tri_overlaps": len(bvh_p.overlap(bvh_peit)), "peit_min_unsigned_dist": float(min(min(bvh_peit.find_nearest(v.co)[3] for v in bm_p.verts), min(bvh_p.find_nearest(v.co)[3] for v in bm_peit.verts))), "peit_outer_abs_x_L": float(max(p.x - cx for p in p_pts if p.z >= sh_z + 0.04 and p.x > cx)), "peit_outer_abs_x_R": float(max(cx - p.x for p in p_pts if p.z >= sh_z + 0.04 and p.x < cx)), "peit_max_z": float(max(p.z for p in p_pts)), "peit_non_manifold": sum(1 for e in bm_peit.edges if len(e.link_faces) != 2), "peit_island_count": len(_islands(bm_peit)), "peit_body_overlaps": len(bvh_peit.overlap(bvh_c))})
        return res
    finally: bm_p.free(); bm_c.free()

def _export_glb(objs, path):
    bpy.ops.object.select_all(action="DESELECT"); [o.select_set(True) for o in objs]; bpy.context.view_layer.objects.active = objs[0]; bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True)

out = {}
try:
    meta = _build_body_and_save(CFG["blend_path"]); out["corpo"] = meta; cx, sh_z = meta["cx"], meta["sh_z"]
    for tag, folga, use_glb, pert in (("c1", 0.003, False, (0.0, 0.0)), ("c2", 0.003, True, (0.0, 0.0)), ("c3", 0.005, None, (0.012, 0.015))):
        bpy.ops.wm.open_mainfile(filepath=CFG["blend_path"]); corpo, rig = next(o for o in bpy.data.objects if o.type == "MESH"), next(o for o in bpy.data.objects if o.type == "ARMATURE"); bm_peit, kw = None, {"rig_obj": rig, "folga_m": folga}
        if use_glb is False: peit = _make_hollow_peitoral("Peitoral_" + tag); bpy.context.view_layer.update(); bm_peit = _to_world_bm(peit); kw["sobre_objs"] = [peit]
        elif use_glb is True:
            peit2 = _make_hollow_peitoral("Peitoral_" + tag); bm_d = bmesh.new(); bmesh.ops.create_icosphere(bm_d, subdivisions=2, radius=0.09)
            for v in bm_d.verts: v.co += Vector((0.190, -0.022, 1.370))
            me_d = bpy.data.meshes.new("Icosphere"); bm_d.to_mesh(me_d); bm_d.free(); decoy = bpy.data.objects.new("Icosphere", me_d); bpy.context.collection.objects.link(decoy); bpy.context.view_layer.update()
            bm_peit = _to_world_bm(peit2); _export_glb([peit2, decoy], CFG["peit_glb"]); p2m, dm = peit2.data, decoy.data
            bpy.data.objects.remove(peit2, do_unlink=True); bpy.data.objects.remove(decoy, do_unlink=True); bpy.data.meshes.remove(p2m); bpy.data.meshes.remove(dm); kw["sobre_glbs"] = [CFG["peit_glb"]]
        omb = _make_wide_pauldron("Omb_" + tag, perturb_l_xz=pert); bpy.context.view_layer.update(); pre_objs, pre_meshes, pre_names = set(bpy.data.objects), set(bpy.data.meshes), sorted(o.name for o in bpy.data.objects)
        pre_aud = _audit_world(omb, corpo, cx, sh_z) if tag == "c3" else None; res = smart_fit_contato.posicionar_ombreiras_anatomico(omb, corpo, **kw)
        clean_objs, clean_meshes, post_names = (set(bpy.data.objects) == pre_objs), (set(bpy.data.meshes) == pre_meshes), sorted(o.name for o in bpy.data.objects)
        aud = _audit_world(omb, corpo, cx, sh_z, bm_peit=bm_peit); (bm_peit.free() if bm_peit is not None else None); _export_glb([omb], CFG[tag + "_glb"])
        out[tag] = {"res": res, "pre": pre_aud, "post": aud, "clean_objs": clean_objs, "clean_meshes": clean_meshes, "pre_names": pre_names, "post_names": post_names, "out_glb": CFG[tag + "_glb"]}
except Exception: out["erro"] = traceback.format_exc()
Path(CFG["out_json"]).write_text(json.dumps(out), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _v0921_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    work = tmp_path_factory.mktemp("v0921_ombreiras_layered_peitoral")
    cfg_p, script_p, out_p = work / "cfg.json", work / "run_v0921.py", work / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "blend_path": str(work / "base.blend"), "peit_glb": str(work / "peit.glb"), "c1_glb": str(work / "c1.glb"), "c2_glb": str(work / "c2.glb"), "c3_glb": str(work / "c3.glb"), "out_json": str(out_p)}), encoding="utf-8")
    script_p.write_text(_V0921_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)], cwd=str(_RAIZ), capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    data = json.loads(out_p.read_text(encoding="utf-8"))
    assert "erro" not in data, data.get("erro")
    return data


def _assert_common_qc(m: dict[str, Any], *, min_sd: float) -> None:
    res, aud = m["res"], m["post"]
    assert m["clean_objs"] is True and m["clean_meshes"] is True and m["post_names"] == m["pre_names"], m
    assert res["aplicado"] is True and res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0 and res["signed_dist_min_m"] >= min_sd, res
    assert aud["body_tri_overlaps"] == 0 and aud["body_pen_verts"] == 0 and aud["body_min_sd"] >= min_sd, aud
    assert aud["island_count"] == 2 and aud["non_manifold"] == 0 and set(aud["islands"]) == {"L", "R"}, aud
    assert all(isl["signed_volume"] > 1e-6 for isl in aud["islands"].values()), aud
    sf = qc_geom.avaliar_smart_fit_colisao({"smart_fit": {"posicionar_ombreiras": res}})
    assert sf["aplicavel"] is True and sf["aprovado"] is True, sf
    g, b = qc.ler_glb_bin(Path(m["out_glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["island_count"] == 2 and topo["nao_manifold"] == 0 and topo["invertidas"] == 0, topo
    uv = qc_uv._uv_status(g, b, forcar_area=True)
    assert uv["total_uv"] > 0 and uv["densidade_extrema"] == 0 and uv["uv_colapsada"] == 0 and uv["fora_intervalo"] == 0, uv


def _assert_layered_peitoral(m: dict[str, Any]) -> None:
    res, aud = m["res"], m["post"]
    assert aud["peit_island_count"] == 1 and aud["peit_non_manifold"] == 0 and aud["peit_body_overlaps"] == 0, aud
    assert 0.144 <= aud["peit_outer_abs_x_L"] <= 0.152 and 0.144 <= aud["peit_outer_abs_x_R"] <= 0.152 and 1.455 <= aud["peit_max_z"] <= 1.475, aud
    assert res["colisoes_sobre_tri"] == 0 and res["distancia_min_sobre_m"] >= 0.0018, res
    assert aud["peit_tri_overlaps"] == 0 and aud["peit_min_unsigned_dist"] >= 0.0018, aud
    l_med, r_med = aud["islands"]["L"]["upper_med_abs_x"], aud["islands"]["R"]["upper_med_abs_x"]
    assert abs(l_med - r_med) <= 0.012, (l_med, r_med, aud)
    assert l_med <= aud["peit_outer_abs_x_L"] + 0.004 and r_med <= aud["peit_outer_abs_x_R"] + 0.004, (l_med, r_med, aud)


@pytest.mark.blender
def test_v0921_1_layered_hollow_peitoral_symmetric_tuck(_v0921_bundle: dict[str, Any]) -> None:
    corpo, m = _v0921_bundle["corpo"], _v0921_bundle["c1"]
    assert 1.70 <= corpo["height_m"] <= 1.78 and 38.0 <= corpo["upper_arm_deg"] <= 40.0 and {"UpperArm.L", "UpperArm.R", "Neck"} <= set(corpo["bones"]), corpo
    assert 0.18 <= corpo["sh_half"] <= 0.20 and 1.35 <= corpo["sh_z"] <= 1.39, corpo
    _assert_common_qc(m, min_sd=0.0028)
    _assert_layered_peitoral(m)


@pytest.mark.blender
def test_v0921_2_sobre_glbs_roundtrip_icosphere_filter_and_cleanup(_v0921_bundle: dict[str, Any]) -> None:
    m = _v0921_bundle["c2"]
    assert "Icosphere" not in m["post_names"], m
    _assert_common_qc(m, min_sd=0.0028)
    _assert_layered_peitoral(m)


@pytest.mark.blender
def test_v0921_3_standalone_lr_symmetry_without_sobre(_v0921_bundle: dict[str, Any]) -> None:
    m = _v0921_bundle["c3"]
    assert abs(m["pre"]["islands"]["L"]["upper_med_abs_x"] - m["pre"]["islands"]["R"]["upper_med_abs_x"]) >= 0.008, m["pre"]
    _assert_common_qc(m, min_sd=0.0048)
    l_med, r_med = m["post"]["islands"]["L"]["upper_med_abs_x"], m["post"]["islands"]["R"]["upper_med_abs_x"]
    assert abs(l_med - r_med) <= 0.014, (l_med, r_med, m["post"])
