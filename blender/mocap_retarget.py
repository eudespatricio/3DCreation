"""Retargeting MoCap deterministico para Blender 5.2.5 LTS (rest-pose + IK 2-ossos + Slotted Actions, I9)."""
from __future__ import annotations

import json, math, os, sys, traceback  # noqa: E401
from statistics import median
from typing import Any

import bpy
from mathutils import Quaternion, Vector

if __package__:
    from .autorig_anim_sockets import _iter_action_fcurves
    from .autorig_pose_natural import altura_rig_e_chao, aplicar_ground_clamp_fk
    from .postprocess_lod_col import _tem_normal_map, exportar
    from .postprocess_scene import _detectar_esqueleto_pelos_ossos, _limpar_objetos_gltf_internos, jsave, objetos_malha
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from autorig_anim_sockets import _iter_action_fcurves
    from autorig_pose_natural import altura_rig_e_chao, aplicar_ground_clamp_fk
    from postprocess_lod_col import _tem_normal_map, exportar
    from postprocess_scene import _detectar_esqueleto_pelos_ossos, _limpar_objetos_gltf_internos, jsave, objetos_malha

PAI_SEMANTICO: dict[str, str | None] = {
    "raiz": None, "quadril": "raiz", "coluna": "quadril", "tronco": "coluna", "pescoco": "tronco", "cabeca": "pescoco",
    "ombro_e": "tronco", "braco_e": "ombro_e", "antebraco_e": "braco_e", "mao_e": "antebraco_e",
    "ombro_d": "tronco", "braco_d": "ombro_d", "antebraco_d": "braco_d", "mao_d": "antebraco_d",
    "perna_e": "quadril", "canela_e": "perna_e", "pe_e": "canela_e", "dedo_pe_e": "pe_e",
    "perna_d": "quadril", "canela_d": "perna_d", "pe_d": "canela_d", "dedo_pe_d": "pe_d",
}
_GODOT_BASE = {
    "raiz": "Root", "quadril": "Hips", "coluna": "Spine1", "tronco": "Chest", "pescoco": "Neck", "cabeca": "Head",
    "ombro_e": "Shoulder.L", "braco_e": "UpperArm.L", "antebraco_e": "LowerArm.L", "mao_e": "Hand.L",
    "ombro_d": "Shoulder.R", "braco_d": "UpperArm.R", "antebraco_d": "LowerArm.R", "mao_d": "Hand.R",
    "perna_e": "UpperLeg.L", "canela_e": "LowerLeg.L", "pe_e": "Foot.L", "dedo_pe_e": "Toe.L",
    "perna_d": "UpperLeg.R", "canela_d": "LowerLeg.R", "pe_d": "Foot.R", "dedo_pe_d": "Toe.R",
}
_RETARGET_PADRAO: dict[str, dict[str, str]] = {
    "godot-humanoid@1": _GODOT_BASE,
    "godot-humanoid-aa@1": {**_GODOT_BASE, "coluna": "Spine"},
    "r15@1": {
        "raiz": "HumanoidRootPart", "quadril": "LowerTorso", "coluna": "UpperTorso", "tronco": "UpperTorso", "cabeca": "Head",
        "ombro_e": "LeftUpperArm", "braco_e": "LeftUpperArm", "antebraco_e": "LeftLowerArm", "mao_e": "LeftHand",
        "ombro_d": "RightUpperArm", "braco_d": "RightUpperArm", "antebraco_d": "RightLowerArm", "mao_d": "RightHand",
        "perna_e": "LeftUpperLeg", "canela_e": "LeftLowerLeg", "pe_e": "LeftFoot",
        "perna_d": "RightUpperLeg", "canela_d": "RightLowerLeg", "pe_d": "RightFoot",
    },
}
_FILHO_CADEIA_MEMBRO: dict[str, str] = {
    "UpperArm.L": "LowerArm.L", "LowerArm.L": "Hand.L", "UpperArm.R": "LowerArm.R", "LowerArm.R": "Hand.R",
    "LeftUpperArm": "LeftLowerArm", "LeftLowerArm": "LeftHand", "RightUpperArm": "RightLowerArm", "RightLowerArm": "RightHand",
    "UpperLeg.L": "LowerLeg.L", "LowerLeg.L": "Foot.L", "UpperLeg.R": "LowerLeg.R", "LowerLeg.R": "Foot.R",
    "LeftUpperLeg": "LeftLowerLeg", "LeftLowerLeg": "LeftFoot", "RightUpperLeg": "RightLowerLeg", "RightLowerLeg": "RightFoot",
}
_RAIZES_ESTATICAS = frozenset({"Root", "HumanoidRootPart"})


def _profundidade_semantica(sem: str) -> int:
    prof, cur, vistos = 0, sem, set()
    while cur is not None and cur not in vistos:
        vistos.add(cur)
        cur = PAI_SEMANTICO.get(cur)  # type: ignore[assignment]
        prof += int(cur is not None)
    return prof


def _compor_deltas_armadura(rot_frame: dict[str, Any]) -> dict[str, Quaternion]:
    memo: dict[str, Quaternion] = {}
    ident = Quaternion((1.0, 0.0, 0.0, 0.0))
    for s in (*PAI_SEMANTICO, *(str(k) for k in rot_frame if k not in PAI_SEMANTICO)):
        raw = rot_frame.get(s)
        q_loc = Quaternion(tuple(float(raw[i]) for i in range(4))).normalized() if isinstance(raw, (list, tuple)) and len(raw) == 4 else ident.copy()
        pai = PAI_SEMANTICO.get(s)
        memo[s] = (memo[pai] @ q_loc).normalized() if (pai is not None and pai in memo) else q_loc
    return memo


def _vetores_rest_canonicos(pose_rest: str, custom: dict[str, Any] | None = None) -> dict[str, Vector]:
    ang = {"tpose": 90.0, "apose_45": 45.0, "natural_14": 14.0, "custom": 45.0}.get(pose_rest, 45.0)
    sx, cz = math.sin(math.radians(ang)), math.cos(math.radians(ang))
    arm_l, arm_r = Vector((-sx, 0.0, -cz)).normalized(), Vector((sx, 0.0, -cz)).normalized()
    up, dn, fwd = Vector((0.0, 0.0, 1.0)), Vector((0.0, 0.0, -1.0)), Vector((0.0, 1.0, 0.0))
    base: dict[str, Vector] = {
        "raiz": up.copy(), "quadril": up.copy(), "coluna": up.copy(), "tronco": up.copy(), "pescoco": up.copy(), "cabeca": up.copy(),
        "ombro_e": Vector((-1.0, 0.0, 0.0)), "braco_e": arm_l, "antebraco_e": arm_l.copy(), "mao_e": arm_l.copy(),
        "ombro_d": Vector((1.0, 0.0, 0.0)), "braco_d": arm_r, "antebraco_d": arm_r.copy(), "mao_d": arm_r.copy(),
        "perna_e": dn.copy(), "canela_e": dn.copy(), "pe_e": fwd.copy(), "dedo_pe_e": fwd.copy(),
        "perna_d": dn.copy(), "canela_d": dn.copy(), "pe_d": fwd.copy(), "dedo_pe_d": fwd.copy(),
    }
    if isinstance(custom, dict):
        for k, rv in custom.items():
            if isinstance(rv, (list, tuple)) and len(rv) == 3 and (v := Vector((float(rv[0]), float(rv[1]), float(rv[2])))).length > 1e-8:
                base[str(k)] = v.normalized()
    return base


def _resolver_retarget_rig(rig_obj, perfil: dict | None) -> dict[str, str]:
    esq = _detectar_esqueleto_pelos_ossos(rig_obj) or (str((perfil.get("rig") or {}).get("esqueleto_padrao") or "") if isinstance(perfil, dict) else "")
    esq_eff = esq or "godot-humanoid@1"
    mapa = dict(_RETARGET_PADRAO.get(esq_eff, {}))
    if isinstance(perfil, dict) and isinstance(mapa_p := ((perfil.get("rig") or {}).get("retarget") or {}).get(esq_eff), dict):
        mapa.update({str(k): str(v) for k, v in mapa_p.items() if v})
    nomes_ossos = {b.name for b in rig_obj.data.bones}
    return {sem: dst for sem, dst in mapa.items() if dst in nomes_ossos}


def _vetor_rest_osso_destino(rig_obj, nome_osso: str) -> Vector:
    bones, bone, filho = rig_obj.data.bones, rig_obj.data.bones[nome_osso], _FILHO_CADEIA_MEMBRO.get(nome_osso)
    if filho and filho in bones and (delta := bones[filho].head_local - bone.head_local).length > 1e-5:
        return delta.normalized()
    return vec.normalized() if (vec := bone.tail_local - bone.head_local).length > 1e-8 else Vector((0.0, 0.0, 1.0))


def _ordem_ossos_topologica(rig_obj) -> list[str]:
    ordem, vistos = [], set()
    def _visitar(b) -> None:
        if b.name not in vistos:
            if b.parent is not None:
                _visitar(b.parent)
            vistos.add(b.name)
            ordem.append(b.name)
    for b in rig_obj.data.bones:
        _visitar(b)
    return ordem


def _resolver_cadeia_perna(rig_obj, lado: str) -> tuple[Any, Any, Any] | None:
    pbs = rig_obj.pose.bones
    cands = (("UpperLeg.L", "LowerLeg.L", "Foot.L"), ("LeftUpperLeg", "LeftLowerLeg", "LeftFoot")) if lado == "e" else (("UpperLeg.R", "LowerLeg.R", "Foot.R"), ("RightUpperLeg", "RightLowerLeg", "RightFoot"))
    return next(((pbs[u], pbs[l_n], pbs[f]) for u, l_n, f in cands if u in pbs and l_n in pbs and f in pbs), None)


def _planejar_ik_lado(
    frames_mc: list[dict], ankle_seq: list[Vector], foot_seq: list[Quaternion], pb_ft, ankle_rest_z: float, rig_h: float, fps: float, lado: str, *, loop: bool = False
) -> list[tuple[float, Vector, Quaternion | None]]:
    """Detecta janelas de apoio e devolve (peso_ik, alvo_ankle_world, quat_lock_pe_arm) por frame."""
    n = len(frames_mc)
    if n == 0:
        return []
    seam_dup = bool(loop and n > 2 and (ankle_seq[-1] - ankle_seq[0]).length <= 2e-3 * max(rig_h, 0.25))
    p = (n - 1) if seam_dup else n
    if any(isinstance(f.get("contato_pe"), dict) and lado in f["contato_pe"] for f in frames_mc):
        contato = [bool((frames_mc[k].get("contato_pe") or {}).get(lado, False)) for k in range(p)]
        if seam_dup:
            contato[0] = contato[0] or bool((frames_mc[-1].get("contato_pe") or {}).get(lado, False))
    else:
        dt, lim_z, lim_v = 1.0 / max(1.0, fps), ankle_rest_z + 0.032 * max(rig_h, 0.25), 0.80 * max(rig_h, 0.25)
        def _vel_pe(idx: int) -> float:
            if p < 2:
                return 0.0
            if loop:
                return 0.5 * ((ankle_seq[idx] - ankle_seq[(idx - 1) % p]).length + (ankle_seq[(idx + 1) % p] - ankle_seq[idx]).length) / dt
            return (ankle_seq[1] - ankle_seq[0]).length / dt if idx == 0 else (ankle_seq[idx] - ankle_seq[idx - 1]).length / dt
        contato = [ankle_seq[k].z <= lim_z and _vel_pe(k) <= lim_v for k in range(p)]
    janelas, i = [], 0
    while i < p:
        if not contato[i]:
            i += 1
            continue
        j = i
        while j + 1 < p and contato[j + 1]:
            j += 1
        janelas.append(list(range(i, j + 1)))
        i = j + 1
    if loop and len(janelas) >= 2 and janelas[0][0] == 0 and janelas[-1][-1] == p - 1:
        janelas[0] = janelas[-1] + janelas[0]
        janelas.pop()

    ident, m_rest_ft = Quaternion((1.0, 0.0, 0.0, 0.0)), pb_ft.bone.matrix_local.to_3x3().normalized()
    y_rest_xy = Vector((float(m_rest_ft[0][1]), float(m_rest_ft[1][1]), 0.0))
    pesos, alvos, rots = [0.0] * n, [pt.copy() for pt in ankle_seq], [None] * n
    for idxs in janelas:
        lock_pt = Vector((float(median(ankle_seq[k].x for k in idxs)), float(median(ankle_seq[k].y for k in idxs)), ankle_rest_z))
        y_fk = foot_seq[idxs[len(idxs) // 2]].to_matrix() @ Vector((0.0, 1.0, 0.0))
        y_fk_xy = Vector((float(y_fk.x), float(y_fk.y), 0.0))
        q_yaw = y_rest_xy.normalized().rotation_difference(y_fk_xy.normalized()) if y_rest_xy.length > 1e-6 and y_fk_xy.length > 1e-6 else ident
        q_lock = (q_yaw.to_matrix() @ m_rest_ft).to_quaternion().normalized()
        for k in idxs:
            pesos[k], alvos[k], rots[k] = 1.0, lock_pt.copy(), q_lock
        for off, w_r in ((1, 0.65), (2, 0.30)):
            for raw_b in (idxs[0] - off, idxs[-1] + off):
                idx_b = (raw_b % p) if loop else raw_b
                if 0 <= idx_b < p and not contato[idx_b] and w_r > pesos[idx_b]:
                    pesos[idx_b], alvos[idx_b], rots[idx_b] = w_r, lock_pt.copy(), q_lock
    if seam_dup:
        pesos[-1], alvos[-1], rots[-1] = pesos[0], alvos[0].copy(), rots[0]
    return [(pesos[k], alvos[k], rots[k]) for k in range(n)]


def _aplicar_ik_perna_2ossos(rig_obj, pb_up, pb_lo, pb_ft, alvo_world: Vector, peso: float, q_foot_lock_arm: Quaternion | None) -> None:
    """Resolve IK analitico 2-ossos em UpperLeg+LowerLeg (joelho <= 0 para +Y_arm, alcance <= 0.995*(L1+L2))."""
    if peso <= 1e-6:
        return
    alvo_lock_arm = rig_obj.matrix_world.inverted_safe() @ alvo_world
    h_pos, k_fk, a_fk = pb_up.matrix.translation.copy(), pb_lo.matrix.translation.copy(), pb_ft.matrix.translation.copy()
    l1, l2 = (k_fk - h_pos).length, (a_fk - k_fk).length
    if l1 <= 1e-6 or l2 <= 1e-6:
        return

    t_arm = a_fk.lerp(alvo_lock_arm, max(0.0, min(1.0, peso)))
    vec_d = t_arm - h_pos
    dist, max_reach, min_reach = vec_d.length, 0.995 * (l1 + l2), abs(l1 - l2) + 1e-4 * (l1 + l2)
    if dist > max_reach and dist > 1e-8:
        t_arm, dist = h_pos + vec_d.normalized() * max_reach, max_reach
    elif dist < min_reach and dist > 1e-8:
        t_arm, dist = h_pos + vec_d.normalized() * min_reach, min_reach
    if dist <= 1e-8:
        return

    u_dir = (t_arm - h_pos).normalized()
    cos_a = max(-1.0, min(1.0, (l1 * l1 + dist * dist - l2 * l2) / (2.0 * l1 * dist)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    r_up_fk, r_lo_fk, r_ft_fk = pb_up.matrix.to_3x3().normalized(), pb_lo.matrix.to_3x3().normalized(), pb_ft.matrix.to_3x3().normalized()

    # Joelho humano flexiona exclusivamente para frente (+z_bone de UpperLeg em autorig_ossos = +Y_arm).
    fwd_pole = (r_up_fk @ Vector((0.0, 0.0, 1.0))).normalized()
    fwd_pole = -fwd_pole if fwd_pole.y < -0.2 else fwd_pole
    u_fk = (a_fk - h_pos).normalized() if (a_fk - h_pos).length > 1e-6 else u_dir
    v_fk = (k_fk - h_pos) - u_fk * (k_fk - h_pos).dot(u_fk)
    pole_raw = v_fk if v_fk.dot(fwd_pole) > 0.02 * l1 else fwd_pole
    pole_perp = pole_raw - u_dir * pole_raw.dot(u_dir)
    if pole_perp.length <= 1e-6:
        pole_perp = fwd_pole - u_dir * fwd_pole.dot(u_dir)
    if pole_perp.length <= 1e-6:
        pole_perp = Vector((0.0, 1.0, 0.0)) - u_dir * u_dir.y
    pole_unit = -pole_perp.normalized() if pole_perp.normalized().dot(fwd_pole) < 0.0 else pole_perp.normalized()
    k_ik = h_pos + (u_dir * cos_a + pole_unit * sin_a) * l1
    q_sw_up = (k_fk - h_pos).normalized().rotation_difference((k_ik - h_pos).normalized())
    r_up_ik, r_lo_base = (q_sw_up.to_matrix() @ r_up_fk).normalized(), (q_sw_up.to_matrix() @ r_lo_fk).normalized()
    r_lo_ik = ((r_lo_base @ Vector((0.0, 1.0, 0.0))).normalized().rotation_difference((t_arm - k_ik).normalized()).to_matrix() @ r_lo_base).normalized()
    m_up_r, m_lo_r, m_ft_r = pb_up.bone.matrix_local.to_3x3().normalized(), pb_lo.bone.matrix_local.to_3x3().normalized(), pb_ft.bone.matrix_local.to_3x3().normalized()
    r_zero_up = (pb_up.parent.matrix.to_3x3().normalized() @ pb_up.parent.bone.matrix_local.to_3x3().normalized().inverted() @ m_up_r).normalized() if pb_up.parent else m_up_r
    pb_up.rotation_quaternion = (r_zero_up.inverted() @ r_up_ik).to_quaternion().normalized()
    pb_lo.rotation_quaternion = ((r_up_ik @ m_up_r.inverted() @ m_lo_r).normalized().inverted() @ r_lo_ik).to_quaternion().normalized()
    q_ft_fk = r_ft_fk.to_quaternion().normalized()
    q_ft_alvo = q_ft_fk.slerp(q_foot_lock_arm, max(0.0, min(1.0, peso))).normalized() if q_foot_lock_arm is not None else q_ft_fk
    pb_ft.rotation_quaternion = ((r_lo_ik @ m_lo_r.inverted() @ m_ft_r).normalized().inverted() @ q_ft_alvo.to_matrix()).to_quaternion().normalized()


def _extrair_motion_clip(clipe: dict) -> tuple[dict, str, bool, str]:
    if isinstance(clipe.get("motion_clip"), dict):
        mc = clipe["motion_clip"]
        return mc, str(clipe.get("nome") or mc.get("nome") or "mocap"), (bool(clipe["loop"]) if "loop" in clipe else bool(mc.get("loop", False))), str(clipe.get("origem_animacao") or "motion_clip")
    return clipe, str(clipe.get("nome") or "mocap"), bool(clipe.get("loop", False)), str(clipe.get("origem_animacao") or "motion_clip")


def _forcar_fcurves_linear(acao, anim_data) -> None:
    for fc in _iter_action_fcurves(acao, anim_data):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
        fc.update()


def retarget_clipes_mocap(
    rig_obj, clipes: list[dict], perfil: dict | None = None, *, aplicar_ik_pes: bool = True, aplicar_ground_clamp: bool = True
) -> list[dict]:
    """Aplica clipes MoCap (`motion_clip@1`) via conjugacao rest-pose, IK 2-ossos e Slotted Actions LINEAR."""
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE" or not clipes:
        return []
    cena = bpy.context.scene
    fps_orig, frame_orig = int(cena.render.fps), int(cena.frame_current)
    rig_obj.animation_data_create()
    anim_data = rig_obj.animation_data

    mapa = _resolver_retarget_rig(rig_obj, perfil)
    sem_por_dst: dict[str, list[str]] = {}
    for sem, dst in mapa.items():
        sem_por_dst.setdefault(dst, []).append(sem)
    s_distal = {dst: max(sems, key=_profundidade_semantica) for dst, sems in sem_por_dst.items()}
    ordem_ossos = _ordem_ossos_topologica(rig_obj)
    q_rest = {b.name: b.matrix_local.to_3x3().normalized().to_quaternion().normalized() for b in rig_obj.data.bones}
    u_dst_map = {dst: _vetor_rest_osso_destino(rig_obj, dst) for dst in s_distal}

    eh_humanoide, rig_height, z_chao = altura_rig_e_chao(rig_obj)
    pb_root = rig_obj.pose.bones.get(mapa.get("quadril", "")) or rig_obj.pose.bones.get("Hips") or rig_obj.pose.bones.get("LowerTorso")
    cadeia_e = _resolver_cadeia_perna(rig_obj, "e") if eh_humanoide else None
    cadeia_d = _resolver_cadeia_perna(rig_obj, "d") if eh_humanoide else None
    geradas: list[dict] = []
    max_frame_end, ident = int(cena.frame_end or 1), Quaternion((1.0, 0.0, 0.0, 0.0))

    try:
        for clipe_in in clipes:
            mc, nome, loop, origem_anim = _extrair_motion_clip(clipe_in)
            frames_mc = list(mc.get("frames") or [])
            if not frames_mc:
                continue
            fps = max(1, int(round(float(mc.get("fps") or clipe_in.get("fps") or 24.0))))
            cena.render.fps = fps
            duracao_s = float(mc.get("duracao_s") or clipe_in.get("duracao_s") or (len(frames_mc) / float(fps)))
            u_src_map = _vetores_rest_canonicos(str(mc.get("pose_rest_referencia") or "apose_45"), mc.get("vetores_rest_referencia"))
            escala_desl = max(0.1, min(20.0, rig_height / max(0.25, float(mc.get("escala_altura_origem_m") or 1.75)))) if rig_height > 1e-4 else 1.0

            c_arm: dict[str, Quaternion] = {}
            for dst, sem in s_distal.items():
                if dst in _RAIZES_ESTATICAS:
                    c_arm[dst] = ident.copy()
                else:
                    u_d, u_s = u_dst_map[dst], u_src_map.get(sem, u_dst_map[dst])
                    if sem in ("pe_e", "pe_d", "dedo_pe_e", "dedo_pe_d") and abs(float(u_s.z)) < 0.5:
                        ud_xy, us_xy = Vector((float(u_d.x), float(u_d.y), 0.0)), Vector((float(u_s.x), float(u_s.y), 0.0))
                        c_arm[dst] = ud_xy.normalized().rotation_difference(us_xy.normalized()).normalized() if ud_xy.length > 1e-6 and us_xy.length > 1e-6 else ident.copy()
                    else:
                        c_arm[dst] = u_d.rotation_difference(u_s).normalized()

            cand_rm = {anim_data.action} if (anim_data.action is not None and anim_data.action.name == nome) else set()
            if anim_data.action in cand_rm:
                anim_data.action = None
            for trk_old in [t for t in anim_data.nla_tracks if t.name == nome or any(s.name == nome or (s.action is not None and s.action.name == nome) for s in t.strips)]:
                cand_rm.update(s.action for s in trk_old.strips if s.action is not None)
                anim_data.nla_tracks.remove(trk_old)
            if (old_act := bpy.data.actions.get(nome)) is not None and old_act.users == 0:
                cand_rm.add(old_act)
            for act_rm in cand_rm:
                act_rm.use_fake_user = False
                if act_rm.users == 0:
                    bpy.data.actions.remove(act_rm)
            acao = bpy.data.actions.new(nome)
            acao.use_fake_user = True
            anim_data.action = acao
            if hasattr(anim_data, "action_slot") and getattr(acao, "slots", None):
                anim_data.action_slot = acao.slots[0]

            for pb in rig_obj.pose.bones:
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion, pb.location, pb.scale = ident.copy(), Vector((0.0, 0.0, 0.0)), Vector((1.0, 1.0, 1.0))

            fk_quats_seq, fk_root_loc_seq, ankle_e_seq, ankle_d_seq, foot_rot_e_seq, foot_rot_d_seq, frame_nums = [], [], [], [], [], [], []
            usar_ik = bool(aplicar_ik_pes and (cadeia_e is not None or cadeia_d is not None))
            ankle_e_rest_z = float((rig_obj.matrix_world @ cadeia_e[2].bone.head_local).z) if cadeia_e else z_chao
            ankle_d_rest_z = float((rig_obj.matrix_world @ cadeia_d[2].bone.head_local).z) if cadeia_d else z_chao
            for idx_f, f_mc in enumerate(frames_mc):
                fr_num = max(1 + int(round(float(f_mc.get("t_s", idx_f / float(fps))) * fps)), (frame_nums[-1] + 1) if frame_nums else 1)
                frame_nums.append(fr_num)
                d_src, d_dst, quats_frame = _compor_deltas_armadura(f_mc.get("rotacoes_quat_wxyz") or {}), {}, {}
                for b_nome in ordem_ossos:
                    pb = rig_obj.pose.bones[b_nome]
                    d_par = d_dst.get(pb.parent.name, ident) if pb.parent is not None else ident
                    if b_nome in s_distal and b_nome not in _RAIZES_ESTATICAS:
                        d_cur, r_r = (d_src.get(s_distal[b_nome], ident) @ c_arm[b_nome]).normalized(), q_rest[b_nome]
                        d_dst[b_nome] = d_cur
                        q_loc = (r_r.inverted() @ d_par.inverted() @ d_cur @ r_r).normalized()
                        pb.rotation_quaternion, quats_frame[b_nome] = q_loc, q_loc
                    else:
                        d_dst[b_nome], pb.rotation_quaternion = d_par, ident.copy()
                root_loc, desl_raw = Vector((0.0, 0.0, 0.0)), f_mc.get("deslocamento_raiz_m")
                if pb_root is not None and isinstance(desl_raw, (list, tuple)) and len(desl_raw) == 3:
                    root_loc = pb_root.bone.matrix_local.to_3x3().inverted_safe() @ (Vector((float(desl_raw[0]), float(desl_raw[1]), float(desl_raw[2]))) * escala_desl)
                    pb_root.location = root_loc
                if usar_ik:
                    bpy.context.view_layer.update()
                    if cadeia_e is not None:
                        ankle_e_seq.append((rig_obj.matrix_world @ cadeia_e[2].matrix.translation).copy())
                        foot_rot_e_seq.append(cadeia_e[2].matrix.to_3x3().normalized().to_quaternion().normalized())
                    if cadeia_d is not None:
                        ankle_d_seq.append((rig_obj.matrix_world @ cadeia_d[2].matrix.translation).copy())
                        foot_rot_d_seq.append(cadeia_d[2].matrix.to_3x3().normalized().to_quaternion().normalized())
                fk_quats_seq.append(quats_frame)
                fk_root_loc_seq.append(root_loc)

            plan_e = _planejar_ik_lado(frames_mc, ankle_e_seq, foot_rot_e_seq, cadeia_e[2], ankle_e_rest_z, rig_height, float(fps), "e", loop=loop) if (usar_ik and cadeia_e) else []
            plan_d = _planejar_ik_lado(frames_mc, ankle_d_seq, foot_rot_d_seq, cadeia_d[2], ankle_d_rest_z, rig_height, float(fps), "d", loop=loop) if (usar_ik and cadeia_d) else []
            seam_dup_fk = bool(loop and len(frame_nums) > 2 and max((1.0 - abs(float(fk_quats_seq[0][b].dot(fk_quats_seq[-1].get(b, ident)))) for b in fk_quats_seq[0]), default=0.0) <= 2e-4 and (fk_root_loc_seq[-1] - fk_root_loc_seq[0]).length <= 2e-3 * max(rig_height, 0.25))
            q_anterior, q_pose_f0, loc_root_f0 = {}, {}, None
            ossos_animados_set: set[str] = set()
            for idx_f, fr_num in enumerate(frame_nums):
                cena.frame_set(fr_num)
                for pb in rig_obj.pose.bones:
                    pb.rotation_quaternion, pb.location = ident.copy(), Vector((0.0, 0.0, 0.0))
                for b_nome, q_fk in fk_quats_seq[idx_f].items():
                    rig_obj.pose.bones[b_nome].rotation_quaternion = q_fk.copy()
                    ossos_animados_set.add(b_nome)
                if pb_root is not None:
                    pb_root.location = fk_root_loc_seq[idx_f].copy()
                    ossos_animados_set.add(pb_root.name)

                if usar_ik:
                    bpy.context.view_layer.update()
                    mw_inv = rig_obj.matrix_world.inverted_safe()
                    if pb_root is not None:
                        drop_z = 0.0
                        for cad, plan_l in ((cadeia_e, plan_e), (cadeia_d, plan_d)):
                            if cad is None or not plan_l or plan_l[idx_f][0] < 0.99:
                                continue
                            h_p, t_a = cad[0].matrix.translation, mw_inv @ plan_l[idx_f][1]
                            l_tot = 0.992 * ((cad[1].matrix.translation - h_p).length + (cad[2].matrix.translation - cad[1].matrix.translation).length)
                            d_xy2 = (h_p.x - t_a.x) ** 2 + (h_p.y - t_a.y) ** 2
                            if (h_p - t_a).length > l_tot and l_tot * l_tot > d_xy2 and h_p.z > t_a.z:
                                drop_z = max(drop_z, min(0.08 * l_tot, h_p.z - (t_a.z + math.sqrt(l_tot * l_tot - d_xy2))))
                        if drop_z > 1e-5:
                            pb_root.location = pb_root.location + (pb_root.bone.matrix_local.to_3x3().inverted_safe() @ Vector((0.0, 0.0, -drop_z)))
                            bpy.context.view_layer.update()

                    for cad, plan_l in ((cadeia_e, plan_e), (cadeia_d, plan_d)):
                        if cad is not None and plan_l[idx_f][0] > 0.0:
                            _aplicar_ik_perna_2ossos(rig_obj, cad[0], cad[1], cad[2], plan_l[idx_f][1], plan_l[idx_f][0], plan_l[idx_f][2])
                            ossos_animados_set.update(p.name for p in cad)

                eh_fecho = seam_dup_fk and idx_f == len(frame_nums) - 1
                for b_nome in sorted(ossos_animados_set):
                    pb = rig_obj.pose.bones[b_nome]
                    q_cur = q_pose_f0.get(b_nome, pb.rotation_quaternion).normalized() if eh_fecho else pb.rotation_quaternion.normalized()
                    if b_nome in q_anterior and q_cur.dot(q_anterior[b_nome]) < 0.0:
                        q_cur = -q_cur
                    q_anterior[b_nome] = q_cur.copy()
                    pb.rotation_quaternion = q_cur
                    pb.keyframe_insert("rotation_quaternion", frame=fr_num)
                if pb_root is not None:
                    pb_root.keyframe_insert("location", frame=fr_num)
                if aplicar_ground_clamp and pb_root is not None:
                    aplicar_ground_clamp_fk(rig_obj, nome, z_chao, frame=fr_num, tol=1e-4, forcar=True)
                if idx_f == 0:
                    q_pose_f0 = {b_n: rig_obj.pose.bones[b_n].rotation_quaternion.copy() for b_n in ossos_animados_set}
                    loc_root_f0 = pb_root.location.copy() if pb_root is not None else None
                elif eh_fecho and pb_root is not None and loc_root_f0 is not None:
                    pb_root.location = loc_root_f0.copy()
                    pb_root.keyframe_insert("location", frame=fr_num)

            _forcar_fcurves_linear(acao, anim_data)
            f_ini, f_fim = frame_nums[0], frame_nums[-1]
            if aplicar_ground_clamp and pb_root is not None and (f_fim - f_ini) > len(frame_nums):
                clamped_sub = False
                for fr_s in range(f_ini, f_fim + 1):
                    cena.frame_set(fr_s)
                    if abs(aplicar_ground_clamp_fk(rig_obj, nome, z_chao, frame=fr_s, tol=5e-4, forcar=True)) > 0.0:
                        clamped_sub = True
                if clamped_sub:
                    _forcar_fcurves_linear(acao, anim_data)

            if hasattr(anim_data, "action_slot") and anim_data.action_slot is None and getattr(acao, "slots", None):
                anim_data.action_slot = acao.slots[0]
            track = anim_data.nla_tracks.new()
            track.name = nome
            inicio = int(acao.frame_range[0]) if _iter_action_fcurves(acao, anim_data) else 1
            strip = track.strips.new(nome, inicio, acao)
            if hasattr(strip, "action_slot") and getattr(acao, "slots", None):
                strip.action_slot = acao.slots[0]
            strip.name = nome
            track.mute = True

            anim_data.action = None
            for pb in rig_obj.pose.bones:
                pb.rotation_quaternion, pb.location = ident.copy(), Vector((0.0, 0.0, 0.0))

            max_frame_end = max(max_frame_end, f_fim)
            geradas.append({
                "nome": nome, "duracao_s": round(duracao_s, 4), "ossos": sorted(ossos_animados_set),
                "frames": max(1, f_fim - f_ini), "loop": bool(loop), "origem_animacao": origem_anim,
            })

        cena.frame_start, cena.frame_end = 1, max_frame_end
    finally:
        cena.render.fps = fps_orig
        cena.frame_set(frame_orig)
    return geradas


def processar_job(job: dict) -> dict:
    """Executa retarget standalone sobre ``alvo_glb`` e exporta ``saida_glb`` (I9)."""
    alvo_glb, saida_glb = str(job["alvo_glb"]), str(job["saida_glb"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=alvo_glb)
    _limpar_objetos_gltf_internos()
    rig_obj = next((o for o in bpy.context.scene.objects if o.type == "ARMATURE"), None)
    if rig_obj is None:
        raise RuntimeError(f"alvo_glb nao contem Armature: {alvo_glb}")

    geradas = retarget_clipes_mocap(
        rig_obj, list(job.get("clipes") or []), perfil=job.get("perfil"),
        aplicar_ik_pes=bool(job.get("aplicar_ik_pes", True)), aplicar_ground_clamp=bool(job.get("aplicar_ground_clamp", True)),
    )
    malhas = objetos_malha()
    os.makedirs(os.path.dirname(os.path.abspath(saida_glb)), exist_ok=True)
    exportar(saida_glb, ([*malhas, rig_obj] if malhas else [rig_obj]), com_rig=True, com_animacao=True, export_tangents=_tem_normal_map(malhas), export_image_format="AUTO")
    return {"ok": True, "saida": saida_glb, "esqueleto": _detectar_esqueleto_pelos_ossos(rig_obj), "animacoes": geradas}


def main() -> int:
    if "--" not in sys.argv:
        print("uso: blender -b --factory-startup -P mocap_retarget.py -- <job.json>", file=sys.stderr)
        return 2
    with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as fh:
        job = json.load(fh)
    saida_res = str(job["saida_resultado"])
    try:
        res = processar_job(job)
    except Exception as exc:  # noqa: BLE001 - fronteira I9 exige gravar erro em resultado.json
        jsave(saida_res, {"ok": False, "erro": str(exc), "traceback": traceback.format_exc(limit=8)})
        print(f"FORGE3D_MOCAP_FALHOU: {exc}", file=sys.stderr)
        return 1
    jsave(saida_res, res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
