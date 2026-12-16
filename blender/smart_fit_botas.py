"""Limpeza de cavidade/sola com cano aberto, silhueta por 8 faixas sobre calcas e solidificacao UV para botas."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

_pr: Any = None
if __package__:
    from .smart_fit_armadura import (
        _bone_world_pos, _clamp, _dividir_ilhas_lr, _finalizar_armadura, _garantir_zero_colisao_bvh,
        _get_bone, _medir_peca_pctl, _normalizar_densidade_uv_armadura, _preparar_armadura, _push_outside_body, _suavizar_curva,
    )
    from .smart_fit_calcas import _avaliar_curva, _curvas_bandas_xy, _importar_sob_seguro
    from .smart_fit_casca import construir_alvo_sobre_externo
    from .smart_fit_contato import (
        HAS_BPY, BVHTree, Vector, _bvh_mundo, _exigir_bpy, _ilha_indices_bmesh, _limpar_topologia_smart_fit, bmesh, bpy,
    )
    from .smart_fit_luvas_casca import _ilhas_bm, _sanitizar_borda_bm, _solidificar_para_fora_com_uv
    from .smart_fit_ombreiras import _garantir_colisao_dupla, _limpar_temp_sobre, _medir_colisao_sobre
    from .smart_fit_pares import _coletar_uv_stats, _empacotar_faces_uv, separar_ponte_e_sombra_lr
    if HAS_BPY:
        from . import postprocess_repair as _pr
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_armadura import (  # type: ignore[import-not-found]
        _bone_world_pos, _clamp, _dividir_ilhas_lr, _finalizar_armadura, _garantir_zero_colisao_bvh,
        _get_bone, _medir_peca_pctl, _normalizar_densidade_uv_armadura, _preparar_armadura, _push_outside_body, _suavizar_curva,
    )
    from smart_fit_calcas import _avaliar_curva, _curvas_bandas_xy, _importar_sob_seguro  # type: ignore[import-not-found]
    from smart_fit_casca import construir_alvo_sobre_externo  # type: ignore[import-not-found]
    from smart_fit_contato import (  # type: ignore[import-not-found]
        HAS_BPY, BVHTree, Vector, _bvh_mundo, _exigir_bpy, _ilha_indices_bmesh, _limpar_topologia_smart_fit, bmesh, bpy,
    )
    from smart_fit_luvas_casca import _ilhas_bm, _sanitizar_borda_bm, _solidificar_para_fora_com_uv  # type: ignore[import-not-found]
    from smart_fit_ombreiras import _garantir_colisao_dupla, _limpar_temp_sobre, _medir_colisao_sobre  # type: ignore[import-not-found]
    from smart_fit_pares import _coletar_uv_stats, _empacotar_faces_uv, separar_ponte_e_sombra_lr  # type: ignore[import-not-found]
    if HAS_BPY:
        import postprocess_repair as _pr  # type: ignore[import-not-found]

__all__ = ["_limpar_casca_e_sola_botas", "_alargar_sola_botas_xy", "posicionar_botas_anatomico"]


def _extrair_ciclos_inferiores(bm, cuts_by_side: Sequence[tuple[float, float]]) -> list[list[Any]]:
    """Extrai ciclos para fechar mantendo no maximo 1 loop superior (maior cano) aberto por bota."""
    arestas = {e for e in bm.edges if len(e.link_faces) == 1}
    todos: list[tuple[int, int, float, float, list[Any]]] = []
    while arestas:
        e0 = min(arestas, key=lambda e: e.index)
        arestas.remove(e0)
        comp_e, fila, vs = [e0], [e0], set(e0.verts)
        while fila:
            ec = fila.pop()
            for v in ec.verts:
                for en in v.link_edges:
                    if en in arestas:
                        arestas.remove(en)
                        comp_e.append(en)
                        fila.append(en)
                        vs.update(en.verts)
        z_mean = sum(float(v.co.z) for v in vs) / max(1, len(vs))
        x_mean = sum(float(v.co.x) for v in vs) / max(1, len(vs))
        side_i = min(range(len(cuts_by_side)), key=lambda idx: abs(cuts_by_side[idx][0] - x_mean)) if cuts_by_side else 0
        z_cut = cuts_by_side[side_i][1] if cuts_by_side else float("inf")
        todos.append((side_i, len(comp_e), z_mean, z_cut, comp_e))
    keep_top: dict[int, list[Any]] = {}
    for side_i, n_e, z_mean, z_cut, comp_e in todos:
        if z_mean >= z_cut and (side_i not in keep_top or n_e > len(keep_top[side_i])):
            keep_top[side_i] = comp_e
    kept_ids = {id(lp) for lp in keep_top.values()}
    return [comp_e for _, _, _, _, comp_e in todos if id(comp_e) not in kept_ids]


def _fechar_loop_fan_orientado(bm, loop_edges: Sequence[Any]) -> list[Any]:
    """Fecha um ciclo simples de borda via leque orientado com UV/material preservados."""
    adj: dict[Any, list[Any]] = {}
    for e in loop_edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    if len(loop_edges) < 3 or any(len(es) != 2 for es in adj.values()) or not loop_edges[0].link_faces:
        return []
    f_adj = loop_edges[0].link_faces[0]
    va, vb = next(((lp.link_loop_next.vert, lp.vert) for lp in f_adj.loops if lp.edge == loop_edges[0]), (loop_edges[0].verts[0], loop_edges[0].verts[1]))
    ciclo, usadas = [va, vb], {loop_edges[0]}
    while len(ciclo) < len(loop_edges) and (pe := next((e for e in adj[ciclo[-1]] if e not in usadas), None)) is not None:
        usadas.add(pe)
        ciclo.append(pe.other_vert(ciclo[-1]))
    if len(ciclo) != len(loop_edges):
        return []
    vc = bm.verts.new(sum((v.co for v in ciclo), Vector((0.0, 0.0, 0.0))) / len(ciclo))
    uv_lays = list(bm.loops.layers.uv.values())
    uv_map = {uvl: {v: next((lp[uvl].uv.copy() for lp in v.link_loops), Vector((0.5, 0.5))) for v in ciclo} for uvl in uv_lays}
    novas: list[Any] = []
    for i in range(len(ciclo)):
        try:
            nf = bm.faces.new((ciclo[i], ciclo[(i + 1) % len(ciclo)], vc))
        except ValueError:
            continue
        nf.material_index = f_adj.material_index
        novas.append(nf)
        for uvl in uv_lays:
            uvc = sum(uv_map[uvl].values(), Vector((0.0, 0.0))) / len(ciclo)
            for lp in nf.loops:
                lp[uvl].uv = uv_map[uvl].get(lp.vert, uvc)
    return novas


def _fechar_furos_inferiores_e_caps_uv(bm, n_ilhas: int, cuts_by_side: Sequence[tuple[float, float]]) -> int:
    """Fecha somente furos inferiores/laterais (cano permanece aberto) e empacota novas tampas sem sobreposicao UV."""
    cap_faces: set[Any] = set()
    for _ in range(4):
        _sanitizar_borda_bm(bm, manter_ilhas=n_ilhas)
        cap_faces = {f for f in cap_faces if f.is_valid}
        loops_inf = _extrair_ciclos_inferiores(bm, cuts_by_side)
        if not loops_inf:
            break
        ret_hf = bmesh.ops.holes_fill(bm, edges=[e for lp in loops_inf for e in lp], sides=0)
        cap_faces.update(f for f in ret_hf.get("faces", []) if f.is_valid)
        for lp in _extrair_ciclos_inferiores(bm, cuts_by_side):
            cap_faces.update(f for f in _fechar_loop_fan_orientado(bm, lp) if f.is_valid)
        if (ngons := [f for f in bm.faces if f.is_valid and len(f.verts) > 3]):
            t_ret = bmesh.ops.triangulate(bm, faces=ngons)
            cap_faces = {f for f in cap_faces if f.is_valid} | {f for f in t_ret.get("faces", []) if f.is_valid}
        _pr._colapsar_faces_degeneradas(bm, area_min=1e-12)
        cap_faces = {f for f in cap_faces if f.is_valid}
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    _pr._garantir_orientacao_externa_bm(bm)
    if cap_faces and (uv_lay := bm.loops.layers.uv.active) is not None:
        ratios, occ = _coletar_uv_stats(bm, uv_lay, excluir=cap_faces)
        _empacotar_faces_uv(bm, cap_faces, uv_lay, ratios, occ)
    return sum(1 for e in bm.edges if len(e.link_faces) == 1)


def _limpar_casca_e_sola_botas(peca_obj, limite_triangulos: int | None = None) -> bool:
    """Extrai casca externa de parede unica com cano aberto e fecha apenas furos inferiores."""
    _exigir_bpy()
    if len(peca_obj.data.polygons) < 120:
        return False
    n_original = len(peca_obj.data.polygons)
    cavidade = False
    h8 = tuple(Vector((math.cos(0.25 * math.pi * k), math.sin(0.25 * math.pi * k), 0.0)) for k in range(8))
    bm, to_del, cuts_by_side = bmesh.new(), [], []
    try:
        bm.from_mesh(peca_obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        [s.ensure_lookup_table() for s in (bm.verts, bm.faces)]
        comps = _ilhas_bm(bm.faces, lambda f: [f2 for e in f.edges for f2 in e.link_faces])
        for comp in comps:
            pts, vmap, f_list = [], {}, list(comp)
            bvh_c = BVHTree.FromPolygons(pts, [[vmap[v.index] if v.index in vmap else (vmap.setdefault(v.index, len(pts)), pts.append(v.co.copy()))[0] for v in f.verts] for f in f_list])
            z0 = min(p.z for p in pts)
            h, top = max(max(p.z for p in pts) - z0, 1e-4), [p for p in pts if p.z >= z0 + 0.72 * max(max(p.z for p in pts) - z0, 1e-4)] or pts
            scx, scy, ext_faces, trapped = sum(p.x for p in top) / len(top), sum(p.y for p in top) / len(top), set(), 0
            cuts_by_side.append((sum(p.x for p in pts) / len(pts), z0 + 0.70 * h))
            for f in (f for f in f_list if f.normal.length >= 1e-8):
                n, c = f.normal.normalized(), f.calc_center_median()
                dirs = (n, *((n + 0.40 * (math.cos(a) * (t1 := n.orthogonal().normalized()) + math.sin(a) * n.cross(t1).normalized())).normalized() for a in (0.0, 1.57, 3.14, 4.71)))
                if (c.z < z0 + 0.90 * h and all(bvh_c.ray_cast(c + n * 0.0008, hd, 1.0)[0] is not None for hd in h8)) or not any(bvh_c.ray_cast(c + n * 0.0005, d, 1.0)[0] is None for d in dirs):
                    trapped += 1
                elif not (c.z >= z0 + 0.80 * h and (rad := Vector((c.x - scx, c.y - scy, 0.0))).length > 1e-4 and rad.normalized().dot(Vector((n.x, n.y, 0.0))) < -0.15):
                    ext_faces.add(f)
            if not ext_faces:
                continue
            keep = set(max(_ilhas_bm(list(ext_faces), lambda f, s=ext_faces: [f2 for e in f.edges for f2 in e.link_faces if f2 in s]), key=len))
            top_cap = {f for f in keep if f.calc_center_median().z >= z0 + 0.85 * h and abs(f.normal.normalized().z) > 0.65}
            # Uma tampa simples tem apenas o contorno ou um vértice central.
            # Um anel interno coplanar exige reconstrução mesmo sem cavidade.
            sola = {f for f in keep if all(v.co.z <= z0 + 1e-5 for v in f.verts)}
            internos = {v for f in sola for v in f.verts if all(g in sola for g in v.link_faces)}
            simples = bool(sola) and len(internos) <= 1
            if trapped >= 12:
                cavidade = True
            if (trapped >= 12 or (top_cap and not simples)) and (sub2 := _ilhas_bm(list(k2 := keep - top_cap), lambda f, s=k2: [f2 for e in f.edges for f2 in e.link_faces if f2 in s])):
                kept_set = set(max(sub2, key=len))
                to_del.extend(f for f in f_list if f not in kept_set)
        if not to_del:
            return False
        bmesh.ops.delete(bm, geom=to_del, context="FACES")
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
        n_open = _fechar_furos_inferiores_e_caps_uv(bm, len(comps), cuts_by_side)
        bm.to_mesh(peca_obj.data)
        peca_obj.data.update()
    finally:
        bm.free()

    lim_tris = int(limite_triangulos) if (limite_triangulos and int(limite_triangulos) >= 800) else 12000
    if cavidade:
        # Reservar espaço para ambas as paredes e o aro na solidificação.
        lim_tris = min(lim_tris, n_original)
    for lim_m in (180, 60):
        n_cur = len(peca_obj.data.polygons)
        alvo_cur = max(400, (lim_tris - 2 * n_open - lim_m) // 2)
        if (2 * n_cur + 2 * n_open) <= lim_tris - 60 and (lim_m == 180 or n_cur <= alvo_cur):
            break
        mod = peca_obj.modifiers.new("SmartFitDecimateBota", "DECIMATE")
        mod.decimate_type, mod.ratio, mod.use_collapse_triangulate = "COLLAPSE", min(0.99, float(alvo_cur) / float(max(n_cur, 1))), True
        bpy.context.view_layer.objects.active = peca_obj
        peca_obj.select_set(True)
        bpy.ops.object.modifier_apply(modifier=mod.name)
        peca_obj.select_set(False)
        bm2 = bmesh.new()
        try:
            bm2.from_mesh(peca_obj.data)
            n_open = _fechar_furos_inferiores_e_caps_uv(bm2, len(comps), cuts_by_side)
            bm2.to_mesh(peca_obj.data)
            peca_obj.data.update()
        finally:
            bm2.free()
    return True


def _alargar_sola_botas_xy(corpo_obj, foot_centers: Sequence[tuple[Sequence[Any], float, float]], c_min_z: float, s_corpo: float, folga_eff: float) -> None:
    """Alarga suavemente o contorno inferior da sola em XY (teto 1.06x) para evitar dobra de floor_z."""
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    try:
        z_hi = c_min_z + 0.055 * s_corpo
        for p_side, fcx, fcy in foot_centers:
            ns = min(1.06, max([1.0] + [(r + folga_eff + 0.003 - sd) / r for v in p_side if v.co.z <= c_min_z + 0.015 for loc, nrm, _, _ in (bvh_c.find_nearest(v.co),) if loc is not None and nrm is not None and (sd := float((v.co - loc).dot(nrm))) < folga_eff + 0.002 and (r := math.hypot(v.co.x - fcx, v.co.y - fcy)) > 0.015]))
            for v in ([v for v in p_side if v.co.z < z_hi] if ns > 1.002 else ()):
                s_loc = 1.0 + (ns - 1.0) * (t := _clamp((z_hi - v.co.z) / max(0.045 * s_corpo, 1e-4), 0.0, 1.0)) * t * (3.0 - 2.0 * t)
                v.co.x, v.co.y = fcx + (v.co.x - fcx) * s_loc, fcy + (v.co.y - fcy) * s_loc
    finally:
        bm_c.free()


def _mapear_xy_bota_faixas(
    p_side: Sequence[Any], leg_pts: Sequence[Any], z_lo: float, z_hi: float, foot_z: float,
    folga_eff: float, folga_sobre_eff: float, s_corpo: float, *, reserve_wall_m: float = 0.0,
) -> tuple[float, float]:
    """Alinha perna/pe da bota em 8 faixas verticais contra a uniao base+calcas e retorna centroide da sola."""
    nb = 8
    bc_c, pc_c = _curvas_bandas_xy(leg_pts, [v.co for v in p_side], z_lo, z_hi, nb, 0.02, 0.98, 0.02, 0.98)
    span_z = max(z_hi - z_lo, 1e-4)
    z_split = foot_z + 0.025
    wall_pad = 2.0 * reserve_wall_m
    px_foot = max(0.002, 2.0 * folga_eff + 0.006 * s_corpo - wall_pad)
    py_foot = max(0.002, 2.0 * folga_eff + 0.010 * s_corpo - wall_pad)
    pxy_calf = max(0.002, 2.0 * max(folga_eff, folga_sobre_eff) + 0.006 * s_corpo - wall_pad)
    pads_x = _suavizar_curva([px_foot if (z_lo + (i + 0.5) * span_z / nb) <= z_split else pxy_calf for i in range(nb)])
    pads_y = _suavizar_curva([py_foot if (z_lo + (i + 0.5) * span_z / nb) <= z_split else pxy_calf for i in range(nb)])
    lerp = lambda c, i0, i1, f: c[i0] + (c[i1] - c[i0]) * f  # noqa: E731
    for v in p_side:
        pos = _clamp((float(v.co.z) - z_lo) / span_z, 0.0, 1.0) * (nb - 1)
        i0 = int(pos)
        i1, f = min(i0 + 1, nb - 1), pos - i0
        bx0, bx1, by0, by1 = _avaliar_curva(bc_c, pos)
        px0, px1, py0, py1 = _avaliar_curva(pc_c, pos)
        pad_x, pad_y = lerp(pads_x, i0, i1, f), lerp(pads_y, i0, i1, f)
        bcx, bcy, pcx, pcy = 0.5 * (bx0 + bx1), 0.5 * (by0 + by1), 0.5 * (px0 + px1), 0.5 * (py0 + py1)
        sx = _clamp((max(bx1 - bx0, 0.04) + pad_x) / max(px1 - px0, 0.04), 0.45, 1.75)
        sy = _clamp((max(by1 - by0, 0.04) + pad_y) / max(py1 - py0, 0.04), 0.45, 1.75)
        sy_f = _clamp(((by1 - bcy) + 0.5 * pad_y) / max(py1 - pcy, 0.02), 0.80 * sy, 1.25 * sy)
        sy_b = _clamp(((bcy - by0) + 0.5 * pad_y) / max(pcy - py0, 0.02), 0.80 * sy, 1.25 * sy)
        vy = float(v.co.y)
        v.co.x = bcx + (float(v.co.x) - pcx) * sx
        v.co.y = bcy + (vy - pcy) * (sy_f if vy >= pcy else sy_b)
    return 0.5 * (bc_c[0][0] + bc_c[1][0]), 0.5 * (bc_c[2][0] + bc_c[3][0])


def posicionar_botas_anatomico(
    peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.008,
    sobre_objs: Sequence[Any] | None = None, sobre_glbs: Sequence[str] | None = None,
    folga_sobre_m: float = 0.0025, limite_triangulos: int | None = None,
) -> dict[str, Any]:
    """Separa L/R, extrai cano aberto, ajusta 8 faixas sobre base+calcas e solidifica com espessura >= 2mm."""
    if (prep := _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m)) is None:
        return {"aplicado": False, "motivo": "malha_vazia"}
    info, sign_l, folga_eff = prep
    c_verts, s_corpo, c_min_z, cx = info["c_verts"], info["s_corpo"], info["c_min_z"], info["cx"]
    az = [float(_bone_world_pos(rig_obj, b).z) for bn in ("Foot.L", "Foot.R", "LeftFoot", "RightFoot") if (b := _get_bone(rig_obj, bn)) is not None]
    kz = [float(_bone_world_pos(rig_obj, b).z) for bn in ("LowerLeg.L", "LowerLeg.R", "LeftLowerLeg", "RightLowerLeg") if (b := _get_bone(rig_obj, bn)) is not None]
    foot_z = (sum(az) / len(az)) if az else (c_min_z + 0.05 * s_corpo)
    calf_top_z = (foot_z + 0.65 * max((sum(kz) / len(kz)) - foot_z, 0.12 * s_corpo)) if (az and kz) else (c_min_z + 0.36 * s_corpo)

    snap_sobre, alvo_comb = None, None
    try:
        sobre_list = [o for o in (sobre_objs or ()) if o is not None and getattr(o, "type", None) == "MESH" and o.data.vertices]
        if sobre_glbs:
            imp_objs, snap_sobre = _importar_sob_seguro(peca_obj, sobre_glbs)
            sobre_list.extend(imp_objs)
        layered = bool(sobre_list)
        folga_sobre_eff = max(float(folga_sobre_m), 0.0018)
        folga_alvo = folga_sobre_eff if layered else folga_eff
        alvo_comb = construir_alvo_sobre_externo(corpo_obj, sobre_list) if layered else None
        alvo_eff = alvo_comb if alvo_comb is not None else corpo_obj
        alvo_pts = list(c_verts) + [o.matrix_world @ v.co for o in sobre_list for v in o.data.vertices]

        if sum(1 for i in _ilha_indices_bmesh(peca_obj) if len(i) >= max(12, int(0.05 * len(peca_obj.data.vertices)))) < 2:
            separar_ponte_e_sombra_lr(peca_obj, cortar_sombra_chao=True)
        casca_limpa = _limpar_casca_e_sola_botas(peca_obj, limite_triangulos=limite_triangulos)
        lado_l, lado_r = _dividir_ilhas_lr(peca_obj, sign_l)
        verts, rotacionados, foot_centers = peca_obj.data.vertices, 0, []
        for side, pfx, idxs, s_dir in (x for x in (("L", "Left", lado_l, sign_l), ("R", "Right", lado_r, -sign_l)) if x[2]):
            fbx = float(_bone_world_pos(rig_obj, fb).x) if (fb := _get_bone(rig_obj, f"Foot.{side}", f"{pfx}Foot")) is not None else (float(_bone_world_pos(rig_obj, llb, tail=True).x) if (llb := _get_bone(rig_obj, f"LowerLeg.{side}", f"{pfx}LowerLeg")) is not None else None)
            leg_c = [v for v in alvo_pts if c_min_z <= v.z <= calf_top_z and (v.x - cx) * s_dir > 0.01 * s_corpo] or [v for v in alvo_pts if c_min_z <= v.z <= calf_top_z] or alvo_pts
            leg_s = ([v for v in leg_c if abs(v.x - fbx) < 0.18 * s_corpo] or leg_c) if fbx is not None else leg_c
            p_side = [verts[i] for i in idxs]
            _pw, _pd, p_h, p_cx, p_cy, pz_min, _ = _medir_peca_pctl(p_side, 0.02, 0.98)
            if (ly := [float(v.co.y) for v in p_side if v.co.z <= pz_min + 0.30 * p_h]) and (hy := [float(v.co.y) for v in p_side if v.co.z >= pz_min + 0.70 * p_h]) and ((sum(ly) / len(ly)) - (sum(hy) / len(hy))) < -0.015 * p_h:
                rotacionados += 1
                for v in p_side:
                    v.co.x, v.co.y = 2.0 * p_cx - v.co.x, 2.0 * p_cy - v.co.y
            sz = _clamp(max(calf_top_z - c_min_z, 0.14 * s_corpo) / p_h, 0.50, 1.80)
            for v in p_side:
                v.co.z = c_min_z + (v.co.z - pz_min) * sz
            fcx, fcy = _mapear_xy_bota_faixas(p_side, leg_s, c_min_z, c_min_z + p_h * sz, foot_z, folga_eff, folga_sobre_eff, s_corpo, reserve_wall_m=(0.0030 if casca_limpa else 0.0))
            foot_centers.append((p_side, fcx, fcy))
        _alargar_sola_botas_xy(alvo_eff, foot_centers, c_min_z, s_corpo, folga_eff)
        peca_obj.data.update()

        if casca_limpa:
            z_sole_in = c_min_z - folga_alvo
            z_sole_floor = z_sole_in - 0.0030
            emp = _push_outside_body(peca_obj, alvo_eff, folga_alvo, floor_z=z_sole_in)
            emp1, _ct, _pv, _msd, _df = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered, floor_z=z_sole_in)
            emp += emp1
            _solidificar_para_fora_com_uv(peca_obj, alvo_eff, thickness_m=0.0030)
            for v in peca_obj.data.vertices:
                if v.co.z < z_sole_floor:
                    v.co.z = z_sole_floor
            peca_obj.data.update()
            nao_manifold = _limpar_topologia_smart_fit(peca_obj)
            emp2, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered, floor_z=z_sole_floor)
            emp += emp2
            if col_tri > 0 or pen_v > 0:
                emp3, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, layered, floor_z=z_sole_floor)
                emp += emp3
            res: dict[str, Any] = {
                "aplicado": True, "metodo": "botas_anatomico", "folga_m": float(folga_eff),
                "empurrados": int(emp), "nao_manifold": int(nao_manifold),
                "distancia_min_m": round(float(dist_final), 6), "signed_dist_min_m": round(float(min_sd), 6),
                "colisoes_tri": int(col_tri), "penetracoes_verts": int(pen_v),
                "rotacionados_180": int(rotacionados), "casca_limpa": True,
            }
        else:
            res = _finalizar_armadura(peca_obj, alvo_eff, folga_alvo, "botas_anatomico", floor_z=c_min_z, desencruzar=True, rotacionados_180=int(rotacionados), casca_limpa=False)
            if layered:
                emp_d, col_tri, pen_v, min_sd, dist_final = _garantir_colisao_dupla(peca_obj, alvo_eff, corpo_obj, folga_alvo, folga_eff, True, floor_z=c_min_z)
                res.update({"empurrados": int(res["empurrados"]) + int(emp_d), "colisoes_tri": int(col_tri), "penetracoes_verts": int(pen_v), "signed_dist_min_m": round(float(min_sd), 6), "distancia_min_m": round(float(dist_final), 6)})
        if layered:
            col_s, dist_s = _medir_colisao_sobre(peca_obj, sobre_list)
            if col_s > 0:
                emp_s, _c2, _p2, _sd2, _df2 = _garantir_zero_colisao_bvh(peca_obj, alvo_eff, folga_alvo, floor_z=c_min_z)
                res["empurrados"] = int(res["empurrados"]) + int(emp_s)
                col_s, dist_s = _medir_colisao_sobre(peca_obj, sobre_list)
            res["colisoes_sobre_tri"], res["distancia_min_sobre_m"] = int(col_s), round(float(dist_s), 6)
        _normalizar_densidade_uv_armadura(peca_obj)
        return res
    finally:
        _limpar_temp_sobre(peca_obj, alvo_comb, snap_sobre)
