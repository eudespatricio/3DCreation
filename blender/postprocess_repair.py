"""Camada L1 de postprocess: reparo de malha, suavizacao bmesh e decimate."""

from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

if __package__:
    from . import kitbash_weld_helper as _kbw
    from .postprocess_scene import _selecionar, malha_triangulada
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import kitbash_weld_helper as _kbw
    from postprocess_scene import _selecionar, malha_triangulada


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


def _suavizar_taubin_bm(bm, iteracoes: int = 2, fator: float = 0.45) -> int:
    """Suavizacao Taubin sem encolher volume (reduz ondas de Marching Cubes no bmesh)."""
    if not bm.verts or iteracoes <= 0:
        return 0
    for _ in range(iteracoes):
        for peso in (fator, -1.04 * fator):
            for v, d in zip(bm.verts, [(_media_vizinhos(v) - v.co) * peso for v in bm.verts]):
                v.co += d
    bm.normal_update()
    return len(bm.verts)


def _relaxar_arestas_dobradas_bm(bm, passadas: int = 3) -> int:
    """Desdobra arestas internas/invertidas apos decimate para zerar rasgos e normais."""
    total_movidos = 0
    for _ in range(passadas):
        bm.normal_update()
        marcados = {v.index for e in bm.edges if len(e.link_faces) == 2 and e.link_faces[0].normal.dot(e.link_faces[1].normal) < -0.15 for v in e.verts}
        if not marcados:
            break
        bm.verts.ensure_lookup_table()
        for idx, destino in {idx: _media_vizinhos(bm.verts[idx]) for idx in marcados}.items():
            bm.verts[idx].co = bm.verts[idx].co.lerp(destino, 0.55)
        total_movidos += len(marcados)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    return total_movidos


def _contar_topo_bm(obj, weld_dist: float = 0.0) -> tuple[int, int, int]:
    """Retorna ``(nm_edges, nm_verts, bordas_abertas)`` em bmesh temporario (com solda opcional)."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return 0, 0, 0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        if weld_dist > 0.0 and bm.verts:
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_dist)
        return (
            sum(1 for e in bm.edges if not e.is_manifold),
            sum(1 for v in bm.verts if not v.is_manifold),
            sum(1 for e in bm.edges if len(e.link_faces) == 1),
        )
    finally:
        bm.free()


def _contar_nao_manifold(obj, weld_dist: float = 0.0) -> tuple[int, int]:
    """Retorna ``(nm_edges, nm_verts)`` em bmesh temporario (com solda opcional)."""
    nm_e, nm_v, _bo = _contar_topo_bm(obj, weld_dist=weld_dist)
    return nm_e, nm_v


def _aabb_fill_e_comps_bm(alvo) -> tuple[float, int]:
    """Retorna ``(aabb_fill, componentes_conexos)`` a partir de bmesh ou Mesh Object."""
    if alvo is None:
        return 0.0, 0
    is_obj = hasattr(alvo, "data")
    if is_obj and (getattr(alvo, "type", None) != "MESH" or getattr(alvo, "data", None) is None):
        return 0.0, 0
    bm = bmesh.new() if is_obj else alvo
    try:
        if is_obj:
            bm.from_mesh(alvo.data)
        if not bm.verts or not bm.faces:
            return 0.0, 0
        xs, ys, zs = [v.co.x for v in bm.verts], [v.co.y for v in bm.verts], [v.co.z for v in bm.verts]
        aabb_vol = (max(xs) - min(xs)) * (max(ys) - min(ys)) * (max(zs) - min(zs))
        comps = len(_componentes_faces_bm(bm))
        if aabb_vol <= 1e-12:
            return 0.0, comps
        return max(0.0, min(1.0, abs(float(bm.calc_volume(signed=True))) / aabb_vol)), comps
    finally:
        if is_obj:
            bm.free()


def _aplicar_mod(obj, mod) -> None:
    _selecionar(obj)
    if len(obj.modifiers) > 1:
        bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
    bpy.ops.object.modifier_apply(modifier=mod.name)


def _extensoes_mesh(mesh) -> tuple[float, float, float]:
    if not mesh or not mesh.vertices:
        return (0.0, 0.0, 0.0)
    coords = [v.co for v in mesh.vertices]
    return tuple(max(c[i] for c in coords) - min(c[i] for c in coords) for i in range(3))  # type: ignore[return-value]


def _marcar_voxel_retry_feito(obj) -> None:
    if obj is None:
        return
    obj["_forge3d_voxel_retry_feito"] = 1


def _consumir_voxel_retry_feito(obj) -> bool:
    if obj is None or "_forge3d_voxel_retry_feito" not in obj:
        return False
    del obj["_forge3d_voxel_retry_feito"]
    return True


def aplicar_voxel_solidify_retry(
    obj,
    *,
    alpha_cards_ativo: bool = False,
    eh_organico: bool = False,
) -> dict | None:
    """Forca Solidify + VoxelRemesh + Shrinkwrap em retry CPU quando ``FORGE3D_RETRY_VOXEL_SOLIDIFY=1``."""
    if alpha_cards_ativo or os.environ.get("FORGE3D_RETRY_VOXEL_SOLIDIFY", "").strip() != "1":
        return None
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return None
    if not _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=eh_organico):
        return None
    _marcar_voxel_retry_feito(obj)
    return reparar_malha(obj, permitir_bordas_abertas=False)


def _eh_casca_fina_oca(obj, voxel_size: float) -> bool:
    """Detecta casca dupla oca fina (ex.: elmo/armadura) cuja parede colapsaria no Voxel+Shrinkwrap."""
    if obj is None or getattr(obj, "data", None) is None or not obj.data.polygons or voxel_size <= 0.0:
        return False
    exts = _extensoes_mesh(obj.data)
    max_ext = max(exts) if exts else 0.0
    diag = math.sqrt(sum(e * e for e in exts))
    if max_ext <= 1e-6 or diag <= 1e-6:
        return False

    from mathutils.bvhtree import BVHTree

    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
        bm.normal_update()
        bm.faces.ensure_lookup_table()
        if len(bm.faces) < 32:
            return False
        bvh = BVHTree.FromBMesh(bm)
        step = max(1, len(bm.faces) // 360)
        amostras = list(bm.faces)[::step]
        eps = max(1e-5, diag * 5e-5)
        max_dist = min(0.15 * diag, max(voxel_size * 4.0, 0.015 * max_ext))
        opp_dists: list[float] = []
        for f in amostras:
            if f.normal.length <= 1e-6:
                continue
            n = f.normal.normalized()
            c = f.calc_center_median()
            loc, norm, _idx, dist = bvh.ray_cast(c - n * eps, -n, max_dist)
            if loc is not None and norm is not None and norm.dot(n) < -0.35:
                opp_dists.append(float(dist) + eps)
    finally:
        bm.free()

    if len(opp_dists) < max(8, int(0.25 * len(amostras))):
        return False
    opp_dists.sort()
    p50 = opp_dists[len(opp_dists) // 2]
    return bool(p50 < max(voxel_size * 2.5, 0.004 * max_ext))


def _rodar_tentativa_voxel(obj, sw_ref, voxel_size: float, *, permitir_solidify: bool = True) -> None:
    exts = _extensoes_mesh(obj.data)
    max_ext = max(exts) if exts else 0.0
    eh_folha_fina = max_ext > 1e-6 and (min(exts) / max_ext) < 0.08
    eh_casca_fina = (not eh_folha_fina) and max_ext > 1e-6 and _eh_casca_fina_oca(obj, voxel_size)
    forcar_retry = os.environ.get("FORGE3D_RETRY_VOXEL_SOLIDIFY", "").strip() == "1"
    bo_inicial = 0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
        bordas = [e for e in bm.edges if len(e.link_faces) == 1]
        if (not eh_folha_fina) and (not eh_casca_fina) and 0 < len(bordas) <= 64:
            bmesh.ops.holes_fill(bm, edges=bordas, sides=0)
            bordas = [e for e in bm.edges if len(e.link_faces) == 1]
        bo_inicial = len(bordas)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    # Nunca usar holes_fill(sides=0) antes do voxel em malhas com bordas abertas grandes:
    # isso estica "lonas/teias" entre antenas, colunas e telhados. Solidify fino preserva 100% da silhueta.
    usou_solidify = permitir_solidify and (eh_folha_fina or eh_casca_fina or bo_inicial > 0 or forcar_retry)
    if usou_solidify:
        mod_sol = obj.modifiers.new("forge3d_voxel_solidify", "SOLIDIFY")
        if eh_casca_fina:
            # Parede minima (~0.010 * max_ext e >= 3.5 voxels) evita pinçamento no voxel e colapso de genero em cascas finas de armadura.
            mod_sol.thickness = max(voxel_size * 3.5, max_ext * 0.010)
        elif eh_folha_fina:
            # Folha plana/manto fino precisa de espessura minima fisica (~0.008 * max_ext e >= 2.5 voxels) para fechar estanque sem pinçar.
            mod_sol.thickness = max(voxel_size * 2.5, max_ext * 0.008)
        else:
            mod_sol.thickness = voxel_size * 1.0
        mod_sol.offset = 0.0
        _aplicar_mod(obj, mod_sol)

    mod = obj.modifiers.new("forge3d_voxel_remesh", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel_size
    if hasattr(mod, "use_smooth_shade"):
        mod.use_smooth_shade = True
    _aplicar_mod(obj, mod)

    if (not eh_casca_fina) and ((not eh_folha_fina) or forcar_retry):
        mod_sw = obj.modifiers.new("forge3d_voxel_shrinkwrap", "SHRINKWRAP")
        mod_sw.target, mod_sw.wrap_method, mod_sw.offset = sw_ref, "NEAREST_SURFACEPOINT", 0.0
        _aplicar_mod(obj, mod_sw)

    bm_p = bmesh.new()
    try:
        bm_p.from_mesh(obj.data)
        bm_p.faces.ensure_lookup_table()
        if (total_faces := len(bm_p.faces)) > 0:
            lixo = [f for c in _componentes_faces_bm(bm_p) if len(c) < 0.005 * float(total_faces) for f in c]
            if lixo and len(lixo) < total_faces:
                bmesh.ops.delete(bm_p, geom=lixo, context="FACES")
                _limpar_soltos_bm(bm_p)
            bmesh.ops.recalc_face_normals(bm_p, faces=list(bm_p.faces))
            bm_p.to_mesh(obj.data)
            obj.data.update()
    finally:
        bm_p.free()


def _trocar_mesh_seguro(obj, nova_mesh) -> None:
    antiga = obj.data
    obj.data = nova_mesh
    if antiga is not nova_mesh and antiga.users == 0:
        bpy.data.meshes.remove(antiga)


def _remesh_voxel_preservando_partes(
    obj, *, eh_organico: bool = True, max_encolhimento_h: float = 0.10, aplicar_csmooth: bool = True, permitir_solidify: bool = True
) -> bool:
    """Limpa nao-manifold via Voxel+Shrinkwrap (Solidify so em folha aberta/borda irrecuperavel), guardando oco."""
    if not eh_organico or not (obj and getattr(obj, "type", None) == "MESH" and obj.data and obj.data.vertices and obj.data.polygons):
        return False
    orig_topo = _contar_topo_bm(obj, weld_dist=1.8e-5)
    orig_fechada_ok = orig_topo[0] == 0 and orig_topo[2] == 0 and not _tem_conflito_winding_bm(obj)
    orig_fill, _orig_comps = _aabb_fill_e_comps_bm(obj) if orig_fechada_ok else (0.0, 0)
    backup_mesh = obj.data.copy()
    orig_exts = _extensoes_mesh(backup_mesh)
    max_ext = max(orig_exts) if orig_exts else 1.0
    vs_probe = max(0.001, min(0.004, max_ext / 320.0))
    eh_folha_ini = max_ext > 1e-6 and (min(orig_exts) / max_ext) < 0.08
    eh_casca_ini = (not eh_folha_ini) and max_ext > 1e-6 and _eh_casca_fina_oca(obj, vs_probe)
    voxel_base = vs_probe if eh_casca_ini else max(0.001, min(0.006, max_ext / 210.0))
    sw_ref = bpy.data.objects.new("forge3d_voxel_sw_ref", backup_mesh)
    sw_ref.matrix_world = obj.matrix_world.copy()
    bpy.context.collection.objects.link(sw_ref)
    sucesso = False
    try:
        for idx, vs in enumerate((voxel_base, max(0.001, voxel_base * 0.7))):
            if idx > 0:
                _trocar_mesh_seguro(obj, backup_mesh.copy())
            _rodar_tentativa_voxel(obj, sw_ref, vs, permitir_solidify=permitir_solidify)
            cur_exts = _extensoes_mesh(obj.data)
            encolheu = (not obj.data.polygons) or any(cur < (1.0 - max_encolhimento_h) * orig for cur, orig in zip(cur_exts, orig_exts) if orig > 1e-4)
            cur_fill, _cur_comps = _aabb_fill_e_comps_bm(obj)
            hollow_colapsou = orig_fechada_ok and (orig_fill > 0.05) and (cur_fill < 0.60 * orig_fill)
            if not encolheu and not hollow_colapsou and (orig_fechada_ok or cur_fill > 0.005):
                sucesso = True
                break
        if not sucesso:
            _trocar_mesh_seguro(obj, backup_mesh)
            return False
    finally:
        bpy.data.objects.remove(sw_ref, do_unlink=True)
        if not sucesso and obj.data is not backup_mesh:
            _trocar_mesh_seguro(obj, backup_mesh)
        elif sucesso and backup_mesh.users == 0:
            bpy.data.meshes.remove(backup_mesh)
    if eh_organico and aplicar_csmooth and obj.data.polygons:
        mod_cs = obj.modifiers.new("forge3d_voxel_csmooth", "CORRECTIVE_SMOOTH")
        mod_cs.factor, mod_cs.iterations = 0.25, 2
        _aplicar_mod(obj, mod_cs)
    return True


def _criar_vg_protecao(obj) -> str | None:
    if not obj.data.vertices:
        return None
    mw = obj.matrix_world
    coords = [mw @ v.co for v in obj.data.vertices]
    z_min = min(c.z for c in coords)
    if (h := max(c.z for c in coords) - z_min) <= 0.0:
        return None
    cx = 0.5 * (min(c.x for c in coords) + max(c.x for c in coords))
    vg_name = "forge3d_decimate_peso"
    vg_temp = obj.vertex_groups.new(name=vg_name)
    cabeca, pes, maos, pernas, resto = [], [], [], [], []
    # DECIMATE Collapse (invert_vertex_group=False) preserva mais os pesos MENORES.
    z_cabeca, z_pes, z_pernas = z_min + 0.78 * h, z_min + 0.14 * h, z_min + 0.50 * h
    z_mao_min, z_mao_max, x_mao = z_min + 0.30 * h, z_min + 0.70 * h, 0.20 * h
    for v, co in zip(obj.data.vertices, coords):
        if co.z >= z_cabeca:
            cabeca.append(v.index)
        elif co.z <= z_pes:
            pes.append(v.index)
        elif z_mao_min <= co.z <= z_mao_max and abs(co.x - cx) >= x_mao:
            maos.append(v.index)
        elif co.z <= z_pernas:
            pernas.append(v.index)
        else:
            resto.append(v.index)
    for grupo, peso in ((cabeca, 0.35), (pes, 0.75), (maos, 0.45), (pernas, 0.85), (resto, 1.0)):
        if grupo:
            vg_temp.add(grupo, peso, "REPLACE")
    return vg_name


def _smoothstep(t: float) -> float:
    x = max(0.0, min(1.0, float(t)))
    return x * x * (3.0 - 2.0 * x)


def _medir_bins_y_externo(
    world_cos: list[Vector],
    cx: float,
    z_lo: float,
    z_hi: float,
    x_pl: float,
    n_bins: int,
) -> dict[int, list[tuple[float, float, list[float]]]]:
    """Agrupa profundidade Y por fatia Z em cada lado externo (|x - cx| >= x_pl)."""
    dz = (z_hi - z_lo) / float(n_bins)
    por_lado: dict[int, dict[int, list[float]]] = {-1: {}, 1: {}}
    for co in world_cos:
        ax = abs(co.x - cx)
        if ax < x_pl or co.z < z_lo or co.z > z_hi:
            continue
        lado = -1 if co.x < cx else 1
        b = min(n_bins - 1, max(0, int((co.z - z_lo) / dz)))
        por_lado[lado].setdefault(b, []).append(float(co.y))
    bins_lado: dict[int, list[tuple[float, float, list[float]]]] = {-1: [], 1: []}
    for lado in (-1, 1):
        for b in sorted(por_lado[lado]):
            ys = por_lado[lado][b]
            if len(ys) >= 2:
                bins_lado[lado].append((z_lo + (b + 0.5) * dz, sum(ys) / float(len(ys)), ys))
    return bins_lado


def _interpolar_perfil_z(perfil: list[tuple[float, float, float]], z: float) -> tuple[float, float]:
    """Interpola (y_centroide, scale_y) ao longo das fatias Z populadas."""
    if len(perfil) == 1 or z <= perfil[0][0]:
        return perfil[0][1], perfil[0][2]
    if z >= perfil[-1][0]:
        return perfil[-1][1], perfil[-1][2]
    for i in range(len(perfil) - 1):
        z0, yc0, sc0 = perfil[i]
        z1, yc1, sc1 = perfil[i + 1]
        if z0 <= z <= z1:
            t = (z - z0) / max(z1 - z0, 1e-8)
            return yc0 + (yc1 - yc0) * t, sc0 + (sc1 - sc0) * t
    return perfil[-1][1], perfil[-1][2]


def afinar_maos_protuberantes_humanoide(
    obj,
    altura_min_z: float = 0.36,
    altura_max_z: float = 0.64,
    x_inicio: float = 0.20,
    x_pleno: float = 0.23,
    ratio_prof_y_max: float = 0.045,
) -> dict:
    """Afina maos/luvas protuberantes em Y no espaco mundo mantendo X/Z e silhueta frontal intactos."""
    vazio = {"aplicado": False, "prof_y_antes_m": 0.0, "prof_y_depois_m": 0.0, "verts_ajustados": 0}
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return vazio
    if not obj.data.vertices:
        return vazio
    if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
        _selecionar(obj)
        bpy.ops.object.mode_set(mode="OBJECT")

    mw = obj.matrix_world.copy()
    if abs(mw.determinant()) < 1e-12:
        return vazio
    mw_inv = mw.inverted()
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        if not bm.verts:
            return vazio
        world_cos = [mw @ v.co for v in bm.verts]
        xs = [c.x for c in world_cos]
        zs = [c.z for c in world_cos]
        z_min, z_max = min(zs), max(zs)
        h = z_max - z_min
        if h <= 1e-6:
            return vazio
        cx = 0.5 * (min(xs) + max(xs))
        z_lo = z_min + float(altura_min_z) * h
        z_hi = z_min + float(altura_max_z) * h
        if z_hi <= z_lo + 1e-6:
            return vazio
        x_in = float(x_inicio) * h
        x_pl = float(x_pleno) * h
        limiar_gatilho = 0.048 * h
        prof_alvo = float(ratio_prof_y_max) * h
        n_bins = 8
        dz = (z_hi - z_lo) / float(n_bins)
        z_fade = 0.03 * h

        bins_brutos = _medir_bins_y_externo(world_cos, cx, z_lo, z_hi, x_pl, n_bins)
        prof_antes = max(
            (max(ys) - min(ys) for lado in (-1, 1) for _zc, _yc, ys in bins_brutos[lado]),
            default=0.0,
        )
        if prof_antes <= limiar_gatilho:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        perfis_lado: dict[int, list[tuple[float, float, float]]] = {}
        bins_espessos: dict[int, dict[int, tuple[float, float]]] = {-1: {}, 1: {}}
        for lado in (-1, 1):
            perfil: list[tuple[float, float, float]] = []
            for zc, yc, ys in bins_brutos[lado]:
                depth = max(ys) - min(ys)
                sc = (prof_alvo / depth) if depth > limiar_gatilho else 1.0
                perfil.append((zc, yc, sc))
                if sc < 1.0:
                    b_idx = min(n_bins - 1, max(0, int((zc - z_lo) / dz)))
                    bins_espessos[lado][b_idx] = (yc, sc)
            if any(sc < 1.0 for _zc, _yc, sc in perfil):
                perfis_lado[lado] = perfil

        if not perfis_lado:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        verts_ajustados = 0
        for v, co in zip(bm.verts, world_cos):
            lado = -1 if co.x < cx else 1
            perfil = perfis_lado.get(lado)
            if not perfil:
                continue
            ax = abs(co.x - cx)
            if ax <= x_in or co.z < (z_lo - z_fade) or co.z > (z_hi + z_fade):
                continue
            wx = 1.0 if ax >= x_pl else _smoothstep((ax - x_in) / max(x_pl - x_in, 1e-8))
            if co.z < z_lo:
                wz = _smoothstep((co.z - (z_lo - z_fade)) / max(z_fade, 1e-8))
            elif co.z > z_hi:
                wz = _smoothstep(((z_hi + z_fade) - co.z) / max(z_fade, 1e-8))
            else:
                wz = 1.0
            yc_loc, sc_loc = _interpolar_perfil_z(perfil, float(co.z))
            if z_lo <= co.z <= z_hi:
                b_v = min(n_bins - 1, max(0, int((co.z - z_lo) / dz)))
                if b_v in bins_espessos[lado]:
                    yc_bin, sc_bin = bins_espessos[lado][b_v]
                    if sc_bin < sc_loc:
                        sc_loc = sc_bin
                        yc_loc = yc_bin
            sc_eff = 1.0 + (wx * wz) * (sc_loc - 1.0)
            new_y = yc_loc + (float(co.y) - yc_loc) * sc_eff
            if abs(new_y - float(co.y)) > 1e-7:
                v.co = mw_inv @ Vector((float(co.x), new_y, float(co.z)))
                verts_ajustados += 1

        if verts_ajustados == 0:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        world_pos = [mw @ v.co for v in bm.verts]
        bins_pos = _medir_bins_y_externo(world_pos, cx, z_lo, z_hi, x_pl, n_bins)
        prof_depois = max(
            (max(ys) - min(ys) for lado in (-1, 1) for _zc, _yc, ys in bins_pos[lado]),
            default=0.0,
        )
        bm.normal_update()
        bm.to_mesh(obj.data)
        obj.data.update()
        return {
            "aplicado": True,
            "prof_y_antes_m": round(prof_antes, 5),
            "prof_y_depois_m": round(prof_depois, 5),
            "verts_ajustados": verts_ajustados,
        }
    finally:
        bm.free()


def _marcar_arestas_sharp(obj, angulo_graus: float) -> None:
    if obj is None or getattr(obj, "data", None) is None:
        return
    _selecionar(obj)
    if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
        bpy.ops.object.mode_set(mode="OBJECT")
    if hasattr(obj.data, "set_sharp_from_angle"):
        obj.data.set_sharp_from_angle(angle=math.radians(float(angulo_graus)))
        obj.data.update()


def _aplicar_decimate_passo(obj, ratio: float, vg_name: str | None = None, vg_factor: float = 0.65, *, preservar_arestas: bool = False) -> None:
    mod = obj.modifiers.new("forge3d_decimate", "DECIMATE")
    mod.ratio = max(0.01, min(1.0, float(ratio)))
    if preservar_arestas and hasattr(mod, "delimit"):
        mod.delimit = {"SHARP", "SEAM"}
    if vg_name is not None:
        mod.vertex_group, mod.invert_vertex_group = vg_name, False
        if hasattr(mod, "vertex_group_factor"):
            mod.vertex_group_factor = vg_factor
    _aplicar_mod(obj, mod)


def _area_media_face_mundo(obj) -> float:
    polys = getattr(getattr(obj, "data", None), "polygons", None)
    if not polys:
        return 1e-4
    det = abs(obj.matrix_world.determinant())
    escala_area = det ** (2.0 / 3.0) if det > 1e-12 else 1.0
    area_tot = sum(float(p.area) for p in polys) * escala_area
    return max(1e-8, area_tot / float(len(polys)))


def _decimar_progressivo(obj, alvo_tris: int, proteger_cabeca_maos: bool, *, preservar_arestas: bool = False) -> int:
    for _passo in range(10):
        if (cur := malha_triangulada(obj)) <= alvo_tris or cur <= 4:
            break
        frac = (alvo_tris * 0.985) / float(cur)
        baixo_ratio = (alvo_tris / float(cur)) < 0.35
        ratio = max(0.45, frac) if baixo_ratio else frac
        if proteger_cabeca_maos and cur <= alvo_tris * 6.0:
            vg_name = _criar_vg_protecao(obj)
            # No Blender 5.2 DECIMATE Collapse, vertex_group_factor soma offset ao erro quadrico (~area media da face).
            # Escalar pela area media mundial mantem invariancia exata a escala (s^2) e adapta-se a densidade da malha.
            a_med = _area_media_face_mundo(obj)
            escala_vg = 8.0 if baixo_ratio else 13.5
            vg_fator = max(1e-5, min(1.0, escala_vg * a_med))
        else:
            vg_name = None
            vg_fator = 0.0
        try:
            _aplicar_decimate_passo(obj, ratio, vg_name=vg_name, vg_factor=vg_fator, preservar_arestas=preservar_arestas)
        finally:
            if vg_name is not None and (vg_ref := obj.vertex_groups.get(vg_name)) is not None:
                obj.vertex_groups.remove(vg_ref)
        if malha_triangulada(obj) >= cur:
            break
    tris_pos = malha_triangulada(obj)
    for _passo_fb in range(3):
        if tris_pos <= alvo_tris or tris_pos <= 4:
            break
        _aplicar_decimate_passo(obj, (alvo_tris * 0.985) / float(tris_pos), preservar_arestas=preservar_arestas)
        if (novo_tris := malha_triangulada(obj)) >= tris_pos:
            break
        tris_pos = novo_tris
    if preservar_arestas:
        for _passo_relax in range(2):
            if tris_pos <= alvo_tris or tris_pos <= 4:
                break
            _aplicar_decimate_passo(obj, (alvo_tris * 0.985) / float(tris_pos), preservar_arestas=False)
            if (novo_tris := malha_triangulada(obj)) >= tris_pos:
                break
            tris_pos = novo_tris
    return tris_pos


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


def _garantir_orientacao_mesh(obj) -> None:
    if obj is None or getattr(obj, "type", None) != "MESH" or not obj.data.polygons:
        return
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        _garantir_orientacao_externa_bm(bm)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def abrir_capa_tubo_fechado(obj) -> dict:
    """Se a capa foi reconstruida como tubo fechado, remove a metade frontal preservando o manto dorsal."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None or len(obj.data.vertices) < 16:
        return {"aplicado": False, "motivo": "malha_vazia"}
    vs = [v.co for v in obj.data.vertices]
    xs, zs = [v.x for v in vs], [v.z for v in vs]
    w, h, cx, zmin = max(xs) - min(xs), max(zs) - min(zs), 0.5 * (min(xs) + max(xs)), min(zs)
    if w < 1e-4 or h < 1e-4:
        return {"aplicado": False, "motivo": "bbox_degenerada"}
    cuts: list[float] = []
    for frac in (0.20, 0.35, 0.50, 0.65, 0.80):
        zt = zmin + frac * h
        ys = sorted(v.y for v in vs if abs(v.z - zt) <= 0.04 * h and abs(v.x - cx) <= 0.14 * w)
        if len(ys) >= 10:
            gap, glo, ghi = max(((b - a, a, b) for a, b in zip(ys, ys[1:])), default=(0.0, 0.0, 0.0))
            if gap >= 0.06 * h:
                cuts.append(glo + 0.55 * (ghi - glo))
    if len(cuts) < 3:
        return {"aplicado": False, "motivo": "sem_tubo_fechado", "fatias_cavidade": len(cuts)}
    y_cut = sorted(cuts)[len(cuts) // 2]
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
        bmesh.ops.bisect_plane(
            bm, geom=geom, plane_co=Vector((0.0, y_cut, 0.0)),
            plane_no=Vector((0.0, 1.0, 0.0)), clear_outer=True, use_snap_center=False,
        )
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()
    obj["forge3d_capa_tubo_aberto"] = 1
    return {
        "aplicado": True,
        "fatias_cavidade": len(cuts),
        "y_cut": round(float(y_cut), 5),
        "faces_restantes": len(obj.data.polygons),
    }


def _solidificar_capa_aberta_low(obj) -> bool:
    """Solidifica, remesha via Voxel e suaviza a capa aberta sem destruir a casca high de bake."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None or not obj.data.polygons:
        return False
    obj["forge3d_capa_tubo_aberto"] = 0
    backup = obj.data.copy()
    try:
        h = max(_extensoes_mesh(obj.data)[2], 1e-4)
        mod_sol = obj.modifiers.new("forge3d_capa_sol", "SOLIDIFY")
        mod_sol.thickness, mod_sol.offset = 0.015 * h, 0.0
        _aplicar_mod(obj, mod_sol)
        mod_vx = obj.modifiers.new("forge3d_capa_vx", "REMESH")
        mod_vx.mode, mod_vx.voxel_size = "VOXEL", max(0.005, 0.0055 * h)
        if hasattr(mod_vx, "use_smooth_shade"):
            mod_vx.use_smooth_shade = True
        _aplicar_mod(obj, mod_vx)
        mod_cs = obj.modifiers.new("forge3d_capa_cs", "CORRECTIVE_SMOOTH")
        mod_cs.factor, mod_cs.iterations = 0.35, 3
        if hasattr(mod_cs, "smooth_type"):
            mod_cs.smooth_type = "LENGTH_WEIGHTED"
        _aplicar_mod(obj, mod_cs)
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            bm.faces.ensure_lookup_table()
            total_f = len(bm.faces)
            if total_f > 0:
                lixo = [f for c in _componentes_faces_bm(bm) if len(c) < 0.05 * float(total_f) for f in c]
                if lixo and len(lixo) < total_f:
                    bmesh.ops.delete(bm, geom=lixo, context="FACES")
                    _limpar_soltos_bm(bm)
                _garantir_orientacao_externa_bm(bm)
                bm.to_mesh(obj.data)
                obj.data.update()
        finally:
            bm.free()
        if len(obj.data.polygons) < 4:
            raise RuntimeError("solidificar_capa zerou malha")
        if backup.users == 0:
            bpy.data.meshes.remove(backup)
        return True
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        print(f"[postprocess] aviso solidificar capa em {obj.name}: {exc}", file=sys.stderr)
        _trocar_mesh_seguro(obj, backup)
        return False


def _remesh_voxel_partes_vazadas(obj, *, vdiv: float = 180.0) -> bool:
    """Remesha por componente apenas partes sujas de props vazados, preservando partes limpas."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None or not obj.data.polygons:
        return False
    backup = obj.data.copy()
    extra_names: list[str] = []
    sucesso = False
    estava_linkado = obj.name in bpy.context.scene.objects
    if not estava_linkado:
        bpy.context.collection.objects.link(obj)

    def _limpar_scraps_e_normais(alvo) -> None:
        bm_s = bmesh.new()
        try:
            bm_s.from_mesh(alvo.data)
            bm_s.faces.ensure_lookup_table()
            if (tot_s := len(bm_s.faces)) > 0:
                comps_s = _componentes_faces_bm(bm_s)
                maior_s = max((len(c) for c in comps_s), default=0)
                lixo = [f for c in comps_s if len(c) < maior_s and len(c) < 0.02 * float(tot_s) for f in c]
                if lixo and len(lixo) < tot_s:
                    bmesh.ops.delete(bm_s, geom=lixo, context="FACES")
                    _limpar_soltos_bm(bm_s)
                if bm_s.faces:
                    bmesh.ops.recalc_face_normals(bm_s, faces=list(bm_s.faces))
                bm_s.to_mesh(alvo.data)
                alvo.data.update()
        finally:
            bm_s.free()

    try:
        _kbw.sellar_costuras_kitbash(obj, permitir_vazado=True, commit_se_conflito=True)
        diag_all = math.sqrt(sum(x * x for x in _extensoes_mesh(obj.data)))
        if diag_all <= 1e-6:
            return False
        antes_objs = set(bpy.data.objects)
        if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
            bpy.ops.object.mode_set(mode="OBJECT")
        _selecionar(obj)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="LOOSE")
        bpy.ops.object.mode_set(mode="OBJECT")
        novos = [o for o in bpy.data.objects if o not in antes_objs and o.type == "MESH"]
        extra_names.extend(o.name for o in novos)
        parts = [obj] + novos
        tot_f = sum(len(p.data.polygons) for p in parts)
        max_f = max((len(p.data.polygons) for p in parts), default=0)
        kept: list[tuple] = []
        for p in parts:
            dg_p = math.sqrt(sum(x * x for x in _extensoes_mesh(p.data)))
            nf_p = len(p.data.polygons)
            if nf_p < max_f and nf_p < max(12, int(0.005 * tot_f)) and dg_p < 0.15 * diag_all:
                if p is not obj:
                    m_p = p.data
                    bpy.data.objects.remove(p, do_unlink=True)
                    if m_p is not None and m_p.users == 0:
                        bpy.data.meshes.remove(m_p)
            else:
                kept.append((p, dg_p))
        sujas, limpas = [], []
        for p, dg_p in kept:
            nm_p, _nv_p, bnd_p = _contar_topo_bm(p, weld_dist=0.0)
            if nm_p > 0 or bnd_p > 0 or _tem_conflito_winding_bm(p, weld_dist=1.8e-5):
                sujas.append((p, dg_p))
            else:
                limpas.append(p)
        if not sujas or not limpas or max(dg_p for _, dg_p in sujas) >= 0.75 * diag_all:
            return False
        sujas_ok = []
        for p, dg_p in sujas:
            vs = max(0.0005, dg_p / float(vdiv))
            p_bkp = p.data.copy()
            try:
                mod_vx = p.modifiers.new("forge3d_part_vx", "REMESH")
                mod_vx.mode, mod_vx.voxel_size = "VOXEL", vs
                if hasattr(mod_vx, "use_smooth_shade"):
                    mod_vx.use_smooth_shade = True
                _aplicar_mod(p, mod_vx)
                _limpar_scraps_e_normais(p)
                nm_c, _nv_c, bnd_c = _contar_topo_bm(p, weld_dist=0.0)
                if len(p.data.polygons) < 4 or nm_c > 0 or bnd_c > 0 or _tem_conflito_winding_bm(p, weld_dist=1.8e-5):
                    _trocar_mesh_seguro(p, p_bkp.copy())
                    mod_sol = p.modifiers.new("forge3d_part_sol", "SOLIDIFY")
                    mod_sol.thickness, mod_sol.offset = vs, 0.0
                    _aplicar_mod(p, mod_sol)
                    mod_vx2 = p.modifiers.new("forge3d_part_vx2", "REMESH")
                    mod_vx2.mode, mod_vx2.voxel_size = "VOXEL", vs
                    if hasattr(mod_vx2, "use_smooth_shade"):
                        mod_vx2.use_smooth_shade = True
                    _aplicar_mod(p, mod_vx2)
                    _limpar_scraps_e_normais(p)
            finally:
                if p_bkp.users == 0:
                    bpy.data.meshes.remove(p_bkp)
            if len(p.data.polygons) >= 4:
                sujas_ok.append(p)
        if not sujas_ok:
            return False
        vivos = limpas + sujas_ok
        kept_objs = ([obj] if obj in vivos else []) + [o for o in vivos if o is not obj]
        bpy.ops.object.select_all(action="DESELECT")
        for o in kept_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = kept_objs[0]
        if len(kept_objs) > 1:
            bpy.ops.object.join()
        alvo = kept_objs[0]
        if alvo is not obj:
            _trocar_mesh_seguro(obj, alvo.data.copy())
            m_a = alvo.data
            bpy.data.objects.remove(alvo, do_unlink=True)
            if m_a is not None and m_a.users == 0:
                bpy.data.meshes.remove(m_a)
        if len(obj.data.polygons) < 4:
            return False
        nm_f, _nv_f, bnd_f = _contar_topo_bm(obj, weld_dist=1.8e-5)
        if nm_f > 0 or bnd_f > 0 or _tem_conflito_winding_bm(obj, weld_dist=1.8e-5):
            return False
        sucesso = True
        return True
    finally:
        for nm_e in extra_names:
            o_e = bpy.data.objects.get(nm_e)
            if o_e is not None and o_e is not obj:
                m_e = o_e.data
                bpy.data.objects.remove(o_e, do_unlink=True)
                if m_e is not None and m_e.users == 0:
                    bpy.data.meshes.remove(m_e)
        if not sucesso:
            _trocar_mesh_seguro(obj, backup)
        elif backup.users == 0:
            bpy.data.meshes.remove(backup)
        if not estava_linkado and obj.name in bpy.context.collection.objects:
            bpy.context.collection.objects.unlink(obj)


def _tentar_voxel_pre_dec(
    obj, backup_pre_dec, *, aplicar_csmooth: bool, permitir_solidify: bool = True, tentar_partes_vazadas: bool = False
) -> tuple[bool, None]:
    """Restaura backup pre-decimate, tenta voxel remesh e cai para a malha decimada se falhar."""
    dec_backup = obj.data.copy() if backup_pre_dec is not None else None
    if backup_pre_dec is not None:
        _trocar_mesh_seguro(obj, backup_pre_dec)
    if (tentar_partes_vazadas and _remesh_voxel_partes_vazadas(obj)) or _remesh_voxel_preservando_partes(
        obj, eh_organico=True, aplicar_csmooth=aplicar_csmooth, permitir_solidify=permitir_solidify
    ):
        if dec_backup is not None and dec_backup.users == 0:
            bpy.data.meshes.remove(dec_backup)
        return True, None
    if dec_backup is not None:
        _trocar_mesh_seguro(obj, dec_backup)
    return False, None


def decimar(obj, alvo_tris: int, proteger_cabeca_maos: bool = False, *, taubin_fn=None, eh_organico: bool | None = None, angulo_sharp_graus: float = 38.0, permitir_bordas_abertas: bool = False, permitir_vazado: bool | None = None) -> int:
    _ = taubin_fn
    if (not permitir_bordas_abertas) and bool(obj.get("forge3d_capa_tubo_aberto")):
        if _solidificar_capa_aberta_low(obj):
            if alvo_tris > 0 and malha_triangulada(obj) > alvo_tris:
                _decimar_progressivo(obj, alvo_tris, False)
            _garantir_orientacao_mesh(obj)
            return malha_triangulada(obj)
    ja_voxel_retry = _consumir_voxel_retry_feito(obj)
    forcar_voxel_retry = (
        not ja_voxel_retry
        and not permitir_bordas_abertas
        and os.environ.get("FORGE3D_RETRY_VOXEL_SOLIDIFY", "").strip() == "1"
    )
    if alvo_tris <= 0 or (tris := malha_triangulada(obj)) <= alvo_tris:
        if forcar_voxel_retry:
            eh_org_flag = bool(proteger_cabeca_maos) if eh_organico is None else bool(eh_organico)
            _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=eh_org_flag)
            if alvo_tris > 0 and malha_triangulada(obj) > alvo_tris:
                _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos and eh_org_flag, preservar_arestas=not eh_org_flag)
        return malha_triangulada(obj)
    permitir_vazado_eff = bool(permitir_vazado) if permitir_vazado is not None else bool(hasattr(obj, "get") and obj.get("_forge3d_permitir_vazado"))
    vazado_estanque = False
    if permitir_vazado_eff and not permitir_bordas_abertas:
        nm_vz, _nv_vz, bnd_vz = _contar_topo_bm(obj, weld_dist=0.0)
        vazado_estanque = (bnd_vz == 0 and nm_vz == 0 and not _tem_conflito_winding_bm(obj))
    casca_vai_voxel = False
    if not permitir_bordas_abertas and not vazado_estanque:
        raw_nm, _rv, raw_open = _contar_topo_bm(obj, weld_dist=0.0)
        w_nm, _wv, w_open = _contar_topo_bm(obj, weld_dist=1.8e-5)
        exts_pre = _extensoes_mesh(obj.data)
        vs_pre = max(0.001, min(0.004, (max(exts_pre) if exts_pre else 1.0) / 420.0))
        # Casca dupla fina precisa ir intacta para Solidify+Voxel; reparar_malha antes costura/esmaga as duas paredes.
        casca_vai_voxel = (w_open >= 20 or w_nm >= 20) and _eh_casca_fina_oca(obj, vs_pre)
        if not casca_vai_voxel and ((raw_open - w_open) >= 16 or (raw_nm - w_nm) >= 16):
            reparar_malha(obj, permitir_bordas_abertas=False)
            tris = malha_triangulada(obj)
            if tris <= alvo_tris:
                return tris
    if not (bool(proteger_cabeca_maos) if eh_organico is None else bool(eh_organico)):
        exts_hs = _extensoes_mesh(obj.data)
        espesso_hs = max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.035
        tem_conflito_pre = (not permitir_bordas_abertas) and _tem_conflito_winding_bm(obj)
        precisa_voxel_hs = (not vazado_estanque) and (
            forcar_voxel_retry or casca_vai_voxel or (espesso_hs and tem_conflito_pre) or (
                max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.08 and _contar_topo_bm(obj, weld_dist=1.8e-5)[2] >= 20
            )
        )
        voxel_hs = (
            (
                (permitir_vazado_eff and _remesh_voxel_partes_vazadas(obj))
                or _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=False, permitir_solidify=True)
            )
            if (not permitir_bordas_abertas and precisa_voxel_hs)
            else False
        )
        backup_hs = obj.data.copy() if (not permitir_bordas_abertas and not voxel_hs and obj.data is not None) else None
        try:
            _marcar_arestas_sharp(obj, angulo_sharp_graus)
            _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
            if permitir_vazado_eff and not permitir_bordas_abertas:
                nm_pd, _nv_pd, bnd_pd = _contar_topo_bm(obj, weld_dist=0.0)
                if nm_pd > 0 or bnd_pd > 0:
                    _kbw.sellar_costuras_kitbash(obj, permitir_vazado=True)
            nm_fin_hs, _nv_fhs, bnd_fin_hs = _contar_topo_bm(obj, weld_dist=1.8e-5)
            precisa_fb_hs = (
                (nm_fin_hs > 0 or bnd_fin_hs > 0 or _tem_conflito_winding_bm(obj))
                if permitir_vazado_eff
                else (espesso_hs and (tem_conflito_pre or _tem_conflito_winding_bm(obj) or bnd_fin_hs > 0))
            )
            if (not permitir_bordas_abertas) and (not voxel_hs) and precisa_fb_hs:
                ok_fb, backup_hs = _tentar_voxel_pre_dec(
                    obj, backup_hs, aplicar_csmooth=False, permitir_solidify=True, tentar_partes_vazadas=permitir_vazado_eff
                )
                if ok_fb:
                    _marcar_arestas_sharp(obj, angulo_sharp_graus)
                    _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
        finally:
            if backup_hs is not None and backup_hs.users == 0:
                bpy.data.meshes.remove(backup_hs)
        if not permitir_bordas_abertas:
            _garantir_orientacao_mesh(obj)
        return malha_triangulada(obj)
    tem_conflito_org = (not permitir_bordas_abertas) and _tem_conflito_winding_bm(obj)
    if (voxel_tentado := (not permitir_bordas_abertas and (forcar_voxel_retry or casca_vai_voxel or tem_conflito_org or (tris > max(alvo_tris * 2, 40_000) and _contar_nao_manifold(obj, weld_dist=1e-6)[0] >= 20)))):
        _remesh_voxel_preservando_partes(obj)
    backup_pre_dec = obj.data.copy() if (not permitir_bordas_abertas and not voxel_tentado and obj.data is not None) else None
    try:
        tris_pos = _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
        if (not permitir_bordas_abertas) and not voxel_tentado and (
            (proteger_cabeca_maos and (tris_pos > alvo_tris or _contar_nao_manifold(obj)[0] >= 20))
            or _tem_conflito_winding_bm(obj)
        ):
            ok_org, backup_pre_dec = _tentar_voxel_pre_dec(obj, backup_pre_dec, aplicar_csmooth=True)
            if ok_org:
                _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
    finally:
        if backup_pre_dec is not None and backup_pre_dec.users == 0:
            bpy.data.meshes.remove(backup_pre_dec)
    if proteger_cabeca_maos and obj.data.vertices:
        bm_pos = bmesh.new()
        bm_pos.from_mesh(obj.data)
        _relaxar_arestas_dobradas_bm(bm_pos, passadas=4)
        bm_pos.to_mesh(obj.data)
        bm_pos.free()
        obj.data.update()
    if not permitir_bordas_abertas:
        _garantir_orientacao_mesh(obj)
    return malha_triangulada(obj)
