"""Armor finalizacao."""

from __future__ import annotations

import bmesh


def _limpar_helpers_humano(human_obj) -> None:
    """Remove modificadores MASK e vertices HelperGeometry/JointCubes antes do skinning."""
    for mod in list(human_obj.modifiers):
        if mod.type == "MASK":
            human_obj.modifiers.remove(mod)
    vg = {g.name: g.index for g in human_obj.vertex_groups}
    manter = {vg.get("helper-l-eye"), vg.get("helper-r-eye")} - {None}
    remover = {vg.get("HelperGeometry"), vg.get("JointCubes")} - {None}
    if not remover:
        return
    bm = bmesh.new()
    bm.from_mesh(human_obj.data)
    dl = bm.verts.layers.deform.active
    if dl is not None:
        lixo = [
            v for v in bm.verts
            if (set(v[dl].keys()) & remover) and not (set(v[dl].keys()) & manter)
        ]
        if lixo:
            bmesh.ops.delete(bm, geom=lixo, context="VERTS")
            bm.to_mesh(human_obj.data)
    bm.free()
    human_obj.data.update()


def _tem_normal_map(obj) -> bool:
    for mat in obj.data.materials:
        if mat and mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    inp = node.inputs.get("Normal")
                    if inp is not None and inp.is_linked:
                        return True
    return False


def _medir_geometria(obj) -> tuple[int, int, list[float]]:
    """Calcula contagem de triangulos, vertices e bounding box em metros."""
    tris = sum(len(p.vertices) - 2 for p in obj.data.polygons if len(p.vertices) >= 3)
    verts = len(obj.data.vertices)
    bbox = [max(0.001, round(float(dim), 4)) for dim in obj.dimensions]
    return tris, verts, bbox
