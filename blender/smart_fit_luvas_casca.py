"""Reconstrucao de casca oca, fechamento de furos e UV do forro para luvas (camada L1/L2)."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_armadura import _clamp
    from .smart_fit_contato import BVHTree, Vector, _bvh_mundo, bmesh, bpy
    from .smart_fit_elmo import _percentil
    from .smart_fit_pares import _gravar_bm
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_armadura import _clamp  # type: ignore[import-not-found]
    from smart_fit_contato import BVHTree, Vector, _bvh_mundo, bmesh, bpy  # type: ignore[import-not-found]
    from smart_fit_elmo import _percentil  # type: ignore[import-not-found]
    from smart_fit_pares import _gravar_bm  # type: ignore[import-not-found]

__all__ = [
    "_sstep", "_pctl", "_ilhas_bm", "_empacotar_forro_uv_grid", "_sanitizar_borda_bm",
    "_fechar_furos_nao_punho", "_sanitizar_e_fechar", "_tentar_extrair_casca_externa",
    "_orientar_normais_fora", "_solidificar_para_fora_com_uv", "_subdividir_arestas_longas_mao",
    "_garantir_densidade_uv_limpa",
]


def _sstep(t: float) -> float:
    x = _clamp(t, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _pctl(vals: Sequence[float], q: float, padrao: float = 0.0) -> float:
    return _percentil(sorted(float(v) for v in vals), q) if vals else float(padrao)


def _uv_area(uvs: Sequence[tuple[float, float]]) -> float:
    (ax, ay), (bx, by), (cx, cy) = uvs[0], uvs[1], uvs[2]
    return 0.5 * abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay))


def _ilhas_bm(elems, adj_fn) -> list[list[Any]]:
    seen, comps = set(), []
    for e0 in elems:
        if e0.index in seen:
            continue
        st, comp = [e0], []
        seen.add(e0.index)
        while st:
            comp.append(cur := st.pop())
            for nb in adj_fn(cur):
                if nb.index not in seen:
                    seen.add(nb.index)
                    st.append(nb)
        comps.append(comp)
    return comps


def _tri_toca_celula(uvs: tuple[tuple[float, float], ...], cx: float, cy: float, r2: float) -> bool:
    (ax, ay), (bx, by), (cx0, cy0) = uvs
    d1 = (cx - bx) * (ay - by) - (ax - bx) * (cy - by)
    d2 = (cx - cx0) * (by - cy0) - (bx - cx0) * (cy - cy0)
    d3 = (cx - ax) * (cy0 - ay) - (cx0 - ax) * (cy - ay)
    if not ((d1 < 0.0 or d2 < 0.0 or d3 < 0.0) and (d1 > 0.0 or d2 > 0.0 or d3 > 0.0)):
        return True
    for (px, py), (qx, qy) in (((ax, ay), (bx, by)), ((bx, by), (cx0, cy0)), ((cx0, cy0), (ax, ay))):
        dx, dy = qx - px, qy - py
        t = _clamp(((cx - px) * dx + (cy - py) * dy) / c2, 0.0, 1.0) if (c2 := dx * dx + dy * dy) > 1e-16 else 0.0
        if (cx - px - t * dx) ** 2 + (cy - py - t * dy) ** 2 <= r2:
            return True
    return False


def _buscar_slot(
    rows: list[int], hints: dict[tuple[int, int], int], full_mask: int, grid: int, w_t: int, h_t: int,
) -> tuple[int, int] | None:
    for gy in range(hints.get((w_t, h_t), 2), grid - 1 - h_t):
        busy = 0
        for dy in range(h_t):
            busy |= rows[gy + dy]
        m, cur, rem = full_mask ^ busy, 1, w_t - 1
        while rem > 0 and m:
            d = cur if cur < rem else rem
            m, rem, cur = m & (m >> d), rem - d, cur << 1
        if m:
            gx = (m & -m).bit_length() - 1
            fill = ((1 << w_t) - 1) << gx
            for dy in range(h_t):
                rows[gy + dy] |= fill
            hints[(w_t, h_t)] = gy
            return (gx, gy)
    hints[(w_t, h_t)] = grid
    return None


def _empacotar_forro_uv_grid(bm, target_faces: set[Any], uv_lay, grid: int = 448) -> None:
    """Empacota faces alvo em retangulos livres disjuntos O(N) via bitmask de linhas."""
    if uv_lay is None or not target_faces:
        return
    ratios, full_mask, lim_wh, pad_uv, hints = [], (1 << grid) - 1, grid - 5, 0.12 / float(grid), {}
    rows = [full_mask if gy < 2 or gy >= grid - 2 else (full_mask ^ (((1 << (grid - 4)) - 1) << 2)) for gy in range(grid)]
    r2 = ((0.75 / float(grid)) + 0.0008) ** 2
    for f in bm.faces:
        if len(f.verts) >= 3 and f not in target_faces:
            uvs = tuple((float(lp[uv_lay].uv.x), float(lp[uv_lay].uv.y)) for lp in f.loops[:3])
            if (au := _uv_area(uvs)) > 1e-10 and (a3 := f.calc_area()) > 1e-6:
                ratios.append(au / a3)
            gy0 = max(2, min(grid - 3, int(math.floor(min(u[1] for u in uvs) * grid)) - 1))
            gy1 = max(2, min(grid - 3, int(math.floor(max(u[1] for u in uvs) * grid)) + 1))
            gx0 = max(2, min(grid - 3, int(math.floor(min(u[0] for u in uvs) * grid)) - 1))
            gx1 = max(2, min(grid - 3, int(math.floor(max(u[0] for u in uvs) * grid)) + 1))
            for gy in range(gy0, gy1 + 1):
                for gx in range(gx0, gx1 + 1):
                    if not ((rows[gy] >> gx) & 1) and _tri_toca_celula(uvs, (gx + 0.5) / float(grid), (gy + 0.5) / float(grid), r2):
                        rows[gy] |= 1 << gx
    r_alvo = _clamp(_pctl(ratios, 0.5, 1.0), 0.35, 3.0)
    free_cells = sum(grid - rows[gy].bit_count() for gy in range(2, grid - 2))
    need_total = sum(
        max(1.0, 2.0 * max(1e-7, float(f.calc_area()) * r_alvo) * (grid * grid) / 0.8)
        for f in target_faces if f.is_valid and len(f.verts) >= 3
    )
    r_pack = r_alvo * _clamp(0.55 * free_cells / max(need_total, 1.0), 0.15, 1.0)
    for f in sorted(target_faces, key=lambda x: x.calc_area(), reverse=True):
        if not f.is_valid or len(f.verts) < 3:
            continue
        a2_des, slot = max(1e-7, float(f.calc_area()) * r_pack), None
        for mul in (1.0, 0.55, 0.25):
            need_c = max(1.0, 2.0 * a2_des * mul * (grid * grid) / 0.8)
            s = max(1, min(lim_wh, math.ceil(math.sqrt(need_c))))
            h_sq, w_st = max(1, min(lim_wh, math.ceil(need_c / s))), min(lim_wh, math.ceil(need_c))
            cands = [(s, h_sq), (h_sq, s), (w_st, 1), (1, w_st)] + ([(1, 1)] if mul < 0.3 else [])
            if (got := next(((*res, wt, ht) for wt, ht in cands if (res := _buscar_slot(rows, hints, full_mask, grid, wt, ht)) is not None), None)) is not None:
                slot = got
                break
        if slot is None:
            uv_tri = ((0.002, 0.002), (0.004, 0.002), (0.002, 0.004))
        else:
            u0, v0 = slot[0] / float(grid) + pad_uv, slot[1] / float(grid) + pad_uv
            du_m, dv_m = max(slot[2] / float(grid) - 2.0 * pad_uv, 1e-4), max(slot[3] / float(grid) - 2.0 * pad_uv, 1e-4)
            uv_tri = ((u0, v0), (u0 + du_m, v0), (u0, v0 + _clamp((2.0 * a2_des) / du_m, 0.20 * dv_m, dv_m)))
        for lp, p_uv in zip(f.loops, uv_tri):
            lp[uv_lay].uv = p_uv


def _sanitizar_borda_bm(bm, manter_ilhas: int = 2) -> None:
    for _ in range(8):
        [s.ensure_lookup_table() for s in (bm.verts, bm.edges, bm.faces)]
        if (wires := [e for e in bm.edges if e.is_wire]):
            bmesh.ops.delete(bm, geom=wires, context="EDGES")
        seen_f, drop = set(), set()
        for f in bm.faces:
            if (k := frozenset(f.verts)) in seen_f:
                drop.add(f)
            else:
                seen_f.add(k)
            if sum(1 for e in f.edges if e.is_boundary) >= 2 and f.calc_area() < 1e-7:
                drop.add(f)
        for e in bm.edges:
            if len(e.link_faces) > 2:
                drop.update(e.link_faces)
            elif len(e.link_faces) == 2:
                f0, f1 = e.link_faces[0], e.link_faces[1]
                l0 = next((lp for lp in f0.loops if lp.edge == e), None)
                l1 = next((lp for lp in f1.loops if lp.edge == e), None)
                if l0 is not None and l1 is not None and l0.vert == l1.vert:
                    drop.add(f0)
                    drop.add(f1)
        for v in bm.verts:
            if sum(1 for e in v.link_edges if e.is_boundary) > 2 and (c := [f for f in v.link_faces if any(e.is_boundary for e in f.edges)]):
                drop.add(min(c, key=lambda f: f.calc_area()))
        if not drop:
            break
        bmesh.ops.delete(bm, geom=list(drop), context="FACES")
        if (loose := [v for v in bm.verts if not v.link_faces]):
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    comps = sorted(_ilhas_bm(bm.verts, lambda v: [e.other_vert(v) for e in v.link_edges]), key=len, reverse=True)
    if len(comps) > manter_ilhas and (drop_v := [v for comp in comps[manter_ilhas:] for v in comp]):
        bmesh.ops.delete(bm, geom=drop_v, context="VERTS")
    bm.verts.index_update()


def _fechar_furos_nao_punho(bm) -> int:
    [s.ensure_lookup_table() for s in (bm.verts, bm.edges, bm.faces)]
    bm.verts.index_update()
    bm.edges.index_update()
    comps = _ilhas_bm(bm.verts, lambda v: [e.other_vert(v) for e in v.link_edges])
    comp_of = {
        v.index: (ci, max(z1c - z0c, 1e-4))
        for ci, cp in enumerate(comps)
        for z0c, z1c in ((min(u.co.z for u in cp), max(u.co.z for u in cp)),)
        for v in cp
    }
    seen, by_comp = set(), {}
    for e in bm.edges:
        if not e.is_boundary or e.index in seen:
            continue
        lp, cur = [], e
        while cur is not None and cur.index not in seen:
            seen.add(cur.index)
            lp.append(cur)
            cur = next((e2 for v in cur.verts for e2 in v.link_edges if e2.is_boundary and e2.index not in seen), None)
        if lp:
            by_comp.setdefault(comp_of[lp[0].verts[0].index], []).append(lp)
    non_cuff = []
    for (_, hc), loops in by_comp.items():
        if len(loops) < 2:
            continue
        z_best = min(v.co.z for lp in loops for edge in lp for v in edge.verts)
        cuff = min(
            loops,
            key=lambda lp: (
                0 if min(v.co.z for edge in lp for v in edge.verts) <= z_best + 0.04 * hc else 1,
                -sum(edge.calc_length() for edge in lp),
                -len(lp),
            ),
        )
        non_cuff.extend(lp for lp in loops if lp is not cuff)
    if not (to_fill := [edge for lp in non_cuff for edge in lp]):
        return 0
    before = set(bm.faces)
    caps = {f for f in bmesh.ops.holes_fill(bm, edges=to_fill, sides=0).get("faces", []) if f.is_valid}
    if (ng := [f for f in caps if len(f.verts) > 3]):
        tri_faces = bmesh.ops.triangulate(bm, faces=ng).get("faces", [])
        caps = {f for f in caps if f.is_valid} | {f for f in tri_faces if f.is_valid}
    for lp in non_cuff:
        if not (rem := [ed for ed in lp if ed.is_valid and ed.is_boundary]):
            continue
        vs_lp = list({v for ed in rem for v in ed.verts})
        vc = bm.verts.new(sum((v.co for v in vs_lp), Vector()) / float(len(vs_lp)))
        for ed in rem:
            if not ed.link_faces:
                continue
            v0, v1 = next(((lp0.vert, lp0.link_loop_next.vert) for lp0 in ed.link_faces[0].loops if lp0.edge == ed), (ed.verts[0], ed.verts[1]))
            try:
                caps.add(bm.faces.new((v1, v0, vc)))
            except ValueError:
                pass
    caps = {f for f in caps if f.is_valid}
    for _ in range(3):
        flipped = 0
        for f in caps:
            bad_v, ok_v = 0, 0
            for lp in f.loops:
                if len(lp.edge.link_faces) == 2:
                    of = lp.edge.link_faces[1] if lp.edge.link_faces[0] == f else lp.edge.link_faces[0]
                    if of in before and (olp := next((lp2 for lp2 in of.loops if lp2.edge == lp.edge), None)) is not None:
                        if olp.vert == lp.vert:
                            bad_v += 1
                        else:
                            ok_v += 1
            if bad_v > ok_v:
                f.normal_flip()
                flipped += 1
        if flipped == 0:
            break
    uv_lay = bm.loops.layers.uv.active
    if uv_lay is not None and caps:
        _empacotar_forro_uv_grid(bm, caps, uv_lay, grid=448)
    bm.verts.index_update()
    return len(caps)


def _sanitizar_e_fechar(bm, manter_ilhas: int = 2) -> int:
    for _ in range(3):
        _sanitizar_borda_bm(bm, manter_ilhas=manter_ilhas)
        if _fechar_furos_nao_punho(bm) == 0:
            break
    _sanitizar_borda_bm(bm, manter_ilhas=manter_ilhas)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    return sum(1 for e in bm.edges if e.is_boundary)


def _tentar_extrair_casca_externa(peca_obj, limite_triangulos: int | None = None) -> bool:
    """Extrai pele externa de punho com teto cego e ajusta ao orcamento apos solidify."""
    if len(peca_obj.data.polygons) < 400:
        return False
    bm = bmesh.new()
    bm.from_mesh(peca_obj.data)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
    if (ngs := [f for f in bm.faces if len(f.verts) > 3]):
        bmesh.ops.triangulate(bm, faces=ngs)
    bm.normal_update()
    [s.ensure_lookup_table() for s in (bm.verts, bm.faces)]
    bvh = BVHTree.FromBMesh(bm)
    ray_dirs = [Vector((0.0, 0.0, 1.0))] + [
        d
        for k in range(12)
        for a in (2.0 * math.pi * k / 12.0,)
        for d in (Vector((math.cos(a), math.sin(a), 0.0)), Vector((math.cos(a) * 0.8, math.sin(a) * 0.8, 0.6)).normalized())
    ]
    z0, z1 = min(v.co.z for v in bm.verts), max(v.co.z for v in bm.verts)
    h, mid_x, seeds, dead_end = max(z1 - z0, 1e-4), _pctl([v.co.x for v in bm.verts], 0.5, 0.0), set(), False
    trapped = {
        f.index
        for f in bm.faces
        if f.normal.length >= 1e-8
        and f.calc_center_median().z >= z0 + 0.05 * h
        and (
            (not (pos := [d for d in ray_dirs if d.dot(f.normal) > 0.12]) and z0 + 0.15 * h < f.calc_center_median().z < z0 + 0.80 * h)
            or (pos and all(bvh.ray_cast(f.calc_center_median() + f.normal * 0.0008, d, 0.30)[0] is not None for d in pos))
        )
    }
    for xs in ([v.co.x for v in bm.verts if v.co.x < mid_x], [v.co.x for v in bm.verts if v.co.x >= mid_x]):
        if xs:
            cx_i = _pctl(xs, 0.5, 0.0)
            lt, nt, fit, _ = bvh.ray_cast(Vector((cx_i, 0.0, z0 + 0.15 * h)), Vector((0.0, 0.0, 1.0)), 0.85 * h)
            if lt is not None and fit in trapped and nt.z < -0.10 and lt.z < z0 + 0.86 * h:
                dead_end = True
                seeds.add(fit)
            seeds.update(
                fi
                for zf in (0.25, 0.40, 0.55, 0.65)
                for ad in range(0, 360, 45)
                for loc, _, fi, _ in (bvh.ray_cast(Vector((cx_i, 0.0, z0 + zf * h)), Vector((math.cos(math.radians(ad)), math.sin(math.radians(ad)), 0.0)), 0.08),)
                if loc is not None and fi in trapped
            )
    pocket, stack = set(seeds), list(seeds)
    while dead_end and stack:
        nbs = {f2.index for e in bm.faces[stack.pop()].edges for f2 in e.link_faces if f2.index in trapped and f2.index not in pocket}
        pocket.update(nbs)
        stack.extend(nbs)
    if not dead_end or len(pocket) < 100 or len(pocket) >= int(0.85 * len(bm.faces)):
        bm.free()
        return False
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in pocket], context="FACES")
    if (loose := [v for v in bm.verts if not v.link_faces]):
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    if len(bm.verts) > 1500:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.00025)
        bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=list(bm.edges))
    n_open = _sanitizar_e_fechar(bm, manter_ilhas=2)
    _gravar_bm(peca_obj, bm)
    lim_tris = int(limite_triangulos) if (limite_triangulos and int(limite_triangulos) >= 800) else 6000
    for lim_m in (2050, 1450):
        n_cur = len(peca_obj.data.polygons)
        alvo_cur = max(400, (lim_tris - 2 * n_open - lim_m) // 2)
        if n_cur <= alvo_cur and (lim_m == 1450 or (2 * n_cur + 2 * n_open) <= lim_tris):
            break
        mod = peca_obj.modifiers.new("SmartFitDecimateLuva", "DECIMATE")
        mod.decimate_type, mod.ratio, mod.use_collapse_triangulate = "COLLAPSE", min(0.99, float(alvo_cur) / float(max(n_cur, 1))), True
        bpy.context.view_layer.objects.active = peca_obj
        peca_obj.select_set(True)
        bpy.ops.object.modifier_apply(modifier=mod.name)
        peca_obj.select_set(False)
        bm2 = bmesh.new()
        bm2.from_mesh(peca_obj.data)
        n_open = _sanitizar_e_fechar(bm2, manter_ilhas=2)
        _gravar_bm(peca_obj, bm2)
    return True


def _orientar_normais_fora(bm, bvh_c) -> dict[int, Any]:
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    bm.faces.ensure_lookup_table()
    bm.verts.index_update()
    for comp in _ilhas_bm(bm.faces, lambda f: [f2 for e in f.edges for f2 in e.link_faces]):
        if sum(1 if bn is not None and f.normal.dot(bn) >= 0.0 else -1 for f in comp for _, bn, _, _ in (bvh_c.find_nearest(f.calc_center_median()),)) < 0:
            for f in comp:
                f.normal_flip()
    bm.normal_update()
    nv: dict[int, Any] = {}
    for v in bm.verts:
        _, bn, _, _ = bvh_c.find_nearest(v.co)
        bn_n = bn.normalized() if bn is not None and bn.length > 1e-8 else None
        n = v.normal.normalized() if v.normal.length > 1e-8 else (bn_n or Vector((0.0, 0.0, 1.0)))
        nv[v.index] = (n + bn_n).normalized() if (bn_n is not None and n.dot(bn_n) < 0.0 and (n + bn_n).length > 1e-6) else (bn_n if bn_n is not None and n.dot(bn_n) < 0.0 else n)
    for _ in range(3):
        nv = {v.index: (avg.normalized() if (avg := sum((nv[e.other_vert(v).index] for e in v.link_edges), nv[v.index])).length > 1e-8 else nv[v.index]) for v in bm.verts}
    return nv


def _solidificar_para_fora_com_uv(peca_obj, corpo_obj, thickness_m: float = 0.0012) -> None:
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    bm = bmesh.new()
    try:
        bm.from_mesh(peca_obj.data)
        _sanitizar_borda_bm(bm, manter_ilhas=2)
        [s.ensure_lookup_table() for s in (bm.verts, bm.faces, bm.edges)]
        nv = _orientar_normais_fora(bm, bvh_c)
        bm.faces.index_update()
        bvh_self = BVHTree.FromBMesh(bm)
        uv_lay, orig_v, orig_f, orig_open = bm.loops.layers.uv.active, list(bm.verts), list(bm.faces), [e for e in bm.edges if e.is_boundary]
        inner_pos = {v: v.co.copy() for v in orig_v}
        max_ray = 2.5 * thickness_m
        for v in orig_v:
            d, adj = nv[v.index], {f.index for f in v.link_faces}
            loc, _, fi, dist = bvh_self.ray_cast(v.co + d * 0.0004, d, max(0.0, max_ray - 0.0004))
            t_loc = (max(0.0014, min(thickness_m, 0.45 * (float(dist) + 0.0004))) if thickness_m >= 0.0014 else thickness_m) if (loc is not None and dist is not None and fi not in adj) else thickness_m
            v.co = v.co + d * t_loc
        v_map, inner_faces = {v: bm.verts.new(inner_pos[v]) for v in orig_v}, set()
        rim_tris = [
            tri
            for e in orig_open
            for v0, v1 in (next(((lp.vert, lp.link_loop_next.vert) for lp in e.link_faces[0].loops if lp.edge == e), (e.verts[0], e.verts[1])),)
            for tri in ((v1, v0, v_map[v0]), (v1, v_map[v0], v_map[v1]))
        ]
        for vs in [[v_map[v] for v in reversed(f.verts)] for f in orig_f] + rim_tris:
            try:
                inner_faces.add(bm.faces.new(vs))
            except ValueError:
                pass
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.normal_update()
        bm.faces.ensure_lookup_table()
        for comp in _ilhas_bm(bm.faces, lambda f: [f2 for e in f.edges for f2 in e.link_faces]):
            if sum(f.verts[0].co.dot(f.verts[k].co.cross(f.verts[k + 1].co)) / 6.0 for f in comp for k in range(1, len(f.verts) - 1)) < 0.0:
                for f in comp:
                    f.normal_flip()
        bm.normal_update()
        if uv_lay is not None:
            _empacotar_forro_uv_grid(bm, inner_faces, uv_lay, grid=448)
        _gravar_bm(peca_obj, bm)
    finally:
        bm_c.free()


def _subdividir_arestas_longas_mao(
    peca_obj, corpo_obj, frames_by_side: dict[str, Any], cx: float, sign_l: float,
    folga_alvo: float, limite_triangulos: int | None, *, thr_m: float = 0.016, passes: int = 4, budget_frac: float = 1.0,
) -> int:
    """Subdivide arestas longas na luva (dentro do orcamento) para evitar pontes/espinhos."""
    lim = int(limite_triangulos) if (limite_triangulos and int(limite_triangulos) >= 800) else 6000
    bvh_c, bm_c = _bvh_mundo(corpo_obj) if corpo_obj is not None else (None, None)
    bm = bmesh.new()
    added = 0
    try:
        bm.from_mesh(peca_obj.data)
        n_open = sum(1 for e in bm.edges if e.is_boundary)
        lim_eff = int((lim - 2 * n_open - 40) * budget_frac)
        for _ in range(passes):
            if 2 * len(bm.faces) >= lim_eff:
                break
            cands = sorted(((e.calc_length(), e) for e in bm.edges if not e.is_boundary and e.calc_length() > thr_m), key=lambda x: x[0], reverse=True)
            if not cands:
                break
            cut_len = max(thr_m, 0.55 * cands[0][0])
            long_e = [e for edge_len, e in cands if edge_len >= cut_len][:max(0, (lim_eff - 2 * len(bm.faces)) // 5)]
            if not long_e:
                break
            ret = bmesh.ops.subdivide_edges(bm, edges=long_e, cuts=1, use_grid_fill=False)
            new_vs = [g for g in ret["geom_split"] if isinstance(g, bmesh.types.BMVert)]
            if (ngs := [f for f in bm.faces if len(f.verts) > 3]):
                bmesh.ops.triangulate(bm, faces=ngs)
            for v in new_vs:
                if bvh_c is not None:
                    loc, nrm, _, _ = bvh_c.find_nearest(v.co)
                    if loc is not None and nrm is not None and (sd := float((v.co - loc).dot(nrm))) < folga_alvo + 0.0006:
                        v.co = v.co + nrm * (folga_alvo + 0.0006 - sd)
                added += 1
        if added:
            _gravar_bm(peca_obj, bm)
        else:
            bm.free()
    finally:
        if bm_c is not None:
            bm_c.free()
    return added


def _garantir_densidade_uv_limpa(peca_obj, grid: int = 448) -> int:
    bm = bmesh.new()
    bm.from_mesh(peca_obj.data)
    uv_lay = bm.loops.layers.uv.active
    if uv_lay is None:
        bm.free()
        return 0
    if (ngs := [f for f in bm.faces if len(f.verts) > 3]):
        bmesh.ops.triangulate(bm, faces=ngs)
    rs, bad = [], set()
    for f in bm.faces:
        if len(f.verts) < 3:
            continue
        a3 = f.calc_area()
        au = _uv_area(tuple((float(lp[uv_lay].uv.x), float(lp[uv_lay].uv.y)) for lp in f.loops[:3]))
        if au <= 1e-8:
            bad.add(f)
        elif a3 > 1e-6 and au > 1e-10:
            rs.append((au / a3, f))
    if rs:
        vals = sorted(r for r, _ in rs)
        if vals[0] > 0.0 and (vals[-1] / vals[0]) > 400.0:
            r_med = _pctl(vals, 0.5, 1.0)
            bad |= {f for r, f in rs if r < r_med / 20.0 or r > r_med * 20.0}
    if bad:
        _empacotar_forro_uv_grid(bm, bad, uv_lay, grid=grid)
        _gravar_bm(peca_obj, bm)
        return len(bad)
    bm.free()
    return 0
