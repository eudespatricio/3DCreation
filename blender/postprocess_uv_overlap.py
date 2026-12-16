"""Postprocess uv overlap."""

from __future__ import annotations

import math


_UV_GRID = 64


def _area_tri_2d(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> float:
    return 0.5 * abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))


def _clip_tri_2d(
    sujeito: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    recorte: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> float:
    """Area de intersecao 2D de dois triangulos via Sutherland-Hodgman."""
    def _ccw(t):
        a, b, c = t
        return (a, c, b) if ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 0.0 else t

    poly = list(_ccw(sujeito))
    clip = _ccw(recorte)
    for k in range(3):
        if not poly:
            return 0.0
        p, q = clip[k], clip[(k + 1) % 3]
        ex, ey = q[0] - p[0], q[1] - p[1]
        saida = []
        s_pt = poly[-1]
        for e_pt in poly:
            in_e = ex * (e_pt[1] - p[1]) - ey * (e_pt[0] - p[0]) >= -1e-11
            in_s = ex * (s_pt[1] - p[1]) - ey * (s_pt[0] - p[0]) >= -1e-11
            if in_e != in_s:
                dx, dy = e_pt[0] - s_pt[0], e_pt[1] - s_pt[1]
                denom = ex * dy - ey * dx
                if abs(denom) > 1e-15:
                    t = (ex * (p[1] - s_pt[1]) - ey * (p[0] - s_pt[0])) / denom
                    saida.append((s_pt[0] + t * dx, s_pt[1] + t * dy))
                else:
                    saida.append(s_pt)
            if in_e:
                saida.append(e_pt)
            s_pt = e_pt
        poly = saida
    n = len(poly)
    if n < 3:
        return 0.0
    return 0.5 * abs(sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n)))


def _tris_uv_sobrepostas(obj, face_indices: set[int] | None = None) -> bool:
    """Detecta auto-sobreposicao de UV0 em OBJECT mode (total ou restrita a ``face_indices``)."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return False
    me = obj.data
    if not me.uv_layers or not me.uv_layers.active or not me.polygons:
        return False
    me.calc_loop_triangles()
    uvl = me.uv_layers.active.data
    tris = []
    area_total = 0.0
    for lt in me.loop_triangles:
        if face_indices is not None and lt.polygon_index not in face_indices:
            continue
        a = (float(uvl[lt.loops[0]].uv[0]), float(uvl[lt.loops[0]].uv[1]))
        b = (float(uvl[lt.loops[1]].uv[0]), float(uvl[lt.loops[1]].uv[1]))
        c = (float(uvl[lt.loops[2]].uv[0]), float(uvl[lt.loops[2]].uv[1]))
        ar = _area_tri_2d(a, b, c)
        if ar > 1e-10:
            area_total += ar
            tris.append((a, b, c, ar, min(a[0], b[0], c[0]), min(a[1], b[1], c[1]), max(a[0], b[0], c[0]), max(a[1], b[1], c[1])))
    n = len(tris)
    if n < 2:
        return False
    if face_indices is None:
        limiar_ov = 0.0 if n <= 64 else max(8e-5, 0.0008 * area_total)
    else:
        limiar_ov = 0.0 if n <= 64 else max(1e-6, 0.0002 * area_total)
    area_ov = 0.0
    grade: dict[tuple[int, int], list[int]] = {}
    vistos: set[tuple[int, int]] = set()
    for idx, t in enumerate(tris):
        gx0 = max(0, min(_UV_GRID - 1, int(math.floor(t[4] * _UV_GRID))))
        gx1 = max(0, min(_UV_GRID - 1, int(math.floor(t[6] * _UV_GRID))))
        gy0 = max(0, min(_UV_GRID - 1, int(math.floor(t[5] * _UV_GRID))))
        gy1 = max(0, min(_UV_GRID - 1, int(math.floor(t[7] * _UV_GRID))))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                cel = grade.setdefault((gx, gy), [])
                for outro in cel:
                    par = (outro, idx)
                    if par in vistos:
                        continue
                    vistos.add(par)
                    o = tris[outro]
                    if max(o[4], t[4]) + 1e-6 >= min(o[6], t[6]) or max(o[5], t[5]) + 1e-6 >= min(o[7], t[7]):
                        continue
                    inter = _clip_tri_2d(o[:3], t[:3])
                    if inter > 1e-8 and inter > 1e-4 * min(o[3], t[3]):
                        area_ov += inter
                        if area_ov > limiar_ov:
                            return True
                cel.append(idx)
    return False


def tem_uv_sobreposta(obj) -> bool:
    """Detecta auto-sobreposicao de UV0 em OBJECT mode (espelha G3 com folga anti-quantizacao)."""
    return _tris_uv_sobrepostas(obj, None)


def _subset_tem_uv_sobreposta(obj, face_indices: set[int]) -> bool:
    """Detecta sobreposicao interna dentro de um subconjunto de faces recem-desdobradas."""
    return _tris_uv_sobrepostas(obj, set(face_indices))
