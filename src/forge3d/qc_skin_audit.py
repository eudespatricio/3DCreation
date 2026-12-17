"""Auditoria de simetria de rig, ossos degenerados e pesos espelhados para G6."""

from __future__ import annotations

import logging
import math
import re
import struct
from typing import Any

from .errors import ForgeError
from .qc_glb import _accessor, _aplicar_mat4, _mat4_identidade, _matrizes_mundo_nos
from .qc_glb_mat import _eh_int, _num_finito

__all__ = [
    "LIMIAR_ASSIMETRIA_PESOS_AVISO",
    "MIN_VERTICES_PAREADOS_ASSIMETRIA",
    "auditar_rig_glb",
    "espelhar_nome_osso",
]

logger = logging.getLogger(__name__)
MIN_VERTICES_PAREADOS_ASSIMETRIA = 20
LIMIAR_ASSIMETRIA_PESOS_AVISO = 0.15

_SUFIXOS_ESPELHO: tuple[tuple[str, str], ...] = (
    (".L", ".R"), (".R", ".L"), (".l", ".r"), (".r", ".l"),
    ("_L", "_R"), ("_R", "_L"), ("_l", "_r"), ("_r", "_l"),
    ("-L", "-R"), ("-R", "-L"), ("-l", "-r"), ("-r", "-l"),
)
_MAPA_LR = {"Left": "Right", "Right": "Left", "LEFT": "RIGHT", "RIGHT": "LEFT", "left": "right", "right": "left"}
_RE_LR = re.compile(
    r"(Left|Right|LEFT|RIGHT)(?=$|[^a-z])|(?<=^)(left|right)(?=$|[_.-])|(?<=[_.-])(left|right)(?=$|[_.-])"
)


def espelhar_nome_osso(nome: str) -> str | None:
    """Devolve o nome simetrico L/R preservando caixa, ou ``None`` para ossos centrais."""
    if not nome:
        return None
    for orig, dest in _SUFIXOS_ESPELHO:
        if nome.endswith(orig) and len(nome) > len(orig):
            return nome[: -len(orig)] + dest
    novo, n_sub = _RE_LR.subn(lambda m: _MAPA_LR[m.group(0)], nome, count=1)
    return novo if n_sub > 0 and novo != nome else None


def _vetor_unit(x: float, y: float, z: float) -> tuple[float, float, float] | None:
    n = math.sqrt(x * x + y * y + z * z)
    return (x / n, y / n, z / n) if n > 1e-9 else None


def _extrair_vertices_skinned(
    gltf: dict[str, Any], binario: bytes, nodes: list[Any], mundos: dict[int, list[float]],
    skin_obj: dict[str, Any], slot_nomes: dict[int, str],
) -> list[tuple[tuple[float, float, float], dict[str, float]]]:
    meshes, acessores = gltf.get("meshes"), gltf.get("accessors")
    if not isinstance(meshes, list) or not isinstance(acessores, list):
        return []
    instancias = [
        (mundos.get(idx_no, _mat4_identidade()), meshes[no["mesh"]])
        for idx_no, no in enumerate(nodes)
        if isinstance(no, dict) and _eh_int(no.get("mesh")) and 0 <= no["mesh"] < len(meshes) and isinstance(meshes[no["mesh"]], dict)
    ] or [(_mat4_identidade(), m) for m in meshes if isinstance(m, dict)]

    vistos: dict[tuple[float, float, float], dict[str, float]] = {}
    num_joints = len(skin_obj.get("joints") or []) if isinstance(skin_obj.get("joints"), list) else 0
    for mat_mundo, malha_obj in instancias:
        primitivas = malha_obj.get("primitives")
        if not isinstance(primitivas, list):
            continue
        for prim in primitivas:
            if not isinstance(prim, dict) or prim.get("mode", 4) != 4 or not isinstance(attrs := prim.get("attributes"), dict):
                continue
            p_idx, j_idx, w_idx = attrs.get("POSITION"), attrs.get("JOINTS_0"), attrs.get("WEIGHTS_0")
            if not (_eh_int(p_idx) and _eh_int(j_idx) and _eh_int(w_idx)):
                continue
            try:
                pos_raw, juntas, pesos = _accessor(gltf, binario, p_idx), _accessor(gltf, binario, j_idx), _accessor(gltf, binario, w_idx)
            except (ForgeError, KeyError, IndexError, OverflowError, TypeError, ValueError, struct.error) as exc:
                logger.debug("atributos skin ignorados em auditar_rig_glb: %s", exc)
                continue
            acc_w = acessores[w_idx] if 0 <= w_idx < len(acessores) and isinstance(acessores[w_idx], dict) else {}
            comp_w, norm_w = acc_w.get("componentType", 5126), bool(acc_w.get("normalized", False))
            esc_w = (1.0 / 255.0) if (norm_w and comp_w == 5121) else ((1.0 / 65535.0) if (norm_w and comp_w == 5123) else 1.0)
            for i in range(min(len(pos_raw), len(juntas), len(pesos))):
                if len(pos_raw[i]) < 3:
                    continue
                pw = _aplicar_mat4(mat_mundo, (float(pos_raw[i][0]), float(pos_raw[i][1]), float(pos_raw[i][2])))
                chave = (round(pw[0], 5), round(pw[1], 5), round(pw[2], 5))
                if chave in vistos:
                    continue
                mapa_w: dict[str, float] = {}
                soma_w = 0.0
                for jv, w_raw in zip(juntas[i], pesos[i]):
                    wv = float(w_raw) * esc_w
                    if wv > 1e-4 and _num_finito(jv) and 0 <= int(jv) < num_joints and (nome_o := slot_nomes.get(int(jv), "")):
                        mapa_w[nome_o] = mapa_w.get(nome_o, 0.0) + wv
                        soma_w += wv
                vistos[chave] = {k: v / soma_w for k, v in mapa_w.items()} if soma_w > 1e-6 else mapa_w
    return list(vistos.items())


def auditar_rig_glb(
    gltf: dict[str, Any], binario: bytes, *, tol_pos_m: float = 0.015, tol_peso: float = 0.20, max_verts_amostra: int = 2000
) -> dict[str, Any]:
    """Audita paridade L/R de ossos, ossos colapsados, roll e simetria de pesos."""
    vazio = {
        "avaliado": False, "ossos_sem_par": [], "ossos_comprimento_zero": [], "pares_roll_assimetrico": [],
        "vertices_pareados": 0, "vertices_assimetricos": 0, "frac_assimetria_pesos": 0.0, "avisos": [],
    }
    skins, nodes = gltf.get("skins"), gltf.get("nodes")
    if not isinstance(skins, list) or not skins or not isinstance(skins[0], dict) or not isinstance(nodes, list):
        return vazio
    joints_raw = skins[0].get("joints")
    if not isinstance(joints_raw, list) or not joints_raw:
        return vazio

    mundos = _matrizes_mundo_nos(gltf)
    joint_nodes: dict[str, int] = {}
    slot_nomes: dict[int, str] = {}
    joint_set: set[int] = set()
    for slot, n_idx in enumerate(joints_raw):
        if _eh_int(n_idx) and 0 <= n_idx < len(nodes) and isinstance(nodes[n_idx], dict):
            if nome := str(nodes[n_idx].get("name") or ""):
                joint_nodes[nome] = n_idx
                slot_nomes[slot] = nome
            joint_set.add(n_idx)
    if not joint_nodes:
        return vazio

    presentes = set(joint_nodes)
    ossos_sem_par: list[str] = []
    ossos_zero: list[str] = []
    pares_roll: list[str] = []
    pares_vistos: set[tuple[str, str]] = set()

    for nome in sorted(presentes):
        n_idx = joint_nodes[nome]
        mat = mundos.get(n_idx, _mat4_identidade())
        filhos_j = [f for f in (nodes[n_idx].get("children") or []) if _eh_int(f) and f in joint_set]
        if filhos_j:
            max_c = max(
                math.sqrt((mundos.get(f, _mat4_identidade())[3] - mat[3]) ** 2
                          + (mundos.get(f, _mat4_identidade())[7] - mat[7]) ** 2
                          + (mundos.get(f, _mat4_identidade())[11] - mat[11]) ** 2)
                for f in filhos_j
            )
            if max_c < 1e-5:
                ossos_zero.append(nome)
        par = espelhar_nome_osso(nome)
        if par is None:
            continue
        if par not in presentes:
            ossos_sem_par.append(nome)
            continue
        chave_par = (nome, par) if nome < par else (par, nome)
        if chave_par in pares_vistos:
            continue
        pares_vistos.add(chave_par)
        mat_p = mundos.get(joint_nodes[par], _mat4_identidade())
        uy_a, uz_a = _vetor_unit(mat[1], mat[5], mat[9]), _vetor_unit(mat[2], mat[6], mat[10])
        uy_b, uz_b = _vetor_unit(mat_p[1], mat_p[5], mat_p[9]), _vetor_unit(mat_p[2], mat_p[6], mat_p[10])
        if uy_a and uz_a and uy_b and uz_b:
            dot_y = -uy_a[0] * uy_b[0] + uy_a[1] * uy_b[1] + uy_a[2] * uy_b[2]
            dot_z = -uz_a[0] * uz_b[0] + uz_a[1] * uz_b[1] + uz_a[2] * uz_b[2]
            if dot_y > 0.7 and dot_z < 0.5:
                pares_roll.append(f"{chave_par[0]}/{chave_par[1]}")

    verts = _extrair_vertices_skinned(gltf, binario, nodes, mundos, skins[0], slot_nomes)
    esq = [(p, w) for p, w in verts if p[0] < -tol_pos_m]
    dir_v = [(p, w) for p, w in verts if p[0] > tol_pos_m]
    lim_esq = max(1, int(max_verts_amostra) // 2)
    if len(esq) > lim_esq:
        esq = [esq[int(k * len(esq) / lim_esq)] for k in range(lim_esq)]

    inv_c = 1.0 / max(tol_pos_m, 0.02)
    grade_dir: dict[tuple[int, int, int], list[int]] = {}
    for idx_d, (pd, _wd) in enumerate(dir_v):
        grade_dir.setdefault((math.floor(pd[0] * inv_c), math.floor(pd[1] * inv_c), math.floor(pd[2] * inv_c)), []).append(idx_d)

    tol2 = tol_pos_m * tol_pos_m
    pareados = assimetricos = 0
    for pe, we in esq:
        alvo = (-pe[0], pe[1], pe[2])
        gx, gy, gz = math.floor(alvo[0] * inv_c), math.floor(alvo[1] * inv_c), math.floor(alvo[2] * inv_c)
        melhor_d2, melhor_idx = tol2, -1
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for idx_d in grade_dir.get((gx + dx, gy + dy, gz + dz), ()):
                        pd = dir_v[idx_d][0]
                        d2 = (pd[0] - alvo[0]) ** 2 + (pd[1] - alvo[1]) ** 2 + (pd[2] - alvo[2]) ** 2
                        if d2 <= melhor_d2:
                            melhor_d2, melhor_idx = d2, idx_d
        if melhor_idx < 0:
            continue
        pareados += 2
        wd = dir_v[melhor_idx][1]
        we_esp: dict[str, float] = {}
        for osso_e, val_e in we.items():
            co = espelhar_nome_osso(osso_e) or osso_e
            we_esp[co] = we_esp.get(co, 0.0) + val_e
        if 0.5 * sum(abs(we_esp.get(k, 0.0) - wd.get(k, 0.0)) for k in (we_esp.keys() | wd.keys())) > tol_peso:
            assimetricos += 2

    frac_assim = round(assimetricos / pareados, 4) if pareados > 0 else 0.0
    avisos: list[str] = []
    if ossos_sem_par:
        avisos.append("ossos_sem_par")
    if ossos_zero:
        avisos.append("ossos_comprimento_zero")
    if pares_roll:
        avisos.append("eixos_roll_assimetrico")
    if pareados >= MIN_VERTICES_PAREADOS_ASSIMETRIA and frac_assim > LIMIAR_ASSIMETRIA_PESOS_AVISO:
        avisos.append("pesos_assimetricos")

    return {
        "avaliado": True,
        "ossos_sem_par": ossos_sem_par,
        "ossos_comprimento_zero": ossos_zero,
        "pares_roll_assimetrico": pares_roll,
        "vertices_pareados": pareados,
        "vertices_assimetricos": assimetricos,
        "frac_assimetria_pesos": frac_assim,
        "avisos": avisos,
    }
