"""Independent black-box behavioral tests for v0.9.22 anatomical calcas and layered peitoral."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_geom, qc_uv

_RAIZ = Path(__file__).resolve().parents[1]

_V0922_BLENDER_SCRIPT = r'''
import bmesh, bpy, json, math, sys, traceback
from pathlib import Path
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CFG = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, CFG["raiz_dir"])
from blender import postprocess_repair, smart_fit, smart_fit_armadura

def _add_mat(obj, nome, rgba):
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=8, height=8); img.pixels[:] = rgba * 64
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    obj.data.materials.append(mat)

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
        sh, d_arm = Vector((s * 0.19, -0.022, 1.37)), Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        _seg((s * 0.055, -0.018, 1.425), (s * 0.185, -0.022, 1.385), 0.068, 0.08); _seg(sh, sh + d_arm * d_ua, 0.072, 0.072); _seg(sh + d_arm * d_ua, sh + d_arm * (d_ua + 0.24), 0.060, 0.060)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoHumano", me); bpy.context.collection.objects.link(corpo); bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode, mod.voxel_size = "VOXEL", 0.018; bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    min_z = min(v.co.z for v in corpo.data.vertices)
    for v in corpo.data.vertices: v.co.z -= min_z
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.02); bpy.ops.object.mode_set(mode="OBJECT")
    arm = bpy.data.armatures.new("RigArm"); rig = bpy.data.objects.new("Rig", arm); bpy.context.collection.objects.link(rig); bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT"); eb = arm.edit_bones
    bone_defs = [("Hips", (0, -0.015, 0.90), (0, -0.015, 1.02), None), ("Spine", (0, -0.01, 1.02), (0, -0.01, 1.18), "Hips"), ("Chest", (0, -0.015, 1.18), (0, -0.02, 1.42), "Spine"), ("Neck", (0, -0.015, 1.42), (0, -0.015, 1.54), "Chest"), ("Head", (0, -0.01, 1.54), (0, -0.01, 1.74), "Neck")]
    for side, s in (("L", 1.0), ("R", -1.0)):
        bone_defs += [(f"UpperLeg.{side}", (s * 0.095, -0.02, 0.86), (s * 0.13, -0.008, 0.44), "Hips"), (f"LowerLeg.{side}", (s * 0.13, -0.008, 0.44), (s * 0.15, 0.0, 0.055), f"UpperLeg.{side}"), (f"Foot.{side}", (s * 0.15, 0.0, 0.055), (s * 0.15, 0.12, 0.02), f"LowerLeg.{side}")]
    for nm, h, t, par in bone_defs: b = eb.new(nm); b.head, b.tail = Vector(h), Vector(t); (setattr(b, "parent", eb[par]) if par else None)
    bpy.ops.object.mode_set(mode="OBJECT"); corpo.parent = rig; bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    c_pts = [corpo.matrix_world @ v.co for v in corpo.data.vertices]
    return {"height_m": float(max(p.z for p in c_pts) - min(p.z for p in c_pts)), "hips_tail_z": float((rig.matrix_world @ rig.data.bones["Hips"].tail_local).z)}

def _solidify_uv(bm_s, f_uvs, nome, rgba, wall):
    bm_s.verts.index_update(); bm_s.verts.ensure_lookup_table(); bm_s.normal_update()
    bm = bmesh.new(); uv_lay = bm.loops.layers.uv.new("UVMap")
    vi, vo = {v.index: bm.verts.new(v.co) for v in bm_s.verts}, {v.index: bm.verts.new(v.co + wall * v.normal) for v in bm_s.verts}
    for f, uvs in zip(bm_s.faces, f_uvs):
        idxs = [v.index for v in f.verts]
        for fo_i, du in ((bm.faces.new([vo[k] for k in idxs]), 0.0), (bm.faces.new([vi[k] for k in reversed(idxs)]), 0.50)):
            seq = uvs if du == 0.0 else list(reversed(uvs))
            for lp, (u, v) in zip(fo_i.loops, seq): lp[uv_lay].uv = (u + du, v)
    b_edges = [e for e in bm_s.edges if len(e.link_faces) == 1]; n_be = max(len(b_edges), 1)
    for r_idx, e in enumerate(b_edges):
        le = next(lp for lp in e.link_faces[0].loops if lp.edge == e); a, b = le.vert.index, le.link_loop_next.vert.index
        u0, u1 = 0.02 + r_idx * (0.94 / n_be), 0.02 + (r_idx + 0.88) * (0.94 / n_be)
        for lp, uv in zip(bm.faces.new((vi[a], vi[b], vo[b], vo[a])).loops, ((u0, 0.02), (u1, 0.02), (u1, 0.05), (u0, 0.05))): lp[uv_lay].uv = uv
    bm_s.free(); bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces)); me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj); _add_mat(obj, nome, rgba); return obj

def _make_hollow_calcas(nome="Calcas", *, z_bot=0.22, z_crotch=0.52, z_top=0.95, y_off=0.025, x_leg=0.080, r_leg=0.040, rx_w=0.098, ry_w=0.062, wall=0.006):
    bm_s, f_uvs = bmesh.new(), []; n_leg, n_lr, n_pr = 16, 5, 5; legs = {}
    for side, s, u_base in (("L", 1.0, 0.04), ("R", -1.0, 0.26)):
        rings = []
        for ir in range(n_lr + 1):
            t = ir / n_lr; zz = z_bot + (z_crotch - z_bot) * t; xc = s * (x_leg + 0.015 * (1.0 - t)); rr = r_leg * (0.92 + 0.14 * t)
            rings.append([bm_s.verts.new((xc + rr * math.cos(2 * math.pi * i / n_leg), y_off + rr * math.sin(2 * math.pi * i / n_leg), zz)) for i in range(n_leg)])
        for ir in range(n_lr):
            v0, v1 = 0.08 + 0.40 * (ir / n_lr), 0.08 + 0.40 * ((ir + 1) / n_lr)
            for i in range(n_leg):
                j = (i + 1) % n_leg; u0, u1 = u_base + 0.20 * (i / n_leg), u_base + 0.20 * ((i + 1) / n_leg)
                bm_s.faces.new((rings[ir][i], rings[ir][j], rings[ir + 1][j], rings[ir + 1][i])); f_uvs.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
        legs[side] = rings[-1]
    L, R = legs["L"], legs["R"]
    bm_s.faces.new((L[7], L[8], R[0], R[1])); f_uvs.append([(0.465, 0.08), (0.495, 0.08), (0.495, 0.14), (0.465, 0.14)])
    bm_s.faces.new((L[8], L[9], R[15], R[0])); f_uvs.append([(0.465, 0.16), (0.495, 0.16), (0.495, 0.22), (0.465, 0.22)])
    loop0 = [L[i] for i in list(range(9, 16)) + list(range(0, 8))] + [R[i] for i in range(1, 16)]
    p_rings, n_w = [loop0], len(loop0)
    for k in range(1, n_pr + 1):
        al = (k / n_pr) ** 0.82; zz = z_crotch + (z_top - z_crotch) * (k / n_pr); row = []
        for m, v0 in enumerate(loop0):
            th = -0.5 * math.pi + 2.0 * math.pi * (m + 0.5) / n_w; tx, ty = rx_w * math.cos(th), y_off + ry_w * math.sin(th)
            row.append(bm_s.verts.new(((1 - al) * v0.co.x + al * tx, (1 - al) * v0.co.y + al * ty, zz)))
        p_rings.append(row)
    for k in range(n_pr):
        v0, v1 = 0.52 + 0.44 * (k / n_pr), 0.52 + 0.44 * ((k + 1) / n_pr)
        for m in range(n_w):
            mn = (m + 1) % n_w; u0, u1 = 0.04 + 0.42 * (m / n_w), 0.04 + 0.42 * ((m + 1) / n_w)
            bm_s.faces.new((p_rings[k][m], p_rings[k][mn], p_rings[k + 1][mn], p_rings[k + 1][m])); f_uvs.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    return _solidify_uv(bm_s, f_uvs, nome, [0.28, 0.34, 0.44, 1.0], wall)

def _make_v_hem_peitoral(nome="PeitoralV"):
    bm_s, f_uvs = bmesh.new(), []; n_seg, n_z, n_strap, j_arm, grid = 24, 6, 6, 3, {}
    z_lvls, rx_lvls, ry_lvls, cy_lvls = (1.03, 1.11, 1.19, 1.26, 1.32, 1.35, 1.368), (0.155, 0.148, 0.150, 0.152, 0.148, 0.148, 0.148), (0.108, 0.105, 0.108, 0.112, 0.108, 0.104, 0.100), (-0.015, -0.008, -0.002, -0.010, -0.016, -0.019, -0.020)
    x_top = {1: 0.148, 2: 0.127, 3: 0.106, 4: 0.086, 5: 0.044, 6: 0.0}
    for j, z in enumerate(z_lvls):
        for i in range(n_seg):
            if j > j_arm and i in (0, 12): continue
            ang = 2.0 * math.pi * i / n_seg; ca, sa = math.cos(ang), math.sin(ang)
            z_hem = 1.03 - (0.05 * (sa ** 1.5) if sa >= 0.0 else 0.11 * ((-sa) ** 1.5))
            zz = z_hem if j == 0 else (z_hem + (z - z_hem) * (j / 3.0) if j in (1, 2) else z)
            x, y = rx_lvls[j] * math.copysign(abs(ca) ** 0.52, ca), cy_lvls[j] + ry_lvls[j] * math.copysign(abs(sa) ** 0.52, sa)
            if j > j_arm:
                f, idx_sym = (j - j_arm) / (n_z - j_arm), (i if i <= 6 else (12 - i if i <= 11 else (24 - i if i >= 18 else i - 12)))
                xt, yt, zt = (1.0 if (i <= 6 or i >= 18) else -1.0) * x_top[idx_sym], ((0.076 + 0.018 * (1.0 - idx_sym / 6.0)) if (1 <= i <= 11) else (-0.114 - 0.010 * (1.0 - idx_sym / 6.0))), (1.365 if idx_sym <= 4 else (1.335 if idx_sym == 5 else 1.325))
                x, y, zz = (1 - f) * x + f * xt, (1 - f) * y + f * yt, (1 - f) * zz + f * zt
            grid[(i, j)] = bm_s.verts.new((x, y, zz))
    for j in range(n_z):
        v0, v1 = 0.08 + 0.72 * (j / n_z), 0.08 + 0.72 * ((j + 1) / n_z)
        for i in range(n_seg):
            inxt = (i + 1) % n_seg
            if all((k, l) in grid for k in (i, inxt) for l in (j, j + 1)):
                u0, u1 = 0.04 + 0.42 * (i / n_seg), 0.04 + 0.42 * ((i + 1) / n_seg)
                bm_s.faces.new((grid[(i, j)], grid[(inxt, j)], grid[(inxt, j + 1)], grid[(i, j + 1)])); f_uvs.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    for s_idx, (f_cols, b_cols) in enumerate((((1, 2, 3, 4), (23, 22, 21, 20)), ((8, 9, 10, 11), (16, 15, 14, 13)))):
        rings = [[grid[(i, n_z)] for i in f_cols]] + [[bm_s.verts.new((0.5 * (grid[(fi, n_z)].co.x + grid[(bi, n_z)].co.x), 0.5 * (grid[(fi, n_z)].co.y + grid[(bi, n_z)].co.y) + math.copysign(abs(math.cos(math.pi * k / n_strap)) ** 0.55, math.cos(math.pi * k / n_strap)) * 0.5 * (grid[(fi, n_z)].co.y - grid[(bi, n_z)].co.y), 0.5 * (grid[(fi, n_z)].co.z + grid[(bi, n_z)].co.z) + 0.095 * (math.sin(math.pi * k / n_strap) ** 0.40))) for fi, bi in zip(f_cols, b_cols)] for k in range(1, n_strap)] + [[grid[(i, n_z)] for i in b_cols]]
        for k in range(n_strap):
            v0, v1 = 0.82 + 0.14 * (k / n_strap), 0.82 + 0.14 * ((k + 1) / n_strap)
            for c in range(3):
                u0, u1 = 0.04 + s_idx * 0.22 + 0.20 * (c / 3.0), 0.04 + s_idx * 0.22 + 0.20 * ((c + 1) / 3.0)
                bm_s.faces.new((rings[k][c], rings[k][c + 1], rings[k + 1][c + 1], rings[k + 1][c])); f_uvs.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    bm_s.normal_update()
    if max(bm_s.faces, key=lambda f: f.calc_center_median().y).normal.y < 0: bmesh.ops.reverse_faces(bm_s, faces=list(bm_s.faces))
    return _solidify_uv(bm_s, f_uvs, nome, [0.42, 0.45, 0.52, 1.0], 0.010)

def _uv_density_and_areas(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data); bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts); bmesh.ops.triangulate(bm, faces=list(bm.faces)); bm.normal_update()
    uv_lay = bm.loops.layers.uv.active; ratios, collapsed, min_area3d, normals = [], 0, 1e9, []
    try:
        for f in bm.faces:
            a3 = float(f.calc_area()); min_area3d = min(min_area3d, a3); normals.append(tuple(f.normal))
            pts = [lp[uv_lay].uv for lp in f.loops]
            auv = 0.5 * abs((pts[1].x - pts[0].x) * (pts[2].y - pts[0].y) - (pts[2].x - pts[0].x) * (pts[1].y - pts[0].y))
            if auv <= 1e-10 and a3 > 1e-10: collapsed += 1
            if a3 > 1e-6 and auv > 1e-10: ratios.append(auv / a3)
        return {"uv_ratio_max_min": (max(ratios) / min(ratios)) if len(ratios) >= 2 else 9e9, "uv_collapsed": collapsed, "min_area3d": min_area3d, "normals": normals}
    finally: bm.free()

def _to_world_bm(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data); bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts); bmesh.ops.triangulate(bm, faces=list(bm.faces)); bm.normal_update(); return bm

def _audit_calcas(peca, corpo, rig, *, peit_bm=None):
    bm_c, bm_p = _to_world_bm(corpo), _to_world_bm(peca); bvh_c, bvh_p = BVHTree.FromBMesh(bm_c), BVHTree.FromBMesh(bm_p)
    try:
        sds = [float((v.co - loc).dot(norm)) for v in bm_p.verts for loc, norm, _f, _d in (bvh_c.find_nearest(v.co),) if loc is not None]
        pts = [v.co for v in bm_p.verts]; mr, bones = rig.matrix_world, rig.data.bones
        hip_z, hip_tail_z = float((mr @ bones["Hips"].head_local).z), float((mr @ bones["Hips"].tail_local).z)
        cx = 0.5 * (float((mr @ bones["UpperLeg.L"].head_local).x) + float((mr @ bones["UpperLeg.R"].head_local).x))
        zc = hip_z - 0.05; leg_err = {}
        for side in ("L", "R"):
            bx = 0.25 * sum(float((mr @ bones[b].head_local).x + (mr @ bones[b].tail_local).x) for b in (f"UpperLeg.{side}", f"LowerLeg.{side}"))
            xs = [p.x for p in pts if p.z < zc and (p.x - cx) * (1.0 if bx > cx else -1.0) > 0.0]
            leg_err[side] = abs((sum(xs) / len(xs)) - bx) if xs else 9.9
        rim_pts = [p for p in pts if p.z >= hip_z - 0.02]
        max_z_sides = max((p.z for p in rim_pts if abs(p.x) > 0.10), default=0.0)
        max_z_front = max((p.z for p in rim_pts if abs(p.x) < 0.06 and p.y > 0.04), default=0.0)
        max_z_back = max((p.z for p in rim_pts if abs(p.x) < 0.06 and p.y < -0.04), default=0.0)
        res = {"body_tri_overlaps": len(bvh_p.overlap(bvh_c)), "body_pen_verts": sum(1 for s in sds if s < 0.0), "body_min_sd": float(min(sds)),
               "non_manifold": sum(1 for e in bm_p.edges if len(e.link_faces) != 2), "z_max": float(max(p.z for p in pts)), "hips_tail_z": hip_tail_z,
               "leg_err": leg_err, "max_z_sides": float(max_z_sides), "max_z_front": float(max_z_front), "max_z_back": float(max_z_back), **_uv_density_and_areas(peca)}
        if peit_bm is not None:
            bvh_s = BVHTree.FromBMesh(peit_bm); p_s = [v.co for v in peit_bm.verts]
            res.update({"peit_tri_overlaps": len(bvh_p.overlap(bvh_s)), "peit_body_overlaps": len(bvh_s.overlap(bvh_c)),
                        "peit_hem_side": float(min(p.z for p in p_s if abs(p.x) > 0.14 and abs(p.y + 0.015) < 0.03)),
                        "peit_hem_front": float(min(p.z for p in p_s if abs(p.x) < 0.06 and p.y > 0.04)), "peit_hem_back": float(min(p.z for p in p_s if abs(p.x) < 0.06 and p.y < -0.04))})
        res.pop("normals", None); return res
    finally: bm_p.free(); bm_c.free()

def _export_glb(objs, path):
    bpy.ops.object.select_all(action="DESELECT"); [o.select_set(True) for o in objs]; bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True)
out = {}
try:
    out["corpo"] = _build_body_and_save(CFG["blend_path"])
    for tag, folga in (("t1_003", 0.003), ("t1_009", 0.009)):
        bpy.ops.wm.open_mainfile(filepath=CFG["blend_path"]); corpo, rig = bpy.data.objects["CorpoHumano"], bpy.data.objects["Rig"]
        cal = _make_hollow_calcas("Calcas_" + tag); bpy.context.view_layer.update()
        res = smart_fit_armadura.posicionar_calcas_anatomico(cal, corpo, rig_obj=rig, folga_m=folga); _export_glb([cal], CFG[tag + "_glb"])
        out[tag] = {"res": res, "aud": _audit_calcas(cal, corpo, rig), "glb": CFG[tag + "_glb"]}
    bpy.ops.wm.open_mainfile(filepath=CFG["blend_path"]); corpo = bpy.data.objects["CorpoHumano"]
    cal2 = _make_hollow_calcas("Calcas_pre", z_bot=0.10, z_crotch=0.78, z_top=1.02, y_off=-0.01, x_leg=0.115, r_leg=0.036, rx_w=0.100, ry_w=0.055)
    bpy.context.view_layer.update(); pre_uv = _uv_density_and_areas(cal2); pre_xs = [Vector(v.co) for v in cal2.data.vertices]
    bm_pre = _to_world_bm(cal2); pre_crotch = [i for i, f in enumerate(bm_pre.faces) if f.calc_center_median().z >= 0.73 and abs(f.calc_center_median().x) < 0.05]; bm_pre.free()
    smart_fit_armadura._pre_ajuste_afim_xy(cal2, corpo, 0.004, bipartido_z=0.78)
    post_uv = _uv_density_and_areas(cal2); bm_post = _to_world_bm(cal2)
    vol = sum(f.verts[0].co.dot(f.verts[1].co.cross(f.verts[2].co)) / 6.0 for f in bm_post.faces); bm_post.free()
    min_dot = min(Vector(pre_uv["normals"][i]).dot(Vector(post_uv["normals"][i])) for i in pre_crotch)
    max_disp = max((v.co.xy - p0.xy).length for v, p0 in zip(cal2.data.vertices, pre_xs))
    out["t2"] = {"min_crotch_dot": float(min_dot), "crotch_count": len(pre_crotch), "max_xy_disp": float(max_disp), "signed_vol": float(vol), **{k: post_uv[k] for k in ("uv_ratio_max_min", "uv_collapsed", "min_area3d")}}
    bpy.ops.wm.open_mainfile(filepath=CFG["blend_path"]); corpo, rig = bpy.data.objects["CorpoHumano"], bpy.data.objects["Rig"]
    peit = _make_v_hem_peitoral("PeitoralV"); bm_d = bmesh.new(); bmesh.ops.create_icosphere(bm_d, subdivisions=2, radius=0.08)
    for v in bm_d.verts: v.co += Vector((0.0, 0.0, 0.95))
    me_d = bpy.data.meshes.new("Icosphere"); bm_d.to_mesh(me_d); bm_d.free(); decoy = bpy.data.objects.new("Icosphere", me_d); bpy.context.collection.objects.link(decoy)
    peit.parent = rig; bpy.context.view_layer.update(); _export_glb([rig, peit, decoy], CFG["peit_glb"]); peit_bm_ref = _to_world_bm(peit)
    for tag, mode in (("t3_glb", "glb"), ("t3_obj", "obj"), ("t3_job", "job")):
        bpy.ops.wm.open_mainfile(filepath=CFG["blend_path"]); corpo, rig = bpy.data.objects["CorpoHumano"], bpy.data.objects["Rig"]
        cal3 = _make_hollow_calcas("Calcas_" + tag); sob_o = _make_v_hem_peitoral("PeitoralObj") if mode == "obj" else None
        bpy.context.view_layer.update(); snap0 = (len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.armatures), sorted(o.name for o in bpy.data.objects))
        if mode == "glb": res = smart_fit_armadura.posicionar_calcas_anatomico(cal3, corpo, rig_obj=rig, folga_m=0.003, sob_glbs=[CFG["peit_glb"]], folga_sob_m=0.0025)
        elif mode == "obj": res = smart_fit_armadura.posicionar_calcas_anatomico(cal3, corpo, rig_obj=rig, folga_m=0.003, sob_objs=[sob_o], folga_sob_m=0.0025)
        else:
            res_job = smart_fit.aplicar_smart_fit_job(cal3, {"parte": "calcas", "smart_fit": {"ativo": True, "parte": "calcas", "folga_m": 0.003, "sob_glbs": [CFG["peit_glb"]], "folga_sob_m": 0.0025}}, corpo_obj=corpo, rig_obj=rig)
            res = res_job["posicionar_calcas"]
        snap1 = (len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.armatures), sorted(o.name for o in bpy.data.objects))
        out[tag] = {"res": res, "aud": _audit_calcas(cal3, corpo, rig, peit_bm=peit_bm_ref), "no_leak": snap0 == snap1, "names": snap1[3], "res_job": res_job if mode == "job" else None}
    peit_bm_ref.free()
except Exception: out["erro"] = traceback.format_exc()
Path(CFG["out_json"]).write_text(json.dumps(out), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _v0922_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    work = tmp_path_factory.mktemp("v0922_calcas_sob")
    cfg_p, script_p, out_p = work / "cfg.json", work / "run_v0922.py", work / "out.json"
    cfg = {"raiz_dir": str(_RAIZ), "blend_path": str(work / "base.blend"), "peit_glb": str(work / "peit.glb"), "t1_003_glb": str(work / "t1_003.glb"), "t1_009_glb": str(work / "t1_009.glb"), "out_json": str(out_p)}
    cfg_p.write_text(json.dumps(cfg), encoding="utf-8")
    script_p.write_text(_V0922_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)], cwd=str(_RAIZ), capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    data = json.loads(out_p.read_text(encoding="utf-8"))
    assert "erro" not in data, data.get("erro")
    return data


@pytest.mark.blender
@pytest.mark.parametrize(("tag", "folga"), [("t1_003", 0.003), ("t1_009", 0.009)])
def test_v0922_1_standalone_calcas_fit_and_uv(_v0922_bundle: dict[str, Any], tag: str, folga: float) -> None:
    m = _v0922_bundle[tag]
    res, aud = m["res"], m["aud"]
    assert res["aplicado"] is True and res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0 and res["nao_manifold"] == 0, res
    assert res["signed_dist_min_m"] >= folga - 0.0005 and aud["body_min_sd"] >= folga - 0.0005, (res, aud)
    assert aud["body_tri_overlaps"] == 0 and aud["body_pen_verts"] == 0 and aud["non_manifold"] == 0, aud
    assert aud["z_max"] > aud["hips_tail_z"], aud
    assert aud["leg_err"]["L"] <= 0.045 and aud["leg_err"]["R"] <= 0.045, aud
    assert aud["uv_collapsed"] == 0 and aud["uv_ratio_max_min"] < 1000.0, aud
    sf = qc_geom.avaliar_smart_fit_colisao({"smart_fit": {"posicionar_calcas": res}})
    assert sf["aplicavel"] is True and sf["aprovado"] is True, sf
    g, b = qc.ler_glb_bin(Path(m["glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["island_count"] == 1 and topo["nao_manifold"] == 0 and topo["invertidas"] == 0, topo
    uv = qc_uv._uv_status(g, b, forcar_area=True)
    assert uv["total_uv"] > 0 and uv["uv_colapsada"] == 0 and uv["densidade_extrema"] == 0 and uv["fora_intervalo"] == 0, uv


@pytest.mark.blender
def test_v0922_2_pre_ajuste_afim_xy_midline_continuity(_v0922_bundle: dict[str, Any]) -> None:
    m = _v0922_bundle["t2"]
    assert m["crotch_count"] >= 4 and m["max_xy_disp"] > 0.005, m
    assert m["min_area3d"] > 1e-6 and m["signed_vol"] > 1e-6, m
    assert m["min_crotch_dot"] > 0.2, m
    assert m["uv_collapsed"] == 0 and m["uv_ratio_max_min"] < 100.0, m


@pytest.mark.blender
@pytest.mark.parametrize("tag", ["t3_glb", "t3_obj", "t3_job"])
def test_v0922_3_layered_peitoral_sob_contour_and_cleanup(_v0922_bundle: dict[str, Any], tag: str) -> None:
    m = _v0922_bundle[tag]
    res, aud = m["res"], m["aud"]
    if tag == "t3_job":
        assert m["res_job"]["aplicado"] is True and "posicionar_calcas" in m["res_job"]["operacoes"], m["res_job"]
    assert m["no_leak"] is True and "Icosphere" not in m["names"], m
    assert aud["peit_body_overlaps"] == 0 and res["colisoes_sob_tri"] == 0 and aud["peit_tri_overlaps"] == 0, (res, aud)
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0 and res["signed_dist_min_m"] >= 0.0025, res
    assert aud["body_tri_overlaps"] == 0 and aud["body_pen_verts"] == 0 and aud["body_min_sd"] >= 0.0025, aud
    assert aud["max_z_sides"] > aud["max_z_back"] + 0.03 and aud["max_z_sides"] > aud["max_z_front"] + 0.02, aud
    assert 0.0 <= aud["peit_hem_side"] - aud["max_z_sides"] <= 0.03 and 0.0 <= aud["peit_hem_back"] - aud["max_z_back"] <= 0.03, aud
    assert res["distancia_min_sob_m"] <= 0.025, res
    assert aud["uv_collapsed"] == 0 and aud["uv_ratio_max_min"] < 1000.0, aud
