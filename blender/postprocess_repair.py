"""Camada L1 de postprocess: reparo de malha, suavizacao bmesh e decimate."""

from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

if __package__:
    from .postprocess_scene import _selecionar, malha_triangulada
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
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


def _rodar_tentativa_voxel(obj, sw_ref, voxel_size: float) -> None:
    exts = _extensoes_mesh(obj.data)
    eh_folha_fina = max(exts) > 1e-6 and (min(exts) / max(exts)) < 0.08
    forcar_retry = os.environ.get("FORGE3D_RETRY_VOXEL_SOLIDIFY", "").strip() == "1"
    bo_inicial = 0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1.8e-5)
        bordas = [e for e in bm.edges if len(e.link_faces) == 1]
        if (not eh_folha_fina) and 0 < len(bordas) <= 16:
            bmesh.ops.holes_fill(bm, edges=bordas, sides=0)
            bordas = [e for e in bm.edges if len(e.link_faces) == 1]
        bo_inicial = len(bordas)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    # Nunca usar holes_fill(sides=0) antes do voxel em malhas com bordas abertas grandes:
    # isso estica "lonas/teias" entre antenas, colunas e telhados. Solidify fino preserva 100% da silhueta.
    usou_solidify = eh_folha_fina or bo_inicial > 0 or forcar_retry
    if usou_solidify:
        mod_sol = obj.modifiers.new("forge3d_voxel_solidify", "SOLIDIFY")
        mod_sol.thickness = voxel_size * (1.8 if eh_folha_fina else 2.2)
        mod_sol.offset = 0.0
        _aplicar_mod(obj, mod_sol)

    mod = obj.modifiers.new("forge3d_voxel_remesh", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel_size
    if hasattr(mod, "use_smooth_shade"):
        mod.use_smooth_shade = True
    _aplicar_mod(obj, mod)

    if (not usou_solidify) or forcar_retry:
        mod_sw = obj.modifiers.new("forge3d_voxel_shrinkwrap", "SHRINKWRAP")
        mod_sw.target, mod_sw.wrap_method, mod_sw.offset = sw_ref, "NEAREST_SURFACEPOINT", min(0.001, voxel_size * 0.2)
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
    obj, *, eh_organico: bool = True, max_encolhimento_h: float = 0.10, aplicar_csmooth: bool = True
) -> bool:
    """Limpa nao-manifold via Voxel+Shrinkwrap (Solidify so em folha aberta/borda irrecuperavel), guardando oco."""
    if not eh_organico or not (obj and getattr(obj, "type", None) == "MESH" and obj.data and obj.data.vertices and obj.data.polygons):
        return False
    orig_fill, _orig_comps = _aabb_fill_e_comps_bm(obj)
    backup_mesh = obj.data.copy()
    orig_exts = _extensoes_mesh(backup_mesh)
    max_ext = max(orig_exts) if orig_exts else 1.0
    voxel_base = max(0.0035, min(0.006, max_ext / 210.0))
    sw_ref = bpy.data.objects.new("forge3d_voxel_sw_ref", backup_mesh)
    sw_ref.matrix_world = obj.matrix_world.copy()
    bpy.context.collection.objects.link(sw_ref)
    sucesso = False
    try:
        for idx, vs in enumerate((voxel_base, voxel_base * 0.6)):
            if idx > 0:
                _trocar_mesh_seguro(obj, backup_mesh.copy())
            _rodar_tentativa_voxel(obj, sw_ref, vs)
            cur_exts = _extensoes_mesh(obj.data)
            encolheu = (not obj.data.polygons) or any(cur < (1.0 - max_encolhimento_h) * orig for cur, orig in zip(cur_exts, orig_exts) if orig > 1e-4)
            cur_fill, _cur_comps = _aabb_fill_e_comps_bm(obj)
            if not encolheu and not ((orig_fill > 0.05) and (cur_fill < 0.60 * orig_fill)):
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
    cabeca, pes, maos, resto = [], [], [], []
    z_cabeca, z_pes, z_mao_min, z_mao_max, x_mao = z_min + 0.76 * h, z_min + 0.14 * h, z_min + 0.30 * h, z_min + 0.70 * h, 0.25 * h
    for v, co in zip(obj.data.vertices, coords):
        if co.z >= z_cabeca:
            cabeca.append(v.index)
        elif co.z <= z_pes:
            pes.append(v.index)
        elif z_mao_min <= co.z <= z_mao_max and abs(co.x - cx) >= x_mao:
            maos.append(v.index)
        else:
            resto.append(v.index)
    for grupo, peso in ((cabeca, 0.45), (pes, 0.55), (maos, 0.60), (resto, 1.0)):
        if grupo:
            vg_temp.add(grupo, peso, "REPLACE")
    return vg_name


def _marcar_arestas_sharp(obj, angulo_graus: float) -> None:
    if obj is None or getattr(obj, "data", None) is None:
        return
    _selecionar(obj)
    if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
        bpy.ops.object.mode_set(mode="OBJECT")
    if hasattr(obj.data, "set_sharp_from_angle"):
        obj.data.set_sharp_from_angle(angle=math.radians(float(angulo_graus)))
        obj.data.update()


def _aplicar_decimate_passo(obj, ratio: float, vg_name: str | None = None, vg_factor: float = 0.30, *, preservar_arestas: bool = False) -> None:
    mod = obj.modifiers.new("forge3d_decimate", "DECIMATE")
    mod.ratio = max(0.01, min(1.0, float(ratio)))
    if preservar_arestas and hasattr(mod, "delimit"):
        mod.delimit = {"SHARP", "SEAM"}
    if vg_name is not None:
        mod.vertex_group, mod.invert_vertex_group = vg_name, False
        if hasattr(mod, "vertex_group_factor"):
            mod.vertex_group_factor = vg_factor
    _aplicar_mod(obj, mod)


def _decimar_progressivo(obj, alvo_tris: int, proteger_cabeca_maos: bool, *, preservar_arestas: bool = False) -> int:
    for _passo in range(10):
        if (cur := malha_triangulada(obj)) <= alvo_tris or cur <= 4:
            break
        frac = (alvo_tris * 0.985) / float(cur)
        baixo_ratio = (alvo_tris / float(cur)) < 0.35
        ratio = max(0.45, frac) if baixo_ratio else frac
        vg_name = None if baixo_ratio else (_criar_vg_protecao(obj) if (proteger_cabeca_maos and cur <= alvo_tris * 2.5) else None)
        try:
            _aplicar_decimate_passo(obj, ratio, vg_name=vg_name, vg_factor=0.30, preservar_arestas=preservar_arestas)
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


def decimar(obj, alvo_tris: int, proteger_cabeca_maos: bool = False, *, taubin_fn=None, eh_organico: bool | None = None, angulo_sharp_graus: float = 38.0, permitir_bordas_abertas: bool = False) -> int:
    _ = taubin_fn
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
    if not (bool(proteger_cabeca_maos) if eh_organico is None else bool(eh_organico)):
        exts_hs = _extensoes_mesh(obj.data)
        voxel_hs = False
        if (not permitir_bordas_abertas) and (
            forcar_voxel_retry
            or (max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.08 and _contar_topo_bm(obj, weld_dist=1.8e-5)[2] >= 20)
        ):
            voxel_hs = _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=False)
        _marcar_arestas_sharp(obj, angulo_sharp_graus)
        _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
        if (not permitir_bordas_abertas) and (not voxel_hs) and max(exts_hs) > 1e-6 and (min(exts_hs) / max(exts_hs)) >= 0.08 and _tem_conflito_winding_bm(obj):
            if _remesh_voxel_preservando_partes(obj, eh_organico=True, aplicar_csmooth=False):
                _marcar_arestas_sharp(obj, angulo_sharp_graus)
                _decimar_progressivo(obj, alvo_tris, False, preservar_arestas=True)
        return malha_triangulada(obj)
    if (voxel_tentado := (not permitir_bordas_abertas and (forcar_voxel_retry or (tris > max(alvo_tris * 2, 40_000) and _contar_nao_manifold(obj, weld_dist=1e-6)[0] >= 20)))):
        _remesh_voxel_preservando_partes(obj)
    tris_pos = _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
    if proteger_cabeca_maos and not voxel_tentado and (tris_pos > alvo_tris or _contar_nao_manifold(obj)[0] >= 20) and _remesh_voxel_preservando_partes(obj):
        _decimar_progressivo(obj, alvo_tris, proteger_cabeca_maos)
    if proteger_cabeca_maos and obj.data.vertices:
        bm_pos = bmesh.new()
        bm_pos.from_mesh(obj.data)
        _relaxar_arestas_dobradas_bm(bm_pos, passadas=4)
        bm_pos.to_mesh(obj.data)
        bm_pos.free()
        obj.data.update()
    return malha_triangulada(obj)
