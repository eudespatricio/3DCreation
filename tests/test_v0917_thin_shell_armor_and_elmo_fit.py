"""Independent behavioral Blender 5.2 contract tests for v0.9.17 thin-shell repair and slim elmo fit."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post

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


_V0917_BLENDER_SCRIPT = """
import json, math, statistics, sys, traceback
import bpy, bmesh
from mathutils import Euler, Vector
from mathutils.bvhtree import BVHTree

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_config, postprocess, postprocess_repair, smart_fit_elmo

def _new_obj(nome, bm):
    me = bpy.data.meshes.new(nome)
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()
    return obj

def _topo_stats(obj):
    nm_e, nm_v, bo = postprocess_repair._contar_topo_bm(obj, weld_dist=0.0)
    fill, comps = postprocess_repair._aabb_fill_e_comps_bm(obj)
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        v_cnt, e_cnt, f_cnt = len(bm.verts), len(bm.edges), len(bm.faces)
    finally:
        bm.free()
    chi = v_cnt - e_cnt + f_cnt
    genus = (2 * comps - chi) // 2
    return {
        "nm_edges": int(nm_e), "nm_verts": int(nm_v), "bordas_abertas": int(bo),
        "comps": int(comps), "aabb_fill": float(fill),
        "V": int(v_cnt), "E": int(e_cnt), "F": int(f_cnt), "genus": int(genus),
    }

def _extents(obj):
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    if not xs:
        return [0.0, 0.0, 0.0]
    return [max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)]

def _mediana_espessura_bvh(obj):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        bm.normal_update()
        bvh = BVHTree.FromBMesh(bm)
        espessuras = []
        for f in bm.faces:
            n = f.normal
            if n.length <= 1e-8:
                continue
            n = n.normalized()
            c = f.calc_center_median()
            loc, h_norm, _idx, dist = bvh.ray_cast(c - n * 1e-5, -n, 0.25)
            if loc is not None and h_norm is not None and h_norm.dot(n) <= -0.5:
                espessuras.append(float(dist + 1e-5))
        return {
            "count": len(espessuras),
            "median": float(statistics.median(espessuras)) if espessuras else 0.0,
        }
    finally:
        bm.free()

def _criar_elmo_casca_dupla_fina(nome):
    bm = bmesh.new()
    n_u, n_skirt, n_dome = 64, 20, 16
    n_v = n_skirt + n_dome
    t_wall = 0.0005  # 0.5mm thin double-walled shell

    def _perfil(j):
        if j <= n_skirt:
            t = j / float(n_skirt)
            r = 0.42 - 0.02 * t
            z = 0.55 * t
            ln = math.hypot(0.55, 0.02)
            return r, z, 0.55 / ln, 0.02 / ln
        alpha = 0.5 * math.pi * ((j - n_skirt) / float(n_dome))
        ca, sa = math.cos(alpha), math.sin(alpha)
        r, z = 0.40 * ca, 0.55 + 0.45 * sa
        nr, nz = 0.45 * ca, 0.40 * sa
        ln = max(1e-8, math.hypot(nr, nz))
        return r, z, nr / ln, nz / ln

    rings_out, rings_in, zs = [], [], []
    for j in range(n_v):
        r, z, nr, nz = _perfil(j)
        zs.append(z)
        ro, ri = [], []
        for i in range(n_u):
            th = 2.0 * math.pi * (i / float(n_u))
            ca, sa = math.cos(th), math.sin(th)
            px, py, pz = r * ca, r * sa, z
            nx, ny = nr * ca, nr * sa
            ro.append(bm.verts.new((px, py, pz)))
            ri.append(bm.verts.new((px - t_wall * nx, py - t_wall * ny, pz - t_wall * nz)))
        rings_out.append(ro)
        rings_in.append(ri)
    zs.append(1.0)
    apex_out = bm.verts.new((0.0, 0.0, 1.0))
    apex_in = bm.verts.new((0.0, 0.0, 1.0 - t_wall))

    def _cortado(j, i):
        th = 2.0 * math.pi * ((i + 0.5) / float(n_u))
        zm = 0.5 * (zs[j] + zs[j + 1])
        df = abs(math.atan2(math.sin(th - 0.5 * math.pi), math.cos(th - 0.5 * math.pi)))
        if df < 0.52 and zm < 0.52:
            return True
        dr = abs(math.atan2(math.sin(th), math.cos(th)))
        dl = abs(math.atan2(math.sin(th - math.pi), math.cos(th - math.pi)))
        return (dr < 0.25 or dl < 0.25) and (0.20 <= zm <= 0.44)

    uvl = bm.loops.layers.uv.new("UVMap")
    seam_verts = set()
    i_seam = int(0.75 * n_u)
    for j in range(n_v):
        seam_verts.add(rings_out[j][i_seam])
        seam_verts.add(rings_in[j][i_seam])

    for j in range(n_v - 1):
        for i in range(n_u):
            if _cortado(j, i):
                continue
            ni = (i + 1) % n_u
            fo = bm.faces.new((rings_out[j][i], rings_out[j][ni], rings_out[j + 1][ni], rings_out[j + 1][i]))
            fi = bm.faces.new((rings_in[j][i], rings_in[j + 1][i], rings_in[j + 1][ni], rings_in[j][ni]))
            for lp, (u, v) in zip(fo.loops, ((i / n_u, j / n_v), ((i + 1) / n_u, j / n_v), ((i + 1) / n_u, (j + 1) / n_v), (i / n_u, (j + 1) / n_v))):
                lp[uvl].uv = (u, v)
            for lp, (u, v) in zip(fi.loops, ((i / n_u, j / n_v), (i / n_u, (j + 1) / n_v), ((i + 1) / n_u, (j + 1) / n_v), ((i + 1) / n_u, j / n_v))):
                lp[uvl].uv = (u, v)
    for i in range(n_u):
        ni = (i + 1) % n_u
        fo = bm.faces.new((rings_out[-1][i], rings_out[-1][ni], apex_out))
        fi = bm.faces.new((rings_in[-1][ni], rings_in[-1][i], apex_in))
        for lp, uv in zip(fo.loops, ((i / n_u, (n_v - 1) / n_v), ((i + 1) / n_u, (n_v - 1) / n_v), ((i + 0.5) / n_u, 1.0))):
            lp[uvl].uv = uv
        for lp, uv in zip(fi.loops, (((i + 1) / n_u, (n_v - 1) / n_v), (i / n_u, (n_v - 1) / n_v), ((i + 0.5) / n_u, 1.0))):
            lp[uvl].uv = uv

    seam_edges = [e for e in bm.edges if e.verts[0] in seam_verts and e.verts[1] in seam_verts]
    if seam_edges:
        bmesh.ops.split_edges(bm, edges=seam_edges)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    return _new_obj(nome, bm)

def _criar_elipsoide_perfurado(nome):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0)
    for v in bm.verts:
        v.co.x *= 0.45
        v.co.y *= 0.48
        v.co.z = 0.50 + v.co.z * 0.50
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in (18, 19, 20, 21)], context="FACES")
    return _new_obj(nome, bm)

def _criar_cabeca_rig_olhos():
    bm = bmesh.new()
    def _add_part(sub, xform):
        for v in sub.verts:
            v.co = xform(v.co)
        me_t = bpy.data.meshes.new("_tmp_p")
        sub.to_mesh(me_t)
        sub.free()
        bm.from_mesh(me_t)
        bpy.data.meshes.remove(me_t)

    sub_t = bmesh.new()
    bmesh.ops.create_uvsphere(sub_t, u_segments=24, v_segments=16, radius=1.0)
    _add_part(sub_t, lambda c: Vector((c.x * 0.17, c.y * 0.11, 1.15 + c.z * 0.28)))

    sub_n = bmesh.new()
    bmesh.ops.create_uvsphere(sub_n, u_segments=20, v_segments=12, radius=1.0)
    _add_part(sub_n, lambda c: Vector((c.x * 0.052, c.y * 0.052, 1.49 + c.z * 0.10)))

    eye_z = 1.625
    sub_h = bmesh.new()
    bmesh.ops.create_uvsphere(sub_h, u_segments=48, v_segments=33, radius=1.0)
    def _head_xform(c):
        x, y, z = c.x * 0.086, c.y * 0.105, eye_z + c.z * 0.110
        if z < eye_z:
            tz = max(0.0, min(1.0, (eye_z - z) / 0.005))
            ty = max(0.0, min(1.0, (y - 0.005) / 0.010))
            scale_x = 1.0 - (0.185 * ty + 0.10 * (1.0 - ty)) * tz
            x *= scale_x
        return Vector((x, y, z))
    _add_part(sub_h, _head_xform)

    for sign in (1.0, -1.0):
        sub_e = bmesh.new()
        bmesh.ops.create_cone(sub_e, cap_ends=True, cap_tris=True, segments=12, radius1=0.013, radius2=0.003, depth=0.016)
        rot = Euler((0.0, sign * 0.5 * math.pi, 0.0), "XYZ").to_matrix()
        _add_part(sub_e, lambda c, s=sign, r=rot: (r @ c) + Vector((s * 0.088, -0.008, eye_z)))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    corpo = _new_obj("CorpoSlim", bm)

    arm = bpy.data.armatures.new("RigSlimArm")
    rig = bpy.data.objects.new("RigSlim", arm)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb, created = arm.edit_bones, {}
    for nome, pai, head, tail in (
        ("Root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.10)),
        ("Hips", "Root", (0.0, 0.0, 0.85), (0.0, 0.0, 0.95)),
        ("Spine", "Hips", (0.0, 0.0, 0.95), (0.0, 0.0, 1.15)),
        ("Chest", "Spine", (0.0, 0.0, 1.15), (0.0, 0.0, 1.38)),
        ("Neck", "Chest", (0.0, 0.0, 1.38), (0.0, 0.0, 1.48)),
        ("Head", "Neck", (0.0, 0.0, 1.48), (0.0, 0.0, 1.735)),
        ("Eye.L", "Head", (0.032, 0.085, eye_z), (0.032, 0.110, eye_z)),
        ("Eye.R", "Head", (-0.032, 0.085, eye_z), (-0.032, 0.110, eye_z)),
    ):
        b = eb.new(nome)
        b.head, b.tail = Vector(head), Vector(tail)
        if pai:
            b.parent = created[pai]
        created[nome] = b
    bpy.ops.object.mode_set(mode="OBJECT")
    corpo.parent = rig
    bpy.context.view_layer.update()
    return corpo, rig, eye_z

def _criar_elmo_aberto_bochecha_estreita(nome):
    bm = bmesh.new()
    n_u, j_brow, n_dome = 48, 8, 10
    n_v = j_brow + n_dome
    t_wall = 0.006
    open_set = set(range(8, 16))  # front opening around +Y (i=12)
    rings_in, rings_out = [], []
    for j in range(n_v):
        ri_ring, ro_ring = [], []
        if j <= j_brow:
            s = 1.0 - (j / float(j_brow))
            taper_x = 1.0 - 0.28 * (s ** 1.3)
            taper_y = 1.0 - 0.10 * s
            rx_i, ry_i = 0.118 * taper_x, 0.132 * taper_y
            rx_o, ry_o = rx_i + t_wall, ry_i + t_wall
            zi = zo = 0.115 * (1.0 - s)
        else:
            alpha = 0.5 * math.pi * ((j - j_brow) / float(n_dome))
            ca, sa = math.cos(alpha), math.sin(alpha)
            rx_i, ry_i = 0.118 * ca, 0.132 * ca
            rx_o, ry_o = (0.118 + t_wall) * ca, (0.132 + t_wall) * ca
            zi, zo = 0.115 + (0.240 - t_wall - 0.115) * sa, 0.115 + (0.240 - 0.115) * sa
        for i in range(n_u):
            th = 2.0 * math.pi * (i / float(n_u))
            ca, sa = math.cos(th), math.sin(th)
            ri_ring.append(bm.verts.new((rx_i * ca, ry_i * sa, zi)))
            ro_ring.append(bm.verts.new((rx_o * ca, ry_o * sa, zo)))
        rings_in.append(ri_ring)
        rings_out.append(ro_ring)
    apex_in = bm.verts.new((0.0, 0.0, 0.240 - t_wall))
    apex_out = bm.verts.new((0.0, 0.0, 0.240))

    for j in range(n_v - 1):
        for i in range(n_u):
            if j < j_brow and i in open_set:
                continue
            ni = (i + 1) % n_u
            bm.faces.new((rings_out[j][i], rings_out[j][ni], rings_out[j + 1][ni], rings_out[j + 1][i]))
            bm.faces.new((rings_in[j][ni], rings_in[j][i], rings_in[j + 1][i], rings_in[j + 1][ni]))
    for i in range(n_u):
        ni = (i + 1) % n_u
        bm.faces.new((rings_out[-1][i], rings_out[-1][ni], apex_out))
        bm.faces.new((rings_in[-1][ni], rings_in[-1][i], apex_in))
        if i not in open_set:
            bm.faces.new((rings_out[0][i], rings_in[0][i], rings_in[0][ni], rings_out[0][ni]))
        else:
            bm.faces.new((rings_out[j_brow][i], rings_out[j_brow][ni], rings_in[j_brow][ni], rings_in[j_brow][i]))
    for j in range(j_brow):
        bm.faces.new((rings_out[j][16], rings_in[j][16], rings_in[j + 1][16], rings_out[j + 1][16]))
        bm.faces.new((rings_in[j][8], rings_out[j][8], rings_out[j + 1][8], rings_in[j + 1][8]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    return _new_obj(nome, bm)

out = {}

# CASE 1: thin hollow double shell repair
try:
    postprocess.limpar_cena()
    obj1 = _criar_elmo_casca_dupla_fina("ThinDoubleHelmet")
    pre_topo = _topo_stats(obj1)
    pre_tris = postprocess_repair.malha_triangulada(obj1)
    tris_dec = postprocess_repair.decimar(
        obj1, alvo_tris=4000, proteger_cabeca_maos=False, eh_organico=False, permitir_bordas_abertas=False
    )
    rep_res = postprocess_repair.reparar_malha(obj1, permitir_bordas_abertas=False)
    post_topo = _topo_stats(obj1)
    thick = _mediana_espessura_bvh(obj1)
    out["case_1"] = {
        "ok": True, "pre_topo": pre_topo, "pre_tris": int(pre_tris), "tris_dec": int(tris_dec),
        "rep_res": rep_res, "post_topo": post_topo, "thick": thick, "exts": _extents(obj1),
    }
except Exception:
    out["case_1"] = {"ok": False, "erro": traceback.format_exc()}

# CASE 2: solid thick mesh non-regression
try:
    postprocess.limpar_cena()
    obj2 = _criar_elipsoide_perfurado("SolidEllipsoidHole")
    exts_before = _extents(obj2)
    topo_before = _topo_stats(obj2)
    ret2 = postprocess_repair._remesh_voxel_preservando_partes(obj2, eh_organico=True)
    exts_after = _extents(obj2)
    topo_after = _topo_stats(obj2)
    out["case_2"] = {
        "ok": True, "ret": bool(ret2), "exts_before": exts_before, "exts_after": exts_after,
        "topo_before": topo_before, "topo_after": topo_after,
    }
except Exception:
    out["case_2"] = {"ok": False, "erro": traceback.format_exc()}

# CASE 3: foam vs thin double shell guard
try:
    postprocess.limpar_cena()
    obj3a = _criar_elmo_casca_dupla_fina("FoamGuardThinShell")
    verts_a0, polys_a0 = len(obj3a.data.vertices), len(obj3a.data.polygons)
    res_3a = bake_pbr_config.remover_espuma_interna_malha(obj3a)
    verts_a1, polys_a1 = len(obj3a.data.vertices), len(obj3a.data.polygons)

    bm_b = bmesh.new()
    bmesh.ops.create_uvsphere(bm_b, u_segments=24, v_segments=16, radius=1.0)
    bmesh.ops.create_uvsphere(bm_b, u_segments=16, v_segments=10, radius=0.4)
    bmesh.ops.triangulate(bm_b, faces=list(bm_b.faces))
    obj3b = _new_obj("ConcentricFoam", bm_b)
    topo_b0 = _topo_stats(obj3b)
    res_3b = bake_pbr_config.remover_espuma_interna_malha(obj3b)
    topo_b1 = _topo_stats(obj3b)
    max_r_b1 = max((v.co.length for v in obj3b.data.vertices), default=0.0)
    min_r_b1 = min((v.co.length for v in obj3b.data.vertices), default=0.0)
    out["case_3"] = {
        "ok": True,
        "a": {"verts_0": verts_a0, "polys_0": polys_a0, "verts_1": verts_a1, "polys_1": polys_a1, "res": res_3a},
        "b": {"topo_0": topo_b0, "topo_1": topo_b1, "res": res_3b, "min_r_1": float(min_r_b1), "max_r_1": float(max_r_b1)},
    }
except Exception:
    out["case_3"] = {"ok": False, "erro": traceback.format_exc()}

# CASE 4: slim lateral elmo fit with eye bones
try:
    postprocess.limpar_cena()
    corpo4, rig4, eye_z = _criar_cabeca_rig_olhos()
    # Measure synthetic head cranial and cheek widths for contract verification
    h_pts = [corpo4.matrix_world @ v.co for v in corpo4.data.vertices]
    cran_xs = [p.x for p in h_pts if p.z >= eye_z + 0.016 and abs(p.y) < 0.08]
    cheek_xs = [p.x for p in h_pts if 1.56 <= p.z < eye_z and p.y > 0.015]
    helm4 = _criar_elmo_aberto_bochecha_estreita("SlimCheekElmo")
    helm_nm0 = _topo_stats(helm4)["nm_edges"]
    res4 = smart_fit_elmo.posicionar_e_moldar_elmo(
        helm4, corpo_obj=corpo4, rig_obj=rig4, folga_m=0.003, subtipo_elmo="capacete"
    )
    bpy.context.view_layer.update()
    sock = Vector(res4.get("socket_head_m", [0.0, 0.0, 0.0]))
    pts_w = [helm4.matrix_world @ v.co + sock for v in helm4.data.vertices]
    nan_cnt = sum(1 for p in pts_w if not (math.isfinite(p.x) and math.isfinite(p.y) and math.isfinite(p.z)))
    outer_w = (max(p.x for p in pts_w) - min(p.x for p in pts_w)) if pts_w else 0.0
    bvh_c = BVHTree.FromObject(corpo4, bpy.context.evaluated_depsgraph_get())
    sds_all, sds_cheek = [], []
    h_cy = 0.0
    for p in pts_w:
        loc, norm, _idx, dist = bvh_c.find_nearest(p)
        if loc is not None:
            sd = float(dist if (p - loc).dot(norm) >= 0.0 else -dist)
            sds_all.append(sd)
            if p.z < eye_z and p.y > h_cy:
                sds_cheek.append(sd)
    out["case_4"] = {
        "ok": True, "res": res4, "helm_nm0": int(helm_nm0),
        "helm_topo_1": _topo_stats(helm4), "nan_cnt": int(nan_cnt),
        "outer_w": float(outer_w),
        "head_cran_w": float(max(cran_xs) - min(cran_xs)),
        "head_cheek_w": float(max(cheek_xs) - min(cheek_xs)),
        "min_sd": float(min(sds_all)) if sds_all else -999.0,
        "neg_pen_cnt": sum(1 for s in sds_all if s < -0.0005),
        "cheek_cnt": len(sds_cheek),
        "cheek_median_sd": float(statistics.median(sds_cheek)) if sds_cheek else 999.0,
    }
except Exception:
    out["case_4"] = {"ok": False, "erro": traceback.format_exc()}

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out))
"""


@pytest.fixture(scope="module")
def _v0917_blender_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    pasta = tmp_path_factory.mktemp("v0917_blender")
    cfg_p, script_p, out_p = pasta / "cfg.json", pasta / "run_v0917.py", pasta / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_p)}), encoding="utf-8")
    script_p.write_text(_V0917_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender v0.9.17 falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_p.read_text(encoding="utf-8"))


@pytest.mark.blender
def test_v0917_1_thin_hollow_double_shell_repair(_v0917_blender_bundle: dict[str, Any]) -> None:
    d = _v0917_blender_bundle["case_1"]
    assert d["ok"] is True, d.get("erro")
    pre, post_t = d["pre_topo"], d["post_topo"]
    assert pre["bordas_abertas"] >= 24 and d["pre_tris"] > 4000, d
    assert post_t["bordas_abertas"] == 0 and post_t["nm_edges"] == 0 and post_t["nm_verts"] == 0, d
    assert post_t["comps"] == 1, d
    assert 0 <= post_t["genus"] <= 4, d
    assert post_t["aabb_fill"] >= 0.03, d
    assert d["thick"]["count"] >= 100 and d["thick"]["median"] >= 0.004, d


@pytest.mark.blender
def test_v0917_2_solid_thick_mesh_non_regression(_v0917_blender_bundle: dict[str, Any]) -> None:
    d = _v0917_blender_bundle["case_2"]
    assert d["ok"] is True, d.get("erro")
    assert d["topo_before"]["bordas_abertas"] > 0
    assert d["ret"] is True
    ta = d["topo_after"]
    assert ta["bordas_abertas"] == 0 and ta["nm_edges"] == 0 and ta["nm_verts"] == 0, d
    for orig, after in zip(d["exts_before"], d["exts_after"]):
        assert abs(after - orig) / orig <= 0.03, d


@pytest.mark.blender
def test_v0917_3_foam_vs_thin_double_shell_guard(_v0917_blender_bundle: dict[str, Any]) -> None:
    d = _v0917_blender_bundle["case_3"]
    assert d["ok"] is True, d.get("erro")
    ca, cb = d["a"], d["b"]
    assert ca["res"]["aplicado"] is False and ca["res"]["faces_removidas"] == 0, ca
    assert ca["polys_1"] == ca["polys_0"] and ca["verts_1"] == ca["verts_0"], ca

    assert cb["topo_0"]["comps"] == 2 and cb["topo_0"]["bordas_abertas"] == 0
    assert cb["res"]["aplicado"] is True and cb["res"]["faces_removidas"] > 0, cb
    assert cb["topo_1"]["comps"] == 1 and cb["topo_1"]["bordas_abertas"] == 0, cb
    assert cb["min_r_1"] >= 0.85 and cb["max_r_1"] <= 1.05, cb


@pytest.mark.blender
def test_v0917_4_slim_lateral_elmo_fit_with_eye_bones(_v0917_blender_bundle: dict[str, Any]) -> None:
    d = _v0917_blender_bundle["case_4"]
    assert d["ok"] is True, d.get("erro")
    res = d["res"]
    assert d["helm_nm0"] == 0 and res["aplicado"] is True and res["nao_manifold"] == 0, d
    assert d["helm_topo_1"]["nm_edges"] == 0 and d["nan_cnt"] == 0, d
    assert 0.165 <= d["head_cran_w"] <= 0.200 and 0.128 <= d["head_cheek_w"] <= 0.146, d
    assert d["min_sd"] >= 0.0015 and d["neg_pen_cnt"] == 0, d
    assert d["outer_w"] <= 0.215, d
    assert d["cheek_cnt"] >= 16 and d["cheek_median_sd"] <= 0.018, d
