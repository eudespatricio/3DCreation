"""Smart-Fit anatomico e filtragem de ossos L/R para armaduras (camada L1/L2)."""

from __future__ import annotations

import os
import sys
from typing import Any, Sequence

if __package__:
    from .smart_fit_casca import desencruzar_casca_dupla, fechar_cava_dorsal_bvh
    from .smart_fit_contato import (
        HAS_BPY, Vector, _aplicar_identidade_peca, _bvh_mundo, _exigir_bpy,
        _ilha_indices_bmesh, _limites_corpo_e_rig, _limpar_topologia_smart_fit,
    )
    from .smart_fit_elmo import _percentil
    from .smart_fit_pares import (
        medir_colisoes_corpo_bvh, resolver_colisoes_malha_bvh, separar_ponte_e_sombra_lr,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from smart_fit_casca import desencruzar_casca_dupla, fechar_cava_dorsal_bvh
    from smart_fit_contato import (
        HAS_BPY, Vector, _aplicar_identidade_peca, _bvh_mundo, _exigir_bpy,
        _ilha_indices_bmesh, _limites_corpo_e_rig, _limpar_topologia_smart_fit,
    )
    from smart_fit_elmo import _percentil
    from smart_fit_pares import (
        medir_colisoes_corpo_bvh, resolver_colisoes_malha_bvh, separar_ponte_e_sombra_lr,
    )

__all__ = [
    "HAS_BPY", "ossos_permitidos_parte", "sign_lado_esquerdo_rig", "filtrar_pares_lado_lr",
    "posicionar_peitoral_anatomico", "posicionar_calcas_anatomico",
    "posicionar_botas_anatomico", "posicionar_luvas_anatomico",
]

_RAIZES_IGNORADAS = {"Root", "HumanoidRootPart"}
_DEDOS_BASES = ("Thumb", "Index", "Middle", "Ring", "Little")
_DEDOS_AA = {f"{d}{n}.{s}" for d in _DEDOS_BASES for n in ("1", "2", "3") for s in ("L", "R")}
_DEDOS_PFX = tuple(f"{d}{n}.{s}" for d in _DEDOS_BASES for n in ("1", "2", "3") for s in ("L", "R")) + tuple(
    f"{lr}{p}{d}" for lr in ("Left", "Right") for p in ("", "Hand") for d in _DEDOS_BASES
)
_PARTES_FILTRO_LR = ("ombreiras", "calcas", "botas", "luvas")
_OSSOS_PARTE_BASE: dict[str, set[str]] = {
    "capa": {"Cape", "Chest", "Spine", "Spine1", "UpperTorso", "Neck"},
    "ombreiras": {"UpperArm.L", "UpperArm.R", "Shoulder.L", "Shoulder.R", "Chest", "Spine", "Spine1", "UpperTorso", "LeftUpperArm", "RightUpperArm"},
    "peitoral": {"Hips", "Spine", "Spine1", "Chest", "Neck", "Shoulder.L", "Shoulder.R", "UpperTorso", "LowerTorso"},
    "calcas": {"Hips", "LowerTorso", "UpperLeg.L", "UpperLeg.R", "LowerLeg.L", "LowerLeg.R", "LeftUpperLeg", "RightUpperLeg", "LeftLowerLeg", "RightLowerLeg"},
    "botas": {"LowerLeg.L", "LowerLeg.R", "Foot.L", "Foot.R", "Toe.L", "Toe.R", "LeftLowerLeg", "RightLowerLeg", "LeftFoot", "RightFoot"},
    "luvas": {"LowerArm.L", "LowerArm.R", "Hand.L", "Hand.R", "LeftLowerArm", "RightLowerArm", "LeftHand", "RightHand"},
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _mediana(vals: Sequence[float], padrao: float = 0.0) -> float:
    return _percentil(sorted(float(v) for v in vals), 0.5) if vals else float(padrao)


def _eh_osso_dedo(nome: str) -> bool:
    return nome in _DEDOS_AA or nome.startswith(_DEDOS_PFX)


def ossos_permitidos_parte(parte: str, bones_rig: set[str]) -> set[str]:
    """Retorna subconjunto de ossos validos do rig para a ``parte`` informada."""
    p = "calcas" if str(parte or "").strip().lower() == "calças" else str(parte or "").strip().lower()
    cand = set(_OSSOS_PARTE_BASE.get(p, ()))
    if p == "luvas":
        cand |= {b for b in bones_rig if _eh_osso_dedo(b)}
    permitidos = set(bones_rig) & cand if cand else set()
    return permitidos if permitidos else (set(bones_rig) - _RAIZES_IGNORADAS)


def _bone_world_pos(rig_obj, bone, *, tail: bool = False):
    p = bone.tail_local if tail else bone.head_local
    mw = getattr(rig_obj, "matrix_world", None)
    return (mw @ p) if mw is not None else p


def _get_bone(rig_obj, *nomes: str):
    if rig_obj is None or getattr(rig_obj, "type", "ARMATURE") != "ARMATURE":
        return None
    data = getattr(rig_obj, "data", None)
    bones = getattr(data, "bones", None) if data is not None else None
    if bones is None:
        return None
    for nome in nomes:
        if (b := bones.get(nome)) is not None:
            return b
    return None


def sign_lado_esquerdo_rig(rig_obj) -> float:
    """Deriva dinamicamente o sinal X do lado esquerdo (``.L`` / ``Left``) no rig (padrao ``-1.0``)."""
    bones = getattr(getattr(rig_obj, "data", None), "bones", None)
    if bones is None:
        return -1.0
    por_nome = {str(k): b for k, b in bones.items()} if isinstance(bones, dict) else {getattr(b, "name", ""): b for b in bones if getattr(b, "name", None)}
    pares: list[tuple[str, str]] = [
        ("UpperLeg.L", "UpperLeg.R"), ("LowerLeg.L", "LowerLeg.R"), ("UpperArm.L", "UpperArm.R"),
        ("LeftUpperLeg", "RightUpperLeg"), ("LeftLowerLeg", "RightLowerLeg"), ("LeftUpperArm", "RightUpperArm"),
    ]
    for nome in list(por_nome):
        rn = f"{nome[:-2]}.R" if nome.endswith(".L") else (f"Right{nome[4:]}" if nome.startswith("Left") else "")
        if rn and rn in por_nome:
            pares.append((nome, rn))
    for ln, rn in pares:
        if (bl := por_nome.get(ln)) is not None and (br := por_nome.get(rn)) is not None:
            lx, rx = float(_bone_world_pos(rig_obj, bl).x), float(_bone_world_pos(rig_obj, br).x)
            if abs(lx - rx) > 1e-5:
                return -1.0 if lx < rx else 1.0
    return -1.0


def filtrar_pares_lado_lr(
    parte: str, vx: float, cx: float, pares: Sequence[tuple[Any, ...]], sign_l: float = -1.0,
) -> list[tuple[Any, ...]]:
    """Remove pesos ou ossos do lado oposto para pecas bilaterais fora da linha media."""
    p_norm = "calcas" if str(parte or "").strip().lower() == "calças" else str(parte or "").strip().lower()
    if p_norm not in _PARTES_FILTRO_LR:
        return list(pares)
    dx_signed = (float(vx) - float(cx)) * float(sign_l)
    if dx_signed > 0.02:
        return [item for item in pares if not (str(item[0]).endswith(".R") or str(item[0]).startswith("Right"))]
    if dx_signed < -0.02:
        return [item for item in pares if not (str(item[0]).endswith(".L") or str(item[0]).startswith("Left"))]
    return list(pares)


def _push_outside_body(
    peca_obj, corpo_obj, folga_m: float, max_step: float = 0.025,
    floor_z: float | None = None, vert_indices: Sequence[int] | None = None,
) -> int:
    """Empurra vertices penetrantes preservando espessura e eliminando colisoes triangulo-triangulo."""
    return resolver_colisoes_malha_bvh(
        peca_obj, corpo_obj, max(float(folga_m), 0.0), max_step=min(max(float(max_step), 1e-4), 0.022),
        floor_z=floor_z, vert_indices=vert_indices, max_iters=10, warmup_iters=5,
    )


def _dividir_ilhas_lr(peca_obj, sign_l: float = -1.0) -> tuple[list[int], list[int]]:
    """Separa indices de vertices em lados esquerdo (L) e direito (R) preservando ilhas."""
    verts = peca_obj.data.vertices
    if not verts:
        return [], []
    mid_x = _mediana([float(v.co.x) for v in verts])
    ilhas = _ilha_indices_bmesh(peca_obj)
    sig = max(12, int(0.05 * len(verts)))
    sig_ilhas, tiny_ilhas = [i for i in ilhas if len(i) >= sig], [i for i in ilhas if len(i) < sig]
    if len(sig_ilhas) >= 2:
        info_sig = sorted(((sum(float(verts[i].co.x) for i in i2) / float(len(i2)), i2) for i2 in sig_ilhas), key=lambda x: x[0] * float(sign_l), reverse=True)
        if len(info_sig) == 2:
            lado_l, lado_r = list(info_sig[0][1]), list(info_sig[1][1])
        else:
            lado_l = [i for cx_i, i2 in info_sig if (cx_i - mid_x) * float(sign_l) >= 0.0 for i in i2]
            lado_r = [i for cx_i, i2 in info_sig if (cx_i - mid_x) * float(sign_l) < 0.0 for i in i2]
            if not lado_l or not lado_r:
                meio = len(info_sig) // 2
                lado_l, lado_r = [i for _c, i2 in info_sig[:meio] for i in i2], [i for _c, i2 in info_sig[meio:] for i in i2]
        c_l, c_r = sum(float(verts[i].co.x) for i in lado_l) / float(len(lado_l)), sum(float(verts[i].co.x) for i in lado_r) / float(len(lado_r))
        for ilh in tiny_ilhas:
            cx_t = sum(float(verts[i].co.x) for i in ilh) / float(len(ilh))
            (lado_l if abs(cx_t - c_l) <= abs(cx_t - c_r) else lado_r).extend(ilh)
        return lado_l, lado_r
    return ([v.index for v in verts if (float(v.co.x) - mid_x) * float(sign_l) >= 0.0], [v.index for v in verts if (float(v.co.x) - mid_x) * float(sign_l) < 0.0])


def _limites_banda_xy(pts: Sequence[Any], q_lo: float = 0.02, q_hi: float = 0.98) -> tuple[float, float, float, float]:
    xs, ys = sorted(float(p.x) for p in pts), sorted(float(p.y) for p in pts)
    return _percentil(xs, q_lo), _percentil(xs, q_hi), _percentil(ys, q_lo), _percentil(ys, q_hi)


def _suavizar_curva(vals: Sequence[float], peso: float = 0.15) -> list[float]:
    n = len(vals)
    return [peso * vals[max(0, i - 1)] + (1.0 - 2.0 * peso) * vals[i] + peso * vals[min(n - 1, i + 1)] for i in range(n)]


def _medir_envelope_xy(pts: Sequence[Any], q_lo: float = 0.05, q_hi: float = 0.95) -> tuple[float, float, float, float]:
    x0, x1, y0, y1 = _limites_banda_xy(pts, q_lo, q_hi)
    return max(x1 - x0, 1e-4), max(y1 - y0, 1e-4), 0.5 * (x0 + x1), 0.5 * (y0 + y1)


def _medir_peca_pctl(verts: Sequence[Any], q_lo: float = 0.02, q_hi: float = 0.98) -> tuple[float, float, float, float, float, float, float]:
    xs, ys, zs = sorted(float(v.co.x) for v in verts), sorted(float(v.co.y) for v in verts), [float(v.co.z) for v in verts]
    x0, x1, y0, y1, z0, z1 = _percentil(xs, q_lo), _percentil(xs, q_hi), _percentil(ys, q_lo), _percentil(ys, q_hi), min(zs), max(zs)
    return max(x1 - x0, 0.5 * (xs[-1] - xs[0]), 1e-4), max(y1 - y0, 0.5 * (ys[-1] - ys[0]), 1e-4), max(z1 - z0, 1e-4), 0.5 * (x0 + x1), 0.5 * (y0 + y1), z0, z1


def _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m: float):
    _exigir_bpy()
    if peca_obj is None or corpo_obj is None or not peca_obj.data.vertices or not corpo_obj.data.vertices:
        return None
    _aplicar_identidade_peca(peca_obj)
    return _limites_corpo_e_rig(corpo_obj, rig_obj=rig_obj), sign_lado_esquerdo_rig(rig_obj), max(float(folga_m), 0.002)


def _pre_ajuste_afim_xy(peca_obj, corpo_obj, folga_eff: float, *, bipartido_z: float | None = None) -> None:
    """Centraliza e infla uniformemente em XY antes do push local para evitar distorcao UV."""
    verts = peca_obj.data.vertices
    if not verts or not corpo_obj.data.vertices:
        return
    idxs = range(0, len(verts), max(1, len(verts) // 1500))
    mw, mw_inv = peca_obj.matrix_world, peca_obj.matrix_world.inverted_safe()
    bvh_c, bm_c = _bvh_mundo(corpo_obj)
    cum_scale = 1.0
    try:
        for _ in range(6):
            pws = [mw @ verts[i].co for i in idxs]
            wx = wy = wtot = pen = 0.0
            for pw in pws:
                loc, norm, _f, _d = bvh_c.find_nearest(pw)
                if loc is not None and norm is not None and (sd := float((pw - loc).dot(norm))) < folga_eff:
                    w = folga_eff - sd
                    wx += w * norm.x
                    wy += w * norm.y
                    wtot += w
                    pen += 1
            if (pen / max(len(pws), 1)) <= 0.06 or wtot <= 1e-9:
                break
            dx, dy = _clamp(0.5 * wx / wtot, -0.025, 0.025), _clamp(0.5 * wy / wtot, -0.025, 0.025)
            if dx * dx + dy * dy > 1e-10:
                for v in verts:
                    pw = mw @ v.co
                    v.co = mw_inv @ Vector((pw.x + dx, pw.y + dy, pw.z))
                pws = [mw @ verts[i].co for i in idxs]
            pen2 = sum(1 for pw in pws if (res := bvh_c.find_nearest(pw))[0] is not None and float((pw - res[0]).dot(res[1])) < folga_eff)
            if (pen2 / max(len(pws), 1)) > 0.08 and cum_scale < 1.24:
                pcx, pcy = 0.5 * (min(p.x for p in pws) + max(p.x for p in pws)), 0.5 * (min(p.y for p in pws) + max(p.y for p in pws))
                c_l, c_r = pcx, pcx
                if bipartido_z is not None:
                    lx = [p.x for p in pws if p.z < bipartido_z and p.x < pcx]
                    rx = [p.x for p in pws if p.z < bipartido_z and p.x >= pcx]
                    c_l = (sum(lx) / float(len(lx))) if lx else pcx
                    c_r = (sum(rx) / float(len(rx))) if rx else pcx
                span_lr = max(abs(c_r - c_l), 0.03)
                for v in verts:
                    pw = mw @ v.co
                    wb = _clamp((float(bipartido_z) + 0.04 - pw.z) / 0.06, 0.0, 1.0) if bipartido_z is not None else 0.0
                    wx = _clamp(abs(pw.x - pcx) / max(0.35 * span_lr, 0.03), 0.0, 1.0)
                    sx_m = wx * wx * (3.0 - 2.0 * wx)
                    ax = pcx + wb * sx_m * ((c_l if pw.x < pcx else c_r) - pcx)
                    v.co = mw_inv @ Vector((ax + (pw.x - ax) * 1.045, pcy + (pw.y - pcy) * 1.045, pw.z))
                cum_scale *= 1.045
        peca_obj.data.update()
    finally:
        bm_c.free()


def _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff: float, *, floor_z: float | None = None) -> tuple[int, int, int, float, float]:
    col_tri, pen_v, min_sd, dist_final = medir_colisoes_corpo_bvh(peca_obj, corpo_obj, floor_z=floor_z)
    emp = 0
    if col_tri > 0 or pen_v > 0 or (floor_z is None and min_sd < folga_eff - 0.0005):
        emp = resolver_colisoes_malha_bvh(peca_obj, corpo_obj, folga_eff, max_step=0.022, floor_z=floor_z)
        col_tri, pen_v, min_sd, dist_final = medir_colisoes_corpo_bvh(peca_obj, corpo_obj, floor_z=floor_z)
    return emp, col_tri, pen_v, min_sd, dist_final


def _finalizar_armadura(peca_obj, corpo_obj, folga_eff: float, metodo: str, *, floor_z: float | None = None, desencruzar: bool = True, **extras: Any) -> dict[str, Any]:
    peca_obj.data.update()
    empurrados = _push_outside_body(peca_obj, corpo_obj, folga_eff, floor_z=floor_z)
    nao_manifold = _limpar_topologia_smart_fit(peca_obj)
    emp1, col_tri, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff, floor_z=floor_z)
    empurrados += emp1
    if desencruzar and col_tri == 0 and pen_v == 0 and (mv := desencruzar_casca_dupla(peca_obj, corpo_obj, floor_z=floor_z)) > 0:
        emp2, col_tri, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff, floor_z=floor_z)
        empurrados += mv + emp2
    return {
        "aplicado": True, "metodo": metodo, "folga_m": float(folga_eff),
        "empurrados": int(empurrados), "nao_manifold": int(nao_manifold),
        "distancia_min_m": round(float(dist_final), 6),
        "signed_dist_min_m": round(float(min_sd), 6),
        "colisoes_tri": int(col_tri), "penetracoes_verts": int(pen_v), **extras,
    }


def _altura_peitoral_ombro(rig_obj, c_verts: Sequence[Any], info: dict[str, Any], folga_eff: float) -> tuple[float, float, float]:
    s_corpo, cx, hip_z, sh_z = info["s_corpo"], info["cx"], info["hip_z"], info["sh_z"]
    sh_half = max(abs(info["sh_x_l"] - cx), abs(info["sh_x_r"] - cx))
    spine_b, neck_b = _get_bone(rig_obj, "Spine", "LowerTorso"), _get_bone(rig_obj, "Neck")
    sh_l_b, sh_r_b = _get_bone(rig_obj, "Shoulder.L", "LeftShoulder"), _get_bone(rig_obj, "Shoulder.R", "RightShoulder")
    sh_y = 0.5 * (float(_bone_world_pos(rig_obj, sh_l_b).y) + float(_bone_world_pos(rig_obj, sh_r_b).y)) if (sh_l_b and sh_r_b) else info["cy"]
    nk_h = float(_bone_world_pos(rig_obj, neck_b).z) if neck_b is not None else (sh_z + 0.01 * s_corpo)
    nk_t = float(_bone_world_pos(rig_obj, neck_b, tail=True).z) if neck_b is not None else (sh_z + 0.11 * s_corpo)
    sh_ridge = sorted(
        v.z for v in c_verts
        if 0.58 * sh_half <= abs(v.x - cx) <= 0.80 * sh_half and (sh_z - 0.02 * s_corpo) <= v.z <= (nk_t + 0.01 * s_corpo) and v.y >= sh_y - 0.065 * s_corpo
    )
    sh_top = _percentil(sh_ridge, 0.95) if len(sh_ridge) >= 4 else (nk_h + 0.065 * s_corpo)
    spine_z = float(_bone_world_pos(rig_obj, spine_b).z) if spine_b is not None else (hip_z + 0.04 * s_corpo)
    z_bot = max(hip_z + 0.050 * s_corpo, spine_z + 0.032 * s_corpo)
    lo_z = max(nk_h + 0.020 * s_corpo, sh_z + 0.040 * s_corpo)
    z_top = max(_clamp(sh_top + folga_eff + 0.014 * s_corpo, lo_z, max(lo_z, nk_t + 0.010 * s_corpo)), z_bot + 0.16 * s_corpo)
    return z_bot, z_top, sh_half


def posicionar_peitoral_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.010) -> dict[str, Any]:
    """Ajusta peitoral ao tronco sobre o topo do ombro preservando silhueta e zero colisao."""
    if (prep := _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m)) is None:
        return {"aplicado": False, "motivo": "malha_vazia"}
    info, _sign_l, folga_eff = prep
    c_verts, cx = info["c_verts"], info["cx"]
    z_bot, z_top, sh_half = _altura_peitoral_ombro(rig_obj, c_verts, info, folga_eff)
    span_z, nb, arm_lim_lo = max(z_top - z_bot, 1e-4), 8, 0.85 * sh_half
    torso_all = [v for v in c_verts if z_bot <= v.z <= z_top and abs(v.x - cx) <= arm_lim_lo]
    torso_all = torso_all if len(torso_all) >= 8 else ([v for v in c_verts if z_bot <= v.z <= z_top] or c_verts)
    low_mid = [v for v in torso_all if (z_bot + 0.15 * span_z) <= v.z <= (z_bot + 0.58 * span_z)]
    lxs = sorted(float(v.x) for v in low_mid)
    arm_lim_hi = min(arm_lim_lo, max(0.68 * sh_half, 0.54 * (_percentil(lxs, 0.98) - _percentil(lxs, 0.02)))) if len(lxs) >= 8 else arm_lim_lo
    p_verts = peca_obj.data.vertices
    pw_g, pd_g, ph, p_cx_g, p_cy_g, pz0, pz1 = _medir_peca_pctl(p_verts, 0.02, 0.98)
    b_all, p_def = _limites_banda_xy(torso_all), (p_cx_g - 0.5 * pw_g, p_cx_g + 0.5 * pw_g, p_cy_g - 0.5 * pd_g, p_cy_g + 0.5 * pd_g)
    b_raw = [
        _limites_banda_xy(pts) if len(pts := [v for v in torso_all if (z_bot + i * span_z / nb) <= v.z <= (z_bot + (i + 1) * span_z / nb) and abs(v.x - cx) <= (arm_lim_hi if i >= 4 else arm_lim_lo)]) >= 4
        else (_limites_banda_xy(pts_a) if len(pts_a := [v for v in torso_all if (z_bot + i * span_z / nb) <= v.z <= (z_bot + (i + 1) * span_z / nb)]) >= 4 else b_all)
        for i in range(nb)
    ]
    p_raw = [_limites_banda_xy(pts) if len(pts := [v.co for v in p_verts if (pz0 + i * ph / nb) <= v.co.z <= (pz0 + (i + 1) * ph / nb)]) >= 4 else p_def for i in range(nb)]
    bx0, bx1, by0, by1 = (_suavizar_curva([b[k] for b in b_raw]) for k in range(4))
    px0, px1, py0, py1 = (_suavizar_curva([p[k] for p in p_raw]) for k in range(4))
    bw = [max(bx1[i] - bx0[i], 1e-4) for i in range(nb)]
    bd = [min(max(by1[i] - by0[i], 1e-4), 1.15 * bw[i]) for i in range(nb)]
    bcx = [0.5 * (bx0[i] + bx1[i]) for i in range(nb)]
    pw, pd = [max(px1[i] - px0[i], 0.55 * pw_g, 1e-4) for i in range(nb)], [max(py1[i] - py0[i], 0.55 * pd_g, 1e-4) for i in range(nb)]
    pcx = [0.5 * (px0[i] + px1[i]) for i in range(nb)]
    sz, pad, mid_x = _clamp(span_z / ph, 0.55, 1.75), 2.0 * folga_eff, range(1, min(nb - 2, 6))
    sx_raw = [_clamp((bw[i] + pad) / pw[i], 0.55, 1.75) for i in range(nb)]
    sx_med = _mediana([sx_raw[i] for i in mid_x])
    sx_b = _suavizar_curva([_clamp(r, 0.82 * sx_med, 1.08 * sx_med) for r in sx_raw])
    sy_raw = [_clamp((bd[i] + pad) / pd[i], 0.55, 1.75) for i in range(nb)]
    sy_med = _mediana([sy_raw[i] for i in mid_x])
    sy_b = _suavizar_curva([_clamp(r, 0.85 * sy_med, 1.18 * sy_med) for r in sy_raw])
    pz_c, z_mid_t = 0.5 * (pz0 + pz1), 0.5 * (z_bot + z_top)
    lerp = lambda c, i0, i1, f: c[i0] + (c[i1] - c[i0]) * f  # noqa: E731
    for v in p_verts:
        pos = _clamp((float(v.co.z) - pz0) / ph, 0.0, 1.0) * (nb - 1)
        i0 = int(pos)
        i1, f = min(i0 + 1, nb - 1), pos - i0
        by0_u, by1_u, py0_u, py1_u = lerp(by0, i0, i1, f), lerp(by1, i0, i1, f), lerp(py0, i0, i1, f), lerp(py1, i0, i1, f)
        bcy_u, pcy_u, sy_u = 0.5 * (by0_u + by1_u), 0.5 * (py0_u + py1_u), lerp(sy_b, i0, i1, f)
        sy_f = _clamp(((by1_u - bcy_u) + folga_eff) / max(py1_u - pcy_u, 0.25 * pd_g), 0.85 * sy_u, 1.15 * sy_u)
        sy_bk = _clamp(((bcy_u - by0_u) + folga_eff) / max(pcy_u - py0_u, 0.25 * pd_g), 0.85 * sy_u, 1.15 * sy_u)
        dy = float(v.co.y) - pcy_u
        v.co.x = lerp(bcx, i0, i1, f) + (float(v.co.x) - lerp(pcx, i0, i1, f)) * lerp(sx_b, i0, i1, f)
        v.co.y, v.co.z = bcy_u + dy * (sy_f if dy >= 0.0 else sy_bk), z_mid_t + (float(v.co.z) - pz_c) * sz
    peca_obj.data.update()
    res = _finalizar_armadura(peca_obj, corpo_obj, folga_eff, "peitoral_anatomico", desencruzar=False, escala=[round(sx_med, 4), round(sy_med, 4), round(sz, 4)])
    if res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0:
        bcy_med = _mediana([0.5 * (by0[i] + by1[i]) for i in range(nb)])
        mv = fechar_cava_dorsal_bvh(peca_obj, corpo_obj, cx, bcy_med, z_bot, span_z, arm_lim_hi, folga_eff) + desencruzar_casca_dupla(peca_obj, corpo_obj)
        if mv > 0:
            emp2, col_tri, pen_v, min_sd, dist_final = _garantir_zero_colisao_bvh(peca_obj, corpo_obj, folga_eff)
            res.update({"empurrados": int(res["empurrados"]) + int(mv) + int(emp2), "colisoes_tri": int(col_tri), "penetracoes_verts": int(pen_v), "signed_dist_min_m": round(float(min_sd), 6), "distancia_min_m": round(float(dist_final), 6)})
    return res


def posicionar_calcas_anatomico(
    peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.009, **kwargs: Any,
) -> dict[str, Any]:
    """Ajusta calcas/grevas ao quadril e pernas preservando UVs e zero colisao BVH."""
    if __package__:
        from .smart_fit_calcas import posicionar_calcas_anatomico as _impl
    else:
        from smart_fit_calcas import posicionar_calcas_anatomico as _impl  # type: ignore[import-not-found]
    return _impl(peca_obj, corpo_obj, rig_obj=rig_obj, folga_m=folga_m, **kwargs)


def posicionar_botas_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.008) -> dict[str, Any]:
    """Separa L/R, corrige frente -Y/+Y por rotacao 180 XY e ajusta botas ao tornozelo/pe."""
    if (prep := _preparar_armadura(peca_obj, corpo_obj, rig_obj, folga_m)) is None:
        return {"aplicado": False, "motivo": "malha_vazia"}
    info, sign_l, folga_eff = prep
    c_verts, s_corpo, c_min_z, cx = info["c_verts"], info["s_corpo"], info["c_min_z"], info["cx"]
    ankle_zs = [float(_bone_world_pos(rig_obj, b).z) for bn in ("Foot.L", "Foot.R", "LeftFoot", "RightFoot") if (b := _get_bone(rig_obj, bn)) is not None]
    knee_zs = [float(_bone_world_pos(rig_obj, b).z) for bn in ("LowerLeg.L", "LowerLeg.R", "LeftLowerLeg", "RightLowerLeg") if (b := _get_bone(rig_obj, bn)) is not None]
    calf_top_z = ((sum(ankle_zs) / len(ankle_zs)) + 0.65 * max((sum(knee_zs) / len(knee_zs)) - (sum(ankle_zs) / len(ankle_zs)), 0.12 * s_corpo)) if (ankle_zs and knee_zs) else (c_min_z + 0.36 * s_corpo)
    if sum(1 for i in _ilha_indices_bmesh(peca_obj) if len(i) >= max(12, int(0.05 * len(peca_obj.data.vertices)))) < 2:
        separar_ponte_e_sombra_lr(peca_obj, cortar_sombra_chao=True)
    lado_l, lado_r = _dividir_ilhas_lr(peca_obj, sign_l)
    verts, rotacionados = peca_obj.data.vertices, 0
    for side, pfx, idxs, s_dir in (("L", "Left", lado_l, sign_l), ("R", "Right", lado_r, -sign_l)):
        if not idxs:
            continue
        fb, llb = _get_bone(rig_obj, f"Foot.{side}", f"{pfx}Foot"), _get_bone(rig_obj, f"LowerLeg.{side}", f"{pfx}LowerLeg")
        foot_bone_x = float(_bone_world_pos(rig_obj, fb).x) if fb is not None else (float(_bone_world_pos(rig_obj, llb, tail=True).x) if llb is not None else None)
        b_side = [v for v in c_verts if c_min_z <= v.z <= calf_top_z and (v.x - cx) * s_dir > 0.01 * s_corpo]
        b_side = ([v for v in b_side if abs(v.x - foot_bone_x) < 0.16 * s_corpo] or b_side) if foot_bone_x is not None else b_side
        if not b_side:
            b_side = [v for v in c_verts if c_min_z <= v.z <= calf_top_z] or c_verts
        bxs, bys = sorted(float(v.x) for v in b_side), sorted(float(v.y) for v in b_side)
        bw_x, heel_y, toe_y = max(_percentil(bxs, 0.98) - _percentil(bxs, 0.02), 0.06 * s_corpo), bys[0], bys[-1]
        bd_y, foot_cx, foot_cy = max(toe_y - heel_y, 0.14 * s_corpo), 0.5 * (bxs[0] + bxs[-1]), 0.5 * (heel_y + toe_y)
        p_side = [verts[i] for i in idxs]
        pxs_s, pys_s, p_zs = sorted(float(v.co.x) for v in p_side), sorted(float(v.co.y) for v in p_side), [float(v.co.z) for v in p_side]
        px0, px1, py0, py1 = _percentil(pxs_s, 0.02), _percentil(pxs_s, 0.98), _percentil(pys_s, 0.02), _percentil(pys_s, 0.98)
        pz_min, p_h, p_cx, p_cy = min(p_zs), max(max(p_zs) - min(p_zs), 1e-4), 0.5 * (px0 + px1), 0.5 * (py0 + py1)
        low_ys, high_ys = [float(v.co.y) for v in p_side if v.co.z <= pz_min + 0.30 * p_h], [float(v.co.y) for v in p_side if v.co.z >= pz_min + 0.70 * p_h]
        if low_ys and high_ys and ((sum(low_ys) / len(low_ys)) - (sum(high_ys) / len(high_ys))) < -0.015 * p_h:
            rotacionados += 1
            for v in p_side:
                v.co.x, v.co.y = 2.0 * p_cx - v.co.x, 2.0 * p_cy - v.co.y
            pys_s = sorted(float(v.co.y) for v in p_side)
        pw_x, pd_y = max(px1 - px0, 0.5 * (pxs_s[-1] - pxs_s[0]), 1e-4), max(py1 - py0, 0.5 * (pys_s[-1] - pys_s[0]), 1e-4)
        sx, sy, sz = _clamp((bw_x + 2.0 * folga_eff + 0.018 * s_corpo) / pw_x, 0.50, 1.80), _clamp((bd_y + 2.0 * folga_eff + 0.030 * s_corpo) / pd_y, 0.50, 1.80), _clamp(max(calf_top_z - c_min_z, 0.14 * s_corpo) / p_h, 0.50, 1.80)
        y_front_req, y_heel_req = toe_y + folga_eff + 0.008 * s_corpo - (pys_s[-1] - p_cy) * sy, heel_y - folga_eff - 0.004 * s_corpo + (p_cy - pys_s[0]) * sy
        y_target = _clamp(foot_cy, y_front_req, y_heel_req) if y_front_req <= y_heel_req else y_front_req
        for v in p_side:
            v.co.x, v.co.y, v.co.z = foot_cx + (v.co.x - p_cx) * sx, y_target + (v.co.y - p_cy) * sy, c_min_z + (v.co.z - pz_min) * sz
    return _finalizar_armadura(peca_obj, corpo_obj, folga_eff, "botas_anatomico", floor_z=c_min_z, rotacionados_180=int(rotacionados))


def _segmento_braco_luva(rig_obj, side: str, pfx: str, s_dir: float, c_verts: Sequence[Any], cx: float, cy: float, hip_z: float, sh_z: float, s_corpo: float):
    la_b, h_b = _get_bone(rig_obj, f"LowerArm.{side}", f"{pfx}LowerArm"), _get_bone(rig_obj, f"Hand.{side}", f"{pfx}Hand")
    if la_b is not None and h_b is not None:
        p_cuff = _bone_world_pos(rig_obj, la_b).lerp(_bone_world_pos(rig_obj, la_b, tail=True), 0.30)
        h_h, h_t = _bone_world_pos(rig_obj, h_b), _bone_world_pos(rig_obj, h_b, tail=True)
        tips = [_bone_world_pos(rig_obj, fb, tail=True) for fn in (f"Middle3.{side}", f"Index3.{side}", f"Ring3.{side}", f"{pfx}Middle3", f"{pfx}Index3", f"{pfx}Ring3") if (fb := _get_bone(rig_obj, fn)) is not None]
        return p_cuff, (max(tips, key=lambda pt: (pt - p_cuff).length) if tips else (h_h + (h_t - h_h) * 2.1))
    arm_vs = [v for v in c_verts if (v.x - cx) * s_dir > 0.24 * s_corpo and v.z >= hip_z - 0.25 * s_corpo] or [v for v in c_verts if (v.x - cx) * s_dir > 0.16 * s_corpo]
    if len(arm_vs) >= 4:
        arm_ord = sorted(arm_vs, key=lambda v: (v.x - cx) * s_dir)
        n_tip = max(1, len(arm_ord) // 16)
        return arm_ord[int(0.58 * (len(arm_ord) - 1))].copy(), sum((arm_ord[-1 - k] for k in range(n_tip)), Vector((0.0, 0.0, 0.0))) / float(n_tip)
    return Vector((cx + s_dir * 0.34 * s_corpo, cy, sh_z - 0.20 * s_corpo)), Vector((cx + s_dir * 0.56 * s_corpo, cy, sh_z - 0.38 * s_corpo))


def posicionar_luvas_anatomico(peca_obj, corpo_obj, rig_obj=None, *, folga_m: float = 0.007, **kwargs: Any) -> dict[str, Any]:
    """Separa L/R e ajusta cada manopla ao referencial PCA e leque 5-dedos do antebraco/mao."""
    if __package__:
        from .smart_fit_luvas import posicionar_luvas_anatomico as _impl
    else:
        from smart_fit_luvas import posicionar_luvas_anatomico as _impl  # type: ignore[import-not-found]
    return _impl(peca_obj, corpo_obj, rig_obj=rig_obj, folga_m=folga_m, **kwargs)
