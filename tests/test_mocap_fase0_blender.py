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
    script_py = tmp_path / "run_mocap_batch.py"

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

    codigo = f"""
import json, math, sys
from pathlib import Path
sys.path.insert(0, {str(BLENDER_DIR)!r})

import bmesh, bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Quaternion, Vector

import autorig, autorig_pose_natural, mocap_retarget, postprocess, postprocess_deform, postprocess_lod_col

dados_in = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[sys.argv.index("--") + 2])


def _marcos_apose45():
    # L = -X, R = +X, frente = +Y, cima = +Z (45 deg apose exata)
    return {{
        "z_min": 0.0, "z_max": 1.80, "altura": 1.80, "cy": 0.0,
        "torso_hw": 0.14, "neck_hw": 0.05,
        "leg_top_z": 0.80, "hip_z": 0.88, "spine_z": 1.00, "spine1_z": 1.12,
        "chest_z": 1.24, "chest_top_z": 1.40, "neck_z": 1.50, "head_top_z": 1.80,
        "knee_z": 0.44, "ankle_z": 0.08,
        "leg_x_L": -0.10, "leg_x_R": 0.10, "foot_x_L": -0.10, "foot_x_R": 0.10,
        "foot_y": 0.14, "toe_y": 0.20,
        "braco_L": {{
            "clav_x": -0.06,
            "shoulder": Vector((-0.18, 0.0, 1.38)),
            "elbow": Vector((-0.38, 0.0, 1.18)),
            "wrist": Vector((-0.56, 0.0, 1.00)),
            "tip": Vector((-0.64, 0.0, 0.92)),
        }},
        "braco_R": {{
            "clav_x": 0.06,
            "shoulder": Vector((0.18, 0.0, 1.38)),
            "elbow": Vector((0.38, 0.0, 1.18)),
            "wrist": Vector((0.56, 0.0, 1.00)),
            "tip": Vector((0.64, 0.0, 0.92)),
        }},
    }}


def _criar_rig_e_malha(nome_rig, esqueleto, *, com_malha_hum=True):
    ossos = autorig._construir_ossos(esqueleto, _marcos_apose45())
    rig = postprocess.criar_armadura(ossos, nome=nome_rig)
    if not com_malha_hum:
        return rig, None
    bm = bmesh.new()
    # Caixa de corpo + bracos/pernas para dar pesos reais aos ossos
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= 0.25
        v.co.y *= 0.20
        v.co.z = (v.co.z + 0.5) * 1.80
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
    # Adiciona vertices nas pontas de bracos e pernas para G16/natural_pose
    for b in rig.data.bones:
        bmesh.ops.create_cube(bm, size=0.04, matrix=Matrix.Translation(b.head_local))
    me = bpy.data.meshes.new(f"{{nome_rig}}_mesh")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(f"{{nome_rig}}_obj", me)
    bpy.context.scene.collection.objects.link(obj)
    uv = me.uv_layers.new(name="UVMap")
    for lp in me.loops:
        uv.data[lp.index].uv = ((lp.vertex_index % 2) * 0.5, 0.5)
    # Atribui cada vertice ao osso mais proximo
    bone_pts = [(b.name, (b.head_local + b.tail_local) * 0.5) for b in rig.data.bones]
    for bname, _ in bone_pts:
        obj.vertex_groups.new(name=bname)
    for v in me.vertices:
        bname = min(bone_pts, key=lambda bp: (v.co - bp[1]).length)[0]
        obj.vertex_groups[bname].add([v.index], 1.0, "REPLACE")
    obj.parent = rig
    mod = obj.modifiers.new("Arm", "ARMATURE")
    mod.object = rig
    return rig, obj


def _dir_mundo_osso(rig, osso_nome):
    pb = rig.pose.bones[osso_nome]
    return ((rig.matrix_world @ pb.matrix).to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()


def _ang_vecs_deg(v1, v2):
    d = max(-1.0, min(1.0, float(v1.normalized().dot(v2.normalized()))))
    return math.degrees(math.acos(d))


def _avaliar_frame(rig, acao, frame_idx):
    rig.animation_data_create()
    rig.animation_data.action = acao
    if hasattr(rig.animation_data, "action_slot") and getattr(acao, "slots", None):
        rig.animation_data.action_slot = acao.slots[0]
    bpy.context.scene.frame_set(frame_idx)
    bpy.context.view_layer.update()


bpy.ops.wm.read_factory_settings(use_empty=True)

perfil_g4 = dados_in["perfil_g4"]
perfil_g4_aa = dados_in["perfil_g4_aa"]
perfil_r15 = dados_in["perfil_r15"]

# 1. Rigs de teste: godot-humanoid@1 (45), godot-humanoid-aa@1 (45), r15@1 (natural_14 apos bake)
rig_g4, mesh_g4 = _criar_rig_e_malha("RigG4", "godot-humanoid@1")
rig_aa, mesh_aa = _criar_rig_e_malha("RigAA", "godot-humanoid-aa@1")
rig_r15, mesh_r15 = _criar_rig_e_malha("RigR15", "r15@1")

# Exporta rig_g4 limpo em GLB para round-trip CLI import-anim --alvo
bpy.ops.object.select_all(action="DESELECT")
rig_g4.select_set(True)
mesh_g4.select_set(True)
bpy.context.view_layer.objects.active = rig_g4
postprocess_lod_col.exportar({str(rig_base_glb)!r}, [rig_g4, mesh_g4], True, com_animacao=False)

# Assa pose rest natural 14 deg em r15@1
info_nat = autorig_pose_natural.assar_pose_rest_natural(mesh_r15, rig_r15, angulo_alvo_graus=14.0)

pipe_g4 = dados_in["pipe_g4"]
pipe_aa = dados_in["pipe_aa"]
pipe_r15 = dados_in["pipe_r15"]

res_g4 = mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_g4], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
res_aa = mocap_retarget.retarget_clipes_mocap(rig_aa, [pipe_aa], perfil_g4_aa, aplicar_ik_pes=False, aplicar_ground_clamp=False)
res_r15 = mocap_retarget.retarget_clipes_mocap(rig_r15, [pipe_r15], perfil_r15, aplicar_ik_pes=False, aplicar_ground_clamp=False)

ac_g4 = rig_g4.animation_data.nla_tracks["tpose_raise"].strips[0].action
ac_aa = rig_aa.animation_data.nla_tracks["tpose_raise"].strips[0].action
ac_r15 = rig_r15.animation_data.nla_tracks["tpose_raise"].strips[0].action

conjugacao_diffs = {{}}
pares_ossos = [
    ("UpperArm.L", "LeftUpperArm"),
    ("LowerArm.L", "LeftLowerArm"),
    ("UpperArm.R", "RightUpperArm"),
    ("UpperLeg.L", "LeftUpperLeg"),
]
tpose_f0_arm_l_err = {{}}
for fr in (int(round(ac_g4.frame_range[0])), int(round(ac_g4.frame_range[1]))):
    _avaliar_frame(rig_g4, ac_g4, fr)
    _avaliar_frame(rig_aa, ac_aa, fr)
    _avaliar_frame(rig_r15, ac_r15, fr)
    if fr == int(round(ac_g4.frame_range[0])):
        tpose_f0_arm_l_err["g4"] = _ang_vecs_deg(_dir_mundo_osso(rig_g4, "UpperArm.L"), Vector((-1.0, 0.0, 0.0)))
        tpose_f0_arm_l_err["r15"] = _ang_vecs_deg(_dir_mundo_osso(rig_r15, "LeftUpperArm"), Vector((-1.0, 0.0, 0.0)))
    for og, or15 in pares_ossos:
        d_g4_r15 = _ang_vecs_deg(_dir_mundo_osso(rig_g4, og), _dir_mundo_osso(rig_r15, or15))
        d_g4_aa = _ang_vecs_deg(_dir_mundo_osso(rig_g4, og), _dir_mundo_osso(rig_aa, og))
        conjugacao_diffs[f"{{og}}_f{{fr}}_g4_r15"] = round(d_g4_r15, 4)
        conjugacao_diffs[f"{{og}}_f{{fr}}_g4_aa"] = round(d_g4_aa, 4)

rig_g4.animation_data.action = None
rig_aa.animation_data.action = None
rig_r15.animation_data.action = None

pipe_c_g4 = dados_in["pipe_c_g4"]
pipe_c_r15 = dados_in["pipe_c_r15"]
mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_c_g4], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
mocap_retarget.retarget_clipes_mocap(rig_r15, [pipe_c_r15], perfil_r15, aplicar_ik_pes=False, aplicar_ground_clamp=False)

ac_c_g4 = rig_g4.animation_data.nla_tracks["collapse_2_1"].strips[0].action
ac_c_r15 = rig_r15.animation_data.nla_tracks["collapse_2_1"].strips[0].action
_avaliar_frame(rig_g4, ac_c_g4, 1)
_avaliar_frame(rig_r15, ac_c_r15, 1)

collapse_diffs = {{
    "torso_g4_vs_r15": round(_ang_vecs_deg(_dir_mundo_osso(rig_g4, "Chest"), _dir_mundo_osso(rig_r15, "UpperTorso")), 4),
    "arm_l_g4_vs_r15": round(_ang_vecs_deg(_dir_mundo_osso(rig_g4, "UpperArm.L"), _dir_mundo_osso(rig_r15, "LeftUpperArm")), 4),
    "torso_tilt_deg": round(_ang_vecs_deg(_dir_mundo_osso(rig_r15, "UpperTorso"), Vector((0.0, 0.0, 1.0))), 4),
}}
rig_g4.animation_data.action = None
rig_r15.animation_data.action = None

pipe_raw = dados_in["pipe_raw"]
pipe_ik = dados_in["pipe_ik"]

mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_raw], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_ik], perfil_g4, aplicar_ik_pes=True, aplicar_ground_clamp=True)

action_after_retarget_is_none = (rig_g4.animation_data.action is None)

_, _, z_chao = autorig_pose_natural.altura_rig_e_chao(rig_g4)
ac_raw = rig_g4.animation_data.nla_tracks["ik_raw_fk"].strips[0].action
ac_ik = rig_g4.animation_data.nla_tracks["ik_locked"].strips[0].action


def _foot_xy_and_min_z(rig, acao, frame_ids):
    pts_xy = []
    min_z = float("inf")
    mw = rig.matrix_world
    for fr in frame_ids:
        _avaliar_frame(rig, acao, fr)
        pb_l = rig.pose.bones["Foot.L"]
        pos_l = (mw @ pb_l.matrix).translation
        pts_xy.append((float(pos_l.x), float(pos_l.y)))
        for pn in ("Foot.L", "Foot.R", "Toe.L", "Toe.R"):
            pb = rig.pose.bones.get(pn)
            if pb is not None:
                m_w = mw @ pb.matrix
                min_z = min(min_z, float(m_w.translation.z), float((m_w @ Vector((0.0, pb.bone.length, 0.0))).z))
    ref_x, ref_y = pts_xy[0]
    slide = max(math.hypot(x - ref_x, y - ref_y) for x, y in pts_xy)
    return slide, min_z


fr_ik0 = int(round(ac_ik.frame_range[0]))
fr_ik1 = int(round(ac_ik.frame_range[1]))
slide_raw_int, _ = _foot_xy_and_min_z(rig_g4, ac_raw, [fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6])
slide_ik_int, _ = _foot_xy_and_min_z(rig_g4, ac_ik, [fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6])
slide_raw_all, _ = _foot_xy_and_min_z(rig_g4, ac_raw, [fr_ik0 + 2, fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6, fr_ik0 + 7])
slide_ik_all, _ = _foot_xy_and_min_z(rig_g4, ac_ik, [fr_ik0 + 2, fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6, fr_ik0 + 7])
_, min_z_ik = _foot_xy_and_min_z(rig_g4, ac_ik, list(range(fr_ik0, fr_ik1 + 1)))
rig_g4.animation_data.action = None

# Verificar Blender 5.2.5 Slotted Actions, LINEAR keyframes e NLA muted
track_ik = rig_g4.animation_data.nla_tracks["ik_locked"]
strip_ik = track_ik.strips[0]
has_slots = bool(getattr(ac_ik, "slots", None))
cb = anim_utils.action_get_channelbag_for_slot(ac_ik, ac_ik.slots[0]) if has_slots else None
fcurves_ik = list(cb.fcurves) if cb is not None else []
interps = sorted({{kp.interpolation for fc in fcurves_ik for kp in fc.keyframe_points}})
slotted_ok = (
    has_slots
    and cb is not None
    and len(fcurves_ik) > 0
    and interps == ["LINEAR"]
    and bool(track_ik.mute)
    and getattr(strip_ik, "action_slot", None) == ac_ik.slots[0]
)

# 4b. Regressao #20: ground clamp em todos sub-frames (sem short-circuit) + IK ciclico em clip_walk.bvh
mocap_retarget.retarget_clipes_mocap(rig_g4, [dados_in["pipe_sub_clamp"]], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=True)
ac_sub = rig_g4.animation_data.nla_tracks["subframe_clamp"].strips[0].action
fr_sub0 = int(round(ac_sub.frame_range[0]))
fr_sub1 = int(round(ac_sub.frame_range[1]))
_, min_z_sub_all = _foot_xy_and_min_z(rig_g4, ac_sub, list(range(fr_sub0, fr_sub1 + 1)))
rig_g4.animation_data.action = None

rig_cyc, mesh_cyc = _criar_rig_e_malha("RigCyc", "godot-humanoid@1")
mocap_retarget.retarget_clipes_mocap(rig_cyc, [dados_in["pipe_walk_cyc"]], perfil_g4, aplicar_ik_pes=True, aplicar_ground_clamp=True)
bpy.ops.object.select_all(action="DESELECT")
rig_cyc.select_set(True)
mesh_cyc.select_set(True)
bpy.context.view_layer.objects.active = rig_cyc
postprocess_lod_col.exportar({str(walk_cyc_glb)!r}, [rig_cyc, mesh_cyc], True, com_animacao=True)

# 5. Teste postprocess_deform.medir_deformacao_animacao: pico em 6.0s entre pontos 1/8 + paridade glb_lbs
bpy.ops.wm.read_factory_settings(use_empty=True)
rig_d, mesh_d = _criar_rig_e_malha("RigDef", "godot-humanoid@1", com_malha_hum=False)
bm_d = bmesh.new()
# Caixa pequena na mao conectada entre Hips e UpperLeg.L para gerar esticamento > 5x ao girar UpperLeg.L 150 deg
ret_leg = bmesh.ops.create_cube(bm_d, size=0.1)
for v in ret_leg["verts"]:
    v.co += Vector((0.10, 0.0, 0.45))
ret_hand = bmesh.ops.create_cube(bm_d, size=0.02)
v_hand = ret_hand["verts"]
for v in v_hand:
    v.co += Vector((0.10, 0.0, 0.25))
me_d = bpy.data.meshes.new("DefMesh")
bm_d.to_mesh(me_d)
bm_d.free()
mesh_d = bpy.data.objects.new("DefMesh", me_d)
bpy.context.scene.collection.objects.link(mesh_d)
uv_d = me_d.uv_layers.new(name="UVMap")
for lp in me_d.loops:
    uv_d.data[lp.index].uv = ((lp.vertex_index % 2) * 0.5, 0.5)
vg_hips = mesh_d.vertex_groups.new(name="Hips")
vg_leg = mesh_d.vertex_groups.new(name="UpperLeg.L")
vg_hips.add(list(range(8)) + [8, 9], 1.0, "REPLACE")
vg_leg.add([10, 11, 12, 13, 14, 15], 1.0, "REPLACE")
mesh_d.parent = rig_d
mod_d = mesh_d.modifiers.new("Arm", "ARMATURE")
mod_d.object = rig_d

rig_d.animation_data_create()
def _criar_acao_spike(rig_obj, nome, kf_degs):
    ac = bpy.data.actions.new(nome)
    rig_obj.animation_data.action = ac
    if hasattr(rig_obj.animation_data, "action_slot") and getattr(ac, "slots", None):
        rig_obj.animation_data.action_slot = ac.slots[0]
    pb = rig_obj.pose.bones["UpperLeg.L"]
    pb.rotation_mode = "QUATERNION"
    for fr, deg in kf_degs:
        pb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(deg))
        pb.keyframe_insert("rotation_quaternion", frame=fr)
    cb = anim_utils.action_get_channelbag_for_slot(ac, ac.slots[0])
    for fc in cb.fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
        fc.update()
    tr = rig_obj.animation_data.nla_tracks.new()
    tr.name = nome
    st = tr.strips.new(nome, 1, ac)
    if hasattr(st, "action_slot") and getattr(ac, "slots", None):
        st.action_slot = ac.slots[0]
    tr.mute = True
    rig_obj.animation_data.action = None
    pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)


bpy.context.scene.render.fps = 24
# 1.0s (24 frames -> 9 amostras, dt=3 frames): pico entre fr 10 e 13 (t=0.4375s -> fr 11.5) nao e amostrado
_criar_acao_spike(rig_d, "spike_1s", ((1, 0.0), (10, 0.0), (11, 150.0), (12, 150.0), (13, 0.0), (25, 0.0)))
# 6.0s (144 frames -> 37 amostras, dt=4 frames): fr 65, 69 entre grade 1/8 (55, 73)
_criar_acao_spike(rig_d, "spike_6s", ((1, 0.0), (59, 0.0), (65, 150.0), (66, 150.0), (69, 150.0), (71, 0.0), (145, 0.0)))
# 20.0s (480 frames -> teto 65 amostras, dt=7.5 frames): k=3 -> fr 1 + 22.5 -> fr 23,24 (t=0.9375s)
_criar_acao_spike(rig_d, "spike_20s", ((1, 0.0), (21, 0.0), (23, 150.0), (24, 150.0), (26, 0.0), (481, 0.0)))

deform_bl_1s = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{{"nome": "spike_1s", "duracao_s": 1.0, "frames": 24}}]
)
deform_bl = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{{"nome": "spike_6s", "duracao_s": 6.0, "frames": 144}}]
)
deform_bl_20s = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{{"nome": "spike_20s", "duracao_s": 20.0, "frames": 480}}]
)
bpy.ops.object.select_all(action="DESELECT")
rig_d.select_set(True)
mesh_d.select_set(True)
bpy.context.view_layer.objects.active = rig_d
postprocess_lod_col.exportar({str(spike_glb)!r}, [rig_d, mesh_d], True, com_animacao=True)

out_path.write_text(json.dumps({{
    "info_nat": info_nat,
    "tpose_f0_arm_l_err": tpose_f0_arm_l_err,
    "conjugacao_diffs": conjugacao_diffs,
    "collapse_diffs": collapse_diffs,
    "slide_raw_int": slide_raw_int,
    "slide_ik_int": slide_ik_int,
    "slide_raw_all": slide_raw_all,
    "slide_ik_all": slide_ik_all,
    "z_chao": z_chao,
    "min_z_ik": min_z_ik,
    "min_z_sub_all": min_z_sub_all,
    "action_after_retarget_is_none": action_after_retarget_is_none,
    "slotted_ok": slotted_ok,
    "interps": interps,
    "deform_bl_1s": deform_bl_1s,
    "deform_bl": deform_bl,
    "deform_bl_20s": deform_bl_20s,
}}), encoding="utf-8")
"""
    script_py.write_text(codigo, encoding="utf-8")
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
