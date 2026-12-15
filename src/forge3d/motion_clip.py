"""Formato intermediario canonico `forge3d/motion_clip@1` e matematica de retarget (CPU puro, D26).

Referencial canonico de armadura (mao direita):
  +X direita (.R), -X esquerda (.L), +Y frente, +Z cima.
Cada frame armazena `rotacoes_quat_wxyz[sem] = [w, x, y, z]` = delta parent-relative
em espaco canonico da armadura relativo a `pose_rest_referencia`.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import jsonschema

from . import paths, profiles
from .canonical import sha256_arquivo
from .errors import erro_input_tampered, erro_licenca, erro_spec

__all__ = [
    "EXTRATORES_BLOQUEADOS", "OSSOS_SEMANTICOS_CANONICOS", "PAI_SEMANTICO", "SCHEMA_MOTION_CLIP",
    "aplicar_in_place", "carregar_clipe_animacao_item", "carregar_motion_clip",
    "compor_deltas_armadura", "converter_para_clipe_pipeline", "mat3_to_quat",
    "normalizar_clipe_mocap", "quat_angle_rad", "quat_conj", "quat_from_two_vectors",
    "quat_mul", "quat_norm", "quat_slerp", "quat_to_mat3", "recortar_faixa",
    "salvar_motion_clip", "suavizar_one_euro_slerp", "validar_licenca_animacao",
    "validar_motion_clip", "vetores_rest_canonicos",
]

SCHEMA_MOTION_CLIP = "forge3d/motion_clip@1"

OSSOS_SEMANTICOS_CANONICOS: tuple[str, ...] = (
    "raiz", "quadril", "coluna", "tronco", "pescoco", "cabeca",
    "ombro_e", "braco_e", "antebraco_e", "mao_e",
    "ombro_d", "braco_d", "antebraco_d", "mao_d",
    "perna_e", "canela_e", "pe_e", "dedo_pe_e",
    "perna_d", "canela_d", "pe_d", "dedo_pe_d",
)

PAI_SEMANTICO: dict[str, str | None] = {
    "raiz": None, "quadril": "raiz", "coluna": "quadril", "tronco": "coluna",
    "pescoco": "tronco", "cabeca": "pescoco",
    "ombro_e": "tronco", "braco_e": "ombro_e", "antebraco_e": "braco_e", "mao_e": "antebraco_e",
    "ombro_d": "tronco", "braco_d": "ombro_d", "antebraco_d": "braco_d", "mao_d": "antebraco_d",
    "perna_e": "quadril", "canela_e": "perna_e", "pe_e": "canela_e", "dedo_pe_e": "pe_e",
    "perna_d": "quadril", "canela_d": "perna_d", "pe_d": "canela_d", "dedo_pe_d": "pe_d",
}

EXTRATORES_BLOQUEADOS: frozenset[str] = frozenset({
    "rtmw3d", "rtmpose3d", "cocktail14", "human3.6m", "human36m",
    "smpl", "smplx", "smpl-x", "gvhmr", "wham",
})

_RE_LICENCA_NC = re.compile(
    r"(?<![a-z0-9])(nc|non[-_ ]?commercial|research[-_ ]?only|academic[-_ ]?only|no[-_ ]?commercial)(?![a-z0-9])",
    re.IGNORECASE,
)
_SCHEMA_CACHE: dict[str, Any] | None = None
_IDENTIDADE = (1.0, 0.0, 0.0, 0.0)
Quat = tuple[float, float, float, float]
Mat3 = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


def _vec_norm(v: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z)
    return (0.0, 0.0, 0.0) if n < 1e-12 else (x / n, y / n, z / n)


def quat_norm(q: Sequence[float]) -> Quat:
    """Normaliza quaternion `[w, x, y, z]` para norma unitaria."""
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(w * w + x * x + y * y + z * z)
    return _IDENTIDADE if n < 1e-12 else (w / n, x / n, y / n, z / n)


def quat_mul(a: Sequence[float], b: Sequence[float]) -> Quat:
    """Produto de Hamilton `a * b` em convencao `[w, x, y, z]`."""
    aw, ax, ay, az = float(a[0]), float(a[1]), float(a[2]), float(a[3])
    bw, bx, by, bz = float(b[0]), float(b[1]), float(b[2]), float(b[3])
    return (
        aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw,
    )


def quat_conj(q: Sequence[float]) -> Quat:
    """Conjugado (inverso para quaternion unitario) `(w, -x, -y, -z)`."""
    return (float(q[0]), -float(q[1]), -float(q[2]), -float(q[3]))


def quat_slerp(a: Sequence[float], b: Sequence[float], t: float) -> Quat:
    """Interpolacao esferica alinhada no hemisferio mais curto."""
    qa, qb = quat_norm(a), quat_norm(b)
    dot = qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3]
    if dot < 0.0:
        qb = (-qb[0], -qb[1], -qb[2], -qb[3])
        dot = -dot
    u = max(0.0, min(1.0, float(t)))
    if dot > 0.9995:
        return quat_norm(tuple(qa[i] + u * (qb[i] - qa[i]) for i in range(4)))
    theta_0 = math.acos(max(-1.0, min(1.0, dot)))
    sin_0 = math.sin(theta_0)
    s0, s1 = math.sin((1.0 - u) * theta_0) / sin_0, math.sin(u * theta_0) / sin_0
    return quat_norm(tuple(s0 * qa[i] + s1 * qb[i] for i in range(4)))


def quat_angle_rad(a: Sequence[float], b: Sequence[float] | None = None) -> float:
    """Angulo geodesico em radianos (ate identidade se `b` for None, ou entre `a` e `b`)."""
    qa = quat_norm(a)
    if b is None:
        return 2.0 * math.acos(max(0.0, min(1.0, abs(qa[0]))))
    qb = quat_norm(b)
    dot = abs(qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3])
    return 2.0 * math.acos(max(0.0, min(1.0, dot)))


def quat_to_mat3(q: Sequence[float]) -> Mat3:
    """Converte quaternion unitario `[w, x, y, z]` em matriz 3x3 (row-major)."""
    w, x, y, z = quat_norm(q)
    xx, yy, zz, xy, xz, yz, wx, wy, wz = x * x, y * y, z * z, x * y, x * z, y * z, w * x, w * y, w * z
    return (
        (1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)),
        (2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)),
        (2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)),
    )


def mat3_to_quat(m: Sequence[Sequence[float]]) -> Quat:
    """Converte matriz 3x3 ortonormal em quaternion unitario `[w, x, y, z]` (Shepperd)."""
    m00, m01, m02 = float(m[0][0]), float(m[0][1]), float(m[0][2])
    m10, m11, m12 = float(m[1][0]), float(m[1][1]), float(m[1][2])
    m20, m21, m22 = float(m[2][0]), float(m[2][1]), float(m[2][2])
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        return quat_norm((0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s))
    if m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        return quat_norm(((m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s))
    if m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        return quat_norm(((m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s))
    s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
    return quat_norm(((m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s))


def quat_from_two_vectors(v_from: Sequence[float], v_to: Sequence[float]) -> Quat:
    """Menor rotacao (shortest-arc) levando direcao `v_from` para `v_to`."""
    u, v = _vec_norm(v_from), _vec_norm(v_to)
    if u == (0.0, 0.0, 0.0) or v == (0.0, 0.0, 0.0):
        return _IDENTIDADE
    dot = u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
    if dot > 1.0 - 1e-10:
        return _IDENTIDADE
    if dot < -1.0 + 1e-10:
        ortho = (1.0, 0.0, 0.0) if abs(u[0]) < 0.9 else (0.0, 1.0, 0.0)
        ax = _vec_norm((u[1] * ortho[2] - u[2] * ortho[1], u[2] * ortho[0] - u[0] * ortho[2], u[0] * ortho[1] - u[1] * ortho[0]))
        return (0.0, ax[0], ax[1], ax[2])
    return quat_norm((1.0 + dot, u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]))


def compor_deltas_armadura(rotacoes_frame: Mapping[str, Sequence[float]]) -> dict[str, Quat]:
    """Compoe deltas parent-relative em deltas globais `D_arm(s) = D_arm(pai(s)) * Delta_arm(s)`."""
    memo: dict[str, Quat] = {}

    def _resolver(osso: str, visitando: set[str]) -> Quat:
        if osso in memo:
            return memo[osso]
        delta = quat_norm(rotacoes_frame[osso]) if osso in rotacoes_frame else _IDENTIDADE
        pai = PAI_SEMANTICO.get(osso)
        if pai is None or pai in visitando:
            memo[osso] = delta
        else:
            visitando.add(osso)
            memo[osso] = quat_norm(quat_mul(_resolver(pai, visitando), delta))
            visitando.remove(osso)
        return memo[osso]

    for sem in (*OSSOS_SEMANTICOS_CANONICOS, *rotacoes_frame):
        _resolver(sem, set())
    return memo


def vetores_rest_canonicos(
    pose_rest: str, custom: Mapping[str, Sequence[float]] | None = None
) -> dict[str, tuple[float, float, float]]:
    """Devolve direcoes unitarias canonicas (+X dir, -X esq, +Y frente, +Z cima) para a pose rest."""
    angulos = {"tpose": 90.0, "apose_45": 45.0, "natural_14": 14.0, "custom": 45.0}
    if pose_rest not in angulos:
        raise erro_spec(f"pose_rest_referencia desconhecida: {pose_rest!r}", pose_rest=pose_rest)
    rad = math.radians(angulos[pose_rest])
    arm_l, arm_r = (-math.sin(rad), 0.0, -math.cos(rad)), (math.sin(rad), 0.0, -math.cos(rad))
    up, dn, fwd = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)
    base: dict[str, tuple[float, float, float]] = {
        "raiz": up, "quadril": up, "coluna": up, "tronco": up, "pescoco": up, "cabeca": up,
        "ombro_e": (-1.0, 0.0, 0.0), "braco_e": arm_l, "antebraco_e": arm_l, "mao_e": arm_l,
        "ombro_d": (1.0, 0.0, 0.0), "braco_d": arm_r, "antebraco_d": arm_r, "mao_d": arm_r,
        "perna_e": dn, "canela_e": dn, "pe_e": fwd, "dedo_pe_e": fwd,
        "perna_d": dn, "canela_d": dn, "pe_d": fwd, "dedo_pe_d": fwd,
    }
    if custom:
        for osso, vec in custom.items():
            if len(vec) == 3:
                u = _vec_norm(vec)
                if u != (0.0, 0.0, 0.0):
                    base[str(osso)] = u
    return base


def _texto_bloqueado(texto: str) -> str | None:
    low = texto.strip().lower()
    if not low:
        return None
    return next((b for b in EXTRATORES_BLOQUEADOS if b == low or re.search(rf"(?<![a-z0-9]){re.escape(b)}(?![a-z0-9])", low)), None)


def validar_licenca_animacao(licenca: str | dict | None, *, extrator: str | None = None) -> dict:
    """Enforce I7: bloqueia extratores/licencas nao comerciais com FORGE-E-LICENCA (exit 5)."""
    if extrator is not None and _texto_bloqueado(str(extrator)):
        raise erro_licenca(f"extrator de animacao bloqueado por I7: '{extrator}'", extrator=str(extrator), regra="I7")
    if licenca is None:
        raise erro_licenca("licenca de animacao ausente (I7)", regra="I7")
    if isinstance(licenca, str):
        modelo, notice = licenca.strip(), f"Licenca comercial de animacao: {licenca.strip()}"
    elif isinstance(licenca, dict):
        modelo = str(licenca.get("modelo") or "").strip()
        if licenca.get("uso_comercial") is not True:
            raise erro_licenca(
                f"animacao com uso_comercial={licenca.get('uso_comercial')!r} bloqueada por I7 ('{modelo}')",
                licenca=modelo, uso_comercial=licenca.get("uso_comercial"), regra="I7",
            )
        notice = str(licenca.get("notice") or f"Licenca comercial de animacao: {modelo}")
    else:
        raise erro_licenca(f"tipo invalido para licenca de animacao: {type(licenca).__name__}", regra="I7")
    if not modelo:
        raise erro_licenca("campo 'licenca.modelo' obrigatorio (I7)", regra="I7")
    if _texto_bloqueado(modelo) or _RE_LICENCA_NC.search(modelo):
        raise erro_licenca(f"licenca nao comercial bloqueada por I7: '{modelo}'", licenca=modelo, regra="I7")
    return {"modelo": modelo, "uso_comercial": True, "notice": notice}


def _verificar_sha256(p: Path, sha256_esperado: str | None, rotulo: str) -> None:
    if sha256_esperado is None:
        return
    esp = str(sha256_esperado).strip().removeprefix("sha256:").lower()
    real = sha256_arquivo(p).removeprefix("sha256:").lower()
    if real != esp:
        raise erro_input_tampered(
            f"{rotulo} adulterado ou divergente do hash: esperado {esp}, obtido {real}",
            origem=str(p), esperado=esp, obtido=real, regra="B22",
        )


def _schema_motion_clip() -> dict[str, Any]:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        arq = paths.raiz_dados() / "schemas" / "motion_clip.v1.schema.json"
        _SCHEMA_CACHE = json.loads(arq.read_text(encoding="utf-8"))
    return _SCHEMA_CACHE


def _checar_finito(valor: Any, campo: str) -> None:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if not math.isfinite(float(valor)):
            raise erro_spec(f"valor nao finito em motion_clip ({campo})", campo=campo)
    elif isinstance(valor, list):
        for i, elem in enumerate(valor):
            _checar_finito(elem, f"{campo}[{i}]")
    elif isinstance(valor, dict):
        for k, v in valor.items():
            _checar_finito(v, f"{campo}.{k}")


def validar_motion_clip(doc: dict) -> dict:
    """Valida documento contra `schemas/motion_clip.v1.schema.json` e finitude numerica."""
    if not isinstance(doc, dict):
        raise erro_spec("motion_clip precisa ser um objeto JSON")
    erros = sorted(
        jsonschema.Draft202012Validator(_schema_motion_clip()).iter_errors(doc),
        key=lambda e: list(e.path),
    )
    if erros:
        det = [{"campo": "/".join(str(p) for p in e.path) or "(raiz)", "mensagem": e.message} for e in erros[:10]]
        raise erro_spec(f"motion_clip invalido: {det[0]['campo']}: {det[0]['mensagem']}", erros=det, total=len(erros))
    _checar_finito(doc, "motion_clip")
    t_prev = -1.0
    for idx, frame in enumerate(doc["frames"]):
        t_s = float(frame["t_s"])
        if t_s < t_prev - 1e-9:
            raise erro_spec(f"frames[{idx}].t_s ({t_s}) fora de ordem monotonica (< {t_prev})", frame=idx)
        t_prev = t_s
        for osso, q in frame["rotacoes_quat_wxyz"].items():
            if math.sqrt(sum(float(c) * float(c) for c in q)) < 1e-6:
                raise erro_spec(f"quaternion degenerado em frames[{idx}].rotacoes_quat_wxyz.{osso}", frame=idx, osso=osso)
    return doc


def carregar_motion_clip(caminho: str | Path, *, sha256_esperado: str | None = None) -> dict:
    """Carrega, verifica sha256 (B22), valida schema e aplica portao I7 de licenca."""
    p = Path(caminho).expanduser()
    if not p.is_file():
        raise erro_spec(f"motion_clip nao encontrado: {p}", arquivo=str(p))
    _verificar_sha256(p, sha256_esperado, "motion_clip")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise erro_spec(f"motion_clip ilegivel ({p}): {exc}", arquivo=str(p)) from exc
    validar_motion_clip(doc)
    prov = doc["proveniencia"]
    validar_licenca_animacao(prov["licenca"], extrator=prov.get("extrator"))
    return doc


def salvar_motion_clip(clip: dict, destino: str | Path) -> Path:
    """Valida e grava `motion_clip@1` de forma atomica."""
    validar_motion_clip(clip)
    dest = Path(destino).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_text(json.dumps(clip, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return dest


def recortar_faixa(clip: dict, faixa_s: Sequence[float]) -> dict:
    """Recorta o clipe ao intervalo `[inicio_s, fim_s]`, rebasa `t_s` para `0.0` e atualiza `duracao_s`."""
    if len(faixa_s) != 2:
        raise erro_spec("faixa_s exige exatamente 2 numeros [inicio_s, fim_s]", faixa_s=list(faixa_s))
    ini, fim = float(faixa_s[0]), float(faixa_s[1])
    if not (math.isfinite(ini) and math.isfinite(fim)) or ini < 0.0 or fim <= ini:
        raise erro_spec(f"faixa_s invalida: [{ini}, {fim}] (exige 0 <= inicio < fim)", faixa_s=[ini, fim])
    novo = copy.deepcopy(clip)
    sel = [f for f in novo["frames"] if (ini - 1e-4) <= float(f["t_s"]) <= (fim + 1e-4)]
    if not sel:
        raise erro_spec(f"nenhum frame encontrado na faixa [{ini}, {fim}]s", faixa_s=[ini, fim])
    t0 = float(sel[0]["t_s"])
    for f in sel:
        f["t_s"] = round(max(0.0, float(f["t_s"]) - t0), 6)
    novo["frames"] = sel
    novo["duracao_s"] = round(max(float(sel[-1]["t_s"]), 1.0 / float(novo["fps"])), 6)
    novo.setdefault("proveniencia", {})["faixa_s"] = [ini, fim]
    return novo


def aplicar_in_place(clip: dict, *, preservar_z: bool = True) -> dict:
    """Remove deslocamento horizontal XY da raiz, preservando bob vertical Z por padrao."""
    novo = copy.deepcopy(clip)
    novo["in_place"] = True
    for f in novo["frames"]:
        f["deslocamento_raiz_m"] = [0.0, 0.0, float(f["deslocamento_raiz_m"][2]) if preservar_z else 0.0]
    return novo


def _one_euro_alpha(cutoff: float, dt: float) -> float:
    return 1.0 / (1.0 + (1.0 / (2.0 * math.pi * max(1e-6, cutoff))) / max(1e-6, dt))


def suavizar_one_euro_slerp(
    clip: dict, *, min_cutoff: float = 1.5, beta: float = 0.05, d_cutoff: float = 1.0
) -> dict:
    """Filtro One-Euro com SLERP alinhado por hemisferio em quaternions e One-Euro na raiz."""
    novo = copy.deepcopy(clip)
    frames = novo["frames"]
    if len(frames) < 2:
        return novo
    dt_padrao = 1.0 / max(1e-3, float(novo["fps"]))
    r_hat, dr_hat = [float(v) for v in frames[0]["deslocamento_raiz_m"]], [0.0, 0.0, 0.0]
    q_estado: dict[str, tuple[Quat, float]] = {}
    for osso, q in frames[0]["rotacoes_quat_wxyz"].items():
        qn = quat_norm(q)
        frames[0]["rotacoes_quat_wxyz"][osso], q_estado[osso] = [round(c, 7) for c in qn], (qn, 0.0)
    t_prev = float(frames[0]["t_s"])
    for f in frames[1:]:
        t_cur = float(f["t_s"])
        dt = (t_cur - t_prev) if (t_cur - t_prev) > 1e-6 else dt_padrao
        t_prev, a_d = t_cur, _one_euro_alpha(d_cutoff, dt)
        r_in = [float(v) for v in f["deslocamento_raiz_m"]]
        for ax in range(3):
            dr_hat[ax] += a_d * (((r_in[ax] - r_hat[ax]) / dt) - dr_hat[ax])
            r_hat[ax] += _one_euro_alpha(min_cutoff + beta * abs(dr_hat[ax]), dt) * (r_in[ax] - r_hat[ax])
        f["deslocamento_raiz_m"] = [round(v, 6) for v in r_hat]
        for osso, q_raw in list(f["rotacoes_quat_wxyz"].items()):
            q_in = quat_norm(q_raw)
            if osso not in q_estado:
                q_estado[osso], f["rotacoes_quat_wxyz"][osso] = (q_in, 0.0), [round(c, 7) for c in q_in]
                continue
            q_prev, v_prev = q_estado[osso]
            if sum(q_prev[i] * q_in[i] for i in range(4)) < 0.0:
                q_in = (-q_in[0], -q_in[1], -q_in[2], -q_in[3])
            v_hat = v_prev + a_d * ((quat_angle_rad(q_prev, q_in) / dt) - v_prev)
            q_new = quat_slerp(q_prev, q_in, _one_euro_alpha(min_cutoff + beta * abs(v_hat), dt))
            if sum(q_prev[i] * q_new[i] for i in range(4)) < 0.0:
                q_new = (-q_new[0], -q_new[1], -q_new[2], -q_new[3])
            q_estado[osso], f["rotacoes_quat_wxyz"][osso] = (q_new, v_hat), [round(c, 7) for c in q_new]
    return novo


def _garantir_continuidade_hemisferio(clip: dict) -> None:
    anterior: dict[str, Quat] = {}
    for f in clip["frames"]:
        for osso, q_raw in list(f["rotacoes_quat_wxyz"].items()):
            q = quat_norm(q_raw)
            if osso in anterior and sum(anterior[osso][i] * q[i] for i in range(4)) < 0.0:
                q = (-q[0], -q[1], -q[2], -q[3])
            anterior[osso] = q
            f["rotacoes_quat_wxyz"][osso] = [round(c, 7) for c in q]


def normalizar_clipe_mocap(
    clip: dict, *, nome: str | None = None, loop: bool | None = None,
    in_place: bool | None = None, faixa_s: Sequence[float] | None = None, suavizar: bool = False,
) -> dict:
    """Aplica recorte, in_place, suavizacao opcional, overrides e valida `motion_clip@1`."""
    novo = recortar_faixa(clip, faixa_s) if faixa_s is not None else copy.deepcopy(clip)
    if in_place is True:
        novo = aplicar_in_place(novo, preservar_z=True)
    elif in_place is False:
        novo["in_place"] = False
    if suavizar:
        novo = suavizar_one_euro_slerp(novo)
    if nome is not None and str(nome).strip():
        novo["nome"] = str(nome).strip()
    if loop is not None:
        novo["loop"] = bool(loop)
    _garantir_continuidade_hemisferio(novo)
    return validar_motion_clip(novo)


def converter_para_clipe_pipeline(
    clip: dict, perfil: dict, esqueleto: str, *, origem_animacao: str = "motion_clip"
) -> dict:
    """Empacota `motion_clip@1` no formato de clipe consumido por Blender/Roblox/QC."""
    validar_motion_clip(clip)
    mapa = profiles.retarget(perfil, esqueleto)
    ossos = sorted({mapa[sem] for sem in clip["ossos_semanticos"] if sem in mapa})
    fps = float(clip["fps"])
    chaves = [
        {
            "frame": 1 + int(round(float(f["t_s"]) * fps)), "segundos": round(float(f["t_s"]), 4),
            "deslocamento_raiz_m": [float(v) for v in f["deslocamento_raiz_m"]],
            "poses": [{"osso": mapa[s], "semantico": s, "quat_wxyz": list(q)} for s, q in f["rotacoes_quat_wxyz"].items() if s in mapa],
        }
        for f in clip["frames"]
    ]
    return {
        "nome": str(clip["nome"]), "fps": fps, "duracao_s": float(clip["duracao_s"]),
        "loop": bool(clip["loop"]), "in_place": bool(clip["in_place"]), "eh_mocap": True,
        "origem_animacao": str(origem_animacao), "motion_clip": copy.deepcopy(clip),
        "ossos": ossos, "chaves": chaves,
    }


def carregar_clipe_animacao_item(entry: Mapping[str, Any], perfil: dict, esqueleto: str) -> dict:
    """Carrega entrada `animacoes[]` (`bvh` ou `motion_clip`) e converte para clipe de pipeline."""
    formato = str(entry.get("formato") or "motion_clip").strip().lower()
    origem = str(entry.get("origem") or "").strip()
    if not origem:
        raise erro_spec(f"animacao '{entry.get('nome', '?')}' formato '{formato}' exige 'origem'", formato=formato)
    sha_esp = str(entry["sha256"]) if entry.get("sha256") else None
    nome = str(entry["nome"]).strip() if entry.get("nome") else None
    faixa_s = entry.get("faixa_s")

    if formato == "bvh":
        p = Path(origem).expanduser()
        if not p.is_file():
            raise erro_spec(f"arquivo BVH nao encontrado: {p}", arquivo=str(p))
        _verificar_sha256(p, sha_esp, "arquivo BVH")
        from . import bvh_reader

        clip = bvh_reader.ler_bvh(
            p, nome=nome, loop=bool(entry.get("loop", False)),
            in_place=bool(entry.get("in_place", True)), faixa_s=faixa_s, licenca=entry.get("licenca") or "CC0-1.0",
        )
        return converter_para_clipe_pipeline(clip, perfil, esqueleto, origem_animacao="bvh")

    if formato == "motion_clip":
        clip = carregar_motion_clip(origem, sha256_esperado=sha_esp)
        if entry.get("licenca") is not None:
            validar_licenca_animacao(entry["licenca"], extrator=clip["proveniencia"].get("extrator"))
        clip = normalizar_clipe_mocap(
            clip, nome=nome, loop=entry.get("loop") if "loop" in entry else None,
            in_place=entry.get("in_place") if "in_place" in entry else None, faixa_s=faixa_s,
        )
        return converter_para_clipe_pipeline(clip, perfil, esqueleto, origem_animacao="motion_clip")

    raise erro_spec(f"formato de animacao mocap nao suportado: {formato!r}", formato=formato)
