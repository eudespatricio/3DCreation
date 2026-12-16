import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

import autorig
import autorig_anim_sockets as aas
import postprocess
import postprocess_deform
import postprocess_export_pipe as pep
import postprocess_scene as ps
from _npc_geometria import _box_verts, _seg_verts, bone_head_world, build_apose_humanoid, dom_name


cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())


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
