"""Smart fit armor blender. """

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from forge3d import profiles, qc
from tests.test_smart_fit_armadura import (
    BLENDER_DIR,
    _rodar_blender_script,
)

# ------------------------------------------------------------------ 2. Headless Blender armor placement, skinning & postprocess


_BLENDER_ARMOR_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector
sys.path.insert(0, __BLENDER_DIR__)
import autorig, postprocess, postprocess_repair, smart_fit, smart_fit_armadura, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))

def _shell_volumes_and_nm(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    nm_edges = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    visited, vols = set(), []
    for f0 in bm.faces:
        if f0.index in visited: continue
        comp, stack = [f0], [f0]; visited.add(f0.index)
        while stack:
            fc = stack.pop()
            for v in fc.verts:
                for fn in v.link_faces:
                    if fn.index not in visited: visited.add(fn.index); comp.append(fn); stack.append(fn)
        pts = [v.co for f in comp for v in f.verts]
        c = sum(pts, Vector((0.0, 0.0, 0.0))) / max(len(pts), 1)
        vol = sum(vs[0].dot(vs[k].cross(vs[k + 1])) / 6.0 for f in comp for vs in [[v.co - c for v in f.verts]] for k in range(1, len(vs) - 1))
        vols.append(float(vol))
    bm.free()
    return vols, int(nm_edges)

def _add_tube_shell(bm, cx, cy, z0, z1, rix0, riy0, rix1, riy1, thick, n_seg=24, n_z=6):
    rings_in, rings_out = [], []
    for iz in range(n_z + 1):
        t = iz / float(n_z)
        z, rix, riy = z0 + (z1 - z0) * t, rix0 + (rix1 - rix0) * t, riy0 + (riy1 - riy0) * t
        ri, ro = [], []
        for ia in range(n_seg):
            ang = 2.0 * math.pi * ia / n_seg; ca, sa = math.cos(ang), math.sin(ang)
            ri.append(bm.verts.new((cx + rix * ca, cy + riy * sa, z)))
            ro.append(bm.verts.new((cx + (rix + thick) * ca, cy + (riy + thick) * sa, z)))
        rings_in.append(ri); rings_out.append(ro)
    for iz in range(n_z):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm.faces.new((rings_out[iz][ia], rings_out[iz][ib], rings_out[iz + 1][ib], rings_out[iz + 1][ia]))
            bm.faces.new((rings_in[iz][ib], rings_in[iz][ia], rings_in[iz + 1][ia], rings_in[iz + 1][ib]))
    for ia in range(n_seg):
        ib = (ia + 1) % n_seg
        bm.faces.new((rings_in[0][ia], rings_in[0][ib], rings_out[0][ib], rings_out[0][ia]))
        bm.faces.new((rings_out[-1][ia], rings_out[-1][ib], rings_in[-1][ib], rings_in[-1][ia]))

def _add_closed_boot_loft(bm, cx, z_min=0.0, z_max=0.30, n_seg=12):
    rings = []
    for z, yb, yf, hw in ((z_min, .055, -.175, .055), (z_min + .045, .055, -.170, .055), (z_min + .095, .055, -.095, .052),
                          (z_min + .145, .052, -.052, .050), (z_min + .220, .052, -.052, .052), (z_max, .055, -.055, .055)):
        yc, hy = 0.5 * (yb + yf), 0.5 * (yb - yf)
        rings.append([bm.verts.new((cx + hw * math.cos(2.0 * math.pi * (ia + 0.5) / n_seg), yc + hy * math.sin(2.0 * math.pi * (ia + 0.5) / n_seg), z)) for ia in range(n_seg)])
    for ir in range(len(rings) - 1):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm.faces.new((rings[ir][ia], rings[ir][ib], rings[ir + 1][ib], rings[ir + 1][ia]))
    for k in range((n_seg // 2) - 1):
        bm.faces.new((rings[0][k], rings[0][n_seg - 1 - k], rings[0][n_seg - 2 - k], rings[0][k + 1]))
        bm.faces.new((rings[-1][k], rings[-1][k + 1], rings[-1][n_seg - 2 - k], rings[-1][n_seg - 1 - k]))

def _make_piece_mesh(parte, with_uv_mat=False):
    bm = bmesh.new()
    if parte == "peitoral": _add_tube_shell(bm, 0.0, 0.0, -0.21, 0.21, 0.145, 0.095, 0.155, 0.100, 0.022, 28, 6)
    elif parte == "calcas":
        _add_tube_shell(bm, 0.0, 0.0, 0.15, 0.36, 0.148, 0.095, 0.155, 0.098, 0.022, 24, 4)
        _add_tube_shell(bm, -0.095, 0.0, -0.36, 0.13, 0.056, 0.056, 0.062, 0.062, 0.020, 20, 6)
        _add_tube_shell(bm, 0.095, 0.0, -0.36, 0.13, 0.056, 0.056, 0.062, 0.062, 0.020, 20, 6)
    elif parte == "botas":
        _add_closed_boot_loft(bm, -0.11); _add_closed_boot_loft(bm, 0.11)
    elif parte == "luvas":
        _add_tube_shell(bm, -0.12, 0.0, 0.0, 0.34, 0.044, 0.040, 0.036, 0.032, 0.016, 20, 6)
        _add_tube_shell(bm, 0.12, 0.0, 0.0, 0.34, 0.044, 0.040, 0.036, 0.032, 0.016, 20, 6)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(f"Peca_{parte}"); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(f"Peca_{parte}", me); bpy.context.collection.objects.link(obj)
    if with_uv_mat:
        bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True); bpy.context.view_layer.objects.active = obj
        me.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
        mat = bpy.data.materials.new(f"{parte}_Mat"); mat.use_nodes = True
        img = bpy.data.images.new(f"{parte}_Tex", width=64, height=64); img.pixels[:] = [0.45, 0.50, 0.58, 1.0] * (64 * 64)
        tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
        mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
        me.materials.append(mat)
    return obj

def _build_corpo_humanoide_glb(glb_path, *, with_uv_seams=False):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]: v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y"); mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]: v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.34,.20,.18)), ((0,0,1.05),(.30,.18,.16)), ((0,0,1.27),(.36,.21,.30)), ((0,0,1.48),(.10,.10,.12)), ((0,0,1.63),(.20,.22,.24))): box(c, sz)
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        seg((s*.13,0,.88),(s*.17,0,.45),.12,.12); seg((s*.17,0,.47),(s*.20,0,.06),.10,.10); box((s*.20,.075,.045),(.10,.24,.09))
        sh = Vector((s*.21,0,1.38)); d_arm = Vector((s*math.sin(aa),0,-math.cos(aa))); el = sh+d_arm*.28; wr = el+d_arm*.26; tip = wr+d_arm*.16
        seg(sh,el,.095,.095); seg(el,wr,.085,.085); seg(wr,tip,.075,.045)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBase", me); bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.032
    bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update()
    if with_uv_seams:
        corpo.data.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    return {"ossos": [b.name for b in rig.data.bones], "upper_leg_l_x": float(rig.data.bones["UpperLeg.L"].head_local.x), "foot_l_x": float(rig.data.bones["Foot.L"].head_local.x)}

def _inspect_part(parte, folga_m, corpo_glb):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_piece_mesh(parte, with_uv_mat=(parte == "botas"))
    res_sf = smart_fit.aplicar_smart_fit_job(peca, {"parte": parte, "smart_fit": {"ativo": True, "parte": parte, "folga_m": folga_m, "corpo_glb": corpo_glb, "skinned": True}})
    corpo_obj, corpo_rig, _ = smart_fit_contato._importar_corpo_glb(corpo_glb); bpy.context.view_layer.update()
    bvh, bm_c = smart_fit_armadura._bvh_mundo(corpo_obj)
    try:
        c_pts = [corpo_obj.matrix_world @ v.co for v in corpo_obj.data.vertices]; c_min_z = min(p.z for p in c_pts)
        cx, cy = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts)), 0.5 * (min(p.y for p in c_pts) + max(p.y for p in c_pts))
        mw = peca.matrix_world; pts_w = [mw @ v.co for v in peca.data.vertices]; sds = []
        for pw in pts_w:
            loc, norm, _f, _d = bvh.find_nearest(pw)
            if loc is not None and norm is not None: sds.append(float((pw - loc).dot(norm)))
    finally:
        bm_c.free()
    vols, nm_edges = _shell_volumes_and_nm(peca); rig_fit = peca.parent; vgn = {vg.index: vg.name for vg in peca.vertex_groups}
    max_sum_err, non_root_count, forbidden_peitoral, lr_leaks, left_cnt, right_cnt = 0.0, 0, 0, 0, 0, 0
    for v in peca.data.vertices:
        ws = [(vgn[g.group], float(g.weight)) for g in v.groups if g.group in vgn and g.weight > 1e-6]
        if ws: max_sum_err = max(max_sum_err, abs(sum(w for _, w in ws) - 1.0))
        if any(bn not in ("Root", "HumanoidRootPart") for bn, _ in ws): non_root_count += 1
        if parte == "peitoral":
            if any(bn.startswith(("UpperArm.", "LowerArm.", "Hand.", "UpperLeg.", "LowerLeg.", "Foot.")) for bn, _ in ws): forbidden_peitoral += 1
        else:
            vx = float((mw @ v.co).x)
            if vx < cx - 0.02: left_cnt += 1; lr_leaks += int(any(bn.endswith(".R") or bn.startswith("Right") for bn, _ in ws))
            elif vx > cx + 0.02: right_cnt += 1; lr_leaks += int(any(bn.endswith(".L") or bn.startswith("Left") for bn, _ in ws))
    extra, bones, mr = {}, corpo_rig.data.bones, corpo_rig.matrix_world
    if parte == "peitoral":
        xs, ys, zs = [p.x for p in pts_w], [p.y for p in pts_w], [p.z for p in pts_w]
        extra = {"wraps_xy": min(xs)<cx<max(xs) and min(ys)<cy<max(ys), "max_abs_x": max(abs(x-cx) for x in xs),
                 "lower_arm_x": min(abs(float((mr@bones["LowerArm.L"].head_local).x)-cx), abs(float((mr@bones["LowerArm.R"].head_local).x)-cx)),
                 "z_min": min(zs), "z_max": max(zs), "hip_z": float((mr@bones["Hips"].head_local).z), "neck_z": float((mr@bones["Neck"].tail_local).z)}
    elif parte == "calcas":
        hip_z = float((mr@bones["Hips"].head_local).z); zc = hip_z - 0.05
        l_xs, r_xs = [p.x for p in pts_w if p.z < zc and p.x < cx], [p.x for p in pts_w if p.z < zc and p.x > cx]
        lb = 0.25*sum(float((mr@bones[b].head_local).x+(mr@bones[b].tail_local).x) for b in ("UpperLeg.L","LowerLeg.L"))
        rb = 0.25*sum(float((mr@bones[b].head_local).x+(mr@bones[b].tail_local).x) for b in ("UpperLeg.R","LowerLeg.R"))
        extra = {"z_max": max(p.z for p in pts_w), "hip_z": hip_z, "l_err": abs(sum(l_xs)/len(l_xs)-lb), "r_err": abs(sum(r_xs)/len(r_xs)-rb)}
    elif parte == "botas":
        sides = {}
        for side, pred in (("L", lambda p: p.x < cx), ("R", lambda p: p.x > cx)):
            sp = [p for p in pts_w if pred(p)]; pz0, pz1 = min(p.z for p in sp), max(p.z for p in sp); ph = max(pz1-pz0, 1e-4)
            ly, hy = [p.y for p in sp if p.z <= pz0+0.30*ph], [p.y for p in sp if p.z >= pz0+0.70*ph]
            sides[side] = {"n": len(sp), "min_z": pz0, "low_mean_y": sum(ly)/len(ly), "high_mean_y": sum(hy)/len(hy)}
        extra = {"sides": sides, "c_min_z": c_min_z}
    elif parte == "luvas":
        arms = {}
        for side, pred in (("L", lambda p: p.x < cx), ("R", lambda p: p.x > cx)):
            sp = [p for p in pts_w if pred(p)]; la, m3 = bones[f"LowerArm.{side}"], bones[f"Middle3.{side}"]
            p_cuff, p_tip = (mr@la.head_local).lerp(mr@la.tail_local, 0.30), mr@m3.tail_local
            u_exp = (p_tip - p_cuff).normalized(); projs = [(p-p_cuff).dot(u_exp) for p in sp]
            lo_p = [p for p, pr in zip(sp, projs) if pr <= min(projs)+0.15*(max(projs)-min(projs))]
            hi_p = [p for p, pr in zip(sp, projs) if pr >= max(projs)-0.15*(max(projs)-min(projs))]
            c_lo, c_hi = sum(lo_p, Vector((0,0,0)))/len(lo_p), sum(hi_p, Vector((0,0,0)))/len(hi_p)
            u_fit = (c_hi-c_lo).normalized(); ey = (Vector((0,1,0))-u_fit*u_fit.y).normalized(); ex = ey.cross(u_fit).normalized()
            arms[side] = {"dot_axis": float(u_fit.dot(u_exp)), "cuff_near_arm": (c_lo-p_cuff).length < (c_lo-p_tip).length,
                          "tip_dist": float((c_hi-p_tip).length), "det": float(Matrix((ex,ey,u_fit)).transposed().determinant())}
        extra = {"arms": arms}
    return {"sf": res_sf, "vols": vols, "nm_edges": nm_edges, "min_sd": min(sds) if sds else -999.0,
            "max_sum_err": max_sum_err, "non_root_count": non_root_count, "vert_count": len(peca.data.vertices),
            "forbidden_peitoral": forbidden_peitoral, "lr_leaks": lr_leaks, "left_cnt": left_cnt, "right_cnt": right_cnt,
            "pruned_bones": sorted(b.name for b in rig_fit.data.bones) if rig_fit else [], **extra}

def _run_postprocess_pipeline():
    bpy.ops.wm.read_factory_settings(use_empty=True); botas = _make_piece_mesh("botas", with_uv_mat=True)
    bruto_dir, saida_dir = Path(CFG["post_bruto_dir"]), Path(CFG["post_saida_dir"])
    postprocess.exportar(str(bruto_dir / "botas_brutas.glb"), [botas], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    (bruto_dir / "bruto.json").write_text(json.dumps({"schema": "forge3d/bruto-arquivo@1", "arquivo": "botas_brutas.glb", "armadura_modular": True}), encoding="utf-8")
    return postprocess.processar({"bruto_dir": str(bruto_dir), "bruto_arquivo": "bruto.json", "saida_dir": str(saida_dir),
                                  "nome_base": "equip.botas.pipe", "nome_arquivo": "equip.botas.pipe.glb", "perfil": CFG["perfil"], "item": CFG["item_pipe"]})

corpo_glb, corpo_uv_glb = CFG["corpo_glb"], CFG["corpo_uv_glb"]
corpo_meta = _build_corpo_humanoide_glb(corpo_glb, with_uv_seams=False)
_build_corpo_humanoide_glb(corpo_uv_glb, with_uv_seams=True)
partes_res = {p: _inspect_part(p, fl, corpo_glb) for p, fl in (("peitoral", .010), ("calcas", .009), ("botas", .008), ("luvas", .007))}
uv_seamed = {p: _inspect_part(p, fl, corpo_uv_glb) for p, fl in (("peitoral", .010), ("calcas", .009), ("botas", .008), ("luvas", .007))}
Path(sys.argv[-1]).write_text(json.dumps({"corpo": corpo_meta, "partes": partes_res, "uv_seamed": uv_seamed, "pipe": _run_postprocess_pipeline()}), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _armor_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    work = tmp_path_factory.mktemp("smart_fit_armadura_blender")
    bruto_dir, saida_dir = work / "post_bruto", work / "post_saida"
    bruto_dir.mkdir()
    saida_dir.mkdir()
    corpo_glb, corpo_uv_glb = work / "corpo_aa56.glb", work / "corpo_aa56_uv.glb"
    perfil = profiles.carregar("godot4-aa")
    item_pipe = {
        "id": "equip.botas.pipe", "tipo": "prop_estatico", "parte": "botas", "rota": "i23d",
        "altura_metros": 1.75, "pivot": "base", "limite_triangulos": 8000, "colisao": "none",
        "lod": [100, 50], "esqueleto": "godot-humanoid-aa@1", "anexo": {"parte": "botas", "skinned": True},
        "smart_fit": {"ativo": True, "parte": "botas", "skinned": True, "corpo_glb": str(corpo_glb)},
    }
    cfg_path = work / "cfg.json"
    cfg_path.write_text(json.dumps({
        "corpo_glb": str(corpo_glb), "corpo_uv_glb": str(corpo_uv_glb),
        "post_bruto_dir": str(bruto_dir), "post_saida_dir": str(saida_dir), "perfil": perfil, "item_pipe": item_pipe,
    }), encoding="utf-8")
    script = _BLENDER_ARMOR_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(work, script, tag="armadura_bundle")
    data["_saida_dir"], data["_item_pipe"], data["_perfil"] = str(saida_dir), item_pipe, perfil
    return data


@pytest.mark.blender
def test_blender_armor_placement_4_partes_anatomicas(_armor_bundle: dict[str, Any]) -> None:
    corpo = _armor_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and "Middle3.L" in corpo["ossos"] and "Toe.R" in corpo["ossos"]
    assert abs(corpo["foot_l_x"]) > abs(corpo["upper_leg_l_x"])
    partes = _armor_bundle["partes"]

    pei = partes["peitoral"]
    assert pei["sf"]["aplicado"] is True and "posicionar_peitoral" in pei["sf"]["operacoes"]
    assert pei["nm_edges"] == 0 and len(pei["vols"]) >= 1 and all(v > 0.0 for v in pei["vols"])
    assert pei["wraps_xy"] is True and pei["max_abs_x"] < pei["lower_arm_x"]
    assert pei["z_min"] >= pei["hip_z"] - 0.14 and pei["z_max"] <= pei["neck_z"] + 0.08 and pei["min_sd"] >= 0.008

    cal = partes["calcas"]
    assert cal["sf"]["aplicado"] is True and "posicionar_calcas" in cal["sf"]["operacoes"]
    assert cal["nm_edges"] == 0 and len(cal["vols"]) == 3 and all(v > 0.0 for v in cal["vols"])
    assert cal["z_max"] >= cal["hip_z"] and cal["l_err"] <= 0.045 and cal["r_err"] <= 0.045 and cal["min_sd"] >= 0.007

    bot = partes["botas"]
    assert bot["sf"]["aplicado"] is True and bot["sf"]["posicionar_botas"]["rotacionados_180"] == 2
    assert bot["nm_edges"] == 0 and len(bot["vols"]) == 2 and all(v > 0.0 for v in bot["vols"])
    for side in ("L", "R"):
        st = bot["sides"][side]
        assert st["n"] > 0 and st["low_mean_y"] > st["high_mean_y"] + 0.01 and st["min_z"] >= max(-1e-4, bot["c_min_z"] - 1e-4)
    assert bot["min_sd"] >= 0.006

    luv = partes["luvas"]
    assert luv["sf"]["aplicado"] is True and "posicionar_luvas" in luv["sf"]["operacoes"]
    assert luv["nm_edges"] == 0 and len(luv["vols"]) == 2 and all(v > 0.0 for v in luv["vols"])
    for side in ("L", "R"):
        arm = luv["arms"][side]
        assert arm["det"] > 0.0 and arm["dot_axis"] >= 0.92 and arm["cuff_near_arm"] is True and arm["tip_dist"] <= 0.08
    assert luv["min_sd"] >= 0.005


@pytest.mark.blender
def test_blender_cross_asset_skinning_isolation_4_partes(_armor_bundle: dict[str, Any]) -> None:
    partes = _armor_bundle["partes"]
    for nome, p in partes.items():
        assert p["sf"]["transferir_pesos"]["aplicado"] is True and p["max_sum_err"] <= 1e-4 and p["non_root_count"] == p["vert_count"] > 0, nome
    pei = partes["peitoral"]
    assert pei["forbidden_peitoral"] == 0
    assert not any(bn.startswith(("UpperArm.", "LowerArm.", "Hand.", "UpperLeg.", "LowerLeg.", "Foot.")) for bn in pei["pruned_bones"])
    for nome in ("calcas", "botas", "luvas"):
        assert partes[nome]["left_cnt"] > 0 and partes[nome]["right_cnt"] > 0 and partes[nome]["lr_leaks"] == 0, nome


@pytest.mark.blender
def test_blender_postprocess_pipeline_g15_apose_ref_escala_preservada_e_qc(_armor_bundle: dict[str, Any]) -> None:
    res_pipe = _armor_bundle["pipe"]
    saida_dir, item_pipe, perfil = Path(_armor_bundle["_saida_dir"]), _armor_bundle["_item_pipe"], _armor_bundle["_perfil"]
    assert res_pipe["ok"] is True and res_pipe["medidas"]["escala_preservada"] is True
    assert res_pipe["medidas"]["esqueleto"] == "godot-humanoid-aa@1" and res_pipe["g15_apose_ref"] == "_g15_apose_ref.glb"

    apose_ref, final_glb = saida_dir / "_g15_apose_ref.glb", saida_dir / "equip.botas.pipe.glb"
    assert apose_ref.is_file() and final_glb.is_file()

    g_ref, b_ref = qc.ler_glb_bin(apose_ref)
    pos_ref, _ = qc.malha(g_ref, b_ref)
    my0, my1 = min(p[1] for p in pos_ref), max(p[1] for p in pos_ref)
    lz_ref = [p[2] for p in pos_ref if p[1] <= my0 + 0.30 * (my1 - my0)]
    hz_ref = [p[2] for p in pos_ref if p[1] >= my0 + 0.70 * (my1 - my0)]
    assert qc.analisar(g_ref, b_ref)["ossos"] == 0 and (sum(lz_ref) / len(lz_ref)) > (sum(hz_ref) / len(hz_ref))

    g_fin, b_fin = qc.ler_glb_bin(final_glb)
    pos_fin, _ = qc.malha(g_fin, b_fin)
    fy0, fy1 = min(p[1] for p in pos_fin), max(p[1] for p in pos_fin)
    lz_fin = [p[2] for p in pos_fin if p[1] <= fy0 + 0.30 * (fy1 - fy0)]
    hz_fin = [p[2] for p in pos_fin if p[1] >= fy0 + 0.70 * (fy1 - fy0)]
    assert qc.analisar(g_fin, b_fin)["ossos"] > 0 and (sum(lz_fin) / len(lz_fin)) < (sum(hz_fin) / len(hz_fin))

    rel = qc.verificar(item_pipe, perfil, saida_dir, {**res_pipe, "licenca": {"modelo": "MIT", "uso_comercial": True}})
    gates = {g["id"]: g for g in rel["gates"]}
    for gid in ("G1", "G2", "G3", "G4", "G5", "G6", "G9", "G16"):
        assert gates[gid]["status"] == "ok", (gid, gates[gid])
    assert rel["aprovado"] is True, rel["gates"]


@pytest.mark.blender
def test_blender_smart_fit_corpo_glb_com_costura_uv_preserva_clearance(_armor_bundle: dict[str, Any]) -> None:
    """Real-world textured corpo_glb exports split vertices on UV seams; BVH push must preserve outward clearance."""
    uv_partes = _armor_bundle["uv_seamed"]
    for parte, folga in (("peitoral", 0.010), ("calcas", 0.009), ("botas", 0.008), ("luvas", 0.007)):
        assert uv_partes[parte]["min_sd"] >= folga - 0.002, (parte, uv_partes[parte]["min_sd"])
