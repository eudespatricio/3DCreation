"""Mocap bvh filtros. """

from __future__ import annotations

import math
from pathlib import Path

import pytest

from forge3d.canonical import sha256_arquivo
from forge3d.errors import ForgeError
from tests._mocap_bvh import (
    _escrever_bvh_cmu,
    _escrever_bvh_mixamo,
)
from tests.test_mocap_fase0_contratos import (
    EXEMPLOS_DIR,
    _motion_clip_minimo,
    _q_ang_rad,
    _q_axis_deg,
    _q_dot,
)
from tests.test_mocap_fase0_contratos import (
    _isolar_forge3d as _isolar_forge3d,
)

# ------------------------------------------------------------------ 2. BVH Reader


def test_bvh_reader_mixamo_e_cmu_canonico(tmp_path: Path) -> None:
    from forge3d import bvh_reader, motion_clip

    bvh_mix = _escrever_bvh_mixamo(
        tmp_path / "mixamo_cm.bvh",
        num_frames=12,
        frame_time=1.0 / 24.0,
        root_pos_fn=lambda i, _t: (0.0, 95.0 + 8.0 * math.sin(i * 0.5), 0.0),
        joint_rot_fn=lambda i, _t: {
            "mixamorig:LeftArm": (0.0, 25.0 * math.sin(i * 0.4), 0.0),
            "mixamorig:Spine2": (0.0, 10.0, 0.0),
        },
    )
    bvh_cmu = _escrever_bvh_cmu(tmp_path / "cmu_walk.bvh", num_frames=10)

    mc_mix = bvh_reader.ler_bvh(bvh_mix, nome="mix_walk", licenca="CC0-1.0")
    mc_cmu = bvh_reader.ler_bvh(bvh_cmu, nome="cmu_walk", licenca="CC0-1.0")

    for path_bvh, mc in ((bvh_mix, mc_mix), (bvh_cmu, mc_cmu)):
        motion_clip.validar_motion_clip(mc)
        assert mc["schema"] == "forge3d/motion_clip@1"
        assert mc["espaco_coordenadas"] == {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"}
        sha_real = sha256_arquivo(path_bvh).removeprefix("sha256:").lower()
        assert mc["proveniencia"]["origem_sha256"].removeprefix("sha256:").lower() == sha_real
        assert {"quadril", "coluna", "cabeca", "braco_e", "antebraco_e", "perna_e", "canela_e", "pe_e"} <= set(mc["ossos_semanticos"])
        for fr in mc["frames"]:
            for q in fr["rotacoes_quat_wxyz"].values():
                assert len(q) == 4 and all(math.isfinite(c) for c in q)
                assert math.sqrt(sum(c * c for c in q)) == pytest.approx(1.0, abs=1e-5)
    assert "tronco" in mc_mix["ossos_semanticos"]

    # Auto-escala cm -> m: bob de 8 cm resulta em ~0.08m em Z, nunca 8.0m
    zs = [fr["deslocamento_raiz_m"][2] for fr in mc_mix["frames"]]
    span_z = max(zs) - min(zs)
    assert 0.03 <= span_z <= 0.25, f"auto-escala cm->m falhou em Z: span={span_z}"


def test_bvh_reader_faixa_s_e_in_place(tmp_path: Path) -> None:
    from forge3d import bvh_reader

    bvh_path = _escrever_bvh_mixamo(
        tmp_path / "walk_move.bvh",
        num_frames=21,
        frame_time=0.05,
        root_pos_fn=lambda _i, t: (20.0 * t, 95.0 + 6.0 * math.sin(2.0 * math.pi * t), 120.0 * t),
    )

    clip_ip = bvh_reader.ler_bvh(bvh_path, faixa_s=[0.2, 0.7], in_place=True)
    assert clip_ip["in_place"] is True
    assert clip_ip["frames"][0]["t_s"] == pytest.approx(0.0, abs=1e-6)
    assert 0.40 <= clip_ip["duracao_s"] <= 0.55
    for fr in clip_ip["frames"]:
        assert abs(fr["deslocamento_raiz_m"][0]) < 1e-5
        assert abs(fr["deslocamento_raiz_m"][1]) < 1e-5
    zs_ip = [fr["deslocamento_raiz_m"][2] for fr in clip_ip["frames"]]
    assert (max(zs_ip) - min(zs_ip)) > 0.04

    clip_rm = bvh_reader.ler_bvh(bvh_path, faixa_s=[0.2, 0.7], in_place=False)
    ys_rm = [fr["deslocamento_raiz_m"][1] for fr in clip_rm["frames"]]
    assert (max(ys_rm) - min(ys_rm)) > 0.35

    # Regressao #17: recortar_faixa([0.0, 1.0]) mantem frame de fechamento t_last=1.000008 via epsilon 1e-4
    from forge3d import motion_clip

    clip_walk = motion_clip.carregar_motion_clip(EXEMPLOS_DIR / "clip_walk.motion.json")
    assert clip_walk["frames"][-1]["t_s"] > 1.0
    rec = motion_clip.recortar_faixa(clip_walk, [0.0, 1.0])
    assert len(rec["frames"]) == len(clip_walk["frames"])
    assert rec["frames"][0]["t_s"] == pytest.approx(0.0, abs=1e-6)
    assert rec["frames"][-1]["t_s"] >= 1.0 - 1e-6
    for osso in clip_walk["ossos_semanticos"]:
        q0 = tuple(rec["frames"][0]["rotacoes_quat_wxyz"][osso])
        qn = tuple(rec["frames"][-1]["rotacoes_quat_wxyz"][osso])
        assert _q_ang_rad(q0, qn) < 1e-3


# ------------------------------------------------------------------ 3. Motion Clip (One-Euro, I7, B22/I12/D6)


def test_motion_clip_one_euro_slerp_suaviza_jitter_sem_flip() -> None:
    from forge3d import motion_clip

    frames: list[dict] = []
    for i in range(30):
        t = i / 30.0
        base_deg = 30.0 * t
        jitter = 14.0 if (i % 2 == 0) else -14.0
        q = _q_axis_deg((1.0, 0.0, 0.0), base_deg + jitter)
        if i == 12:
            # Flip de dupla cobertura (-q == q) proposital na entrada
            q = (-q[0], -q[1], -q[2], -q[3])
        frames.append(
            {
                "t_s": round(t, 6),
                "rotacoes_quat_wxyz": {"braco_e": list(q)},
                "deslocamento_raiz_m": [0.0, 0.0, 0.01 * math.sin(2.0 * math.pi * t)],
            }
        )
    clip_noisy = _motion_clip_minimo(fps=30.0, frames=frames, ossos=["braco_e"])
    clip_smooth = motion_clip.suavizar_one_euro_slerp(clip_noisy, min_cutoff=1.2, beta=0.02)

    qs_raw = [tuple(f["rotacoes_quat_wxyz"]["braco_e"]) for f in clip_noisy["frames"]]
    qs_out = [tuple(f["rotacoes_quat_wxyz"]["braco_e"]) for f in clip_smooth["frames"]]
    for i, q in enumerate(qs_out):
        assert math.sqrt(sum(c * c for c in q)) == pytest.approx(1.0, abs=1e-6)
        if i > 0:
            assert _q_dot(qs_out[i - 1], q) >= -1e-7

    steps_raw = [_q_ang_rad(qs_raw[i - 1], qs_raw[i]) for i in range(1, len(qs_raw))]
    steps_out = [_q_ang_rad(qs_out[i - 1], qs_out[i]) for i in range(1, len(qs_out))]
    assert (sum(steps_out) / len(steps_out)) < (sum(steps_raw) / len(steps_raw)) * 0.65
    assert max(steps_out) < max(steps_raw) * 0.75


def test_motion_clip_licenca_bloqueia_extratores_e_nao_comercial() -> None:
    from forge3d import motion_clip

    for ext in ("rtmw3d", "rtmpose3d", "cocktail14", "human3.6m", "smpl", "smplx", "gvhmr", "wham"):
        with pytest.raises(ForgeError) as exc_ext:
            motion_clip.validar_licenca_animacao("CC0-1.0", extrator=ext)
        assert exc_ext.value.codigo == "FORGE-E-LICENCA"
        assert exc_ext.value.exit_code == 5

        with pytest.raises(ForgeError) as exc_mod:
            motion_clip.validar_licenca_animacao({"modelo": ext, "uso_comercial": True})
        assert exc_mod.value.codigo == "FORGE-E-LICENCA"
        assert exc_mod.value.exit_code == 5

    with pytest.raises(ForgeError) as exc_nc:
        motion_clip.validar_licenca_animacao({"modelo": "Proprietary", "uso_comercial": False})
    assert exc_nc.value.codigo == "FORGE-E-LICENCA"
    assert exc_nc.value.exit_code == 5

    ok_lic = motion_clip.validar_licenca_animacao("CC0-1.0", extrator="bvh_import")
    assert ok_lic["uso_comercial"] is True
