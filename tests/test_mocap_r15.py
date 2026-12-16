"""Mocap r15. """

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from forge3d import (
    profiles,
    rbx_anim,
    rbx_xml,
)
from tests.test_mocap_fase0_contratos import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_mocap_fase0_contratos import (
    _mat3_angle_deg,
    _motion_clip_minimo,
    _q_axis_deg,
    _q_mul,
)

# ------------------------------------------------------------------ 4. Roblox rbx_anim


def _extrair_poses_kf(seq_el: ET.Element, kf_idx: int = 0) -> dict[str, tuple[float, list[float]]]:
    kfs = seq_el.findall("Item[@class='Keyframe']")
    out: dict[str, tuple[float, list[float]]] = {}
    for pose in kfs[kf_idx].iter("Item"):
        if pose.get("class") != "Pose":
            continue
        nome = pose.findtext("Properties/string[@name='Name']") or ""
        w = float(pose.findtext("Properties/float[@name='Weight']") or 0.0)
        cf = pose.find("Properties/CoordinateFrame[@name='CFrame']")
        mat = [
            float(cf.findtext(f"R{i}{j}") or (1.0 if i == j else 0.0))
            for i in range(3)
            for j in range(3)
        ] if cf is not None else [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
        out[nome] = (w, mat)
    return out


def test_rbx_anim_mocap_motor6d_vs_bone_e_bypass_procedural(tmp_path: Path) -> None:
    from forge3d import motion_clip

    perfil_rbx = profiles.carregar("roblox-r15")
    q_torso = _q_axis_deg((1.0, 0.2, 0.3), 28.0)
    q_arm_l = _q_axis_deg((0.0, 1.0, 0.4), 32.0)

    mc = _motion_clip_minimo(
        nome="idle",
        pose_rest="natural_14",
        loop=True,
        frames=[
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "tronco": [1.0, 0.0, 0.0, 0.0],
                    "braco_e": [1.0, 0.0, 0.0, 0.0],
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            },
            {
                "t_s": 0.5,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "tronco": list(q_torso),
                    "braco_e": list(q_arm_l),
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            },
        ],
    )
    clipe_pipe = motion_clip.converter_para_clipe_pipeline(mc, perfil_rbx, "r15@1")
    assert clipe_pipe["eh_mocap"] is True

    seq_m = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clipe_pipe, 1, modo_rig="motor6d")[0]))
    seq_b = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clipe_pipe, 1, modo_rig="bone")[0]))

    assert int(seq_m.findtext("Properties/token[@name='Priority']") or -1) == 0
    assert int(seq_b.findtext("Properties/token[@name='Priority']") or -1) == 0

    poses_m = _extrair_poses_kf(seq_m, 1)
    poses_b = _extrair_poses_kf(seq_b, 1)
    assert poses_m["HumanoidRootPart"][0] == pytest.approx(0.0)
    assert poses_b["HumanoidRootPart"][0] == pytest.approx(0.0)

    # motor6d: conjugacao exata (w, x, z, -y) de D_arm
    m_esp_torso = rbx_xml._quat_para_mat3((q_torso[0], q_torso[1], q_torso[3], -q_torso[2]))
    m_esp_arm = rbx_xml._quat_para_mat3((q_arm_l[0], q_arm_l[1], q_arm_l[3], -q_arm_l[2]))
    assert poses_m["UpperTorso"][1] == pytest.approx(m_esp_torso, abs=1e-4)
    assert poses_m["LeftUpperArm"][1] == pytest.approx(m_esp_arm, abs=1e-4)

    # bone: em UpperTorso vertical (+Z_bl -> +Y_loc, -Y_bl -> +Z_loc), local frame coincide com (w, x, z, -y)
    assert poses_b["UpperTorso"][1] == pytest.approx(m_esp_torso, abs=1e-4)
    assert _mat3_angle_deg(poses_b["LeftUpperArm"][1]) == pytest.approx(32.0, abs=0.2)
    # Em LeftUpperArm (eixo do osso inclinado ~14 deg), frame local do osso difere do motor6d Y-up
    assert not all(abs(a - b) < 1e-3 for a, b in zip(poses_b["LeftUpperArm"][1], poses_m["LeftUpperArm"][1]))

    # Bypass de caimento_natural e aducao/counter-roll de marcha para clipe mocap "walk"
    anc_wide = {
        "Head": [0.0, 1.84, 0.0],
        "UpperTorso": [0.0, 1.35, 0.0],
        "LowerTorso": [0.0, 0.98, 0.0],
        "LeftUpperArm": [-0.24, 1.45, 0.0],
        "LeftLowerArm": [-0.54, 1.45, 0.0],
        "LeftHand": [-0.82, 1.45, 0.0],
        "RightUpperArm": [0.24, 1.45, 0.0],
        "RightLowerArm": [0.54, 1.45, 0.0],
        "RightHand": [0.82, 1.45, 0.0],
        "LeftUpperLeg": [-0.22, 0.92, 0.0],
        "RightUpperLeg": [0.22, 0.92, 0.0],
        "LeftFoot": [-0.22, 0.04, 0.0],
        "RightFoot": [0.22, 0.04, 0.0],
    }
    mc_walk_id = _motion_clip_minimo(
        nome="walk",
        pose_rest="apose_45",
        loop=True,
        frames=[
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "braco_e": [1.0, 0.0, 0.0, 0.0],
                    "braco_d": [1.0, 0.0, 0.0, 0.0],
                    "perna_e": [1.0, 0.0, 0.0, 0.0],
                    "pe_e": [1.0, 0.0, 0.0, 0.0],
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            }
        ],
    )
    walk_pipe = motion_clip.converter_para_clipe_pipeline(mc_walk_id, perfil_rbx, "r15@1")
    seq_walk = ET.fromstring("\n".join(rbx_anim._sequencia_xml(walk_pipe, 1, ancoras=anc_wide, modo_rig="motor6d")[0]))
    poses_w = _extrair_poses_kf(seq_walk, 0)
    ident = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    for parte_chk in ("LeftUpperArm", "RightUpperArm", "LeftUpperLeg", "RightUpperLeg", "LeftFoot", "RightFoot"):
        assert poses_w[parte_chk][1] == pytest.approx(ident, abs=1e-4)


def test_rbx_anim_r15_collapse_2_para_1(tmp_path: Path) -> None:
    q_col = _q_axis_deg((1.0, 0.0, 0.0), 15.0)
    q_tro = _q_axis_deg((1.0, 0.0, 0.0), 20.0)
    q_omb = _q_axis_deg((0.0, 1.0, 0.0), 10.0)
    q_bra = _q_axis_deg((0.0, 1.0, 0.0), 25.0)

    mc = _motion_clip_minimo(
        nome="collapse_teste",
        pose_rest="natural_14",
        loop=False,
        frames=[
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "coluna": list(q_col),
                    "tronco": list(q_tro),
                    "ombro_e": list(q_omb),
                    "braco_e": list(q_bra),
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            }
        ],
    )
    out_rbxmx = tmp_path / "collapse.rbxmx"
    rbx_anim.exportar_motion_clip_rbxmx(mc, out_rbxmx, modo_rig="motor6d")
    seq = ET.fromstring(out_rbxmx.read_text(encoding="utf-8")).find(".//Item[@class='KeyframeSequence']")
    assert seq is not None
    poses = _extrair_poses_kf(seq, 0)

    # Coluna(15) + Tronco(20) = 35 deg em UpperTorso (nao sobrescrito para 20 deg)
    assert _mat3_angle_deg(poses["UpperTorso"][1]) == pytest.approx(35.0, abs=0.2)
    # Ombro(10) + Braco(25) = 35 deg em LeftUpperArm
    assert _mat3_angle_deg(poses["LeftUpperArm"][1]) == pytest.approx(35.0, abs=0.2)

    # Caso nao-colinear: coluna Z=15 deg, tronco X=20 deg -> composicao exata D(tronco) = q_z(15)*q_x(20)
    q_col_nc = _q_axis_deg((0.0, 0.0, 1.0), 15.0)
    q_tro_nc = _q_axis_deg((1.0, 0.0, 0.0), 20.0)
    q_comp = _q_mul(q_col_nc, q_tro_nc)
    mc_nc = _motion_clip_minimo(
        nome="collapse_nc",
        pose_rest="natural_14",
        frames=[
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {"quadril": [1.0, 0.0, 0.0, 0.0], "coluna": list(q_col_nc), "tronco": list(q_tro_nc)},
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            }
        ],
    )
    out_nc = tmp_path / "collapse_nc.rbxmx"
    rbx_anim.exportar_motion_clip_rbxmx(mc_nc, out_nc, modo_rig="motor6d")
    seq_nc = ET.fromstring(out_nc.read_text(encoding="utf-8")).find(".//Item[@class='KeyframeSequence']")
    assert seq_nc is not None
    poses_nc = _extrair_poses_kf(seq_nc, 0)
    m_esp_nc = rbx_xml._quat_para_mat3((q_comp[0], q_comp[1], q_comp[3], -q_comp[2]))
    assert poses_nc["UpperTorso"][1] == pytest.approx(m_esp_nc, abs=1e-4)
