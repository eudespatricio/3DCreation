"""Verificacao de velocidade angular na costura de animacoes ciclicas (loop seam)."""

from __future__ import annotations

import math
from typing import Any

__all__ = [
    "COS_REVERSAO_MIN",
    "DELTA_VEL_MIN_GRAUS",
    "FATOR_CURVATURA_EXTREMO_MAX",
    "FATOR_SALTO_MAX",
    "MIN_VEL_GRAUS",
    "PISO_ACEL_RAD",
    "PISO_RAD",
    "avaliar_velocidade_costura_loop",
]

MIN_VEL_GRAUS = 1.0
FATOR_SALTO_MAX = 3.0
COS_REVERSAO_MIN = -0.35
PISO_RAD = math.radians(0.25)
FATOR_CURVATURA_EXTREMO_MAX = 2.0
PISO_ACEL_RAD = math.radians(0.5)
DELTA_VEL_MIN_GRAUS = 2.0

_Quat = tuple[float, float, float, float]
_Vec3 = tuple[float, float, float]


def _norma_vec3(v: _Vec3) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _diff_norma(a: _Vec3, b: _Vec3) -> float:
    dx, dy, dz = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _normalizar_quat(q: tuple[float, ...]) -> _Quat:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm <= 1e-12 or not math.isfinite(norm):
        return (0.0, 0.0, 0.0, 1.0)
    return (x / norm, y / norm, z / norm, w / norm)


def _omega_passo(qa: _Quat, qb: _Quat) -> _Vec3:
    """Deslocamento angular em radianos de ``qa`` para ``qb`` pelo menor arco."""
    ax, ay, az, aw = qa
    bx, by, bz, bw = qb
    # conj(qa) * qb com conj(qa) = (-ax, -ay, -az, aw)
    dx = aw * bx - ax * bw - ay * bz + az * by
    dy = aw * by + ax * bz - ay * bw - az * bx
    dz = aw * bz - ax * by + ay * bx - az * bw
    dw = aw * bw + ax * bx + ay * by + az * bz
    if dw < 0.0:
        dx, dy, dz, dw = -dx, -dy, -dz, -dw
    vn = math.sqrt(dx * dx + dy * dy + dz * dz)
    if vn < 1e-12:
        return (0.0, 0.0, 0.0)
    ang = 2.0 * math.atan2(vn, max(0.0, min(1.0, dw)))
    esc = ang / vn
    return (dx * esc, dy * esc, dz * esc)


def avaliar_velocidade_costura_loop(
    canais_rotacao: dict[str, list[tuple[float, float, float, float]]],
    *,
    min_vel_graus: float = MIN_VEL_GRAUS,
    fator_salto_max: float = FATOR_SALTO_MAX,
    cos_reversao_min: float = COS_REVERSAO_MIN,
) -> dict[str, Any]:
    """Compara vetor velocidade angular de chegada ``q[-2]->q[-1]`` e saida ``q[0]->q[1]``."""
    limiar_rad = math.radians(float(min_vel_graus))

    tem_quatro = False
    ossos_avaliados = 0
    ossos_reversao: list[str] = []
    ossos_salto: list[str] = []
    max_razao = 0.0
    max_delta_graus = 0.0
    max_razao_curv = 0.0

    for osso in sorted(canais_rotacao):
        chaves = canais_rotacao[osso]
        if not isinstance(chaves, list) or len(chaves) < 4:
            continue
        tem_quatro = True
        q_m2 = _normalizar_quat(chaves[-2])
        q_m1 = _normalizar_quat(chaves[-1])
        q_0 = _normalizar_quat(chaves[0])
        q_1 = _normalizar_quat(chaves[1])

        w_in = _omega_passo(q_m2, q_m1)
        w_out = _omega_passo(q_0, q_1)
        mag_in = _norma_vec3(w_in)
        mag_out = _norma_vec3(w_out)
        maior = max(mag_in, mag_out)
        if maior < limiar_rad:
            continue

        ossos_avaliados += 1
        menor = min(mag_in, mag_out)
        razao = maior / max(menor, PISO_RAD)
        if razao > max_razao:
            max_razao = razao

        a_seam = _diff_norma(w_out, w_in)
        delta_g = math.degrees(a_seam)
        if delta_g > max_delta_graus:
            max_delta_graus = delta_g

        suprimir = False
        if len(chaves) >= 6:
            q_m3 = _normalizar_quat(chaves[-3])
            q_2 = _normalizar_quat(chaves[2])
            w_in_prev = _omega_passo(q_m3, q_m2)
            w_out_next = _omega_passo(q_1, q_2)
            a_in = _diff_norma(w_in, w_in_prev)
            a_out = _diff_norma(w_out_next, w_out)
            razao_curv = a_seam / max(a_in, a_out, PISO_ACEL_RAD)
            if razao_curv > max_razao_curv:
                max_razao_curv = razao_curv
            suprimir = razao_curv <= FATOR_CURVATURA_EXTREMO_MAX or delta_g < DELTA_VEL_MIN_GRAUS

        if not suprimir:
            if mag_in > 1e-6 and mag_out > 1e-6:
                cos_ang = (w_in[0] * w_out[0] + w_in[1] * w_out[1] + w_in[2] * w_out[2]) / (mag_in * mag_out)
                if cos_ang < cos_reversao_min:
                    ossos_reversao.append(osso)

            if razao > fator_salto_max:
                ossos_salto.append(osso)

    if not tem_quatro:
        return {
            "avaliado": False,
            "ok": True,
            "ossos_avaliados": 0,
            "ossos_reversao": [],
            "ossos_salto_vel": [],
            "max_razao_vel": 0.0,
            "max_delta_vel_graus": 0.0,
            "max_razao_curvatura": 0.0,
            "avisos": [],
        }

    avisos: list[str] = []
    if ossos_reversao:
        avisos.append("reversao_velocidade_costura")
    if ossos_salto:
        avisos.append("salto_velocidade_costura")

    return {
        "avaliado": True,
        "ok": not ossos_reversao and not ossos_salto,
        "ossos_avaliados": ossos_avaliados,
        "ossos_reversao": ossos_reversao,
        "ossos_salto_vel": ossos_salto,
        "max_razao_vel": round(max_razao, 4),
        "max_delta_vel_graus": round(max_delta_graus, 4),
        "max_razao_curvatura": round(max_razao_curv, 4),
        "avisos": avisos,
    }
