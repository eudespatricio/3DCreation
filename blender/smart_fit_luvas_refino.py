"""Bissecao adaptativa das arestas da casca das luvas."""

from __future__ import annotations

from typing import Any

if __package__:
    from .smart_fit_contato import BVHTree, _bvh_mundo, bmesh
    from .smart_fit_pares import _bvh_tri_mundo, _gravar_bm
else:
    from smart_fit_contato import BVHTree, _bvh_mundo, bmesh
    from smart_fit_pares import _bvh_tri_mundo, _gravar_bm


def _subdividir_arestas_longas_mao(
    peca_obj, corpo_obj, frames_by_side: dict[str, Any], cx: float, sign_l: float,
    folga_alvo: float, limite_triangulos: int | None, *, thr_m: float = 0.016, passes: int = 4, budget_frac: float = 1.0,
) -> int:
    """Subdivide arestas longas na luva (dentro do orcamento) para evitar pontes/espinhos."""
    lim = int(limite_triangulos) if (limite_triangulos and int(limite_triangulos) >= 800) else 6000
    bvh_c, bm_c = _bvh_mundo(corpo_obj) if corpo_obj is not None else (None, None)
    bm = bmesh.new()
    added = 0
    try:
        bm.from_mesh(peca_obj.data)
        n_open = sum(1 for e in bm.edges if e.is_boundary)
        lim_eff = int((lim - 2 * n_open - 40) * budget_frac)
        for _ in range(passes):
            if 2 * len(bm.faces) >= lim_eff:
                break
            cands = sorted(((e.calc_length(), e) for e in bm.edges if not e.is_boundary and e.calc_length() > thr_m), key=lambda x: x[0], reverse=True)
            if not cands:
                break
            cut_len = max(thr_m, 0.55 * cands[0][0])
            long_e = [e for edge_len, e in cands if edge_len >= cut_len][:max(0, (lim_eff - 2 * len(bm.faces)) // 5)]
            if not long_e:
                break
            # Bissecar cada triangulo pela mediana evita recriar a diagonal
            # original ao triangular n-gons com vertices colineares.
            new_vs = []
            for e in long_e:
                opostos = [(f, next(v for v in f.verts if v not in e.verts)) for f in e.link_faces]
                _, meio = bmesh.utils.edge_split(e, e.verts[0], 0.5)
                for f, oposto in opostos:
                    bmesh.utils.face_split(f, meio, oposto)
                new_vs.append(meio)
            for v in new_vs:
                if bvh_c is not None:
                    loc, nrm, _, _ = bvh_c.find_nearest(v.co)
                    if loc is not None and nrm is not None and (sd := float((v.co - loc).dot(nrm))) < folga_alvo + 0.0006:
                        v.co = v.co + nrm * (folga_alvo + 0.0006 - sd)
                added += 1
        if added:
            _gravar_bm(peca_obj, bm)
        else:
            bm.free()
    finally:
        if bm_c is not None:
            bm_c.free()
    return added


def _ajustar_folga_luvas(peca, corpo, folga):
    """Corrige picos e folgas residuais nas quinas sem atravessar o corpo."""
    bvh, base = _bvh_tri_mundo(corpo, soldar=True)
    bm = bmesh.new()
    movidos = 0
    try:
        bm.from_mesh(peca.data)
        for v in bm.verts:
            p, normal, _, dist = bvh.find_nearest(v.co)
            if p is None or dist <= 1e-8:
                continue
            sd = (v.co - p).dot(normal)
            if sd >= folga and dist <= 4 * folga:
                continue
            inicio = v.co.copy()
            radial = (inicio - p).normalized()
            alvos = []
            if sd >= folga:
                alvo = p + radial * (4 * folga)
                alvos.extend(inicio.lerp(alvo, f) for f in (0.85, 0.60, 0.35, 0.15))
            else:
                # Nas quinas a face mais proxima muda durante o deslocamento.
                # Considerar as normais vizinhas e a bissetriz.
                eixos = [normal, radial, radial.orthogonal().normalized()]
                eixos.append(radial.cross(eixos[-1]))
                for raio in (0.0004, 0.0009, 0.0015, 0.0025, 0.004):
                    for eixo in eixos:
                        alvos.extend((inicio + raio * eixo, inicio - raio * eixo))
            for alvo in alvos:
                loc, n, _, _ = bvh.find_nearest(alvo)
                if loc is None or (alvo - loc).dot(n) < folga:
                    continue
                v.co = alvo
                pts = [u.co.copy() for f in v.link_faces for u in f.verts]
                tris = [(i, i + 1, i + 2) for i in range(0, len(pts), 3)]
                if BVHTree.FromPolygons(pts, tris, all_triangles=True).overlap(bvh):
                    v.co = inicio
                    continue
                movidos += 1
                break
        bm.to_mesh(peca.data)
        peca.data.update()
        return movidos
    finally:
        bm.free()
        base.free()
