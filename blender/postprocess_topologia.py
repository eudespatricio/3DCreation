"""Postprocess topologia."""

from __future__ import annotations

import bmesh
from mathutils import Vector


def _limpar_soltos_bm(bm) -> None:
    if (se := [e for e in bm.edges if not e.link_faces]):
        bmesh.ops.delete(bm, geom=se, context="EDGES")
    if (sv := [v for v in bm.verts if not v.link_faces]):
        bmesh.ops.delete(bm, geom=sv, context="VERTS")


def _componentes_faces_bm(bm) -> list[list]:
    bm.faces.ensure_lookup_table()
    vistos: set[int] = set()
    comps: list[list] = []
    for face in bm.faces:
        if face.index in vistos:
            continue
        comp, pilha = [], [face]
        vistos.add(face.index)
        while pilha:
            atual = pilha.pop()
            comp.append(atual)
            for aresta in atual.edges:
                for vizinha in aresta.link_faces:
                    if vizinha.index not in vistos:
                        vistos.add(vizinha.index)
                        pilha.append(vizinha)
        comps.append(comp)
    return comps


def _remover_ilhas_de_uma_face(bm, *, permitir_bordas_abertas: bool = False) -> int:
    """Ilha de uma face minuscula (sobra de decimate) vira borda aberta no G1."""
    if (remover := [c[0] for c in _componentes_faces_bm(bm) if len(c) == 1 and (not permitir_bordas_abertas or c[0].calc_area() < 1e-6)]):
        bmesh.ops.delete(bm, geom=remover, context="FACES")
        _limpar_soltos_bm(bm)
    return len(remover)


def _fechar_ciclos_borda_fan(bm) -> int:
    """Fecha ciclos simples de borda nao-planares via leque ao centroide preservando pesos e UV."""
    if not (restantes := [e for e in bm.edges if len(e.link_faces) == 1]):
        return 0
    dvert_lay, uv_lays = bm.verts.layers.deform.active, list(bm.loops.layers.uv.values())
    criadas, visitadas = 0, set()
    for e0 in restantes:
        if e0 in visitadas or len(e0.link_faces) != 1:
            continue
        comp_e, fila, adj = [], [e0], {}
        visitadas.add(e0)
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
        va, vb = next(((lp.link_loop_next.vert, lp.vert) for lp in f_adj.loops if lp.edge == comp_e[0]), (comp_e[0].verts[0], comp_e[0].verts[1]))
        ciclo, usadas = [va, vb], {comp_e[0]}
        while len(ciclo) < len(comp_e) and (prox_e := next((e for e in adj[ciclo[-1]] if e not in usadas), None)) is not None:
            usadas.add(prox_e)
            ciclo.append(prox_e.other_vert(ciclo[-1]))
        if len(ciclo) != len(comp_e):
            continue
        vc = bm.verts.new(sum((v.co for v in ciclo), Vector((0.0, 0.0, 0.0))) / len(ciclo))
        if dvert_lay is not None:
            pesos: dict[int, float] = {}
            for v in ciclo:
                for grp, w in v[dvert_lay].items():
                    pesos[grp] = pesos.get(grp, 0.0) + w / len(ciclo)
            if (tot := sum(pesos.values())) > 1e-8:
                for grp, w in pesos.items():
                    vc[dvert_lay][grp] = w / tot
        uv_map = {uvl: {v: next((lp[uvl].uv.copy() for lp in v.link_loops), Vector((0.5, 0.5))) for v in ciclo} for uvl in uv_lays}
        for i in range(len(ciclo)):
            try:
                nf = bm.faces.new((ciclo[i], ciclo[(i + 1) % len(ciclo)], vc))
            except ValueError:
                continue
            nf.material_index = f_adj.material_index
            criadas += 1
            for uvl in uv_lays:
                uvc = sum(uv_map[uvl].values(), Vector((0.0, 0.0))) / len(ciclo)
                for lp in nf.loops:
                    lp[uvl].uv = uv_map[uvl].get(lp.vert, uvc)
    return criadas


def _preencher_bordas_e_triangular(bm, *, permitir_bordas_abertas: bool = False) -> int:
    """Fecha bordas abertas (holes_fill + fallback fan), remove ilhas e triangula."""
    bordas = [e for e in bm.edges if len(e.link_faces) == 1]
    if bordas and not permitir_bordas_abertas:
        bmesh.ops.holes_fill(bm, edges=bordas, sides=0)
        if any(len(e.link_faces) == 1 for e in bm.edges):
            _fechar_ciclos_borda_fan(bm)
        _remover_ilhas_de_uma_face(bm, permitir_bordas_abertas=permitir_bordas_abertas)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    return 0 if permitir_bordas_abertas else len(bordas)


def _colapsar_faces_degeneradas(bm, area_min: float = 1e-12) -> int:
    """Colapsa aresta mais curta de faces < area_min sem reabrir buracos na malha."""
    colapsadas = 0
    for _ in range(4):
        if not (degs := [f for f in bm.faces if f.is_valid and f.calc_area() < area_min]):
            break
        arestas_validas = [e for e in {min(f.edges, key=lambda ed: ed.calc_length()) for f in degs if f.is_valid and f.edges} if e.is_valid]
        if not arestas_validas:
            break
        bmesh.ops.collapse(bm, edges=arestas_validas)
        colapsadas += len(arestas_validas)
    return colapsadas


def _podar_micro_ilhas_residuais_bm(bm, *, permitir_bordas_abertas: bool = False) -> int:
    """Remove micro-ilhas (< 0,5% das faces) quando ha casca principal >= 95%."""
    if permitir_bordas_abertas or len(bm.faces) < 200:
        return 0
    comps = _componentes_faces_bm(bm)
    if len(comps) <= 1:
        return 0
    total_f = float(len(bm.faces))
    if max(len(c) for c in comps) < 0.95 * total_f:
        return 0
    ruido = [c for c in comps if len(c) < 0.005 * total_f]
    if not ruido:
        return 0
    bmesh.ops.delete(bm, geom=[f for c in ruido for f in c], context="FACES")
    _limpar_soltos_bm(bm)
    return len(ruido)


def reparar_malha(obj, permitir_bordas_abertas: bool = False) -> dict:
    """Solda, remove ilha solta e fecha buraco antes do export."""
    antes = (len(obj.data.vertices), len(obj.data.polygons))
    obj.data.validate(verbose=False)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    # 1.8e-5m > sqrt(3)*1e-5m: garante que vertices soldados no grid 1e-5m do QC saiam ja soldados.
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=list(bm.edges))
    if (slivers := [f for f in bm.faces if f.calc_area() < 1e-12]):
        bmesh.ops.delete(bm, geom=slivers, context="FACES")
    _limpar_soltos_bm(bm)
    ilhas = _remover_ilhas_de_uma_face(bm, permitir_bordas_abertas=permitir_bordas_abertas)
    ilhas += _podar_micro_ilhas_residuais_bm(bm, permitir_bordas_abertas=permitir_bordas_abertas)
    bordas_iniciais = _preencher_bordas_e_triangular(bm, permitir_bordas_abertas=permitir_bordas_abertas)
    relaxou = False
    for it in range(5):
        col = _colapsar_faces_degeneradas(bm, area_min=1e-12)
        if it >= 1 and (col > 0 or relaxou):
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
        vistos_faces: set[frozenset] = set()
        dups = [f for f in bm.faces if (c := frozenset(f.verts)) and (len(c) < 3 or c in vistos_faces or vistos_faces.add(c))]
        if dups:
            bmesh.ops.delete(bm, geom=dups, context="FACES")
        bm.normal_update()
        t_edges = [e for e in bm.edges if len(e.link_faces) > 2]
        excedentes_nm: set = set()
        if (not permitir_bordas_abertas) and it >= 1 and 0 < len(t_edges) <= max(16, int(0.01 * len(bm.edges))):
            bmesh.ops.delete(bm, geom=list({v for e in t_edges for v in e.verts}), context="VERTS")
            _limpar_soltos_bm(bm)
        elif t_edges:
            centro = sum((v.co for v in bm.verts), Vector((0.0, 0.0, 0.0))) / float(len(bm.verts)) if bm.verts else Vector((0.0, 0.0, 0.0))
            for e in t_edges:
                ord_f = sorted(e.link_faces, key=lambda f: (f.normal.dot(f.calc_center_median() - centro) >= 0.0, f.calc_area()))
                excedentes_nm.update(ord_f[: len(ord_f) - 2])
            if excedentes_nm:
                bmesh.ops.delete(bm, geom=list(excedentes_nm), context="FACES")
        _remover_ilhas_de_uma_face(bm, permitir_bordas_abertas=permitir_bordas_abertas)
        ilhas += _podar_micro_ilhas_residuais_bm(bm, permitir_bordas_abertas=permitir_bordas_abertas)
        bordas_pos = _preencher_bordas_e_triangular(bm, permitir_bordas_abertas=permitir_bordas_abertas)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        nm_rest = sum(1 for e in bm.edges if (not e.is_manifold) and (not permitir_bordas_abertas or len(e.link_faces) != 1))
        degs_rest = any(f.is_valid and f.calc_area() < 1e-12 for f in bm.faces)
        if not dups and not excedentes_nm and bordas_pos == 0 and nm_rest == 0 and not degs_rest:
            break
        relaxou = False
        if it >= 1 and (nm_rest > 0 or degs_rest):
            pinch_v = {
                v for e in bm.edges
                if (not e.is_manifold and (not permitir_bordas_abertas or len(e.link_faces) != 1))
                or (len(e.link_faces) == 2 and e.link_faces[0].normal.dot(e.link_faces[1].normal) < -0.95)
                for v in e.verts
            } | {v for v in bm.verts if not v.is_manifold and (not permitir_bordas_abertas or not v.is_boundary)}
            for v, dst in {v: _media_vizinhos(v) for v in pinch_v}.items():
                v.co, relaxou = v.co.lerp(dst, 0.25), True
    _limpar_soltos_bm(bm)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    _garantir_orientacao_externa_bm(bm)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return {"vertices_antes": antes[0], "faces_antes": antes[1], "vertices_depois": len(obj.data.vertices), "faces_depois": len(obj.data.polygons), "ilhas_removidas": ilhas, "slivers_removidos": len(slivers), "bordas_preenchidas": bordas_iniciais}


def _garantir_orientacao_externa_bm(bm) -> None:
    """Inverte cascas fechadas com winding consistente cujo volume assinado ficou negativo."""
    if not bm.faces:
        return
    bm.verts.index_update()
    bm.faces.index_update()
    visitadas: set = set()
    cascas_fechadas: list[tuple[float, list, list[float], list[float]]] = []
    for f0 in bm.faces:
        if not f0.is_valid or f0 in visitadas:
            continue
        comp = [f0]
        visitadas.add(f0)
        fila = [f0]
        while fila:
            atual = fila.pop()
            for e in atual.edges:
                if len(e.link_faces) != 2:
                    continue
                viz = e.link_faces[0] if e.link_faces[1] == atual else e.link_faces[1]
                if viz.is_valid and viz not in visitadas:
                    visitadas.add(viz)
                    comp.append(viz)
                    fila.append(viz)
        fechada = len(comp) >= 4 and all(len(e.link_faces) == 2 for f in comp for e in f.edges)
        if not fechada:
            continue
        dir_edges: dict[tuple[int, int], int] = {}
        for f in comp:
            for lp in f.loops:
                k = (lp.vert.index, lp.link_loop_next.vert.index)
                dir_edges[k] = dir_edges.get(k, 0) + 1
        if any(cnt > 1 for cnt in dir_edges.values()):
            continue
        verts_c = list({v for f in comp for v in f.verts})
        if not verts_c:
            continue
        cx = sum(v.co.x for v in verts_c) / len(verts_c)
        cy = sum(v.co.y for v in verts_c) / len(verts_c)
        cz = sum(v.co.z for v in verts_c) / len(verts_c)
        vol = 0.0
        for f in comp:
            vs = f.verts
            p0 = vs[0].co
            ax, ay, az = p0.x - cx, p0.y - cy, p0.z - cz
            for k in range(1, len(vs) - 1):
                p1, p2 = vs[k].co, vs[k + 1].co
                bx, by, bz = p1.x - cx, p1.y - cy, p1.z - cz
                px, py, pz = p2.x - cx, p2.y - cy, p2.z - cz
                vol += (ax * (by * pz - bz * py) + ay * (bz * px - bx * pz) + az * (bx * py - by * px)) / 6.0
        mn = [min(v.co[d] for v in verts_c) for d in range(3)]
        mx = [max(v.co[d] for v in verts_c) for d in range(3)]
        cascas_fechadas.append((vol, comp, mn, mx))
    for vol_in, comp_in, mn_in, mx_in in cascas_fechadas:
        if vol_in >= -1e-9:
            continue
        cavidade = any(
            vol_out > 1e-9
            and (abs(vol_in) / vol_out) < 0.70
            and all(mn_in[d] >= mn_out[d] - 1e-5 and mx_in[d] <= mx_out[d] + 1e-5 for d in range(3))
            for vol_out, _co, mn_out, mx_out in cascas_fechadas
        )
        if not cavidade:
            bmesh.ops.reverse_faces(bm, faces=comp_in)
    bm.normal_update()


def _media_vizinhos(v):
    return sum((e.other_vert(v).co for e in v.link_edges), Vector((0.0, 0.0, 0.0))) / len(v.link_edges) if v.link_edges else v.co.copy()


def _tem_conflito_winding_bm(obj, weld_dist: float = 1.8e-5) -> bool:
    """Retorna True se houver aresta compartilhada na mesma direcao (casca nao-orientavel / pinça)."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return False
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        if weld_dist > 0.0 and bm.verts:
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_dist)
        bm.verts.index_update()
        bm.faces.index_update()
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        dir_edges: set[tuple[int, int]] = set()
        for f in bm.faces:
            if not f.is_valid:
                continue
            for lp in f.loops:
                k = (lp.vert.index, lp.link_loop_next.vert.index)
                if k in dir_edges:
                    return True
                dir_edges.add(k)
        return False
    finally:
        bm.free()
