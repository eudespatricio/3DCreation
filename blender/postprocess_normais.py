"""Postprocess normais."""

from __future__ import annotations

import os
import math
import sys
import bmesh
import bpy
from mathutils import Vector
if __package__:
    from .postprocess_scene import PARTES_RIGIDAS, TIPOS_ORGANICOS, _selecionar
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import PARTES_RIGIDAS, TIPOS_ORGANICOS, _selecionar



def _resolver_config_suavizacao(job: dict, bruto: dict) -> dict:
    """Resolve parametros de suavizacao de normais (organico 65 deg vs hard-surface 38 deg)."""
    item = job.get("item") if isinstance(job.get("item"), dict) else {}
    cfg_raw = job.get("suavizacao_normais") or item.get("suavizacao_normais") or {}
    cfg = cfg_raw if isinstance(cfg_raw, dict) else {}
    modo = str(cfg.get("modo") or "auto").strip().lower()
    tipo = str(job.get("tipo") or item.get("tipo") or "").strip()
    parte = str(item.get("parte") or "").strip().lower()
    eh_armadura = bool(bruto.get("armadura_modular")) or (parte in PARTES_RIGIDAS)
    eh_organico = (
        True if modo == "organico"
        else (False if modo == "hard_surface" else (tipo in TIPOS_ORGANICOS) and not eh_armadura)
    )
    if "angulo_graus" in cfg and cfg["angulo_graus"] is not None:
        angulo_graus = float(cfg["angulo_graus"])
    elif eh_organico:
        angulo_graus = 65.0
    elif item.get("rota") == "import" and bruto.get("origem_nome") == "malha_colorida.glb" and not cfg:
        angulo_graus = 45.0
    else:
        angulo_graus = 38.0
    weighted_normals = (
        bool(cfg["weighted_normals"])
        if ("weighted_normals" in cfg and cfg["weighted_normals"] is not None)
        else (not eh_organico) and (
            tipo in ("prop_equipavel", "prop_estatico", "modulo_cenario")
            or eh_armadura
            or bruto.get("schema") == "forge3d/bruto-extrude@1"
        )
    )
    corrective_smooth = (
        bool(cfg["corrective_smooth"])
        if ("corrective_smooth" in cfg and cfg["corrective_smooth"] is not None)
        else eh_organico
    )
    marcar_sharp = (
        bool(cfg["marcar_sharp"])
        if ("marcar_sharp" in cfg and cfg["marcar_sharp"] is not None)
        else not (eh_organico and not weighted_normals)
    )
    return {
        "modo": "organico" if eh_organico else "hard_surface", "eh_organico": eh_organico,
        "angulo_graus": angulo_graus, "weighted_normals": weighted_normals,
        "corrective_smooth": corrective_smooth, "marcar_sharp": marcar_sharp,
        "soldar_componentes_organicos": bool(cfg.get("soldar_componentes_organicos", False)),
    }


def suavizar_por_angulo(obj, angulo_graus: float = 65.0, marcar_sharp: bool = True) -> dict:
    """Smooth shading real por angulo diedro + custom split normals (sem sharp splits se marcar_sharp=False)."""
    if obj is None or obj.type != "MESH" or obj.data is None:
        return {
            "angulo_graus": float(angulo_graus), "arestas_vivas": 0,
            "custom_normals": False, "marcar_sharp": bool(marcar_sharp),
        }
    me = obj.data
    sem_sharp_obj = bool(
        (hasattr(obj, "get") and obj.get("_forge3d_sem_sharp"))
        or (hasattr(me, "get") and me.get("_forge3d_sem_sharp"))
    )
    aplicar_sharp = bool(marcar_sharp) and not sem_sharp_obj
    _selecionar(obj)
    if getattr(me, "has_custom_normals", False):
        try:
            bpy.ops.mesh.customdata_custom_splitnormals_clear()
        except RuntimeError as exc:
            print(f"[postprocess] aviso ao limpar split normals de {obj.name}: {exc}", file=sys.stderr)
    for poly in me.polygons:
        poly.use_smooth = True
    me.shade_smooth()
    rad = math.radians(float(angulo_graus))
    if aplicar_sharp:
        me.set_sharp_from_angle(angle=rad)
        me.update()
        sharp_attr = me.attributes.get("sharp_edge")
        sharp_indices = {i for i, d in enumerate(sharp_attr.data) if d.value} if sharp_attr is not None else set()
    else:
        for edge in me.edges:
            edge.use_edge_sharp = False
        if "sharp_edge" in me.attributes:
            me.attributes.remove(me.attributes["sharp_edge"])
        me.update()
        sharp_indices = set()

    if len(me.loops) > 0 and len(me.polygons) > 0:
        bm = bmesh.new()
        try:
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.verts.ensure_lookup_table()
            bm.normal_update()
            for e in bm.edges:
                if not aplicar_sharp:
                    e.smooth = True
                elif e.index in sharp_indices or len(e.link_faces) != 2:
                    e.smooth = False
                    sharp_indices.add(e.index)
                else:
                    n0, n1 = e.link_faces[0].normal, e.link_faces[1].normal
                    if n0.length > 1e-8 and n1.length > 1e-8 and math.acos(max(-1.0, min(1.0, n0.dot(n1)))) >= rad:
                        e.smooth = False
                        sharp_indices.add(e.index)
                    else:
                        e.smooth = True

            loop_normals = [Vector((0.0, 0.0, 1.0))] * len(me.loops)
            for v in bm.verts:
                visitados: set = set()
                for lp_ini in v.link_loops:
                    if lp_ini in visitados:
                        continue
                    grupo, fila = [], [lp_ini]
                    visitados.add(lp_ini)
                    while fila:
                        atual = fila.pop()
                        grupo.append(atual)
                        for e_adj in (atual.edge, atual.link_loop_prev.edge):
                            if e_adj.index in sharp_indices or not e_adj.smooth:
                                continue
                            for l_adj in e_adj.link_loops:
                                for cand in (l_adj, l_adj.link_loop_next):
                                    if cand.vert == v and cand not in visitados:
                                        visitados.add(cand)
                                        fila.append(cand)
                    acum = sum((lp.face.normal * max(1e-6, lp.calc_angle()) for lp in grupo), Vector((0.0, 0.0, 0.0)))
                    if acum.length > 1e-8:
                        n_final = acum.normalized()
                    else:
                        n_final = v.normal.normalized() if v.normal.length > 1e-8 else Vector((0.0, 0.0, 1.0))
                    for lp in grupo:
                        loop_normals[lp.index] = n_final
        finally:
            bm.free()
        me.normals_split_custom_set(loop_normals)
        me.update()

    return {
        "angulo_graus": float(angulo_graus), "arestas_vivas": len(sharp_indices),
        "custom_normals": bool(getattr(me, "has_custom_normals", False)),
        "marcar_sharp": aplicar_sharp,
    }


def aplicar_weighted_normal(obj) -> dict:
    """Aplica normais ponderadas por area/angulo em pecas hard-surface."""
    _selecionar(obj)
    mod = obj.modifiers.new(name="WeightedNormal", type="WEIGHTED_NORMAL")
    mod.mode = "FACE_AREA_WITH_ANGLE"
    mod.keep_sharp = True
    bpy.ops.object.modifier_apply(modifier=mod.name)
    obj.data.update()
    return {"weighted_normal": True}


_TIPOS_COM_CABECA_UV = frozenset({
    "personagem_humanoide", "humanoide", "npc", "criatura", "criatura_quadrupede", "criatura_alada", "montaria",
})
