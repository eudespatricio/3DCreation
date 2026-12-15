"""Exportacao de ``KeyframeSequence`` (.rbxmx) com arvore R15 de ``Pose`` e parser ``ler_place``."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from . import animacao, animacao_pose, config, motion_clip, paths, profiles, spec
from .errors import erro_spec
from .rbx_r15_rig import _carregar_manifesto_r15
from .rbx_xml import (
    JOINT_R15_REV,
    PARENT_R15,
    R15_FILHOS,
    _quat_de_eixo_graus,
    _quat_mul,
    _quat_normalizar,
    _quat_para_mat3,
)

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


def _resolver_ancoras_anim(
    ancoras: Mapping[str, Sequence[float]] | None,
    manifesto: Mapping[str, Any] | str | Path | None,
    doc: Mapping[str, Any],
    item: Mapping[str, Any],
    item_id: str,
) -> Mapping[str, Sequence[float]] | None:
    """Resolve ``rig.ancoras`` via argumento explicito, ``manifesto`` ou autodiscover nao-blocky."""
    if isinstance(ancoras, Mapping) and ancoras:
        return ancoras
    eh_blocky = str(item.get("rota") or "") == "blocky"
    man_eff, _ = _carregar_manifesto_r15(manifesto, None, doc, item_id, usar_destino_exportacao=not eh_blocky)
    if not isinstance(man_eff, Mapping):
        return None
    raw_rig = man_eff.get("rig")
    raw_anc = raw_rig.get("ancoras") if isinstance(raw_rig, Mapping) else None
    if isinstance(raw_anc, Mapping) and raw_anc:
        return raw_anc
    raw_partes = man_eff.get("partes")
    if isinstance(raw_partes, list):
        extraidas = {
            str(p["nome"]): p["ancora"]
            for p in raw_partes
            if isinstance(p, Mapping) and p.get("nome") and isinstance(p.get("ancora"), (list, tuple)) and len(p["ancora"]) == 3
        }
        if extraidas:
            return extraidas
    return None


def _resolver_clipes_item_roblox(
    item: Mapping[str, Any],
    perfil: Mapping[str, Any],
    esqueleto: str,
    pedidos: Sequence[str] | None = None,
    *,
    seed: int | None = None,
) -> list[dict]:
    """Resolve clipes procedurais e entradas MoCap (`bvh`/`motion_clip` em `item['animacoes']`) em CPU (0 GPU)."""
    entries = [a for a in (item.get("animacoes") or []) if isinstance(a, Mapping) and a.get("nome")]
    mocap_map = {
        str(a["nome"]).strip(): a
        for a in entries
        if str(a.get("formato") or "").strip().lower() in ("bvh", "motion_clip")
    }
    decl_map = {str(a["nome"]).strip(): a for a in entries if str(a["nome"]).strip() not in mocap_map}
    if pedidos is None:
        nomes = list(
            dict.fromkeys(
                [
                    *(str(c) for c in (item.get("animacoes_base") or []) if c),
                    *(str(c) for c in (item.get("clipes") or []) if c),
                    *(str(a["nome"]).strip() for a in entries),
                ]
            )
        )
    else:
        nomes = list(dict.fromkeys(str(p).strip() for p in pedidos if str(p).strip()))
    if not nomes:
        return []

    perfil_d = dict(perfil)
    saida: list[dict] = []
    for nome in nomes:
        if nome in mocap_map:
            saida.append(motion_clip.carregar_clipe_animacao_item(mocap_map[nome], perfil_d, esqueleto))
            continue
        gerados = animacao.clipes(
            perfil_d, esqueleto, [nome], seed=seed, postura_preset=item.get("postura_preset")
        )
        for g in gerados:
            g_out = dict(g)
            if nome in decl_map:
                decl = decl_map[nome]
                if "loop" in decl and decl["loop"] is not None:
                    g_out["loop"] = bool(decl["loop"])
                g_out["origem_animacao"] = str(decl.get("formato") or "keyframe")
            else:
                g_out.setdefault("origem_animacao", "procedural")
            saida.append(g_out)
    return saida


def exportar_motion_clip_rbxmx(
    clip: dict,
    saida: str | Path,
    *,
    modo_rig: str = "motor6d",
    ancoras: Mapping[str, Sequence[float]] | None = None,
    mps: float = 0.28,
) -> dict:
    """Exporta `motion_clip@1` diretamente para `.rbxmx` (`KeyframeSequence` R15, 0 GPU)."""
    if modo_rig not in ("motor6d", "bone"):
        raise erro_spec(f"exportar_motion_clip_rbxmx: modo_rig invalido '{modo_rig}' (use motor6d ou bone)")
    motion_clip.validar_motion_clip(clip)
    prov = clip["proveniencia"]
    motion_clip.validar_licenca_animacao(prov.get("licenca"), extrator=prov.get("extrator"))

    raw_p = Path(str(saida)).expanduser()
    config.validar_caminho(raw_p, campo="saida")
    destino = config.normalizar(raw_p)
    config.validar_caminho(destino, campo="saida")

    clipe_pipe = motion_clip.converter_para_clipe_pipeline(clip, profiles.carregar("roblox-r15"), "r15@1")
    seq, _ = _sequencia_xml(clipe_pipe, 0, mps=mps, ancoras=ancoras, modo_rig=modo_rig)
    xml = "\n".join(['<?xml version="1.0" encoding="utf-8"?>', '<roblox version="4">', *seq, "</roblox>"]) + "\n"
    ElementTree.fromstring(xml)

    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    tmp.write_text(xml, encoding="utf-8")
    tmp.replace(destino)
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipe": clipe_pipe["nome"],
        "duracao_s": clipe_pipe["duracao_s"],
        "keyframes": len(clip["frames"]),
        "loop": bool(clipe_pipe["loop"]),
        "modo_rig": modo_rig,
        "ancoras_aplicadas": bool(ancoras),
    }


def _gerar_rbxmx_animacoes(
    lote: str | Path,
    item_id: str,
    pedidos: list[str],
    saida: str | Path | None,
    sufixo_padrao: str,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> tuple[Path, list[dict], bool]:
    if modo_rig not in ("motor6d", "bone"):
        raise erro_spec(f"export-anim: modo_rig invalido '{modo_rig}' (use motor6d ou bone)")
    doc = spec.carregar_arquivo(lote)
    doc, perfil, _avisos = spec.preparar(doc)
    item = next((i for i in doc["lote"] if i.get("id") == item_id), None)
    if item is None:
        raise erro_spec(f"export-anim: item '{item_id}' nao existe no lote")
    seed_eff = seed if seed is not None else (item.get("seed") if item.get("rota") != "blocky" else None)
    esq = str(item.get("esqueleto") or (item.get("rig") or {}).get("esqueleto") or "r15@1")
    clipes = _resolver_clipes_item_roblox(item, perfil, esq, pedidos, seed=seed_eff)
    gerados_nomes = {str(c["nome"]) for c in clipes}
    faltantes = [p for p in pedidos if p not in gerados_nomes]
    if not clipes or faltantes:
        raise erro_spec(
            f"export-anim: '{', '.join(faltantes or pedidos)}' nao tem gerador ou o item nao pede animacao "
            f"(animacoes_base={item.get('animacoes_base')})"
        )
    ancoras_eff = _resolver_ancoras_anim(ancoras, manifesto, doc, item, item_id)
    mps = float((perfil.get("unidades") or {}).get("metros_por_stud", 0.28))
    itens: list[str] = []
    referent = 0
    for escolhido in clipes:
        seq, referent = _sequencia_xml(
            escolhido, referent, mps=mps, ancoras=ancoras_eff, modo_rig=modo_rig
        )
        itens += seq
    xml = "\n".join(
        ['<?xml version="1.0" encoding="utf-8"?>', '<roblox version="4">']
        + itens
        + ["</roblox>"]
    ) + "\n"
    ElementTree.fromstring(xml)

    if saida is None:
        destino = paths.dir_saida() / "r15" / f"{item_id}_{sufixo_padrao}.rbxmx"
    else:
        destino = Path(saida).expanduser()
        if str(destino).startswith("/mnt/") or str(destino).startswith("//"):
            raise erro_spec("export-anim: nao escreve em /mnt ou UNC")
        destino = config.normalizar(destino)
        config.validar_destino(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(xml, encoding="utf-8")
    return destino, clipes, bool(ancoras_eff)


def exportar_animacao(
    lote: str | Path,
    item_id: str,
    clipe: str | list[str] | tuple[str, ...] = "idle",
    saida: str | Path | None = None,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> dict:
    """Gera um ``.rbxmx`` com KeyframeSequence (``idle``, ``walk``, ``run``, ``jump``)."""
    if isinstance(clipe, (list, tuple)):
        return exportar_animacoes(
            lote, item_id, list(clipe), saida=saida,
            ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
        )
    if isinstance(clipe, str) and "," in clipe:
        lista = [c.strip() for c in clipe.split(",") if c.strip()]
        if not lista:
            raise erro_spec("export-anim: informe ao menos um clipe")
        if len(lista) > 1:
            return exportar_animacoes(
                lote, item_id, lista, saida=saida,
                ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
            )
        clipe = lista[0]
    destino, clipes, anc_ok = _gerar_rbxmx_animacoes(
        lote, item_id, [str(clipe)], saida, str(clipe),
        ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
    )
    escolhido = clipes[0]
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipe": escolhido["nome"],
        "duracao_s": escolhido["duracao_s"],
        "keyframes": len(escolhido.get("chaves") or []),
        "modo_rig": modo_rig,
        "ancoras_aplicadas": anc_ok,
    }


def exportar_animacoes(
    lote: str | Path,
    item_id: str,
    clipes: list[str] | tuple[str, ...] | None = None,
    saida: str | Path | None = None,
    *,
    ancoras: Mapping[str, Sequence[float]] | None = None,
    manifesto: Mapping[str, Any] | str | Path | None = None,
    modo_rig: str = "motor6d",
    seed: int | None = None,
) -> dict:
    """Gera um ``.rbxmx`` multi-clipe com todas as KeyframeSequence pedidas (D69 / Fase B)."""
    doc = spec.carregar_arquivo(lote)
    doc, _perfil, _avisos = spec.preparar(doc)
    item = next((i for i in doc["lote"] if i.get("id") == item_id), None)
    if item is None:
        raise erro_spec(f"export-anim: item '{item_id}' nao existe no lote")
    nomes_item_anim = [
        str(a["nome"]).strip()
        for a in (item.get("animacoes") or [])
        if isinstance(a, Mapping) and a.get("nome")
    ]
    padrao_item = list(
        dict.fromkeys(
            [
                *(str(c) for c in (item.get("animacoes_base") or []) if c),
                *(str(c) for c in (item.get("clipes") or []) if c),
                *nomes_item_anim,
            ]
        )
    )
    pedidos = [str(c) for c in (clipes or padrao_item or ["idle", "walk", "run", "jump"])]
    destino, gerados, anc_ok = _gerar_rbxmx_animacoes(
        lote, item_id, pedidos, saida, "anims",
        ancoras=ancoras, manifesto=manifesto, modo_rig=modo_rig, seed=seed,
    )
    return {
        "ok": True,
        "saida": str(destino),
        "bytes": destino.stat().st_size,
        "clipes": [c["nome"] for c in gerados],
        "duracoes_s": {c["nome"]: c["duracao_s"] for c in gerados},
        "keyframes": {c["nome"]: len(c.get("chaves") or []) for c in gerados},
        "modo_rig": modo_rig,
        "ancoras_aplicadas": anc_ok,
    }


def ler_place(caminho: str | Path) -> dict:
    """Le o place gerado: Partes, Motor6D, clipes (KeyframeSequence), SurfaceAppearance e Accessories."""
    raiz = ElementTree.parse(Path(caminho)).getroot()
    nomes: dict[str, str] = {}
    partes: dict[str, dict] = {}
    motores: list[dict] = []
    clipes: list[dict] = []
    surface_appearances: list[dict] = []
    acessorios: list[dict] = []

    def _ler_cf(node) -> list[float]:
        return [float(node.findtext(e)) for e in ("X", "Y", "Z")]

    def _content_url(props, nome_campo: str) -> str | None:
        node = props.find(f"Content[@name='{nome_campo}']")
        if node is None:
            return None
        url = node.findtext("url")
        return url if url else None

    def _ler_surface(sa_node, parte: str | None) -> dict | None:
        sa_props = sa_node.find("Properties")
        if sa_props is None:
            return None
        return {
            "parte": parte,
            "nome": sa_props.findtext("string[@name='Name']") or "",
            "ColorMap": _content_url(sa_props, "ColorMap"),
            "NormalMap": _content_url(sa_props, "NormalMap"),
            "RoughnessMap": _content_url(sa_props, "RoughnessMap"),
            "MetalnessMap": _content_url(sa_props, "MetalnessMap"),
        }

    for sa in raiz.findall("Item[@class='SurfaceAppearance']"):
        lido_sa = _ler_surface(sa, None)
        if lido_sa is not None:
            surface_appearances.append(lido_sa)

    for item in raiz.iter("Item"):
        classe = item.get("class")
        props = item.find("Properties")
        if props is None:
            continue
        if classe in ("Part", "MeshPart"):
            nome = props.findtext("string[@name='Name']") or ""
            if nome == "Baseplate":
                continue
            nomes[item.get("referent") or ""] = nome
            size = props.find("Vector3[@name='size']")
            cf = props.find("CoordinateFrame[@name='CFrame']")
            if size is not None and cf is not None:
                partes[nome] = {
                    "size": [float(size.findtext(e) or 0.0) for e in ("X", "Y", "Z")],
                    "cframe": _ler_cf(cf),
                }
            for sa in item.findall("Item[@class='SurfaceAppearance']"):
                lido_sa = _ler_surface(sa, nome)
                if lido_sa is not None:
                    surface_appearances.append(lido_sa)
        elif classe == "Accessory":
            handle = item.find("Item[@class='MeshPart']")
            h_props = handle.find("Properties") if handle is not None else None
            atts = (
                [
                    att.findtext("Properties/string[@name='Name']") or ""
                    for att in handle.findall("Item[@class='Attachment']")
                ]
                if handle is not None
                else []
            )
            acessorios.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "handle": (
                        h_props.findtext("string[@name='Name']") or ""
                        if h_props is not None
                        else ""
                    ),
                    "mesh_id": _content_url(h_props, "MeshId") if h_props is not None else None,
                    "attachments": atts,
                }
            )
    for item in raiz.iter("Item"):
        classe = item.get("class")
        props = item.find("Properties")
        if props is None:
            continue
        if classe == "Motor6D":
            motores.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "part0": nomes.get(props.findtext("Ref[@name='Part0']") or "", ""),
                    "part1": nomes.get(props.findtext("Ref[@name='Part1']") or "", ""),
                    "c0": _ler_cf(props.find("CoordinateFrame[@name='C0']")),
                    "c1": _ler_cf(props.find("CoordinateFrame[@name='C1']")),
                }
            )
        elif classe == "KeyframeSequence":
            chaves = []
            for keyframe in item.findall("Item[@class='Keyframe']"):
                poses = []
                for pose in keyframe.findall(".//Item[@class='Pose']"):
                    cf = pose.find("Properties/CoordinateFrame[@name='CFrame']")
                    poses.append(
                        {
                            "osso": pose.findtext("Properties/string[@name='Name']") or "",
                            "cframe": (
                                [float(cf.findtext(e) or 0.0) for e in ("X", "Y", "Z")]
                                + [
                                    float(cf.findtext(f"R{i}{j}") or 0.0)
                                    for i in range(3)
                                    for j in range(3)
                                ]
                                if cf is not None
                                else []
                            ),
                        }
                    )
                chaves.append(
                    {
                        "tempo": float(
                            keyframe.findtext("Properties/float[@name='Time']") or 0.0
                        ),
                        "poses": poses,
                    }
                )
            clipes.append(
                {
                    "nome": props.findtext("string[@name='Name']") or "",
                    "loop": (props.findtext("bool[@name='Loop']") or "false") == "true",
                    "priority": int(props.findtext("token[@name='Priority']") or 0),
                    "chaves": chaves,
                }
            )
    return {
        "partes": partes,
        "motores": motores,
        "clipes": clipes,
        "surface_appearances": surface_appearances,
        "acessorios": acessorios,
    }
