#!/usr/bin/env python3
"""Extrator offline de MoCap 3D via MediaPipe Pose Landmarker (Apache-2.0, canal JSON I9).

Executa na venv isolada ``~/.venvs/mocap``. As funcoes matematicas puras
(``landmarks_para_rotacoes_canonicas``, ``limpar_plano_dobradica``, ``angulo_dobradica_quat``)
usam apenas stdlib para serem importaveis sem GPU/MediaPipe.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]
Mat3 = tuple[Vec3, Vec3, Vec3]

EXTRATOR_ID = "mediapipe_pose_landmarker@1"
LICENCA_MEDIAPIPE: dict[str, Any] = {
    "modelo": "MediaPipe Pose Landmarker (Apache-2.0)",
    "uso_comercial": True,
    "notice": "MediaPipe Pose Landmarker (Apache-2.0) local inference.",
}
OSSOS_CANONICOS: tuple[str, ...] = (
    "raiz", "quadril", "coluna", "tronco", "pescoco", "cabeca",
    "ombro_e", "braco_e", "antebraco_e", "mao_e", "ombro_d", "braco_d", "antebraco_d", "mao_d",
    "perna_e", "canela_e", "pe_e", "dedo_pe_e", "perna_d", "canela_d", "pe_d", "dedo_pe_d",
)
_IDENT: Quat = (1.0, 0.0, 0.0, 0.0)
_MAX_FLEX_JOELHO_RAD, _MAX_FLEX_COTOVELO_RAD = 2.62, 2.62
_MAX_TWIST_PERNA_RAD, _MAX_TWIST_BRACO_RAD = 0.50, 0.70

# Indices dos 33 landmarks MediaPipe Pose Landmarker
_NOSE, _LEAR, _REAR = 0, 7, 8
_LSH, _RSH, _LEL, _REL, _LWR, _RWR, _LIDX, _RIDX = 11, 12, 13, 14, 15, 16, 19, 20
_LHIP, _RHIP, _LKN, _RKN, _LANK, _RANK, _LHEEL, _RHEEL, _LTOE, _RTOE = 23, 24, 25, 26, 27, 28, 29, 30, 31, 32

_LM_POR_OSSO: dict[str, tuple[int, ...]] = {
    "raiz": (_LHIP, _RHIP), "quadril": (_LHIP, _RHIP), "coluna": (_LHIP, _RHIP, _LSH, _RSH),
    "tronco": (_LSH, _RSH), "pescoco": (_LSH, _RSH, _NOSE), "cabeca": (_NOSE, _LEAR, _REAR),
    "ombro_e": (_LSH,), "braco_e": (_LSH, _LEL), "antebraco_e": (_LEL, _LWR), "mao_e": (_LWR, _LIDX),
    "ombro_d": (_RSH,), "braco_d": (_RSH, _REL), "antebraco_d": (_REL, _RWR), "mao_d": (_RWR, _RIDX),
    "perna_e": (_LHIP, _LKN), "canela_e": (_LKN, _LANK), "pe_e": (_LHEEL, _LTOE), "dedo_pe_e": (_LTOE,),
    "perna_d": (_RHIP, _RKN), "canela_d": (_RKN, _RANK), "pe_d": (_RHEEL, _RTOE), "dedo_pe_d": (_RTOE,),
}


def _v_sub(a: Vec3, b: Vec3) -> Vec3: return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _v_mid(a: Vec3, b: Vec3) -> Vec3: return (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]), 0.5 * (a[2] + b[2]))
def _v_dot(a: Vec3, b: Vec3) -> float: return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _v_cross(a: Vec3, b: Vec3) -> Vec3: return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def _v_len(v: Vec3) -> float: return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
def _q_conj(q: Quat) -> Quat: return (q[0], -q[1], -q[2], -q[3])
def _q_angle(a: Quat, b: Quat) -> float: return 2.0 * math.acos(max(0.0, min(1.0, abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]))))
def _one_euro_alpha(cutoff: float, dt: float) -> float: return 1.0 / (1.0 + (1.0 / (2.0 * math.pi * max(1e-6, cutoff))) / max(1e-6, dt))


def _v_norm(v: Sequence[float]) -> Vec3:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    return (0.0, 0.0, 0.0) if (n := math.sqrt(x * x + y * y + z * z)) < 1e-12 else (x / n, y / n, z / n)

def _q_norm(q: Sequence[float]) -> Quat:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    return _IDENT if (n := math.sqrt(w * w + x * x + y * y + z * z)) < 1e-12 else (w / n, x / n, y / n, z / n)

def _q_mul(a: Quat, b: Quat) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)

def _q_rot(q: Quat, v: Vec3) -> Vec3:
    w, x, y, z = q
    t = (2.0 * (y * v[2] - z * v[1]), 2.0 * (z * v[0] - x * v[2]), 2.0 * (x * v[1] - y * v[0]))
    return (v[0] + w * t[0] + y * t[2] - z * t[1], v[1] + w * t[1] + z * t[0] - x * t[2], v[2] + w * t[2] + x * t[1] - y * t[0])

def _q_axis_angle(eixo: Vec3, ang_rad: float) -> Quat:
    u = _v_norm(eixo)
    if u == (0.0, 0.0, 0.0) or abs(ang_rad) < 1e-12:
        return _IDENT
    h, s = 0.5 * ang_rad, math.sin(0.5 * ang_rad)
    return _q_norm((math.cos(h), u[0] * s, u[1] * s, u[2] * s))

def _q_from_two_vectors(v_from: Vec3, v_to: Vec3) -> Quat:
    u, v = _v_norm(v_from), _v_norm(v_to)
    if u == (0.0, 0.0, 0.0) or v == (0.0, 0.0, 0.0) or (dot := _v_dot(u, v)) > 1.0 - 1e-10:
        return _IDENT
    if dot < -1.0 + 1e-10:
        ax = _v_norm(_v_cross(u, (1.0, 0.0, 0.0) if abs(u[0]) < 0.9 else (0.0, 1.0, 0.0)))
        return (0.0, ax[0], ax[1], ax[2])
    c = _v_cross(u, v)
    return _q_norm((1.0 + dot, c[0], c[1], c[2]))

def _q_slerp(a: Quat, b: Quat, t: float) -> Quat:
    qa, qb = _q_norm(a), _q_norm(b)
    if (dot := sum(qa[i] * qb[i] for i in range(4))) < 0.0:
        qb, dot = (-qb[0], -qb[1], -qb[2], -qb[3]), -dot
    u = max(0.0, min(1.0, float(t)))
    if dot > 0.9995:
        return _q_norm(tuple(qa[i] + u * (qb[i] - qa[i]) for i in range(4)))
    th = math.acos(max(-1.0, min(1.0, dot)))
    s0, s1 = math.sin((1.0 - u) * th) / math.sin(th), math.sin(u * th) / math.sin(th)
    return _q_norm(tuple(s0 * qa[i] + s1 * qb[i] for i in range(4)))


def _mat3_to_quat(m: Mat3) -> Quat:
    (m00, m01, m02), (m10, m11, m12), (m20, m21, m22) = m
    if (tr := m00 + m11 + m22) > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        return _q_norm((0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s))
    if m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        return _q_norm(((m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s))
    if m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        return _q_norm(((m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s))
    s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
    return _q_norm(((m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s))

def _vetores_rest(pose_rest: str = "apose_45") -> dict[str, Vec3]:
    if (ang := {"tpose": 90.0, "apose_45": 45.0, "natural_14": 14.0}.get(pose_rest)) is None:
        raise ValueError(f"pose_rest desconhecida: {pose_rest!r}")
    rad = math.radians(ang)
    al, ar = (-math.sin(rad), 0.0, -math.cos(rad)), (math.sin(rad), 0.0, -math.cos(rad))
    up, dn, fw = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)
    return {
        "raiz": up, "quadril": up, "coluna": up, "tronco": up, "pescoco": up, "cabeca": up,
        "ombro_e": (-1.0, 0.0, 0.0), "braco_e": al, "antebraco_e": al, "mao_e": al,
        "ombro_d": (1.0, 0.0, 0.0), "braco_d": ar, "antebraco_d": ar, "mao_d": ar,
        "perna_e": dn, "canela_e": dn, "pe_e": fw, "dedo_pe_e": fw,
        "perna_d": dn, "canela_d": dn, "pe_d": fw, "dedo_pe_d": fw,
    }


def mediapipe_para_canonico(ponto_mp: Sequence[float]) -> Vec3:
    """Converte MediaPipe world (+X esq da pessoa, +Y baixo, +Z fundo) -> Forge3D (+X dir, +Y frente, +Z cima)."""
    return (-float(ponto_mp[0]), -float(ponto_mp[2]), -float(ponto_mp[1]))


def eixo_dobradica_canonico(osso: str, pose_rest: str = "apose_45") -> Vec3:
    """Eixo canonico da dobradica `h = norm(v_rest x +Y)` (+X em joelhos; normal ao plano {v_rest, +Y} em cotovelos)."""
    rest = _vetores_rest(pose_rest)
    if osso not in rest:
        raise ValueError(f"osso desconhecido para eixo de dobradica: {osso!r}")
    h = _v_norm(_v_cross(rest[osso], (0.0, 1.0, 0.0)))
    return h if h != (0.0, 0.0, 0.0) else (1.0, 0.0, 0.0)


def limpar_plano_dobradica(
    osso: str, vetor_relativo: Sequence[float], *, pose_rest: str = "apose_45", v_rest: Sequence[float] | None = None
) -> tuple[Quat, float]:
    """Projeta membro distal no plano anatomico de dobradica e aplica clamp (joelhos <= 0.0; cotovelos >= 0.0)."""
    vr = _v_norm(v_rest) if v_rest is not None else _vetores_rest(pose_rest)[osso]
    v_rel = _v_norm(vetor_relativo)
    if vr == (0.0, 0.0, 0.0) or v_rel == (0.0, 0.0, 0.0):
        return _IDENT, 0.0
    h = _v_norm(_v_cross(vr, (0.0, 1.0, 0.0)))
    if h == (0.0, 0.0, 0.0):
        h = (1.0, 0.0, 0.0)
    theta_raw = math.atan2(_v_dot(v_rel, _v_norm(_v_cross(h, vr))), _v_dot(v_rel, vr))
    if osso in ("canela_e", "canela_d"):
        theta = max(-_MAX_FLEX_JOELHO_RAD, min(0.0, theta_raw))
    elif osso in ("antebraco_e", "antebraco_d"):
        theta = max(0.0, min(_MAX_FLEX_COTOVELO_RAD, theta_raw))
    else:
        theta = max(-math.pi, min(math.pi, theta_raw))
    return _q_axis_angle(h, theta), theta


def angulo_dobradica_quat(osso: str, q_delta: Sequence[float], *, pose_rest: str = "apose_45") -> float:
    """Extrai o angulo assinado (rad) de `q_delta` em torno do eixo canonico da dobradica."""
    q = _q_norm(q_delta)
    if q[0] < 0.0:
        q = (-q[0], -q[1], -q[2], -q[3])
    h = eixo_dobradica_canonico(osso, pose_rest=pose_rest)
    return 2.0 * math.atan2(q[1] * h[0] + q[2] * h[1] + q[3] * h[2], q[0])


def _extrair_pontos(pontos_3d: Any, espaco_mediapipe: bool) -> list[Vec3]:
    brutos = [pontos_3d.get(i, (0.0, 0.0, 0.0)) for i in range(33)] if isinstance(pontos_3d, Mapping) else list(pontos_3d)
    if len(brutos) < 33:
        raise ValueError(f"esperados 33 landmarks MediaPipe, recebidos {len(brutos)}")
    return [
        mediapipe_para_canonico(raw) if espaco_mediapipe else raw
        for lm in brutos[:33]
        for raw in ((float(lm.x), float(lm.y), float(lm.z)) if hasattr(lm, "x") else (float(lm[0]), float(lm[1]), float(lm[2])),)
    ]


def _base_ortonormal(right_raw: Vec3, up_raw: Vec3) -> Quat:
    up, right_in = _v_norm(up_raw), _v_norm(right_raw)
    if up == (0.0, 0.0, 0.0) or right_in == (0.0, 0.0, 0.0):
        return _IDENT
    fwd = _v_norm(_v_cross(up, right_in))
    if fwd == (0.0, 0.0, 0.0):
        return _q_from_two_vectors((0.0, 0.0, 1.0), up)
    right = _v_norm(_v_cross(fwd, up))
    return _mat3_to_quat(((right[0], fwd[0], up[0]), (right[1], fwd[1], up[1]), (right[2], fwd[2], up[2])))


def _resolver_membro(
    d_pai: Quat, d_up_w: Vec3, d_lo_w: Vec3, osso_u: str, osso_l: str,
    rest: dict[str, Vec3], pose_rest: str, max_twist: float, sinal_nat: float,
) -> tuple[Quat, Quat, Quat, Quat]:
    """Swing-twist analitico no osso proximal + clamp de dobradica no osso distal."""
    d_pai_inv = _q_conj(d_pai)
    u_p, l_p = _v_norm(_q_rot(d_pai_inv, d_up_w)), _v_norm(_q_rot(d_pai_inv, d_lo_w))
    q_swing = _q_from_two_vectors(rest[osso_u], u_p) if u_p != (0.0, 0.0, 0.0) else _IDENT
    twist_ang = 0.0
    if u_p != (0.0, 0.0, 0.0) and l_p != (0.0, 0.0, 0.0):
        proj = _v_dot(l_p, u_p)
        bend = (l_p[0] - proj * u_p[0], l_p[1] - proj * u_p[1], l_p[2] - proj * u_p[2])
        if _v_len(bend) > 0.15:
            u_obs, f_sw = _v_norm(bend), _q_rot(q_swing, (0.0, 1.0, 0.0))
            bend_nat = (sinal_nat * f_sw[0], sinal_nat * f_sw[1], sinal_nat * f_sw[2])
            if (cos_tw := _v_dot(bend_nat, u_obs)) > 0.25:  # evita inversao 180 deg em hiperextensao
                twist_ang = max(-max_twist, min(max_twist, math.atan2(_v_dot(u_p, _v_cross(bend_nat, u_obs)), cos_tw)))
    delta_u = _q_norm(_q_mul(_q_axis_angle(u_p, twist_ang), q_swing))
    d_u = _q_norm(_q_mul(d_pai, delta_u))
    v_rel = _q_rot(_q_conj(d_u), d_lo_w) if _v_len(d_lo_w) > 1e-8 else rest[osso_l]
    delta_l, _ = limpar_plano_dobradica(osso_l, v_rel, pose_rest=pose_rest, v_rest=rest[osso_l])
    return delta_u, d_u, delta_l, _q_norm(_q_mul(d_u, delta_l))


def _resolver_terminal(d_pai: Quat, d_obs_w: Vec3, v_rest: Vec3, max_ang: float) -> Quat:
    v_obs = _v_norm(_q_rot(_q_conj(d_pai), d_obs_w))
    if v_obs == (0.0, 0.0, 0.0):
        return _IDENT
    q = _q_from_two_vectors(v_rest, v_obs)
    return _q_slerp(_IDENT, q, max_ang / ang) if (ang := _q_angle(_IDENT, q)) > max_ang else q


def landmarks_para_rotacoes_canonicas(
    pontos_3d: Any, *, pose_rest: str = "apose_45", espaco_mediapipe: bool = True
) -> dict[str, list[float]]:
    """Mapeia 33 landmarks 3D para deltas parent-relative canonicos `[w, x, y, z]`."""
    pts, rest = _extrair_pontos(pontos_3d, espaco_mediapipe=espaco_mediapipe), _vetores_rest(pose_rest)
    hip_mid, sh_mid = _v_mid(pts[_LHIP], pts[_RHIP]), _v_mid(pts[_LSH], pts[_RSH])
    ear_mid, up_spine = _v_mid(pts[_LEAR], pts[_REAR]), _v_sub(sh_mid, hip_mid)
    d_quadril = _base_ortonormal(_v_sub(pts[_RHIP], pts[_LHIP]), up_spine)
    d_tronco = _base_ortonormal(_v_sub(pts[_RSH], pts[_LSH]), up_spine)
    delta_coluna = _q_slerp(_IDENT, _q_norm(_q_mul(_q_conj(d_quadril), d_tronco)), 0.5)
    delta_tronco = _q_norm(_q_mul(_q_conj(_q_norm(_q_mul(d_quadril, delta_coluna))), d_tronco))

    head_up = _v_sub(ear_mid, sh_mid)
    d_head = _base_ortonormal(_v_sub(pts[_REAR], pts[_LEAR]), head_up) if _v_len(head_up) > 0.04 else d_tronco
    delta_h = _q_norm(_q_mul(_q_conj(d_tronco), d_head))
    if (ang_h := _q_angle(_IDENT, delta_h)) > 1.25:
        delta_h = _q_slerp(_IDENT, delta_h, 1.25 / ang_h)
    delta_pescoco = _q_slerp(_IDENT, delta_h, 0.35)
    delta_cabeca = _q_norm(_q_mul(_q_conj(delta_pescoco), delta_h))

    du_be, _, dl_ae, d_ae = _resolver_membro(d_tronco, _v_sub(pts[_LEL], pts[_LSH]), _v_sub(pts[_LWR], pts[_LEL]), "braco_e", "antebraco_e", rest, pose_rest, _MAX_TWIST_BRACO_RAD, 1.0)
    du_bd, _, dl_ad, d_ad = _resolver_membro(d_tronco, _v_sub(pts[_REL], pts[_RSH]), _v_sub(pts[_RWR], pts[_REL]), "braco_d", "antebraco_d", rest, pose_rest, _MAX_TWIST_BRACO_RAD, 1.0)
    du_pe, _, dl_ce, d_ce = _resolver_membro(d_quadril, _v_sub(pts[_LKN], pts[_LHIP]), _v_sub(pts[_LANK], pts[_LKN]), "perna_e", "canela_e", rest, pose_rest, _MAX_TWIST_PERNA_RAD, -1.0)
    du_pd, _, dl_cd, d_cd = _resolver_membro(d_quadril, _v_sub(pts[_RKN], pts[_RHIP]), _v_sub(pts[_RANK], pts[_RKN]), "perna_d", "canela_d", rest, pose_rest, _MAX_TWIST_PERNA_RAD, -1.0)

    rots: dict[str, Quat] = {
        "raiz": _IDENT, "quadril": d_quadril, "coluna": delta_coluna, "tronco": delta_tronco,
        "pescoco": delta_pescoco, "cabeca": delta_cabeca, "ombro_e": _IDENT, "braco_e": du_be,
        "antebraco_e": dl_ae, "mao_e": _resolver_terminal(d_ae, _v_sub(pts[_LIDX], pts[_LWR]), rest["mao_e"], 1.05),
        "ombro_d": _IDENT, "braco_d": du_bd, "antebraco_d": dl_ad,
        "mao_d": _resolver_terminal(d_ad, _v_sub(pts[_RIDX], pts[_RWR]), rest["mao_d"], 1.05),
        "perna_e": du_pe, "canela_e": dl_ce, "pe_e": _resolver_terminal(d_ce, _v_sub(pts[_LTOE], pts[_LHEEL]), rest["pe_e"], 0.95),
        "dedo_pe_e": _IDENT, "perna_d": du_pd, "canela_d": dl_cd,
        "pe_d": _resolver_terminal(d_cd, _v_sub(pts[_RTOE], pts[_RHEEL]), rest["pe_d"], 0.95), "dedo_pe_d": _IDENT,
    }
    return {k: [round(float(c), 7) for c in _q_norm(rots[k])] for k in OSSOS_CANONICOS}


def _suavizar_frames_one_euro(frames: list[dict[str, Any]], fps: float, min_cutoff: float = 1.5, beta: float = 0.05) -> None:
    if len(frames) < 2:
        return
    dt_def, r_hat, dr_hat = 1.0 / max(1e-3, fps), [float(v) for v in frames[0]["deslocamento_raiz_m"]], [0.0, 0.0, 0.0]
    q_est: dict[str, tuple[Quat, float]] = {}
    for osso, q in frames[0]["rotacoes_quat_wxyz"].items():
        qn = _q_norm(q)
        frames[0]["rotacoes_quat_wxyz"][osso], q_est[osso] = [round(c, 7) for c in qn], (qn, 0.0)
    t_prev = float(frames[0]["t_s"])
    for f in frames[1:]:
        t_cur = float(f["t_s"])
        dt = (t_cur - t_prev) if (t_cur - t_prev) > 1e-6 else dt_def
        t_prev, a_d, r_in = t_cur, _one_euro_alpha(1.0, dt), [float(v) for v in f["deslocamento_raiz_m"]]
        for ax in range(3):
            dr_hat[ax] += a_d * (((r_in[ax] - r_hat[ax]) / dt) - dr_hat[ax])
            r_hat[ax] += _one_euro_alpha(min_cutoff + beta * abs(dr_hat[ax]), dt) * (r_in[ax] - r_hat[ax])
        f["deslocamento_raiz_m"] = [round(v, 6) for v in r_hat]
        for osso, q_raw in list(f["rotacoes_quat_wxyz"].items()):
            q_in = _q_norm(q_raw)
            q_prev, v_prev = q_est.get(osso, (q_in, 0.0))
            if sum(q_prev[i] * q_in[i] for i in range(4)) < 0.0:
                q_in = (-q_in[0], -q_in[1], -q_in[2], -q_in[3])
            v_hat = v_prev + a_d * ((_q_angle(q_prev, q_in) / dt) - v_prev)
            q_new = _q_slerp(q_prev, q_in, _one_euro_alpha(min_cutoff + beta * abs(v_hat), dt))
            if sum(q_prev[i] * q_new[i] for i in range(4)) < 0.0:
                q_new = (-q_new[0], -q_new[1], -q_new[2], -q_new[3])
            q_est[osso], f["rotacoes_quat_wxyz"][osso] = (q_new, v_hat), [round(c, 7) for c in q_new]


def _sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 16), b""):
            h.update(bloco)
    return f"sha256:{h.hexdigest()}"

def _criar_landmarker(model_path: Path, device: str) -> tuple[Any, str, bool]:
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision
    def _inst(delegado: Any) -> Any:
        return vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path), delegate=delegado),
            running_mode=vision.RunningMode.VIDEO, num_poses=1,
            min_pose_detection_confidence=0.25, min_pose_presence_confidence=0.25, min_tracking_confidence=0.25,
        ))
    if device.strip().lower() == "gpu":
        try:
            return _inst(mp_python.BaseOptions.Delegate.GPU), "gpu", False
        except Exception as exc:  # noqa: BLE001 - fallback limpo para CPU em Linux headless
            sys.stderr.write(f"[mocap_extract_infer] GPU delegate indisponivel ({exc}); fallback para CPU.\n")
            return _inst(mp_python.BaseOptions.Delegate.CPU), "cpu", True
    return _inst(mp_python.BaseOptions.Delegate.CPU), "cpu", False

def _detectar_contatos_pe(amostras: list[dict[str, Any]], fps: float) -> list[dict[str, bool]]:
    if not amostras:
        return []
    zs = sorted(z for a in amostras for z in (a["pe_e"][2], a["pe_d"][2]))
    z_chao, dt_def = zs[max(0, int(0.1 * (len(zs) - 1)))], 1.0 / max(1e-3, fps)
    return [{
        lado: bool((am[ch][2] - z_chao) <= 0.08 and ((_v_len(_v_sub(am[ch], amostras[idx - 1][ch])) / (
            (am["t_s"] - amostras[idx - 1]["t_s"]) if (am["t_s"] - amostras[idx - 1]["t_s"]) > 1e-6 else dt_def
        )) if idx > 0 else 0.0) <= 0.65)
        for lado, ch in (("e", "pe_e"), ("d", "pe_d"))
    } for idx, am in enumerate(amostras)]


def extrair_clipe_video(
    *, video: Path, saida: Path, model_path: Path, nome: str | None = None, fps_alvo: float | None = None,
    faixa_s: Sequence[float] | None = None, in_place: bool = True, loop: bool = False,
    suavizar: bool = True, device: str = "auto", pose_rest: str = "apose_45",
) -> dict[str, Any]:
    import cv2
    import mediapipe as mp

    if not video.is_file():
        raise FileNotFoundError(f"video nao encontrado: {video}")
    if not model_path.is_file():
        raise FileNotFoundError(f"modelo MediaPipe nao encontrado: {model_path}")
    faixa_ini = faixa_fim = None
    if faixa_s is not None:
        if len(faixa_s) != 2 or float(faixa_s[0]) < 0.0 or float(faixa_s[1]) <= float(faixa_s[0]):
            raise ValueError(f"faixa_s invalida: {faixa_s!r}")
        faixa_ini, faixa_fim = float(faixa_s[0]), float(faixa_s[1])

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"nao foi possivel abrir o video: {video}")
    fps_raw = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    fps_src = fps_raw if (math.isfinite(fps_raw) and 1.0 < fps_raw <= 240.0) else 24.0
    fps_out = float(fps_alvo) if (fps_alvo is not None and fps_alvo > 0.0) else fps_src
    passo = max(1, int(round(fps_src / fps_out))) if (fps_alvo is not None and fps_alvo < fps_src) else 1
    brutos, idx_frame, ts_ms_prev = [], 0, -1
    landmarker, device_usado, fallback_cpu = _criar_landmarker(model_path, device)
    try:
        with landmarker:
            while (ret := cap.read())[0]:
                t_s = idx_frame / fps_src
                idx_frame += 1
                if (faixa_ini is not None and t_s < faixa_ini - 1e-4) or (idx_frame - 1) % passo != 0:
                    continue
                if faixa_fim is not None and t_s > faixa_fim + 1e-4:
                    break
                ts_ms_prev = max(ts_ms_prev + 1, int(round(t_s * 1000.0)))
                res = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(ret[1], cv2.COLOR_BGR2RGB)), ts_ms_prev)
                brutos.append({"t_s": t_s, "wlm": res.pose_world_landmarks[0] if res.pose_world_landmarks else None,
                               "ilm": res.pose_landmarks[0] if res.pose_landmarks else None})
    finally:
        cap.release()
    if not brutos:
        raise ValueError("nenhum frame disponivel no video (ou dentro de faixa_s)")
    if not (detectados := [i for i, b in enumerate(brutos) if b["wlm"] is not None]):
        raise RuntimeError("nenhuma pose humana detectada no video pelo MediaPipe Pose Landmarker")

    amostras, alturas, vis_por_osso = [], [], {o: [] for o in OSSOS_CANONICOS}
    for i, item in enumerate(brutos):
        det = item["wlm"] is not None
        src = item if det else brutos[min(detectados, key=lambda d: abs(d - i))]
        wlm, ilm = src["wlm"], src["ilm"]
        pts = _extrair_pontos(wlm, espaco_mediapipe=True)
        vis_lm = [max(0.0, min(1.0, float(getattr(lm, "visibility", 1.0)))) for lm in wlm[:33]]
        for osso, idxs in _LM_POR_OSSO.items():
            vis_por_osso[osso].append((sum(vis_lm[k] for k in idxs) / len(idxs)) if det else 0.0)
        pe_e, pe_d = min((pts[_LANK], pts[_LHEEL], pts[_LTOE]), key=lambda p: p[2]), min((pts[_RANK], pts[_RHEEL], pts[_RTOE]), key=lambda p: p[2])
        z_pe = min(pe_e[2], pe_d[2])
        alturas.append(max(0.5, min(3.0, (pts[_NOSE][2] + 0.12) - z_pe)))
        h2d = (0.5 * (float(ilm[_LHIP].x) + float(ilm[_RHIP].x)), 0.5 * (float(ilm[_LHIP].y) + float(ilm[_RHIP].y))) if ilm else (0.5, 0.5)
        amostras.append({"t_s": float(item["t_s"]), "rots": landmarks_para_rotacoes_canonicas(pts, pose_rest=pose_rest, espaco_mediapipe=False),
                         "conf": (sum(vis_lm) / len(vis_lm)) if det else 0.0, "pe_e": pe_e, "pe_d": pe_d, "z_hip": -z_pe, "h2d": h2d})

    escala_alt, contatos = round(sorted(alturas)[len(alturas) // 2], 4), _detectar_contatos_pe(amostras, fps_out)
    t0, z0, h2d0 = amostras[0]["t_s"], amostras[0]["z_hip"], amostras[0]["h2d"]
    frames_out = [{
        "t_s": round(max(0.0, am["t_s"] - t0), 6), "rotacoes_quat_wxyz": am["rots"],
        "deslocamento_raiz_m": [0.0 if in_place else round(-(am["h2d"][0] - h2d0[0]) * escala_alt, 6),
                                0.0 if in_place else round(-(am["h2d"][1] - h2d0[1]) * 0.25 * escala_alt, 6), round(am["z_hip"] - z0, 6)],
        "confianca": round(max(0.0, min(1.0, am["conf"])), 4), "contato_pe": cont,
    } for am, cont in zip(amostras, contatos)]
    if suavizar:
        _suavizar_frames_one_euro(frames_out, fps_out)
        if in_place:
            for f in frames_out:
                f["deslocamento_raiz_m"][0], f["deslocamento_raiz_m"][1] = 0.0, 0.0

    confs = [float(f["confianca"]) for f in frames_out]
    prov: dict[str, Any] = {"origem_sha256": _sha256_arquivo(video), "extrator": EXTRATOR_ID, "licenca": dict(LICENCA_MEDIAPIPE), "origem_arquivo": video.name}
    if faixa_ini is not None and faixa_fim is not None:
        prov["faixa_s"] = [faixa_ini, faixa_fim]
    clip: dict[str, Any] = {
        "schema": "forge3d/motion_clip@1", "nome": (nome or video.stem or "mocap_clip").strip()[:128],
        "espaco_coordenadas": {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"},
        "pose_rest_referencia": pose_rest, "fps": round(fps_out, 4),
        "duracao_s": round(max(float(frames_out[-1]["t_s"]), 1.0 / fps_out), 6),
        "loop": bool(loop), "in_place": bool(in_place), "ossos_semanticos": list(OSSOS_CANONICOS), "frames": frames_out,
        "confianca": {"media": round(sum(confs) / len(confs), 4), "minima": round(min(confs), 4),
                      "por_osso": {o: round(sum(v) / len(v), 4) for o, v in vis_por_osso.items()}},
        "proveniencia": prov, "escala_altura_origem_m": escala_alt,
    }
    saida.parent.mkdir(parents=True, exist_ok=True)
    tmp = saida.with_name(saida.name + ".tmp")
    tmp.write_text(json.dumps(clip, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(saida)
    return {"ok": True, "saida": str(saida), "extrator": EXTRATOR_ID, "device_usado": device_usado, "fallback_cpu": fallback_cpu,
            "frames": len(frames_out), "frames_detectados": len(detectados), "duracao_s": clip["duracao_s"], "confianca": clip["confianca"]}


def _parse_faixa(raw: Any) -> list[float] | None:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        return [float(raw[0]), float(raw[1])]
    if len(partes := [p.strip() for p in str(raw).split(",") if p.strip()]) != 2:
        raise ValueError(f"--faixa invalida: {raw!r} (esperado INI,FIM)")
    return [float(partes[0]), float(partes[1])]

def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Extracao MoCap offline MediaPipe Pose Landmarker -> motion_clip@1")
    for fl in ("--job", "--video", "--out", "--model", "--resultado", "--nome", "--faixa"):
        p.add_argument(fl, default=None)
    p.add_argument("--fps", type=float, default=None)
    for flag, dest, dflt in (("in-place", "in_place", True), ("loop", "loop", False), ("suavizar", "suavizar", True)):
        p.add_argument(f"--{flag}", dest=dest, action="store_true", default=dflt)
        p.add_argument(f"--no-{flag}", dest=dest, action="store_false")
    p.add_argument("--device", choices=["auto", "cpu", "gpu"], default="auto")
    p.add_argument("--pose-rest", choices=["apose_45", "tpose"], default="apose_45")
    return p

def main(argv: list[str] | None = None) -> int:
    args = _construir_parser().parse_args(argv)
    job: dict[str, Any] = json.loads(Path(args.job).expanduser().read_text(encoding="utf-8")) if args.job else {}
    res_raw = job.get("resultado") or args.resultado
    res_path, t0, res = (Path(str(res_raw)).expanduser() if res_raw else None), time.monotonic(), {"ok": False}
    try:
        video_raw, out_raw = job.get("video") or args.video, job.get("out") or args.out
        if not video_raw or not out_raw:
            raise ValueError("parametros obrigatorios ausentes: --video e --out (ou --job)")
        cache_def = Path(os.environ.get("FORGE3D_CACHE_MOCAP") or (Path.home() / ".cache" / "forge3d" / "mocap")).expanduser()
        model_p = Path(str(job.get("model") or args.model or (cache_def / "pose_landmarker_full.task"))).expanduser()
        res = extrair_clipe_video(
            video=Path(str(video_raw)).expanduser(), saida=Path(str(out_raw)).expanduser(), model_path=model_p,
            nome=job.get("nome", args.nome), fps_alvo=job.get("fps", args.fps),
            faixa_s=_parse_faixa(job.get("faixa_s", args.faixa)), in_place=bool(job.get("in_place", args.in_place)),
            loop=bool(job.get("loop", args.loop)), suavizar=bool(job.get("suavizar", args.suavizar)),
            device=str(job.get("device", args.device)), pose_rest=str(job.get("pose_rest", args.pose_rest)),
        )
        res["tempos_s"] = {"total": round(time.monotonic() - t0, 3)}
        return 0
    except Exception as exc:  # noqa: BLE001 - erro vira JSON em disco e stderr, nunca stdout
        res = {"ok": False, "erro": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=10)}
        eh_val = isinstance(exc, (ValueError, FileNotFoundError, OSError))
        sys.stderr.write(f"[mocap_extract_infer] {'erro de validacao' if eh_val else 'falha na extracao'}: {res['erro']}\n")
        return 2 if eh_val else 1
    finally:
        if res_path is not None:
            res_path.parent.mkdir(parents=True, exist_ok=True)
            res_path.write_text(json.dumps(res, sort_keys=True, indent=2) + "\n", encoding="utf-8")

if __name__ == "__main__":
    raise SystemExit(main())
