"""Independent black-box behavioral tests for v0.9.19 anatomical pauldron fit."""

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


_V0919_BLENDER_SCRIPT = r'''
import json, math, statistics, sys, traceback
from collections import deque
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CFG = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, CFG["blender_dir"])
import autorig, postprocess, postprocess_repair, smart_fit_contato


def _build_apose_female_glb(glb_path):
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

    for c, sz in (
        ((0.0, -0.020, 0.88), (0.270, 0.160, 0.160)), ((0.0, -0.005, 0.96), (0.220, 0.145, 0.110)),
        ((0.0, 0.006, 1.06), (0.185, 0.135, 0.160)), ((0.0, 0.002, 1.15), (0.225, 0.150, 0.120)),
        ((0.0, 0.000, 1.24), (0.255, 0.165, 0.150)), ((0.0, -0.022, 1.375), (0.265, 0.145, 0.105)),
        ((0.0, -0.015, 1.495), (0.075, 0.075, 0.130)), ((0.0, -0.005, 1.635), (0.168, 0.188, 0.210)),
    ):
        _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.095, v.co.y * 0.108 - 0.005, v.co.z * 0.115 + 1.645))
    aa = math.radians(38.0)
    for s in (1.0, -1.0):
        _seg((s * 0.095, -0.020, 0.86), (s * 0.130, -0.008, 0.44), 0.095, 0.095)
        _seg((s * 0.130, -0.008, 0.46), (s * 0.150, 0.000, 0.055), 0.080, 0.080)
        _box((s * 0.150, 0.055, 0.045), (0.086, 0.205, 0.090))
        _seg((s * 0.055, -0.018, 1.425), (s * 0.175, -0.022, 1.392), 0.068, 0.082)
        for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)["verts"]:
            v.co = Vector((v.co.x * 0.052 + s * 0.182, v.co.y * 0.062 - 0.022, v.co.z * 0.068 + 1.368))
        sh = Vector((s * 0.180, -0.022, 1.375))
        d_arm = Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        el, wr, tip = sh + d_arm * 0.27, sh + d_arm * 0.52, sh + d_arm * 0.67
        _seg(sh, el, 0.074, 0.074)
        _seg(el, wr, 0.062, 0.062)
        _seg(wr, tip, 0.052, 0.036)

    me = bpy.data.meshes.new("CorpoFemaleMesh")
    bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoFemaleAPose", me)
    bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo
    corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", 0.020
    bpy.ops.object.modifier_apply(modifier=mod.name)
    postprocess_repair.reparar_malha(corpo)

    min_z = min(v.co.z for v in corpo.data.vertices)
    for v in corpo.data.vertices:
        v.co.z -= min_z
    for p in corpo.data.polygons:
        p.use_smooth = True
    corpo.data.update()

    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")

    c_pts = [corpo.matrix_world @ v.co for v in corpo.data.vertices]
    cx = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts))
    cy = 0.5 * (min(p.y for p in c_pts) + max(p.y for p in c_pts))
    mr, bones = rig.matrix_world, rig.data.bones
    sh_z = 0.5 * (float((mr @ bones["Shoulder.L"].head_local).z) + float((mr @ bones["Shoulder.R"].head_local).z))
    sh_half = max(abs(float((mr @ bones["Shoulder.L"].tail_local).x) - cx), abs(float((mr @ bones["Shoulder.R"].tail_local).x) - cx))
    ua_vec = (mr @ bones["UpperArm.L"].tail_local) - (mr @ bones["UpperArm.L"].head_local)
    ua_deg = math.degrees(math.acos(max(-1.0, min(1.0, float((-ua_vec.normalized()).z)))))
    sh_pts = [p for p in c_pts if (sh_z - 0.05) <= p.z <= (sh_z + 0.06)]
    delt_l = [p.y for p in c_pts if (sh_z - 0.07) <= p.z <= (sh_z + 0.05) and (p.x - cx) >= 0.65 * sh_half]
    delt_r = [p.y for p in c_pts if (sh_z - 0.07) <= p.z <= (sh_z + 0.05) and (cx - p.x) >= 0.65 * sh_half]
    return {
        "ossos": [b.name for b in bones],
        "height_m": float(max(p.z for p in c_pts) - min(p.z for p in c_pts)),
        "upper_arm_deg": float(ua_deg),
        "cx": float(cx), "cy": float(cy), "sh_z": float(sh_z), "sh_half": float(sh_half),
        "neck_head_z": float((mr @ bones["Neck"].head_local).z),
        "mid_biceps_z": 0.5 * float((mr @ bones["Shoulder.L"].tail_local).z + (mr @ bones["UpperArm.L"].tail_local).z),
        "body_sh_outer_x": float(max(abs(p.x - cx) for p in sh_pts)),
        "body_deltoid_y_span_l": float(max(delt_l) - min(delt_l)),
        "body_deltoid_y_span_r": float(max(delt_r) - min(delt_r)),
    }


def _make_pauldrons(nome, *, sides=(-1.0, 1.0), thick=0.006, scale_xyz=(1.0, 1.0, 1.0), offset_xyz=(0.0, 0.0, 0.0), ripple_amp=0.0, bridge=False):
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    face_uvs, ports = [], {}
    nt, nu, tilt = 10, 12, math.radians(29.0)

    def _add_face(vseq, uvs):
        face_uvs.append((bm.faces.new(vseq), uvs))

    for s in sides:
        e_down = Vector((s * math.sin(tilt), 0.0, -math.cos(tilt)))
        e_rad = Vector((s * math.cos(tilt), 0.0, math.sin(tilt)))
        origin = Vector((s * 0.185, -0.022, 1.365))
        p_in = []
        for it in range(nt + 1):
            t = it / float(nt)
            r_base = 0.048 + 0.030 * math.sin(0.65 * math.pi * t) + 0.004 * (math.sin(3.0 * math.pi * t) ** 2)
            row = []
            for iu in range(nu + 1):
                ang = (-0.56 + 1.12 * (iu / float(nu))) * math.pi
                ax = -0.072 + 0.172 * t + 0.010 * math.cos(3.0 * ang) * (t ** 2)
                row.append(origin + ax * e_down + r_base * (math.cos(ang) * e_rad + Vector((0.0, math.sin(ang), 0.0))))
            p_in.append(row)

        vi, vo = [], []
        for it in range(nt + 1):
            t = it / float(nt)
            ri, ro = [], []
            for iu in range(nu + 1):
                u = iu / float(nu)
                p0 = p_in[it][iu]
                dt = p_in[min(nt, it + 1)][iu] - p_in[max(0, it - 1)][iu]
                du = p_in[it][min(nu, iu + 1)] - p_in[it][max(0, iu - 1)]
                n_out = (s * dt.cross(du)).normalized()
                disp = 0.65 * ripple_amp * (math.sin(math.pi * (t - 0.2) / 0.6) * math.sin(math.pi * (u - 0.2) / 0.6)) ** 2 if (ripple_amp > 0.0 and 0.2 <= t <= 0.8 and 0.2 <= u <= 0.8) else 0.0
                ri.append(bm.verts.new(p0 + disp * n_out))
                ro.append(bm.verts.new(p0 + (thick - disp) * n_out))
            vi.append(ri); vo.append(ro)

        u0_base, du_uv, dv_uv, rim_w = (0.06 if s < 0 else 0.54), 0.40 / float(nu), 0.36 / float(nt), 0.014
        uv_o = lambda it_i, iu_i: (u0_base + iu_i * du_uv, 0.07 + it_i * dv_uv)
        uv_i = lambda it_i, iu_i: (u0_base + iu_i * du_uv, 0.57 + it_i * dv_uv)

        for it in range(nt):
            for iu in range(nu):
                if s > 0:
                    _add_face((vo[it][iu], vo[it + 1][iu], vo[it + 1][iu + 1], vo[it][iu + 1]), [uv_o(it, iu), uv_o(it + 1, iu), uv_o(it + 1, iu + 1), uv_o(it, iu + 1)])
                    _add_face((vi[it][iu], vi[it][iu + 1], vi[it + 1][iu + 1], vi[it + 1][iu]), [uv_i(it, iu), uv_i(it, iu + 1), uv_i(it + 1, iu + 1), uv_i(it + 1, iu)])
                else:
                    _add_face((vo[it][iu], vo[it][iu + 1], vo[it + 1][iu + 1], vo[it + 1][iu]), [uv_o(it, iu), uv_o(it, iu + 1), uv_o(it + 1, iu + 1), uv_o(it + 1, iu)])
                    _add_face((vi[it][iu], vi[it + 1][iu], vi[it + 1][iu + 1], vi[it][iu + 1]), [uv_i(it, iu), uv_i(it + 1, iu), uv_i(it + 1, iu + 1), uv_i(it, iu + 1)])

        for iu in range(nu):
            p0, p1 = uv_o(0, iu), uv_o(0, iu + 1)
            if not (bridge and iu in (5, 6)):
                vs = (vi[0][iu], vo[0][iu], vo[0][iu + 1], vi[0][iu + 1]) if s > 0 else (vi[0][iu], vi[0][iu + 1], vo[0][iu + 1], vo[0][iu])
                _add_face(vs, [(p0[0], p0[1] - rim_w), p0, p1, (p1[0], p1[1] - rim_w)] if s > 0 else [(p0[0], p0[1] - rim_w), (p1[0], p1[1] - rim_w), p1, p0])
            p0, p1 = uv_o(nt, iu), uv_o(nt, iu + 1)
            vs2 = (vo[nt][iu], vi[nt][iu], vi[nt][iu + 1], vo[nt][iu + 1]) if s > 0 else (vo[nt][iu], vo[nt][iu + 1], vi[nt][iu + 1], vi[nt][iu])
            _add_face(vs2, [p0, (p0[0], p0[1] + rim_w), (p1[0], p1[1] + rim_w), p1] if s > 0 else [p0, p1, (p1[0], p1[1] + rim_w), (p0[0], p0[1] + rim_w)])

        for it in range(nt):
            p0, p1 = uv_o(it, 0), uv_o(it + 1, 0)
            vsl = (vo[it][0], vi[it][0], vi[it + 1][0], vo[it + 1][0]) if s > 0 else (vi[it][0], vo[it][0], vo[it + 1][0], vi[it + 1][0])
            _add_face(vsl, [p0, (p0[0] - rim_w, p0[1]), (p1[0] - rim_w, p1[1]), p1] if s > 0 else [(p0[0] - rim_w, p0[1]), p0, p1, (p1[0] - rim_w, p1[1])])
            p0, p1 = uv_o(it, nu), uv_o(it + 1, nu)
            vsr = (vi[it][nu], vo[it][nu], vo[it + 1][nu], vi[it + 1][nu]) if s > 0 else (vo[it][nu], vi[it][nu], vi[it + 1][nu], vo[it + 1][nu])
            _add_face(vsr, [(p0[0] + rim_w, p0[1]), p0, p1, (p1[0] + rim_w, p1[1])] if s > 0 else [p0, (p0[0] + rim_w, p0[1]), (p1[0] + rim_w, p1[1]), p1])

        if bridge:
            ports[s] = [vi[0][5], vi[0][6], vi[0][7], vo[0][7], vo[0][6], vo[0][5]]

    if bridge:
        pl, pr = ports[1.0], ports[-1.0]
        rings = [pl] + [
            [bm.verts.new(((1.0 - f) * a.co.x + f * b.co.x, (1.0 - f) * a.co.y + f * b.co.y, (1.0 - f) * a.co.z + f * b.co.z)) for a, b in zip(pl, pr)]
            for f in (0.25, 0.50, 0.75)
        ] + [pr]
        for ri in range(len(rings) - 1):
            a, b = rings[ri], rings[ri + 1]
            ua, ub = 0.465 + 0.07 * (ri / 4.0), 0.465 + 0.07 * ((ri + 1) / 4.0)
            for k in range(6):
                k2 = (k + 1) % 6
                _add_face((a[k], b[k], b[k2], a[k2]), [(ua, 0.07 + 0.36 * (k / 6.0)), (ub, 0.07 + 0.36 * (k / 6.0)), (ub, 0.07 + 0.36 * ((k + 1) / 6.0)), (ua, 0.07 + 0.36 * ((k + 1) / 6.0))])

    for face, uvs in face_uvs:
        for loop, uv in zip(face.loops, uvs):
            loop[uv_layer].uv = uv
    if ripple_amp == 0.0:
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    obj.scale, obj.location = scale_xyz, offset_xyz
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True); bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=64, height=64); img.pixels[:] = [0.46, 0.51, 0.58, 1.0] * (64 * 64)
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    me.materials.append(mat)
    return obj


def _audit_world(peca, corpo, body_cx):
    bm_c = bmesh.new(); bm_c.from_mesh(corpo.data)
    bmesh.ops.transform(bm_c, matrix=corpo.matrix_world, verts=bm_c.verts)
    bmesh.ops.triangulate(bm_c, faces=list(bm_c.faces)); bm_c.normal_update()
    bvh_c = BVHTree.FromBMesh(bm_c)

    bm_p = bmesh.new(); bm_p.from_mesh(peca.data)
    bmesh.ops.transform(bm_p, matrix=peca.matrix_world, verts=bm_p.verts)
    bmesh.ops.triangulate(bm_p, faces=list(bm_p.faces))
    bvh_p = BVHTree.FromBMesh(bm_p)

    try:
        tri_overlaps = len(bvh_p.overlap(bvh_c))
        pts = [v.co.copy() for v in bm_p.verts]
        sds = [float((pw - loc).dot(norm)) for pw in pts for loc, norm, _f, _d in [bvh_c.find_nearest(pw)] if loc is not None and norm is not None]
        seen, islands = set(), []
        bm_p.verts.ensure_lookup_table()
        for v in bm_p.verts:
            if v.index in seen:
                continue
            comp, q = set(), deque([v]); seen.add(v.index)
            while q:
                cur = q.popleft(); comp.add(cur.index)
                for e in cur.link_edges:
                    nb = e.other_vert(cur)
                    if nb.index not in seen:
                        seen.add(nb.index); q.append(nb)
            islands.append(comp)

        island_stats = []
        for comp in islands:
            bm_i = bmesh.new()
            vmap = {idx: bm_i.verts.new(bm_p.verts[idx].co) for idx in comp}
            for f in bm_p.faces:
                if f.verts[0].index in comp:
                    bm_i.faces.new([vmap[fv.index] for fv in f.verts])
            bm_i.faces.ensure_lookup_table()
            bvh_i = BVHTree.FromBMesh(bm_i)
            self_ov = sum(1 for i, j in bvh_i.overlap(bvh_i) if i < j and not (set(bm_i.faces[i].verts) & set(bm_i.faces[j].verts)))
            ips = [v.co for v in bm_i.verts]
            ctr = sum(ips, Vector((0.0, 0.0, 0.0))) / max(len(ips), 1)
            vol = sum((f.verts[0].co - ctr).dot((f.verts[1].co - ctr).cross(f.verts[2].co - ctr)) / 6.0 for f in bm_i.faces)
            z_lo, z_hi = min(p.z for p in ips), max(p.z for p in ips)
            up_pts = [p for p in ips if p.z >= z_lo + 0.65 * (z_hi - z_lo)]
            band_c = [abs(v.co.x - body_cx) for v in bm_c.verts if (z_lo - 0.01) <= v.co.z <= (z_hi + 0.01)]
            island_stats.append({
                "cx": float(ctr.x), "side": "L" if ctr.x > body_cx else "R",
                "x_min": float(min(p.x for p in ips)), "x_max": float(max(p.x for p in ips)),
                "z_min": float(z_lo), "z_max": float(z_hi),
                "y_span": float(max(p.y for p in ips) - min(p.y for p in ips)),
                "upper_medial_abs_x": float(min(abs(p.x - body_cx) for p in up_pts)),
                "upper_outer_abs_x": float(max(abs(p.x - body_cx) for p in up_pts)),
                "lateral_abs_x": float(max(abs(p.x - body_cx) for p in ips)),
                "body_band_outer_x": float(max(band_c)) if band_c else 0.0,
                "signed_volume": float(vol), "self_overlaps": int(self_ov),
            })
            bm_i.free()
        island_stats.sort(key=lambda d: d["cx"])
        return {
            "tri_overlaps": int(tri_overlaps), "pen_verts_lt_0": sum(1 for s in sds if s < 0.0),
            "min_sd": float(min(sds)), "median_sd": float(statistics.median(sds)),
            "z_min": float(min(p.z for p in pts)), "z_max": float(max(p.z for p in pts)),
            "span_x": float(max(p.x for p in pts) - min(p.x for p in pts)),
            "verts_abs_x_lt_004": sum(1 for p in pts if abs(p.x - body_cx) < 0.04),
            "island_count": len(island_stats), "islands": island_stats,
            "self_overlaps_total": sum(d["self_overlaps"] for d in island_stats),
        }
    finally:
        bm_p.free(); bm_c.free()


def _run_case(tag, corpo_glb, body_cx, folga_m, out_glb=None, in_glb=None, **make_kw):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_pauldrons("Omb_" + tag, **make_kw)
    if in_glb:
        postprocess.exportar(in_glb, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(corpo_glb)
    bpy.context.view_layer.update()
    pre = _audit_world(peca, corpo_obj, body_cx)
    res = smart_fit_contato.posicionar_ombreiras_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=folga_m)
    post_aud = _audit_world(peca, corpo_obj, body_cx)
    if out_glb:
        postprocess.exportar(out_glb, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    return {"res": res, "pre": pre, "post": post_aud, "in_glb": in_glb, "out_glb": out_glb}


out = {}
try:
    corpo = _build_apose_female_glb(CFG["corpo_glb"])
    out["corpo"] = corpo
    cx = corpo["cx"]
    out["c1_concept"] = _run_case("c1", CFG["corpo_glb"], cx, 0.005, CFG["c1_out"], CFG["c1_in"])
    out["c2_over"] = _run_case("c2o", CFG["corpo_glb"], cx, 0.010, CFG["c2_over_out"], scale_xyz=(1.8, 1.8, 1.8))
    out["c2_under"] = _run_case("c2u", CFG["corpo_glb"], cx, 0.010, CFG["c2_under_out"], scale_xyz=(0.6, 0.6, 0.6))
    out["c3_ripple"] = _run_case("c3", CFG["corpo_glb"], cx, 0.005, CFG["c3_out"], thick=0.005, ripple_amp=0.0075, offset_xyz=(0.0, 0.0, -0.015), scale_xyz=(0.82, 0.90, 0.95))
    out["c4a_single"] = _run_case("c4a", CFG["corpo_glb"], cx, 0.008, CFG["c4a_out"], sides=(1.0,))
    out["c4b_bridge"] = _run_case("c4b", CFG["corpo_glb"], cx, 0.008, CFG["c4b_out"], CFG["c4b_in"], bridge=True)
except Exception:
    out["erro"] = traceback.format_exc()
Path(CFG["out_json"]).write_text(json.dumps(out), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _v0919_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    work = tmp_path_factory.mktemp("v0919_ombreiras_fit")
    cfg_p, script_p, out_p = work / "cfg.json", work / "run_v0919.py", work / "out.json"
    cfg_p.write_text(json.dumps({
        "blender_dir": str(_BLENDER_DIR),
        "corpo_glb": str(work / "corpo_apose_female.glb"),
        "c1_in": str(work / "c1_in.glb"), "c1_out": str(work / "c1_out.glb"),
        "c2_over_out": str(work / "c2_over_out.glb"), "c2_under_out": str(work / "c2_under_out.glb"),
        "c3_out": str(work / "c3_out.glb"),
        "c4a_out": str(work / "c4a_out.glb"),
        "c4b_in": str(work / "c4b_in.glb"), "c4b_out": str(work / "c4b_out.glb"),
        "out_json": str(out_p),
    }), encoding="utf-8")
    script_p.write_text(_V0919_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=240,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    data = json.loads(out_p.read_text(encoding="utf-8"))
    assert "erro" not in data, data.get("erro")
    return data


def _assert_glb_topo_and_uv(glb_path: str, *, expected_islands: int | None = 2) -> None:
    g, b = qc.ler_glb_bin(Path(glb_path))
    topo = qc_geom.topologia(g, b)
    assert topo["nao_manifold"] == 0 and topo["invertidas"] == 0, topo
    if expected_islands is not None:
        assert topo["island_count"] == expected_islands, topo
    uv = qc_uv._uv_status(g, b)
    assert uv["total_uv"] > 0 and uv["densidade_extrema"] == 0, uv
    assert uv["uv_colapsada"] == 0 and uv["fora_intervalo"] == 0, uv


def _assert_anatomical_fit(
    case_data: dict[str, Any], corpo: dict[str, Any], *, min_sd_floor: float, expected_mirrored: bool = False, lateral_margin: float = 0.065,
) -> None:
    res, post_aud = case_data["res"], case_data["post"]
    for key in ("aplicado", "espelhado", "colisoes_tri", "penetracoes_verts", "signed_dist_min_m", "distancia_min_m"):
        assert key in res, (key, res)
    assert isinstance(res["aplicado"], bool) and isinstance(res["espelhado"], bool), res
    assert isinstance(res["colisoes_tri"], int) and isinstance(res["penetracoes_verts"], int), res
    assert isinstance(res["signed_dist_min_m"], float) and isinstance(res["distancia_min_m"], float), res
    assert res["aplicado"] is True and res["espelhado"] is expected_mirrored, res
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0, res
    assert res["signed_dist_min_m"] >= min_sd_floor and res["distancia_min_m"] >= 0.0, res
    assert post_aud["tri_overlaps"] == 0 and post_aud["pen_verts_lt_0"] == 0, post_aud
    assert post_aud["min_sd"] >= min_sd_floor, post_aud
    assert post_aud["z_max"] <= corpo["neck_head_z"] + 0.105, (post_aud["z_max"], corpo["neck_head_z"])
    assert post_aud["z_min"] > corpo["mid_biceps_z"], (post_aud["z_min"], corpo["mid_biceps_z"])
    assert post_aud["island_count"] == 2, post_aud
    for isl in post_aud["islands"]:
        assert isl["upper_medial_abs_x"] >= 0.72 * corpo["sh_half"], (isl, corpo)
        assert isl["upper_medial_abs_x"] <= corpo["body_sh_outer_x"] + 0.020, (isl, corpo)
        assert isl["upper_outer_abs_x"] <= corpo["body_sh_outer_x"] + 0.065, (isl, corpo)
        assert isl["lateral_abs_x"] <= isl["body_band_outer_x"] + lateral_margin, (isl, corpo)
        deltoid_y = corpo["body_deltoid_y_span_l"] if isl["side"] == "L" else corpo["body_deltoid_y_span_r"]
        assert 0.55 * deltoid_y <= isl["y_span"] <= deltoid_y + 0.065, (isl, deltoid_y)


@pytest.mark.blender
def test_v0919_1_preangled_female_apose_concept_fit(_v0919_bundle: dict[str, Any]) -> None:
    corpo = _v0919_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and 1.70 <= corpo["height_m"] <= 1.78, corpo
    assert 37.0 <= corpo["upper_arm_deg"] <= 43.0, corpo
    m = _v0919_bundle["c1_concept"]
    _assert_glb_topo_and_uv(m["in_glb"], expected_islands=2)
    _assert_anatomical_fit(m, corpo, min_sd_floor=0.004, expected_mirrored=False, lateral_margin=0.065)
    assert m["post"]["median_sd"] <= 0.045, m["post"]
    _assert_glb_topo_and_uv(m["out_glb"], expected_islands=2)


@pytest.mark.blender
def test_v0919_2_oversized_and_undersized_convergence(_v0919_bundle: dict[str, Any]) -> None:
    corpo = _v0919_bundle["corpo"]
    assert _v0919_bundle["c2_over"]["pre"]["islands"][0]["y_span"] > 1.5 * corpo["body_deltoid_y_span_r"]
    assert _v0919_bundle["c2_under"]["pre"]["islands"][0]["y_span"] < 0.8 * corpo["body_deltoid_y_span_r"]
    for tag in ("c2_over", "c2_under"):
        m = _v0919_bundle[tag]
        _assert_anatomical_fit(m, corpo, min_sd_floor=0.009, expected_mirrored=False, lateral_margin=0.085)
        band_max = max(isl["body_band_outer_x"] for isl in m["post"]["islands"])
        assert 1.45 * corpo["sh_half"] <= m["post"]["span_x"] <= 2.0 * (band_max + 0.085), (tag, m["post"])
        _assert_glb_topo_and_uv(m["out_glb"], expected_islands=2)


@pytest.mark.blender
def test_v0919_3_thin_double_shell_uncrossing_and_volume(_v0919_bundle: dict[str, Any]) -> None:
    m = _v0919_bundle["c3_ripple"]
    pre, post_aud, res = m["pre"], m["post"], m["res"]
    assert pre["self_overlaps_total"] >= 8, pre
    assert pre["tri_overlaps"] > 0 and pre["pen_verts_lt_0"] > 0, pre
    assert res["aplicado"] is True and res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0, res
    assert post_aud["tri_overlaps"] == 0 and post_aud["pen_verts_lt_0"] == 0, post_aud
    assert post_aud["island_count"] == 2, post_aud
    assert all(isl["signed_volume"] > 1e-6 for isl in post_aud["islands"]), post_aud["islands"]
    assert post_aud["self_overlaps_total"] <= max(2, int(0.25 * pre["self_overlaps_total"])), (pre, post_aud)
    _assert_glb_topo_and_uv(m["out_glb"], expected_islands=2)


@pytest.mark.blender
def test_v0919_4_single_island_mirror_and_thin_bridge_split(_v0919_bundle: dict[str, Any]) -> None:
    corpo = _v0919_bundle["corpo"]
    ma = _v0919_bundle["c4a_single"]
    assert ma["pre"]["island_count"] == 1, ma
    _assert_anatomical_fit(ma, corpo, min_sd_floor=0.007, expected_mirrored=True, lateral_margin=0.085)
    r_isl, l_isl = ma["post"]["islands"]
    assert r_isl["x_max"] < -0.04 and l_isl["x_min"] > 0.04, (r_isl, l_isl)
    assert abs(abs(l_isl["cx"]) - abs(r_isl["cx"])) <= 0.020, (r_isl, l_isl)
    assert abs(l_isl["z_min"] - r_isl["z_min"]) <= 0.020 and abs(l_isl["z_max"] - r_isl["z_max"]) <= 0.020
    _assert_glb_topo_and_uv(ma["out_glb"], expected_islands=2)

    mb = _v0919_bundle["c4b_bridge"]
    _assert_glb_topo_and_uv(mb["in_glb"], expected_islands=1)
    assert mb["pre"]["verts_abs_x_lt_004"] > 0, mb["pre"]
    _assert_anatomical_fit(mb, corpo, min_sd_floor=0.007, expected_mirrored=False, lateral_margin=0.085)
    assert mb["post"]["verts_abs_x_lt_004"] == 0, mb["post"]
    g_out, b_out = qc.ler_glb_bin(Path(mb["out_glb"]))
    pos_out, _ = qc.malha(g_out, b_out)
    assert sum(1 for p in pos_out if abs(p[0]) < 0.04) == 0
    assert min(p[0] for p in pos_out) < -0.04 and max(p[0] for p in pos_out) > 0.04
    _assert_glb_topo_and_uv(mb["out_glb"], expected_islands=2)


def test_v0919_5_qc_g1_collision_gate_ombreiras(tmp_path: Path) -> None:
    (tmp_path / "m.glb").write_bytes(_glb_bytes())
    perfil = profiles.carregar("godot4")
    item = {"id": "equip.ombreiras.01", "tipo": "prop_estatico", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 5000, "colisao": "none"}

    def _eval(sf_payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        medidas = {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0, "smart_fit": sf_payload}
        res = {"medidas": medidas, "arquivos": [{"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12}], "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "teste"}}
        sf = qc_geom.avaliar_smart_fit_colisao(medidas, res)
        rel = qc.verificar(item, perfil, tmp_path, res)
        return sf, rel, next(g for g in rel["gates"] if g["id"] == "G1")

    sf0, rel0, g1_0 = _eval({"posicionar_ombreiras": {"colisoes_tri": 0, "penetracoes_verts": 0}})
    assert sf0["aplicavel"] is True and sf0["aprovado"] is True and sf0["motivos"] == []
    assert g1_0["status"] == "ok" and rel0["aprovado"] is True

    sf1, rel1, g1_1 = _eval({"posicionar_ombreiras": {"colisoes_tri": 4, "penetracoes_verts": 0}})
    assert sf1["aplicavel"] is True and sf1["aprovado"] is False and sf1["motivos"] == ["smart_fit_colisao_corpo"]
    assert g1_1["status"] == "falhou" and g1_1["codigo"] == "FORGE-E-QC" and rel1["aprovado"] is False

    sf2, rel2, g1_2 = _eval({"posicionar_ombreiras": {"colisoes_tri": 0, "penetracoes_verts": 3}})
    assert sf2["aplicavel"] is True and sf2["aprovado"] is False and sf2["motivos"] == ["smart_fit_colisao_corpo"]
    assert g1_2["status"] == "falhou" and g1_2["codigo"] == "FORGE-E-QC" and rel2["aprovado"] is False

    sf_other, rel_other, g1_other = _eval({"aplicado": True, "posicionar_elmo": {"aplicado": True}})
    assert sf_other["aplicavel"] is False and sf_other["aprovado"] is True
    assert g1_other["status"] == "ok" and rel_other["aprovado"] is True

    sf_res = qc_geom.avaliar_smart_fit_colisao({}, {"smart_fit": {"posicionar_ombreiras": {"colisoes_tri": 1, "penetracoes_verts": 0}}})
    assert sf_res["aplicavel"] is True and sf_res["aprovado"] is False and sf_res["motivos"] == ["smart_fit_colisao_corpo"]
