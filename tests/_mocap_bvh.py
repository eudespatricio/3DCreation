"""Mocap bvh. """

from __future__ import annotations

import math
from pathlib import Path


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
