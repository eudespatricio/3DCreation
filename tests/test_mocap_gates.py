"""Mocap gates. """

from __future__ import annotations

from pathlib import Path

import pytest

from forge3d import (
    profiles,
    qc,
    qc_deformacao,
    qc_gates_ext,
    qc_midia,
    qc_roblox_anim,
    rbx_xml,
)
from tests._mocap_glb import (
    _skinned_glb_custom_anim,
)
from tests.test_mocap_fase0_contratos import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_mocap_fase0_contratos import (
    _motion_clip_minimo,
    _q_axis_deg,
)

# ------------------------------------------------------------------ 5. QC Gates G10, G14, G16


def test_g10_respeita_override_loop_explicito(tmp_path: Path) -> None:
    from forge3d import motion_clip

    def _rot_xyzw(deg: float) -> tuple[float, float, float, float]:
        w, x, y, z = _q_axis_deg((1.0, 0.0, 0.0), deg)
        return (x, y, z, w)

    tempos = [0.0, 0.3, 0.6, 1.0]
    rots = [_rot_xyzw(0.0), _rot_xyzw(15.0), _rot_xyzw(30.0), _rot_xyzw(45.0)]

    gltf_em, bin_em = _skinned_glb_custom_anim(anim_nome="custom_emote", tempos=tempos, rots_xyzw=rots)
    info_em = qc.analisar(gltf_em, bin_em)
    med_em = qc_midia.animacoes(gltf_em, bin_em, loop_por_nome={"custom_emote": True})
    assert med_em[0]["loop"] is True
    assert med_em[0]["loop_fechado"] is False

    gate_em, _ = qc_gates_ext._avaliar_g10(
        gltf_em,
        bin_em,
        {"animacoes": [{"nome": "custom_emote", "formato": "motion_clip", "loop": True}]},
        info_em,
        exigir_orientacao=True,
    )
    assert gate_em["status"] == "falhou"
    assert "custom_emote" in gate_em["medido"]["invalidos"]

    gltf_at, bin_at = _skinned_glb_custom_anim(anim_nome="custom_attack", tempos=tempos, rots_xyzw=rots)
    info_at = qc.analisar(gltf_at, bin_at)
    med_at = qc_midia.animacoes(gltf_at, bin_at, loop_por_nome={"custom_attack": False})
    assert med_at[0]["loop"] is False
    assert med_at[0]["loop_fechado"] is True

    gate_at, _ = qc_gates_ext._avaliar_g10(
        gltf_at,
        bin_at,
        {"animacoes": [{"nome": "custom_attack", "formato": "motion_clip", "loop": False}]},
        info_at,
        exigir_orientacao=True,
    )
    assert gate_at["status"] == "ok"

    # Regressao #20: omitir 'loop' em spec@7 le 'loop' do arquivo .motion.json no G10
    mc_true_p = tmp_path / "implicit_true.motion.json"
    mc_false_p = tmp_path / "implicit_false.motion.json"
    motion_clip.salvar_motion_clip(_motion_clip_minimo(nome="implicit_true", loop=True), mc_true_p)
    motion_clip.salvar_motion_clip(_motion_clip_minimo(nome="implicit_false", loop=False), mc_false_p)

    g_it, b_it = _skinned_glb_custom_anim(anim_nome="implicit_true", tempos=tempos, rots_xyzw=rots)
    gate_it, clipes_it = qc_gates_ext._avaliar_g10(
        g_it,
        b_it,
        {"animacoes": [{"nome": "implicit_true", "formato": "motion_clip", "origem": str(mc_true_p)}]},
        qc.analisar(g_it, b_it),
        exigir_orientacao=True,
    )
    assert clipes_it[0]["loop"] is True
    assert gate_it["status"] == "falhou"
    assert "implicit_true" in gate_it["medido"]["invalidos"]

    g_if, b_if = _skinned_glb_custom_anim(anim_nome="implicit_false", tempos=tempos, rots_xyzw=rots)
    gate_if, clipes_if = qc_gates_ext._avaliar_g10(
        g_if,
        b_if,
        {"animacoes": [{"nome": "implicit_false", "formato": "motion_clip", "origem": str(mc_false_p)}]},
        qc.analisar(g_if, b_if),
        exigir_orientacao=True,
    )
    assert clipes_if[0]["loop"] is False
    assert gate_if["status"] == "ok"


def _escrever_rbxmx_simples(
    destino: Path,
    nome: str,
    *,
    loop: bool,
    ang_w: float,
    ang_s: float,
    osso_alvo: str = "RightUpperArm",
) -> Path:
    def _pose_mat(deg: float) -> list[float]:
        return rbx_xml._quat_para_mat3(_q_axis_deg((0.0, 0.0, 1.0), deg))

    def _kf_xml(t: float, deg: float, ref_base: int) -> list[str]:
        m = _pose_mat(deg)
        linhas = [
            f'<Item class="Keyframe" referent="RBX{ref_base}">',
            '<Properties><string name="Name">Keyframe</string>',
            f'<float name="Time">{t:.4f}</float></Properties>',
            f'<Item class="Pose" referent="RBX{ref_base + 1}">',
            '<Properties><CoordinateFrame name="CFrame"><X>0</X><Y>0</Y><Z>0</Z>'
            '<R00>1</R00><R01>0</R01><R02>0</R02><R10>0</R10><R11>1</R11><R12>0</R12><R20>0</R20><R21>0</R21><R22>1</R22>'
            '</CoordinateFrame><float name="Weight">0</float><string name="Name">HumanoidRootPart</string></Properties>',
            f'<Item class="Pose" referent="RBX{ref_base + 2}">',
            '<Properties><CoordinateFrame name="CFrame"><X>0</X><Y>0</Y><Z>0</Z>'
            f'<R00>{m[0]:.6f}</R00><R01>{m[1]:.6f}</R01><R02>{m[2]:.6f}</R02>'
            f'<R10>{m[3]:.6f}</R10><R11>{m[4]:.6f}</R11><R12>{m[5]:.6f}</R12>'
            f'<R20>{m[6]:.6f}</R20><R21>{m[7]:.6f}</R21><R22>{m[8]:.6f}</R22>'
            f'</CoordinateFrame><float name="Weight">1</float><string name="Name">{osso_alvo}</string></Properties>',
            "</Item></Item></Item>",
        ]
        return linhas

    tempos_angs = [(0.0, 0.0), (0.25, ang_w), (0.50, ang_s), (0.75, 0.5 * ang_s), (1.0, 0.0)]
    body = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<roblox version="4">',
        '<Item class="KeyframeSequence" referent="RBX1">',
        "<Properties>",
        f'<string name="Name">{nome}</string>',
        f'<bool name="Loop">{"true" if loop else "false"}</bool>',
        '<token name="Priority">2</token>',
        "</Properties>",
    ]
    for idx, (t, deg) in enumerate(tempos_angs):
        body.extend(_kf_xml(t, deg, 10 + idx * 10))
    body.extend(["</Item>", "</roblox>"])
    destino.write_text("\n".join(body) + "\n", encoding="utf-8")
    return destino


def test_g14_aceita_mocap_attack_e_batch_nao_ciclico_mas_reprova_idle_procedural(tmp_path: Path) -> None:
    perfil = profiles.carregar("roblox-r15")
    # Attack mocap com sinal Z inverso ao procedural (-25 -> +25) e Loop=false
    rbx_attack = _escrever_rbxmx_simples(
        tmp_path / "attack_mocap.rbxmx",
        "attack",
        loop=False,
        ang_w=-25.0,
        ang_s=25.0,
        osso_alvo="RightUpperArm",
    )
    arqs = [{"caminho": rbx_attack.name, "papel": "animacao"}]

    # Como mocap, deve ser aceito sem regra de sinal Z procedural
    item_mocap = {
        "id": "hero.rbx.01",
        "rig": {"modo": "motor6d", "esqueleto": "r15@1"},
        "animacoes": [{"nome": "attack", "formato": "motion_clip", "loop": False, "alvo": "motor6d"}],
    }
    res_ok = qc_roblox_anim.verificar_g14_animacao_roblox(item_mocap, perfil, tmp_path, arqs)
    assert res_ok["status"] == "ok", res_ok

    # Como procedural, mesmo XML falha por sinal Z invertido em RightUpperArm
    item_proc = {
        "id": "hero.rbx.01",
        "rig": {"modo": "motor6d", "esqueleto": "r15@1"},
        "animacoes_base": ["attack"],
    }
    res_proc_fail = qc_roblox_anim.verificar_g14_animacao_roblox(item_proc, perfil, tmp_path, arqs)
    assert res_proc_fail["status"] == "falhou"

    # Batch nao-ciclico mocap (Loop=false) deve passar
    rbx_emote = _escrever_rbxmx_simples(
        tmp_path / "emote.rbxmx",
        "emote_aceno",
        loop=False,
        ang_w=18.0,
        ang_s=-10.0,
        osso_alvo="LeftUpperArm",
    )
    res_non_cyclic = qc_roblox_anim.verificar_g14_animacao_roblox(
        {
            "id": "hero.rbx.01",
            "rig": {"modo": "motor6d", "esqueleto": "r15@1"},
            "animacoes": [{"nome": "emote_aceno", "formato": "bvh", "loop": False, "alvo": "motor6d"}],
        },
        perfil,
        tmp_path,
        [{"caminho": rbx_emote.name, "papel": "animacao"}],
    )
    assert res_non_cyclic["status"] == "ok", res_non_cyclic

    # Idle procedural com Loop=false -> falha
    rbx_idle_noloop = _escrever_rbxmx_simples(
        tmp_path / "idle_noloop.rbxmx",
        "idle",
        loop=False,
        ang_w=12.0,
        ang_s=-12.0,
        osso_alvo="UpperTorso",
    )
    res_idle_nl = qc_roblox_anim.verificar_g14_animacao_roblox(
        {"id": "hero.rbx.01", "rig": {"modo": "motor6d", "esqueleto": "r15@1"}, "animacoes_base": ["idle"]},
        perfil,
        tmp_path,
        [{"caminho": rbx_idle_noloop.name, "papel": "animacao"}],
    )
    assert res_idle_nl["status"] == "falhou"

    # Idle procedural com amplitude < 5 deg -> falha
    rbx_idle_tiny = _escrever_rbxmx_simples(
        tmp_path / "idle_tiny.rbxmx",
        "idle",
        loop=True,
        ang_w=1.5,
        ang_s=-1.5,
        osso_alvo="UpperTorso",
    )
    res_idle_tiny = qc_roblox_anim.verificar_g14_animacao_roblox(
        {"id": "hero.rbx.01", "rig": {"modo": "motor6d", "esqueleto": "r15@1"}, "animacoes_base": ["idle"]},
        perfil,
        tmp_path,
        [{"caminho": rbx_idle_tiny.name, "papel": "animacao"}],
    )
    assert res_idle_tiny["status"] == "falhou"


def test_g16_amostragem_escalada_por_duracao_pega_pico_transiente() -> None:
    def _q_id() -> tuple[float, float, float, float]:
        return (0.0, 0.0, 0.0, 1.0)

    def _q_spike() -> tuple[float, float, float, float]:
        w, x, y, z = _q_axis_deg((1.0, 0.0, 0.0), 90.0)
        return (x, y, z, w)

    # 1) Clipe 6.0s -> n = max(9, min(65, ceil(6*6)+1)) = 37 (dt = 0.1667s).
    # Pico em t = 0.45*6.0 = 2.70s cai entre 2.25s e 3.00s da grade antiga 1/8.
    g_6s, b_6s = _skinned_glb_custom_anim(
        anim_nome="pico_6s",
        tempos=[0.0, 2.55, 2.70, 2.85, 6.0],
        rots_xyzw=[_q_id(), _q_id(), _q_spike(), _q_id(), _q_id()],
        tear_def06=True,
    )
    res_6s = qc_deformacao._medir_deformacao_glb_lbs(g_6s, b_6s)
    assert res_6s["max_stretch"] > 8.5

    # 2) Clipe 1.0s -> n = 9 (dt = 0.125s): pico estreito entre 0.375 e 0.50 nao e amostrado,
    # mas em 5.0s -> n = 31 (dt = 0.1667s): pico em 0.1667s (entre 0.0 e 0.625 da grade 1/8) e capturado.
    g_1s, b_1s = _skinned_glb_custom_anim(
        anim_nome="pico_1s",
        tempos=[0.0, 0.40, 0.4375, 0.47, 1.0],
        rots_xyzw=[_q_id(), _q_id(), _q_spike(), _q_id(), _q_id()],
        tear_def06=True,
    )
    assert qc_deformacao._medir_deformacao_glb_lbs(g_1s, b_1s)["max_stretch"] == pytest.approx(1.0, abs=1e-4)

    g_5s, b_5s = _skinned_glb_custom_anim(
        anim_nome="pico_5s",
        tempos=[0.0, 0.12, 0.1667, 0.21, 5.0],
        rots_xyzw=[_q_id(), _q_id(), _q_spike(), _q_id(), _q_id()],
        tear_def06=True,
    )
    assert qc_deformacao._medir_deformacao_glb_lbs(g_5s, b_5s)["max_stretch"] > 8.5

    # 3) Clipe 20.0s -> n = 65 (teto; dt = 20/64 = 0.3125s): pico em k=3 (0.9375s) capturado (fora de 1/8 e 1/30)
    g_20s, b_20s = _skinned_glb_custom_anim(
        anim_nome="pico_20s",
        tempos=[0.0, 0.85, 0.9375, 1.02, 20.0],
        rots_xyzw=[_q_id(), _q_id(), _q_spike(), _q_id(), _q_id()],
        tear_def06=True,
    )
    assert qc_deformacao._medir_deformacao_glb_lbs(g_20s, b_20s)["max_stretch"] > 8.5
