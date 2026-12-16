"""Postprocess voxel."""

from __future__ import annotations

import sys
import math
import os
import bmesh
import bpy
if __package__:
    from .postprocess_scene import _selecionar
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import _selecionar


if __package__:
    from .postprocess_topologia import (
        _limpar_soltos_bm,
        _componentes_faces_bm,
        reparar_malha,
        _media_vizinhos,
        _tem_conflito_winding_bm,
    )
else:
    from postprocess_topologia import (
        _limpar_soltos_bm,
        _componentes_faces_bm,
        reparar_malha,
        _media_vizinhos,
        _tem_conflito_winding_bm,
    )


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
    obj, *, eh_organico: bool = True, max_encolhimento_h: float = 0.10, aplicar_csmooth: bool = True,
    permitir_solidify: bool = True, tentativa=_rodar_tentativa_voxel,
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
            if permitir_solidify:
                tentativa(obj, sw_ref, vs)
            else:
                tentativa(obj, sw_ref, vs, permitir_solidify=False)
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
