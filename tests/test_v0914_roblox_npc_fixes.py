"""Independent contract tests (v0.9.14, @pytest.mark.blender) for Roblox NPC fixes:
1. G2 pivot invariance after natural relaxed rest-pose bake (explorador / guarda_atento, base / centro, escala_preservada).
2. G3 UV texel-density spread guard (< 1000x) during head unwrap & priority boost on folded rear bun and ~600x pre-spread.
3. G6 r15@1 UpperArm ownership & deform bounds under heavy head+bun vertex mass (>= 40% verts).
4. r15@1 burly/clad hip (UpperLeg <-> LowerTorso) & shoulder (UpperTorso <-> UpperArm) smooth blending + G16 bounds.
5. 2-ring _suavizar_aneis_juntas isolation, L/R midline barrier, blocked pairs, and aneis=1 compatibility.
6. godot-humanoid@1 Chest / Shoulder.L / Shoulder.R non-regression & deform bounds.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import animacao, config, post, profiles, qc
from forge3d.qc_gates import _avaliar_g2

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"

CORE_R15_LIMB_BONES = (
    "LeftUpperArm",
    "RightUpperArm",
    "LeftLowerArm",
    "RightLowerArm",
    "LeftHand",
    "RightHand",
    "LeftUpperLeg",
    "RightUpperLeg",
    "LeftLowerLeg",
    "RightLowerLeg",
    "LeftFoot",
    "RightFoot",
)
ARM_BONES = ("LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm", "LeftHand", "RightHand")


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 4.2 nao disponivel neste ambiente")
    return blender


_BLENDER_SCRIPT = r'''
import json, math, os, sys, traceback
import bmesh, bpy
from mathutils import Vector

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import autorig, autorig_anim_sockets as aas, postprocess, postprocess_deform
import postprocess_export_pipe as pep, postprocess_normals_uv as pnu, postprocess_scene as ps, postprocess_uv_boost as pub


def _box_verts(bm, center, size):
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = Vector((v.co.x * size[0] + center[0], v.co.y * size[1] + center[1], v.co.z * size[2] + center[2]))


def _seg_verts(bm, p0, p1, w, d):
    p0, p1 = Vector(p0), Vector(p1)
    q = (p1 - p0).normalized().to_track_quat("Z", "Y")
    mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
    for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
        v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid


def build_apose_humanoid(name, arm_deg=44.0, voxel_size=0.036, with_rear_bun=False, folded_bun=False):
    bm = bmesh.new()
    lx = 0.15
    _box_verts(bm, (0.0, 0.0, 0.98), (0.48, 0.24, 0.20))
    _box_verts(bm, (0.0, 0.0, 1.13), (0.38, 0.22, 0.16))
    _box_verts(bm, (0.0, 0.0, 1.39), (0.48, 0.25, 0.40))
    _box_verts(bm, (0.0, 0.0, 1.64), (0.12, 0.12, 0.14))
    _box_verts(bm, (0.0, 0.0, 1.80), (0.22, 0.22, 0.26))
    if with_rear_bun:
        for v in bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.11)["verts"]:
            v.co += Vector((0.0, 0.13, 1.82))

    aa = math.radians(arm_deg)
    for s in (1.0, -1.0):
        _box_verts(bm, (s * lx, 0.04, 0.05), (0.14, 0.26, 0.10))
        _seg_verts(bm, (s * lx, 0.0, 0.10), (s * lx, 0.0, 0.50), 0.13, 0.13)
        _seg_verts(bm, (s * lx, 0.0, 0.46), (s * lx, 0.0, 0.96), 0.17, 0.17)
        sh = Vector((s * 0.29, 0.0, 1.54))
        d_arm = Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        el, wr = sh + d_arm * 0.34, sh + d_arm * 0.64
        _box_verts(bm, (s * 0.31, 0.0, 1.50), (0.16, 0.19, 0.18))
        _seg_verts(bm, sh, el, 0.12, 0.12)
        _seg_verts(bm, el, wr, 0.10, 0.10)
        _seg_verts(bm, wr, wr + d_arm * 0.14, 0.10, 0.06)

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    mod = obj.modifiers.new("VoxelWeld", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel_size
    bpy.ops.object.modifier_apply(modifier=mod.name)

    if folded_bun:
        bm2 = bmesh.new()
        bm2.from_mesh(obj.data)
        zs = [v.co.z for v in bm2.verts]
        z_min, h = min(zs), max(zs) - min(zs)
        z_cut, bun_c = z_min + 0.84 * h, Vector((0.0, 0.12, z_min + 0.90 * h))
        for v in bm2.verts:
            if v.co.z >= z_cut and v.co.y > 0.04:
                dx, dz = v.co.x - bun_c.x, v.co.z - bun_c.z
                ang, rad = math.atan2(dz, dx), math.sqrt(dx * dx + dz * dz)
                fold = 0.032 * math.sin(8.0 * ang) * min(1.0, rad / 0.06)
                pinch = -0.022 if (0.04 < v.co.y < 0.09 and rad > 0.04) else 0.0
                v.co.y += fold + pinch + 0.015 * math.cos(6.0 * ang)
                v.co.x += 0.018 * math.cos(8.0 * ang) * (1.0 if dx >= 0 else -1.0)
        bm2.normal_update()
        bm2.to_mesh(obj.data)
        bm2.free()
        obj.data.update()

    postprocess.reparar_malha(obj)
    return obj


def mesh_aabb_world(obj):
    pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
    xs, ys, zs = [p.x for p in pts], [p.y for p in pts], [p.z for p in pts]
    return {
        "min_x": min(xs), "max_x": max(xs), "min_y": min(ys), "max_y": max(ys),
        "min_z": min(zs), "max_z": max(zs),
        "cx": 0.5 * (min(xs) + max(xs)), "cy": 0.5 * (min(ys) + max(ys)), "cz": 0.5 * (min(zs) + max(zs)),
    }


def dom_name(obj, v, vgs):
    pesos = [(g.weight, vgs[g.group]) for g in v.groups if g.group in vgs and g.weight > 1e-5]
    return max(pesos)[1] if pesos else None


def cluster_centroid_world(obj, indices):
    acc = Vector((0.0, 0.0, 0.0))
    for idx in indices:
        acc += obj.matrix_world @ obj.data.vertices[idx].co
    return acc / max(len(indices), 1)


def bone_head_world(rig, name):
    return rig.matrix_world @ rig.data.bones[name].head_local


def bone_local_point(rig, name, pt_world):
    return rig.data.bones[name].matrix_local.inverted() @ (rig.matrix_world.inverted() @ pt_world)


def run_g2_case(preset, pivot_nome, escala_preservada=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_apose_humanoid(f"g2_{preset}_{pivot_nome}", arm_deg=44.0, voxel_size=0.036)
    rig, _ = autorig.auto_rigar_humanoide(obj, "r15@1", postprocess.criar_armadura)

    perfil = cfg["perfil_roblox"]
    escala_saida = float((perfil.get("unidades") or {}).get("escala_saida", 1.0))
    altura_metros = 1.80
    minimo, maximo = ps.bbox_local()
    altura_atual = maximo.z - minimo.z

    if escala_preservada:
        escala, offset, bruto = 1.0 * escala_saida, Vector((0.55, -0.45, 0.65)), {"escala_preservada": True}
        ps.transformar(escala, offset)
        ps.transformar_armadura(rig, escala, offset)
    else:
        escala = (altura_metros / altura_atual) * escala_saida
        pivo, _ = ps.calcular_pivo(pivot_nome, minimo * escala, maximo * escala, None)
        bruto = {}
        ps.transformar(escala, -pivo)
        ps.transformar_armadura(rig, escala, -pivo)

    bpy.context.view_layer.update()
    vgs = {vg.index: vg.name for vg in obj.vertex_groups}
    clusters = {b: [v.index for v in obj.data.vertices if dom_name(obj, v, vgs) == b] for b in ("Head", "LeftHand", "RightHand")}
    local_before = {b: bone_local_point(rig, b, cluster_centroid_world(obj, clusters[b])) for b in clusters}
    aabb_before = mesh_aabb_world(obj)

    saida_dir = os.path.join(cfg["work"], f"g2_{preset}_{pivot_nome}_{int(escala_preservada)}")
    os.makedirs(saida_dir, exist_ok=True)
    item = {
        "id": f"npc.{preset}.{pivot_nome}", "tipo": "personagem_humanoide", "rota": "mesh",
        "esqueleto": "r15@1", "altura_metros": altura_metros, "pivot": pivot_nome, "postura_preset": preset,
    }
    info_gerada = {}
    pep._pos_escala_rig_e_animacao(
        obj, rig, {}, {}, item, bruto, escala, False, False, 30.0, False,
        info_gerada, pular_reparo_pos_escala=True, perfil=perfil, saida_dir=saida_dir,
    )
    bpy.context.view_layer.update()

    aabb_after = mesh_aabb_world(obj)
    drift, head_offset = {}, {}
    for b in clusters:
        c_pos = cluster_centroid_world(obj, clusters[b])
        drift[b] = float((bone_local_point(rig, b, c_pos) - local_before[b]).length)
        if b == "Head":
            d_head = bone_head_world(rig, b) - c_pos
            head_offset = {"dx": float(abs(d_head.x)), "dy": float(abs(d_head.y))}

    glb_path = os.path.join(saida_dir, "npc.glb")
    postprocess.exportar(glb_path, [obj, rig], True, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    return {
        "cluster_counts": {k: len(v) for k, v in clusters.items()},
        "pose_natural": json.loads(json.dumps(info_gerada.get("pose_natural") or {}, default=str)),
        "aabb_before": aabb_before, "aabb_after": aabb_after,
        "drift": drift, "head_offset": head_offset, "glb_path": glb_path, "item": item,
    }


def measure_uv_metrics(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    uv_lay = bm.loops.layers.uv.active
    if uv_lay is None:
        bm.free()
        return {"has_uv": False}

    collapsed, out_of_range, ratios, n_tris_gt_1e6 = 0, 0, [], 0
    n_tris = len(bm.faces)
    min_u = min_v = float("inf")
    max_u = max_v = float("-inf")
    for f in bm.faces:
        if len(f.loops) != 3:
            continue
        v0, v1, v2 = (lp.vert.co for lp in f.loops)
        area_3d = 0.5 * (v1 - v0).cross(v2 - v0).length
        u0, u1, u2 = (lp[uv_lay].uv for lp in f.loops)
        for u in (u0, u1, u2):
            if math.isfinite(u.x) and math.isfinite(u.y):
                min_u, max_u = min(min_u, u.x), max(max_u, u.x)
                min_v, max_v = min(min_v, u.y), max(max_v, u.y)
            if not math.isfinite(u.x) or not math.isfinite(u.y) or not (-1e-5 <= u.x <= 1.0 + 1e-5 and -1e-5 <= u.y <= 1.0 + 1e-5):
                out_of_range += 1
        area_uv = 0.5 * abs((u1.x - u0.x) * (u2.y - u0.y) - (u2.x - u0.x) * (u1.y - u0.y))
        if area_3d > 1e-10 and area_uv <= 1e-10:
            collapsed += 1
        if area_3d > 1e-6:
            n_tris_gt_1e6 += 1
            ratios.append(area_uv / area_3d)

    bm.free()
    min_r, max_r = (min(ratios), max(ratios)) if ratios else (0.0, 0.0)
    return {
        "has_uv": True, "n_tris": int(n_tris), "n_tris_gt_1e6": int(n_tris_gt_1e6),
        "collapsed": int(collapsed), "out_of_range": int(out_of_range),
        "uv_bounds": [float(min_u), float(max_u), float(min_v), float(max_v)],
        "overlapping": bool(pub.tem_uv_sobreposta(obj)),
        "spread": float(max_r / min_r) if min_r > 0.0 else float("inf"),
    }


def run_g3_bun_cases():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_apose_humanoid("g3_folded_bun_auto", arm_deg=44.0, voxel_size=0.026, with_rear_bun=True, folded_bun=True)
    zs = [v.co.z for v in obj.data.vertices]
    z_min, h = min(zs), max(zs) - min(zs)
    n_bun = sum(1 for v in obj.data.vertices if v.co.z >= z_min + 0.84 * h and v.co.y > 0.05)
    n_face = sum(1 for v in obj.data.vertices if v.co.z >= z_min + 0.84 * h and v.co.y < -0.05)
    pnu.desdobrar_uv(obj, eh_organico=True)
    auto_metrics = measure_uv_metrics(obj)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj2 = build_apose_humanoid("g3_folded_bun_seq", arm_deg=44.0, voxel_size=0.026, with_rear_bun=True, folded_bun=True)
    if not obj2.data.uv_layers:
        obj2.data.uv_layers.new(name="UVMap")
    bpy.context.view_layer.objects.active = obj2
    obj2.select_set(True)
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.004)
    bpy.ops.uv.average_islands_scale()
    bpy.ops.object.mode_set(mode="OBJECT")
    pub.unificar_ilha_uv_rosto_cabeca(obj2, margem=0.004)
    pub.aplicar_prioridade_uv_cabeca(obj2, fator=1.50)
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(margin=0.004)
    bpy.ops.object.mode_set(mode="OBJECT")
    return {"n_bun_verts": int(n_bun), "n_face_verts": int(n_face), "auto": auto_metrics, "seq": measure_uv_metrics(obj2)}


def _add_box_uv(bm, center, size, subdivs, uv_origin, uv_scale, tiles, gap_frac=0.0):
    sx, sy, sz = size
    cx, cy, cz = center
    hx, hy, hz = 0.5 * sx, 0.5 * sy, 0.5 * sz
    bm_box = bmesh.new()
    box_uv = bm_box.loops.layers.uv.new("UVMap")
    bmesh.ops.create_cube(bm_box, size=1.0)
    for v in bm_box.verts:
        v.co = Vector((v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz))
    bmesh.ops.subdivide_edges(bm_box, edges=list(bm_box.edges), cuts=subdivs, use_grid_fill=True)
    bm_box.normal_update()

    gap = gap_frac * max(sx, sy, sz)
    col_step = (max(sx, sy) + gap) * uv_scale
    row_step = (max(sy, sz) + gap) * uv_scale
    u0, v0 = uv_origin

    # Map each of the 6 axis normals to (col, row, local_u_fn, local_v_fn) uniformly
    axes = {
        "+x": lambda c: (c.y - (cy - hy), c.z - (cz - hz)),
        "-x": lambda c: ((cy + hy) - c.y if gap_frac == 0.0 else c.y - (cy - hy), c.z - (cz - hz)),
        "+y": lambda c: ((cx + hx) - c.x if gap_frac == 0.0 else c.x - (cx - hx), c.z - (cz - hz)),
        "-y": lambda c: (c.x - (cx - hx), c.z - (cz - hz)),
        "+z": lambda c: (c.x - (cx - hx), c.y - (cy - hy)),
        "-z": lambda c: (c.x - (cx - hx), (cy + hy) - c.y if gap_frac == 0.0 else c.y - (cy - hy)),
    }
    for f in bm_box.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        key = (("+x" if n.x >= 0 else "-x") if ax >= ay and ax >= az else (("+y" if n.y >= 0 else "-y") if ay >= ax and ay >= az else ("+z" if n.z >= 0 else "-z")))
        col, row = tiles[key]
        proj = axes[key]
        for lp in f.loops:
            pu, pv = proj(lp.vert.co)
            lp[box_uv].uv = (u0 + col * col_step + pu * uv_scale, v0 + row * row_step + pv * uv_scale)

    tmp_me = bpy.data.meshes.new("_tmp_box_uv")
    bm_box.to_mesh(tmp_me)
    bm_box.free()
    bm.from_mesh(tmp_me)
    bpy.data.meshes.remove(tmp_me)


def run_g3_600x_edge_case():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm = bmesh.new()
    bm.loops.layers.uv.new("UVMap")
    k_body = 0.024
    body_tiles = {"+x": (0, 0), "-x": (1, 0), "+y": (2, 0), "-y": (0, 1), "+z": (1, 1), "-z": (2, 1)}
    head_tiles = {"-x": (0, 1), "-y": (1, 1), "+x": (2, 1), "+y": (3, 1), "+z": (1, 2), "-z": (1, 0)}
    _add_box_uv(bm, (0.0, 0.0, 0.60), (0.30, 0.30, 1.20), 5, (0.89, 0.89), k_body, body_tiles, gap_frac=0.04)
    _add_box_uv(bm, (0.0, 0.0, 1.70), (0.20, 0.20, 0.20), 6, (0.20, 0.25), math.sqrt(600.0) * k_body, head_tiles)
    bm.normal_update()
    me = bpy.data.meshes.new("g3_600x")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new("g3_600x", me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    pre = measure_uv_metrics(obj)
    boost_info = pub.aplicar_prioridade_uv_cabeca(obj, fator=1.50)
    return {
        "n_polys": len(obj.data.polygons), "pre": pre, "post": measure_uv_metrics(obj),
        "boost_info": json.loads(json.dumps(boost_info, default=str)),
    }


def count_connected_components(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    seen, comps = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        comps += 1
        stack = [v]
        seen.add(v.index)
        while stack:
            cur = stack.pop()
            for e in cur.link_edges:
                nb = e.other_vert(cur)
                if nb.index not in seen:
                    seen.add(nb.index)
                    stack.append(nb)
    bm.free()
    return comps


def run_g6_heavy_head():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_apose_humanoid("g6_heavy_head", arm_deg=44.0, voxel_size=0.032, with_rear_bun=True, folded_bun=False)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    zs = [v.co.z for v in bm.verts]
    z_head_cut = min(zs) + 0.82 * (max(zs) - min(zs))
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if all(v.co.z >= z_head_cut for v in e.verts)], cuts=2, use_grid_fill=True)
    if sum(1 for v in bm.verts if v.co.z >= z_head_cut) / max(len(bm.verts), 1) < 0.45:
        bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if all(v.co.z >= z_head_cut for v in e.verts)], cuts=1, use_grid_fill=True)
    bm.normal_update()
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    postprocess.reparar_malha(obj)

    n_comps = count_connected_components(obj)
    zs = [v.co.z for v in obj.data.vertices]
    z_min, h = min(zs), max(zs) - min(zs)
    total_verts = len(obj.data.vertices)
    head_bun_share = sum(1 for v in obj.data.vertices if v.co.z >= z_min + 0.82 * h) / max(total_verts, 1)

    rig, _ = autorig.auto_rigar_humanoide(obj, "r15@1", postprocess.criar_armadura)
    ger = aas.aplicar_animacoes_multi(rig, cfg["clipes_g6"])
    deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

    vgs = {vg.index: vg.name for vg in obj.vertex_groups}
    vg_by_name = {vg.name: vg.index for vg in obj.vertex_groups}
    dom_counts = {b.name: 0 for b in rig.data.bones}
    for v in obj.data.vertices:
        d = dom_name(obj, v, vgs)
        if d is not None:
            dom_counts[d] = dom_counts.get(d, 0) + 1

    z_shoulder = 0.5 * (bone_head_world(rig, "LeftUpperArm").z + bone_head_world(rig, "RightUpperArm").z)
    z_head_bone = bone_head_world(rig, "Head").z
    arm_vg_idxs = {vg_by_name[n] for n in cfg["arm_bones"] if n in vg_by_name}
    midline_weights, neck_count = [], 0
    for v in obj.data.vertices:
        if abs(v.co.x) <= 0.04 * h and v.co.z > z_shoulder:
            midline_weights.append(float(sum(g.weight for g in v.groups if g.group in arm_vg_idxs)))
            if v.co.z <= z_head_bone:
                neck_count += 1

    return {
        "n_comps": int(n_comps), "total_verts": int(total_verts), "head_bun_share": float(head_bun_share),
        "dom_counts": dom_counts, "n_midline_verts": len(midline_weights), "neck_midline_count": int(neck_count),
        "max_midline_arm_weight": max(midline_weights) if midline_weights else 0.0,
        "max_stretch": float(deform["max_stretch"]) if deform else 999.0,
    }


def build_burly_apose_humanoid(name, arm_deg=44.0, voxel_size=0.034, clad=False):
    bm = bmesh.new()
    lx = 0.17
    _box_verts(bm, (0.0, 0.0, 0.98), (0.58, 0.30, 0.22))
    _box_verts(bm, (0.0, 0.0, 1.14), (0.48, 0.28, 0.18))
    _box_verts(bm, (0.0, 0.0, 1.40), (0.62, 0.32, 0.42))
    _box_verts(bm, (0.0, 0.0, 1.66), (0.13, 0.13, 0.14))
    _box_verts(bm, (0.0, 0.0, 1.82), (0.23, 0.23, 0.26))
    if clad:
        _box_verts(bm, (0.0, 0.0, 1.00), (0.62, 0.32, 0.12))

    aa = math.radians(arm_deg)
    for s in (1.0, -1.0):
        _box_verts(bm, (s * lx, 0.04, 0.05), (0.16, 0.28, 0.10))
        _seg_verts(bm, (s * lx, 0.0, 0.10), (s * lx, 0.0, 0.50), 0.15, 0.15)
        _seg_verts(bm, (s * lx, 0.0, 0.46), (s * lx, 0.0, 0.97), 0.23, 0.23)
        sh = Vector((s * 0.35, 0.0, 1.54))
        d_arm = Vector((s * math.sin(aa), 0.0, -math.cos(aa)))
        el, wr = sh + d_arm * 0.34, sh + d_arm * 0.64
        _box_verts(bm, (s * 0.36, 0.0, 1.50), (0.20, 0.22, 0.20))
        if clad:
            _box_verts(bm, (s * 0.34, 0.0, 1.57), (0.20, 0.24, 0.14))
        _seg_verts(bm, sh, el, 0.15, 0.15)
        _seg_verts(bm, el, wr, 0.12, 0.12)
        _seg_verts(bm, wr, wr + d_arm * 0.14, 0.11, 0.07)

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    mod = obj.modifiers.new("VoxelWeld", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel_size
    bpy.ops.object.modifier_apply(modifier=mod.name)
    postprocess.reparar_malha(obj)
    return obj


def _weight_lookup(obj):
    vgs = {vg.index: vg.name for vg in obj.vertex_groups}
    wmap = []
    for v in obj.data.vertices:
        d = {}
        for g in v.groups:
            n = vgs.get(g.group)
            if n and g.weight > 1e-6:
                d[n] = float(g.weight)
        wmap.append(d)
    return vgs, wmap


def _measure_transition(obj, wmap, bone_a, bones_b, region_pred):
    bset = set(bones_b)
    all_bones = {bone_a} | bset
    verts = obj.data.vertices
    in_reg = [region_pred(v.co) for v in verts]
    n_reg = sum(1 for flag in in_reg if flag)
    n_overlap = 0
    for idx, flag in enumerate(in_reg):
        if not flag:
            continue
        wa = wmap[idx].get(bone_a, 0.0)
        wb = sum(wmap[idx].get(b, 0.0) for b in bset)
        if wa >= 0.08 and wb >= 0.08:
            n_overlap += 1

    max_jump_a, max_jump_b, n_edges_checked, n_binary_cliffs = 0.0, 0.0, 0, 0
    for e in obj.data.edges:
        i, j = e.vertices[0], e.vertices[1]
        if not (in_reg[i] and in_reg[j]):
            continue
        wi, wj = wmap[i], wmap[j]
        wa_i, wa_j = wi.get(bone_a, 0.0), wj.get(bone_a, 0.0)
        wb_i = sum(wi.get(b, 0.0) for b in bset)
        wb_j = sum(wj.get(b, 0.0) for b in bset)
        if wa_i + wb_i < 0.50 or wa_j + wb_j < 0.50:
            continue
        n_edges_checked += 1
        max_jump_a = max(max_jump_a, abs(wa_i - wa_j))
        max_jump_b = max(max_jump_b, abs(wb_i - wb_j))
        if (wa_i >= 0.90 and wb_j >= 0.90) or (wb_i >= 0.90 and wa_j >= 0.90):
            n_binary_cliffs += 1

    return {
        "n_reg": int(n_reg),
        "n_overlap": int(n_overlap),
        "n_edges": int(n_edges_checked),
        "max_jump_a": float(max_jump_a),
        "max_jump_b": float(max_jump_b),
        "n_binary_cliffs": int(n_binary_cliffs),
    }


def run_burly_r15_case(clad=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_burly_apose_humanoid(f"burly_r15_{int(clad)}", arm_deg=44.0, voxel_size=0.034, clad=clad)
    rig, grupos = autorig.auto_rigar_humanoide(obj, "r15@1", postprocess.criar_armadura)

    perfil = cfg["perfil_roblox"]
    escala_saida = float((perfil.get("unidades") or {}).get("escala_saida", 1.0))
    minimo, maximo = ps.bbox_local()
    escala = (1.80 / (maximo.z - minimo.z)) * escala_saida
    pivo, _ = ps.calcular_pivo("base", minimo * escala, maximo * escala, None)
    ps.transformar(escala, -pivo)
    ps.transformar_armadura(rig, escala, -pivo)
    bpy.context.view_layer.update()

    m = autorig.estimar_marcos(obj)
    lim = autorig._limites_anatomicos(m, tem_neck=False)
    h = lim["h"]
    bracos_baixos = (
        m["braco_L"]["tip"].z < m["shoulder_z"] - 0.12 * h
        or m["braco_R"]["tip"].z < m["shoulder_z"] - 0.12 * h
    )
    seed_checks = {
        "above_near": bool(autorig._osso_permitido_semente(
            "LeftUpperLeg", Vector((m["leg_x_L"], m["cy"], m["leg_top_z"] + 0.025 * h)), m, bracos_baixos, tem_neck=False, lim=lim
        )),
        "above_far": bool(autorig._osso_permitido_semente(
            "LeftUpperLeg", Vector((m["leg_x_L"], m["cy"], m["leg_top_z"] + 0.06 * h)), m, bracos_baixos, tem_neck=False, lim=lim
        )),
        "below_ok": bool(autorig._osso_permitido_semente(
            "LeftUpperLeg", Vector((m["leg_x_L"], m["cy"], m["leg_top_z"] - 0.03 * h)), m, bracos_baixos, tem_neck=False, lim=lim
        )),
    }

    saida_dir = os.path.join(cfg["work"], f"burly_r15_{int(clad)}")
    os.makedirs(saida_dir, exist_ok=True)
    item = {
        "id": f"npc.burly.{int(clad)}", "tipo": "personagem_humanoide", "rota": "mesh",
        "esqueleto": "r15@1", "altura_metros": 1.80, "pivot": "base", "postura_preset": "guarda_atento",
    }
    info_gerada = {}
    ger, _ = pep._pos_escala_rig_e_animacao(
        obj, rig, grupos, {"clipes": cfg["clipes_g6"]}, item, {}, escala, False, False, 30.0, False,
        info_gerada, pular_reparo_pos_escala=True, perfil=perfil, saida_dir=saida_dir,
    )
    bpy.context.view_layer.update()
    deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

    _, wmap = _weight_lookup(obj)
    hip_z = lim["leg_z_max"]
    hip_l = _measure_transition(
        obj, wmap, "LowerTorso", ("LeftUpperLeg",),
        lambda co: (hip_z - 0.10 * h <= co.z <= hip_z + 0.10 * h) and co.x <= 0.02 * h,
    )
    hip_r = _measure_transition(
        obj, wmap, "LowerTorso", ("RightUpperLeg",),
        lambda co: (hip_z - 0.10 * h <= co.z <= hip_z + 0.10 * h) and co.x >= -0.02 * h,
    )
    sh_z_lo = lim["arm_z_cut_lo"] - 0.02 * h
    x_lo = max(0.03 * h, lim["ombro_min_x"] - 0.04 * h)
    x_hi = lim["tronco_max_x"] + 0.06 * h
    sh_l = _measure_transition(
        obj, wmap, "UpperTorso", ("LeftUpperArm",),
        lambda co: co.z >= sh_z_lo and (-x_hi <= co.x <= -x_lo),
    )
    sh_r = _measure_transition(
        obj, wmap, "UpperTorso", ("RightUpperArm",),
        lambda co: co.z >= sh_z_lo and (x_lo <= co.x <= x_hi),
    )

    return {
        "pose_natural": json.loads(json.dumps(info_gerada.get("pose_natural") or {}, default=str)),
        "deform": deform,
        "seed_checks": seed_checks,
        "hip_l": hip_l, "hip_r": hip_r, "sh_l": sh_l, "sh_r": sh_r,
    }


def run_aneis_juntas_contract():
    import autorig_grafo as ag

    ossos_r15 = [
        {"nome": "HumanoidRootPart", "pai": None},
        {"nome": "LowerTorso", "pai": "HumanoidRootPart"},
        {"nome": "UpperTorso", "pai": "LowerTorso"},
        {"nome": "Head", "pai": "UpperTorso"},
        {"nome": "LeftUpperArm", "pai": "UpperTorso"},
        {"nome": "RightUpperArm", "pai": "UpperTorso"},
    ]
    # 0-1-2-3-4-5: chain across UpperTorso (0,1,2) <-> LeftUpperArm (3,4,5)
    # 6 (x=-0.02 UpperTorso) - 7 (x=+0.02 UpperTorso) - 8 (x=+0.20 RightUpperArm), 6 - 9 (x=-0.20 LeftUpperArm)
    # 10 (UpperTorso) - 11 (Head) blocked pair
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 4), (4, 5),
        (6, 7), (7, 8), (6, 9),
        (10, 11),
    ]
    xs = [-0.05, -0.08, -0.11, -0.14, -0.17, -0.20, -0.02, 0.02, 0.20, -0.20, 0.0, 0.0]
    adj = [[] for _ in range(len(xs))]
    for a, b in edges:
        adj[a].append((b, 0.03))
        adj[b].append((a, 0.03))

    def base_pesos():
        p = {
            0: [("UpperTorso", 1.0)], 1: [("UpperTorso", 1.0)], 2: [("UpperTorso", 1.0)],
            3: [("LeftUpperArm", 1.0)], 4: [("LeftUpperArm", 1.0)], 5: [("LeftUpperArm", 1.0)],
            6: [("UpperTorso", 1.0)], 7: [("UpperTorso", 1.0)],
            8: [("RightUpperArm", 1.0)], 9: [("LeftUpperArm", 1.0)],
            10: [("UpperTorso", 1.0)], 11: [("Head", 1.0)],
        }
        return {k: list(v) for k, v in p.items()}

    def perm_fn(nome, vi):
        vx = xs[vi]
        if nome == "LeftUpperArm":
            return vx < -0.03
        if nome == "RightUpperArm":
            return vx > 0.03
        return True

    bloq = {frozenset(("UpperTorso", "Head")), frozenset(("Chest", "Head"))}
    p_a1 = base_pesos()
    ag._suavizar_aneis_juntas(adj, p_a1, ossos_r15, permitido_fn=perm_fn, passos=4, alpha=0.35, pares_bloqueados=bloq)

    p_a2 = base_pesos()
    ag._suavizar_aneis_juntas(adj, p_a2, ossos_r15, permitido_fn=perm_fn, passos=4, alpha=0.35, pares_bloqueados=bloq, aneis=2)

    ossos_godot = [
        {"nome": "Root", "pai": None},
        {"nome": "Chest", "pai": "Root"},
        {"nome": "Head", "pai": "Chest"},
        {"nome": "Shoulder.L", "pai": "Chest"},
    ]
    adj_g = [[(1, 0.03), (2, 0.03)], [(0, 0.03)], [(0, 0.03)]]
    p_g = {0: [("Chest", 1.0)], 1: [("Head", 1.0)], 2: [("Shoulder.L", 1.0)]}
    ag._suavizar_aneis_juntas(adj_g, p_g, ossos_godot, passos=4, alpha=0.35, pares_bloqueados=bloq, aneis=2)

    return {
        "a1": {str(k): dict(v) for k, v in p_a1.items()},
        "a2": {str(k): dict(v) for k, v in p_a2.items()},
        "godot_chest_head": {str(k): dict(v) for k, v in p_g.items()},
    }


def run_godot_non_regression():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = build_burly_apose_humanoid("godot_burly", arm_deg=44.0, voxel_size=0.034, clad=False)
    rig, _ = autorig.auto_rigar_humanoide(obj, "godot-humanoid@1", postprocess.criar_armadura)
    ger = aas.aplicar_animacoes_multi(rig, cfg["clipes_godot"])
    deform = postprocess_deform.medir_deformacao_animacao(obj, rig, ger)

    vgs, wmap = _weight_lookup(obj)
    dom_counts = {b.name: 0 for b in rig.data.bones}
    for v in obj.data.vertices:
        d = dom_name(obj, v, vgs)
        if d is not None:
            dom_counts[d] = dom_counts.get(d, 0) + 1

    m = autorig.estimar_marcos(obj)
    lim = autorig._limites_anatomicos(m, tem_neck=True)
    h, x_tol = lim["h"], lim["x_tol"]

    wrong_side_l = sum(1 for v in obj.data.vertices if v.co.x > x_tol and (dom_name(obj, v, vgs) or "").endswith(".L"))
    wrong_side_r = sum(1 for v in obj.data.vertices if v.co.x < -x_tol and (dom_name(obj, v, vgs) or "").endswith(".R"))

    arm_set = {"Shoulder.L", "Shoulder.R", "UpperArm.L", "UpperArm.R", "LowerArm.L", "LowerArm.R", "Hand.L", "Hand.R"}
    z_sh = 0.5 * (bone_head_world(rig, "UpperArm.L").z + bone_head_world(rig, "UpperArm.R").z)
    midline_arm = [
        sum(w for n, w in wmap[v.index].items() if n in arm_set)
        for v in obj.data.vertices
        if abs(v.co.x) <= 0.04 * h and v.co.z > z_sh
    ]

    sh_z_lo = lim["arm_z_cut_lo"] - 0.02 * h
    x_lo = max(0.03 * h, lim["ombro_min_x"] - 0.04 * h)
    x_hi = lim["tronco_max_x"] + 0.06 * h
    chest_sh_l = _measure_transition(
        obj, wmap, "Chest", ("Shoulder.L", "UpperArm.L"),
        lambda co: co.z >= sh_z_lo and (-x_hi <= co.x <= -x_lo),
    )
    chest_sh_r = _measure_transition(
        obj, wmap, "Chest", ("Shoulder.R", "UpperArm.R"),
        lambda co: co.z >= sh_z_lo and (x_lo <= co.x <= x_hi),
    )

    return {
        "total_verts": len(obj.data.vertices),
        "vg_names": sorted(vgs.values()),
        "bone_names": sorted(b.name for b in rig.data.bones),
        "dom_counts": dom_counts,
        "wrong_side_l": int(wrong_side_l),
        "wrong_side_r": int(wrong_side_r),
        "max_midline_arm_weight": max(midline_arm) if midline_arm else 0.0,
        "chest_sh_l": chest_sh_l,
        "chest_sh_r": chest_sh_r,
        "deform": deform,
    }


out = {}
for nome, fn in (
    ("g2_explorador_base", lambda: run_g2_case("explorador", "base", False)),
    ("g2_explorador_centro", lambda: run_g2_case("explorador", "centro", False)),
    ("g2_guarda_base", lambda: run_g2_case("guarda_atento", "base", False)),
    ("g2_guarda_centro", lambda: run_g2_case("guarda_atento", "centro", False)),
    ("g2_escala_preservada", lambda: run_g2_case("explorador", "base", True)),
    ("g3_bun", run_g3_bun_cases),
    ("g3_600x", run_g3_600x_edge_case),
    ("g6_heavy_head", run_g6_heavy_head),
    ("burly_r15", lambda: run_burly_r15_case(False)),
    ("clad_r15", lambda: run_burly_r15_case(True)),
    ("aneis_juntas", run_aneis_juntas_contract),
    ("godot_non_reg", run_godot_non_regression),
):
    try:
        out[nome] = fn()
    except Exception:
        out[nome] = {"erro": traceback.format_exc()}
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out, default=str))
'''


@pytest.fixture(scope="module")
def _bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    work = tmp_path_factory.mktemp("v0914_roblox_npc_fixes")
    perfil_roblox = profiles.carregar("roblox-aa-80")
    perfil_godot = profiles.carregar("godot4")
    cfg = {
        "blender_dir": str(_BLENDER_DIR),
        "work": str(work),
        "out_json": str(work / "out.json"),
        "perfil_roblox": perfil_roblox,
        "clipes_g6": animacao.clipes(perfil_roblox, "r15@1", ["idle", "walk", "cast", "jump", "attack", "block"]),
        "clipes_godot": animacao.clipes(perfil_godot, "godot-humanoid@1", ["idle", "walk", "cast", "jump", "attack", "block"]),
        "arm_bones": list(ARM_BONES),
    }
    (work / "cfg.json").write_text(json.dumps(cfg, default=str), encoding="utf-8")
    (work / "run.py").write_text(_BLENDER_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(work / "run.py"),
            "--",
            str(work / "cfg.json"),
        ],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert proc.returncode == 0, (
        f"Blender v0.9.14 falhou:\nSTDOUT={proc.stdout[-3000:]}\nSTDERR={proc.stderr[-3000:]}"
    )
    return json.loads((work / "out.json").read_text(encoding="utf-8"))


def _cena(bundle: dict[str, Any], nome: str) -> dict[str, Any]:
    dados = bundle[nome]
    assert "erro" not in dados, f"cenario '{nome}' falhou no Blender:\n{dados.get('erro')}"
    return dados


@pytest.mark.blender
@pytest.mark.parametrize(
    ("cenario", "pivot_nome"),
    [
        ("g2_explorador_base", "base"),
        ("g2_explorador_centro", "centro"),
        ("g2_guarda_base", "base"),
        ("g2_guarda_centro", "centro"),
    ],
)
def test_g2_pivot_invariance_after_natural_relaxed_rest_bake(
    _bundle: dict[str, Any], cenario: str, pivot_nome: str
) -> None:
    c = _cena(_bundle, cenario)
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]
    for bname, cnt in c["cluster_counts"].items():
        assert cnt >= 5, f"cluster {bname} muito pequeno para verificacao: {cnt}"

    ab = c["aabb_after"]
    assert abs(ab["cx"]) <= 1e-4, f"{cenario}: AABB cx={ab['cx']}"
    assert abs(ab["cy"]) <= 1e-4, f"{cenario}: AABB cy={ab['cy']}"
    if pivot_nome == "base":
        assert abs(ab["min_z"]) <= 1e-4, f"{cenario}: AABB min_z={ab['min_z']}"
    else:
        assert abs(ab["cz"]) <= 1e-4, f"{cenario}: AABB cz={ab['cz']}"

    for bname in ("Head", "LeftHand", "RightHand"):
        assert c["drift"][bname] <= 0.08, f"{cenario}: drift {bname}={c['drift'][bname]}"
    assert c["head_offset"]["dx"] <= 0.08 and c["head_offset"]["dy"] <= 0.08, c["head_offset"]

    perfil = profiles.carregar("roblox-aa-80")
    escala = qc.escala_do_perfil(perfil)
    gltf, binario = qc.ler_glb_bin(Path(c["glb_path"]))
    info_glb = qc.analisar(gltf, binario)
    g2_gate, _ = _avaliar_g2(gltf, binario, c["item"], perfil, info_glb, {"bbox_m": info_glb["bbox_m"]}, escala, True)
    assert g2_gate["status"] == "ok", g2_gate


@pytest.mark.blender
def test_g2_escala_preservada_does_not_shift_pivot(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g2_escala_preservada")
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]
    bb, ab = c["aabb_before"], c["aabb_after"]
    assert abs(ab["min_z"] - bb["min_z"]) <= 0.02 and ab["min_z"] > 0.40, (bb, ab)
    assert abs(ab["cx"] - bb["cx"]) <= 0.15 and ab["cx"] > 0.30, (bb, ab)
    assert abs(ab["cy"] - bb["cy"]) <= 0.15 and ab["cy"] < -0.25, (bb, ab)
    for bname in ("Head", "LeftHand", "RightHand"):
        assert c["drift"][bname] <= 0.08, f"drift {bname}={c['drift'][bname]}"


@pytest.mark.blender
@pytest.mark.parametrize("modo", ["auto", "seq"])
def test_g3_uv_texel_density_guard_folded_rear_bun(_bundle: dict[str, Any], modo: str) -> None:
    c = _cena(_bundle, "g3_bun")
    assert c["n_bun_verts"] >= 30 and c["n_face_verts"] >= 30, c
    m = c[modo]
    assert m["has_uv"] is True
    assert m["n_tris"] >= 600 and m["n_tris_gt_1e6"] >= 600, m
    assert m["collapsed"] == 0 and m["out_of_range"] == 0 and m["overlapping"] is False, m
    assert m["spread"] < 1000.0, m


@pytest.mark.blender
def test_g3_uv_texel_density_guard_pre_boost_600x_edge_case(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g3_600x")
    assert c["n_polys"] >= 400
    pre, post_m = c["pre"], c["post"]
    assert pre["collapsed"] == 0 and pre["out_of_range"] == 0 and pre["overlapping"] is False, pre
    assert 500.0 <= pre["spread"] <= 700.0, f"pre-boost spread inesperado: {pre['spread']}"
    assert post_m["collapsed"] == 0 and post_m["out_of_range"] == 0 and post_m["overlapping"] is False, post_m
    assert post_m["spread"] < 1000.0, post_m


@pytest.mark.blender
def test_g6_r15_limb_ownership_and_deform_with_heavy_head_mass(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g6_heavy_head")
    assert c["n_comps"] == 1, f"malha nao esta em superficie unica conectada: {c['n_comps']}"
    assert c["head_bun_share"] >= 0.40, f"cabeca+coque < 40% dos vertices: {c['head_bun_share']:.3f}"

    total = c["total_verts"]
    min_required = 0.008 * total
    dom = c["dom_counts"]
    for bname in CORE_R15_LIMB_BONES:
        assert dom.get(bname, 0) >= min_required, (
            f"osso {bname} tem {dom.get(bname, 0)}/{total} verts dominantes (< 0.8% = {min_required:.1f})"
        )

    assert c["n_midline_verts"] >= 10 and c["neck_midline_count"] >= 5, c
    assert c["max_midline_arm_weight"] <= 0.05, c
    assert c["max_stretch"] <= 8.5, f"max_stretch={c['max_stretch']}"


@pytest.mark.blender
def test_r15_burly_hip_transition_smoothness_and_seed_guard(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "burly_r15")
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]

    sc = c["seed_checks"]
    assert sc["above_near"] is False, f"semente LeftUpperLeg aceitou acima de leg_top_z+0.02h: {sc}"
    assert sc["above_far"] is False, f"semente LeftUpperLeg aceitou muito acima do quadril: {sc}"
    assert sc["below_ok"] is True, f"semente LeftUpperLeg rejeitou coxa valida: {sc}"

    for lado in ("hip_l", "hip_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 20 and tr["n_edges"] >= 15, f"{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{lado} sem sobreposicao suave LowerTorso<->UpperLeg: {tr}"
        assert tr["n_binary_cliffs"] == 0, f"{lado} tem degrau binario 0->1: {tr}"
        assert tr["max_jump_a"] <= 0.70, f"{lado} salto LowerTorso={tr['max_jump_a']:.3f}: {tr}"
        assert tr["max_jump_b"] <= 0.70, f"{lado} salto UpperLeg={tr['max_jump_b']:.3f}: {tr}"


@pytest.mark.blender
@pytest.mark.parametrize("cenario", ["burly_r15", "clad_r15"])
def test_r15_burly_clad_shoulder_transition_and_g16(_bundle: dict[str, Any], cenario: str) -> None:
    c = _cena(_bundle, cenario)
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]

    for lado in ("sh_l", "sh_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 20 and tr["n_edges"] >= 15, f"{cenario}.{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{cenario}.{lado} sem sobreposicao suave UpperTorso<->UpperArm: {tr}"
        assert tr["n_binary_cliffs"] == 0, f"{cenario}.{lado} tem degrau binario 0->1: {tr}"
        assert tr["max_jump_a"] <= 0.75, f"{cenario}.{lado} salto UpperTorso={tr['max_jump_a']:.3f}: {tr}"
        assert tr["max_jump_b"] <= 0.75, f"{cenario}.{lado} salto UpperArm={tr['max_jump_b']:.3f}: {tr}"

    df = c["deform"]
    assert df is not None and df["arestas_avaliadas"] >= 500, df
    assert df["max_stretch"] <= 8.5, f"{cenario}: G16 max_stretch={df['max_stretch']}"
    assert df["frac_gt_20"] <= 0.01, f"{cenario}: G16 frac_gt_20={df['frac_gt_20']}"
    assert df["frac_gt_30"] <= 0.0025, f"{cenario}: G16 frac_gt_30={df['frac_gt_30']}"


@pytest.mark.blender
def test_suavizar_aneis_juntas_2ring_isolation_and_blocked_pairs(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "aneis_juntas")
    a1, a2 = c["a1"], c["a2"]

    # Default aneis=1: ring 1 (1, 4) receives neighbor weight, ring 2 (0, 5) stays untouched at 1.0
    assert a1["1"].get("LeftUpperArm", 0.0) > 0.01, a1["1"]
    assert a1["4"].get("UpperTorso", 0.0) > 0.01, a1["4"]
    assert a1["0"].get("LeftUpperArm", 0.0) == 0.0 and a1["0"].get("UpperTorso", 0.0) == pytest.approx(1.0), a1["0"]
    assert a1["5"].get("UpperTorso", 0.0) == 0.0 and a1["5"].get("LeftUpperArm", 0.0) == pytest.approx(1.0), a1["5"]

    # aneis=2: ring 2 (0, 5) receives smooth cross-joint bleed while keeping L/R & blocked-pair isolation
    assert a2["0"].get("LeftUpperArm", 0.0) > 0.005, a2["0"]
    assert a2["5"].get("UpperTorso", 0.0) > 0.005, a2["5"]

    # Midline L/R barrier enforced by permitido_fn even across 2 rings
    assert a2["6"].get("RightUpperArm", 0.0) == 0.0, f"v6 (-X) recebeu RightUpperArm: {a2['6']}"
    assert a2["7"].get("LeftUpperArm", 0.0) == 0.0, f"v7 (+X) recebeu LeftUpperArm: {a2['7']}"

    # Blocked pairs UpperTorso <-> Head and Chest <-> Head never cross-bleed
    assert a2["10"].get("Head", 0.0) == 0.0 and a2["11"].get("UpperTorso", 0.0) == 0.0, (a2["10"], a2["11"])
    gh = c["godot_chest_head"]
    assert gh["0"].get("Head", 0.0) == 0.0 and gh["1"].get("Chest", 0.0) == 0.0, gh
    assert gh["0"].get("Shoulder.L", 0.0) > 0.05, gh["0"]


@pytest.mark.blender
def test_godot_humanoid_chest_shoulder_non_regression(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "godot_non_reg")
    r15_only = {"LowerTorso", "UpperTorso", "LeftUpperArm", "RightUpperArm", "LeftUpperLeg", "RightUpperLeg"}
    assert not (set(c["vg_names"]) & r15_only), f"vazamento R15 em godot-humanoid@1: {c['vg_names']}"
    assert not (set(c["bone_names"]) & r15_only), f"ossos R15 em godot-humanoid@1: {c['bone_names']}"

    total = c["total_verts"]
    dom = c["dom_counts"]
    for bname in ("Chest", "Shoulder.L", "Shoulder.R", "UpperArm.L", "UpperArm.R", "UpperLeg.L", "UpperLeg.R"):
        assert dom.get(bname, 0) >= 0.005 * total, f"{bname} com poucos vertices ({dom.get(bname, 0)}/{total})"

    assert c["wrong_side_l"] == 0 and c["wrong_side_r"] == 0, c
    assert c["max_midline_arm_weight"] <= 0.05, c

    for lado in ("chest_sh_l", "chest_sh_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 15 and tr["n_binary_cliffs"] == 0, f"{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{lado} sem sobreposicao Chest<->Shoulder/Arm: {tr}"

    df = c["deform"]
    assert df is not None and df["arestas_avaliadas"] >= 500, df
    assert df["max_stretch"] <= 8.5, f"godot G16 max_stretch={df['max_stretch']}"
    assert df["frac_gt_20"] <= 0.01, f"godot G16 frac_gt_20={df['frac_gt_20']}"
    assert df["frac_gt_30"] <= 0.0025, f"godot G16 frac_gt_30={df['frac_gt_30']}"
