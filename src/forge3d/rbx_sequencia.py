"""Rbx sequencia."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from html import escape
from . import animacao_pose, motion_clip
from .rbx_xml import JOINT_R15_REV, PARENT_R15, R15_FILHOS, _quat_de_eixo_graus, _quat_mul, _quat_normalizar, _quat_para_mat3


_PRIORIDADE_CLIPE = {
    "idle": 0, "walk": 1, "run": 1, "gallop": 1,
    "wing_flap": 1, "glide": 1, "ride_idle": 0, "ride_fly": 1,
}
_NAO_LOOP_CLIPES = frozenset({
    "jump", "attack", "slash_combo", "cast", "block", "hit", "death",
    "bite", "roar", "tail_swipe", "land", "rear_up", "mount_up", "dismount",
})
# No Blender (autorig_ossos.py), membros descendentes tem Z_loc=+Y_bl=-Z_rbx (oposto ao motor6d),
# enquanto tronco/cabeca ja alinham Z_loc=-Y_bl=+Z_rbx.
_PARTES_Z_INVERTIDO_MOTOR6D = frozenset({
    "LeftUpperArm", "RightUpperArm",
    "LeftLowerArm", "RightLowerArm",
    "LeftHand", "RightHand",
    "LeftUpperLeg", "RightUpperLeg",
    "LeftLowerLeg", "RightLowerLeg",
})
_R15_SEMANTICO_DISTAL: dict[str, str] = {
    "LowerTorso": "quadril", "UpperTorso": "tronco", "Head": "cabeca",
    "LeftUpperArm": "braco_e", "LeftLowerArm": "antebraco_e", "LeftHand": "mao_e",
    "RightUpperArm": "braco_d", "RightLowerArm": "antebraco_d", "RightHand": "mao_d",
    "LeftUpperLeg": "perna_e", "LeftLowerLeg": "canela_e", "LeftFoot": "pe_e",
    "RightUpperLeg": "perna_d", "RightLowerLeg": "canela_d", "RightFoot": "pe_d",
}
_R15_FILHO_CADEIA: dict[str, str] = {
    "LeftUpperArm": "LeftLowerArm", "LeftLowerArm": "LeftHand",
    "RightUpperArm": "RightLowerArm", "RightLowerArm": "RightHand",
    "LeftUpperLeg": "LeftLowerLeg", "LeftLowerLeg": "LeftFoot",
    "RightUpperLeg": "RightLowerLeg", "RightLowerLeg": "RightFoot",
}
_R15_BRACOS = frozenset({"LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperArm", "RightLowerArm", "RightHand"})
_R15_PERNAS = frozenset({"LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "RightUpperLeg", "RightLowerLeg", "RightFoot"})


def _v_norm3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def _v_cross3(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _quats_rest_r15_bone(
    ancoras: Mapping[str, Sequence[float]] | None,
) -> dict[str, tuple[float, float, float, float]]:
    """Constroi quaternions de rest-pose local Blender (`autorig_ossos.py`) para `modo_rig='bone'`."""
    u_canon = motion_clip.vetores_rest_canonicos("natural_14")
    pts_bl: dict[str, tuple[float, float, float]] = {}
    if isinstance(ancoras, Mapping):
        for k, raw in ancoras.items():
            if isinstance(raw, (list, tuple)) and len(raw) == 3:
                # Roblox Y-up (rx, ry, rz) -> Blender canonico (+X dir, +Y frente, +Z cima): (rx, -rz, ry)
                pts_bl[str(k)] = (float(raw[0]), -float(raw[2]), float(raw[1]))

    y_por_parte: dict[str, tuple[float, float, float]] = {
        parte: u_canon[sem] for parte, sem in _R15_SEMANTICO_DISTAL.items()
    }
    for parte, filho in _R15_FILHO_CADEIA.items():
        if parte in pts_bl and filho in pts_bl:
            p0, p1 = pts_bl[parte], pts_bl[filho]
            dv = _v_norm3((p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]))
            if dv != (0.0, 0.0, 0.0):
                y_por_parte[parte] = dv
    for low_arm, hand in (("LeftLowerArm", "LeftHand"), ("RightLowerArm", "RightHand")):
        if low_arm in pts_bl and hand in pts_bl:
            y_por_parte[hand] = y_por_parte[low_arm]

    quats: dict[str, tuple[float, float, float, float]] = {}
    for parte, y_ax in y_por_parte.items():
        if parte in _R15_BRACOS:
            cr = _v_cross3((1.0, 0.0, 0.0), y_ax)
            alvo = _v_norm3(cr) if (cr[0] * cr[0] + cr[1] * cr[1] + cr[2] * cr[2]) > 1e-8 else (0.0, 1.0, 0.0)
        elif parte in _R15_PERNAS:
            alvo = (0.0, 0.0, 1.0) if abs(y_ax[1]) > 0.85 else (0.0, 1.0, 0.0)
        else:
            alvo = (0.0, -1.0, 0.0)
        dot = alvo[0] * y_ax[0] + alvo[1] * y_ax[1] + alvo[2] * y_ax[2]
        zp = _v_norm3((alvo[0] - dot * y_ax[0], alvo[1] - dot * y_ax[1], alvo[2] - dot * y_ax[2]))
        if zp == (0.0, 0.0, 0.0):
            fb = (1.0, 0.0, 0.0) if abs(y_ax[0]) < 0.9 else (0.0, -1.0, 0.0)
            d2 = fb[0] * y_ax[0] + fb[1] * y_ax[1] + fb[2] * y_ax[2]
            zp = _v_norm3((fb[0] - d2 * y_ax[0], fb[1] - d2 * y_ax[1], fb[2] - d2 * y_ax[2]))
        xp = _v_norm3(_v_cross3(y_ax, zp))
        mat = (
            (xp[0], y_ax[0], zp[0]),
            (xp[1], y_ax[1], zp[1]),
            (xp[2], y_ax[2], zp[2]),
        )
        quats[parte] = motion_clip.mat3_to_quat(mat)
    return quats


def _conjugar_delta_r15(
    delta_arm: Sequence[float],
    parte: str,
    modo_rig: str,
    q_rest_map: Mapping[str, tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    w, x, y, z = motion_clip.quat_norm(delta_arm)
    if modo_rig == "motor6d":
        return (w, x, z, -y)
    qr = q_rest_map.get(parte, (1.0, 0.0, 0.0, 0.0))
    return motion_clip.quat_norm(
        motion_clip.quat_mul(motion_clip.quat_conj(qr), motion_clip.quat_mul((w, x, y, z), qr))
    )


def _sequencia_xml(
    clipe: dict,
    referent: int,
    mps: float = 0.28,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    modo_rig: str = "motor6d",
) -> tuple[list[str], int]:
    """KeyframeSequence do Roblox com arvore aninhada de ``Pose`` R15 (D69 / F05).

    ``modo_rig == "bone"`` mira ``Bone``s de GLB Open Cloud exportados do Blender
    (``autorig_ossos.py``), enquanto ``modo_rig == "motor6d"`` mira partes alinhadas
    ao mundo Y-up com ``C0``/``C1`` identidade.
    """
    mps_eff = float(mps) if mps and mps > 0 else 0.28
    nome_clipe = str(clipe.get("nome") or "")
    eh_mocap = bool(clipe.get("eh_mocap")) or isinstance(clipe.get("motion_clip"), Mapping)
    loop = bool(clipe["loop"]) if "loop" in clipe else (False if eh_mocap else (nome_clipe not in _NAO_LOOP_CLIPES))
    prioridade = int(clipe.get("priority", _PRIORIDADE_CLIPE.get(nome_clipe, 2)))
    usar_ancoras = ancoras is not None
    drop_base = 0.0 if eh_mocap else (animacao_pose.calcular_aducao_braco_ancoras(ancoras) if usar_ancoras else 0.0)
    base_leg = 0.0 if eh_mocap else animacao_pose.aducao_base_marcha(nome_clipe)
    eh_marcha = (not eh_mocap) and (base_leg > 0.0)
    extra_leg = (
        animacao_pose.calcular_aducao_perna_ancoras(ancoras, aducao_base_graus=base_leg)
        if (usar_ancoras and eh_marcha)
        else 0.0
    )
    fator_altura, min_y_quadril_studs = (
        animacao_pose.escala_deslocamento_ancoras(ancoras, mps=mps_eff)
        if usar_ancoras
        else (1.0, -1e9)
    )
    duracao_s = float(clipe.get("duracao_s") or 0.0)
    linhas = [
        f'<Item class="KeyframeSequence" referent="RBX{referent}">',
        "<Properties>",
        f'<string name="Name">{escape(nome_clipe)}</string>',
        f'<bool name="Loop">{"true" if loop else "false"}</bool>',
        f'<token name="Priority">{prioridade}</token>',
        "</Properties>",
    ]
    referent += 1
    identidade = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]

    def _emit_pose(
        nome_parte: str,
        dadas_q: dict[str, tuple[float, float, float, float]],
        dadas_pos: dict[str, list[float]],
        linhas_out: list[str],
        ref_idx: int,
    ) -> int:
        eh_raiz = nome_parte == "HumanoidRootPart"
        m = _quat_para_mat3(dadas_q[nome_parte]) if nome_parte in dadas_q else identidade
        pos = dadas_pos.get(nome_parte)
        pos_tag = (
            f"<X>{pos[0]:.6f}</X><Y>{pos[1]:.6f}</Y><Z>{pos[2]:.6f}</Z>"
            if pos is not None and any(abs(v) > 1e-9 for v in pos)
            else "<X>0</X><Y>0</Y><Z>0</Z>"
        )
        peso = "0" if eh_raiz else "1"
        linhas_out.extend(
            [
                f'<Item class="Pose" referent="RBX{ref_idx}">',
                "<Properties>",
                '<CoordinateFrame name="CFrame">',
                pos_tag,
                f"<R00>{m[0]:.6f}</R00><R01>{m[1]:.6f}</R01><R02>{m[2]:.6f}</R02>",
                f"<R10>{m[3]:.6f}</R10><R11>{m[4]:.6f}</R11><R12>{m[5]:.6f}</R12>",
                f"<R20>{m[6]:.6f}</R20><R21>{m[7]:.6f}</R21><R22>{m[8]:.6f}</R22>",
                "</CoordinateFrame>",
                f'<float name="Weight">{peso}</float>',
                f'<string name="Name">{escape(nome_parte)}</string>',
            ]
        )
        if not eh_raiz:
            linhas_out.extend(
                [
                    '<token name="EasingStyle">0</token>',
                    '<token name="EasingDirection">0</token>',
                ]
            )
        linhas_out.append("</Properties>")
        ref_idx += 1
        for filho in R15_FILHOS.get(nome_parte, ()):
            ref_idx = _emit_pose(filho, dadas_q, dadas_pos, linhas_out, ref_idx)
        linhas_out.append("</Item>")
        return ref_idx

    mc_doc = clipe.get("motion_clip") if isinstance(clipe.get("motion_clip"), Mapping) else None
    if eh_mocap and mc_doc is not None:
        q_rest_bone = _quats_rest_r15_bone(ancoras) if modo_rig == "bone" else {}
        q_anterior: dict[str, tuple[float, float, float, float]] = {}
        for f_mc in mc_doc.get("frames") or []:
            linhas += [
                f'<Item class="Keyframe" referent="RBX{referent}">',
                "<Properties>",
                '<string name="Name">Keyframe</string>',
                f'<float name="Time">{float(f_mc.get("t_s", 0.0)):.4f}</float>',
                "</Properties>",
            ]
            referent += 1
            d_src = motion_clip.compor_deltas_armadura(f_mc.get("rotacoes_quat_wxyz") or {})
            dadas_q_mc: dict[str, tuple[float, float, float, float]] = {}
            dadas_pos_mc: dict[str, list[float]] = {}
            for parte, sem_dist in _R15_SEMANTICO_DISTAL.items():
                pai_p = PARENT_R15.get(parte)
                d_pai = d_src[_R15_SEMANTICO_DISTAL[pai_p]] if (pai_p and pai_p in _R15_SEMANTICO_DISTAL) else (1.0, 0.0, 0.0, 0.0)
                d_cur = d_src.get(sem_dist, (1.0, 0.0, 0.0, 0.0))
                delta_arm = motion_clip.quat_norm(motion_clip.quat_mul(motion_clip.quat_conj(d_pai), d_cur))
                q_out = _conjugar_delta_r15(delta_arm, parte, modo_rig, q_rest_bone)
                if parte in q_anterior and sum(q_anterior[parte][i] * q_out[i] for i in range(4)) < 0.0:
                    q_out = (-q_out[0], -q_out[1], -q_out[2], -q_out[3])
                q_anterior[parte] = q_out
                dadas_q_mc[parte] = q_out
            desl_r = f_mc.get("deslocamento_raiz_m")
            if isinstance(desl_r, (list, tuple)) and len(desl_r) == 3:
                dx_r = float(desl_r[0]) * fator_altura / mps_eff
                dy_r = float(desl_r[2]) * fator_altura / mps_eff
                dz_r = -float(desl_r[1]) * fator_altura / mps_eff
                dadas_pos_mc["LowerTorso"] = [dx_r, dy_r, dz_r]
            referent = _emit_pose("HumanoidRootPart", dadas_q_mc, dadas_pos_mc, linhas, referent)
            linhas.append("</Item>")
        linhas.append("</Item>")
        return linhas, referent

    chaves = clipe.get("chaves") or []
    for idx_ch, chave in enumerate(chaves):
        linhas += [
            f'<Item class="Keyframe" referent="RBX{referent}">',
            "<Properties>",
            '<string name="Name">Keyframe</string>',
            f'<float name="Time">{float(chave.get("segundos", 0.0)):.4f}</float>',
            "</Properties>",
        ]
        referent += 1
        dadas_q: dict[str, tuple[float, float, float, float]] = {}
        dadas_pos: dict[str, list[float]] = {}
        leg_z_efetivo: dict[str, float] = {}
        for p in chave.get("poses") or []:
            raw_osso = str(p.get("osso", "")).strip()
            parte = JOINT_R15_REV.get(raw_osso, raw_osso)
            raw_quat = p.get("rotacao_quat_wxyz") or p.get("quat_wxyz")
            if isinstance(raw_quat, (list, tuple)) and len(raw_quat) == 4:
                q_p = _quat_normalizar([float(v) for v in raw_quat])
            else:
                eixo_str = str(p.get("eixo") or "X")
                eixo_up = eixo_str.strip().upper()
                graus_val = float(p.get("graus", 0.0))
                if modo_rig == "motor6d" and eixo_up == "Z" and parte in _PARTES_Z_INVERTIDO_MOTOR6D:
                    graus_val = -graus_val
                if eh_marcha and parte in ("LeftUpperLeg", "RightUpperLeg") and eixo_up == "Z":
                    leg_z_efetivo[parte] = leg_z_efetivo.get(parte, 0.0) + graus_val
                q_p = _quat_de_eixo_graus(graus_val, eixo_str)
            dadas_q[parte] = q_p if parte not in dadas_q else _quat_mul(dadas_q[parte], q_p)
            desl = p.get("deslocamento_m")
            if isinstance(desl, (list, tuple)) and len(desl) == 3:
                dx = float(desl[0]) * fator_altura
                dy = float(desl[1]) * fator_altura
                dz = float(desl[2]) * fator_altura
                acc = dadas_pos.setdefault(parte, [0.0, 0.0, 0.0])
                acc[0] += dx / mps_eff
                acc[1] += dz / mps_eff
                acc[2] += -dy / mps_eff

        if usar_ancoras and not eh_mocap:
            if nome_clipe == "death" and "LowerTorso" in dadas_pos:
                dadas_pos["LowerTorso"][1] = max(dadas_pos["LowerTorso"][1], min_y_quadril_studs)
            if drop_base > 0.0:
                if duracao_s > 0.0 and "segundos" in chave:
                    fracao = max(0.0, min(1.0, float(chave["segundos"]) / duracao_s))
                elif len(chaves) > 1:
                    fracao = idx_ch / float(len(chaves) - 1)
                else:
                    fracao = 0.0
                drop_eff = drop_base * animacao_pose.peso_gravidade_clipe(nome_clipe, fracao)
                if drop_eff > 0.0:
                    ang_l = -drop_eff if modo_rig == "bone" else drop_eff
                    ang_r = drop_eff if modo_rig == "bone" else -drop_eff
                    for parte_arm, ang_arm in (("LeftUpperArm", ang_l), ("RightUpperArm", ang_r)):
                        q_drop = _quat_de_eixo_graus(ang_arm, "Z")
                        dadas_q[parte_arm] = (
                            q_drop
                            if parte_arm not in dadas_q
                            else _quat_mul(dadas_q[parte_arm], q_drop)
                        )

        if eh_marcha:
            sgn_modo = -1.0 if modo_rig == "motor6d" else 1.0
            eixo_pe = "Z" if modo_rig == "motor6d" else "Y"
            for leg_p, foot_p, sgn_leg in (
                ("LeftUpperLeg", "LeftFoot", -1.0),
                ("RightUpperLeg", "RightFoot", 1.0),
            ):
                if usar_ancoras and extra_leg > 1e-4:
                    g_extra = sgn_modo * sgn_leg * extra_leg
                    q_extra = _quat_de_eixo_graus(g_extra, "Z")
                    dadas_q[leg_p] = (
                        q_extra if leg_p not in dadas_q else _quat_mul(dadas_q[leg_p], q_extra)
                    )
                    leg_z_efetivo[leg_p] = leg_z_efetivo.get(leg_p, 0.0) + g_extra
                z_eff = leg_z_efetivo.get(leg_p, 0.0)
                if abs(z_eff) > 1e-4:
                    q_counter = _quat_de_eixo_graus(-z_eff, eixo_pe)
                    dadas_q[foot_p] = (
                        q_counter if foot_p not in dadas_q else _quat_mul(q_counter, dadas_q[foot_p])
                    )

        referent = _emit_pose("HumanoidRootPart", dadas_q, dadas_pos, linhas, referent)
        linhas.append("</Item>")
    linhas.append("</Item>")
    return linhas, referent
