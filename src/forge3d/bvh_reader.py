"""Leitor puro stdlib de arquivos BVH (Mixamo, CMU, SFU, Blender, R15) -> `forge3d/motion_clip@1`.

Converte hierarquia + canais Euler em quaternions delta parent-relative no referencial canonico
(+Z cima, +Y frente, +X direita, mao direita), auto-detecta pose rest e escala cm -> m.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .canonical import sha256_arquivo
from .errors import erro_spec
from .motion_clip import (
    OSSOS_SEMANTICOS_CANONICOS,
    PAI_SEMANTICO,
    SCHEMA_MOTION_CLIP,
    Mat3,
    Quat,
    mat3_to_quat,
    normalizar_clipe_mocap,
    quat_conj,
    quat_mul,
    quat_norm,
    validar_licenca_animacao,
)

__all__ = ["MAPA_NOMES_BVH", "ler_bvh"]

#: Mapa normalizado (minusculo, sem prefixo mixamorig:) -> osso semantico canonico.
MAPA_NOMES_BVH: dict[str, str] = {
    "root": "raiz", "reference": "raiz", "armature": "raiz", "humanoidrootpart": "raiz",
    "hips": "quadril", "pelvis": "quadril", "lowertorso": "quadril", "hip": "quadril",
    "lowerback": "coluna", "spine": "coluna", "spine0": "coluna", "spine1": "coluna", "abdomen": "coluna",
    "spine2": "tronco", "spine3": "tronco", "chest": "tronco", "upperchest": "tronco",
    "uppertorso": "tronco", "thorax": "tronco",
    "neck": "pescoco", "neck1": "pescoco", "head": "cabeca",
    "leftshoulder": "ombro_e", "leftcollar": "ombro_e", "shoulder.l": "ombro_e",
    "clavicle_l": "ombro_e", "lshoulder": "ombro_e",
    "leftarm": "braco_e", "leftupperarm": "braco_e", "upperarm.l": "braco_e",
    "upperarm_l": "braco_e", "larm": "braco_e",
    "leftforearm": "antebraco_e", "leftlowerarm": "antebraco_e", "lowerarm.l": "antebraco_e",
    "lowerarm_l": "antebraco_e", "lforearm": "antebraco_e",
    "lefthand": "mao_e", "hand.l": "mao_e", "hand_l": "mao_e", "lhand": "mao_e",
    "rightshoulder": "ombro_d", "rightcollar": "ombro_d", "shoulder.r": "ombro_d",
    "clavicle_r": "ombro_d", "rshoulder": "ombro_d",
    "rightarm": "braco_d", "rightupperarm": "braco_d", "upperarm.r": "braco_d",
    "upperarm_r": "braco_d", "rarm": "braco_d",
    "rightforearm": "antebraco_d", "rightlowerarm": "antebraco_d", "lowerarm.r": "antebraco_d",
    "lowerarm_r": "antebraco_d", "rforearm": "antebraco_d",
    "righthand": "mao_d", "hand.r": "mao_d", "hand_r": "mao_d", "rhand": "mao_d",
    "leftupleg": "perna_e", "leftupperleg": "perna_e", "leftthigh": "perna_e",
    "lefthip": "perna_e", "upperleg.l": "perna_e", "thigh_l": "perna_e", "lupleg": "perna_e",
    "leftleg": "canela_e", "leftlowerleg": "canela_e", "leftshin": "canela_e",
    "leftknee": "canela_e", "lowerleg.l": "canela_e", "calf_l": "canela_e", "lleg": "canela_e",
    "leftfoot": "pe_e", "leftankle": "pe_e", "foot.l": "pe_e", "foot_l": "pe_e", "lfoot": "pe_e",
    "lefttoebase": "dedo_pe_e", "lefttoe": "dedo_pe_e", "toe.l": "dedo_pe_e", "toe_l": "dedo_pe_e", "ltoe": "dedo_pe_e",
    "rightupleg": "perna_d", "rightupperleg": "perna_d", "rightthigh": "perna_d",
    "righthip": "perna_d", "upperleg.r": "perna_d", "thigh_r": "perna_d", "rupleg": "perna_d",
    "rightleg": "canela_d", "rightlowerleg": "canela_d", "rightshin": "canela_d",
    "rightknee": "canela_d", "lowerleg.r": "canela_d", "calf_r": "canela_d", "rleg": "canela_d",
    "rightfoot": "pe_d", "rightankle": "pe_d", "foot.r": "pe_d", "foot_r": "pe_d", "rfoot": "pe_d",
    "righttoebase": "dedo_pe_d", "righttoe": "dedo_pe_d", "toe.r": "dedo_pe_d", "toe_r": "dedo_pe_d", "rtoe": "dedo_pe_d",
}

_IDENTIDADE: Quat = (1.0, 0.0, 0.0, 0.0)
_FILHO_PREF: dict[str, tuple[str, ...]] = {
    "raiz": ("quadril",),
    "quadril": ("coluna", "tronco"),
    "coluna": ("tronco", "pescoco"),
    "tronco": ("pescoco", "cabeca"),
    "pescoco": ("cabeca",),
}


@dataclass
class _JuntaBVH:
    nome: str
    pai: int | None
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    canais: list[str] = field(default_factory=list)
    canal_inicio: int = 0
    end_site: tuple[float, float, float] | None = None
    filhos: list[int] = field(default_factory=list)


def _mapear_semantico(nome: str) -> str | None:
    limpo = nome.strip().split(":")[-1] if ":" in nome else nome.strip()
    low = limpo.lower()
    if low in MAPA_NOMES_BVH:
        return MAPA_NOMES_BVH[low]
    compacto = re.sub(r"[^a-z0-9.]", "", low)
    if compacto in MAPA_NOMES_BVH:
        return MAPA_NOMES_BVH[compacto]
    return MAPA_NOMES_BVH.get(low.replace("_", "").replace("-", "").replace(" ", ""))


def _parsear_bvh(texto: str) -> tuple[list[_JuntaBVH], float, list[list[float]]]:
    linhas = [ln.strip() for ln in texto.splitlines() if ln.strip()]
    if not linhas or linhas[0].upper() != "HIERARCHY":
        raise erro_spec("arquivo BVH invalido: cabecalho HIERARCHY ausente")

    juntas: list[_JuntaBVH] = []
    pilha: list[int] = []
    em_end_site = False
    canal_offset = 0
    idx, n = 1, len(linhas)

    while idx < n:
        toks = linhas[idx].split()
        kw = toks[0].upper()
        if kw == "MOTION":
            idx += 1
            break
        if kw in ("ROOT", "JOINT"):
            if len(toks) < 2:
                raise erro_spec(f"junta BVH sem nome na linha {idx + 1}")
            pai = pilha[-1] if pilha else None
            j_idx = len(juntas)
            juntas.append(_JuntaBVH(nome=" ".join(toks[1:]), pai=pai, canal_inicio=canal_offset))
            if pai is not None:
                juntas[pai].filhos.append(j_idx)
            pilha.append(j_idx)
        elif kw == "END" and len(toks) >= 2 and toks[1].upper() == "SITE":
            em_end_site = True
        elif kw == "OFFSET":
            if len(toks) < 4:
                raise erro_spec(f"OFFSET BVH invalido na linha {idx + 1}")
            off = (float(toks[1]), float(toks[2]), float(toks[3]))
            if em_end_site and pilha:
                juntas[pilha[-1]].end_site = off
            elif pilha:
                juntas[pilha[-1]].offset = off
        elif kw == "CHANNELS":
            if len(toks) < 2 or not pilha:
                raise erro_spec(f"CHANNELS BVH invalido na linha {idx + 1}")
            qtd = int(toks[1])
            canais = toks[2 : 2 + qtd]
            if len(canais) != qtd:
                raise erro_spec(f"CHANNELS incompleto na linha {idx + 1}")
            juntas[pilha[-1]].canais = canais
            juntas[pilha[-1]].canal_inicio = canal_offset
            canal_offset += qtd
        elif kw == "}":
            if em_end_site:
                em_end_site = False
            elif pilha:
                pilha.pop()
        idx += 1

    if not juntas:
        raise erro_spec("arquivo BVH sem juntas na secao HIERARCHY")

    n_frames: int | None = None
    frame_time: float | None = None
    frames_raw: list[list[float]] = []
    while idx < n:
        ln = linhas[idx]
        low = ln.lower()
        if low.startswith("frames:"):
            n_frames = int(ln.split(":", 1)[1].strip())
        elif low.startswith("frame time:"):
            frame_time = float(ln.split(":", 1)[1].strip())
        else:
            vals = [float(v) for v in ln.split()]
            if len(vals) >= canal_offset > 0:
                frames_raw.append(vals[:canal_offset])
        idx += 1

    if frame_time is None or frame_time <= 0.0:
        raise erro_spec("arquivo BVH sem Frame Time valido")
    if not frames_raw:
        raise erro_spec("arquivo BVH sem frames na secao MOTION")
    if n_frames is not None and len(frames_raw) > n_frames > 0:
        frames_raw = frames_raw[:n_frames]
    return juntas, frame_time, frames_raw


def _quat_eixo(eixo: str, graus: float) -> Quat:
    half = math.radians(graus) * 0.5
    c, s = math.cos(half), math.sin(half)
    return (c, s, 0.0, 0.0) if eixo == "X" else ((c, 0.0, s, 0.0) if eixo == "Y" else (c, 0.0, 0.0, s))


def _mat3_vec(m: Mat3, v: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z,
        m[1][0] * x + m[1][1] * y + m[1][2] * z,
        m[2][0] * x + m[2][1] * y + m[2][2] * z,
    )


def _posicoes_rest_bvh(juntas: list[_JuntaBVH]) -> list[tuple[float, float, float]]:
    pos: list[tuple[float, float, float]] = []
    for j in juntas:
        if j.pai is None:
            pos.append(j.offset)
        else:
            px, py, pz = pos[j.pai]
            pos.append((px + j.offset[0], py + j.offset[1], pz + j.offset[2]))
    return pos


def _detectar_matriz_base(
    pos_rest: list[tuple[float, float, float]], sem_por_junta: dict[int, str]
) -> tuple[Mat3, Quat]:
    """Detecta matriz ortogonal M in SO(3) (det=+1) levando BVH -> Canonico (+Z cima, +Y frente, +X dir)."""
    idx_por_sem = {sem: ji for ji, sem in sem_por_junta.items()}
    up_vec = (0.0, 1.0, 0.0)
    if "quadril" in idx_por_sem:
        p_q = pos_rest[idx_por_sem["quadril"]]
        for alvo in ("cabeca", "pescoco", "tronco", "coluna"):
            if alvo in idx_por_sem:
                p_t = pos_rest[idx_por_sem[alvo]]
                cand = (p_t[0] - p_q[0], p_t[1] - p_q[1], p_t[2] - p_q[2])
                if cand[0] ** 2 + cand[1] ** 2 + cand[2] ** 2 > 1e-6:
                    up_vec = cand
                    break

    esq_maior_x = True
    for esq, dir_ in (("braco_e", "braco_d"), ("perna_e", "perna_d"), ("pe_e", "pe_d")):
        if esq in idx_por_sem and dir_ in idx_por_sem:
            dx = pos_rest[idx_por_sem[esq]][0] - pos_rest[idx_por_sem[dir_]][0]
            if abs(dx) > 1e-5:
                esq_maior_x = dx > 0.0
                break

    if abs(up_vec[2]) > abs(up_vec[1]):
        m: Mat3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)) if not esq_maior_x else (
            (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)
        )
    else:
        m = ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)) if esq_maior_x else (
            (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)
        )
    return m, mat3_to_quat(m)


def _extrair_vetores_rest(
    juntas: list[_JuntaBVH],
    junta_distal_por_sem: dict[str, int],
    sem_por_junta: dict[int, str],
    m_base: Mat3,
) -> tuple[dict[str, list[float]], str]:
    vetores: dict[str, list[float]] = {}
    for sem, ji in junta_distal_por_sem.items():
        j = juntas[ji]
        off_filho: tuple[float, float, float] | None = None
        if j.filhos:
            escolhido: int | None = None
            for pref_sem in _FILHO_PREF.get(sem, ()):
                escolhido = next((fi for fi in j.filhos if sem_por_junta.get(fi) == pref_sem), None)
                if escolhido is not None:
                    break
            if escolhido is None:
                escolhido = next(
                    (fi for fi in j.filhos if PAI_SEMANTICO.get(sem_por_junta.get(fi, "")) == sem),
                    j.filhos[0],
                )
            off_filho = juntas[escolhido].offset
        elif j.end_site is not None:
            off_filho = j.end_site
        if off_filho is not None:
            vc = _mat3_vec(m_base, off_filho)
            ln = math.sqrt(vc[0] ** 2 + vc[1] ** 2 + vc[2] ** 2)
            if ln > 1e-6:
                vetores[sem] = [round(vc[0] / ln, 6), round(vc[1] / ln, 6), round(vc[2] / ln, 6)]

    thetas: list[float] = []
    for sem in ("braco_e", "braco_d"):
        v = vetores.get(sem)
        if v and (abs(v[0]) > 1e-5 or abs(v[2]) > 1e-5):
            thetas.append(math.degrees(math.atan2(abs(v[0]), -v[2])))
    if not thetas:
        pose_rest = "tpose"
    else:
        ang = sum(thetas) / len(thetas)
        pose_rest = "tpose" if ang >= 70.0 else ("apose_45" if ang >= 28.0 else "natural_14")
    return vetores, pose_rest


def _sanitizar_nome(bruto: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", bruto.strip().lower()).strip("_")
    return (f"clip_{s}" if s else "clip_mocap")[:128] if (not s or not s[0].isalpha()) else s[:128]


def ler_bvh(
    caminho: str | Path,
    *,
    nome: str | None = None,
    loop: bool = False,
    in_place: bool = True,
    faixa_s: Sequence[float] | None = None,
    licenca: str | dict = "CC0-1.0",
    escala_m: float | None = None,
) -> dict[str, Any]:
    """Le um arquivo `.bvh` e devolve um documento validado `forge3d/motion_clip@1`."""
    p = Path(caminho).expanduser()
    if not p.is_file():
        raise erro_spec(f"arquivo BVH nao encontrado: {p}", arquivo=str(p))

    licenca_ok = validar_licenca_animacao(licenca, extrator="bvh_reader")
    origem_sha = sha256_arquivo(p)
    juntas, frame_time, frames_raw = _parsear_bvh(p.read_text(encoding="utf-8", errors="replace"))

    sem_por_junta: dict[int, str] = {}
    junta_distal_por_sem: dict[str, int] = {}
    for ji, j in enumerate(juntas):
        sem = _mapear_semantico(j.nome)
        if sem is not None:
            sem_por_junta[ji] = sem
            junta_distal_por_sem[sem] = ji
    if not junta_distal_por_sem:
        raise erro_spec(f"nenhuma junta reconhecida no BVH ({p.name})", arquivo=str(p))

    pos_rest_bvh = _posicoes_rest_bvh(juntas)
    m_base, q_base = _detectar_matriz_base(pos_rest_bvh, sem_por_junta)
    q_base_inv = quat_conj(q_base)

    zs_canon: list[float] = []
    for ji, j in enumerate(juntas):
        zs_canon.append(_mat3_vec(m_base, pos_rest_bvh[ji])[2])
        if j.end_site is not None:
            tip = tuple(pos_rest_bvh[ji][k] + j.end_site[k] for k in range(3))
            zs_canon.append(_mat3_vec(m_base, tip)[2])
    h_raw = (max(zs_canon) - min(zs_canon)) if zs_canon else 1.7
    if escala_m is not None:
        escala = float(escala_m)
        if not math.isfinite(escala) or escala <= 0.0:
            raise erro_spec(f"escala_m invalida: {escala_m!r}")
    else:
        escala = 0.01 if h_raw > 5.0 else 1.0
    altura_m = round(max(0.05, h_raw * escala), 4)

    vetores_rest, pose_rest = _extrair_vetores_rest(juntas, junta_distal_por_sem, sem_por_junta, m_base)
    ossos_ord = [s for s in OSSOS_SEMANTICOS_CANONICOS if s in junta_distal_por_sem]
    presentes = set(ossos_ord)
    ancestral: dict[str, str | None] = {}
    for sem in ossos_ord:
        cur = PAI_SEMANTICO.get(sem)
        while cur is not None and cur not in presentes:
            cur = PAI_SEMANTICO.get(cur)
        ancestral[sem] = cur

    fps = round(1.0 / frame_time, 4)
    p0_raiz: tuple[float, float, float] | None = None
    frames_out: list[dict[str, Any]] = []
    for fi, vals in enumerate(frames_raw):
        q_world: list[Quat] = []
        root_pos = juntas[0].offset
        for ji, j in enumerate(juntas):
            q_loc = _IDENTIDADE
            px, py, pz = j.offset
            tem_pos = False
            for ci, canal in enumerate(j.canais):
                v = vals[j.canal_inicio + ci]
                cu = canal.upper()
                if cu == "XPOSITION":
                    px, tem_pos = v, True
                elif cu == "YPOSITION":
                    py, tem_pos = v, True
                elif cu == "ZPOSITION":
                    pz, tem_pos = v, True
                elif cu in ("XROTATION", "YROTATION", "ZROTATION"):
                    q_loc = quat_mul(q_loc, _quat_eixo(cu[0], v))
            q_loc = quat_norm(q_loc)
            if ji == 0 and tem_pos:
                root_pos = (px, py, pz)
            q_world.append(q_loc if j.pai is None else quat_norm(quat_mul(q_world[j.pai], q_loc)))

        d_arm = {
            sem: quat_norm(quat_mul(quat_mul(q_base, q_world[junta_distal_por_sem[sem]]), q_base_inv))
            for sem in ossos_ord
        }
        rotacoes: dict[str, list[float]] = {}
        for sem in ossos_ord:
            anc = ancestral[sem]
            q_delta = d_arm[sem] if anc is None else quat_norm(quat_mul(quat_conj(d_arm[anc]), d_arm[sem]))
            rotacoes[sem] = [round(c, 7) for c in q_delta]
        pos_c = _mat3_vec(m_base, root_pos)
        if p0_raiz is None:
            p0_raiz = pos_c
        desl = [round((pos_c[k] - p0_raiz[k]) * escala, 6) for k in range(3)]
        frames_out.append({"t_s": round(fi * frame_time, 6), "rotacoes_quat_wxyz": rotacoes, "deslocamento_raiz_m": desl})

    nome_final = str(nome).strip() if (nome and str(nome).strip()) else _sanitizar_nome(p.stem)
    doc: dict[str, Any] = {
        "schema": SCHEMA_MOTION_CLIP,
        "nome": nome_final,
        "espaco_coordenadas": {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"},
        "pose_rest_referencia": pose_rest,
        "fps": fps,
        "duracao_s": round(max((len(frames_out) - 1) * frame_time, frame_time), 6),
        "loop": bool(loop),
        "in_place": False,
        "ossos_semanticos": ossos_ord,
        "frames": frames_out,
        "confianca": {"media": 1.0, "minima": 1.0, "por_osso": {sem: 1.0 for sem in ossos_ord}},
        "proveniencia": {
            "origem_sha256": origem_sha,
            "extrator": "bvh_reader",
            "licenca": licenca_ok,
            "origem_arquivo": p.name,
        },
        "escala_altura_origem_m": altura_m,
    }
    if vetores_rest:
        doc["vetores_rest_referencia"] = vetores_rest
    return normalizar_clipe_mocap(doc, nome=nome_final, loop=bool(loop), in_place=bool(in_place), faixa_s=faixa_s)
