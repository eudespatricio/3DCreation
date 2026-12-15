"""Diagnostico geometrico adicional para G1: z-fighting coplanar e classificacao de ilhas."""

from __future__ import annotations

import logging
import math
import struct
from collections.abc import Sequence
from typing import Any

from .errors import ForgeError
from .qc_glb import malha

__all__ = [
    "LIMIAR_ILHAS_FLUTUANTES_ABS_MAX",
    "LIMIAR_ILHAS_FLUTUANTES_FRAC",
    "LIMIAR_ILHAS_FLUTUANTES_MIN",
    "LIMIAR_PAREDES_FINAS_FRAC",
    "LIMIAR_PAREDES_FINAS_MIN_FACES",
    "LIMIAR_PAREDE_FINA_M",
    "LIMIAR_ZF_MESMO_SENTIDO_FRAC",
    "LIMIAR_ZF_MESMO_SENTIDO_MIN_PARES",
    "auditar_malha_extra",
    "classificar_ilhas",
    "detectar_paredes_finas",
    "detectar_z_fighting",
]

logger = logging.getLogger(__name__)
LIMIAR_ZF_MESMO_SENTIDO_MIN_PARES = 5
LIMIAR_ZF_MESMO_SENTIDO_FRAC = 0.005
LIMIAR_ILHAS_FLUTUANTES_MIN = 4
LIMIAR_ILHAS_FLUTUANTES_FRAC = 0.15
LIMIAR_ILHAS_FLUTUANTES_ABS_MAX = 10
LIMIAR_PAREDE_FINA_M = 0.002
LIMIAR_PAREDES_FINAS_FRAC = 0.20
LIMIAR_PAREDES_FINAS_MIN_FACES = 8
_Pt3 = tuple[float, float, float]
_Pt2 = tuple[float, float]


def _soldar(posicoes: Sequence[Sequence[float]]) -> tuple[list[int], list[_Pt3]]:
    mapa: dict[_Pt3, int] = {}
    solda: list[int] = []
    pos_s: list[_Pt3] = []
    for p in posicoes:
        pf = (float(p[0]), float(p[1]), float(p[2]))
        ch = (round(pf[0], 5), round(pf[1], 5), round(pf[2], 5))
        if (idx := mapa.get(ch)) is None:
            idx = len(pos_s)
            mapa[ch] = idx
            pos_s.append(pf)
        solda.append(idx)
    return solda, pos_s


def _intersecao_tri2d(t1: tuple[_Pt2, _Pt2, _Pt2], t2: tuple[_Pt2, _Pt2, _Pt2]) -> tuple[float, _Pt2]:
    sinal2 = (t2[1][0] - t2[0][0]) * (t2[2][1] - t2[0][1]) - (t2[1][1] - t2[0][1]) * (t2[2][0] - t2[0][0])
    clip = (t2[0], t2[2], t2[1]) if sinal2 < 0.0 else t2
    poly: list[_Pt2] = list(t1)
    for k in range(3):
        if not poly:
            return 0.0, (0.0, 0.0)
        a, b = clip[k], clip[(k + 1) % 3]
        ex, ey = b[0] - a[0], b[1] - a[1]
        saida: list[_Pt2] = []
        s_pt, s_val = poly[-1], ex * (poly[-1][1] - a[1]) - ey * (poly[-1][0] - a[0])
        for e_pt in poly:
            e_val = ex * (e_pt[1] - a[1]) - ey * (e_pt[0] - a[0])
            if (e_val >= -1e-12) != (s_val >= -1e-12):
                t = s_val / (s_val - e_val) if abs(s_val - e_val) > 1e-18 else 0.0
                saida.append((s_pt[0] + t * (e_pt[0] - s_pt[0]), s_pt[1] + t * (e_pt[1] - s_pt[1])))
            if e_val >= -1e-12:
                saida.append(e_pt)
            s_pt, s_val = e_pt, e_val
        poly = saida
    if len(poly) < 3:
        return 0.0, (0.0, 0.0)
    np = len(poly)
    area2 = sum(poly[k][0] * poly[(k + 1) % np][1] - poly[(k + 1) % np][0] * poly[k][1] for k in range(np))
    return 0.5 * abs(area2), (sum(p[0] for p in poly) / np, sum(p[1] for p in poly) / np)


def detectar_z_fighting(
    posicoes: Sequence[Sequence[float]], triangulos: Sequence[Sequence[int]],
    *, eps: float = 0.001, cos_paralelo: float = 0.995, max_tris: int = 30000,
) -> dict[str, Any]:
    """Detecta pares de triangulos quase-coplanares sobrepostos sem vertices soldados comuns."""
    vazio = {"avaliado": True, "pares": 0, "pares_mesmo_sentido": 0, "pares_costas": 0, "exemplos": []}
    if len(triangulos) > max_tris:
        return {**vazio, "avaliado": False, "motivo": "acima_max_tris"}
    if len(triangulos) < 2 or not posicoes:
        return vazio

    solda, pos_s = _soldar(posicoes)
    dados: list[tuple[int, frozenset[int], _Pt3, _Pt3, _Pt3, _Pt3, float, float, _Pt3, _Pt3]] = []
    soma_diag = 0.0
    for idx_t, tri in enumerate(triangulos):
        wa, wb, wc = solda[int(tri[0])], solda[int(tri[1])], solda[int(tri[2])]
        if wa == wb or wb == wc or wc == wa:
            continue
        pa, pb, pc = pos_s[wa], pos_s[wb], pos_s[wc]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if (norma := math.sqrt(nx * nx + ny * ny + nz * nz)) < 2e-12:
            continue
        un = (nx / norma, ny / norma, nz / norma)
        mn = (min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2]))
        mx = (max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2]))
        soma_diag += max(mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2])
        dados.append((idx_t, frozenset((wa, wb, wc)), pa, pb, pc, un, un[0] * pa[0] + un[1] * pa[1] + un[2] * pa[2], 0.5 * norma, mn, mx))
    if len(dados) < 2:
        return vazio

    inv_c = 1.0 / max(eps * 4.0, soma_diag / len(dados), 0.02)
    grade: dict[tuple[int, int, int], list[int]] = {}
    for k, it in enumerate(dados):
        mn, mx = it[8], it[9]
        x0, x1 = math.floor((mn[0] - eps) * inv_c), math.floor((mx[0] + eps) * inv_c)
        y0, y1 = math.floor((mn[1] - eps) * inv_c), math.floor((mx[1] + eps) * inv_c)
        z0, z1 = math.floor((mn[2] - eps) * inv_c), math.floor((mx[2] + eps) * inv_c)
        if (x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > 64:
            x1, y1, z1 = min(x1, x0 + 3), min(y1, y0 + 3), min(z1, z0 + 3)
        for gx in range(x0, x1 + 1):
            for gy in range(y0, y1 + 1):
                for gz in range(z0, z1 + 1):
                    grade.setdefault((gx, gy, gz), []).append(k)

    vistos: set[tuple[int, int]] = set()
    mesmo = costas = 0
    exemplos: list[dict[str, Any]] = []
    eixos_2d = ((1, 2), (0, 2), (0, 1))
    for lista in grade.values():
        for a_i in range(len(lista)):
            i, ti = lista[a_i], dados[lista[a_i]]
            for b_i in range(a_i + 1, len(lista)):
                j = lista[b_i]
                par = (i, j) if i < j else (j, i)
                if par in vistos:
                    continue
                vistos.add(par)
                tj = dados[j]
                if ti[1] & tj[1] or any(ti[8][d] > tj[9][d] + eps or tj[8][d] > ti[9][d] + eps for d in (0, 1, 2)):
                    continue
                ni, nj = ti[5], tj[5]
                if abs(dot_n := ni[0] * nj[0] + ni[1] * nj[1] + ni[2] * nj[2]) < cos_paralelo:
                    continue
                dom = max((0, 1, 2), key=lambda d: abs(ni[d]))
                eu, ev = eixos_2d[dom]
                area_ov, (cu, cv) = _intersecao_tri2d(
                    ((ti[2][eu], ti[2][ev]), (ti[3][eu], ti[3][ev]), (ti[4][eu], ti[4][ev])),
                    ((tj[2][eu], tj[2][ev]), (tj[3][eu], tj[3][ev]), (tj[4][eu], tj[4][ev])),
                )
                if area_ov <= max(1e-9, 1e-4 * min(ti[7], tj[7]) * abs(ni[dom])):
                    continue
                pt_ov = [0.0, 0.0, 0.0]
                pt_ov[eu], pt_ov[ev], pt_ov[dom] = cu, cv, (ti[6] - ni[eu] * cu - ni[ev] * cv) / ni[dom]
                if (dist := abs(nj[0] * pt_ov[0] + nj[1] * pt_ov[1] + nj[2] * pt_ov[2] - tj[6])) > eps:
                    continue
                mesmo += int(dot_n > 0.0)
                costas += int(dot_n <= 0.0)
                if len(exemplos) < 16:
                    exemplos.append({"tris": [ti[0], tj[0]], "tipo": "mesmo_sentido" if dot_n > 0.0 else "costas", "distancia": round(dist, 6)})
    return {"avaliado": True, "pares": mesmo + costas, "pares_mesmo_sentido": mesmo, "pares_costas": costas, "exemplos": exemplos}


def _dist2_ponto_tri(p: _Pt3, a: _Pt3, b: _Pt3, c: _Pt3) -> float:
    abx, aby, abz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    acx, acy, acz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    apx, apy, apz = p[0] - a[0], p[1] - a[1], p[2] - a[2]
    d1, d2 = abx * apx + aby * apy + abz * apz, acx * apx + acy * apy + acz * apz
    if d1 <= 0.0 and d2 <= 0.0:
        return apx * apx + apy * apy + apz * apz
    bpx, bpy, bpz = p[0] - b[0], p[1] - b[1], p[2] - b[2]
    d3, d4 = abx * bpx + aby * bpy + abz * bpz, acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0.0 and d4 <= d3:
        return bpx * bpx + bpy * bpy + bpz * bpz
    if (vc := d1 * d4 - d3 * d2) <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / (d1 - d3)
        return (a[0] + v * abx - p[0]) ** 2 + (a[1] + v * aby - p[1]) ** 2 + (a[2] + v * abz - p[2]) ** 2
    cpx, cpy, cpz = p[0] - c[0], p[1] - c[1], p[2] - c[2]
    d5, d6 = abx * cpx + aby * cpy + abz * cpz, acx * cpx + acy * cpy + acz * cpz
    if d6 >= 0.0 and d5 <= d6:
        return cpx * cpx + cpy * cpy + cpz * cpz
    if (vb := d5 * d2 - d1 * d6) <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / (d2 - d6)
        return (a[0] + w * acx - p[0]) ** 2 + (a[1] + w * acy - p[1]) ** 2 + (a[2] + w * acz - p[2]) ** 2
    if (va := d3 * d6 - d5 * d4) <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return (b[0] + w * (c[0] - b[0]) - p[0]) ** 2 + (b[1] + w * (c[1] - b[1]) - p[1]) ** 2 + (b[2] + w * (c[2] - b[2]) - p[2]) ** 2
    denom = 1.0 / (va + vb + vc)
    v, w = vb * denom, vc * denom
    return (a[0] + abx * v + acx * w - p[0]) ** 2 + (a[1] + aby * v + acy * w - p[1]) ** 2 + (a[2] + abz * v + acz * w - p[2]) ** 2


def _raio_cruza_tri_t(
    orig: _Pt3, dir_r: _Pt3, a: _Pt3, b: _Pt3, c: _Pt3, *, t_min: float = 1e-7, inclusive: bool = False,
) -> float | None:
    e1x, e1y, e1z = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    e2x, e2y, e2z = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    hx, hy, hz = dir_r[1] * e2z - dir_r[2] * e2y, dir_r[2] * e2x - dir_r[0] * e2z, dir_r[0] * e2y - dir_r[1] * e2x
    if -1e-12 < (det := e1x * hx + e1y * hy + e1z * hz) < 1e-12:
        return None
    inv_d = 1.0 / det
    sx, sy, sz = orig[0] - a[0], orig[1] - a[1], orig[2] - a[2]
    if not (0.0 <= (u := inv_d * (sx * hx + sy * hy + sz * hz)) <= 1.0):
        return None
    qx, qy, qz = sy * e1z - sz * e1y, sz * e1x - sx * e1z, sx * e1y - sy * e1x
    v = inv_d * (dir_r[0] * qx + dir_r[1] * qy + dir_r[2] * qz)
    if v < 0.0 or (u + v) > 1.0:
        return None
    t = inv_d * (e2x * qx + e2y * qy + e2z * qz)
    return t if (t >= t_min if inclusive else t > t_min) else None


def _raio_cruza_tri(orig: _Pt3, dir_r: _Pt3, a: _Pt3, b: _Pt3, c: _Pt3) -> bool:
    return _raio_cruza_tri_t(orig, dir_r, a, b, c) is not None


def _percentil(ordenado: Sequence[float], q: float) -> float:
    if not ordenado:
        return 0.0
    pos = max(0.0, min(1.0, float(q))) * float(len(ordenado) - 1)
    lo = int(math.floor(pos))
    hi = min(len(ordenado) - 1, lo + 1)
    return float(ordenado[lo]) * (1.0 - (pos - lo)) + float(ordenado[hi]) * (pos - lo)


def detectar_paredes_finas(
    posicoes: Sequence[Sequence[float]],
    triangulos: Sequence[Sequence[int]],
    *,
    limiar_m: float = LIMIAR_PAREDE_FINA_M,
    max_amostras: int = 360,
    max_tris: int = 30000,
) -> dict[str, Any]:
    """Detecta paredes finas por raycast interno oposto (anti-membrana)."""
    base_vazio: dict[str, Any] = {
        "avaliado": True,
        "amostras": 0,
        "hits_opostos": 0,
        "faces_finas": 0,
        "frac_finas": 0.0,
        "espessura_min_m": None,
        "espessura_p10_m": None,
        "espessura_p50_m": None,
        "limiar_m": float(limiar_m),
    }
    if len(triangulos) > max_tris:
        return {**base_vazio, "avaliado": False, "motivo": "acima_max_tris"}
    if not triangulos or not posicoes:
        return base_vazio

    solda, pos_s = _soldar(posicoes)
    if not pos_s:
        return base_vazio
    tris_ok: list[tuple[int, int, int, _Pt3, _Pt3, _Pt3, _Pt3, _Pt3, _Pt3, _Pt3]] = []
    soma_ext = 0.0
    for tri in triangulos:
        wa, wb, wc = solda[int(tri[0])], solda[int(tri[1])], solda[int(tri[2])]
        if wa == wb or wb == wc or wc == wa:
            continue
        pa, pb, pc = pos_s[wa], pos_s[wb], pos_s[wc]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if (norma := math.sqrt(nx * nx + ny * ny + nz * nz)) <= 2e-12:
            continue
        un = (nx / norma, ny / norma, nz / norma)
        cent = ((pa[0] + pb[0] + pc[0]) / 3.0, (pa[1] + pb[1] + pc[1]) / 3.0, (pa[2] + pb[2] + pc[2]) / 3.0)
        tmn = (min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2]))
        tmx = (max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2]))
        soma_ext += max(tmx[0] - tmn[0], tmx[1] - tmn[1], tmx[2] - tmn[2])
        tris_ok.append((wa, wb, wc, pa, pb, pc, un, cent, tmn, tmx))
    if not tris_ok:
        return base_vazio

    gmn = (min(p[0] for p in pos_s), min(p[1] for p in pos_s), min(p[2] for p in pos_s))
    gmx = (max(p[0] for p in pos_s), max(p[1] for p in pos_s), max(p[2] for p in pos_s))
    dx, dy, dz = gmx[0] - gmn[0], gmx[1] - gmn[1], gmx[2] - gmn[2]
    max_ext = max(dx, dy, dz)
    diag = math.sqrt(dx * dx + dy * dy + dz * dz)
    if diag <= 1e-12 or max_ext <= 1e-12:
        return base_vazio

    eps = max(1e-5, diag * 5e-5)
    max_dist = min(0.15 * diag, max(float(limiar_m) * 10.0, 0.015 * max_ext))
    inv_c = 1.0 / max(max_dist, soma_ext / len(tris_ok), diag / 24.0, 1e-5)
    grade: dict[tuple[int, int, int], list[int]] = {}
    grandes: list[int] = []
    for k, it in enumerate(tris_ok):
        tmn, tmx = it[8], it[9]
        x0, x1 = math.floor(tmn[0] * inv_c), math.floor(tmx[0] * inv_c)
        y0, y1 = math.floor(tmn[1] * inv_c), math.floor(tmx[1] * inv_c)
        z0, z1 = math.floor(tmn[2] * inv_c), math.floor(tmx[2] * inv_c)
        if (x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > 216:
            grandes.append(k)
            continue
        for gx in range(x0, x1 + 1):
            for gy in range(y0, y1 + 1):
                for gz in range(z0, z1 + 1):
                    grade.setdefault((gx, gy, gz), []).append(k)

    n_cap = max(1, int(max_amostras))
    step = max(1, len(tris_ok) // n_cap)
    amostras = tris_ok[::step][:n_cap]
    dists: list[float] = []
    for wa, wb, wc, _pa, _pb, _pc, n, cent, _tmn, _tmx in amostras:
        orig: _Pt3 = (cent[0] - n[0] * eps, cent[1] - n[1] * eps, cent[2] - n[2] * eps)
        dir_r: _Pt3 = (-n[0], -n[1], -n[2])
        end_x, end_y, end_z = orig[0] + dir_r[0] * max_dist, orig[1] + dir_r[1] * max_dist, orig[2] + dir_r[2] * max_dist
        rx0, rx1 = min(orig[0], end_x), max(orig[0], end_x)
        ry0, ry1 = min(orig[1], end_y), max(orig[1], end_y)
        rz0, rz1 = min(orig[2], end_z), max(orig[2], end_z)
        vistos_k: set[int] = set()
        cands: list[int] = list(grandes)
        for gx in range(math.floor(rx0 * inv_c), math.floor(rx1 * inv_c) + 1):
            for gy in range(math.floor(ry0 * inv_c), math.floor(ry1 * inv_c) + 1):
                for gz in range(math.floor(rz0 * inv_c), math.floor(rz1 * inv_c) + 1):
                    if (cel := grade.get((gx, gy, gz))) is not None:
                        cands.extend(cel)
        min_t: float | None = None
        for k in cands:
            if k in vistos_k:
                continue
            vistos_k.add(k)
            ha, hb, hc, hpa, hpb, hpc, hn, _hc, htmn, htmx = tris_ok[k]
            if rx1 < htmn[0] or rx0 > htmx[0] or ry1 < htmn[1] or ry0 > htmx[1] or rz1 < htmn[2] or rz0 > htmx[2]:
                continue
            if ha == wa or ha == wb or ha == wc or hb == wa or hb == wb or hb == wc or hc == wa or hc == wb or hc == wc:
                continue
            if hn[0] * n[0] + hn[1] * n[1] + hn[2] * n[2] > -0.35:
                continue
            t = _raio_cruza_tri_t(orig, dir_r, hpa, hpb, hpc, t_min=0.0, inclusive=True)
            if t is not None and t <= max_dist and (min_t is None or t < min_t):
                min_t = t
        if min_t is not None:
            dists.append(min_t + eps)

    faces_finas = sum(1 for d in dists if d < limiar_m)
    dists_ord = sorted(dists)
    return {
        "avaliado": True,
        "amostras": len(amostras),
        "hits_opostos": len(dists),
        "faces_finas": faces_finas,
        "frac_finas": round(faces_finas / max(1, len(amostras)), 6),
        "espessura_min_m": round(dists_ord[0], 6) if dists_ord else None,
        "espessura_p10_m": round(_percentil(dists_ord, 0.10), 6) if dists_ord else None,
        "espessura_p50_m": round(_percentil(dists_ord, 0.50), 6) if dists_ord else None,
        "limiar_m": float(limiar_m),
    }


def _ilhas_em_contato(pts_a: list[_Pt3], tris_b: list[tuple[_Pt3, _Pt3, _Pt3, _Pt3, _Pt3]], mn_b: _Pt3, mx_b: _Pt3, tol: float) -> bool:
    tol2 = tol * tol
    for p in pts_a:
        if any(p[d] < mn_b[d] - tol or p[d] > mx_b[d] + tol for d in (0, 1, 2)):
            continue
        for a, b, c, tmn, tmx in tris_b:
            if not (p[0] < tmn[0] - tol or p[0] > tmx[0] + tol or p[1] < tmn[1] - tol or p[1] > tmx[1] + tol or p[2] < tmn[2] - tol or p[2] > tmx[2] + tol):
                if _dist2_ponto_tri(p, a, b, c) <= tol2:
                    return True
    return False


def classificar_ilhas(
    posicoes: Sequence[Sequence[float]], triangulos: Sequence[Sequence[int]],
    *, tol: float = 0.002, max_tris: int = 30000,
) -> dict[str, Any]:
    """Classifica componentes conexas secundarias em encapsulada, contato ou flutuante."""
    menor_y = round(min((float(p[1]) for p in posicoes), default=0.0), 6)
    base = {"avaliado": True, "total_ilhas": 0, "ilhas_flutuantes": 0, "ilhas_encapsuladas": 0, "ilhas_contato": 0, "menor_y": menor_y}
    if len(triangulos) > max_tris:
        return {**base, "avaliado": False, "motivo": "acima_max_tris"}
    if not triangulos or not posicoes:
        return base

    solda, pos_s = _soldar(posicoes)
    pai = list(range(len(pos_s)))

    def _raiz(i: int) -> int:
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    tris_ok: list[tuple[int, int, int]] = []
    for tri in triangulos:
        wa, wb, wc = solda[int(tri[0])], solda[int(tri[1])], solda[int(tri[2])]
        if wa != wb and wb != wc and wc != wa:
            pai[_raiz(wb)] = _raiz(wa)
            pai[_raiz(wc)] = _raiz(wa)
            tris_ok.append((wa, wb, wc))

    grupos: dict[int, list[tuple[int, int, int]]] = {}
    for wt in tris_ok:
        grupos.setdefault(_raiz(wt[0]), []).append(wt)
    if not grupos:
        return base

    ilhas = []
    for ctris in sorted(grupos.values(), key=len, reverse=True):
        verts_id: set[int] = set()
        arestas: dict[tuple[int, int], int] = {}
        tris_geom: list[tuple[_Pt3, _Pt3, _Pt3, _Pt3, _Pt3]] = []
        for wa, wb, wc in ctris:
            verts_id.update((wa, wb, wc))
            for u, v in ((wa, wb), (wb, wc), (wc, wa)):
                arestas[(u, v) if u < v else (v, u)] = arestas.get((u, v) if u < v else (v, u), 0) + 1
            pa, pb, pc = pos_s[wa], pos_s[wb], pos_s[wc]
            tmn = (min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2]))
            tmx = (max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2]))
            tris_geom.append((pa, pb, pc, tmn, tmx))
        pts = [pos_s[v] for v in sorted(verts_id)]
        mn = (min(p[0] for p in pts), min(p[1] for p in pts), min(p[2] for p in pts))
        mx = (max(p[0] for p in pts), max(p[1] for p in pts), max(p[2] for p in pts))
        ilhas.append((pts, tris_geom, mn, mx, len(ctris) >= 4 and all(cnt == 2 for cnt in arestas.values())))

    encapsuladas = contato = flutuantes = 0
    dir_raio: _Pt3 = (1.0, 1.13e-5, 1.71e-5)
    for idx_s in range(1, len(ilhas)):
        pts_s, tris_s, mn_s, mx_s, _ = ilhas[idx_s]
        if any(
            idx_m != idx_s and fech_m
            and all(mn_s[d] >= mn_m[d] - 1e-5 and mx_s[d] <= mx_m[d] + 1e-5 for d in (0, 1, 2))
            and sum(1 for a, b, c, _tmn, _tmx in tris_m if _raio_cruza_tri(pts_s[0], dir_raio, a, b, c)) % 2 == 1
            for idx_m, (_pts_m, tris_m, mn_m, mx_m, fech_m) in enumerate(ilhas)
        ):
            encapsuladas += 1
        elif any(
            idx_m != idx_s
            and all(mn_s[d] <= mx_m[d] + tol and mn_m[d] <= mx_s[d] + tol for d in (0, 1, 2))
            and (_ilhas_em_contato(pts_s, tris_m, mn_m, mx_m, tol) or _ilhas_em_contato(pts_m, tris_s, mn_s, mx_s, tol))
            for idx_m, (pts_m, tris_m, mn_m, mx_m, _fech) in enumerate(ilhas)
        ):
            contato += 1
        else:
            flutuantes += 1

    return {
        "avaliado": True, "total_ilhas": len(ilhas), "ilhas_flutuantes": flutuantes,
        "ilhas_encapsuladas": encapsuladas, "ilhas_contato": contato,
        "menor_y": min(menor_y, round(min(il[2][1] for il in ilhas), 6)),
    }


def auditar_malha_extra(gltf: dict[str, Any], binario: bytes, *, max_tris: int = 30000) -> dict[str, Any]:
    """Executa deteccao de z-fighting e classificacao de ilhas sobre um GLB."""
    try:
        posicoes, triangulos = malha(gltf, binario)
    except (ForgeError, KeyError, IndexError, OverflowError, TypeError, ValueError, struct.error) as exc:
        logger.debug("falha ao extrair malha para auditoria extra G1: %s", exc)
        posicoes, triangulos = [], []
    zf = detectar_z_fighting(posicoes, triangulos, max_tris=max_tris)
    ilhas = classificar_ilhas(posicoes, triangulos, max_tris=max_tris)
    pf = detectar_paredes_finas(posicoes, triangulos, max_tris=max_tris)
    n_tris = len(triangulos)
    pares_ms = int(zf.get("pares_mesmo_sentido", 0)) if zf.get("avaliado") else 0
    frac_raw = (pares_ms / n_tris) if (zf.get("avaliado") and n_tris > 0) else 0.0
    avisos: list[str] = []
    if zf.get("avaliado") and pares_ms >= LIMIAR_ZF_MESMO_SENTIDO_MIN_PARES and frac_raw >= LIMIAR_ZF_MESMO_SENTIDO_FRAC:
        avisos.append("z_fighting_severo")
    if ilhas.get("avaliado"):
        flut = int(ilhas.get("ilhas_flutuantes", 0))
        total = int(ilhas.get("total_ilhas", 0))
        if (
            (flut >= LIMIAR_ILHAS_FLUTUANTES_MIN and (flut / max(1, total)) >= LIMIAR_ILHAS_FLUTUANTES_FRAC)
            or flut >= LIMIAR_ILHAS_FLUTUANTES_ABS_MAX
        ):
            avisos.append("ilhas_flutuantes_excessivas")
    if (
        pf.get("avaliado")
        and int(pf.get("faces_finas", 0)) >= LIMIAR_PAREDES_FINAS_MIN_FACES
        and float(pf.get("frac_finas", 0.0)) >= LIMIAR_PAREDES_FINAS_FRAC
    ):
        avisos.append("paredes_finas_excessivas")
    return {
        "z_fighting": zf,
        "ilhas": ilhas,
        "paredes_finas": pf,
        "frac_z_fighting_mesmo_sentido": round(frac_raw, 6),
        "avisos": avisos,
    }
