"""Boost regional de densidade UV pos-autorig (face frontal, torso, membros) com guarda de recuo."""

from __future__ import annotations

from array import array
import math
import os
import sys

try:
    import bmesh
    import bpy
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]

if __package__:
    from . import postprocess_uv_boost as _uvb
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import postprocess_uv_boost as _uvb

_VG_HEAD = frozenset({"Head", "Neck"})
_VG_TORSO = frozenset({
    "UpperTorso", "LowerTorso", "Spine", "Spine1", "Spine2",
    "Chest", "UpperChest", "Hips", "Shoulder.L", "Shoulder.R",
})
_VG_LIMBS = frozenset({
    "UpperArm.L", "UpperArm.R", "LowerArm.L", "LowerArm.R", "Hand.L", "Hand.R",
    "UpperLeg.L", "UpperLeg.R", "LowerLeg.L", "LowerLeg.R", "Foot.L", "Foot.R", "Toe.L", "Toe.R",
    "LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm", "LeftHand", "RightHand",
    "LeftUpperLeg", "RightUpperLeg", "LeftLowerLeg", "RightLowerLeg", "LeftFoot", "RightFoot",
})


def _cat_grupo(nome: str) -> str:
    return "head" if nome in _VG_HEAD else ("torso" if nome in _VG_TORSO else ("limbs" if nome in _VG_LIMBS else "other"))


def _classificar_faces_por_vg(obj) -> tuple[dict[int, str], set[int], set[int]]:
    mesh = obj.data
    vg_cat = {vg.index: _cat_grupo(vg.name) for vg in obj.vertex_groups}
    v_dom: dict[int, tuple[str, float]] = {}
    for v in mesh.vertices:
        acc = {"head": 0.0, "torso": 0.0, "limbs": 0.0, "other": 0.0}
        for g in v.groups:
            acc[vg_cat.get(g.group, "other")] += float(g.weight)
        best_c = max(acc, key=lambda k: acc[k])
        v_dom[v.index] = (best_c, acc[best_c])
    cat_face: dict[int, str] = {}
    head_faces, limb_faces = set(), set()
    for p in mesh.polygons:
        acc = {"head": 0.0, "torso": 0.0, "limbs": 0.0, "other": 0.0}
        for vi in p.vertices:
            c, w = v_dom.get(vi, ("other", 0.0))
            acc[c] += w if w > 0.0 else 0.01
        dom = max(acc, key=lambda k: acc[k])
        cat_face[p.index] = dom
        if dom == "head":
            head_faces.add(p.index)
        elif dom == "limbs":
            limb_faces.add(p.index)
    return cat_face, head_faces, limb_faces


def _stats_regioes_uv(
    mesh, uv_buf, face_set: set[int], hair_set: set[int], limb_set: set[int]
) -> tuple[float, float, float, float, float]:
    mesh.calc_loop_triangles()
    tot = a_face = a_hair = a_limbs = 0.0
    for lt in mesh.loop_triangles:
        i0, i1, i2 = lt.loops[0] * 2, lt.loops[1] * 2, lt.loops[2] * 2
        a = _uvb._area_tri_2d(
            (uv_buf[i0], uv_buf[i0 + 1]), (uv_buf[i1], uv_buf[i1 + 1]), (uv_buf[i2], uv_buf[i2 + 1])
        )
        tot += a
        pid = lt.polygon_index
        if pid in face_set:
            a_face += a
        elif pid in hair_set:
            a_hair += a
        elif pid in limb_set:
            a_limbs += a
    r_min, r_max, _ = _uvb._metricas_densidade_uv_buf(mesh, uv_buf, None)
    return tot, a_face, a_hair, a_limbs, ((r_max / r_min) if (r_min > 0.0 and r_max > 0.0) else 0.0)


def _escalar_loops_uv(lps, uv_lay, sc: float) -> None:
    if not lps or abs(sc - 1.0) <= 1e-4:
        return
    inv_n = 1.0 / float(len(lps))
    uc = sum(lp[uv_lay].uv.x for lp in lps) * inv_n
    vc = sum(lp[uv_lay].uv.y for lp in lps) * inv_n
    for lp in lps:
        u = lp[uv_lay].uv
        lp[uv_lay].uv = (uc + (u.x - uc) * sc, vc + (u.y - vc) * sc)


def _area_uv_faces_bm(bm, uv_lay, faces_idx: set[int]) -> float:
    area = 0.0
    for f in bm.faces:
        if f.index not in faces_idx or len(f.loops) < 3:
            continue
        p0 = f.loops[0][uv_lay].uv
        for i in range(1, len(f.loops) - 1):
            p1, p2 = f.loops[i][uv_lay].uv, f.loops[i + 1][uv_lay].uv
            area += 0.5 * abs((p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y))
    return area


def _dividir_ilha_cabeca_mista(
    obj, uv0_nome: str, head_faces: set[int], front_faces: set[int],
    cx_h: float, cy_h: float, h_mesh: float, margin: float, uv_backup: array,
) -> bool:
    area_head_antes = 0.0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        uv_lay = bm.loops.layers.uv.get(uv0_nome)
        if uv_lay is None:
            return False
        ilhas_h = _uvb._ilhas_uv_subset(bm, uv_lay, head_faces)
        if not any(
            len(il) >= 12 and 0.15 <= (sum(1 for f in il if f.index in front_faces) / float(len(il))) <= 0.85
            for il in ilhas_h
        ):
            return False
        area_head_antes = _area_uv_faces_bm(bm, uv_lay, head_faces)
        for e in bm.edges:
            in_h = [lf.index in head_faces for lf in e.link_faces]
            if (any(in_h) and not all(in_h)) or (
                len(e.link_faces) == 2 and all(in_h)
                and ((e.link_faces[0].index in front_faces) != (e.link_faces[1].index in front_faces))
            ):
                e.seam = True
        _uvb._marcar_costura_nuca_dijkstra(bm, head_faces, cx_h, cy_h, h_mesh)
        for v in bm.verts:
            v.select_set(False)
        for e in bm.edges:
            e.select_set(False)
        for f in bm.faces:
            f.select_set(f.index in head_faces)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    _ativar_edit_uv(obj, uv0_nome)
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=float(margin))
    bpy.ops.object.mode_set(mode="OBJECT")
    if _uvb._subset_tem_uv_sobreposta(obj, head_faces):
        _restaurar_uv(obj, uv0_nome, uv_backup)
        return False
    if area_head_antes > 1e-10:
        bm2 = bmesh.new()
        try:
            bm2.from_mesh(obj.data)
            bm2.faces.ensure_lookup_table()
            uv_lay2 = bm2.loops.layers.uv.get(uv0_nome)
            if uv_lay2 is not None and (area_dep := _area_uv_faces_bm(bm2, uv_lay2, head_faces)) > 1e-10:
                lps_h = [lp for f in bm2.faces if f.index in head_faces for lp in f.loops]
                _escalar_loops_uv(lps_h, uv_lay2, math.sqrt(area_head_antes / max(area_dep, 1e-12)))
                bm2.to_mesh(obj.data)
                obj.data.update()
        finally:
            bm2.free()
    return True


def _restaurar_uv(obj, uv0_nome: str, buf: array) -> None:
    ul = obj.data.uv_layers[uv0_nome]
    obj.data.uv_layers.active = ul
    ul.data.foreach_set("uv", buf)
    obj.data.update()


def _ativar_edit_uv(obj, uv0_nome: str) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    obj.data.uv_layers.active = obj.data.uv_layers[uv0_nome]
    bpy.ops.object.mode_set(mode="EDIT")


def _empacotar_ilhas_uv(obj, uv0_nome: str, margin: float) -> None:
    _ativar_edit_uv(obj, uv0_nome)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    for kw in ({"rotate": True, "scale": True, "shape_method": "CONCAVE"}, {"rotate": True, "scale": True}, {}):
        try:
            bpy.ops.uv.pack_islands(margin=float(margin), **kw)
            break
        except TypeError:
            continue
    bpy.ops.object.mode_set(mode="OBJECT")


def aplicar_uv_boost_regioes(
    obj, *, tipo_item: str = "personagem_humanoide", qualidade: str = "ultra",
    fator_face: float = 2.0, fator_torso: float = 1.30, fator_limbs: float = 1.12,
    min_limbs_ratio: float = 0.95, min_uv_total: float = 0.55, passo_recuo: float = 0.15,
    margin: float = 0.003, max_densidade_razao: float = 850.0, min_poligonos: int = 400,
) -> dict:
    """Escala ilhas UV por regiao (rosto frontal, torso, membros) com guarda de membros/densidade."""
    base_res = {
        "aplicado": False, "motivo": "nao_aplicavel",
        "fator_face_final": 1.0, "fator_torso_final": 1.0, "fator_limbs": float(fator_limbs),
        "uv_total_before": 0.0, "uv_total_after": 0.0, "uv_face_before": 0.0, "uv_face_after": 0.0,
        "uv_hair_before": 0.0, "uv_hair_after": 0.0, "uv_limbs_before": 0.0, "uv_limbs_after": 0.0,
        "limbs_ratio": 1.0, "densidade_razao_est": 0.0, "passos_recuo": 0,
    }
    for cond, motivo in (
        (bpy is None or bmesh is None, "sem_bpy"),
        (str(tipo_item or "").strip().lower() != "personagem_humanoide", "tipo_nao_humanoide"),
        (str(qualidade or "").strip().lower() not in ("hero", "ultra"), "qualidade_inferior"),
        (obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None, "objeto_invalido"),
    ):
        if cond:
            return {**base_res, "motivo": motivo}

    mesh = obj.data
    vg_nomes = {vg.name for vg in getattr(obj, "vertex_groups", ())}
    if len(mesh.polygons) < int(min_poligonos) or not mesh.uv_layers or not mesh.loops:
        return {**base_res, "motivo": "malha_ou_uv_insuficiente"}
    if not (vg_nomes & _VG_HEAD) or not (vg_nomes & _VG_LIMBS):
        return {**base_res, "motivo": "sem_grupos_cabeca_membros"}

    cat_face, head_faces, limb_faces = _classificar_faces_por_vg(obj)
    if len(head_faces) < 8 or len(limb_faces) < 16:
        return {**base_res, "motivo": "faces_regioes_insuficientes"}

    mw, nrm_mat = obj.matrix_world, obj.matrix_world.to_3x3()
    ys_h = [(mw @ mesh.polygons[i].center).y for i in head_faces]
    xs_h = [(mw @ mesh.polygons[i].center).x for i in head_faces]
    zs_all = [(mw @ v.co).z for v in mesh.vertices]
    cx_h, cy_h = 0.5 * (min(xs_h) + max(xs_h)), 0.5 * (min(ys_h) + max(ys_h))
    depth_h, h_mesh = max(max(ys_h) - min(ys_h), 1e-5), max(max(zs_all) - min(zs_all), 1e-5)

    front_faces = {
        i for i in head_faces
        if (nrm_mat @ mesh.polygons[i].normal).normalized().y > 0.15
        and (mw @ mesh.polygons[i].center).y >= cy_h - 0.05 * depth_h
    }
    hair_faces = head_faces - front_faces
    if not front_faces:
        return {**base_res, "motivo": "sem_rosto_frontal"}

    uv_act = mesh.uv_layers.active or mesh.uv_layers[0]
    mesh.uv_layers.active = uv_act
    uv0_nome, n_loops = str(uv_act.name), len(mesh.loops)
    uv_backup = array("f", [0.0] * (n_loops * 2))
    uv_act.data.foreach_get("uv", uv_backup)

    tot_b, face_b, hair_b, limbs_b, dens_b = _stats_regioes_uv(mesh, uv_backup, front_faces, hair_faces, limb_faces)
    cur_torso, f_limbs = max(1.0, float(fator_torso)), max(1.0, float(fator_limbs))

    active_ant = bpy.context.view_layer.objects.active
    sel_ant = [o for o in bpy.context.view_layer.objects if o.select_get()]
    try:
        _dividir_ilha_cabeca_mista(obj, uv0_nome, head_faces, front_faces, cx_h, cy_h, h_mesh, margin, uv_backup)
        uv_base_split = array("f", [0.0] * (n_loops * 2))
        obj.data.uv_layers[uv0_nome].data.foreach_get("uv", uv_base_split)
        r_min_g, _, _ = _uvb._metricas_densidade_uv_buf(obj.data, uv_base_split, None)
        _, r_max_face, _ = _uvb._metricas_densidade_uv_buf(obj.data, uv_base_split, front_faces)
        cur_face = float(fator_face)
        if r_min_g > 0.0 and r_max_face > 0.0:
            cur_face = min(cur_face, math.sqrt(max(1.0, float(max_densidade_razao) * r_min_g / r_max_face)))
        cur_face = max(1.0, cur_face)
        passos = 0
        while True:
            _restaurar_uv(obj, uv0_nome, uv_base_split)
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                bm.faces.ensure_lookup_table()
                uv_lay = bm.loops.layers.uv.get(uv0_nome)
                if uv_lay is None:
                    _restaurar_uv(obj, uv0_nome, uv_backup)
                    return {**base_res, "motivo": "uv_layer_ausente"}
                for ilha in _uvb._ilhas_uv_subset(bm, uv_lay):
                    counts = {"head": 0, "torso": 0, "limbs": 0, "other": 0}
                    for f in ilha:
                        counts[cat_face.get(f.index, "other")] += 1
                    dom_il = max(counts, key=lambda k: counts[k])
                    if dom_il == "head":
                        ny_m = sum((nrm_mat @ f.normal).normalized().y for f in ilha) / float(len(ilha))
                        my_i = sum((mw @ f.calc_center_median()).y for f in ilha) / float(len(ilha))
                        sc = cur_face if (ny_m > 0.15 and my_i >= cy_h - 0.05 * depth_h) else 1.0
                    else:
                        sc = cur_torso if dom_il == "torso" else (f_limbs if dom_il == "limbs" else 1.0)
                    _escalar_loops_uv([lp for f in ilha for lp in f.loops], uv_lay, sc)
                bm.to_mesh(obj.data)
                obj.data.update()
            finally:
                bm.free()

            _empacotar_ilhas_uv(obj, uv0_nome, margin)
            ul_now = obj.data.uv_layers[uv0_nome]
            obj.data.uv_layers.active, ul_now.active_render = ul_now, True
            uv_cur = array("f", [0.0] * (n_loops * 2))
            ul_now.data.foreach_get("uv", uv_cur)

            tot_a, face_a, hair_a, limbs_a, dens_a = _stats_regioes_uv(obj.data, uv_cur, front_faces, hair_faces, limb_faces)
            l_ratio = (limbs_a / limbs_b) if limbs_b > 1e-8 else 1.0
            ok_guarda = (
                ((limbs_b <= 1e-8) or (limbs_a >= float(min_limbs_ratio) * limbs_b))
                and (tot_a >= float(min_uv_total)) and (dens_a < float(max_densidade_razao))
                and not _uvb.tem_uv_sobreposta(obj)
            )
            if ok_guarda or (cur_face <= 1.0 + 1e-6 and cur_torso <= 1.0 + 1e-6):
                if not ok_guarda:
                    _restaurar_uv(obj, uv0_nome, uv_backup)
                    tot_a, face_a, hair_a, limbs_a, dens_a, l_ratio = tot_b, face_b, hair_b, limbs_b, dens_b, 1.0
                return {
                    "aplicado": ok_guarda, "motivo": "ok" if ok_guarda else "rollback_guarda",
                    "fator_face_final": round(cur_face if ok_guarda else 1.0, 4),
                    "fator_torso_final": round(cur_torso if ok_guarda else 1.0, 4), "fator_limbs": round(f_limbs, 4),
                    "uv_total_before": round(tot_b, 5), "uv_total_after": round(tot_a, 5),
                    "uv_face_before": round(face_b, 5), "uv_face_after": round(face_a, 5),
                    "uv_hair_before": round(hair_b, 5), "uv_hair_after": round(hair_a, 5),
                    "uv_limbs_before": round(limbs_b, 5), "uv_limbs_after": round(limbs_a, 5),
                    "limbs_ratio": round(l_ratio, 4), "densidade_razao_est": round(dens_a, 2), "passos_recuo": passos,
                }
            cur_face = max(1.0, round(cur_face - float(passo_recuo), 4))
            cur_torso = max(1.0, round(cur_torso - float(passo_recuo), 4))
            passos += 1
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for o in sel_ant:
            if o.name in bpy.data.objects:
                o.select_set(True)
        if active_ant is not None and active_ant.name in bpy.data.objects:
            bpy.context.view_layer.objects.active = active_ant


def preparar_uv_e_px_sub_bake(
    obj, item: dict, qualidade_item: str, perfil: dict, ctx_bruto: dict, info_gerada: dict,
) -> int:
    """Executa UV boost regional e resolve ``px_sub`` efetivo honrando ``normal_max_ultra``."""
    info_gerada["uv_regioes"] = aplicar_uv_boost_regioes(
        obj, tipo_item=str(item.get("tipo") or ""), qualidade=qualidade_item or "standard",
    )
    px_sub_eff = int(ctx_bruto["px_sub"])
    nmu = int((perfil.get("material") or {}).get("normal_max_ultra") or 0) if qualidade_item == "ultra" else 0
    return min(int(ctx_bruto["px"]), max(px_sub_eff, nmu)) if nmu > 0 else px_sub_eff
