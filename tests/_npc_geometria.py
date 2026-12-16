import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

import autorig
import postprocess
import postprocess_export_pipe as pep
import postprocess_normals_uv as pnu
import postprocess_scene as ps
import postprocess_uv_boost as pub


cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())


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
