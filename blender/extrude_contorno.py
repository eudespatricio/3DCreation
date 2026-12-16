"""Extrude contorno."""

from __future__ import annotations

import math


def _dist_ponto_segmento(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    vx = bx - ax
    vy = by - ay
    denom = vx * vx + vy * vy
    if denom <= 1e-18:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * vx + (py - ay) * vy) / denom
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    dx = px - (ax + t * vx)
    dy = py - (ay + t * vy)
    return math.hypot(dx, dy)


def _rdp_aberto(pts: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(pts) <= 2:
        return list(pts)
    ax, ay = pts[0]
    bx, by = pts[-1]
    max_d = -1.0
    idx_max = 0
    for i in range(1, len(pts) - 1):
        d = _dist_ponto_segmento(pts[i][0], pts[i][1], ax, ay, bx, by)
        if d > max_d:
            max_d = d
            idx_max = i
    if max_d > eps:
        esq = _rdp_aberto(pts[: idx_max + 1], eps)
        dir_ = _rdp_aberto(pts[idx_max:], eps)
        return esq[:-1] + dir_
    return [pts[0], pts[-1]]


def _rdp_fechado(pts: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(pts) <= 4:
        return list(pts)
    p0 = pts[0]
    idx_far = max(range(1, len(pts)), key=lambda i: (pts[i][0] - p0[0]) ** 2 + (pts[i][1] - p0[1]) ** 2)
    c1 = _rdp_aberto(pts[: idx_far + 1], eps)
    c2 = _rdp_aberto(pts[idx_far:] + [pts[0]], eps)
    return c1[:-1] + c2[:-1]


def _seg_cruzam(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    if max(a[0], b[0]) < min(c[0], d[0]) - 1e-9 or max(c[0], d[0]) < min(a[0], b[0]) - 1e-9:
        return False
    if max(a[1], b[1]) < min(c[1], d[1]) - 1e-9 or max(c[1], d[1]) < min(a[1], b[1]) - 1e-9:
        return False
    o1 = orient(a, b, c)
    o2 = orient(a, b, d)
    o3 = orient(c, d, a)
    o4 = orient(c, d, b)
    if (o1 > 1e-9 and o2 < -1e-9 or o1 < -1e-9 and o2 > 1e-9) and (
        o3 > 1e-9 and o4 < -1e-9 or o3 < -1e-9 and o4 > 1e-9
    ):
        return True
    return False


def _tem_auto_intersecao(poly: list[tuple[float, float]]) -> bool:
    n = len(poly)
    if n < 4:
        return True
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = poly[j], poly[(j + 1) % n]
            if _seg_cruzam(a, b, c, d):
                return True
    return False


def _area_assinada(poly: list[tuple[float, float]]) -> float:
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _limpar_colineares_e_duplicados(
    poly: list[tuple[float, float]], min_dist: float = 1e-3, min_pts: int = 8
) -> list[tuple[float, float]]:
    if len(poly) <= min_pts:
        return list(poly)
    pts = [poly[0]]
    for p in poly[1:]:
        if math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) >= min_dist or len(pts) < min_pts:
            pts.append(p)
    while len(pts) > min_pts and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < min_dist:
        pts.pop()
    return pts


def _garantir_min_pontos(poly: list[tuple[float, float]], min_pts: int = 8) -> list[tuple[float, float]]:
    pts = list(poly)
    while len(pts) < min_pts:
        n = len(pts)
        idx_max = max(
            range(n),
            key=lambda i: (pts[(i + 1) % n][0] - pts[i][0]) ** 2 + (pts[(i + 1) % n][1] - pts[i][1]) ** 2,
        )
        a = pts[idx_max]
        b = pts[(idx_max + 1) % n]
        meio = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
        pts.insert(idx_max + 1, meio)
    return pts


def _poligono_caixa_fallback() -> list[tuple[float, float]]:
    return [
        (-0.14, 0.0),
        (0.14, 0.0),
        (0.14, 0.33),
        (0.14, 0.67),
        (0.14, 1.0),
        (-0.14, 1.0),
        (-0.14, 0.67),
        (-0.14, 0.33),
    ]


def _simplificar_e_escalar(
    contorno: list[tuple[int, int]], gw: int, gh: int, pad: int = 2
) -> tuple[list[tuple[float, float]], tuple[float, float, float, float]]:
    """Simplifica contorno com RDP para ``[8, 48]`` vertices e normaliza Z em ``[0, 1]``."""
    if len(contorno) < 4:
        return _poligono_caixa_fallback(), (0.0, 1.0, 0.0, 1.0)

    pts_f = [(float(x), float(y)) for x, y in contorno]
    xs = [p[0] for p in pts_f]
    ys = [p[1] for p in pts_f]
    min_ex, max_ex = min(xs), max(xs)
    min_ey, max_ey = min(ys), max(ys)
    dx_g = max_ex - min_ex
    dy_g = max_ey - min_ey
    if dx_g < 1.0 or dy_g < 1.0:
        return _poligono_caixa_fallback(), (0.0, 1.0, 0.0, 1.0)

    eps = max(0.35, max(dx_g, dy_g) * 0.009)
    escolhido: list[tuple[float, float]] | None = None
    for _ in range(18):
        cand = _rdp_fechado(pts_f, eps)
        cand = _limpar_colineares_e_duplicados(cand, min_dist=0.25, min_pts=8)
        if len(cand) > 64:
            eps *= 1.35
            continue
        if len(cand) < 8:
            eps *= 0.6
            if eps < 0.05:
                cand = _garantir_min_pontos(cand, 8)
            else:
                continue
        if _tem_auto_intersecao(cand) or abs(_area_assinada(cand)) < 1.0:
            eps *= 0.55
            if eps < 0.05:
                break
            continue
        escolhido = cand
        break

    if escolhido is None:
        # Tenta contorno reduzido uniforme ou fallback seguro
        cand = _rdp_fechado(pts_f, max(0.25, max(dx_g, dy_g) * 0.015))
        cand = _garantir_min_pontos(_limpar_colineares_e_duplicados(cand, min_dist=0.25, min_pts=8), 8)
        if len(cand) > 96:
            passo = max(1, len(cand) // 64)
            cand = cand[::passo]
        if _tem_auto_intersecao(cand) or abs(_area_assinada(cand)) < 1.0:
            return _poligono_caixa_fallback(), (0.0, 1.0, 0.0, 1.0)
        escolhido = cand

    if _area_assinada(escolhido) < 0.0:
        escolhido.reverse()

    xs_e = [p[0] for p in escolhido]
    ys_e = [p[1] for p in escolhido]
    min_x_e, max_x_e = min(xs_e), max(xs_e)
    min_y_e, max_y_e = min(ys_e), max(ys_e)
    cx_e = 0.5 * (min_x_e + max_x_e)
    span_z = max(max_y_e - min_y_e, 1e-6)

    poly_3d = [(-((px - cx_e) / span_z), (py - min_y_e) / span_z) for px, py in escolhido]
    # Recalcula no espaco 3D e garante CCW + altura exata 1.0
    if _area_assinada(poly_3d) < 0.0:
        poly_3d.reverse()

    u_min = max(0.0, min(1.0, (min_x_e - pad) / float(gw)))
    u_max = max(0.0, min(1.0, (max_x_e - pad) / float(gw)))
    v_min = max(0.0, min(1.0, (min_y_e - pad) / float(gh)))
    v_max = max(0.0, min(1.0, (max_y_e - pad) / float(gh)))
    if u_max <= u_min + 1e-4 or v_max <= v_min + 1e-4:
        uv_bbox = (0.0, 1.0, 0.0, 1.0)
    else:
        uv_bbox = (u_min, u_max, v_min, v_max)
    return poly_3d, uv_bbox


def _largura_na_altura(poly: list[tuple[float, float]], z_alvo: float) -> float:
    """Largura horizontal (max_x - min_x) do poligono 2D na cota z_alvo."""
    xs: list[float] = []
    n = len(poly)
    for i in range(n):
        ax, az = poly[i]
        bx, bz = poly[(i + 1) % n]
        if (az <= z_alvo < bz) or (bz <= z_alvo < az):
            t = (z_alvo - az) / (bz - az)
            xs.append(ax + t * (bx - ax))
    if len(xs) < 2:
        return 0.0
    return max(xs) - min(xs)


def _normalizar_poly_3d(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Centraliza X em 0 e normaliza Z para [0, 1] mantendo CCW."""
    xs = [p[0] for p in pts]
    zs = [p[1] for p in pts]
    cx = 0.5 * (min(xs) + max(xs))
    z0 = min(zs)
    span_z = max(max(zs) - z0, 1e-6)
    out = [((px - cx) / span_z, (pz - z0) / span_z) for px, pz in pts]
    if _area_assinada(out) < 0.0:
        out.reverse()
    return out


def _simplificar_buracos(
    buracos_raw: list[list[tuple[int, int]]],
    contorno_ext: list[tuple[int, int]],
) -> list[list[tuple[float, float]]]:
    """Simplifica e mapeia buracos no mesmo sistema normalizado do contorno externo."""
    if not buracos_raw or len(contorno_ext) < 4:
        return []
    xs_e = [float(x) for x, _y in contorno_ext]
    ys_e = [float(y) for _x, y in contorno_ext]
    cx_e = 0.5 * (min(xs_e) + max(xs_e))
    min_y_e = min(ys_e)
    span_z = max(max(ys_e) - min_y_e, 1e-6)
    out: list[list[tuple[float, float]]] = []
    for raw in buracos_raw:
        pts_f = [(float(x), float(y)) for x, y in raw]
        cand = _rdp_fechado(pts_f, max(0.35, span_z * 0.008))
        cand = _limpar_colineares_e_duplicados(cand, min_dist=0.25, min_pts=4)
        if len(cand) < 4:
            continue
        poly_b = [(-((px - cx_e) / span_z), (py - min_y_e) / span_z) for px, py in cand]
        if abs(_area_assinada(poly_b)) < 1e-4:
            continue
        if _area_assinada(poly_b) > 0.0:
            poly_b.reverse()  # buracos CW para tessellate_polygon
        out.append(poly_b)
    return out


def _transformar_lista_com_ref(
    pts: list[tuple[float, float]],
    cx: float,
    z0: float,
    span_z: float,
    inverter: bool = False,
) -> list[tuple[float, float]]:
    out = [((px - cx) / span_z, (pz - z0) / span_z) for px, pz in pts]
    if inverter:
        out.reverse()
    return out


def _orientar_arma_para_empunhadura(
    poly: list[tuple[float, float]],
    modo: str,
    pivot: str,
    holes: list[list[tuple[float, float]]] | None = None,
) -> tuple[list[tuple[float, float]], int, list[list[tuple[float, float]]]]:
    """Garante arma em pe com ponta para cima (+Z) quando pivot=='empunhadura'."""
    holes_out = [list(h) for h in (holes or [])]
    if modo != "arma" or len(poly) < 3:
        return poly, 0, holes_out

    pts = list(poly)
    rotacao = 0
    xs = [p[0] for p in pts]
    zs = [p[1] for p in pts]
    dx = max(xs) - min(xs)
    dz = max(zs) - min(zs)
    if dx > 1.5 * max(dz, 1e-6):
        pts_rot = [(-pz, px) for px, pz in pts]
        xs_r = [p[0] for p in pts_rot]
        zs_r = [p[1] for p in pts_rot]
        cx_r = 0.5 * (min(xs_r) + max(xs_r))
        z0_r = min(zs_r)
        span_r = max(max(zs_r) - z0_r, 1e-6)
        pts = _normalizar_poly_3d(pts_rot)
        holes_out = [
            _transformar_lista_com_ref([(-hz, hx) for hx, hz in h], cx_r, z0_r, span_r)
            for h in holes_out
        ]
        rotacao = 90

    if pivot == "empunhadura":
        w_03 = _largura_na_altura(pts, 0.03)
        w_10 = _largura_na_altura(pts, 0.10)
        w_20 = _largura_na_altura(pts, 0.20)
        melhor_z = 0.5
        melhor_w = -1.0
        for step in range(3, 48):
            z_q = step * 0.02
            wq = _largura_na_altura(pts, z_q)
            if wq > melhor_w:
                melhor_w = wq
                melhor_z = z_q
        ponta_embaixo = (
            w_20 > 1e-4
            and w_03 < 0.50 * w_20
            and w_10 <= 0.95 * w_20
            and melhor_z > 0.50
        )
        if ponta_embaixo:
            pts_rot = [(-px, 1.0 - pz) for px, pz in pts]
            xs_r = [p[0] for p in pts_rot]
            zs_r = [p[1] for p in pts_rot]
            cx_r = 0.5 * (min(xs_r) + max(xs_r))
            z0_r = min(zs_r)
            span_r = max(max(zs_r) - z0_r, 1e-6)
            pts = _normalizar_poly_3d(pts_rot)
            holes_out = [
                _transformar_lista_com_ref([(-hx, 1.0 - hz) for hx, hz in h], cx_r, z0_r, span_r)
                for h in holes_out
            ]
            rotacao = (rotacao + 180) % 360

    return pts, rotacao, holes_out
