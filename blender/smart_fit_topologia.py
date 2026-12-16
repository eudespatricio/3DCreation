"""Smart fit topologia."""

from __future__ import annotations

try:
    import bmesh
    import bpy
    from mathutils import Euler, Matrix, Vector
    from mathutils.bvhtree import BVHTree

    HAS_BPY = True
except (ImportError, ModuleNotFoundError):
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Euler = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]
    BVHTree = None  # type: ignore[assignment]
    HAS_BPY = False



def _exigir_bpy() -> None:
    if not HAS_BPY or BVHTree is None:
        raise RuntimeError("funcao requer Blender (bpy/bmesh/mathutils.bvhtree)")


def _nao_manifold_bmesh(obj) -> int:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return sum(1 for e in bm.edges if len(e.link_faces) != 2)
    finally:
        bm.free()


def _limpar_topologia_smart_fit(obj) -> int:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=list(bm.edges))
        slivers = [f for f in bm.faces if f.calc_area() < 1e-10]
        if slivers:
            bmesh.ops.delete(bm, geom=slivers, context="FACES")
        soltas_e = [e for e in bm.edges if not e.link_faces]
        if soltas_e:
            bmesh.ops.delete(bm, geom=soltas_e, context="EDGES")
        soltos_v = [v for v in bm.verts if not v.link_faces]
        if soltos_v:
            bmesh.ops.delete(bm, geom=soltos_v, context="VERTS")
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        if __package__:
            from .postprocess_repair import _garantir_orientacao_externa_bm
        else:
            from postprocess_repair import _garantir_orientacao_externa_bm  # type: ignore[import-not-found]
        _garantir_orientacao_externa_bm(bm)
        nao_manifold = sum(1 for e in bm.edges if len(e.link_faces) != 2)
        bm.to_mesh(obj.data)
        obj.data.update()
        return nao_manifold
    finally:
        bm.free()
