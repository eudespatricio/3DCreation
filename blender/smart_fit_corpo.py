"""Smart fit corpo."""

from __future__ import annotations

import os
from typing import Any
try:
    import bmesh
    import bpy
    from mathutils import Euler, Matrix, Vector
    from mathutils.bvhtree import BVHTree

    HAS_BPY = True
except (ImportError, ModuleNotFoundError):
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Euler = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]
    BVHTree = None  # type: ignore[assignment]
    HAS_BPY = False


if __package__:
    from .smart_fit_topologia import (
        _exigir_bpy,
        _limpar_topologia_smart_fit,
    )
else:
    from smart_fit_topologia import (
        _exigir_bpy,
        _limpar_topologia_smart_fit,
    )


def _aplicar_identidade_peca(obj) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    if obj.parent is not None:
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    obj.select_set(False)


def _resolver_caminho_corpo_glb(raw: Any, job: dict[str, Any]) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cand = os.path.expanduser(raw.strip())
    if os.path.isfile(cand):
        return cand
    for base_k in ("bruto_dir", "saida_dir"):
        base_d = job.get(base_k)
        if isinstance(base_d, str) and base_d.strip():
            j = os.path.join(os.path.expanduser(base_d.strip()), cand)
            if os.path.isfile(j):
                return j
    return None


def _detectar_esqueleto_rig(rig_obj) -> str | None:
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return None
    nomes = {b.name for b in rig_obj.data.bones}
    if "WingShoulder.L" in nomes:
        return "winged_mount@1"
    if "FrontUpperLeg.L" in nomes:
        return "quadruped@1"
    if any(b in nomes for b in ("Thumb1.L", "Eye.L", "Cape")):
        return "godot-humanoid-aa@1"
    if "UpperTorso" in nomes:
        return "r15@1"
    if "Neck" in nomes and "Hand.L" in nomes:
        return "godot-humanoid@1"
    return None


def _importar_corpo_glb(caminho_glb: str, escala_saida: float = 1.0) -> tuple[Any, Any, dict[str, Any]]:
    prev = {
        "objs": set(bpy.data.objects), "meshes": set(bpy.data.meshes),
        "arms": set(bpy.data.armatures), "mats": set(bpy.data.materials),
        "imgs": set(bpy.data.images), "cols": set(bpy.data.collections), "acts": set(bpy.data.actions),
    }
    bpy.ops.import_scene.gltf(filepath=caminho_glb)
    for col in list(bpy.data.collections):
        if col not in prev["cols"] and col.name.startswith("glTF_not_exported"):
            for co in list(col.objects):
                if co not in prev["objs"]:
                    bpy.data.objects.remove(co, do_unlink=True)
            bpy.data.collections.remove(col)

    novos_objs = [o for o in bpy.data.objects if o not in prev["objs"]]
    armatures = sorted(
        (o for o in novos_objs if o.type == "ARMATURE" and o.data and len(o.data.bones) > 0),
        key=lambda o: len(o.data.bones), reverse=True,
    )
    corpo_rig = armatures[0] if armatures else None
    if corpo_rig is not None:
        if corpo_rig.animation_data is not None:
            corpo_rig.animation_data_clear()
        if corpo_rig.pose is not None:
            for pb in corpo_rig.pose.bones:
                pb.custom_shape = None
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion, pb.location, pb.scale = (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        bpy.context.view_layer.update()
        _aplicar_identidade_peca(corpo_rig)

    body_meshes = [
        o for o in novos_objs
        if o.type == "MESH" and not o.name.startswith("UCX_") and "_lod" not in o.name.lower()
        and o.data is not None and len(o.data.vertices) > 0
    ]
    for bm_obj in body_meshes:
        for mod in list(bm_obj.modifiers):
            if mod.type == "ARMATURE":
                bm_obj.modifiers.remove(mod)
        _aplicar_identidade_peca(bm_obj)

    corpo_obj = body_meshes[0] if body_meshes else None
    if len(body_meshes) > 1:
        body_meshes.sort(key=lambda o: len(o.data.vertices), reverse=True)
        corpo_obj = body_meshes[0]
        bpy.ops.object.select_all(action="DESELECT")
        for bm_obj in body_meshes:
            bm_obj.select_set(True)
        bpy.context.view_layer.objects.active = corpo_obj
        bpy.ops.object.join()

    if corpo_obj is not None and corpo_obj.data.vertices:
        zs = [v.co.z for v in corpo_obj.data.vertices]
        min_z, max_z = min(zs), max(zs)
        fator = float(escala_saida) if (float(escala_saida) > 1.5 and (max_z - min_z) < 2.5) else 1.0
        shift_z = -min_z * fator
        if abs(fator - 1.0) > 1e-4 or abs(shift_z) > 1e-4:
            dz_vec = Vector((0.0, 0.0, shift_z))
            for v in corpo_obj.data.vertices:
                v.co = (v.co * fator) + dz_vec
            corpo_obj.data.update()
            if corpo_rig is not None:
                bpy.ops.object.select_all(action="DESELECT")
                bpy.context.view_layer.objects.active = corpo_rig
                corpo_rig.select_set(True)
                bpy.ops.object.mode_set(mode="EDIT")
                for eb in corpo_rig.data.edit_bones:
                    eb.head, eb.tail = (eb.head * fator) + dz_vec, (eb.tail * fator) + dz_vec
                bpy.ops.object.mode_set(mode="OBJECT")
                corpo_rig.select_set(False)
    return corpo_obj, corpo_rig, prev


def _limpar_import_corpo(prev: dict[str, Any], obj_peca=None, manter_rig=None) -> None:
    if not prev:
        return
    if manter_rig is not None and getattr(manter_rig, "pose", None) is not None:
        for pb in manter_rig.pose.bones:
            pb.custom_shape = None
    manter_arm = manter_rig.data if manter_rig is not None else None
    manter_mats = set(obj_peca.data.materials) if (obj_peca is not None and obj_peca.data) else set()
    manter_imgs: set[Any] = set()
    for m in manter_mats:
        if m is not None and m.use_nodes and m.node_tree is not None:
            for nd in m.node_tree.nodes:
                if getattr(nd, "image", None) is not None:
                    manter_imgs.add(nd.image)

    for obj in list(bpy.data.objects):
        if obj not in prev["objs"] and obj is not obj_peca and obj is not manter_rig:
            bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        if col not in prev["cols"]:
            bpy.data.collections.remove(col)
    peca_me = obj_peca.data if obj_peca is not None else None
    for me in list(bpy.data.meshes):
        if me not in prev["meshes"] and me is not peca_me and me.users == 0:
            bpy.data.meshes.remove(me)
    for arm in list(bpy.data.armatures):
        if arm not in prev["arms"] and arm is not manter_arm and arm.users == 0:
            bpy.data.armatures.remove(arm)
    for mat in list(bpy.data.materials):
        if mat not in prev["mats"] and mat not in manter_mats and mat.users == 0:
            bpy.data.materials.remove(mat)
    for img in list(bpy.data.images):
        if img not in prev["imgs"] and img not in manter_imgs:
            bpy.data.images.remove(img, do_unlink=True)
    for act in list(bpy.data.actions):
        if act not in prev["acts"]:
            bpy.data.actions.remove(act, do_unlink=True)


def _limites_corpo_e_rig(corpo_obj, rig_obj=None) -> dict[str, Any]:
    mw_c = corpo_obj.matrix_world
    c_verts = [mw_c @ v.co for v in corpo_obj.data.vertices]
    c_xs, c_ys, c_zs = [v.x for v in c_verts], [v.y for v in c_verts], [v.z for v in c_verts]
    c_min_z, c_max_z = min(c_zs), max(c_zs)
    corpo_h = max(c_max_z - c_min_z, 0.2)
    s_corpo = max(corpo_h / 1.75, 0.5)
    cx, cy = 0.5 * (min(c_xs) + max(c_xs)), 0.5 * (min(c_ys) + max(c_ys))
    hip_z, collar_z = c_min_z + 0.50 * corpo_h, c_min_z + 0.78 * corpo_h
    sh_z, sh_y = c_min_z + 0.78 * corpo_h, cy
    sh_x_l, sh_x_r = cx - 0.20 * s_corpo, cx + 0.20 * s_corpo
    clav_x_l, clav_x_r = cx - 0.06 * s_corpo, cx + 0.06 * s_corpo
    elbow_z = c_min_z + 0.60 * corpo_h

    if rig_obj is not None and getattr(rig_obj, "type", None) == "ARMATURE":
        mw_r, bones = rig_obj.matrix_world, rig_obj.data.bones
        hips_b = bones.get("Hips") or bones.get("LowerTorso")
        if hips_b is not None:
            hip_z = float((mw_r @ hips_b.head_local).z)
        cape_b, chest_b = bones.get("Cape"), bones.get("Chest") or bones.get("UpperTorso")
        if cape_b is not None:
            collar_z = float((mw_r @ cape_b.head_local).z)
        elif chest_b is not None:
            collar_z = float((mw_r @ (chest_b.head_local + (chest_b.tail_local - chest_b.head_local) * 0.85)).z)
        sh_l_b = bones.get("Shoulder.L") or bones.get("LeftUpperArm")
        sh_r_b = bones.get("Shoulder.R") or bones.get("RightUpperArm")
        ua_l_b = bones.get("UpperArm.L") or bones.get("LeftUpperArm")
        ua_r_b = bones.get("UpperArm.R") or bones.get("RightUpperArm")
        if sh_l_b is not None:
            ph, pt = mw_r @ sh_l_b.head_local, mw_r @ sh_l_b.tail_local
            clav_x_l, sh_x_l = float(ph.x), float(pt.x if sh_l_b.name.startswith("Shoulder") else ph.x)
            sh_z, sh_y = float(ph.z), float(ph.y)
        if sh_r_b is not None:
            ph, pt = mw_r @ sh_r_b.head_local, mw_r @ sh_r_b.tail_local
            clav_x_r, sh_x_r = float(ph.x), float(pt.x if sh_r_b.name.startswith("Shoulder") else ph.x)
            sh_z, sh_y = 0.5 * (sh_z + float(ph.z)), 0.5 * (sh_y + float(ph.y))
        if ua_l_b is not None and ua_r_b is not None:
            elbow_z = 0.5 * (float((mw_r @ ua_l_b.tail_local).z) + float((mw_r @ ua_r_b.tail_local).z))
            if sh_l_b is None or not sh_l_b.name.startswith("Shoulder"):
                sh_x_l, sh_x_r = float((mw_r @ ua_l_b.head_local).x), float((mw_r @ ua_r_b.head_local).x)
    return {
        "c_verts": c_verts, "c_min_z": c_min_z, "c_max_z": c_max_z, "corpo_h": corpo_h,
        "s_corpo": s_corpo, "cx": cx, "cy": cy, "hip_z": hip_z, "collar_z": collar_z,
        "sh_z": sh_z, "sh_y": sh_y, "sh_x_l": sh_x_l, "sh_x_r": sh_x_r,
        "clav_x_l": clav_x_l, "clav_x_r": clav_x_r, "elbow_z": elbow_z,
    }


def posicionar_e_limpar_capa(
    peca_obj,
    corpo_obj,
    rig_obj=None,
    *,
    folga_m: float = 0.025,
    manter_no_mundo: bool = True,
    pivot_regra: str = "topo",
) -> dict[str, Any]:
    """Alinha capa na nuca/colarinho (-Y_bl) e garante folga dorsal contra tronco/quadril/pernas."""
    _exigir_bpy()
    if peca_obj is None or corpo_obj is None or not peca_obj.data.vertices or not corpo_obj.data.vertices:
        return {"aplicado": False, "motivo": "malha_vazia"}

    _aplicar_identidade_peca(peca_obj)
    info = _limites_corpo_e_rig(corpo_obj, rig_obj=rig_obj)
    c_verts = info["c_verts"]
    s_corpo = info["s_corpo"]
    cx, collar_z, hip_z, sh_z = info["cx"], info["collar_z"], info["hip_z"], info["sh_z"]
    c_min_z, c_max_z = info["c_min_z"], info["c_max_z"]

    p_verts = peca_obj.data.vertices
    xs, zs = [v.co.x for v in p_verts], [v.co.z for v in p_verts]
    p_min_z, p_max_z = min(zs), max(zs)
    p_h, p_cx = max(p_max_z - p_min_z, 1e-4), 0.5 * (min(xs) + max(xs))
    sh_top_zs = sorted(v.z for v in c_verts if 0.12 * s_corpo <= abs(v.x - cx) <= 0.22 * s_corpo and sh_z <= v.z <= c_max_z - 0.14 * s_corpo)
    sh_top_ref = sh_top_zs[int(0.90 * (len(sh_top_zs) - 1))] if sh_top_zs else collar_z + 0.05 * s_corpo
    target_top_z = max(collar_z + 0.03 * s_corpo, min(collar_z + 0.11 * s_corpo, sh_top_ref))

    lat_ys = sorted(v.y for v in c_verts if abs(v.z - target_top_z) <= 0.08 * s_corpo and 0.12 * s_corpo <= abs(v.x - cx) <= 0.22 * s_corpo)
    torso_ys = sorted(v.y for v in c_verts if collar_z - 0.24 * s_corpo <= v.z <= collar_z - 0.12 * s_corpo and abs(v.x - cx) <= 0.14 * s_corpo)
    ctr_ys = [v.y for v in c_verts if abs(v.z - collar_z) <= 0.08 * s_corpo and abs(v.x - cx) <= 0.18 * s_corpo]
    min_y_ctr = min(ctr_ys) if ctr_ys else min(v.y for v in c_verts)
    min_y_lat = lat_ys[max(0, int(0.05 * (len(lat_ys) - 1)))] if lat_ys else min_y_ctr
    min_y_tor = torso_ys[0] if torso_ys else min_y_lat
    # Se cabelo longo central projeta muito para tras (-Y_bl), ancora colarinho nos ombros/dorso
    min_y_collar = max(min_y_lat, min_y_tor - 0.045 * s_corpo) if (lat_ys and min_y_ctr < min_y_lat - 0.025 * s_corpo) else min_y_ctr

    min_floor_z = c_min_z + 0.04 * s_corpo
    if target_top_z - p_h < min_floor_z and p_h > 0.25 * s_corpo:
        scale_z = max(0.55, (target_top_z - min_floor_z) / p_h)
        for v in p_verts:
            v.co.z = p_max_z - (p_max_z - v.co.z) * scale_z
        p_min_z = min(v.co.z for v in p_verts)
        p_h = max(p_max_z - p_min_z, 1e-4)

    upper_strip = sorted(v.co.y for v in p_verts if v.co.z >= p_max_z - min(0.10 * s_corpo, 0.12 * p_h) and abs(v.co.x - p_cx) <= 0.18 * s_corpo)
    if not upper_strip:
        upper_strip = sorted(v.co.y for v in p_verts if v.co.z >= p_max_z - 0.15 * p_h)
    max_y_top = upper_strip[int(0.90 * (len(upper_strip) - 1))]
    folga_eff = max(float(folga_m), 0.005)
    target_inner_y = min_y_collar - min(folga_eff, 0.012)
    delta_pos = Vector((cx - p_cx, target_inner_y - max_y_top, target_top_z - p_max_z))
    for v in p_verts:
        v.co += delta_pos

    # Pre-binagem do corpo por Z para calculo rapido da envolvente dorsal minima
    nz_body = 36
    z_span_b = max(c_max_z - c_min_z, 1e-3)
    buckets: list[list[Vector]] = [[] for _ in range(nz_body)]
    for cv in c_verts:
        bi = max(0, min(nz_body - 1, int(((cv.z - c_min_z) / z_span_b) * (nz_body - 1))))
        buckets[bi].append(cv)

    slice_hz = 0.065 * s_corpo
    hair_cut_z = collar_z - 0.14 * s_corpo
    def _min_y_body_local(vx: float, vz: float) -> float:
        i0 = max(0, int((((vz - slice_hz) - c_min_z) / z_span_b) * (nz_body - 1)))
        i1 = min(nz_body - 1, int((((vz + slice_hz) - c_min_z) / z_span_b) * (nz_body - 1)))
        upper_zone = vz >= hair_cut_z
        lat_cx = 0.24 * s_corpo if vz < hip_z else 0.18 * s_corpo
        ys_hit: list[float] = []
        for bi in range(i0, i1 + 1):
            for cv in buckets[bi]:
                if abs(cv.z - vz) <= slice_hz and (
                    abs(cv.x - vx) <= (0.06 * s_corpo if upper_zone else 0.12 * s_corpo)
                    or (not upper_zone and abs(cv.x - cx) <= lat_cx)
                ):
                    ys_hit.append(cv.y)
        res_y = min(ys_hit) if ys_hit else min_y_collar
        return max(res_y, min_y_collar - 0.012 * s_corpo) if upper_zone else res_y

    dorsal_verts = [
        v for v in p_verts
        if v.co.y <= 0.0 or (v.co.z < sh_z - 0.08 * s_corpo and v.co.y <= 0.02 * s_corpo)
    ]
    violacoes_antes = 0
    if dorsal_verts:
        d_xs = [v.co.x for v in dorsal_verts]
        d_zs = [v.co.z for v in dorsal_verts]
        x0, x1 = min(d_xs), max(d_xs)
        z0, z1 = min(d_zs), max(d_zs)
        dx_span, dz_span = max(x1 - x0, 1e-4), max(z1 - z0, 1e-4)
        nx, nz = 8, 24
        grid = [[0.0 for _ in range(nz)] for _ in range(nx)]
        has_cell = [[False for _ in range(nz)] for _ in range(nx)]
        req_cache: dict[int, tuple[float, float]] = {}
        for v in dorsal_verts:
            min_yb = _min_y_body_local(v.co.x, v.co.z)
            folga_z = min(folga_eff, 0.012) if v.co.z >= hair_cut_z else folga_eff
            req = (min_yb - folga_z) - v.co.y
            req_cache[v.index] = (req, min_yb)
            if req < 0.0:
                violacoes_antes += 1
            ix = max(0, min(nx - 1, int(((v.co.x - x0) / dx_span) * (nx - 1))))
            iz = max(0, min(nz - 1, int(((v.co.z - z0) / dz_span) * (nz - 1))))
            if not has_cell[ix][iz] or req < grid[ix][iz]:
                grid[ix][iz] = min(0.0, req)
                has_cell[ix][iz] = True

        # Propaga para celulas vazias e suaviza mantendo limite inferior de folga
        for _ in range(3):
            novo = [list(row) for row in grid]
            for ix in range(nx):
                for iz in range(nz):
                    viz = [grid[jx][jz] for jx in range(max(0, ix - 1), min(nx, ix + 2)) for jz in range(max(0, iz - 1), min(nz, iz + 2)) if has_cell[jx][jz]]
                    if viz:
                        avg = sum(viz) / len(viz)
                        novo[ix][iz] = min(grid[ix][iz], avg) if has_cell[ix][iz] else avg
            grid = novo

        for v in dorsal_verts:
            fx = max(0.0, min(float(nx - 1), ((v.co.x - x0) / dx_span) * (nx - 1)))
            fz = max(0.0, min(float(nz - 1), ((v.co.z - z0) / dz_span) * (nz - 1)))
            ix0, iz0 = int(fx), int(fz)
            ix1, iz1 = min(nx - 1, ix0 + 1), min(nz - 1, iz0 + 1)
            tx, tz = fx - ix0, fz - iz0
            s00, s10, s01, s11 = grid[ix0][iz0], grid[ix1][iz0], grid[ix0][iz1], grid[ix1][iz1]
            shift = (s00 * (1 - tx) * (1 - tz) + s10 * tx * (1 - tz) + s01 * (1 - tx) * tz + s11 * tx * tz)
            shift = min(shift, req_cache[v.index][0])
            if shift < 0.0:
                v.co.y += shift

    if not manter_no_mundo:
        p_cx_f = 0.5 * (min(v.co.x for v in p_verts) + max(v.co.x for v in p_verts))
        if pivot_regra == "base":
            pz_ref = min(v.co.z for v in p_verts)
        elif pivot_regra == "centro":
            pz_ref = 0.5 * (min(v.co.z for v in p_verts) + max(v.co.z for v in p_verts))
        else:
            pz_ref = max(v.co.z for v in p_verts)
        for v in p_verts:
            v.co.x -= p_cx_f
            v.co.y -= target_inner_y
            v.co.z -= pz_ref

    peca_obj.data.update()
    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    return {
        "aplicado": True,
        "metodo": "capa_dorsal_slice_clearance",
        "folga_m": float(folga_eff),
        "collar_z_m": round(float(collar_z), 5),
        "min_y_collar_m": round(float(min_y_collar), 5),
        "violacoes_corrigidas": int(violacoes_antes),
        "nao_manifold": int(nao_manifold),
    }


def _ilha_indices_bmesh(obj) -> list[list[int]]:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        vistos: set[int] = set()
        ilhas: list[list[int]] = []
        for v0 in bm.verts:
            if v0.index in vistos:
                continue
            vistos.add(v0.index)
            comp, fila = [v0.index], [v0]
            while fila:
                cur = fila.pop()
                for e in cur.link_edges:
                    nb = e.other_vert(cur)
                    if nb.index not in vistos:
                        vistos.add(nb.index)
                        comp.append(nb.index)
                        fila.append(nb)
            ilhas.append(comp)
        return ilhas
    finally:
        bm.free()


def posicionar_ombreiras_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.010, **kwargs: Any) -> dict[str, Any]:
    """Delega posicionamento de ombreiras para ``smart_fit_ombreiras`` mantendo API publica."""
    pfx_pkg = f"{__package__}." if __package__ else ""
    mod_omb = __import__(f"{pfx_pkg}smart_fit_ombreiras", fromlist=["posicionar_ombreiras_anatomico"])
    return mod_omb.posicionar_ombreiras_anatomico(peca_obj, corpo_obj, rig_obj=rig_obj, folga_m=folga_m, **kwargs)
