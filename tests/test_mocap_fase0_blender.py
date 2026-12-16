"""Testes Blender 5.2.5 consolidados (1 boot) para Fase 0 MoCap: retarget, 2-para-1, IK, Slotted Actions, G16 e import-anim GLB."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from forge3d import bvh_reader, config, motion_clip, post, profiles, qc_deformacao, qc_glb, qc_midia
from forge3d.cli.main import main

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        if ok:
            return post.binario()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"[test_mocap_fase0_blender] preflight falhou: {exc}", file=sys.stderr)
    pytest.skip("Blender 5.2 nao disponivel neste ambiente")


def _escrever_bvh_teste(destino: Path) -> Path:
    bones = [
        "mixamorig:Hips", "mixamorig:Spine", "mixamorig:Spine1", "mixamorig:Spine2",
        "mixamorig:Neck", "mixamorig:Head",
        "mixamorig:LeftShoulder", "mixamorig:LeftArm", "mixamorig:LeftForeArm", "mixamorig:LeftHand",
        "mixamorig:RightShoulder", "mixamorig:RightArm", "mixamorig:RightForeArm", "mixamorig:RightHand",
        "mixamorig:LeftUpLeg", "mixamorig:LeftLeg", "mixamorig:LeftFoot", "mixamorig:LeftToeBase",
        "mixamorig:RightUpLeg", "mixamorig:RightLeg", "mixamorig:RightFoot", "mixamorig:RightToeBase",
    ]
    hierarchy = """HIERARCHY
ROOT mixamorig:Hips
{
  OFFSET 0.0 95.0 0.0
  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
  JOINT mixamorig:Spine
  {
    OFFSET 0.0 12.0 0.0
    CHANNELS 3 Zrotation Xrotation Yrotation
    JOINT mixamorig:Spine1
    {
      OFFSET 0.0 14.0 0.0
      CHANNELS 3 Zrotation Xrotation Yrotation
      JOINT mixamorig:Spine2
      {
        OFFSET 0.0 16.0 0.0
        CHANNELS 3 Zrotation Xrotation Yrotation
        JOINT mixamorig:Neck
        {
          OFFSET 0.0 14.0 0.0
          CHANNELS 3 Zrotation Xrotation Yrotation
          JOINT mixamorig:Head
          {
            OFFSET 0.0 10.0 0.0
            CHANNELS 3 Zrotation Xrotation Yrotation
            End Site { OFFSET 0.0 18.0 0.0 }
          }
        }
        JOINT mixamorig:LeftShoulder
        {
          OFFSET 6.0 10.0 0.0
          CHANNELS 3 Zrotation Xrotation Yrotation
          JOINT mixamorig:LeftArm
          {
            OFFSET 12.0 0.0 0.0
            CHANNELS 3 Zrotation Xrotation Yrotation
            JOINT mixamorig:LeftForeArm
            {
              OFFSET 26.0 0.0 0.0
              CHANNELS 3 Zrotation Xrotation Yrotation
              JOINT mixamorig:LeftHand
              {
                OFFSET 24.0 0.0 0.0
                CHANNELS 3 Zrotation Xrotation Yrotation
                End Site { OFFSET 12.0 0.0 0.0 }
              }
            }
          }
        }
        JOINT mixamorig:RightShoulder
        {
          OFFSET -6.0 10.0 0.0
          CHANNELS 3 Zrotation Xrotation Yrotation
          JOINT mixamorig:RightArm
          {
            OFFSET -12.0 0.0 0.0
            CHANNELS 3 Zrotation Xrotation Yrotation
            JOINT mixamorig:RightForeArm
            {
              OFFSET -26.0 0.0 0.0
              CHANNELS 3 Zrotation Xrotation Yrotation
              JOINT mixamorig:RightHand
              {
                OFFSET -24.0 0.0 0.0
                CHANNELS 3 Zrotation Xrotation Yrotation
                End Site { OFFSET -12.0 0.0 0.0 }
              }
            }
          }
        }
      }
    }
  }
  JOINT mixamorig:LeftUpLeg
  {
    OFFSET 10.0 -5.0 0.0
    CHANNELS 3 Zrotation Xrotation Yrotation
    JOINT mixamorig:LeftLeg
    {
      OFFSET 0.0 -42.0 0.0
      CHANNELS 3 Zrotation Xrotation Yrotation
      JOINT mixamorig:LeftFoot
      {
        OFFSET 0.0 -40.0 0.0
        CHANNELS 3 Zrotation Xrotation Yrotation
        JOINT mixamorig:LeftToeBase
        {
          OFFSET 0.0 -8.0 12.0
          CHANNELS 3 Zrotation Xrotation Yrotation
          End Site { OFFSET 0.0 0.0 8.0 }
        }
      }
    }
  }
  JOINT mixamorig:RightUpLeg
  {
    OFFSET -10.0 -5.0 0.0
    CHANNELS 3 Zrotation Xrotation Yrotation
    JOINT mixamorig:RightLeg
    {
      OFFSET 0.0 -42.0 0.0
      CHANNELS 3 Zrotation Xrotation Yrotation
      JOINT mixamorig:RightFoot
      {
        OFFSET 0.0 -40.0 0.0
        CHANNELS 3 Zrotation Xrotation Yrotation
        JOINT mixamorig:RightToeBase
        {
          OFFSET 0.0 -8.0 12.0
          CHANNELS 3 Zrotation Xrotation Yrotation
          End Site { OFFSET 0.0 0.0 8.0 }
        }
      }
    }
  }
}
"""
    linhas = [hierarchy.rstrip(), "MOTION", "Frames: 10", "Frame Time: 0.041667"]
    for i in range(10):
        ang = 30.0 * math.sin(2.0 * math.pi * i / 9.0)
        vals = [0.0, 95.0, 0.0]
        for b in bones:
            if b == "mixamorig:LeftArm":
                vals.extend([0.0, ang, 0.0])
            elif b == "mixamorig:LeftUpLeg":
                vals.extend([0.0, -ang * 0.6, 0.0])
            else:
                vals.extend([0.0, 0.0, 0.0])
        linhas.append(" ".join(f"{v:.5f}" for v in vals))
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return destino


def _q_axis_wxyz(axis: tuple[float, float, float], deg: float) -> list[float]:
    ax, ay, az = axis
    n = math.sqrt(ax * ax + ay * ay + az * az)
    ax, ay, az = ax / n, ay / n, az / n
    half = math.radians(deg) * 0.5
    s = math.sin(half)
    return [math.cos(half), ax * s, ay * s, az * s]


@pytest.mark.blender
def test_blender_mocap_fase0_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Batch unico Blender 5.2.5: conjugacao apose45 vs natural14, 2-para-1, IK pes, Slotted Actions, G16 e import-anim GLB."""
    blender = _blender_bin()
    in_json = tmp_path / "batch_in.json"
    out_json = tmp_path / "batch_mocap.json"
    rig_base_glb = tmp_path / "godot_base.glb"
    walk_cyc_glb = tmp_path / "walk_cyc.glb"
    spike_glb = tmp_path / "spike_6s.glb"
    script_py = Path(__file__).with_name("_mocap_batch.py")

    perfil_g4 = profiles.carregar("godot4")
    perfil_g4_aa = profiles.carregar("godot4-aa")
    perfil_r15 = profiles.carregar("roblox-r15")

    mc_tpose = {
        "schema": "forge3d/motion_clip@1",
        "nome": "tpose_raise",
        "espaco_coordenadas": {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"},
        "pose_rest_referencia": "tpose",
        "fps": 24.0,
        "duracao_s": 0.5,
        "loop": False,
        "in_place": True,
        "ossos_semanticos": ["quadril", "tronco", "braco_e", "antebraco_e", "braco_d", "perna_e"],
        "frames": [
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "tronco": [1.0, 0.0, 0.0, 0.0],
                    "braco_e": [1.0, 0.0, 0.0, 0.0],
                    "antebraco_e": [1.0, 0.0, 0.0, 0.0],
                    "braco_d": [1.0, 0.0, 0.0, 0.0],
                    "perna_e": [1.0, 0.0, 0.0, 0.0],
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            },
            {
                "t_s": 0.5,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "tronco": _q_axis_wxyz((1.0, 0.0, 0.0), 12.0),
                    "braco_e": _q_axis_wxyz((0.0, 0.0, 1.0), -50.0),
                    "antebraco_e": _q_axis_wxyz((0.0, 0.0, 1.0), -25.0),
                    "braco_d": _q_axis_wxyz((0.0, 1.0, 0.0), 30.0),
                    "perna_e": _q_axis_wxyz((1.0, 0.0, 0.0), 25.0),
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            },
        ],
        "confianca": {"media": 0.95, "minima": 0.90},
        "proveniencia": {
            "origem_sha256": "a" * 64,
            "extrator": "bvh_import",
            "licenca": {"modelo": "CC0-1.0", "uso_comercial": True, "notice": "CC0"},
        },
    }
    mc_collapse = {
        **mc_tpose,
        "nome": "collapse_2_1",
        "ossos_semanticos": ["quadril", "coluna", "tronco", "ombro_e", "braco_e"],
        "frames": [
            {
                "t_s": 0.0,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "coluna": _q_axis_wxyz((1.0, 0.0, 0.0), 15.0),
                    "tronco": _q_axis_wxyz((1.0, 0.0, 0.0), 20.0),
                    "ombro_e": _q_axis_wxyz((0.0, 0.0, 1.0), 10.0),
                    "braco_e": _q_axis_wxyz((0.0, 0.0, 1.0), 25.0),
                },
                "deslocamento_raiz_m": [0.0, 0.0, 0.0],
            }
        ],
    }
    frames_ik = []
    for k in range(12):
        t = k / 24.0
        stance = 2 <= k <= 7
        frac = max(0.0, min(1.0, (k - 2) / 5.0)) if k >= 2 else 0.0
        frames_ik.append(
            {
                "t_s": t,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "perna_e": _q_axis_wxyz((1.0, 0.0, 0.0), 10.0 * frac),
                    "canela_e": _q_axis_wxyz((1.0, 0.0, 0.0), -10.0 * frac),
                    "pe_e": [1.0, 0.0, 0.0, 0.0],
                    "perna_d": _q_axis_wxyz((1.0, 0.0, 0.0), -15.0 * frac),
                    "canela_d": _q_axis_wxyz((1.0, 0.0, 0.0), -15.0 * frac),
                    "pe_d": [1.0, 0.0, 0.0, 0.0],
                },
                "deslocamento_raiz_m": [0.0, 0.24 * frac, -0.08 * frac],
                "contato_pe": {"e": stance, "d": False},
            }
        )
    mc_raw = {**mc_tpose, "nome": "ik_raw_fk", "pose_rest_referencia": "apose_45", "duracao_s": 11.0 / 24.0, "frames": frames_ik}
    mc_ik = {**mc_tpose, "nome": "ik_locked", "pose_rest_referencia": "apose_45", "duracao_s": 11.0 / 24.0, "frames": frames_ik}
    mc_walk_cyc = bvh_reader.ler_bvh(RAIZ / "examples" / "clip_walk.bvh", nome="walk_cyc", loop=True, in_place=True)
    mc_sub_clamp = {
        **mc_tpose,
        "nome": "subframe_clamp",
        "pose_rest_referencia": "apose_45",
        "duracao_s": 0.5,
        "ossos_semanticos": ["quadril", "perna_e", "perna_d"],
        "frames": [
            {
                "t_s": t_val,
                "rotacoes_quat_wxyz": {
                    "quadril": [1.0, 0.0, 0.0, 0.0],
                    "perna_e": _q_axis_wxyz((1.0, 0.0, 0.0), ang_leg),
                    "perna_d": _q_axis_wxyz((1.0, 0.0, 0.0), ang_leg),
                },
                "deslocamento_raiz_m": [0.0, 0.0, -0.14],
            }
            for t_val, ang_leg in ((0.0, 65.0), (0.25, -65.0), (0.50, 65.0))
        ],
    }

    in_json.write_text(
        json.dumps(
            {
                "rig_base_glb": str(rig_base_glb),
                "walk_cyc_glb": str(walk_cyc_glb),
                "spike_glb": str(spike_glb),
                "perfil_g4": perfil_g4,
                "perfil_g4_aa": perfil_g4_aa,
                "perfil_r15": perfil_r15,
                "pipe_g4": motion_clip.converter_para_clipe_pipeline(mc_tpose, perfil_g4, "godot-humanoid@1"),
                "pipe_aa": motion_clip.converter_para_clipe_pipeline(mc_tpose, perfil_g4_aa, "godot-humanoid-aa@1"),
                "pipe_r15": motion_clip.converter_para_clipe_pipeline(mc_tpose, perfil_r15, "r15@1"),
                "pipe_c_g4": motion_clip.converter_para_clipe_pipeline(mc_collapse, perfil_g4, "godot-humanoid@1"),
                "pipe_c_r15": motion_clip.converter_para_clipe_pipeline(mc_collapse, perfil_r15, "r15@1"),
                "pipe_raw": motion_clip.converter_para_clipe_pipeline(mc_raw, perfil_g4, "godot-humanoid@1"),
                "pipe_ik": motion_clip.converter_para_clipe_pipeline(mc_ik, perfil_g4, "godot-humanoid@1"),
                "pipe_walk_cyc": motion_clip.converter_para_clipe_pipeline(mc_walk_cyc, perfil_g4, "godot-humanoid@1"),
                "pipe_sub_clamp": motion_clip.converter_para_clipe_pipeline(mc_sub_clamp, perfil_g4, "godot-humanoid@1"),
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script_py), "--", str(in_json), str(out_json)],
        cwd=str(RAIZ),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    res = json.loads(out_json.read_text(encoding="utf-8"))

    # 1. Bake natural 14 deg aplicado no r15@1
    assert res["info_nat"]["aplicado"] is True
    assert 10.0 <= res["info_nat"]["theta_depois_graus"] <= 19.0

    # 2. Conjugacao de pose rest (tpose -> apose_45 vs natural_14 < 3 deg)
    assert res["tpose_f0_arm_l_err"]["g4"] < 3.0
    assert res["tpose_f0_arm_l_err"]["r15"] < 3.0
    for k, err in res["conjugacao_diffs"].items():
        assert err < 3.0, f"Divergencia de conjugacao em {k}: {err} deg"

    # 3. Colapso 2-para-1 no r15@1
    assert res["collapse_diffs"]["torso_g4_vs_r15"] < 2.0
    assert res["collapse_diffs"]["arm_l_g4_vs_r15"] < 3.0
    assert res["collapse_diffs"]["torso_tilt_deg"] == pytest.approx(35.0, abs=1.5)

    # 4. Analytical 2-bone foot-locking IK + ground clamp
    assert res["slide_ik_int"] < res["slide_raw_int"]
    assert res["slide_ik_int"] < 0.02
    assert res["slide_ik_all"] < res["slide_raw_all"]
    assert res["min_z_ik"] >= res["z_chao"] - 1e-3
    assert res["min_z_sub_all"] >= res["z_chao"] - 1e-3

    # 4b. Regressao #20: IK ciclico em examples/clip_walk.bvh fecha costura (loop_fechado=True, loop_delta_rad<=0.01)
    g_cyc, b_cyc = qc_glb.ler_glb_bin(walk_cyc_glb)
    anims_cyc = qc_midia.animacoes(g_cyc, b_cyc, loop_por_nome={"walk_cyc": True})
    walk_cyc_info = next(c for c in anims_cyc if c["nome"] == "walk_cyc")
    assert walk_cyc_info["loop_fechado"] is True
    assert walk_cyc_info["loop_delta_rad"] <= 0.01

    # 5. Blender 5.2.5 Slotted Actions + LINEAR + NLA muted + action reset
    assert res["action_after_retarget_is_none"] is True
    assert res["slotted_ok"] is True
    assert res["interps"] == ["LINEAR"]

    # 6. postprocess_deform.medir_deformacao_animacao (1s=9, 6s=37, 20s=65) + paridade com qc_deformacao (_medir_deformacao_glb_lbs)
    deform_bl_1s = res["deform_bl_1s"]
    deform_bl = res["deform_bl"]
    deform_bl_20s = res["deform_bl_20s"]
    assert deform_bl_1s is not None and deform_bl_1s["max_stretch"] == pytest.approx(1.0, abs=1e-3)
    assert deform_bl is not None and deform_bl["max_stretch"] > 2.0
    assert deform_bl_20s is not None and deform_bl_20s["max_stretch"] > 2.0
    gltf_sp, bin_sp = qc_glb.ler_glb_bin(spike_glb)
    deform_glb = qc_deformacao._medir_deformacao_glb_lbs(gltf_sp, bin_sp)
    by_name = {c["nome"]: c for c in deform_glb["clipes"]}
    assert by_name["spike_1s"]["max_stretch"] == pytest.approx(deform_bl_1s["max_stretch"], rel=0.05)
    assert by_name["spike_6s"]["max_stretch"] == pytest.approx(deform_bl["max_stretch"], rel=0.05)
    assert by_name["spike_20s"]["max_stretch"] == pytest.approx(deform_bl_20s["max_stretch"], rel=0.05)

    # 7. Round-trip CLI: forge3d import-anim <bvh> --alvo <rig.glb> --out <out.glb>
    bvh_path = _escrever_bvh_teste(tmp_path / "rt_walk.bvh")
    out_glb = tmp_path / "rt_out.glb"
    rc = main(
        [
            "import-anim",
            str(bvh_path),
            "--perfil",
            "godot4",
            "--alvo",
            str(rig_base_glb),
            "--out",
            str(out_glb),
            "--json",
        ]
    )
    assert rc == 0
    rep_cli = json.loads(capsys.readouterr().out)
    assert rep_cli
    assert out_glb.is_file()

    gltf_rt, bin_rt = qc_glb.ler_glb_bin(out_glb)
    anims_rt = qc_midia.animacoes(gltf_rt, bin_rt)
    assert len(anims_rt) >= 1
    assert anims_rt[0]["canais"] >= 1
    assert len(anims_rt[0]["movendo"]) >= 1
    assert qc_deformacao._medir_deformacao_glb_lbs(gltf_rt, bin_rt)["max_stretch"] >= 1.0

    # 8. Regressao #20: overwrite em import-anim --alvo nao duplica sufixo .001
    ovr_1 = tmp_path / "ovr_1.glb"
    ovr_2 = tmp_path / "ovr_2.glb"
    assert main(["import-anim", str(bvh_path), "--perfil", "godot4", "--nome", "walk_ovr", "--alvo", str(rig_base_glb), "--out", str(ovr_1), "--json"]) == 0
    _ = capsys.readouterr()
    assert main(["import-anim", str(bvh_path), "--perfil", "godot4", "--nome", "walk_ovr", "--alvo", str(ovr_1), "--out", str(ovr_2), "--json"]) == 0
    _ = capsys.readouterr()
    g_ovr, _b_ovr = qc_glb.ler_glb_bin(ovr_2)
    assert [a.get("name") for a in g_ovr.get("animations", [])] == ["walk_ovr"]


@pytest.mark.blender
def test_blender_run_lote_16_mocap_e2e(capsys: pytest.CaptureFixture[str]) -> None:
    """Regressao #17/#20: forge3d run examples/lote_16_mocap.yaml --nao-publicar --no-cache retorna exit 0."""
    _blender_bin()
    config.adicionar(Path("~/.local/state/forge3d/saida/lote_16_mocap").expanduser())
    rc = main(["run", str(RAIZ / "examples" / "lote_16_mocap.yaml"), "--nao-publicar", "--no-cache", "--json"])
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["exit"] == 0
    assert rep["itens"][0]["estado"] == "aprovado_nao_publicado"
