"""Postprocess vazados."""

from __future__ import annotations

import os
import math
import sys
import bmesh
import bpy
from mathutils import Vector
if __package__:
    from . import kitbash_weld_helper as _kbw
    from .postprocess_scene import _selecionar
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import kitbash_weld_helper as _kbw
    from postprocess_scene import _selecionar


if __package__:
    from .postprocess_topologia import (
        _limpar_soltos_bm,
        _componentes_faces_bm,
        _garantir_orientacao_externa_bm,
        _tem_conflito_winding_bm,
    )
    from .postprocess_voxel import (
        _contar_topo_bm,
        _aplicar_mod,
        _extensoes_mesh,
        _trocar_mesh_seguro,
    )
else:
    from postprocess_topologia import (
        _limpar_soltos_bm,
        _componentes_faces_bm,
        _garantir_orientacao_externa_bm,
        _tem_conflito_winding_bm,
    )
    from postprocess_voxel import (
        _contar_topo_bm,
        _aplicar_mod,
        _extensoes_mesh,
        _trocar_mesh_seguro,
    )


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
