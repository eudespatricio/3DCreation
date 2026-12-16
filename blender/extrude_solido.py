"""Extrude solido."""

from __future__ import annotations

import math
import bmesh
import bpy

if __package__:
    from .extrude_contorno import (
        _dist_ponto_segmento,
        _area_assinada,
    )
else:
    from extrude_contorno import (
        _dist_ponto_segmento,
        _area_assinada,
    )


_UV_FRONT = (0.02, 0.46, 0.02, 0.98)
_UV_RIM = (0.475, 0.525, 0.02, 0.98)
_UV_BACK = (0.54, 0.98, 0.02, 0.98)


def _dist_borda(px: float, pz: float, poly: list[tuple[float, float]]) -> float:
    n = len(poly)
    melhor = float("inf")
    for i in range(n):
        ax, az = poly[i]
        bx, bz = poly[(i + 1) % n]
        d = _dist_ponto_segmento(px, pz, ax, az, bx, bz)
        if d < melhor:
            melhor = d
    return melhor


def _ciclos_borda_bmesh(bm: bmesh.types.BMesh) -> list[list[bmesh.types.BMVert]]:
    """Percorre todas as cadeias fechadas de borda (externa + recortes internos) em ``bmesh``."""
    usadas: set[bmesh.types.BMEdge] = set()
    ciclos: list[list[bmesh.types.BMVert]] = []
    for e_ini in bm.edges:
        if not e_ini.is_boundary or e_ini in usadas:
            continue
        usadas.add(e_ini)
        inicio = e_ini.verts[0]
        atual = e_ini.verts[1]
        aresta_ant = e_ini
        ciclo = [inicio]
        while atual != inicio and len(ciclo) <= len(bm.verts) + 2:
            ciclo.append(atual)
            prox_e = None
            for e in atual.link_edges:
                if e.is_boundary and e != aresta_ant and e not in usadas:
                    prox_e = e
                    break
            if prox_e is None:
                break
            usadas.add(prox_e)
            atual = prox_e.other_vert(atual)
            aresta_ant = prox_e
        if len(ciclo) >= 3:
            ciclos.append(ciclo)
    return ciclos


def _area_assinada_xz(a, b, c) -> float:
    return 0.5 * ((b.x - a.x) * (c.z - a.z) - (b.z - a.z) * (c.x - a.x))


def _corrigir_tris_colineares_2d(bm_2d: bmesh.types.BMesh, area_min: float = 1e-9) -> None:
    """Elimina triangulos colineares de area ~0 girando apenas sua maior aresta interna.

    Girar apenas a maior aresta de um triangulo colinear (A-B-C -> A-B-D + B-C-D) particiona
    o triangulo adjacente sem dobra/sobreposicao UV; rodar antes e depois de subdivide_edges
    evita que ``dissolve_degenerate`` no Blender 5.2+ deixe buracos abertos sem UV.
    """
    for _ in range(32):
        zeros = [
            f
            for f in bm_2d.faces
            if f.is_valid and len(f.verts) == 3 and f.calc_area() < area_min
        ]
        if not zeros:
            break
        alterou = False
        for f in zeros:
            if not f.is_valid or len(f.verts) != 3 or f.calc_area() >= area_min:
                continue
            e_long = max(f.edges, key=lambda e: e.calc_length())
            if len(e_long.link_faces) != 2:
                continue
            outro = e_long.link_faces[0] if e_long.link_faces[1] == f else e_long.link_faces[1]
            if len(outro.verts) != 3 or outro.calc_area() < area_min:
                continue
            v_f = next((v for v in f.verts if v not in e_long.verts), None)
            v_o = next((v for v in outro.verts if v not in e_long.verts), None)
            if (
                v_f is None
                or v_o is None
                or v_f == v_o
                or bm_2d.edges.get((v_f, v_o)) is not None
            ):
                continue
            e0, e1 = e_long.verts[0], e_long.verts[1]
            a1 = _area_assinada_xz(e0.co, v_f.co, v_o.co)
            a2 = _area_assinada_xz(v_f.co, e1.co, v_o.co)
            if abs(a1) < area_min or abs(a2) < area_min or (a1 * a2) <= 0.0:
                continue
            bmesh.ops.rotate_edges(bm_2d, edges=[e_long], use_ccw=False)
            alterou = True
        if not alterou:
            break


def _construir_malha_solida(
    poly: list[tuple[float, float]],
    modo: str,
    uv_bbox: tuple[float, float, float, float],
    nome: str,
    rotacao_graus: int = 0,
    holes: list[list[tuple[float, float]]] | None = None,
) -> bpy.types.Mesh:
    """Triangula ``poly`` 2D (com eventuais recortes) e constroi casca dupla fechada estanque."""
    bm_2d = bmesh.new()
    try:
        from mathutils import Vector
        from mathutils.geometry import tessellate_polygon

        outer_ccw = list(poly)
        if _area_assinada(outer_ccw) < 0.0:
            outer_ccw.reverse()
        loops_3d = [[Vector((px, pz, 0.0)) for px, pz in outer_ccw]]
        pts_flat = [bm_2d.verts.new((px, 0.0, pz)) for px, pz in outer_ccw]
        for h in holes or []:
            hcw = list(h)
            if _area_assinada(hcw) > 0.0:
                hcw.reverse()
            loops_3d.append([Vector((hx, hz, 0.0)) for hx, hz in hcw])
            pts_flat.extend(bm_2d.verts.new((hx, 0.0, hz)) for hx, hz in hcw)
        tris = tessellate_polygon(loops_3d)
        construido = False
        if tris:
            for i0, i1, i2 in tris:
                try:
                    bm_2d.faces.new((pts_flat[i0], pts_flat[i1], pts_flat[i2]))
                except ValueError:
                    pass
            construido = len(bm_2d.faces) > 0
        if not construido:
            bm_2d.clear()
            verts_2d = [bm_2d.verts.new((px, 0.0, pz)) for px, pz in poly]
            face_2d = bm_2d.faces.new(verts_2d)
            bmesh.ops.triangulate(
                bm_2d, faces=[face_2d], quad_method="BEAUTY", ngon_method="CLIP"
            )

        _corrigir_tris_colineares_2d(bm_2d)

        # Subdivide arestas internas (e de borda na capa) para espinha/curvatura suave
        if modo == "capa":
            arestas_sub = list(bm_2d.edges)
        else:
            arestas_sub = [e for e in bm_2d.edges if not e.is_boundary]
        if arestas_sub and len(bm_2d.faces) <= 180:
            bmesh.ops.subdivide_edges(bm_2d, edges=arestas_sub, cuts=1, use_grid_fill=False)
            n_gons = [f for f in bm_2d.faces if len(f.verts) > 3]
            if n_gons:
                bmesh.ops.triangulate(
                    bm_2d, faces=n_gons, quad_method="BEAUTY", ngon_method="BEAUTY"
                )

        bmesh.ops.dissolve_degenerate(bm_2d, dist=1e-5, edges=list(bm_2d.edges))
        n_gons = [f for f in bm_2d.faces if len(f.verts) > 3]
        if n_gons:
            bmesh.ops.triangulate(
                bm_2d, faces=n_gons, quad_method="BEAUTY", ngon_method="BEAUTY"
            )
        _corrigir_tris_colineares_2d(bm_2d)
        bmesh.ops.recalc_face_normals(bm_2d, faces=list(bm_2d.faces))

        bm_2d.verts.ensure_lookup_table()
        bm_2d.faces.ensure_lookup_table()

        dists: dict[int, float] = {}
        d_max = 0.0
        for v in bm_2d.verts:
            d = 0.0 if v.is_boundary else _dist_borda(v.co.x, v.co.z, poly)
            dists[v.index] = d
            if d > d_max:
                d_max = d
        d_ref = max(0.035, 0.55 * d_max)

        bm = bmesh.new()
        try:
            role_lay = bm.faces.layers.int.new("f3d_role")
            uv_layer = bm.loops.layers.uv.new("UVMap")

            frente_v: dict[int, bmesh.types.BMVert] = {}
            tras_v: dict[int, bmesh.types.BMVert] = {}
            for v in bm_2d.verts:
                px = v.co.x
                pz = v.co.z
                if modo == "capa":
                    y_wrap = -0.12 * (px * px)
                    t_half = 0.0125  # espessura ~ 0.025 m
                    y_f = y_wrap + t_half
                    y_b = y_wrap - t_half
                elif modo == "escudo":
                    # Curvatura convexa frontal de escudo + espessura solida ~ 0.028 m
                    y_wrap = -0.06 * (px * px)
                    t_half = 0.014
                    y_f = y_wrap + t_half
                    y_b = y_wrap - t_half
                else:
                    z_norm = max(0.0, min(1.0, pz))
                    if z_norm < 0.28:
                        z_factor = 1.25
                    elif z_norm > 0.80:
                        z_factor = max(0.35, 1.0 - (z_norm - 0.80) / 0.25)
                    else:
                        z_factor = 1.0
                    t_rim = 0.0045
                    t_ridge = 0.0175  # espessura centro ~ 0.035 m
                    ridge = min(1.0, dists[v.index] / d_ref)
                    half_y = (t_rim + (t_ridge - t_rim) * ridge) * z_factor
                    y_f = half_y
                    y_b = -half_y
                frente_v[v.index] = bm.verts.new((px, y_f, pz))
                tras_v[v.index] = bm.verts.new((px, y_b, pz))

            for f in bm_2d.faces:
                if len(f.verts) < 3 or f.calc_area() < 1e-9:
                    continue
                vf = [frente_v[v.index] for v in f.verts]
                vb = [tras_v[v.index] for v in reversed(f.verts)]
                try:
                    ff = bm.faces.new(vf)
                    ff[role_lay] = 1
                except ValueError:
                    pass
                try:
                    fb_f = bm.faces.new(vb)
                    fb_f[role_lay] = 2
                except ValueError:
                    pass

            ciclos = _ciclos_borda_bmesh(bm_2d)
            ru0, ru1, rv0, rv1 = _UV_RIM
            n_ciclos = len(ciclos)
            gap_v = 0.01 if n_ciclos > 1 else 0.0
            total_span_v = max(1e-4, (rv1 - rv0) - gap_v * max(0, n_ciclos - 1))
            perims: list[float] = []
            for borda in ciclos:
                n_b = len(borda)
                per = 0.0
                for i in range(n_b):
                    va = borda[i]
                    vb = borda[(i + 1) % n_b]
                    per += math.hypot(vb.co.x - va.co.x, vb.co.z - va.co.z)
                perims.append(max(per, 1e-6))
            perim_total = max(sum(perims), 1e-6)
            v_cursor = rv0
            for idx_c, borda in enumerate(ciclos):
                v_span_c = total_span_v * (perims[idx_c] / perim_total)
                per_c = perims[idx_c]
                acc_len = 0.0
                n_b = len(borda)
                for i in range(n_b):
                    va = borda[i]
                    vb = borda[(i + 1) % n_b]
                    seg_len = math.hypot(vb.co.x - va.co.x, vb.co.z - va.co.z)
                    s0 = v_cursor + (acc_len / per_c) * v_span_c
                    acc_len += seg_len
                    s1 = v_cursor + (acc_len / per_c) * v_span_c
                    fa, fb = frente_v[va.index], frente_v[vb.index]
                    ba, bb = tras_v[va.index], tras_v[vb.index]
                    uv_by_v = {
                        fa: (ru0, s0),
                        ba: (ru1, s0),
                        bb: (ru1, s1),
                        fb: (ru0, s1),
                    }
                    for tri in ((fa, ba, bb), (fa, bb, fb)):
                        try:
                            fr = bm.faces.new(tri)
                            fr[role_lay] = 3
                            for lp in fr.loops:
                                lp[uv_layer].uv = uv_by_v[lp.vert]
                        except ValueError:
                            pass
                v_cursor += v_span_c + gap_v

            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-6)
            bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=list(bm.edges))
            slivers = [f for f in bm.faces if f.calc_area() < 1e-8]
            if slivers:
                bmesh.ops.delete(bm, geom=slivers, context="FACES")
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))

            xs = [v.co.x for v in bm.verts]
            zs = [v.co.z for v in bm.verts]
            x_min = min(xs) if xs else -0.5
            x_max = max(xs) if xs else 0.5
            z_min = min(zs) if zs else 0.0
            z_max = max(zs) if zs else 1.0
            dx = max(x_max - x_min, 1e-6)
            dz = max(z_max - z_min, 1e-6)
            u0, u1, v0, v1 = uv_bbox
            fu0, fu1, fv0, fv1 = _UV_FRONT
            bu0, bu1, bv0, bv1 = _UV_BACK

            for f in bm.faces:
                role = f[role_lay]
                if role not in (1, 2):
                    continue
                ru_0, ru_1, rv_0, rv_1 = (
                    (fu0, fu1, fv0, fv1) if role == 1 else (bu0, bu1, bv0, bv1)
                )
                for loop in f.loops:
                    co = loop.vert.co
                    nx = (x_max - co.x) / dx
                    nz = (co.z - z_min) / dz
                    if rotacao_graus == 180:
                        tx = (co.x - x_min) / dx
                        tz = (z_max - co.z) / dz
                    elif rotacao_graus == 90:
                        tx = (z_max - co.z) / dz
                        tz = (x_max - co.x) / dx
                    elif rotacao_graus == 270:
                        tx = (co.z - z_min) / dz
                        tz = (co.x - x_min) / dx
                    else:
                        tx = nx
                        tz = nz
                    u_src = max(0.0, min(1.0, u0 + tx * (u1 - u0)))
                    v_src = max(0.0, min(1.0, v0 + tz * (v1 - v0)))
                    u = ru_0 + u_src * (ru_1 - ru_0)
                    v_uv = rv_0 + v_src * (rv_1 - rv_0)
                    loop[uv_layer].uv = (u, v_uv)

            bm.faces.layers.int.remove(role_lay)

            malha = bpy.data.meshes.new(nome)
            bm.to_mesh(malha)
            malha.update()
            return malha
        finally:
            bm.free()
    finally:
        bm_2d.free()
