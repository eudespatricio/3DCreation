"""Bake pbr cascas."""

from __future__ import annotations

import math
try:
    import bmesh
    import bpy
    from mathutils import Vector
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment,misc]



def _diag_bmesh_verts(bm) -> float:
    if not bm.verts:
        return 0.0
    xs, ys, zs = [v.co.x for v in bm.verts], [v.co.y for v in bm.verts], [v.co.z for v in bm.verts]
    return math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)


def _deletar_faces_e_orfaos(bm, faces: list) -> None:
    bmesh.ops.delete(bm, geom=faces, context="FACES")
    soltas_e = [e for e in bm.edges if not e.link_faces]
    if soltas_e:
        bmesh.ops.delete(bm, geom=soltas_e, context="EDGES")
    soltos_v = [v for v in bm.verts if not v.link_faces]
    if soltos_v:
        bmesh.ops.delete(bm, geom=soltos_v, context="VERTS")


def filtrar_casca_interna_high(
    high_obj, low_obj, suavizar_fn=None, *, eh_organico: bool = True
) -> dict:
    """Remove casca interna invertida coplanar de dual-contouring preservando paredes finas."""
    vazio = {"aplicado": False, "faces_removidas": 0, "faces_restantes": 0}
    if (
        bmesh is None or high_obj is None or low_obj is None
        or getattr(high_obj, "type", None) != "MESH" or getattr(low_obj, "type", None) != "MESH"
        or getattr(high_obj, "data", None) is None or getattr(low_obj, "data", None) is None
        or not high_obj.data.polygons or not low_obj.data.polygons
    ):
        return vazio

    from mathutils.bvhtree import BVHTree

    bm_low, bm_high = bmesh.new(), bmesh.new()
    try:
        bm_low.from_mesh(low_obj.data)
        bmesh.ops.transform(bm_low, matrix=high_obj.matrix_world.inverted_safe() @ low_obj.matrix_world, verts=list(bm_low.verts))
        bm_low.normal_update()
        diag = _diag_bmesh_verts(bm_low)
        if diag <= 1e-6:
            return {"aplicado": False, "faces_removidas": 0, "faces_restantes": len(high_obj.data.polygons)}
        bvh_low = BVHTree.FromBMesh(bm_low)

        bm_high.from_mesh(high_obj.data)
        bm_high.normal_update()
        bvh_high = BVHTree.FromBMesh(bm_high)
        total = len(bm_high.faces)
        max_dist = (0.005 if eh_organico else 0.002) * diag
        dot_lim = -0.55 if eh_organico else -0.85
        ray_eps = 1e-5 * diag
        neg_faces, pos_count = [], 0
        for f in bm_high.faces:
            centro_f = f.calc_center_median()
            loc, n_low, _idx, dist = bvh_low.find_nearest(centro_f)
            if loc is None:
                continue
            d = f.normal.dot(n_low)
            if d < dot_lim and dist <= max_dist and f.normal.length > 1e-8:
                hit_loc, hit_n, hit_idx, _hit_d = bvh_high.ray_cast(centro_f - f.normal * ray_eps, -f.normal, max_dist)
                if hit_loc is not None and hit_idx != f.index and hit_n.dot(f.normal) < -0.50:
                    neg_faces.append(f)
            elif d > 0.15:
                pos_count += 1

        if total < 200 or len(neg_faces) < 100 or (len(neg_faces) / float(total)) < 0.15 or (pos_count / float(total)) < 0.20:
            return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}

        _deletar_faces_e_orfaos(bm_high, neg_faces)
        weld_dist = max(1e-5, min(1e-4, 1.5e-5 * diag))
        if bm_high.verts:
            bmesh.ops.remove_doubles(bm_high, verts=list(bm_high.verts), dist=weld_dist)
        bm_high.normal_update()
        bm_high.to_mesh(high_obj.data)
        high_obj.data.update()
        n_removidas = len(neg_faces)
    finally:
        bm_high.free()
        bm_low.free()

    if callable(suavizar_fn):
        suavizar_fn(high_obj)
    return {"aplicado": True, "faces_removidas": n_removidas, "faces_restantes": len(high_obj.data.polygons)}


def _componentes_faces_bmesh(bm) -> list[list]:
    """Agrupa faces conectadas por arestas compartilhadas."""
    vistos: set[int] = set()
    comps: list[list] = []
    for f0 in bm.faces:
        if f0.index in vistos:
            continue
        comp, pilha = [f0], [f0]
        vistos.add(f0.index)
        while pilha:
            fc = pilha.pop()
            for e in fc.edges:
                for fn in e.link_faces:
                    if fn.index not in vistos:
                        vistos.add(fn.index)
                        comp.append(fn)
                        pilha.append(fn)
        comps.append(comp)
    return comps


def _diag_comp_bmesh(comp: list) -> float:
    pts = [v.co for f in comp for v in f.verts]
    if not pts:
        return 0.0
    xs, ys, zs = [p.x for p in pts], [p.y for p in pts], [p.z for p in pts]
    return math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)


def _eh_casca_dupla_fina_bm(bm_w, bvh, diag: float) -> bool:
    """Identifica casca dupla fina legitima (ex.: armadura oca) para nao confundir parede interna com espuma."""
    if not bm_w.faces or diag <= 1e-6:
        return False
    step = max(1, len(bm_w.faces) // 360)
    amostras = list(bm_w.faces)[::step]
    eps = max(1e-5, diag * 5e-5)
    eps_ray = 1e-4 * diag
    max_dist = 0.02 * diag
    ref_x, ref_y = Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))
    opp_dists: list[float] = []
    n_valid, n_trapped = 0, 0
    for f in amostras:
        if f.normal.length <= 1e-8:
            continue
        n_valid += 1
        n = f.normal.normalized()
        c = f.calc_center_median()
        loc, norm, _idx, dist = bvh.ray_cast(c - n * eps, -n, max_dist)
        if loc is not None and norm is not None and norm.dot(n) < -0.35:
            opp_dists.append(float(dist) + eps)
        t1 = n.cross(ref_x if abs(n.x) < 0.9 else ref_y).normalized()
        t2 = n.cross(t1).normalized()
        d1, d2 = (t1 + t2).normalized(), (t1 - t2).normalized()
        orig = c + n * eps_ray
        raios = (
            n, (n + t1).normalized(), (n - t1).normalized(), (n + t2).normalized(), (n - t2).normalized(),
            (0.45 * n + d1).normalized(), (0.45 * n - d1).normalized(),
            (0.45 * n + d2).normalized(), (0.45 * n - d2).normalized(),
        )
        if all(bvh.ray_cast(orig, d)[0] is not None for d in raios):
            n_trapped += 1
    # Casca dupla legitima tem a parede externa (~50%) aberta para o exterior; >55% presa indica espuma volumetrica densa.
    if n_valid > 0 and (n_trapped / float(n_valid)) > 0.55:
        return False
    if len(opp_dists) < max(8, int(0.25 * len(amostras))):
        return False
    opp_dists.sort()
    return bool(opp_dists[len(opp_dists) // 2] < 0.008 * diag)


def remover_espuma_interna_malha(
    obj, suavizar_fn=None, *, preservar_casca_fina: bool = True
) -> dict:
    """Remove espuma/casca interna presa por visibilidade de 9 raios hemisfericos em espaco local."""
    if (
        bmesh is None or obj is None or getattr(obj, "type", None) != "MESH"
        or getattr(obj, "data", None) is None or not obj.data.polygons
    ):
        return {"aplicado": False, "faces_removidas": 0, "faces_restantes": 0}

    from mathutils.bvhtree import BVHTree

    bm = bmesh.new()
    bm_w = bmesh.new()
    aplicado, rem, total = False, 0, len(obj.data.polygons)
    try:
        bm.from_mesh(obj.data)
        total = len(bm.faces)
        diag = _diag_bmesh_verts(bm)
        if total < 200 or diag <= 1e-6:
            return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}

        bm_w.from_mesh(obj.data)
        oid_layer = bm_w.faces.layers.int.new("oid")
        for i, f in enumerate(bm_w.faces):
            f[oid_layer] = i
        if bm_w.verts:
            bmesh.ops.remove_doubles(bm_w, verts=list(bm_w.verts), dist=max(1e-5, 1e-5 * diag))
        bm_w.faces.ensure_lookup_table()
        bm_w.edges.ensure_lookup_table()
        bm_w.faces.index_update()
        bm_w.normal_update()
        total_w = len(bm_w.faces)
        if total_w < 200:
            return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}

        open_before = sum(1 for e in bm_w.edges if e.is_boundary)
        n_edges_before = len(bm_w.edges)
        vol_before = bm_w.calc_volume(signed=True)
        comps = _componentes_faces_bmesh(bm_w)
        bvh = BVHTree.FromBMesh(bm_w)
        if preservar_casca_fina and _eh_casca_dupla_fina_bm(bm_w, bvh, diag):
            return {
                "aplicado": False,
                "faces_removidas": 0,
                "faces_restantes": total,
                "motivo": "casca_fina_preservada",
            }
        eps = 1e-4 * diag
        ref_x, ref_y = Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))
        presas = []
        for f in bm_w.faces:
            if f.normal.length <= 1e-8:
                continue
            n = f.normal.normalized()
            t1 = n.cross(ref_x if abs(n.x) < 0.9 else ref_y).normalized()
            t2 = n.cross(t1).normalized()
            d1, d2 = (t1 + t2).normalized(), (t1 - t2).normalized()
            orig = f.calc_center_median() + n * eps
            raios = (
                n, (n + t1).normalized(), (n - t1).normalized(), (n + t2).normalized(), (n - t2).normalized(),
                (0.45 * n + d1).normalized(), (0.45 * n - d1).normalized(),
                (0.45 * n + d2).normalized(), (0.45 * n - d2).normalized(),
            )
            if all(bvh.ray_cast(orig, d)[0] is not None for d in raios):
                presas.append(f)

        frac_bruta = len(presas) / float(total_w)
        # Espuma volumetrica densa soldada a casca externa em malha i23d aberta (55%..90% das faces presas):
        # a solda de costuras UV funde a espuma interna em main_comp e a remocao expooe apenas as costuras de encaixe.
        espuma_densa_soldada = (open_before > 0) and (0.55 <= frac_bruta <= 0.90)
        casca_interna_solida = (not preservar_casca_fina) and (0.35 <= frac_bruta <= 0.90)
        if espuma_densa_soldada or casca_interna_solida:
            rem = len(presas)
            frac = frac_bruta
        elif len(comps) > 1:
            main_comp = max(comps, key=lambda c: (len(c), _diag_comp_bmesh(c)))
            main_indices = {f.index for f in main_comp}
            presas = [f for f in presas if f.index not in main_indices]
            rem = len(presas)
            frac = rem / float(total_w)
            if rem == 0 or (rem < 16 and rem < 0.02 * total_w) or frac > 0.85:
                return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}
        else:
            rem = len(presas)
            frac = frac_bruta
            if rem < 100 or not (0.15 <= frac <= 0.85):
                return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}

        drop_oids = {int(f[oid_layer]) for f in presas}
        _deletar_faces_e_orfaos(bm_w, presas)
        bm_w.normal_update()
        open_after = sum(1 for e in bm_w.edges if e.is_boundary)
        tol_open = max(8, int(0.002 * n_edges_before))
        if (not espuma_densa_soldada and not casca_interna_solida) and (
            open_after > open_before + tol_open
            or (len(comps) == 1 and open_before == 0 and open_after > 0)
            or (len(comps) > 1 and frac < 0.15 and open_after > open_before)
        ):
            return {
                "aplicado": False,
                "faces_removidas": 0,
                "faces_restantes": total,
                "rollback_motivo": "boundary_edges",
            }
        vol_after = bm_w.calc_volume(signed=True)
        if abs(vol_after) < max(abs(vol_before) * 0.70, 1e-6):
            return {
                "aplicado": False,
                "faces_removidas": 0,
                "faces_restantes": total,
                "rollback_motivo": "volume",
            }

        presas_orig = [f for i, f in enumerate(bm.faces) if i in drop_oids]
        rem = len(presas_orig)
        if rem == 0:
            return {"aplicado": False, "faces_removidas": 0, "faces_restantes": total}
        _deletar_faces_e_orfaos(bm, presas_orig)
        bm.normal_update()
        bm.to_mesh(obj.data)
        obj.data.update()
        aplicado = True
    finally:
        bm_w.free()
        bm.free()

    if aplicado and callable(suavizar_fn):
        suavizar_fn(obj)
    return {"aplicado": True, "faces_removidas": rem, "faces_restantes": total - rem, "modo": "espuma_interna_9raios"}


def soldar_high_preservando_uv(high_obj) -> dict:
    """Solda vertices coincidentes em costuras UV de ``high_obj`` preservando UVs, materiais e normais opostas."""
    if (
        bmesh is None
        or high_obj is None
        or getattr(high_obj, "type", None) != "MESH"
        or getattr(high_obj, "data", None) is None
        or not high_obj.data.polygons
    ):
        return {
            "aplicado": False,
            "verts_antes": 0,
            "verts_depois": 0,
            "bordas_abertas_antes": 0,
            "bordas_abertas_depois": 0,
            "pares_normais_opostas_preservados": 0,
        }

    from mathutils.kdtree import KDTree

    bm = bmesh.new()
    try:
        bm.from_mesh(high_obj.data)
        diag = _diag_bmesh_verts(bm)
        faces_antes = len(bm.faces)
        verts_antes = len(bm.verts)
        open_antes = sum(1 for e in bm.edges if e.is_boundary)
        if open_antes == 0 or diag <= 1e-6 or faces_antes < 4 or verts_antes < 3:
            return {
                "aplicado": False,
                "verts_antes": verts_antes,
                "verts_depois": verts_antes,
                "bordas_abertas_antes": open_antes,
                "bordas_abertas_depois": open_antes,
                "pares_normais_opostas_preservados": 0,
            }

        bm.normal_update()
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.verts.index_update()

        weld_dist = max(1e-5, min(1e-4, 1.5e-5 * diag))
        v_norms = [v.normal.copy() for v in bm.verts]
        v_lens = [n.length for n in v_norms]
        kd = KDTree(verts_antes)
        for idx, v in enumerate(bm.verts):
            kd.insert(v.co, idx)
        kd.balance()

        parent = list(range(verts_antes))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        pares_opostos = 0
        for i, v in enumerate(bm.verts):
            if v_lens[i] <= 1e-6:
                continue
            for _co, j, _dist in kd.find_range(v.co, weld_dist):
                if j <= i or v_lens[j] <= 1e-6:
                    continue
                if v_norms[i].dot(v_norms[j]) < 0.25:
                    pares_opostos += 1
                    continue
                ri, rj = _find(i), _find(j)
                if ri == rj:
                    continue
                if v_norms[ri].dot(v_norms[rj]) < 0.25:
                    pares_opostos += 1
                    continue
                root, child = (ri, rj) if ri < rj else (rj, ri)
                parent[child] = root

        targetmap = {
            bm.verts[idx]: bm.verts[_find(idx)]
            for idx in range(verts_antes)
            if _find(idx) != idx
        }
        if targetmap:
            bmesh.ops.weld_verts(bm, targetmap=targetmap)

        if len(bm.verts) >= verts_antes:
            return {
                "aplicado": False,
                "motivo": "sem_reducao",
                "verts_antes": verts_antes,
                "verts_depois": len(bm.verts),
                "bordas_abertas_antes": open_antes,
                "bordas_abertas_depois": sum(1 for e in bm.edges if e.is_boundary),
                "pares_normais_opostas_preservados": pares_opostos,
            }
        if len(bm.faces) < max(4, int(0.95 * faces_antes)):
            return {
                "aplicado": False,
                "motivo": "guard_faces",
                "verts_antes": verts_antes,
                "verts_depois": verts_antes,
                "bordas_abertas_antes": open_antes,
                "bordas_abertas_depois": open_antes,
                "pares_normais_opostas_preservados": pares_opostos,
            }

        bm.normal_update()
        bm.to_mesh(high_obj.data)
        high_obj.data.update()
        return {
            "aplicado": True,
            "verts_antes": verts_antes,
            "verts_depois": len(bm.verts),
            "bordas_abertas_antes": open_antes,
            "bordas_abertas_depois": sum(1 for e in bm.edges if e.is_boundary),
            "pares_normais_opostas_preservados": pares_opostos,
        }
    finally:
        bm.free()
