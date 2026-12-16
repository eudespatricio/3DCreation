"""Ajuste natural de pose (caimento gravitacional, bake de rest pose e ground clamp FK) para Blender 5.2."""

from __future__ import annotations

from array import array
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

if __package__:
    from .autorig_const import _OSSOS_ASA, _OSSOS_PATA
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from autorig_const import _OSSOS_ASA, _OSSOS_PATA



if __package__:
    from .autorig_pose_calculo import (  # noqa: F401
        PRESETS_POSTURA,
        _BASE_PRESETS_POSTURA,
        _CLIPES_NO_CHAO,
        _OSSOS_PE_CLAMP,
        _resolver_bracos_e_pernas,
        calcular_caimento_braco_rig,
        aducao_base_marcha,
        calcular_aducao_perna_rig,
        peso_gravidade_clipe,
        altura_rig_e_chao,
        resolver_postura_perfil,
        microvariacao_postura_seed,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from autorig_pose_calculo import (  # noqa: F401
        PRESETS_POSTURA,
        _BASE_PRESETS_POSTURA,
        _CLIPES_NO_CHAO,
        _OSSOS_PE_CLAMP,
        _resolver_bracos_e_pernas,
        calcular_caimento_braco_rig,
        aducao_base_marcha,
        calcular_aducao_perna_rig,
        peso_gravidade_clipe,
        altura_rig_e_chao,
        resolver_postura_perfil,
        microvariacao_postura_seed,
    )

def _medir_thetas_bracos(bones) -> tuple[float, float, float, float, float]:
    """Retorna (theta_medio, upper_l, upper_r, wrist_l, wrist_r) em graus no plano XZ."""
    arm_l, arm_r, low_l, low_r, _h, _ll, _lr = _resolver_bracos_e_pernas(bones)
    thetas: list[float] = []
    up_lados, wr_lados = [0.0, 0.0], [0.0, 0.0]
    for idx, (upper, lower) in enumerate(((arm_l, low_l), (arm_r, low_r))):
        if upper is None:
            continue
        p_mid = lower.head_local if lower is not None else upper.tail_local
        p_fim = lower.tail_local if lower is not None else upper.tail_local
        for dst, arr in ((p_mid, up_lados), (p_fim, wr_lados)):
            vec = dst - upper.head_local
            dx, dz = abs(float(vec.x)), float(-vec.z)
            if dx > 1e-6 or abs(dz) > 1e-6:
                arr[idx] = math.degrees(math.atan2(dx, dz))
        if up_lados[idx] > 0.0 or wr_lados[idx] > 0.0:
            thetas.append(max(up_lados[idx], wr_lados[idx]))
    media = sum(thetas) / len(thetas) if thetas else 0.0
    return media, up_lados[0], up_lados[1], wr_lados[0], wr_lados[1]


def assar_pose_rest_natural(
    obj,
    rig_obj,
    *,
    angulo_alvo_graus: float = 14.0,
    seed: int | None = None,
    postura_preset: str | None = None,
    autorig_ossos_mod=None,
) -> dict:
    """Assa pose rest natural relaxada (~14 deg) na malha e na armadura sem duplo caimento."""
    if obj is None or getattr(obj, "type", None) != "MESH" or rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return {"aplicado": False, "motivo": "objeto_invalido"}
    bones = rig_obj.data.bones
    if any(b.name in _OSSOS_ASA or b.name in _OSSOS_PATA or b.name == "MountSeat" for b in bones):
        return {"aplicado": False, "motivo": "criatura"}
    arm_l, arm_r, _low_l, _low_r, hips, leg_l, leg_r = _resolver_bracos_e_pernas(bones)
    if not (arm_l is not None and arm_r is not None and hips is not None and leg_l is not None):
        return {"aplicado": False, "motivo": "nao_humanoide"}
    theta_antes, up_l, up_r, wr_l, wr_r = _medir_thetas_bracos(bones)
    if theta_antes <= max(20.0, float(angulo_alvo_graus) + 6.0):
        return {"aplicado": False, "motivo": "braco_ja_relaxado", "theta_antes_graus": round(theta_antes, 4)}

    sh_half = 0.5 * (abs(float(arm_l.head_local.x)) + abs(float(arm_r.head_local.x)))
    hip_xs = [abs(float(b.head_local.x)) for b in (leg_l, leg_r) if b is not None]
    t_prop = max(0.0, min(1.0, ((sum(hip_xs) / len(hip_xs)) / max(sh_half, 1e-4) - 0.45) / 0.35))
    alvo_base = max(11.0, min(18.0, float(angulo_alvo_graus) + 2.5 * t_prop))
    var = microvariacao_postura_seed(seed=seed, postura_preset=postura_preset)
    alvo_l = max(11.0, min(18.5, alvo_base + float(var["delta_braco_e_graus"])))
    alvo_r = max(11.0, min(18.5, alvo_base + float(var["delta_braco_d_graus"])))
    delta_l = max(0.0, up_l - alvo_l) if up_l >= wr_l else min(max(0.0, up_l - 11.0), max(0.0, wr_l - alvo_l))
    delta_r = max(0.0, up_r - alvo_r) if up_r >= wr_r else min(max(0.0, up_r - 11.0), max(0.0, wr_r - alvo_r))
    flex_l = max(0.0, min(10.0, float(var["cotovelo_flex_e_graus"])))
    flex_r = max(0.0, min(10.0, float(var["cotovelo_flex_d_graus"])))

    if autorig_ossos_mod is None:
        if __package__:
            from . import autorig_ossos as autorig_ossos_mod  # type: ignore[no-redef]
        else:
            import autorig_ossos as autorig_ossos_mod  # type: ignore[no-redef]

    ativo_atual = getattr(bpy.context.view_layer.objects, "active", None)
    if ativo_atual is not None and getattr(ativo_atual, "mode", "OBJECT") != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    mod_estados: list[tuple[object, bool, bool | None]] = []
    temp_arm_mod = None
    if not any(m.type == "ARMATURE" and m.object is rig_obj for m in obj.modifiers):
        temp_arm_mod = obj.modifiers.new("_temp_postura_arm", "ARMATURE")
        temp_arm_mod.object = rig_obj
        temp_arm_mod.use_vertex_groups = True
        temp_arm_mod.use_deform_preserve_volume = True
    for mod in obj.modifiers:
        if mod is temp_arm_mod:
            continue
        pv = getattr(mod, "use_deform_preserve_volume", None) if mod.type == "ARMATURE" else None
        mod_estados.append((mod, bool(mod.show_viewport), pv))
        if mod.type == "ARMATURE":
            mod.show_viewport = True
            mod.use_deform_preserve_volume = True
        else:
            mod.show_viewport = False

    anim_data = getattr(rig_obj, "animation_data", None)
    orig_action = anim_data.action if anim_data is not None else None
    if anim_data is not None and orig_action is not None:
        anim_data.action = None

    def _restaurar_mods() -> None:
        for mod, sv, pv in mod_estados:
            mod.show_viewport = sv
            if pv is not None:
                mod.use_deform_preserve_volume = pv
        if temp_arm_mod is not None and temp_arm_mod.name in obj.modifiers:
            obj.modifiers.remove(temp_arm_mod)

    mods_restaurados = False
    try:
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = rig_obj
        rig_obj.select_set(True)
        bpy.ops.object.mode_set(mode="POSE")
        for pb in rig_obj.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.location = (0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)

        tem_ombro = "Shoulder.L" in bones and "Shoulder.R" in bones
        frac_sh, frac_ua = (0.25, 0.75) if tem_ombro else (0.0, 1.0)
        for lado, sgn, d_tot, flex_deg in (("L", -1.0, delta_l, flex_l), ("R", 1.0, delta_r, flex_r)):
            if tem_ombro and (pb_sh := rig_obj.pose.bones.get(f"Shoulder.{lado}")) is not None:
                q_m = pb_sh.bone.matrix_local.to_3x3().to_quaternion()
                pb_sh.rotation_quaternion = (q_m.inverted() @ Quaternion((0.0, 1.0, 0.0), sgn * math.radians(d_tot * frac_sh)) @ q_m).normalized()
            ua_nome = f"UpperArm.{lado}" if f"UpperArm.{lado}" in rig_obj.pose.bones else ("LeftUpperArm" if lado == "L" else "RightUpperArm")
            if (pb_ua := rig_obj.pose.bones.get(ua_nome)) is not None:
                q_m = pb_ua.bone.matrix_local.to_3x3().to_quaternion()
                pb_ua.rotation_quaternion = (q_m.inverted() @ Quaternion((0.0, 1.0, 0.0), sgn * math.radians(d_tot * frac_ua)) @ q_m).normalized()
            la_nome = f"LowerArm.{lado}" if f"LowerArm.{lado}" in rig_obj.pose.bones else ("LeftLowerArm" if lado == "L" else "RightLowerArm")
            if flex_deg > 1e-6 and (pb_la := rig_obj.pose.bones.get(la_nome)) is not None:
                pb_la.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(flex_deg))

        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(deps)
        eval_mesh = eval_obj.to_mesh()
        try:
            n_verts = len(obj.data.vertices)
            if len(eval_mesh.vertices) != n_verts:
                raise RuntimeError(f"contagem de vertices divergiu no bake natural: {len(eval_mesh.vertices)} != {n_verts}")
            buf = array("f", [0.0]) * (n_verts * 3)
            eval_mesh.vertices.foreach_get("co", buf)
            obj.data.vertices.foreach_set("co", buf)
            obj.data.update()
        finally:
            eval_obj.to_mesh_clear()

        _restaurar_mods()
        mods_restaurados = True
        bpy.ops.pose.armature_apply(selected=False)
        for pb in rig_obj.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.location = (0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)
        bpy.ops.object.mode_set(mode="OBJECT")
        rig_obj.select_set(False)
        autorig_ossos_mod._alinhar_roll_ossos(rig_obj)
        bpy.context.view_layer.update()
    finally:
        if not mods_restaurados:
            _restaurar_mods()
        if anim_data is not None and orig_action is not None:
            anim_data.action = orig_action
        if getattr(rig_obj, "mode", "OBJECT") != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

    theta_depois = _medir_thetas_bracos(rig_obj.data.bones)[0]
    return {
        "aplicado": True,
        "modo_rest": "natural_relaxada",
        "preset": var["preset"],
        "theta_antes_graus": round(theta_antes, 4),
        "theta_depois_graus": round(theta_depois, 4),
        "angulo_alvo_graus": round(alvo_base, 4),
    }


def aplicar_ground_clamp_fk(
    rig_obj,
    nome_clipe: str,
    z_chao: float,
    *,
    frame: int | None = None,
    tol: float = 1e-4,
    evitar_flutuacao: bool = False,
    forcar: bool = False,
) -> float:
    """Impede que pes/dedos afundem abaixo de ``z_chao`` (e evita flutuacao em idle)."""
    nome = str(nome_clipe or "").strip().lower()
    if not forcar and nome not in _CLIPES_NO_CHAO:
        return 0.0
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return 0.0

    bpy.context.view_layer.update()
    zs_pe: list[float] = []
    rig_mw = rig_obj.matrix_world
    for nome_pe in _OSSOS_PE_CLAMP:
        pb = rig_obj.pose.bones.get(nome_pe)
        if pb is None:
            continue
        m_pose_w = rig_mw @ pb.matrix
        zs_pe.append(float(m_pose_w.translation.z))
        zs_pe.append(float((m_pose_w @ Vector((0.0, pb.bone.length, 0.0))).z))

    if not zs_pe:
        return 0.0
    min_z = min(zs_pe)
    if evitar_flutuacao:
        if abs(min_z - float(z_chao)) <= tol:
            return 0.0
    elif min_z >= float(z_chao) - tol:
        return 0.0

    shift = float(z_chao) - min_z
    pb_root = rig_obj.pose.bones.get("Hips") or rig_obj.pose.bones.get("LowerTorso")
    if pb_root is None:
        return 0.0

    shift_arm = rig_mw.to_3x3().inverted_safe() @ Vector((0.0, 0.0, shift))
    delta_local = pb_root.bone.matrix_local.to_3x3().inverted_safe() @ shift_arm
    pb_root.location = pb_root.location + delta_local
    frame_eff = int(bpy.context.scene.frame_current if frame is None else frame)
    pb_root.keyframe_insert("location", frame=frame_eff)
    return float(shift)
