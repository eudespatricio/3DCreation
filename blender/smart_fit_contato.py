"""Contato BVH 1.5 mm e conformacao anatomica SURFACE_DEFORM + SHRINKWRAP (camada L1)."""

from __future__ import annotations

import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_math import FOLGA_CONTATO_PADRAO_M, calcular_deslocamento_contato
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_math import FOLGA_CONTATO_PADRAO_M, calcular_deslocamento_contato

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


def _bvh_mundo(alvo_obj) -> tuple[Any, Any]:
    bm = bmesh.new()
    bm.from_mesh(alvo_obj.data)
    bmesh.ops.transform(bm, matrix=alvo_obj.matrix_world, verts=bm.verts)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    bvh = BVHTree.FromBMesh(bm)
    return bvh, bm


def _amostrar_vertices_mundo(obj, max_verts: int = 4000) -> list[Any]:
    mw = obj.matrix_world
    verts = obj.data.vertices
    n = len(verts)
    if n == 0:
        return []
    passo = max(1, n // max_verts)
    return [mw @ verts[i].co for i in range(0, n, passo)]


def _mover_objeto_mundo(obj, delta_mundo: Sequence[float]) -> None:
    dv = Vector((float(delta_mundo[0]), float(delta_mundo[1]), float(delta_mundo[2])))
    if obj.parent is not None:
        inv_p = obj.parent.matrix_world.to_3x3().inverted_safe()
        obj.location = obj.location + (inv_p @ dv)
    else:
        obj.location = obj.location + dv
    bpy.context.view_layer.update()


def encaixar_contato_bvh(
    peca_obj,
    alvo_obj,
    direcao: Sequence[float] | None = None,
    folga_m: float = FOLGA_CONTATO_PADRAO_M,
) -> dict[str, Any]:
    """Encaixa ``peca_obj`` contra a superficie de ``alvo_obj`` a exata ``folga_m`` via BVHTree."""
    _exigir_bpy()
    bpy.context.view_layer.update()
    if peca_obj is None or alvo_obj is None or not peca_obj.data.vertices or not alvo_obj.data.vertices:
        return {
            "deslocamento_m": [0.0, 0.0, 0.0],
            "distancia_min_antes_m": 0.0,
            "distancia_min_depois_m": 0.0,
            "folga_m": float(folga_m),
            "penetracao_resolvida": False,
        }

    bvh, bm_alvo = _bvh_mundo(alvo_obj)
    try:
        desl_acum = Vector((0.0, 0.0, 0.0))
        dist_antes_inicial: float | None = None
        penetracao_inicial = False
        dir_vec = Vector((float(direcao[0]), float(direcao[1]), float(direcao[2]))).normalized() if direcao is not None else None

        eps_ray = 1e-4
        for _ in range(4):
            pts = _amostrar_vertices_mundo(peca_obj)
            if not pts:
                break
            if dir_vec is not None:
                hits_t: list[float] = []
                dists_n: list[float] = []
                for p in pts:
                    loc, norm, _idx, _dist = bvh.ray_cast(p - dir_vec * eps_ray, dir_vec)
                    if loc is not None and norm is not None and norm.dot(dir_vec) < -1e-6:
                        hits_t.append(float((loc - p).dot(dir_vec)) - float(folga_m))
                        dists_n.append(float((p - loc).dot(norm)))
                        continue
                    orig = p + dir_vec * eps_ray
                    for _hop in range(4):
                        loc_b, norm_b, _idx_b, _dist_b = bvh.ray_cast(orig, -dir_vec)
                        if loc_b is None or norm_b is None:
                            break
                        if norm_b.dot(dir_vec) < -1e-6:
                            hits_t.append(float((loc_b - p).dot(dir_vec)) - float(folga_m))
                            dists_n.append(float((p - loc_b).dot(norm_b)))
                            break
                        orig = loc_b - dir_vec * eps_ray

                if hits_t:
                    t_step = min(hits_t)
                    if dist_antes_inicial is None:
                        dist_antes_inicial = min(dists_n) if dists_n else min(hits_t) + float(folga_m)
                        penetracao_inicial = any(d < 0.0 for d in dists_n)
                    if abs(t_step) < 1e-5:
                        break
                    delta = dir_vec * t_step
                    _mover_objeto_mundo(peca_obj, delta)
                    desl_acum += delta
                    continue

            amostras_n: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
            pts_filtrados: list[tuple[float, float, float]] = []
            for p in pts:
                loc, norm, _idx, _dist = bvh.find_nearest(p)
                if loc is not None and norm is not None:
                    pts_filtrados.append((p.x, p.y, p.z))
                    amostras_n.append(((loc.x, loc.y, loc.z), (norm.x, norm.y, norm.z)))
            if not pts_filtrados:
                break
            calc = calcular_deslocamento_contato(
                pts_filtrados,
                amostras_n,
                direcao=(dir_vec.x, dir_vec.y, dir_vec.z) if dir_vec is not None else None,
                folga_m=folga_m,
            )
            if dist_antes_inicial is None:
                dist_antes_inicial = float(calc["distancia_antes_m"])
                penetracao_inicial = bool(calc["penetrando"])
            delta = Vector(calc["deslocamento"])
            if delta.length < 1e-5:
                break
            _mover_objeto_mundo(peca_obj, delta)
            desl_acum += delta

        pts_fim = _amostrar_vertices_mundo(peca_obj)
        dists_fim: list[float] = []
        sds_fim: list[float] = []
        for p in pts_fim:
            loc, norm, _idx, dist = bvh.find_nearest(p)
            if loc is not None and norm is not None:
                dists_fim.append(float(dist))
                sds_fim.append(float((p - loc).dot(norm)))
        dist_depois = min(sds_fim) if (sds_fim and min(sds_fim) < 0.0) else (min(dists_fim) if dists_fim else 0.0)
    finally:
        bm_alvo.free()

    return {
        "deslocamento_m": [round(desl_acum.x, 6), round(desl_acum.y, 6), round(desl_acum.z, 6)],
        "distancia_min_antes_m": round(float(dist_antes_inicial or 0.0), 6),
        "distancia_min_depois_m": round(float(dist_depois), 6),
        "folga_m": float(folga_m),
        "penetracao_resolvida": bool(penetracao_inicial and dist_depois >= -1e-4),
    }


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


def _peca_envolve_corpo_xy(peca_obj, corpo_obj) -> bool:
    """Retorna True se ``peca_obj`` envolve o centro XY de ``corpo_obj`` em ao menos 3 direcoes."""
    p_verts = _amostrar_vertices_mundo(peca_obj, max_verts=2000)
    c_verts = _amostrar_vertices_mundo(corpo_obj, max_verts=2000)
    if not p_verts or not c_verts:
        return False
    p_xs = [v.x for v in p_verts]
    p_ys = [v.y for v in p_verts]
    p_zs = [v.z for v in p_verts]
    c_xs = [v.x for v in c_verts]
    c_ys = [v.y for v in c_verts]
    c_cx = 0.5 * (min(c_xs) + max(c_xs))
    c_cy = 0.5 * (min(c_ys) + max(c_ys))
    if not (min(p_xs) < c_cx < max(p_xs) and min(p_ys) < c_cy < max(p_ys)):
        return False
    z_probe = 0.5 * (min(p_zs) + max(p_zs))
    span_xy = max(max(p_xs) - min(p_xs), max(p_ys) - min(p_ys)) + 0.1
    origem = Vector((c_cx, c_cy, z_probe))
    bvh_p, bm_p = _bvh_mundo(peca_obj)
    try:
        hits = 0
        for d in ((1.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, -1.0, 0.0)):
            if bvh_p.ray_cast(origem, Vector(d), span_xy)[0] is not None:
                hits += 1
        return hits >= 3
    finally:
        bm_p.free()


def _aplicar_surface_deform_cage(peca_obj, corpo_obj, folga_m: float) -> tuple[bool, float, str | None]:
    """Cria gaiola adaptativa triangulada sobre ``corpo_obj`` e aplica SURFACE_DEFORM real."""
    bvh_p, bm_p = _bvh_mundo(peca_obj)
    try:
        p_coords = [v.co for v in bm_p.verts]
        if not p_coords:
            return False, 0.0, "peca_sem_vertices"
        p_min = Vector((min(p.x for p in p_coords), min(p.y for p in p_coords), min(p.z for p in p_coords)))
        p_max = Vector((max(p.x for p in p_coords), max(p.y for p in p_coords), max(p.z for p in p_coords)))
        p_diag = max((p_max - p_min).length, 0.05)
        margin = max(0.06, 0.35 * p_diag)
        box_min = p_min - Vector((margin, margin, margin))
        box_max = p_max + Vector((margin, margin, margin))

        bm_cage = bmesh.new()
        try:
            bm_cage.from_mesh(corpo_obj.data)
            bmesh.ops.transform(bm_cage, matrix=corpo_obj.matrix_world, verts=bm_cage.verts)
            bmesh.ops.remove_doubles(bm_cage, verts=list(bm_cage.verts), dist=1e-5)
            bmesh.ops.recalc_face_normals(bm_cage, faces=list(bm_cage.faces))
            target_edge = max(0.015, min(0.035, p_diag * 0.15))
            for _ in range(5):
                if len(bm_cage.verts) >= 6000:
                    break
                long_edges = [
                    e for e in bm_cage.edges
                    if (e.verts[0].co - e.verts[1].co).length > target_edge
                    and any(
                        box_min.x <= v.co.x <= box_max.x
                        and box_min.y <= v.co.y <= box_max.y
                        and box_min.z <= v.co.z <= box_max.z
                        for v in e.verts
                    )
                ]
                if not long_edges:
                    break
                bmesh.ops.subdivide_edges(bm_cage, edges=long_edges, cuts=1, use_grid_fill=True)
            bmesh.ops.triangulate(bm_cage, faces=list(bm_cage.faces))
            bmesh.ops.recalc_face_normals(bm_cage, faces=list(bm_cage.faces))
            bm_cage.normal_update()
            bm_cage.verts.index_update()

            base_cos = [v.co.copy() for v in bm_cage.verts]
            normals = [v.normal.normalized() if v.normal.length > 1e-8 else Vector((0.0, 0.0, 1.0)) for v in bm_cage.verts]
            target_cos = [p + n * float(folga_m) for p, n in zip(base_cos, normals)]
            in_box = [
                box_min.x <= p.x <= box_max.x and box_min.y <= p.y <= box_max.y and box_min.z <= p.z <= box_max.z
                for p in base_cos
            ]
            offsets: list[float] = []
            for p0, n0, inside in zip(base_cos, normals, in_box):
                if not inside:
                    offsets.append(float(folga_m))
                    continue
                loc, _np, _idx, _d = bvh_p.ray_cast(p0 - n0 * 0.02, n0, p_diag * 2.0 + 0.2)
                if loc is not None:
                    offsets.append(float((loc - p0).dot(n0)))
                    continue
                loc_n, _np2, _idx2, d_n = bvh_p.find_nearest(p0, margin * 1.5)
                if loc_n is not None:
                    w = max(0.0, 1.0 - float(d_n) / (margin * 1.5))
                    offsets.append(float(folga_m) + w * (float((loc_n - p0).dot(n0)) - float(folga_m)))
                else:
                    offsets.append(float(folga_m))

            nbrs = [[e.other_vert(v).index for e in v.link_edges] for v in bm_cage.verts]
            for _ in range(3):
                novos = list(offsets)
                for idx, inside in enumerate(in_box):
                    if inside and nbrs[idx]:
                        novos[idx] = 0.5 * offsets[idx] + 0.5 * (sum(offsets[j] for j in nbrs[idx]) / len(nbrs[idx]))
                offsets = novos

            for i, v in enumerate(bm_cage.verts):
                v.co = base_cos[i] + normals[i] * offsets[i]

            me_cage = bpy.data.meshes.new("_SmartFitCageMesh")
            bm_cage.to_mesh(me_cage)
        finally:
            bm_cage.free()
    finally:
        bm_p.free()

    cage = bpy.data.objects.new("_SmartFitCage", me_cage)
    bpy.context.collection.objects.link(cage)
    try:
        bpy.context.view_layer.objects.active = peca_obj
        mod_sd = peca_obj.modifiers.new("SmartFitSurfaceDeform", "SURFACE_DEFORM")
        mod_sd.target = cage
        bpy.ops.object.surfacedeform_bind(modifier=mod_sd.name)
        if not mod_sd.is_bound:
            peca_obj.modifiers.remove(mod_sd)
            return False, 0.0, "surface_deform_nao_vinculado"
        for v, tco in zip(cage.data.vertices, target_cos):
            v.co = tco
        cage.data.update()
        bpy.context.view_layer.update()
        mw_p = peca_obj.matrix_world
        v_pre = [mw_p @ v.co for v in peca_obj.data.vertices]
        bpy.ops.object.modifier_apply(modifier=mod_sd.name)
        max_disp = max(((mw_p @ v.co - p).length for v, p in zip(peca_obj.data.vertices, v_pre)), default=0.0)
        return True, float(max_disp), None
    except (RuntimeError, ValueError, TypeError) as exc:
        print(f"[smart_fit] aviso SURFACE_DEFORM falhou: {exc}", file=sys.stderr)
        if "SmartFitSurfaceDeform" in peca_obj.modifiers:
            peca_obj.modifiers.remove(peca_obj.modifiers["SmartFitSurfaceDeform"])
        return False, 0.0, str(exc)
    finally:
        bpy.data.objects.remove(cage, do_unlink=True)
        if me_cage.users == 0:
            bpy.data.meshes.remove(me_cage)


def conformar_anatomico(
    peca_obj,
    corpo_obj,
    folga_m: float = FOLGA_CONTATO_PADRAO_M,
    usar_surface_deform: bool = True,
) -> dict[str, Any]:
    """Conforma ``peca_obj`` anatomicamente sobre ``corpo_obj`` com folga ``folga_m``."""
    _exigir_bpy()
    if peca_obj is None or corpo_obj is None or not peca_obj.data.vertices or not corpo_obj.data.vertices:
        return {"aplicado": False, "folga_m": float(folga_m), "nao_manifold": 0}

    bpy.context.view_layer.update()
    bvh, bm_corpo = _bvh_mundo(corpo_obj)
    try:
        pts_pre = _amostrar_vertices_mundo(peca_obj, max_verts=2000)
        min_pre = min(
            (bvh.find_nearest(p)[3] for p in pts_pre if bvh.find_nearest(p)[0] is not None),
            default=0.0,
        )
    finally:
        bm_corpo.free()

    if min_pre > float(folga_m) + 0.005 and not _peca_envolve_corpo_xy(peca_obj, corpo_obj):
        encaixar_contato_bvh(peca_obj, corpo_obj, folga_m=folga_m)

    bm_check = bmesh.new()
    try:
        bm_check.from_mesh(peca_obj.data)
        eh_aberta = any(e.is_boundary for e in bm_check.edges)
    finally:
        bm_check.free()

    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = peca_obj
    peca_obj.select_set(True)
    if peca_obj.parent is None:
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    usou_sd, disp_sd, erro_sd = (
        _aplicar_surface_deform_cage(peca_obj, corpo_obj, folga_m)
        if usar_surface_deform
        else (False, 0.0, None)
    )

    if eh_aberta:
        mod_sw = peca_obj.modifiers.new("SmartFitShrinkwrap", "SHRINKWRAP")
        mod_sw.target = corpo_obj
        mod_sw.wrap_method = "TARGET_PROJECT"
        mod_sw.wrap_mode = "OUTSIDE_SURFACE"
        mod_sw.offset = float(folga_m)
        mod_sw.use_negative_direction = True
        mod_sw.use_positive_direction = True
        bpy.ops.object.modifier_apply(modifier=mod_sw.name)
        metodo = "shrinkwrap_plus_surface_deform" if usou_sd else "shrinkwrap_outside"
    else:
        vg_nome = "_smart_fit_inner"
        vg_inner = peca_obj.vertex_groups.get(vg_nome) or peca_obj.vertex_groups.new(name=vg_nome)
        bvh_c, bm_c = _bvh_mundo(corpo_obj)
        try:
            mw_p = peca_obj.matrix_world
            rot_p = mw_p.to_3x3()
            dists_v: list[tuple[int, float, Vector, Vector]] = []
            for v in peca_obj.data.vertices:
                pw = mw_p @ v.co
                nw = (rot_p @ v.normal).normalized()
                loc, norm, _idx, _dist = bvh_c.find_nearest(pw)
                if loc is not None and norm is not None:
                    dists_v.append((v.index, float((pw - loc).dot(norm)), nw, norm))
            if dists_v:
                sd_min = min(x[1] for x in dists_v)
                sd_max = max(x[1] for x in dists_v)
                corte_inner = sd_min + 0.45 * max(sd_max - sd_min, 0.004)
                for vi, sd, nw, norm in dists_v:
                    if sd <= corte_inner or nw.dot(norm) < -0.15:
                        vg_inner.add([vi], 1.0, "REPLACE")
        finally:
            bm_c.free()

        mod_sw = peca_obj.modifiers.new("SmartFitShrinkwrap", "SHRINKWRAP")
        mod_sw.target = corpo_obj
        mod_sw.wrap_method = "TARGET_PROJECT"
        mod_sw.wrap_mode = "OUTSIDE_SURFACE"
        mod_sw.offset = float(folga_m)
        mod_sw.vertex_group = vg_nome
        mod_sw.use_negative_direction = True
        mod_sw.use_positive_direction = True
        bpy.ops.object.modifier_apply(modifier=mod_sw.name)
        vg_rem = peca_obj.vertex_groups.get(vg_nome)
        if vg_rem is not None:
            peca_obj.vertex_groups.remove(vg_rem)
        metodo = "shrinkwrap_inner_group_surface_deform" if usou_sd else "shrinkwrap_inner_group"

        bvh_p, bm_p = _bvh_mundo(corpo_obj)
        try:
            mw_p = peca_obj.matrix_world
            mw_inv = mw_p.inverted_safe()
            alterou = False
            for v in peca_obj.data.vertices:
                pw = mw_p @ v.co
                loc, norm, _idx, _dist = bvh_p.find_nearest(pw)
                if loc is not None and norm is not None:
                    if float((pw - loc).dot(norm)) < float(folga_m):
                        v.co = mw_inv @ (loc + norm * float(folga_m))
                        alterou = True
            if alterou:
                peca_obj.data.update()
        finally:
            bm_p.free()

    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    bvh_f, bm_f = _bvh_mundo(corpo_obj)
    try:
        pts_pos = _amostrar_vertices_mundo(peca_obj, max_verts=2000)
        dist_final = min(
            (bvh_f.find_nearest(p)[3] for p in pts_pos if bvh_f.find_nearest(p)[0] is not None),
            default=0.0,
        )
    finally:
        bm_f.free()

    peca_obj.select_set(False)
    res: dict[str, Any] = {
        "aplicado": True,
        "metodo": metodo,
        "folga_m": float(folga_m),
        "usar_surface_deform": bool(usar_surface_deform),
        "surface_deform_aplicado": bool(usou_sd),
        "surface_deform_deslocamento_max_m": round(float(disp_sd), 6),
        "nao_manifold": int(nao_manifold),
        "distancia_min_m": round(float(dist_final), 6),
    }
    if erro_sd is not None:
        res["surface_deform_erro"] = erro_sd
    return res


def _aplicar_identidade_peca(obj) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    if obj.parent is not None:
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    obj.select_set(False)


def _resolver_caminho_corpo_glb(raw: Any, job: dict[str, Any]) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cand = os.path.expanduser(raw.strip())
    if os.path.isfile(cand):
        return cand
    for base_k in ("bruto_dir", "saida_dir"):
        base_d = job.get(base_k)
        if isinstance(base_d, str) and base_d.strip():
            j = os.path.join(os.path.expanduser(base_d.strip()), cand)
            if os.path.isfile(j):
                return j
    return None


def _detectar_esqueleto_rig(rig_obj) -> str | None:
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return None
    nomes = {b.name for b in rig_obj.data.bones}
    if "WingShoulder.L" in nomes:
        return "winged_mount@1"
    if "FrontUpperLeg.L" in nomes:
        return "quadruped@1"
    if any(b in nomes for b in ("Thumb1.L", "Eye.L", "Cape")):
        return "godot-humanoid-aa@1"
    if "UpperTorso" in nomes:
        return "r15@1"
    if "Neck" in nomes and "Hand.L" in nomes:
        return "godot-humanoid@1"
    return None


def _importar_corpo_glb(caminho_glb: str, escala_saida: float = 1.0) -> tuple[Any, Any, dict[str, Any]]:
    prev = {
        "objs": set(bpy.data.objects), "meshes": set(bpy.data.meshes),
        "arms": set(bpy.data.armatures), "mats": set(bpy.data.materials),
        "imgs": set(bpy.data.images), "cols": set(bpy.data.collections), "acts": set(bpy.data.actions),
    }
    bpy.ops.import_scene.gltf(filepath=caminho_glb)
    for col in list(bpy.data.collections):
        if col not in prev["cols"] and col.name.startswith("glTF_not_exported"):
            for co in list(col.objects):
                if co not in prev["objs"]:
                    bpy.data.objects.remove(co, do_unlink=True)
            bpy.data.collections.remove(col)

    novos_objs = [o for o in bpy.data.objects if o not in prev["objs"]]
    armatures = sorted(
        (o for o in novos_objs if o.type == "ARMATURE" and o.data and len(o.data.bones) > 0),
        key=lambda o: len(o.data.bones), reverse=True,
    )
    corpo_rig = armatures[0] if armatures else None
    if corpo_rig is not None:
        if corpo_rig.animation_data is not None:
            corpo_rig.animation_data_clear()
        if corpo_rig.pose is not None:
            for pb in corpo_rig.pose.bones:
                pb.custom_shape = None
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion, pb.location, pb.scale = (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        bpy.context.view_layer.update()
        _aplicar_identidade_peca(corpo_rig)

    body_meshes = [
        o for o in novos_objs
        if o.type == "MESH" and not o.name.startswith("UCX_") and "_lod" not in o.name.lower()
        and o.data is not None and len(o.data.vertices) > 0
    ]
    for bm_obj in body_meshes:
        for mod in list(bm_obj.modifiers):
            if mod.type == "ARMATURE":
                bm_obj.modifiers.remove(mod)
        _aplicar_identidade_peca(bm_obj)

    corpo_obj = body_meshes[0] if body_meshes else None
    if len(body_meshes) > 1:
        body_meshes.sort(key=lambda o: len(o.data.vertices), reverse=True)
        corpo_obj = body_meshes[0]
        bpy.ops.object.select_all(action="DESELECT")
        for bm_obj in body_meshes:
            bm_obj.select_set(True)
        bpy.context.view_layer.objects.active = corpo_obj
        bpy.ops.object.join()

    if corpo_obj is not None and corpo_obj.data.vertices:
        zs = [v.co.z for v in corpo_obj.data.vertices]
        min_z, max_z = min(zs), max(zs)
        fator = float(escala_saida) if (float(escala_saida) > 1.5 and (max_z - min_z) < 2.5) else 1.0
        shift_z = -min_z * fator
        if abs(fator - 1.0) > 1e-4 or abs(shift_z) > 1e-4:
            dz_vec = Vector((0.0, 0.0, shift_z))
            for v in corpo_obj.data.vertices:
                v.co = (v.co * fator) + dz_vec
            corpo_obj.data.update()
            if corpo_rig is not None:
                bpy.ops.object.select_all(action="DESELECT")
                bpy.context.view_layer.objects.active = corpo_rig
                corpo_rig.select_set(True)
                bpy.ops.object.mode_set(mode="EDIT")
                for eb in corpo_rig.data.edit_bones:
                    eb.head, eb.tail = (eb.head * fator) + dz_vec, (eb.tail * fator) + dz_vec
                bpy.ops.object.mode_set(mode="OBJECT")
                corpo_rig.select_set(False)
    return corpo_obj, corpo_rig, prev


def _limpar_import_corpo(prev: dict[str, Any], obj_peca=None, manter_rig=None) -> None:
    if not prev:
        return
    if manter_rig is not None and getattr(manter_rig, "pose", None) is not None:
        for pb in manter_rig.pose.bones:
            pb.custom_shape = None
    manter_arm = manter_rig.data if manter_rig is not None else None
    manter_mats = set(obj_peca.data.materials) if (obj_peca is not None and obj_peca.data) else set()
    manter_imgs: set[Any] = set()
    for m in manter_mats:
        if m is not None and m.use_nodes and m.node_tree is not None:
            for nd in m.node_tree.nodes:
                if getattr(nd, "image", None) is not None:
                    manter_imgs.add(nd.image)

    for obj in list(bpy.data.objects):
        if obj not in prev["objs"] and obj is not obj_peca and obj is not manter_rig:
            bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        if col not in prev["cols"]:
            bpy.data.collections.remove(col)
    peca_me = obj_peca.data if obj_peca is not None else None
    for me in list(bpy.data.meshes):
        if me not in prev["meshes"] and me is not peca_me and me.users == 0:
            bpy.data.meshes.remove(me)
    for arm in list(bpy.data.armatures):
        if arm not in prev["arms"] and arm is not manter_arm and arm.users == 0:
            bpy.data.armatures.remove(arm)
    for mat in list(bpy.data.materials):
        if mat not in prev["mats"] and mat not in manter_mats and mat.users == 0:
            bpy.data.materials.remove(mat)
    for img in list(bpy.data.images):
        if img not in prev["imgs"] and img not in manter_imgs:
            bpy.data.images.remove(img, do_unlink=True)
    for act in list(bpy.data.actions):
        if act not in prev["acts"]:
            bpy.data.actions.remove(act, do_unlink=True)


def _limites_corpo_e_rig(corpo_obj, rig_obj=None) -> dict[str, Any]:
    mw_c = corpo_obj.matrix_world
    c_verts = [mw_c @ v.co for v in corpo_obj.data.vertices]
    c_xs, c_ys, c_zs = [v.x for v in c_verts], [v.y for v in c_verts], [v.z for v in c_verts]
    c_min_z, c_max_z = min(c_zs), max(c_zs)
    corpo_h = max(c_max_z - c_min_z, 0.2)
    s_corpo = max(corpo_h / 1.75, 0.5)
    cx, cy = 0.5 * (min(c_xs) + max(c_xs)), 0.5 * (min(c_ys) + max(c_ys))
    hip_z, collar_z = c_min_z + 0.50 * corpo_h, c_min_z + 0.78 * corpo_h
    sh_z, sh_y = c_min_z + 0.78 * corpo_h, cy
    sh_x_l, sh_x_r = cx - 0.20 * s_corpo, cx + 0.20 * s_corpo
    clav_x_l, clav_x_r = cx - 0.06 * s_corpo, cx + 0.06 * s_corpo
    elbow_z = c_min_z + 0.60 * corpo_h

    if rig_obj is not None and getattr(rig_obj, "type", None) == "ARMATURE":
        mw_r, bones = rig_obj.matrix_world, rig_obj.data.bones
        hips_b = bones.get("Hips") or bones.get("LowerTorso")
        if hips_b is not None:
            hip_z = float((mw_r @ hips_b.head_local).z)
        cape_b, chest_b = bones.get("Cape"), bones.get("Chest") or bones.get("UpperTorso")
        if cape_b is not None:
            collar_z = float((mw_r @ cape_b.head_local).z)
        elif chest_b is not None:
            collar_z = float((mw_r @ (chest_b.head_local + (chest_b.tail_local - chest_b.head_local) * 0.85)).z)
        sh_l_b = bones.get("Shoulder.L") or bones.get("LeftUpperArm")
        sh_r_b = bones.get("Shoulder.R") or bones.get("RightUpperArm")
        ua_l_b = bones.get("UpperArm.L") or bones.get("LeftUpperArm")
        ua_r_b = bones.get("UpperArm.R") or bones.get("RightUpperArm")
        if sh_l_b is not None:
            ph, pt = mw_r @ sh_l_b.head_local, mw_r @ sh_l_b.tail_local
            clav_x_l, sh_x_l = float(ph.x), float(pt.x if sh_l_b.name.startswith("Shoulder") else ph.x)
            sh_z, sh_y = float(ph.z), float(ph.y)
        if sh_r_b is not None:
            ph, pt = mw_r @ sh_r_b.head_local, mw_r @ sh_r_b.tail_local
            clav_x_r, sh_x_r = float(ph.x), float(pt.x if sh_r_b.name.startswith("Shoulder") else ph.x)
            sh_z, sh_y = 0.5 * (sh_z + float(ph.z)), 0.5 * (sh_y + float(ph.y))
        if ua_l_b is not None and ua_r_b is not None:
            elbow_z = 0.5 * (float((mw_r @ ua_l_b.tail_local).z) + float((mw_r @ ua_r_b.tail_local).z))
            if sh_l_b is None or not sh_l_b.name.startswith("Shoulder"):
                sh_x_l, sh_x_r = float((mw_r @ ua_l_b.head_local).x), float((mw_r @ ua_r_b.head_local).x)
    return {
        "c_verts": c_verts, "c_min_z": c_min_z, "c_max_z": c_max_z, "corpo_h": corpo_h,
        "s_corpo": s_corpo, "cx": cx, "cy": cy, "hip_z": hip_z, "collar_z": collar_z,
        "sh_z": sh_z, "sh_y": sh_y, "sh_x_l": sh_x_l, "sh_x_r": sh_x_r,
        "clav_x_l": clav_x_l, "clav_x_r": clav_x_r, "elbow_z": elbow_z,
    }


def posicionar_e_limpar_capa(
    peca_obj,
    corpo_obj,
    rig_obj=None,
    *,
    folga_m: float = 0.025,
    manter_no_mundo: bool = True,
    pivot_regra: str = "topo",
) -> dict[str, Any]:
    """Alinha capa na nuca/colarinho (-Y_bl) e garante folga dorsal contra tronco/quadril/pernas."""
    _exigir_bpy()
    if peca_obj is None or corpo_obj is None or not peca_obj.data.vertices or not corpo_obj.data.vertices:
        return {"aplicado": False, "motivo": "malha_vazia"}

    _aplicar_identidade_peca(peca_obj)
    info = _limites_corpo_e_rig(corpo_obj, rig_obj=rig_obj)
    c_verts = info["c_verts"]
    s_corpo = info["s_corpo"]
    cx, collar_z, hip_z, sh_z = info["cx"], info["collar_z"], info["hip_z"], info["sh_z"]
    c_min_z, c_max_z = info["c_min_z"], info["c_max_z"]

    p_verts = peca_obj.data.vertices
    xs, zs = [v.co.x for v in p_verts], [v.co.z for v in p_verts]
    p_min_z, p_max_z = min(zs), max(zs)
    p_h, p_cx = max(p_max_z - p_min_z, 1e-4), 0.5 * (min(xs) + max(xs))
    sh_top_zs = sorted(v.z for v in c_verts if 0.12 * s_corpo <= abs(v.x - cx) <= 0.22 * s_corpo and sh_z <= v.z <= c_max_z - 0.14 * s_corpo)
    sh_top_ref = sh_top_zs[int(0.90 * (len(sh_top_zs) - 1))] if sh_top_zs else collar_z + 0.05 * s_corpo
    target_top_z = max(collar_z + 0.03 * s_corpo, min(collar_z + 0.11 * s_corpo, sh_top_ref))

    lat_ys = sorted(v.y for v in c_verts if abs(v.z - target_top_z) <= 0.08 * s_corpo and 0.12 * s_corpo <= abs(v.x - cx) <= 0.22 * s_corpo)
    torso_ys = sorted(v.y for v in c_verts if collar_z - 0.24 * s_corpo <= v.z <= collar_z - 0.12 * s_corpo and abs(v.x - cx) <= 0.14 * s_corpo)
    ctr_ys = [v.y for v in c_verts if abs(v.z - collar_z) <= 0.08 * s_corpo and abs(v.x - cx) <= 0.18 * s_corpo]
    min_y_ctr = min(ctr_ys) if ctr_ys else min(v.y for v in c_verts)
    min_y_lat = lat_ys[max(0, int(0.05 * (len(lat_ys) - 1)))] if lat_ys else min_y_ctr
    min_y_tor = torso_ys[0] if torso_ys else min_y_lat
    # Se cabelo longo central projeta muito para tras (-Y_bl), ancora colarinho nos ombros/dorso
    min_y_collar = max(min_y_lat, min_y_tor - 0.045 * s_corpo) if (lat_ys and min_y_ctr < min_y_lat - 0.025 * s_corpo) else min_y_ctr

    min_floor_z = c_min_z + 0.04 * s_corpo
    if target_top_z - p_h < min_floor_z and p_h > 0.25 * s_corpo:
        scale_z = max(0.55, (target_top_z - min_floor_z) / p_h)
        for v in p_verts:
            v.co.z = p_max_z - (p_max_z - v.co.z) * scale_z
        p_min_z = min(v.co.z for v in p_verts)
        p_h = max(p_max_z - p_min_z, 1e-4)

    upper_strip = sorted(v.co.y for v in p_verts if v.co.z >= p_max_z - min(0.10 * s_corpo, 0.12 * p_h) and abs(v.co.x - p_cx) <= 0.18 * s_corpo)
    if not upper_strip:
        upper_strip = sorted(v.co.y for v in p_verts if v.co.z >= p_max_z - 0.15 * p_h)
    max_y_top = upper_strip[int(0.90 * (len(upper_strip) - 1))]
    folga_eff = max(float(folga_m), 0.005)
    target_inner_y = min_y_collar - min(folga_eff, 0.012)
    delta_pos = Vector((cx - p_cx, target_inner_y - max_y_top, target_top_z - p_max_z))
    for v in p_verts:
        v.co += delta_pos

    # Pre-binagem do corpo por Z para calculo rapido da envolvente dorsal minima
    nz_body = 36
    z_span_b = max(c_max_z - c_min_z, 1e-3)
    buckets: list[list[Vector]] = [[] for _ in range(nz_body)]
    for cv in c_verts:
        bi = max(0, min(nz_body - 1, int(((cv.z - c_min_z) / z_span_b) * (nz_body - 1))))
        buckets[bi].append(cv)

    slice_hz = 0.065 * s_corpo
    hair_cut_z = collar_z - 0.14 * s_corpo
    def _min_y_body_local(vx: float, vz: float) -> float:
        i0 = max(0, int((((vz - slice_hz) - c_min_z) / z_span_b) * (nz_body - 1)))
        i1 = min(nz_body - 1, int((((vz + slice_hz) - c_min_z) / z_span_b) * (nz_body - 1)))
        upper_zone = vz >= hair_cut_z
        lat_cx = 0.24 * s_corpo if vz < hip_z else 0.18 * s_corpo
        ys_hit: list[float] = []
        for bi in range(i0, i1 + 1):
            for cv in buckets[bi]:
                if abs(cv.z - vz) <= slice_hz and (
                    abs(cv.x - vx) <= (0.06 * s_corpo if upper_zone else 0.12 * s_corpo)
                    or (not upper_zone and abs(cv.x - cx) <= lat_cx)
                ):
                    ys_hit.append(cv.y)
        res_y = min(ys_hit) if ys_hit else min_y_collar
        return max(res_y, min_y_collar - 0.012 * s_corpo) if upper_zone else res_y

    dorsal_verts = [
        v for v in p_verts
        if v.co.y <= 0.0 or (v.co.z < sh_z - 0.08 * s_corpo and v.co.y <= 0.02 * s_corpo)
    ]
    violacoes_antes = 0
    if dorsal_verts:
        d_xs = [v.co.x for v in dorsal_verts]
        d_zs = [v.co.z for v in dorsal_verts]
        x0, x1 = min(d_xs), max(d_xs)
        z0, z1 = min(d_zs), max(d_zs)
        dx_span, dz_span = max(x1 - x0, 1e-4), max(z1 - z0, 1e-4)
        nx, nz = 8, 24
        grid = [[0.0 for _ in range(nz)] for _ in range(nx)]
        has_cell = [[False for _ in range(nz)] for _ in range(nx)]
        req_cache: dict[int, tuple[float, float]] = {}
        for v in dorsal_verts:
            min_yb = _min_y_body_local(v.co.x, v.co.z)
            folga_z = min(folga_eff, 0.012) if v.co.z >= hair_cut_z else folga_eff
            req = (min_yb - folga_z) - v.co.y
            req_cache[v.index] = (req, min_yb)
            if req < 0.0:
                violacoes_antes += 1
            ix = max(0, min(nx - 1, int(((v.co.x - x0) / dx_span) * (nx - 1))))
            iz = max(0, min(nz - 1, int(((v.co.z - z0) / dz_span) * (nz - 1))))
            if not has_cell[ix][iz] or req < grid[ix][iz]:
                grid[ix][iz] = min(0.0, req)
                has_cell[ix][iz] = True

        # Propaga para celulas vazias e suaviza mantendo limite inferior de folga
        for _ in range(3):
            novo = [list(row) for row in grid]
            for ix in range(nx):
                for iz in range(nz):
                    viz = [grid[jx][jz] for jx in range(max(0, ix - 1), min(nx, ix + 2)) for jz in range(max(0, iz - 1), min(nz, iz + 2)) if has_cell[jx][jz]]
                    if viz:
                        avg = sum(viz) / len(viz)
                        novo[ix][iz] = min(grid[ix][iz], avg) if has_cell[ix][iz] else avg
            grid = novo

        for v in dorsal_verts:
            fx = max(0.0, min(float(nx - 1), ((v.co.x - x0) / dx_span) * (nx - 1)))
            fz = max(0.0, min(float(nz - 1), ((v.co.z - z0) / dz_span) * (nz - 1)))
            ix0, iz0 = int(fx), int(fz)
            ix1, iz1 = min(nx - 1, ix0 + 1), min(nz - 1, iz0 + 1)
            tx, tz = fx - ix0, fz - iz0
            s00, s10, s01, s11 = grid[ix0][iz0], grid[ix1][iz0], grid[ix0][iz1], grid[ix1][iz1]
            shift = (s00 * (1 - tx) * (1 - tz) + s10 * tx * (1 - tz) + s01 * (1 - tx) * tz + s11 * tx * tz)
            shift = min(shift, req_cache[v.index][0])
            if shift < 0.0:
                v.co.y += shift

    if not manter_no_mundo:
        p_cx_f = 0.5 * (min(v.co.x for v in p_verts) + max(v.co.x for v in p_verts))
        if pivot_regra == "base":
            pz_ref = min(v.co.z for v in p_verts)
        elif pivot_regra == "centro":
            pz_ref = 0.5 * (min(v.co.z for v in p_verts) + max(v.co.z for v in p_verts))
        else:
            pz_ref = max(v.co.z for v in p_verts)
        for v in p_verts:
            v.co.x -= p_cx_f
            v.co.y -= target_inner_y
            v.co.z -= pz_ref

    peca_obj.data.update()
    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    return {
        "aplicado": True,
        "metodo": "capa_dorsal_slice_clearance",
        "folga_m": float(folga_eff),
        "collar_z_m": round(float(collar_z), 5),
        "min_y_collar_m": round(float(min_y_collar), 5),
        "violacoes_corrigidas": int(violacoes_antes),
        "nao_manifold": int(nao_manifold),
    }


def _ilha_indices_bmesh(obj) -> list[list[int]]:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        vistos: set[int] = set()
        ilhas: list[list[int]] = []
        for v0 in bm.verts:
            if v0.index in vistos:
                continue
            vistos.add(v0.index)
            comp, fila = [v0.index], [v0]
            while fila:
                cur = fila.pop()
                for e in cur.link_edges:
                    nb = e.other_vert(cur)
                    if nb.index not in vistos:
                        vistos.add(nb.index)
                        comp.append(nb.index)
                        fila.append(nb)
            ilhas.append(comp)
        return ilhas
    finally:
        bm.free()


def posicionar_ombreiras_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.010, **kwargs: Any) -> dict[str, Any]:
    """Delega posicionamento de ombreiras para ``smart_fit_ombreiras`` mantendo API publica."""
    pfx_pkg = f"{__package__}." if __package__ else ""
    mod_omb = __import__(f"{pfx_pkg}smart_fit_ombreiras", fromlist=["posicionar_ombreiras_anatomico"])
    return mod_omb.posicionar_ombreiras_anatomico(peca_obj, corpo_obj, rig_obj=rig_obj, folga_m=folga_m, **kwargs)
