"""Armor manifold."""

from __future__ import annotations

import bmesh
from mathutils import Vector


def _fechar_ciclos_borda_fan_armor(bm) -> int:
    """Fallback de fechamento por leque no centroide para ciclos de borda nao-planares."""
    restantes = [e for e in bm.edges if len(e.link_faces) == 1]
    if not restantes:
        return 0
    dvert_lay = bm.verts.layers.deform.active
    uv_lays = list(bm.loops.layers.uv.values())
    criadas = 0
    visitadas: set = set()
    for e0 in restantes:
        if e0 in visitadas or len(e0.link_faces) != 1:
            continue
        comp_e = []
        fila = [e0]
        visitadas.add(e0)
        adj: dict = {}
        while fila:
            ec = fila.pop()
            comp_e.append(ec)
            for v in ec.verts:
                adj.setdefault(v, []).append(ec)
                for en in v.link_edges:
                    if len(en.link_faces) == 1 and en not in visitadas:
                        visitadas.add(en)
                        fila.append(en)
        if len(comp_e) < 3 or any(len(es) != 2 for es in adj.values()):
            continue
        f_adj = comp_e[0].link_faces[0]
        va, vb = comp_e[0].verts[0], comp_e[0].verts[1]
        for lp in f_adj.loops:
            if lp.edge == comp_e[0]:
                va, vb = lp.link_loop_next.vert, lp.vert
                break
        ciclo = [va, vb]
        usadas = {comp_e[0]}
        while len(ciclo) < len(comp_e):
            atual = ciclo[-1]
            prox_e = next((e for e in adj[atual] if e not in usadas), None)
            if prox_e is None:
                break
            usadas.add(prox_e)
            ciclo.append(prox_e.other_vert(atual))
        if len(ciclo) != len(comp_e):
            continue
        centro = sum((v.co for v in ciclo), Vector((0.0, 0.0, 0.0))) / len(ciclo)
        vc = bm.verts.new(centro)
        if dvert_lay is not None:
            pesos: dict[int, float] = {}
            for v in ciclo:
                for grp, w in v[dvert_lay].items():
                    pesos[grp] = pesos.get(grp, 0.0) + w / len(ciclo)
            tot = sum(pesos.values())
            if tot > 1e-8:
                for grp, w in pesos.items():
                    vc[dvert_lay][grp] = w / tot
        uv_map: dict = {}
        uv_centros: dict = {}
        for uvl in uv_lays:
            uv_map[uvl] = {
                v: next((lp[uvl].uv.copy() for lp in v.link_loops), Vector((0.5, 0.5)))
                for v in ciclo
            }
            uv_centros[uvl] = sum(uv_map[uvl].values(), Vector((0.0, 0.0))) / len(ciclo)
        mat_idx = f_adj.material_index
        for i in range(len(ciclo)):
            v1 = ciclo[i]
            v2 = ciclo[(i + 1) % len(ciclo)]
            if v1 == v2 or v1 == vc or v2 == vc:
                continue
            if bm.faces.get((v1, v2, vc)) is not None:
                continue
            nf = bm.faces.new((v1, v2, vc))
            nf.material_index = mat_idx
            criadas += 1
            for uvl in uv_lays:
                uv1 = uv_map[uvl][v1]
                uv2 = uv_map[uvl][v2]
                uvc = uv_centros[uvl]
                for lp in nf.loops:
                    if lp.vert == v1:
                        lp[uvl].uv = uv1
                    elif lp.vert == v2:
                        lp[uvl].uv = uv2
                    else:
                        lp[uvl].uv = uvc
    return criadas


def _corrigir_orientacao_componentes_bm(bm) -> None:
    """Inverte faces de componentes manifold fechados com volume assinado negativo."""
    if not bm.faces or not hasattr(bmesh.ops, "reverse_faces"):
        return
    visitadas_f: set = set()
    for f_ini in list(bm.faces):
        if f_ini in visitadas_f or not hasattr(f_ini, "edges"):
            continue
        comp_faces = []
        fila = [f_ini]
        visitadas_f.add(f_ini)
        while fila:
            fc = fila.pop()
            comp_faces.append(fc)
            for e in fc.edges:
                for fn in e.link_faces:
                    if fn not in visitadas_f:
                        visitadas_f.add(fn)
                        fila.append(fn)
        if len(comp_faces) < 4:
            continue
        comp_edges = {e for f in comp_faces for e in f.edges}
        if not comp_edges or any(len(e.link_faces) != 2 for e in comp_edges):
            continue
        comp_verts = {v for f in comp_faces for v in f.verts}
        if not comp_verts:
            continue
        centro = sum((v.co for v in comp_verts), Vector((0.0, 0.0, 0.0))) / float(len(comp_verts))
        vol = 0.0
        for f in comp_faces:
            verts_f = f.verts
            if len(verts_f) < 3:
                continue
            v0 = verts_f[0].co - centro
            for idx in range(1, len(verts_f) - 1):
                v1 = verts_f[idx].co - centro
                v2 = verts_f[idx + 1].co - centro
                vol += v0.dot(v1.cross(v2)) / 6.0
        if vol < 0.0:
            bmesh.ops.reverse_faces(bm, faces=comp_faces)


def _limpar_malha_manifold(obj, *, fechar_bordas: bool = True) -> None:
    """Remove vertices duplicados, fecha bordas abertas, remove degeneradas e arestas nao-manifold."""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    # 2e-5 > sqrt(3)*1e-5 garante que vertices nao colidam na solda round(p, 5) do QC G1
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-5)
    if fechar_bordas:
        bordas = [e for e in bm.edges if len(e.link_faces) == 1]
        if bordas:
            bmesh.ops.holes_fill(bm, edges=bordas, sides=0)
            if any(len(e.link_faces) == 1 for e in bm.edges):
                _fechar_ciclos_borda_fan_armor(bm)
            ilhas = [f for f in bm.faces if all(len(e.link_faces) == 1 for e in f.edges)]
            if ilhas:
                bmesh.ops.delete(bm, geom=ilhas, context="FACES")
    bmesh.ops.triangulate(bm, faces=bm.faces)
    if hasattr(bmesh.ops, "dissolve_degenerate"):
        bmesh.ops.dissolve_degenerate(bm, dist=2e-5, edges=list(bm.edges))
    if hasattr(bm.verts, "index_update"):
        bm.verts.index_update()

    # Remove faces duplicadas ou degeneradas
    vistos: set[frozenset[int]] = set()
    remover_faces = []
    for f in bm.faces:
        chave = frozenset(v.index for v in f.verts)
        if len(chave) < 3 or f.calc_area() < 1e-10 or chave in vistos:
            remover_faces.append(f)
        else:
            vistos.add(chave)
    if remover_faces:
        bmesh.ops.delete(bm, geom=remover_faces, context="FACES")

    # Remove faces excedentes em arestas com >2 faces
    excedentes = set()
    for e in bm.edges:
        if len(e.link_faces) > 2:
            ordenadas = sorted(e.link_faces, key=lambda f: f.calc_area())
            for f in ordenadas[2:]:
                excedentes.add(f)
    if excedentes:
        bmesh.ops.delete(bm, geom=list(excedentes), context="FACES")

    soltos = [v for v in bm.verts if not v.link_faces]
    if soltos:
        bmesh.ops.delete(bm, geom=soltos, context="VERTS")

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    _corrigir_orientacao_componentes_bm(bm)
    if hasattr(bm, "normal_update"):
        bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()
