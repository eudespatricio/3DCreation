"""Armor primitivas."""

from __future__ import annotations

import math
import sys
import bmesh
import bpy
from mathutils import Matrix, Vector

if __package__:
    from .armor_uv import (
        _garantir_uv,
    )
else:
    from armor_uv import (
        _garantir_uv,
    )


def _adicionar_caixa_chanfrada(
    bm: bmesh.types.BMesh,
    centro: tuple[float, float, float],
    tamanho: tuple[float, float, float],
    subdiv: int = 1,
) -> list[bmesh.types.BMVert]:
    """Cria bloco fechado subdividido no BMesh para modelagem procedural manifold."""
    antes = set(bm.verts)
    ret = bmesh.ops.create_cube(bm, size=1.0)
    verts = ret["verts"]
    sx, sy, sz = tamanho
    cx, cy, cz = centro
    for v in verts:
        v.co.x = v.co.x * sx + cx
        v.co.y = v.co.y * sy + cy
        v.co.z = v.co.z * sz + cz
    if subdiv > 0:
        arestas = [
            e
            for e in bm.edges
            if e.verts[0] in verts and e.verts[1] in verts
        ]
        bmesh.ops.subdivide_edges(bm, edges=arestas, cuts=subdiv, use_grid_fill=True)
    return [v for v in bm.verts if v.is_valid and v not in antes]


def _atribuir_mat_novas_faces(bm: bmesh.types.BMesh, faces_antes: set, mat_idx: int) -> None:
    """Atribui ``mat_idx`` as faces criadas desde ``faces_antes``."""
    for f in bm.faces:
        if f not in faces_antes:
            f.material_index = mat_idx


def _adicionar_loft_fechado_bm(
    bm: bmesh.types.BMesh,
    aneis: list[list[tuple[float, float, float]]],
    mat_idx: int = 0,
    ponto_base: tuple[float, float, float] | None = None,
    ponto_topo: tuple[float, float, float] | None = None,
) -> list[bmesh.types.BMVert]:
    """Constroi casca fechada manifold conectando aneis sucessivos e tampando extremos."""
    bm_aneis = [[bm.verts.new(p) for p in anel] for anel in aneis]
    n_seg = len(bm_aneis[0])
    novas_faces = []
    for r in range(len(bm_aneis) - 1):
        a0 = bm_aneis[r]
        a1 = bm_aneis[r + 1]
        for i in range(n_seg):
            j = (i + 1) % n_seg
            novas_faces.append(bm.faces.new((a0[i], a0[j], a1[j], a1[i])))

    if ponto_base is not None:
        vb = bm.verts.new(ponto_base)
        a0 = bm_aneis[0]
        for i in range(n_seg):
            j = (i + 1) % n_seg
            novas_faces.append(bm.faces.new((vb, a0[j], a0[i])))
    else:
        novas_faces.append(bm.faces.new(tuple(reversed(bm_aneis[0]))))

    if ponto_topo is not None:
        vt = bm.verts.new(ponto_topo)
        a_top = bm_aneis[-1]
        for i in range(n_seg):
            j = (i + 1) % n_seg
            novas_faces.append(bm.faces.new((vt, a_top[i], a_top[j])))
    else:
        novas_faces.append(bm.faces.new(tuple(bm_aneis[-1])))

    for f in novas_faces:
        f.material_index = mat_idx
    return [v for anel in bm_aneis for v in anel]


def _adicionar_toro_bm(
    bm: bmesh.types.BMesh,
    major_r: float,
    minor_r: float,
    segs_major: int = 32,
    segs_minor: int = 10,
    *,
    rx: float = 1.0,
    ry: float = 1.0,
    mat_idx: int = 0,
    transform: Matrix | None = None,
) -> None:
    """Adiciona toro fechado 2-manifold sem arestas abertas ou vertices duplicados."""
    aneis = []
    for m in range(segs_major):
        phi = (2.0 * math.pi * m) / float(segs_major)
        cphi = math.cos(phi)
        sphi = math.sin(phi)
        n_vec = Vector((cphi * ry, sphi * rx, 0.0))
        if n_vec.length > 1e-8:
            n_vec.normalize()
        else:
            n_vec = Vector((cphi, sphi, 0.0))
        centro_anel = Vector((major_r * rx * cphi, major_r * ry * sphi, 0.0))
        anel_verts = []
        for k in range(segs_minor):
            theta = (2.0 * math.pi * k) / float(segs_minor)
            pt = centro_anel + n_vec * (minor_r * math.cos(theta)) + Vector((0.0, 0.0, minor_r * math.sin(theta)))
            if transform is not None:
                pt = transform @ pt
            anel_verts.append(bm.verts.new((pt.x, pt.y, pt.z)))
        aneis.append(anel_verts)

    for m in range(segs_major):
        a0 = aneis[m]
        a1 = aneis[(m + 1) % segs_major]
        for k in range(segs_minor):
            k2 = (k + 1) % segs_minor
            f = bm.faces.new((a0[k], a1[k], a1[k2], a0[k2]))
            f.material_index = mat_idx


def _adicionar_tubo_curva_bm(
    bm: bmesh.types.BMesh,
    pontos: list[tuple[float, float, float]],
    r_larg: float,
    r_esp: float,
    segs: int = 6,
    mat_idx: int = 0,
) -> None:
    """Varre secao oval fechada por transporte paralelo ao longo de uma polilinha 3D."""
    pts = [Vector(p) for p in pontos]
    if len(pts) < 2:
        return
    tangentes: list[Vector] = []
    for i, p in enumerate(pts):
        if i == 0:
            t = pts[1] - p
        elif i == len(pts) - 1:
            t = p - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        tangentes.append(t.normalized() if t.length > 1e-8 else Vector((0.0, 0.0, 1.0)))

    u_ref = Vector((1.0, 0.0, 0.0))
    if abs(u_ref.dot(tangentes[0])) > 0.9:
        u_ref = Vector((0.0, 1.0, 0.0))
    u = (u_ref - tangentes[0] * u_ref.dot(tangentes[0])).normalized()

    aneis: list[list[tuple[float, float, float]]] = []
    for i, (p, t) in enumerate(zip(pts, tangentes)):
        if i > 0:
            u_proj = u - t * u.dot(t)
            if u_proj.length > 1e-6:
                u = u_proj.normalized()
        v = t.cross(u).normalized()
        anel: list[tuple[float, float, float]] = []
        for k in range(segs):
            ang = (2.0 * math.pi * k) / float(segs)
            pos = p + u * (r_larg * math.cos(ang)) + v * (r_esp * math.sin(ang))
            anel.append((pos.x, pos.y, pos.z))
        aneis.append(anel)

    _adicionar_loft_fechado_bm(bm, aneis, mat_idx=mat_idx)


def _adicionar_gema_octaedrica_bm(
    bm: bmesh.types.BMesh,
    centro: tuple[float, float, float],
    raios: tuple[float, float, float],
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    mat_idx: int = 0,
) -> None:
    """Adiciona gema/medalhao octogonal chanfrado fechado para incrustacoes e fechos."""
    rx, ry, rz = raios
    rot = Matrix.Rotation(rot_euler[2], 4, "Z") @ Matrix.Rotation(rot_euler[1], 4, "Y") @ Matrix.Rotation(rot_euler[0], 4, "X")
    c_vec = Vector(centro)
    aneis: list[list[tuple[float, float, float]]] = []
    for z_f, r_f in ((-1.0, 0.48), (-0.42, 1.0), (0.42, 1.0), (1.0, 0.48)):
        anel: list[tuple[float, float, float]] = []
        for k in range(8):
            ang = (2.0 * math.pi * k) / 8.0 + (math.pi / 8.0)
            local = Vector((rx * r_f * math.cos(ang), ry * r_f * math.sin(ang), rz * z_f))
            mundo = c_vec + (rot @ local)
            anel.append((mundo.x, mundo.y, mundo.z))
        aneis.append(anel)
    _adicionar_loft_fechado_bm(bm, aneis, mat_idx=mat_idx)


def _aplicar_suavizacao_modular(obj, angulo_graus: float = 48.0) -> None:
    """Aplica smooth shading com arestas vivas por angulo diedro."""
    me = obj.data
    if me is None or not me.polygons:
        return
    for poly in me.polygons:
        poly.use_smooth = True
    try:
        me.shade_smooth()
        me.set_sharp_from_angle(angle=math.radians(float(angulo_graus)))
        me.update()
    except (RuntimeError, AttributeError, TypeError, ValueError) as exc:
        print(
            f"[modular_armor] aviso suavizacao modular em {getattr(obj, 'name', '?')}: {exc}",
            file=sys.stderr,
        )


def _bmesh_criar_objeto_multimat(
    nome: str,
    bm: bmesh.types.BMesh,
    materiais: list,
    angulo_suave: float = 48.0,
) -> "bpy.types.Object":
    """Finaliza BMesh multi-zona como objeto fechado triangulado com UVs e normais."""
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me)
    bm.free()

    for mat in materiais:
        me.materials.append(mat)
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    _garantir_uv(obj)
    _aplicar_suavizacao_modular(obj, angulo_graus=angulo_suave)
    obj["forge3d_angulo_suave"] = float(angulo_suave)
    return obj
