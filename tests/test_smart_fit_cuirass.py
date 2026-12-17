"""Smart fit cuirass. """

from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge3d import qc, qc_geom, qc_uv
from tests.test_smart_fit_armadura import (
    BLENDER_DIR,
    _rodar_blender_script,
)
from tests.test_smart_fit_armor_blender import (
    _armor_bundle as _armor_bundle,
)

_BLENDER_CUIRASS_CAPE_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
sys.path.insert(0, __BLENDER_DIR__)
import autorig, postprocess, postprocess_repair, smart_fit_armadura, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))

def _build_corpo_with_back_hair_glb(glb_path):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def _box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y"); mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.34,.20,.18)), ((0,0,1.05),(.30,.18,.16)), ((0,0,1.27),(.36,.21,.30)), ((0,0,1.48),(.10,.10,.12)), ((0,0,1.63),(.20,.22,.24))):
        _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.11, v.co.y * 0.055 - 0.15, v.co.z * 0.15 + 1.38))
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        _seg((s*.13,0,.88),(s*.17,0,.45),.12,.12); _seg((s*.17,0,.47),(s*.20,0,.06),.10,.10); _box((s*.20,.075,.045),(.10,.24,.09))
        sh = Vector((s*.21,0,1.38)); d_arm = Vector((s*math.sin(aa),0,-math.cos(aa))); el = sh+d_arm*.28; wr = el+d_arm*.26; tip = wr+d_arm*.16
        _seg(sh,el,.095,.095); _seg(el,wr,.085,.085); _seg(wr,tip,.075,.045)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBase", me); bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.028
    bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    bm_d = bmesh.new(); bm_d.from_mesh(corpo.data)
    back_edges = [e for e in bm_d.edges if all(v.co.y < -0.10 and 1.18 <= v.co.z <= 1.54 for v in e.verts)]
    bmesh.ops.subdivide_edges(bm_d, edges=back_edges, cuts=2, use_grid_fill=True)
    bmesh.ops.triangulate(bm_d, faces=list(bm_d.faces)); bm_d.to_mesh(corpo.data); bm_d.free()
    back_dense_verts = sum(1 for v in corpo.data.vertices if v.co.y < -0.10 and 1.18 <= v.co.z <= 1.54)
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update()
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    return {"ossos": [b.name for b in rig.data.bones], "back_dense_verts": back_dense_verts}

def _make_cuirass_textured(nome, scale_xyz, offset_xyz):
    bm_c = bmesh.new()
    n_seg, n_z, rings_in, rings_out = 28, 8, [], []
    for iz in range(n_z + 1):
        t = iz / float(n_z); z = -0.21 + 0.42 * t
        if t > 0.72:
            u = (t - 0.72) / 0.28
            rix, riy = 0.155 * (1.0 - u) + 0.085 * u, 0.100 * (1.0 - u) + 0.072 * u
        else:
            rix, riy = 0.145 + 0.010 * t, 0.095 + 0.005 * t
        ri, ro = [], []
        for ia in range(n_seg):
            ang = 2.0 * math.pi * ia / n_seg; ca, sa = math.cos(ang), math.sin(ang)
            ri.append(bm_c.verts.new((rix * ca, riy * sa, z)))
            ro.append(bm_c.verts.new(((rix + 0.018) * ca, (riy + 0.030) * sa, z)))
        rings_in.append(ri); rings_out.append(ro)
    for iz in range(n_z):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm_c.faces.new((rings_out[iz][ia], rings_out[iz][ib], rings_out[iz + 1][ib], rings_out[iz + 1][ia]))
            bm_c.faces.new((rings_in[iz][ib], rings_in[iz][ia], rings_in[iz + 1][ia], rings_in[iz + 1][ib]))
    for ia in range(n_seg):
        ib = (ia + 1) % n_seg
        bm_c.faces.new((rings_in[0][ia], rings_in[0][ib], rings_out[0][ib], rings_out[0][ia]))
        bm_c.faces.new((rings_out[-1][ia], rings_out[-1][ib], rings_in[-1][ib], rings_in[-1][ia]))
    bmesh.ops.recalc_face_normals(bm_c, faces=list(bm_c.faces))
    me_c = bpy.data.meshes.new(nome); bm_c.to_mesh(me_c); bm_c.free()
    obj_c = bpy.data.objects.new(nome, me_c); bpy.context.collection.objects.link(obj_c)
    obj_c.scale = scale_xyz; obj_c.location = offset_xyz
    bpy.ops.object.select_all(action="DESELECT"); obj_c.select_set(True); bpy.context.view_layer.objects.active = obj_c
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me_c.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=64, height=64); img.pixels[:] = [0.45, 0.50, 0.58, 1.0] * (64 * 64)
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    me_c.materials.append(mat)
    return obj_c

corpo_meta = _build_corpo_with_back_hair_glb(CFG["corpo_glb"])
cases = {}
for tag, sc, off, out_glb in CFG["cases"]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_cuirass_textured("Peitoral_" + tag, sc, off)
    corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
    bpy.context.view_layer.update()
    res = smart_fit_armadura.posicionar_peitoral_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=0.010)
    # Exercitar o reparo com winding invertido sem esconder o resultado real exportado.
    from types import SimpleNamespace
    probe = SimpleNamespace(data=peca.data.copy())
    probe.data.flip_normals()
    smart_fit_armadura._orientar_peitoral_final(probe)
    bm = bmesh.new()
    bm.from_mesh(probe.data)
    assert bm.calc_volume(signed=True) > 0.0
    bm.free()
    assert [v.co[:] for v in probe.data.vertices] == [v.co[:] for v in peca.data.vertices]
    bpy.data.meshes.remove(probe.data, do_unlink=True)
    import smart_fit_pares as pares
    from mathutils.geometry import intersect_ray_tri

    def cruza(a,b):
        tri = [v.co for v in b.verts]
        for e in a.edges:
            inicio, fim = (v.co for v in e.verts)
            d = fim - inicio
            if d.length < 1e-8:
                continue
            hit = intersect_ray_tri(*tri, d.normalized(), inicio, True)
            if hit is not None and 1e-7 < (hit-inicio).dot(d.normalized()) < d.length - 1e-7:
                return True
        return False

    bp, mp = pares._bvh_tri_mundo(peca)
    bc, mc = pares._bvh_tri_mundo(corpo_obj, soldar=True)
    try:
        pares_bvh = bp.overlap(bc)
        res["pares_bvh"] = len(pares_bvh)
        res["intersecoes_segmento"] = sum(
            cruza(mp.faces[i], mc.faces[j]) or cruza(mc.faces[j], mp.faces[i]) for i,j in pares_bvh)
    finally:
        mp.free()
        mc.free()
    bvh, bm_c = smart_fit_armadura._bvh_mundo(corpo_obj)
    try:
        pts_w = [peca.matrix_world @ v.co for v in peca.data.vertices]
        sds = [float((pw - loc).dot(norm)) for pw in pts_w for loc, norm, _f, _d in [bvh.find_nearest(pw)] if loc is not None and norm is not None]
    finally:
        bm_c.free()
    c_zs = [(corpo_obj.matrix_world @ v.co).z for v in corpo_obj.data.vertices]
    mr = rig_obj.matrix_world
    zs = [p.z for p in pts_w]
    postprocess.exportar(out_glb, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    cases[tag] = {
        "res": res, "min_sd": min(sds), "z_min": min(zs), "z_max": max(zs),
        "hip_z": float((mr @ rig_obj.data.bones["Hips"].head_local).z),
        "neck_head_z": float((mr @ rig_obj.data.bones["Neck"].head_local).z),
        "s_corpo": max(c_zs) - min(c_zs), "glb": out_glb,
    }
Path(sys.argv[-1]).write_text(json.dumps({"corpo": corpo_meta, "cases": cases}), encoding="utf-8")
'''


@pytest.mark.blender
def test_blender_cuirass_smart_fit_with_back_hair_cluster_and_uv_density(tmp_path: Path) -> None:
    corpo_glb = tmp_path / "corpo_cape_aa56.glb"
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({
        "corpo_glb": str(corpo_glb),
        "cases": [
            ["oversized", [1.30, 1.30, 1.25], [0.05, -0.04, 0.18], str(tmp_path / "cuirass_over.glb")],
            ["undersized", [0.85, 0.85, 0.85], [-0.03, 0.03, -0.06], str(tmp_path / "cuirass_under.glb")],
        ],
    }), encoding="utf-8")
    script = _BLENDER_CUIRASS_CAPE_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(tmp_path, script, tag="cuirass_cape")

    ossos = set(data["corpo"]["ossos"])
    assert len(data["corpo"]["ossos"]) == 56 and data["corpo"]["back_dense_verts"] >= 1000
    assert {"Hips", "Spine", "Chest", "Neck", "Head", "Shoulder.L", "Shoulder.R", "UpperArm.L", "UpperArm.R"} <= ossos
    g_body, b_body = qc.ler_glb_bin(corpo_glb)
    topo_body = qc_geom.topologia(g_body, b_body)
    assert topo_body["nao_manifold"] == 0 and topo_body["invertidas"] == 0

    for tag, m in data["cases"].items():
        assert m["res"]["aplicado"] is True, tag
        assert m["z_max"] >= m["neck_head_z"] - 0.005, (tag, m["z_max"], m["neck_head_z"])
        assert m["z_min"] >= m["hip_z"] - 0.03 * m["s_corpo"], (tag, m["z_min"], m["hip_z"], m["s_corpo"])
        assert 0 <= m["res"]["intersecoes_segmento"] <= m["res"]["pares_bvh"]
        assert m["min_sd"] >= 0.008, (tag, m["min_sd"])

        g_p, b_p = qc.ler_glb_bin(Path(m["glb"]))
        pos_p, _ = qc.malha(g_p, b_p)
        assert abs(min(p[1] for p in pos_p) - m["z_min"]) <= 1e-3 and abs(max(p[1] for p in pos_p) - m["z_max"]) <= 1e-3
        topo_p = qc_geom.topologia(g_p, b_p)
        assert topo_p["nao_manifold"] == 0 and topo_p["invertidas"] == 0, (tag, topo_p)
        uv_p = qc_uv._uv_status(g_p, b_p)
        assert uv_p["total_uv"] > 0 and uv_p["densidade_extrema"] == 0 and uv_p["uv_colapsada"] == 0 and uv_p["fora_intervalo"] == 0, (tag, uv_p)


_BLENDER_CUIRASS_GENUS3_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
sys.path.insert(0, __BLENDER_DIR__)
import postprocess, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()
n_seg, n_z, thick = 24, 10, 0.024
holes = {(i % n_seg, j) for ic in (0, 12) for i in (ic - 1, ic, ic + 1) for j in (5, 6, 7)}
vi, vo = {}, {}
for i in range(n_seg):
    for j in range(n_z + 1):
        fi, fj = float(i), float(j)
        for ic in (0, 12):
            di = ((i - (ic + 0.5) + n_seg / 2.0) % n_seg) - n_seg / 2.0
            dj = j - 6.5
            if abs(abs(di) - 1.5) < 1e-6 and abs(abs(dj) - 1.5) < 1e-6:
                fi -= 0.38 if di > 0 else -0.38
                fj -= 0.38 if dj > 0 else -0.38
        t = fj / float(n_z)
        z = -0.24 + 0.48 * t
        ang = 2.0 * math.pi * fi / float(n_seg)
        taper = 0.0 if t <= 0.72 else (t - 0.72) / 0.28
        rix, riy = 0.155 * (1.0 - 0.24 * taper), 0.105 * (1.0 - 0.20 * taper)
        ca, sa = math.cos(ang), math.sin(ang)
        vi[(i, j)] = bm.verts.new((rix * ca, riy * sa, z))
        vo[(i, j)] = bm.verts.new(((rix + thick) * ca, (riy + thick) * sa, z))
for i in range(n_seg):
    i1 = (i + 1) % n_seg
    im = (i - 1) % n_seg
    for j in range(n_z):
        if (i, j) in holes:
            continue
        c00, c10, c11, c01 = (i, j), (i1, j), (i1, j + 1), (i, j + 1)
        bm.faces.new((vo[c00], vo[c10], vo[c11], vo[c01]))
        bm.faces.new((vi[c00], vi[c01], vi[c11], vi[c10]))
        edges_adj = (
            (c00, c10, j == 0 or (i, j - 1) in holes),
            (c10, c11, (i1, j) in holes),
            (c11, c01, j + 1 == n_z or (i, j + 1) in holes),
            (c01, c00, (im, j) in holes),
        )
        for a, b, is_bnd in edges_adj:
            if is_bnd:
                bm.faces.new((vi[a], vi[b], vo[b], vo[a]))
bmesh.ops.triangulate(bm, faces=list(bm.faces))
bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
bm.normal_update()
me = bpy.data.meshes.new("CuirassGenus3")
bm.to_mesh(me)
bm.free()
for p in me.polygons:
    p.use_smooth = True
me.update()
obj = bpy.data.objects.new("CuirassGenus3", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
postprocess.exportar(CFG["ini_glb"], [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
res = smart_fit_contato._limpar_topologia_smart_fit(obj)
postprocess.exportar(CFG["pos_glb"], [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
Path(sys.argv[-1]).write_text(json.dumps({"res": res}), encoding="utf-8")
'''


@pytest.mark.blender
def test_blender_limpar_topologia_smart_fit_genus3_inverted_hollow_cuirass(tmp_path: Path) -> None:
    ini_glb, pos_glb = tmp_path / "cuirass_g3_ini.glb", tmp_path / "cuirass_g3_pos.glb"
    cfg_path = tmp_path / "cfg_g3.json"
    cfg_path.write_text(json.dumps({"ini_glb": str(ini_glb), "pos_glb": str(pos_glb)}), encoding="utf-8")
    script = _BLENDER_CUIRASS_GENUS3_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    _rodar_blender_script(tmp_path, script, tag="cuirass_g3")

    g_ini, b_ini = qc.ler_glb_bin(ini_glb)
    topo_ini = qc_geom.topologia(g_ini, b_ini)
    assert topo_ini["nao_manifold"] == 0, topo_ini
    assert topo_ini["bordas_abertas"] == 0 and topo_ini["boundary_loops"] == 0, topo_ini
    assert topo_ini["invertidas"] >= 1 and topo_ini["volume_total"] < 0.0, topo_ini
    assert topo_ini["genus"] >= 2, topo_ini

    g_pos, b_pos = qc.ler_glb_bin(pos_glb)
    topo_pos = qc_geom.topologia(g_pos, b_pos)
    assert topo_pos["nao_manifold"] == 0, topo_pos
    assert topo_pos["invertidas"] == 0, topo_pos
    assert topo_pos["volume_total"] > 0.0, topo_pos
    assert topo_pos["genus"] >= 2, topo_pos


@pytest.mark.blender
def test_smart_fit_peitoral_normalizes_post_fit_uv_density(tmp_path: Path) -> None:
    corpo_glb, pre_glb, post_glb = tmp_path / "corpo.glb", tmp_path / "pre.glb", tmp_path / "post.glb"
    cfg_path = tmp_path / "cfg_uv.json"
    cfg_path.write_text(json.dumps({"corpo_glb": str(corpo_glb), "pre_glb": str(pre_glb), "post_glb": str(post_glb)}), encoding="utf-8")
    prefix = _BLENDER_CUIRASS_CAPE_SCRIPT.split("corpo_meta =", 1)[0]
    tail = """
_build_corpo_with_back_hair_glb(CFG["corpo_glb"])
bpy.ops.wm.read_factory_settings(use_empty=True)
peca = _make_cuirass_textured("Peitoral_UVOutlier", [1.0, 1.0, 1.0], [0.0, 0.0, 0.0])
bm = bmesh.new(); bm.from_mesh(peca.data); bmesh.ops.triangulate(bm, faces=list(bm.faces))
uv_lay = bm.loops.layers.uv.active
for i, f in enumerate(bm.faces):
    for j, lp in enumerate(f.loops):
        if i < 2:
            lp[uv_lay].uv = ((0.90, 0.90), (0.9002, 0.90), (0.90, 0.9002))[j % 3]
        else:
            uv = lp[uv_lay].uv
            lp[uv_lay].uv = (0.06 + 0.58 * float(uv.x), 0.06 + 0.58 * float(uv.y))
bm.to_mesh(peca.data); bm.free(); peca.data.update()
postprocess.exportar(CFG["pre_glb"], [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
bpy.context.view_layer.update()
res = smart_fit_armadura.posicionar_peitoral_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=0.005)
postprocess.exportar(CFG["post_glb"], [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
Path(sys.argv[-1]).write_text(json.dumps({"res": res}), encoding="utf-8")
"""
    script = (prefix + tail).replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(tmp_path, script, tag="peitoral_uv_norm")
    assert data["res"]["aplicado"] is True
    pre_uv = qc_uv._uv_status(*qc.ler_glb_bin(pre_glb))
    assert pre_uv["densidade_extrema"] >= 1, pre_uv
    post_uv = qc_uv._uv_status(*qc.ler_glb_bin(post_glb))
    assert post_uv["total_uv"] > 0 and post_uv["densidade_extrema"] == 0, post_uv
    assert post_uv["uv_sobreposta"] == 0 and post_uv["uv_colapsada"] == 0 and post_uv["fora_intervalo"] == 0, post_uv
