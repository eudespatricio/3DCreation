"""V0912 marcha. """

from __future__ import annotations

import math
from typing import Any

import pytest

from blender import bake_pbr_bleed_pele
from forge3d import animacao, animacao_motores, animacao_pose, profiles, rbx_anim
from tests.test_v0912_godot_fixes import (
    _ANC_BOSS,
    _ANC_ESTREITO,
    _ANC_HERO,
    _angulo_z_deg,
    _extrair_mat3_pose,
    _mul_mat3,
    _serie_osso,
)
from tests.test_v0912_godot_fixes import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_v0912_godot_fixes import (
    _v0912_blender_bundle as _v0912_blender_bundle,
)

# ------------------------------------------------------------------ 1) Proportional leg adduction


def test_aducao_base_marcha_retorna_valores_por_clipe() -> None:
    assert animacao_pose.aducao_base_marcha("walk") == pytest.approx(4.5)
    assert animacao_pose.aducao_base_marcha("  WALK  ") == pytest.approx(4.5)
    assert animacao_pose.aducao_base_marcha("run") == pytest.approx(6.0)
    assert animacao_pose.aducao_base_marcha(" rUn\n") == pytest.approx(6.0)
    for outro in ("idle", "attack", "", "jump"):
        assert animacao_pose.aducao_base_marcha(outro) == pytest.approx(0.0)


def test_calcular_aducao_perna_ancoras_casos_e_proporcoes() -> None:
    assert animacao_pose.calcular_aducao_perna_ancoras(None) == pytest.approx(0.0)
    assert animacao_pose.calcular_aducao_perna_ancoras({}) == pytest.approx(0.0)
    for faltante in ("LeftUpperLeg", "RightUpperLeg", "LeftFoot", "RightFoot"):
        assert animacao_pose.calcular_aducao_perna_ancoras({k: v for k, v in _ANC_HERO.items() if k != faltante}) == pytest.approx(0.0)

    assert animacao_pose.calcular_aducao_perna_ancoras(_ANC_ESTREITO) == pytest.approx(0.0)
    hero = animacao_pose.calcular_aducao_perna_ancoras(_ANC_HERO)
    boss = animacao_pose.calcular_aducao_perna_ancoras(_ANC_BOSS)
    assert 0.0 < hero <= 10.0 and 0.0 < boss <= 10.0 and boss >= hero


@pytest.mark.parametrize("modo_rig", ["motor6d", "bone"])
def test_sequencia_xml_aducao_perna_e_contrarrolagem_pe_walk(modo_rig: str) -> None:
    extra = animacao_pose.calcular_aducao_perna_ancoras(_ANC_HERO)
    assert extra > 0.0
    poses = [
        {"osso": "LeftUpperLeg", "eixo": "Z", "graus": -4.5},
        {"osso": "RightUpperLeg", "eixo": "Z", "graus": 4.5},
        {"osso": "LeftFoot", "eixo": "Z", "graus": 0.0},
        {"osso": "RightFoot", "eixo": "Z", "graus": 0.0},
    ]
    clipe_z = {
        "nome": "walk", "fps": 24, "duracao_s": 1.0, "loop": True,
        "chaves": [{"frame": 0, "segundos": 0.0, "poses": poses}, {"frame": 24, "segundos": 1.0, "poses": poses}],
    }
    linhas_base, _ = rbx_anim._sequencia_xml(clipe_z, 0, mps=0.28, ancoras=None, modo_rig=modo_rig)
    linhas_wide, _ = rbx_anim._sequencia_xml(clipe_z, 0, mps=0.28, ancoras=_ANC_HERO, modo_rig=modo_rig)

    for leg, foot in (("LeftUpperLeg", "LeftFoot"), ("RightUpperLeg", "RightFoot")):
        ang_base = _angulo_z_deg(_extrair_mat3_pose(linhas_base, leg))
        m_foot_b = _extrair_mat3_pose(linhas_base, foot)
        m_leg_w = _extrair_mat3_pose(linhas_wide, leg)
        m_foot_w = _extrair_mat3_pose(linhas_wide, foot)
        ang_leg_w = _angulo_z_deg(m_leg_w)

        assert abs(ang_base) == pytest.approx(4.5, abs=1e-3)
        assert ang_leg_w * ang_base > 0.0
        assert abs(ang_leg_w) == pytest.approx(4.5 + extra, abs=1e-2)
        if modo_rig == "motor6d":
            ang_foot_b = _angulo_z_deg(m_foot_b)
            ang_foot_w = _angulo_z_deg(m_foot_w)
            assert abs(ang_foot_b + ang_base) == pytest.approx(0.0, abs=1e-2)
            assert ang_foot_w * ang_leg_w < 0.0
            assert abs(_angulo_z_deg(_mul_mat3(m_leg_w, m_foot_w))) == pytest.approx(0.0, abs=1e-2)
        else:
            ang_foot_b_y = math.degrees(math.atan2(m_foot_b[2], m_foot_b[0]))
            ang_foot_w_y = math.degrees(math.atan2(m_foot_w[2], m_foot_w[0]))
            assert abs(ang_foot_b_y + ang_base) == pytest.approx(0.0, abs=1e-2)
            assert ang_foot_w_y == pytest.approx(-ang_leg_w, abs=1e-2)
            assert _angulo_z_deg(m_foot_b) == pytest.approx(0.0, abs=1e-2)
            assert _angulo_z_deg(m_foot_w) == pytest.approx(0.0, abs=1e-2)


@pytest.mark.parametrize("nome_clipe", ["idle", "attack"])
@pytest.mark.parametrize("modo_rig", ["motor6d", "bone"])
def test_sequencia_xml_idle_e_attack_sem_aducao_extra_ou_contrarrolagem_pe(nome_clipe: str, modo_rig: str) -> None:
    clipe = animacao.clipes(profiles.carregar("roblox-r15"), "r15@1", [nome_clipe])[0]
    linhas_sem, _ = rbx_anim._sequencia_xml(clipe, 0, mps=0.28, ancoras=None, modo_rig=modo_rig)
    linhas_com, _ = rbx_anim._sequencia_xml(clipe, 0, mps=0.28, ancoras=_ANC_HERO, modo_rig=modo_rig)

    for parte in ("LeftUpperLeg", "RightUpperLeg", "LeftFoot", "RightFoot"):
        for kf_idx in range(len(clipe["chaves"])):
            assert _extrair_mat3_pose(linhas_com, parte, kf_idx) == pytest.approx(
                _extrair_mat3_pose(linhas_sem, parte, kf_idx), abs=1e-5
            )


# ------------------------------------------------------------------ 2) Attack yaw and Boss G16


@pytest.mark.parametrize(("perfil_nome", "esqueleto"), [("godot4", "godot-humanoid@1"), ("roblox-r15", "r15@1")])
def test_attack_yaw_quadril_tronco_cabeca_e_braco_multi_eixo(perfil_nome: str, esqueleto: str) -> None:
    assert [m for m in animacao_motores.MOTORES_ATTACK if m[0] == "quadril" and m[1] == "Z"] == []
    assert any(m[0] == "quadril" and m[1] == "Y" for m in animacao_motores.MOTORES_ATTACK)

    perfil = profiles.carregar(perfil_nome)
    mapa = profiles.retarget(perfil, esqueleto)
    clipe = animacao.clipes(perfil, esqueleto, ["attack"])[0]

    quadril_y, quadril_z = _serie_osso(clipe, mapa["quadril"], "Y"), _serie_osso(clipe, mapa["quadril"], "Z")
    assert max(abs(v) for v in quadril_z) < 1e-9
    assert (max(quadril_y) - min(quadril_y)) >= 10.0 or max(abs(v) for v in quadril_y) >= 10.0

    tronco_y, cabeca_y = _serie_osso(clipe, mapa["tronco"], "Y"), _serie_osso(clipe, mapa["cabeca"], "Y")
    assert max(abs(v) for v in tronco_y) > 1.0
    i_pico = max(range(len(tronco_y)), key=lambda idx: abs(tronco_y[idx]))
    assert cabeca_y[i_pico] * tronco_y[i_pico] < 0.0

    eixos_ativos = [
        ax for ax in ("X", "Y", "Z") if max(abs(v) for v in _serie_osso(clipe, mapa["braco_d"], ax)) > 1.0
    ]
    assert "X" in eixos_ativos and len(eixos_ativos) >= 2
    assert max(sum(abs(v) for v in _serie_osso(clipe, mapa["ombro_d"], ax)) for ax in ("X", "Y", "Z")) > 0.5
    antebraco_x = _serie_osso(clipe, mapa["antebraco_d"], "X")
    assert (max(antebraco_x) - min(antebraco_x)) > 5.0


@pytest.mark.parametrize(
    ("nome_clipe", "motores"),
    [("slash_combo", animacao_motores.MOTORES_SLASH_COMBO), ("cast", animacao_motores.MOTORES_CAST)],
)
def test_motores_slash_combo_e_cast_validos_e_limitados(nome_clipe: str, motores: tuple[Any, ...]) -> None:
    assert len(motores) > 0
    for m in motores:
        assert len(m) == 3 and m[1] in ("X", "Y", "Z") and len(m[2]) > 0
        limite_canal = 30.0 if m[0].startswith("ombro_") else 120.0
        assert max(abs(float(v)) for v in m[2]) <= limite_canal

    for perfil_nome, esqueleto in (("godot4", "godot-humanoid@1"), ("roblox-r15", "r15@1")):
        perfil = profiles.carregar(perfil_nome)
        mapa = profiles.retarget(perfil, esqueleto)
        clipe = animacao.clipes(perfil, esqueleto, [nome_clipe])[0]
        assert clipe["nome"] == nome_clipe and len(clipe["chaves"]) >= 4
        for chave in clipe["chaves"]:
            for pose in chave["poses"]:
                assert abs(float(pose["graus"])) <= 135.0
        for ombro_chave, braco_chave in (("ombro_e", "braco_e"), ("ombro_d", "braco_d")):
            if mapa[ombro_chave] != mapa[braco_chave]:
                for ax in ("X", "Y", "Z"):
                    assert max(abs(v) for v in _serie_osso(clipe, mapa[ombro_chave], ax)) <= 45.0


# ------------------------------------------------------------------ 3) Bleed & skin metallic buffers (non-Blender)


def test_dilatar_fundo_rgba_buf_extrapola_bordas_e_preserva_validos() -> None:
    w, h = 10, 10
    buf = [0.0, 0.0, 0.0, 1.0] * (w * h)
    mask = [False] * (w * h)
    for y in range(3, 7):
        for x in range(3, 7):
            idx = y * w + x
            mask[idx] = True
            buf[idx * 4 : idx * 4 + 4] = [0.72, 0.45, 0.32, 1.0]

    original = list(buf)
    out_buf, preenchidos = bake_pbr_bleed_pele.dilatar_fundo_rgba_buf(buf, mask, w, h, iters_suaves=16)
    assert preenchidos == (w * h - 16)
    for idx, valido in enumerate(mask):
        r, g, b, _ = out_buf[idx * 4 : idx * 4 + 4]
        assert max(r, g, b) > 0.05
        if valido:
            assert out_buf[idx * 4 : idx * 4 + 4] == pytest.approx(original[idx * 4 : idx * 4 + 4], abs=1e-6)

    buf_all = [0.5, 0.3, 0.2, 1.0] * (w * h)
    res_valid, cnt_valid = bake_pbr_bleed_pele.dilatar_fundo_rgba_buf(list(buf_all), [True] * (w * h), w, h)
    assert cnt_valid == 0 and res_valid == pytest.approx(buf_all, abs=1e-6)

    buf_none = [0.0, 0.0, 0.0, 1.0] * (w * h)
    res_inv, cnt_inv = bake_pbr_bleed_pele.dilatar_fundo_rgba_buf(list(buf_none), [False] * (w * h), w, h)
    assert cnt_inv == 0 and res_inv == pytest.approx(buf_none, abs=1e-6)
