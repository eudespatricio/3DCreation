"""Testes independentes de contrato para Fase 0 MoCap (schemas, BVH, motion_clip, rbx_anim, G10/G14/G16 e CLI)."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

import jsonschema
import pytest
import yaml

from forge3d import (
    config,
    migrate,
    profiles,
    publish,
    qc,
    qc_deformacao,
    qc_gates_ext,
    qc_midia,
    qc_roblox_anim,
    rbx_anim,
    rbx_xml,
    spec,
    spec_canon,
    verify,
)
from forge3d.canonical import canon, sha256_arquivo, sha256_bytes
from forge3d.cli.main import main
from forge3d.errors import ForgeError

RAIZ = Path(__file__).resolve().parents[1]
SCHEMAS_DIR = RAIZ / "schemas"
EXEMPLOS_DIR = RAIZ / "examples"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


# ------------------------------------------------------------------ helpers matematicos & fixtures


def _q_norm(q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    n = math.sqrt(sum(c * c for c in q))
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n) if n > 1e-12 else (1.0, 0.0, 0.0, 0.0)


def _q_axis_deg(axis: tuple[float, float, float], deg: float) -> tuple[float, float, float, float]:
    ax, ay, az = axis
    n = math.sqrt(ax * ax + ay * ay + az * az)
    ax, ay, az = ax / n, ay / n, az / n
    half = math.radians(deg) * 0.5
    s = math.sin(half)
    return _q_norm((math.cos(half), ax * s, ay * s, az * s))


def _q_mul(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return _q_norm(
        (
            aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
        )
    )


def _q_dot(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]


def _q_ang_rad(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    d = min(1.0, max(-1.0, abs(_q_dot(_q_norm(a), _q_norm(b)))))
    return 2.0 * math.acos(d)


def _mat3_angle_deg(m: list[float] | tuple[float, ...]) -> float:
    tr = float(m[0]) + float(m[4]) + float(m[8])
    return math.degrees(math.acos(max(-1.0, min(1.0, (tr - 1.0) * 0.5))))


def _motion_clip_minimo(
    *,
    nome: str = "mocap_teste",
    pose_rest: str = "natural_14",
    fps: float = 24.0,
    loop: bool = False,
    in_place: bool = True,
    frames: list[dict] | None = None,
    ossos: list[str] | None = None,
) -> dict:
    if frames is None:
        frames = [
            {"t_s": 0.0, "rotacoes_quat_wxyz": {"quadril": [1.0, 0.0, 0.0, 0.0]}, "deslocamento_raiz_m": [0.0, 0.0, 0.0]},
            {"t_s": 0.5, "rotacoes_quat_wxyz": {"quadril": list(_q_axis_deg((1.0, 0.0, 0.0), 15.0))}, "deslocamento_raiz_m": [0.0, 0.0, 0.02]},
        ]
    if ossos is None:
        ossos = sorted({k for f in frames for k in f["rotacoes_quat_wxyz"]})
    dur = max(float(frames[-1]["t_s"]), 1.0 / fps)
    return {
        "schema": "forge3d/motion_clip@1",
        "nome": nome,
        "espaco_coordenadas": {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"},
        "pose_rest_referencia": pose_rest,
        "fps": fps,
        "duracao_s": dur,
        "loop": loop,
        "in_place": in_place,
        "ossos_semanticos": ossos,
        "frames": frames,
        "confianca": {"media": 0.95, "minima": 0.85},
        "proveniencia": {
            "origem_sha256": "a" * 64,
            "extrator": "bvh_import",
            "licenca": {"modelo": "CC0-1.0", "uso_comercial": True, "notice": "CC0"},
        },
    }


def _escrever_bvh_mixamo(
    destino: Path,
    *,
    num_frames: int = 21,
    frame_time: float = 0.05,
    root_pos_fn=None,
    joint_rot_fn=None,
) -> Path:
    """Escreve BVH estilo Mixamo em cm (altura ~170 cm -> auto-escala para metros)."""
    bones_order = [
        "mixamorig:Hips",
        "mixamorig:Spine",
        "mixamorig:Spine1",
        "mixamorig:Spine2",
        "mixamorig:Neck",
        "mixamorig:Head",
        "mixamorig:LeftShoulder",
        "mixamorig:LeftArm",
        "mixamorig:LeftForeArm",
        "mixamorig:LeftHand",
        "mixamorig:RightShoulder",
        "mixamorig:RightArm",
        "mixamorig:RightForeArm",
        "mixamorig:RightHand",
        "mixamorig:LeftUpLeg",
        "mixamorig:LeftLeg",
        "mixamorig:LeftFoot",
        "mixamorig:LeftToeBase",
        "mixamorig:RightUpLeg",
        "mixamorig:RightLeg",
        "mixamorig:RightFoot",
        "mixamorig:RightToeBase",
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
            End Site
            {
              OFFSET 0.0 18.0 0.0
            }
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
                End Site
                {
                  OFFSET 12.0 0.0 0.0
                }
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
                End Site
                {
                  OFFSET -12.0 0.0 0.0
                }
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
          End Site
          {
            OFFSET 0.0 0.0 8.0
          }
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
          End Site
          {
            OFFSET 0.0 0.0 8.0
          }
        }
      }
    }
  }
}
"""
    linhas = [hierarchy.rstrip(), "MOTION", f"Frames: {num_frames}", f"Frame Time: {frame_time:.6f}"]
    for i in range(num_frames):
        t = i * frame_time
        px, py, pz = root_pos_fn(i, t) if root_pos_fn else (0.0, 95.0, 0.0)
        rots = joint_rot_fn(i, t) if joint_rot_fn else {}
        vals = [px, py, pz]
        for b in bones_order:
            z_d, x_d, y_d = rots.get(b, (0.0, 0.0, 0.0))
            vals.extend([z_d, x_d, y_d])
        linhas.append(" ".join(f"{v:.5f}" for v in vals))
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return destino


def _escrever_bvh_cmu(destino: Path, *, num_frames: int = 10, frame_time: float = 0.033333) -> Path:
    """Escreve BVH estilo CMU (LowerBack, Neck1, XYZ channels, ~30 u/m)."""
    bones = [
        "Hips", "LowerBack", "Spine", "Spine1", "Neck", "Neck1", "Head",
        "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
        "RightShoulder", "RightArm", "RightForeArm", "RightHand",
        "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase",
        "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase",
    ]
    hierarchy = """HIERARCHY
ROOT Hips
{
  OFFSET 0.0 0.0 0.0
  CHANNELS 6 Xposition Yposition Zposition Xrotation Yrotation Zrotation
  JOINT LowerBack
  {
    OFFSET 0.0 3.0 0.0
    CHANNELS 3 Xrotation Yrotation Zrotation
    JOINT Spine
    {
      OFFSET 0.0 4.0 0.0
      CHANNELS 3 Xrotation Yrotation Zrotation
      JOINT Spine1
      {
        OFFSET 0.0 4.0 0.0
        CHANNELS 3 Xrotation Yrotation Zrotation
        JOINT Neck
        {
          OFFSET 0.0 3.0 0.0
          CHANNELS 3 Xrotation Yrotation Zrotation
          JOINT Neck1
          {
            OFFSET 0.0 2.0 0.0
            CHANNELS 3 Xrotation Yrotation Zrotation
            JOINT Head
            {
              OFFSET 0.0 3.0 0.0
              CHANNELS 3 Xrotation Yrotation Zrotation
              End Site
              {
                OFFSET 0.0 3.0 0.0
              }
            }
          }
        }
        JOINT LeftShoulder
        {
          OFFSET 2.0 2.0 0.0
          CHANNELS 3 Xrotation Yrotation Zrotation
          JOINT LeftArm
          {
            OFFSET 4.0 0.0 0.0
            CHANNELS 3 Xrotation Yrotation Zrotation
            JOINT LeftForeArm
            {
              OFFSET 6.0 0.0 0.0
              CHANNELS 3 Xrotation Yrotation Zrotation
              JOINT LeftHand
              {
                OFFSET 5.0 0.0 0.0
                CHANNELS 3 Xrotation Yrotation Zrotation
                End Site
                {
                  OFFSET 2.0 0.0 0.0
                }
              }
            }
          }
        }
        JOINT RightShoulder
        {
          OFFSET -2.0 2.0 0.0
          CHANNELS 3 Xrotation Yrotation Zrotation
          JOINT RightArm
          {
            OFFSET -4.0 0.0 0.0
            CHANNELS 3 Xrotation Yrotation Zrotation
            JOINT RightForeArm
            {
              OFFSET -6.0 0.0 0.0
              CHANNELS 3 Xrotation Yrotation Zrotation
              JOINT RightHand
              {
                OFFSET -5.0 0.0 0.0
                CHANNELS 3 Xrotation Yrotation Zrotation
                End Site
                {
                  OFFSET -2.0 0.0 0.0
                }
              }
            }
          }
        }
      }
    }
  }
  JOINT LeftUpLeg
  {
    OFFSET 3.0 -1.0 0.0
    CHANNELS 3 Xrotation Yrotation Zrotation
    JOINT LeftLeg
    {
      OFFSET 0.0 -12.0 0.0
      CHANNELS 3 Xrotation Yrotation Zrotation
      JOINT LeftFoot
      {
        OFFSET 0.0 -11.0 0.0
        CHANNELS 3 Xrotation Yrotation Zrotation
        JOINT LeftToeBase
        {
          OFFSET 0.0 -2.0 4.0
          CHANNELS 3 Xrotation Yrotation Zrotation
          End Site
          {
            OFFSET 0.0 0.0 2.0
          }
        }
      }
    }
  }
  JOINT RightUpLeg
  {
    OFFSET -3.0 -1.0 0.0
    CHANNELS 3 Xrotation Yrotation Zrotation
    JOINT RightLeg
    {
      OFFSET 0.0 -12.0 0.0
      CHANNELS 3 Xrotation Yrotation Zrotation
      JOINT RightFoot
      {
        OFFSET 0.0 -11.0 0.0
        CHANNELS 3 Xrotation Yrotation Zrotation
        JOINT RightToeBase
        {
          OFFSET 0.0 -2.0 4.0
          CHANNELS 3 Xrotation Yrotation Zrotation
          End Site
          {
            OFFSET 0.0 0.0 2.0
          }
        }
      }
    }
  }
}
"""
    linhas = [hierarchy.rstrip(), "MOTION", f"Frames: {num_frames}", f"Frame Time: {frame_time:.6f}"]
    for i in range(num_frames):
        ang = 20.0 * math.sin(2.0 * math.pi * i / max(1, num_frames - 1))
        vals = [0.0, 27.0, float(i) * 1.5]
        for b in bones:
            vals.extend([ang, 0.0, 0.0] if b == "LeftArm" else ([ang * 0.5, 0.0, 0.0] if b == "LeftUpLeg" else [0.0, 0.0, 0.0]))
        linhas.append(" ".join(f"{v:.5f}" for v in vals))
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return destino


def _pack_glb(gltf: dict, buf: bytearray) -> bytes:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    gltf["buffers"] = [{"byteLength": len(buf)}]
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(buf)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(jb), 0x4E4F534A) + jb
        + struct.pack("<II", len(buf), 0x004E4942) + bytes(buf)
    )


def _add_bv(buf: bytearray, bvs: list[dict], raw: bytes, target: int | None = None) -> int:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    bv: dict = {"buffer": 0, "byteOffset": len(buf), "byteLength": len(raw)}
    if target is not None:
        bv["target"] = target
    buf.extend(raw)
    bvs.append(bv)
    return len(bvs) - 1


def _box_geom(center: tuple[float, float, float], half: tuple[float, float, float]):
    cx, cy, cz = center
    hx, hy, hz = half
    verts = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]
    return verts, tris


def _skinned_glb_custom_anim(
    *,
    anim_nome: str,
    tempos: list[float],
    rots_xyzw: list[tuple[float, float, float, float]],
    tear_def06: bool = False,
) -> tuple[dict, bytes]:
    """Cria GLB skinned com sampler arbitrario em UpperLeg.L (slot 2) para testes G10/G16."""
    v_leg, t_leg = _box_geom((0.10, 0.25, 0.0), (0.05, 0.20, 0.05))
    v_hand, t_hand = _box_geom((0.45, 0.80, 0.0), (0.01, 0.01, 0.01))
    verts = v_leg + v_hand
    tris = t_leg + [(a + 8, b + 8, c + 8) for a, b, c in t_hand]
    j_weights = [(2, 1.0)] * 8 + [(5, 1.0)] * 8
    if tear_def06:
        j_weights[8] = j_weights[9] = (2, 1.0)
    joint_specs = [
        ("Root", None, (0.0, 0.0, 0.0)),
        ("Hips", 0, (0.0, 0.50, 0.0)),
        ("UpperLeg.L", 1, (0.10, 0.45, 0.0)),
        ("Chest", 1, (0.0, 0.75, 0.0)),
        ("UpperArm.L", 3, (0.25, 0.80, 0.0)),
        ("Hand.L", 4, (0.45, 0.80, 0.0)),
    ]
    nodes: list[dict] = [{"name": "MeshNode", "mesh": 0, "skin": 0}]
    world_pos = [pos for _, _, pos in joint_specs]
    children_map: dict[int, list[int]] = {i: [] for i in range(len(joint_specs))}
    for i, (_, p_i, _) in enumerate(joint_specs):
        if p_i is not None:
            children_map[p_i].append(i + 1)
    for i, (nome, p_i, pos) in enumerate(joint_specs):
        p_pos = world_pos[p_i] if p_i is not None else (0.0, 0.0, 0.0)
        nd: dict = {"name": nome, "translation": [pos[k] - p_pos[k] for k in range(3)]}
        if children_map[i]:
            nd["children"] = children_map[i]
        nodes.append(nd)

    buf, bvs = bytearray(), []
    bv_p = _add_bv(buf, bvs, b"".join(struct.pack("<3f", *v) for v in verts), 34962)
    bv_n = _add_bv(buf, bvs, b"".join(struct.pack("<3f", 0.0, 1.0, 0.0) for _ in verts), 34962)
    bv_u = _add_bv(buf, bvs, b"".join(struct.pack("<2f", (i % 2) * 0.8 + 0.1, ((i // 2) % 2) * 0.8 + 0.1) for i in range(len(verts))), 34962)
    bv_j = _add_bv(buf, bvs, b"".join(struct.pack("<4B", slot, 0, 0, 0) for slot, _ in j_weights), 34962)
    bv_w = _add_bv(buf, bvs, b"".join(struct.pack("<4f", w, 0.0, 0.0, 0.0) for _, w in j_weights), 34962)
    bv_i = _add_bv(buf, bvs, b"".join(struct.pack("<3H", *t) for t in tris), 34963)
    bv_ibm = _add_bv(buf, bvs, b"".join(struct.pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -px, -py, -pz, 1) for px, py, pz in world_pos))
    bv_t = _add_bv(buf, bvs, b"".join(struct.pack("<f", t) for t in tempos))
    bv_r = _add_bv(buf, bvs, b"".join(struct.pack("<4f", *q) for q in rots_xyzw))
    bv_r2 = _add_bv(buf, bvs, b"".join(struct.pack("<4f", *q) for q in rots_xyzw))
    xs, ys, zs = [v[0] for v in verts], [v[1] for v in verts], [v[2] for v in verts]
    accessors = [
        {"bufferView": bv_p, "componentType": 5126, "count": len(verts), "type": "VEC3", "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
        {"bufferView": bv_n, "componentType": 5126, "count": len(verts), "type": "VEC3"},
        {"bufferView": bv_u, "componentType": 5126, "count": len(verts), "type": "VEC2"},
        {"bufferView": bv_j, "componentType": 5121, "count": len(verts), "type": "VEC4"},
        {"bufferView": bv_w, "componentType": 5126, "count": len(verts), "type": "VEC4"},
        {"bufferView": bv_i, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
        {"bufferView": bv_ibm, "componentType": 5126, "count": len(joint_specs), "type": "MAT4"},
        {"bufferView": bv_t, "componentType": 5126, "count": len(tempos), "type": "SCALAR", "min": [min(tempos)], "max": [max(tempos)]},
        {"bufferView": bv_r, "componentType": 5126, "count": len(rots_xyzw), "type": "VEC4"},
        {"bufferView": bv_r2, "componentType": 5126, "count": len(rots_xyzw), "type": "VEC4"},
    ]
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": nodes,
        "skins": [{"joints": list(range(1, len(joint_specs) + 1)), "inverseBindMatrices": 6}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2, "JOINTS_0": 3, "WEIGHTS_0": 4}, "indices": 5, "material": 0}]}],
        "materials": [{"name": "mat0", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.7, 1.0]}}],
        "accessors": accessors,
        "bufferViews": bvs,
        "animations": [
            {
                "name": anim_nome,
                "channels": [
                    {"sampler": 0, "target": {"node": 3, "path": "rotation"}},
                    {"sampler": 1, "target": {"node": 5, "path": "rotation"}},
                ],
                "samplers": [
                    {"input": 7, "interpolation": "LINEAR", "output": 8},
                    {"input": 7, "interpolation": "LINEAR", "output": 9},
                ],
            }
        ],
    }
    raw = _pack_glb(gltf, buf)
    return qc.ler_glb_bin(raw)


# ------------------------------------------------------------------ 1. Schemas & retrocompatibilidade


def test_schemas_draft2020_12_e_retrocompat(tmp_path: Path) -> None:
    mc_schema = json.loads((SCHEMAS_DIR / "motion_clip.v1.schema.json").read_text(encoding="utf-8"))
    spec7_schema = json.loads((SCHEMAS_DIR / "spec.v7.schema.json").read_text(encoding="utf-8"))
    man8_schema = json.loads((SCHEMAS_DIR / "manifest.v8.schema.json").read_text(encoding="utf-8"))

    for sch in (mc_schema, spec7_schema, man8_schema):
        jsonschema.Draft202012Validator.check_schema(sch)

    # motion_clip@1 valid e rejeicoes
    mc_val = jsonschema.Draft202012Validator(mc_schema)
    mc_doc = _motion_clip_minimo()
    mc_val.validate(mc_doc)
    mc_empty = json.loads(json.dumps(mc_doc))
    mc_empty["frames"] = []
    with pytest.raises(jsonschema.ValidationError):
        mc_val.validate(mc_empty)

    # spec@7 animacoes[] com formatos novos, sha256, in_place, faixa_s, licenca
    spec7_val = jsonschema.Draft202012Validator(spec7_schema)
    bvh_dummy = tmp_path / "walk.bvh"
    bvh_dummy.write_text("HIERARCHY\n", encoding="utf-8")
    spec7_doc = {
        "schema": "forge3d/spec@7",
        "projeto": "demo",
        "perfil": "godot4",
        "destino_exportacao": str(tmp_path / "out"),
        "lote": [
            {
                "id": "hero.mocap.01",
                "tipo": "personagem_humanoide",
                "rota": "blocky",
                "prompt": "guerreiro",
                "altura_metros": 1.80,
                "auto_rig": True,
                "animacoes": [
                    {"nome": "key_idle", "formato": "keyframe", "loop": True},
                    {"nome": "glb_walk", "formato": "glb_clip", "loop": True},
                    {
                        "nome": "walk_bvh",
                        "formato": "bvh",
                        "origem": str(bvh_dummy),
                        "sha256": "a" * 64,
                        "in_place": True,
                        "faixa_s": [0.0, 1.5],
                        "licenca": "CC0-1.0",
                        "loop": True,
                    },
                    {
                        "nome": "attack_mc",
                        "formato": "motion_clip",
                        "origem": str(tmp_path / "attack.motion.json"),
                        "sha256": "sha256:" + "b" * 64,
                        "in_place": False,
                        "faixa_s": [0.25, 1.0],
                        "licenca": {"modelo": "Apache-2.0", "uso_comercial": True, "notice": "ok"},
                        "loop": False,
                    },
                ],
            }
        ],
    }
    spec7_val.validate(spec7_doc)

    # Rejeita chave desconhecida em animacoes[]
    spec7_bad = json.loads(json.dumps(spec7_doc))
    spec7_bad["lote"][0]["animacoes"][0]["chave_invalida"] = True
    with pytest.raises(jsonschema.ValidationError):
        spec7_val.validate(spec7_bad)

    # manifest@8: aceita 30 e 64 animacoes com loop + origem_animacao, rejeita 65
    man8_val = jsonschema.Draft202012Validator(man8_schema)
    man7_ex = json.loads((EXEMPLOS_DIR / "manifest.exemplo.v7.json").read_text(encoding="utf-8"))
    man8_base = json.loads(json.dumps(man7_ex))
    man8_base["schema"] = "forge3d/manifest@8"

    def _anim_entries(n: int) -> list[dict]:
        origens = ("procedural", "keyframe", "glb_clip", "bvh", "motion_clip")
        return [
            {
                "nome": f"clip_{i:02d}",
                "duracao_s": 1.2,
                "ossos": ["Hips", "Chest"],
                "loop": i % 2 == 0,
                "origem_animacao": origens[i % len(origens)],
            }
            for i in range(n)
        ]

    for n_ok in (30, 64):
        cand = json.loads(json.dumps(man8_base))
        cand["animacoes"] = _anim_entries(n_ok)
        man8_val.validate(cand)

    man8_65 = json.loads(json.dumps(man8_base))
    man8_65["animacoes"] = _anim_entries(65)
    with pytest.raises(jsonschema.ValidationError):
        man8_val.validate(man8_65)

    # Retrocompatibilidade spec@1..@6 e manifest@1..@7
    for ex_nome in (
        "lote_01.yaml",
        "lote_03_kit.yaml",
        "lote_10_modular.yaml",
        "lote_11_hero_armor_set.yaml",
        "lote_12_creatures_mounts.yaml",
        "lote_13_scene_budget_aa.yaml",
    ):
        doc = spec.carregar_arquivo(EXEMPLOS_DIR / ex_nome)
        prep, _perfil, _avisos = spec.preparar(doc)
        assert prep["schema"] in spec.SPEC_SCHEMAS
    for v in range(1, 8):
        assert f"forge3d/manifest@{v}" in verify._VERSAO_POR_SCHEMA
    assert "forge3d/manifest@8" in verify._VERSAO_POR_SCHEMA
    assert "forge3d/spec@7" in spec.SPEC_SCHEMAS

    # publish.montar_manifesto emite manifest@8 propagando loop e origem_animacao
    perfil_g4 = profiles.carregar("godot4")
    man8_pub = publish.montar_manifesto(
        item={"id": "hero.mocap.01", "tipo": "personagem_humanoide", "rota": "blocky", "auto_rig": True, "esqueleto": "godot-humanoid@1"},
        spec_doc={"projeto": "demo", "perfil": "godot4"},
        spec_hash="sha256:" + "a" * 64,
        perfil_nome="godot4",
        perfil=perfil_g4,
        provider={"nome": "blocky", "versao": "1.0", "determinism": "D1"},
        resultado={"determinism": "D1", "arquivos": [{"caminho": "hero.glb", "papel": "mesh", "sha256": "sha256:" + "0" * 64, "bytes": 100, "nivel": 0, "triangulos": 120}]},
        relatorio_qc={
            "aprovado": True,
            "gates": [{"id": "G1", "status": "ok"}],
            "medidas": {
                "triangulos": 120,
                "vertices": 80,
                "bbox_m": [1.0, 1.8, 0.6],
                "materiais": 1,
                "esqueleto": "godot-humanoid@1",
                "ossos": 17,
                "animacoes": [
                    {"nome": "walk_bvh", "duracao_s": 1.2, "ossos": ["Hips", "UpperLeg.L"], "loop": True, "origem_animacao": "bvh"},
                    {"nome": "attack_mc", "duracao_s": 0.8, "ossos": ["Hips", "UpperArm.R"], "loop": False, "origem_animacao": "motion_clip"},
                ],
            },
        },
        licenca={"modelo": "CC0-1.0", "uso_comercial": True, "notice": "CC0"},
        run_id="20261209T000000Z-mocap",
    )
    assert man8_pub["schema"] == "forge3d/manifest@8"
    man8_val.validate(man8_pub)
    assert man8_pub["animacoes"][0]["loop"] is True
    assert man8_pub["animacoes"][0]["origem_animacao"] == "bvh"
    assert man8_pub["animacoes"][1]["loop"] is False
    assert man8_pub["animacoes"][1]["origem_animacao"] == "motion_clip"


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


def test_spec_regras_sha256_isolamento_estrito_i12_e_d6(tmp_path: Path) -> None:
    from forge3d import motion_clip

    bvh_path = _escrever_bvh_mixamo(tmp_path / "walk.bvh", num_frames=6)
    mc_path = tmp_path / "walk.motion.json"
    motion_clip.salvar_motion_clip(_motion_clip_minimo(nome="walk_mc"), mc_path)

    with pytest.raises(ForgeError) as exc_mc:
        motion_clip.carregar_motion_clip(mc_path, sha256_esperado="f" * 64)
    assert exc_mc.value.codigo == "FORGE-E-INPUT-TAMPERED"
    assert exc_mc.value.exit_code == 2

    def _spec_base(anim_entry: dict, *, isolamento: str = "padrao") -> dict:
        return {
            "schema": "forge3d/spec@7",
            "projeto": "demo",
            "perfil": "godot4",
            "destino_exportacao": str(tmp_path / "dest"),
            "requisicao": {"isolamento": isolamento},
            "lote": [
                {
                    "id": "hero.mocap.01",
                    "tipo": "personagem_humanoide",
                    "rota": "blocky",
                    "prompt": "heroi",
                    "altura_metros": 1.80,
                    "auto_rig": True,
                    "animacoes": [anim_entry],
                }
            ],
        }

    # Tampered sha256 em spec@7
    with pytest.raises(ForgeError) as exc_tamp:
        spec.preparar(
            _spec_base(
                {
                    "nome": "walk_bvh",
                    "formato": "bvh",
                    "origem": str(bvh_path),
                    "sha256": "0" * 64,
                    "licenca": "CC0-1.0",
                }
            )
        )
    assert exc_tamp.value.codigo == "FORGE-E-INPUT-TAMPERED"
    assert exc_tamp.value.exit_code == 2

    # Isolamento estrito exige sha256 em animacoes[] externas
    with pytest.raises(ForgeError) as exc_est:
        spec.preparar(
            _spec_base(
                {
                    "nome": "walk_bvh",
                    "formato": "bvh",
                    "origem": str(bvh_path),
                    "licenca": "CC0-1.0",
                },
                isolamento="estrito",
            )
        )
    assert exc_est.value.exit_code == 2
    assert exc_est.value.codigo in ("FORGE-E-INPUT-TAMPERED", "FORGE-E-SPEC")

    # I12: proibe /mnt/ na origem de animacao
    with pytest.raises(ForgeError) as exc_mnt:
        spec.preparar(
            _spec_base(
                {
                    "nome": "walk_bvh",
                    "formato": "bvh",
                    "origem": "/mnt/c/Users/test/walk.bvh",
                    "licenca": "CC0-1.0",
                }
            )
        )
    assert exc_mnt.value.exit_code == 2

    # D6: mudanca nos bytes do arquivo .bvh / .motion.json altera hash de spec_canon.resolver_item
    sha_bvh = sha256_arquivo(bvh_path)
    doc_ok, _perfil, _avisos = spec.preparar(
        _spec_base(
            {
                "nome": "walk_bvh",
                "formato": "bvh",
                "origem": str(bvh_path),
                "sha256": sha_bvh,
                "licenca": "CC0-1.0",
            }
        )
    )
    h1 = sha256_bytes(canon(spec_canon.resolver_item(doc_ok["lote"][0])))
    bvh_path.write_text(bvh_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    h2 = sha256_bytes(canon(spec_canon.resolver_item(doc_ok["lote"][0])))
    assert h1 != h2

    sha_mc = sha256_arquivo(mc_path)
    doc_mc, _p2, _a2 = spec.preparar(
        _spec_base(
            {
                "nome": "walk_mc",
                "formato": "motion_clip",
                "origem": str(mc_path),
                "sha256": sha_mc,
                "licenca": "CC0-1.0",
            }
        )
    )
    hm1 = sha256_bytes(canon(spec_canon.resolver_item(doc_mc["lote"][0])))
    motion_clip.salvar_motion_clip(_motion_clip_minimo(nome="walk_mc_v2"), mc_path)
    hm2 = sha256_bytes(canon(spec_canon.resolver_item(doc_mc["lote"][0])))
    assert hm1 != hm2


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


# ------------------------------------------------------------------ 6. CLI


def test_cli_import_anim_migrate_e_validate_lote16(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bvh_path = _escrever_bvh_mixamo(
        tmp_path / "hero_walk.bvh",
        num_frames=12,
        frame_time=1.0 / 24.0,
        joint_rot_fn=lambda i, _t: {"mixamorig:LeftArm": (0.0, 20.0 * math.sin(i * 0.5), 0.0)},
    )

    # 1) import-anim -> .motion.json
    out_motion = tmp_path / "hero_walk.motion.json"
    rc_m = main(["import-anim", str(bvh_path), "--perfil", "roblox-r15", "--out", str(out_motion), "--json"])
    assert rc_m == 0
    rep_m = json.loads(capsys.readouterr().out)
    assert out_motion.is_file()
    mc_doc = json.loads(out_motion.read_text(encoding="utf-8"))
    assert mc_doc["schema"] == "forge3d/motion_clip@1"
    assert rep_m

    # 2) import-anim -> .rbxmx (motor6d e bone)
    for modo in ("motor6d", "bone"):
        out_rbx = tmp_path / f"hero_{modo}.rbxmx"
        rc_r = main(
            ["import-anim", str(bvh_path), "--perfil", "roblox-r15", "--out", str(out_rbx), "--modo-rig", modo, "--json"]
        )
        assert rc_r == 0
        _ = json.loads(capsys.readouterr().out)
        assert out_rbx.is_file()
        place = rbx_anim.ler_place(out_rbx)
        assert len(place["clipes"]) == 1
        assert len(place["clipes"][0]["chaves"]) == 12

    # 3) migrate @1..@6 -> @7
    for src_name in ("lote_01.yaml", "lote_13_scene_budget_aa.yaml"):
        out_mig = tmp_path / f"mig_{src_name}"
        rc_mig = main(["migrate", str(EXEMPLOS_DIR / src_name), "--saida", str(out_mig), "--json"])
        assert rc_mig == 0
        rep_mig = json.loads(capsys.readouterr().out)
        assert rep_mig["para"] == "forge3d/spec@7"
        assert yaml.safe_load(out_mig.read_text(encoding="utf-8"))["schema"] == "forge3d/spec@7"
    assert migrate.ALVO == "forge3d/spec@7"

    # 4) validate examples/lote_16_mocap.yaml
    lote16 = EXEMPLOS_DIR / "lote_16_mocap.yaml"
    assert lote16.is_file()
    rc_val = main(["validate", str(lote16), "--json"])
    assert rc_val == 0
    rep_val = json.loads(capsys.readouterr().out)
    assert rep_val["ok"] is True
