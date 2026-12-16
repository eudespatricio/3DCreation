"""Extracao de sockets e aplicacao de animacoes multi-clipe (camada L1, F18a)."""

from __future__ import annotations

import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

if __package__:
    from .autorig_const import (
        _ALIAS_OSSO_CRIATURA,
        _OSSOS_ASA,
        _OSSOS_PATA,
    )
    from .autorig_pose_natural import (
        _CLIPES_NO_CHAO,
        aducao_base_marcha,
        altura_rig_e_chao,
        aplicar_ground_clamp_fk,
        calcular_aducao_perna_rig,
        calcular_caimento_braco_rig,
        peso_gravidade_clipe,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from autorig_const import (
        _ALIAS_OSSO_CRIATURA,
        _OSSOS_ASA,
        _OSSOS_PATA,
    )
    from autorig_pose_natural import (
        _CLIPES_NO_CHAO,
        aducao_base_marcha,
        altura_rig_e_chao,
        aplicar_ground_clamp_fk,
        calcular_aducao_perna_rig,
        calcular_caimento_braco_rig,
        peso_gravidade_clipe,
    )



if __package__:
    from .autorig_sockets import (  # noqa: F401
        extrair_ancoras,
        _delta_ombro_humanoide,
        extrair_sockets,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from autorig_sockets import (  # noqa: F401
        extrair_ancoras,
        _delta_ombro_humanoide,
        extrair_sockets,
    )

def _quat_delta_local(pose: dict) -> Quaternion:
    quat_wxyz = pose.get("quat_wxyz")
    if isinstance(quat_wxyz, (list, tuple)) and len(quat_wxyz) == 4:
        return Quaternion(tuple(float(v) for v in quat_wxyz)).normalized()
    eixo = str(pose.get("eixo") or "X").upper()
    vetor = {
        "X": (1.0, 0.0, 0.0),
        "Y": (0.0, 1.0, 0.0),
        "Z": (0.0, 0.0, 1.0),
    }.get(eixo, (1.0, 0.0, 0.0))
    return Quaternion(vetor, math.radians(float(pose.get("graus", 0.0))))


def _aplicar_caimento_bracos_chave(
    rig_obj,
    poses_por_osso: dict[str, list[dict]],
    info_caimento: dict,
    peso: float,
    tocados_rot: list[str],
) -> set[str]:
    """Aplica caimento gravitacional (+Y_bl) em Shoulder/UpperArm antes da rotacao sagital (+X)."""
    tratados: set[str] = set()
    ombro_deg = float(info_caimento["ombro_graus"]) * peso
    braco_deg = float(info_caimento["braco_graus"]) * peso
    sh_total_arm: dict[str, Quaternion] = {}

    for lado, sgn in (("L", -1.0), ("R", 1.0)):
        sh_nome = f"Shoulder.{lado}"
        pb_sh = rig_obj.pose.bones.get(sh_nome)
        if pb_sh is None:
            continue
        tratados.add(sh_nome)
        q_kf_loc = Quaternion((1.0, 0.0, 0.0, 0.0))
        for pose in poses_por_osso.get(sh_nome, ()):
            q_kf_loc = (q_kf_loc @ _quat_delta_local(pose)).normalized()
        q_m_sh = pb_sh.bone.matrix_local.to_3x3().to_quaternion()
        q_kf_arm = (q_m_sh @ q_kf_loc @ q_m_sh.inverted()).normalized()
        q_drop_sh_arm = Quaternion((0.0, 1.0, 0.0), sgn * math.radians(ombro_deg))
        q_tot_arm = (q_kf_arm @ q_drop_sh_arm).normalized()
        pb_sh.rotation_quaternion = (q_m_sh.inverted() @ q_tot_arm @ q_m_sh).normalized()
        sh_total_arm[lado] = q_tot_arm
        if sh_nome in poses_por_osso or abs(ombro_deg) > 1e-6:
            if sh_nome not in tocados_rot:
                tocados_rot.append(sh_nome)

    for arm_nome, lado, sgn in (
        ("UpperArm.L", "L", -1.0),
        ("UpperArm.R", "R", 1.0),
        ("LeftUpperArm", "L", -1.0),
        ("RightUpperArm", "R", 1.0),
    ):
        pb_arm = rig_obj.pose.bones.get(arm_nome)
        if pb_arm is None:
            continue
        tratados.add(arm_nome)
        q_m_arm = pb_arm.bone.matrix_local.to_3x3().to_quaternion()
        q_drop_arm_arm = Quaternion((0.0, 1.0, 0.0), sgn * math.radians(braco_deg))
        if pb_arm.parent and pb_arm.parent.name == f"Shoulder.{lado}":
            q_sh_parent = sh_total_arm.get(lado, Quaternion((1.0, 0.0, 0.0, 0.0)))
        else:
            q_sh_parent = Quaternion((1.0, 0.0, 0.0, 0.0))

        q_clip_arm = Quaternion((1.0, 0.0, 0.0, 0.0))
        for pose in poses_por_osso.get(arm_nome, ()):
            quat_wxyz = pose.get("quat_wxyz")
            if isinstance(quat_wxyz, (list, tuple)) and len(quat_wxyz) == 4:
                q_d_arm = (q_m_arm @ _quat_delta_local(pose) @ q_m_arm.inverted()).normalized()
            elif str(pose.get("eixo") or "X").upper() == "X":
                q_d_arm = Quaternion((1.0, 0.0, 0.0), math.radians(float(pose.get("graus", 0.0))))
            else:
                q_d_arm = (q_m_arm @ _quat_delta_local(pose) @ q_m_arm.inverted()).normalized()
            q_clip_arm = (q_clip_arm @ q_d_arm).normalized()

        pb_arm.rotation_quaternion = (
            q_m_arm.inverted()
            @ q_sh_parent.inverted()
            @ q_clip_arm
            @ q_sh_parent
            @ q_drop_arm_arm
            @ q_m_arm
        ).normalized()
        if arm_nome in poses_por_osso or abs(braco_deg) > 1e-6:
            if arm_nome not in tocados_rot:
                tocados_rot.append(arm_nome)
    return tratados


def _iter_action_fcurves(acao, anim_data=None) -> list:
    """Retorna lista de F-Curves compativel com Blender 4.2 (fcurves) e 5.x (Slotted Actions)."""
    if hasattr(acao, "fcurves"):
        return list(acao.fcurves)
    from bpy_extras import anim_utils

    fcurves: list = []
    for slot in getattr(acao, "slots", ()) or ():
        cb = anim_utils.action_get_channelbag_for_slot(acao, slot)
        if cb is not None:
            fcurves.extend(cb.fcurves)
    if not fcurves and anim_data is not None:
        cb = anim_utils.animdata_get_channelbag_for_assigned_slot(anim_data)
        if cb is not None:
            fcurves.extend(cb.fcurves)
    return fcurves


def aplicar_animacoes_multi(
    rig_obj,
    clipes: list[dict],
    *,
    aplicar_caimento_natural: bool = True,
    aplicar_ground_clamp: bool = True,
) -> list[dict]:
    """Aplica múltiplos clipes em Actions distintas + NLA tracks mudas sem vazamento de pose."""
    if not clipes:
        return []
    cena = bpy.context.scene
    fps_orig = int(cena.render.fps)
    frame_orig = int(cena.frame_current)
    rig_obj.animation_data_create()
    while rig_obj.animation_data.nla_tracks:
        rig_obj.animation_data.nla_tracks.remove(rig_obj.animation_data.nla_tracks[0])

    e_criatura = any(pb.name in _OSSOS_ASA or pb.name in _OSSOS_PATA for pb in rig_obj.pose.bones)
    info_caimento = (
        calcular_caimento_braco_rig(rig_obj)
        if (aplicar_caimento_natural and not e_criatura)
        else {"aplicavel": False, "ombro_graus": 0.0, "braco_graus": 0.0, "tem_ombro": False}
    )
    aducao_cache: dict[float, dict] = {}
    eh_humanoide, rig_height, z_chao = (
        altura_rig_e_chao(rig_obj) if not e_criatura else (False, 1.75, 0.0)
    )
    caimento_ativo = bool(aplicar_caimento_natural and info_caimento.get("aplicavel"))
    escala_desl = max(0.5, min(3.0, rig_height / 1.75)) if eh_humanoide else 1.0
    clamp_ativo = bool(aplicar_ground_clamp and eh_humanoide and not e_criatura)
    pb_root = rig_obj.pose.bones.get("Hips") or rig_obj.pose.bones.get("LowerTorso")
    pares_perna = (
        ("UpperLeg.L", "Foot.L", -1.0),
        ("UpperLeg.R", "Foot.R", 1.0),
        ("LeftUpperLeg", "LeftFoot", -1.0),
        ("RightUpperLeg", "RightFoot", 1.0),
    )
    ossos_perna_aducao = {leg_n for leg_n, _foot_n, _sgn in pares_perna}

    geradas: list[dict] = []
    max_frame_end = 1
    try:
        for clipe in clipes:
            nome = str(clipe["nome"])
            nome_low = nome.strip().lower()
            eh_idle = nome_low == "idle"
            base_leg = aducao_base_marcha(nome_low)
            eh_marcha = eh_humanoide and base_leg > 0.0
            if eh_marcha:
                info_aducao_perna = aducao_cache.setdefault(
                    base_leg,
                    calcular_aducao_perna_rig(rig_obj, aducao_base_graus=base_leg),
                )
                extra_leg = (
                    float(info_aducao_perna.get("extra_graus", 0.0))
                    if info_aducao_perna.get("aplicavel")
                    else 0.0
                )
            else:
                extra_leg = 0.0
            fps = int(clipe.get("fps") or 24)
            cena.render.fps = fps
            duracao_s = float(clipe.get("duracao_s") or 0.0)

            acao = bpy.data.actions.new(nome)
            if acao.name != nome and nome not in bpy.data.actions:
                acao.name = nome
            acao.use_fake_user = True
            rig_obj.animation_data.action = acao

            for pb in rig_obj.pose.bones:
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                pb.location = (0.0, 0.0, 0.0)
                pb.scale = (1.0, 1.0, 1.0)

            chaves = clipe.get("chaves") or []
            usar_clamp_clipe = clamp_ativo and (nome_low in _CLIPES_NO_CHAO) and pb_root is not None
            for idx_ch, chave in enumerate(chaves):
                frame = int(chave["frame"])
                if usar_clamp_clipe:
                    cena.frame_set(frame)
                for pb in rig_obj.pose.bones:
                    pb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0, 0.0))
                    pb.location = Vector((0.0, 0.0, 0.0))
                tocados_rot: list[str] = []
                tocados_loc: list[str] = []
                poses_por_osso: dict[str, list[dict]] = {}
                for pose in chave.get("poses") or []:
                    osso = pose.get("osso")
                    if osso and osso not in rig_obj.pose.bones and e_criatura:
                        osso = next((c for c in _ALIAS_OSSO_CRIATURA.get(str(osso), ()) if c in rig_obj.pose.bones), osso)
                    if not osso or osso not in rig_obj.pose.bones:
                        continue
                    poses_por_osso.setdefault(str(osso), []).append(pose)
                    desloc = pose.get("deslocamento_m")
                    if isinstance(desloc, (list, tuple)) and len(desloc) == 3:
                        pb = rig_obj.pose.bones[str(osso)]
                        delta_arm = Vector((float(desloc[0]), float(desloc[1]), float(desloc[2]))) * escala_desl
                        delta_local = pb.bone.matrix_local.to_3x3().inverted_safe() @ delta_arm
                        pb.location = pb.location + delta_local
                        if osso not in tocados_loc:
                            tocados_loc.append(str(osso))

                leg_z_totals: dict[str, float] = {}
                if eh_marcha:
                    for leg_n, _foot_n, sgn_leg in pares_perna:
                        if leg_n not in rig_obj.pose.bones:
                            continue
                        z_tot = sum(
                            float(p.get("graus", 0.0))
                            for p in poses_por_osso.get(leg_n, ())
                            if str(p.get("eixo") or "X").upper() == "Z"
                        )
                        if extra_leg > 1e-4:
                            poses_por_osso.setdefault(leg_n, []).append(
                                {"osso": leg_n, "eixo": "Z", "graus": sgn_leg * extra_leg}
                            )
                            z_tot += sgn_leg * extra_leg
                        leg_z_totals[leg_n] = z_tot

                tratados_arm: set[str] = set()
                if caimento_ativo:
                    if duracao_s > 0.0 and "segundos" in chave:
                        fracao = max(0.0, min(1.0, float(chave["segundos"]) / duracao_s))
                    elif len(chaves) > 1:
                        fracao = idx_ch / float(len(chaves) - 1)
                    else:
                        fracao = 0.0
                    peso = peso_gravidade_clipe(nome, fracao)
                    tratados_arm = _aplicar_caimento_bracos_chave(
                        rig_obj, poses_por_osso, info_caimento, peso, tocados_rot
                    )

                for osso, poses_osso in poses_por_osso.items():
                    if osso in tratados_arm:
                        continue
                    pb = rig_obj.pose.bones[osso]
                    # Em marcha, compoe aducao Z no espaco do quadril antes da oscilacao sagital X (Q_Z @ Q_X).
                    poses_seq = (
                        sorted(poses_osso, key=lambda p: 0 if str(p.get("eixo") or "X").upper() == "Z" else 1)
                        if (eh_marcha and osso in ossos_perna_aducao)
                        else poses_osso
                    )
                    for pose in poses_seq:
                        pb.rotation_quaternion = (pb.rotation_quaternion @ _quat_delta_local(pose)).normalized()
                    if osso not in tocados_rot:
                        tocados_rot.append(osso)

                if eh_marcha:
                    for leg_n, foot_n, _sgn_leg in pares_perna:
                        z_tot = leg_z_totals.get(leg_n, 0.0)
                        if abs(z_tot) <= 1e-4 or foot_n not in rig_obj.pose.bones:
                            continue
                        pb_foot = rig_obj.pose.bones[foot_n]
                        q_m_foot = pb_foot.bone.matrix_local.to_3x3().to_quaternion()
                        q_counter_arm = Quaternion((0.0, 1.0, 0.0), -math.radians(z_tot))
                        q_counter_local = (q_m_foot.inverted() @ q_counter_arm @ q_m_foot).normalized()
                        pb_foot.rotation_quaternion = (
                            q_counter_local @ pb_foot.rotation_quaternion
                        ).normalized()
                        if foot_n not in tocados_rot:
                            tocados_rot.append(foot_n)

                for osso in tocados_rot:
                    rig_obj.pose.bones[osso].keyframe_insert("rotation_quaternion", frame=frame)
                for osso in tocados_loc:
                    rig_obj.pose.bones[osso].keyframe_insert("location", frame=frame)
                if usar_clamp_clipe and pb_root is not None:
                    if pb_root.name not in tocados_loc:
                        pb_root.keyframe_insert("location", frame=frame)
                    aplicar_ground_clamp_fk(rig_obj, nome, z_chao, frame=frame, evitar_flutuacao=eh_idle)

            frames = int(round(duracao_s * fps))
            for fc in _iter_action_fcurves(acao, rig_obj.animation_data):
                for kp in fc.keyframe_points:
                    kp.interpolation = "BEZIER"
                    kp.handle_left_type = "AUTO_CLAMPED"
                    kp.handle_right_type = "AUTO_CLAMPED"
                fc.update()

            if usar_clamp_clipe and frames > 0:
                inseriu_clamp = False
                for fr in range(1, 2 + frames):
                    cena.frame_set(fr)
                    if abs(aplicar_ground_clamp_fk(rig_obj, nome, z_chao, frame=fr, tol=1e-3, evitar_flutuacao=eh_idle)) > 0.0:
                        inseriu_clamp = True
                if inseriu_clamp:
                    for fc in _iter_action_fcurves(acao, rig_obj.animation_data):
                        for kp in fc.keyframe_points:
                            kp.interpolation = "BEZIER"
                            kp.handle_left_type = "AUTO_CLAMPED"
                            kp.handle_right_type = "AUTO_CLAMPED"
                        fc.update()

            track = rig_obj.animation_data.nla_tracks.new()
            track.name = nome
            inicio = int(acao.frame_range[0]) if _iter_action_fcurves(acao, rig_obj.animation_data) else 1
            strip = track.strips.new(nome, inicio, acao)
            if hasattr(strip, "action_slot") and strip.action_slot is None and getattr(acao, "slots", None):
                strip.action_slot = acao.slots[0]
            strip.name = nome
            track.mute = True

            rig_obj.animation_data.action = None
            for pb in rig_obj.pose.bones:
                pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                pb.location = (0.0, 0.0, 0.0)

            max_frame_end = max(max_frame_end, 1 + frames)
            geradas.append(
                {
                    "nome": nome,
                    "duracao_s": duracao_s,
                    "ossos": list(clipe.get("ossos") or []),
                    "frames": frames,
                }
            )

        cena.frame_start = 1
        cena.frame_end = max_frame_end
    finally:
        cena.render.fps = fps_orig
        cena.frame_set(frame_orig)
    return geradas
