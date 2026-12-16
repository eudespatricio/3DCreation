"""Armor uv."""

from __future__ import annotations

import math
import bmesh
import bpy


_UV_GRID_ARMOR = 64


def _area_tri_2d_uv(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> float:
    return 0.5 * abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))


def _area_tri_3d_vec(a, b, c) -> float:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def _orientar_ccw_2d(
    tri: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    a, b, c = tri
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (a, c, b) if cross < 0.0 else tri


def _clip_tri_2d_area(
    sujeito: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    recorte: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> float:
    """Area de intersecao de dois triangulos 2D via Sutherland-Hodgman."""
    poly: list[tuple[float, float]] = list(_orientar_ccw_2d(sujeito))
    c_tri = _orientar_ccw_2d(recorte)
    for k in range(3):
        if not poly:
            return 0.0
        p = c_tri[k]
        q = c_tri[(k + 1) % 3]
        ex, ey = q[0] - p[0], q[1] - p[1]
        saida: list[tuple[float, float]] = []
        s_pt = poly[-1]
        for e_pt in poly:
            e_in = (ex * (e_pt[1] - p[1]) - ey * (e_pt[0] - p[0])) >= -1e-11
            s_in = (ex * (s_pt[1] - p[1]) - ey * (s_pt[0] - p[0])) >= -1e-11
            if e_in:
                if not s_in:
                    dx, dy = e_pt[0] - s_pt[0], e_pt[1] - s_pt[1]
                    denom = ex * dy - ey * dx
                    if abs(denom) <= 1e-15:
                        saida.append(s_pt)
                    else:
                        t = (ex * (p[1] - s_pt[1]) - ey * (p[0] - s_pt[0])) / denom
                        saida.append((s_pt[0] + t * dx, s_pt[1] + t * dy))
                saida.append(e_pt)
            elif s_in:
                dx, dy = e_pt[0] - s_pt[0], e_pt[1] - s_pt[1]
                denom = ex * dy - ey * dx
                if abs(denom) <= 1e-15:
                    saida.append(s_pt)
                else:
                    t = (ex * (p[1] - s_pt[1]) - ey * (p[0] - s_pt[0])) / denom
                    saida.append((s_pt[0] + t * dx, s_pt[1] + t * dy))
            s_pt = e_pt
        poly = saida

    if len(poly) < 3:
        return 0.0
    area2 = 0.0
    n_p = len(poly)
    for i in range(n_p):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n_p]
        area2 += x1 * y2 - x2 * y1
    return 0.5 * abs(area2)


def _grupo_uv_sobreposto(
    tris_uv: list[
        tuple[
            tuple[float, float],
            tuple[float, float],
            tuple[float, float],
            float,
            float,
            float,
            float,
            float,
        ]
    ],
) -> bool:
    n = len(tris_uv)
    if n < 2:
        return False

    def _sobrepoe(i: int, j: int) -> bool:
        a0, a1, a2, area_a, u0a, v0a, u1a, v1a = tris_uv[i]
        b0, b1, b2, area_b, u0b, v0b, u1b, v1b = tris_uv[j]
        if max(u0a, u0b) + 1e-6 >= min(u1a, u1b) or max(v0a, v0b) + 1e-6 >= min(v1a, v1b):
            return False
        inter = _clip_tri_2d_area((a0, a1, a2), (b0, b1, b2))
        return inter > 1e-8 and inter > 1e-4 * min(area_a, area_b)

    if n <= 32:
        for i in range(n):
            for j in range(i + 1, n):
                if _sobrepoe(i, j):
                    return True
        return False

    grade: dict[tuple[int, int], list[int]] = {}
    vistos: set[tuple[int, int]] = set()
    for idx, item in enumerate(tris_uv):
        _, _, _, _, u0, v0, u1, v1 = item
        gx0 = max(0, min(_UV_GRID_ARMOR - 1, int(math.floor(u0 * _UV_GRID_ARMOR))))
        gx1 = max(0, min(_UV_GRID_ARMOR - 1, int(math.floor(u1 * _UV_GRID_ARMOR))))
        gy0 = max(0, min(_UV_GRID_ARMOR - 1, int(math.floor(v0 * _UV_GRID_ARMOR))))
        gy1 = max(0, min(_UV_GRID_ARMOR - 1, int(math.floor(v1 * _UV_GRID_ARMOR))))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                cel = grade.setdefault((gx, gy), [])
                for outro in cel:
                    par = (outro, idx)
                    if par in vistos:
                        continue
                    vistos.add(par)
                    if _sobrepoe(outro, idx):
                        return True
                cel.append(idx)
    return False


def _uv_saudavel(obj) -> bool:
    """Verifica se a malha possui TEXCOORD_0 valido sem colapso, sobreposicao ou densidade extrema."""
    me = getattr(obj, "data", None)
    uv_layers = getattr(me, "uv_layers", None) if me is not None else None
    if not uv_layers:
        return False
    if not hasattr(bmesh, "new"):
        return True
    polygons = getattr(me, "polygons", None)
    if polygons is not None and len(polygons) == 0:
        return True
    uv_obj = getattr(uv_layers, "active", None) or uv_layers[0]
    if uv_obj is None:
        return False

    bm = bmesh.new()
    bm.from_mesh(me)
    uv_lay = bm.loops.layers.uv.get(uv_obj.name) or bm.loops.layers.uv.active
    if uv_lay is None:
        bm.free()
        return False
    if len(bm.faces) == 0:
        bm.free()
        return True

    grupos: dict[int, list] = {}
    ratios: dict[int, list[float]] = {}
    ok = True
    for f in bm.faces:
        loops = list(f.loops)
        if len(loops) < 3:
            continue
        for lp in loops:
            u_val = float(lp[uv_lay].uv[0])
            v_val = float(lp[uv_lay].uv[1])
            if (
                not math.isfinite(u_val)
                or not math.isfinite(v_val)
                or u_val < -1e-4
                or u_val > 1.0 + 1e-4
                or v_val < -1e-4
                or v_val > 1.0 + 1e-4
            ):
                ok = False
                break
        if not ok:
            break
        mat_i = int(f.material_index)
        g_list = grupos.setdefault(mat_i, [])
        r_list = ratios.setdefault(mat_i, [])
        lp0 = loops[0]
        for k in range(1, len(loops) - 1):
            lp1 = loops[k]
            lp2 = loops[k + 1]
            area_3d = _area_tri_3d_vec(lp0.vert.co, lp1.vert.co, lp2.vert.co)
            a = (float(lp0[uv_lay].uv[0]), float(lp0[uv_lay].uv[1]))
            b = (float(lp1[uv_lay].uv[0]), float(lp1[uv_lay].uv[1]))
            c = (float(lp2[uv_lay].uv[0]), float(lp2[uv_lay].uv[1]))
            area_uv = _area_tri_2d_uv(a, b, c)
            if area_3d > 1e-10 and area_uv <= 1e-10:
                ok = False
                break
            if area_uv > 1e-10:
                g_list.append(
                    (
                        a,
                        b,
                        c,
                        area_uv,
                        min(a[0], b[0], c[0]),
                        min(a[1], b[1], c[1]),
                        max(a[0], b[0], c[0]),
                        max(a[1], b[1], c[1]),
                    )
                )
                if area_3d > 1e-6:
                    r_list.append(area_uv / area_3d)
        if not ok:
            break

    bm.free()
    if not ok:
        return False

    for rs in ratios.values():
        if len(rs) >= 2:
            r_min = min(rs)
            r_max = max(rs)
            if r_min > 0.0 and (r_max / r_min) > 1000.0:
                return False

    for tris_g in grupos.values():
        if _grupo_uv_sobreposto(tris_g):
            return False

    return True


def _empacotar_shelves_uv(
    itens: list[tuple[int, float, float, float]],
    rho: float,
    uv_min: float,
    uv_max: float,
    gap: float,
    s_min: float,
    s_max: float,
) -> list[tuple[float, float, float]] | None:
    """Empacota caixas UV proporcionais a sqrt(area_3d) por shelf-packing decrescente."""
    caixas: list[tuple[float, int]] = []
    for idx, a_ref, k_poly, s_floor in itens:
        s_alvo = math.sqrt(max(0.0, rho * a_ref / max(k_poly, 1e-6))) if rho > 0.0 else s_floor
        s_i = max(s_floor, s_min, min(s_max, s_alvo))
        caixas.append((s_i, idx))
    caixas.sort(key=lambda item: item[0], reverse=True)

    posicoes: list[tuple[float, float, float] | None] = [None] * len(itens)
    x = uv_min
    y = uv_min
    shelf_h = 0.0
    for s_i, idx in caixas:
        if (uv_min + s_i) > uv_max:
            return None
        if x > uv_min and (x + s_i) > uv_max:
            y += shelf_h + gap
            x = uv_min
            shelf_h = 0.0
        if (y + s_i) > uv_max:
            return None
        posicoes[idx] = (x, y, s_i)
        if s_i > shelf_h:
            shelf_h = s_i
        x += s_i + gap
    return [p for p in posicoes if p is not None]


def _fallback_uv_disjunto_bmesh(obj) -> None:
    """Fallback deterministico puro-bmesh: atribui UVs disjuntos proporcionais a area 3D."""
    me = getattr(obj, "data", None)
    if me is None or not hasattr(bmesh, "new"):
        return
    uv_layers = getattr(me, "uv_layers", None)
    if uv_layers is None:
        return
    while len(uv_layers) > 1:
        uv_layers.remove(uv_layers[-1])
    if not uv_layers:
        uv_layers.new(name="UVMap")
    uv_obj = uv_layers[0]
    uv_layers.active = uv_obj
    uv_obj.active_render = True

    bm = bmesh.new()
    bm.from_mesh(me)
    if len(bm.faces) == 0:
        bm.free()
        return
    uv_lay = bm.loops.layers.uv.get(uv_obj.name) or bm.loops.layers.uv.active
    if uv_lay is None:
        uv_lay = bm.loops.layers.uv.new(uv_obj.name)

    faces_validas = []
    itens: list[tuple[int, float, float, float]] = []
    soma_area = 0.0
    for f in bm.faces:
        loops = list(f.loops)
        m = len(loops)
        if m < 3:
            continue
        if m == 3:
            area_3d = _area_tri_3d_vec(loops[0].vert.co, loops[1].vert.co, loops[2].vert.co)
            k_poly = 0.5
        else:
            area_3d = sum(
                _area_tri_3d_vec(loops[0].vert.co, loops[k].vert.co, loops[k + 1].vert.co)
                for k in range(1, m - 1)
            )
            ang = 2.0 * math.pi / m
            k_poly = 0.2304 * math.sin(ang) * (1.0 - math.cos(ang))
        a_ref = max(area_3d / max(1, m - 2), 1e-10)
        s_floor = max(8.0e-5, math.sqrt(2.5e-9 / max(k_poly, 1e-6)))
        itens.append((len(faces_validas), a_ref, k_poly, s_floor))
        faces_validas.append(loops)
        soma_area += a_ref

    if not faces_validas:
        bm.free()
        return

    uv_min = 0.02
    uv_max = 0.98
    gap = 2.0e-5
    s_min = 8.0e-5
    s_max = 0.90

    rho_hi = min(1.0e6, 0.5 / max(soma_area, 1e-12))
    posicoes = _empacotar_shelves_uv(itens, rho_hi, uv_min, uv_max, gap, s_min, s_max)
    if posicoes is None:
        rho_lo = rho_hi
        for _ in range(28):
            rho_lo *= 0.5
            posicoes = _empacotar_shelves_uv(itens, rho_lo, uv_min, uv_max, gap, s_min, s_max)
            if posicoes is not None:
                break
        if posicoes is None:
            posicoes = _empacotar_shelves_uv(itens, 0.0, uv_min, uv_max, gap, s_min, s_max)
        else:
            lo = rho_lo
            hi = rho_hi
            melhor = posicoes
            for _ in range(14):
                mid = math.sqrt(lo * hi)
                cand = _empacotar_shelves_uv(itens, mid, uv_min, uv_max, gap, s_min, s_max)
                if cand is not None:
                    melhor = cand
                    lo = mid
                else:
                    hi = mid
            posicoes = melhor

    if posicoes is None:
        cols = max(1, int(math.ceil(math.sqrt(len(faces_validas)))))
        step = (uv_max - uv_min) / cols
        cell = max(1e-6, step - gap)
        posicoes = [
            (uv_min + (idx % cols) * step, uv_min + (idx // cols) * step, cell)
            for idx in range(len(faces_validas))
        ]

    for idx, loops in enumerate(faces_validas):
        u0, v0, s_i = posicoes[idx]
        m = len(loops)
        if m == 3:
            coords = ((u0, v0), (u0 + s_i, v0), (u0, v0 + s_i))
        else:
            cx = u0 + 0.5 * s_i
            cy = v0 + 0.5 * s_i
            rad = 0.48 * s_i
            coords = tuple(
                (
                    cx + rad * math.cos(2.0 * math.pi * k / m),
                    cy + rad * math.sin(2.0 * math.pi * k / m),
                )
                for k in range(m)
            )
        for lp, uv_xy in zip(loops, coords):
            lp[uv_lay].uv = uv_xy

    bm.to_mesh(me)
    bm.free()
    me.update()


def _garantir_uv(obj, *, forcar: bool = False) -> None:
    """Garante camada UV ativa e saudavel na malha (re-unwrap se invalida ou ausente)."""
    if not forcar and _uv_saudavel(obj):
        return
    uv_layers = obj.data.uv_layers
    while len(uv_layers) > 1:
        uv_layers.remove(uv_layers[-1])
    if not uv_layers:
        uv_layers.new(name="UVMap")
    uv_act = uv_layers[0]
    uv_layers.active = uv_act
    uv_act.active_render = True

    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(
        angle_limit=math.radians(20.0),
        island_margin=0.02,
        area_weight=0.5,
        correct_aspect=True,
        scale_to_bounds=False,
    )
    bpy.ops.object.mode_set(mode="OBJECT")

    if not _uv_saudavel(obj):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(
            angle_limit=math.radians(15.0),
            island_margin=0.03,
            area_weight=0.5,
            correct_aspect=True,
            scale_to_bounds=False,
        )
        bpy.ops.object.mode_set(mode="OBJECT")

    if not _uv_saudavel(obj):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(
            angle_limit=math.radians(5.0),
            island_margin=0.04,
            area_weight=0.5,
            correct_aspect=True,
            scale_to_bounds=False,
        )
        bpy.ops.object.mode_set(mode="OBJECT")

    if not _uv_saudavel(obj):
        _fallback_uv_disjunto_bmesh(obj)
