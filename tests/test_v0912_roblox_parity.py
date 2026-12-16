"""Independent behavioral parity suite for v0.9.12 Roblox pipeline."""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import jsonschema
import pytest

from forge3d import (
    animacao,
    config,
    post,
    profiles,
    qc_roblox_anim,
    rbx,
    rbx_anim,
    rbx_xml,
)

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"
_LOTE_R15 = RAIZ / "examples" / "lote_09_r15.yaml"
_ANC_WIDE = {
    "Head": [0.0, 1.84, 0.0], "UpperTorso": [0.0, 1.35, 0.0], "LowerTorso": [0.0, 0.98, 0.0],
    "LeftUpperArm": [-0.24, 1.45, 0.0], "LeftLowerArm": [-0.54, 1.45, 0.0], "LeftHand": [-0.82, 1.45, 0.0],
    "RightUpperArm": [0.24, 1.45, 0.0], "RightLowerArm": [0.54, 1.45, 0.0], "RightHand": [0.82, 1.45, 0.0],
    "LeftUpperLeg": [-0.2265, 0.92, 0.0], "RightUpperLeg": [0.2265, 0.92, 0.0],
    "LeftFoot": [-0.2265, 0.04, 0.0], "RightFoot": [0.2265, 0.04, 0.0],
}
_ANC_NARROW = {
    "Head": [0.0, 1.80, 0.0], "UpperTorso": [0.0, 1.32, 0.0], "LowerTorso": [0.0, 0.94, 0.0],
    "LeftUpperLeg": [-0.11, 0.90, 0.0], "RightUpperLeg": [0.11, 0.90, 0.0],
    "LeftFoot": [-0.11, 0.04, 0.0], "RightFoot": [0.11, 0.04, 0.0],
}


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    ok, _ = post.preflight()
    if not ok:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return post.binario()


def _pose_mats(seq: ET.Element, bone: str) -> list[tuple[float, ...]]:
    return [
        qc_roblox_anim._rot_pose_mat3(pose)
        for kf in seq.findall("Item[@class='Keyframe']")
        for pose in kf.iter("Item")
        if pose.get("class") == "Pose" and pose.findtext("Properties/string[@name='Name']") == bone
    ]


def _z_col(m: tuple[float, ...]) -> float:
    return math.degrees(math.atan2(m[3], m[0]))


def _z_row(m: tuple[float, ...]) -> float:
    return math.degrees(math.atan2(-m[1], m[0]))


def _y_col(m: tuple[float, ...]) -> float:
    return math.degrees(math.atan2(-m[6], m[0]))


def _cf_pos_rot(cf: ET.Element | None) -> tuple[tuple[float, float, float], list[float]]:
    assert cf is not None
    pos = (float(cf.findtext("X") or 0), float(cf.findtext("Y") or 0), float(cf.findtext("Z") or 0))
    rot = [float(cf.findtext(f"R{i}{j}") or (1.0 if i == j else 0.0)) for i in range(3) for j in range(3)]
    return pos, rot


def _r15_partes_e_ancoras(
    *, invert_arm: str | None = None, zero_x: bool = False
) -> tuple[list[dict[str, Any]], dict[str, list[float]]]:
    base = {
        "LowerTorso": [0.0, 3.5, 0.0], "UpperTorso": [0.0, 4.3, 0.0], "Head": [0.0, 5.8, 0.0],
        "LeftUpperArm": [-0.9, 5.2, 0.0], "LeftLowerArm": [-1.2, 4.3, 0.0], "LeftHand": [-1.2, 3.5, 0.0],
        "RightUpperArm": [0.9, 5.2, 0.0], "RightLowerArm": [1.2, 4.3, 0.0], "RightHand": [1.2, 3.5, 0.0],
        "LeftUpperLeg": [-0.5, 3.3, 0.0], "LeftLowerLeg": [-0.5, 1.8, 0.0], "LeftFoot": [-0.5, 0.4, 0.0],
        "RightUpperLeg": [0.5, 3.3, 0.0], "RightLowerLeg": [0.5, 1.8, 0.0], "RightFoot": [0.5, 0.4, 0.0],
    }
    if zero_x:
        for coords in base.values():
            coords[0] = 0.0
    elif invert_arm == "left":
        base["LeftUpperArm"][0] = 0.9
    elif invert_arm == "right":
        base["RightUpperArm"][0] = -0.9
    partes = [
        {"nome": n, "junta": rbx_xml.JOINT_R15[n], "ancora": list(v), "centro_bbox": list(v), "arquivo": f"{n}.glb"}
        for n, v in base.items()
    ]
    return partes, {k: list(v) for k, v in base.items()}


# ------------------------------------------------------------------ 1) rbx_anim Motor6D & bone signs


def test_rbx_anim_motor6d_inverted_z_and_attack_signs() -> None:
    expected = {
        "LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm",
        "LeftHand", "RightHand", "LeftUpperLeg", "RightUpperLeg", "LeftLowerLeg", "RightLowerLeg",
    }
    assert rbx_anim._PARTES_Z_INVERTIDO_MOTOR6D == expected
    excluded = {"LowerTorso", "UpperTorso", "Head", "HumanoidRootPart", "LeftFoot", "RightFoot"}
    assert not (excluded & rbx_anim._PARTES_Z_INVERTIDO_MOTOR6D)

    synth = {
        "nome": "synth", "duracao_s": 1.0, "loop": False,
        "chaves": [{"segundos": 0.5, "poses": [
            {"osso": "LowerTorso", "eixo": "Z", "graus": 15.0},
            {"osso": "UpperTorso", "eixo": "Z", "graus": -12.0},
            {"osso": "LeftUpperArm", "eixo": "Z", "graus": 20.0},
            {"osso": "RightUpperArm", "eixo": "Z", "graus": -25.0},
        ]}],
    }
    seq_m = ET.fromstring("\n".join(rbx_anim._sequencia_xml(synth, 1, modo_rig="motor6d")[0]))
    seq_b = ET.fromstring("\n".join(rbx_anim._sequencia_xml(synth, 1, modo_rig="bone")[0]))
    for part, ang_m, ang_b in (
        ("LowerTorso", 15.0, 15.0), ("UpperTorso", -12.0, -12.0),
        ("LeftUpperArm", -20.0, 20.0), ("RightUpperArm", 25.0, -25.0),
    ):
        assert _z_col(_pose_mats(seq_m, part)[0]) == pytest.approx(ang_m, abs=1e-3)
        assert _z_col(_pose_mats(seq_b, part)[0]) == pytest.approx(ang_b, abs=1e-3)

    perfil = profiles.carregar("roblox-r15")
    clip_map = {c["nome"]: c for c in animacao.clipes(perfil, "r15@1", ["jump", "attack"])}
    jm = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["jump"], 1, modo_rig="motor6d")[0]))
    jb = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["jump"], 1, modo_rig="bone")[0]))
    mid = len(_pose_mats(jm, "LowerTorso")) // 2
    assert _z_col(_pose_mats(jm, "LowerTorso")[1]) == pytest.approx(_z_col(_pose_mats(jb, "LowerTorso")[1]), abs=1e-3)
    assert _z_col(_pose_mats(jm, "LeftUpperArm")[mid]) == pytest.approx(-_z_col(_pose_mats(jb, "LeftUpperArm")[mid]), abs=1e-2)
    assert _z_col(_pose_mats(jm, "RightUpperArm")[mid]) == pytest.approx(-_z_col(_pose_mats(jb, "RightUpperArm")[mid]), abs=1e-2)

    am = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["attack"], 1, modo_rig="motor6d")[0]))
    ab = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["attack"], 1, modo_rig="bone")[0]))
    zs_m, zs_b = [_z_col(m) for m in _pose_mats(am, "RightUpperArm")], [_z_col(m) for m in _pose_mats(ab, "RightUpperArm")]
    idx_w, idx_s = round(0.25 * (len(zs_m) - 1)), round(0.50 * (len(zs_m) - 1))
    assert zs_m[idx_w] > 10.0 and zs_m[idx_s] < -10.0 and zs_b[idx_w] < -10.0 and zs_b[idx_s] > 10.0


def test_walk_run_foot_counter_roll_none_and_wide_ancoras() -> None:
    perfil = profiles.carregar("roblox-r15")
    clip_map = {c["nome"]: c for c in animacao.clipes(perfil, "r15@1", ["walk", "run"])}

    for nome in ("walk", "run"):
        seq_m = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map[nome], 1, ancoras=None, modo_rig="motor6d")[0]))
        seq_b = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map[nome], 1, ancoras=None, modo_rig="bone")[0]))
        for leg, foot in (("LeftUpperLeg", "LeftFoot"), ("RightUpperLeg", "RightFoot")):
            leg_m, foot_m = [_z_row(m) for m in _pose_mats(seq_m, leg)], [_z_col(m) for m in _pose_mats(seq_m, foot)]
            assert all(abs(lz + fz) < 1e-2 for lz, fz in zip(leg_m, foot_m)) and abs(sum(foot_m) / len(foot_m)) > 4.0
            leg_b = [_z_row(m) for m in _pose_mats(seq_b, leg)]
            foot_y, foot_z = [_y_col(m) for m in _pose_mats(seq_b, foot)], [_z_col(m) for m in _pose_mats(seq_b, foot)]
            assert all(abs(lz + fy) < 1e-2 for lz, fy in zip(leg_b, foot_y)) and all(abs(fz) < 1e-3 for fz in foot_z)
            assert abs(sum(foot_y) / len(foot_y)) > 4.0

    wm_none = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["walk"], 1, ancoras=None, modo_rig="motor6d")[0]))
    wm_wide = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["walk"], 1, ancoras=_ANC_WIDE, modo_rig="motor6d")[0]))
    wb_wide = ET.fromstring("\n".join(rbx_anim._sequencia_xml(clip_map["walk"], 1, ancoras=_ANC_WIDE, modo_rig="bone")[0]))
    for leg, foot in (("LeftUpperLeg", "LeftFoot"), ("RightUpperLeg", "RightFoot")):
        base_abs = sum(abs(_z_col(m)) for m in _pose_mats(wm_none, foot))
        w_m_leg, w_m_foot = [_z_row(m) for m in _pose_mats(wm_wide, leg)], [_z_col(m) for m in _pose_mats(wm_wide, foot)]
        assert sum(abs(v) for v in w_m_foot) > base_abs + 20.0
        assert all(abs(lz + fz) < 1e-2 for lz, fz in zip(w_m_leg, w_m_foot))
        w_b_leg = [_z_row(m) for m in _pose_mats(wb_wide, leg)]
        w_b_y, w_b_z = [_y_col(m) for m in _pose_mats(wb_wide, foot)], [_z_col(m) for m in _pose_mats(wb_wide, foot)]
        assert all(abs(lz + fy) < 1e-2 for lz, fy in zip(w_b_leg, w_b_y)) and all(abs(fz) < 1e-3 for fz in w_b_z)


# ------------------------------------------------------------------ 2) Blender R15 vs Godot sockets


_BLENDER_SOCKET_SCRIPT = """\
import json, sys, bpy
sys.path.insert(0, sys.argv[-2])
import autorig_anim_sockets as aas

def build_armature(name, defs):
    arm = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    created = {}
    for bname, parent, head, tail in defs:
        eb = arm.edit_bones.new(bname)
        eb.head, eb.tail = head, tail
        if parent: eb.parent = created[parent]
        created[bname] = eb
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj

r15_defs = [("HumanoidRootPart", None, (0, 0, 0.80), (0, 0, 0.90)), ("LowerTorso", "HumanoidRootPart", (0, 0, 0.85), (0, 0, 1.02)),
            ("UpperTorso", "LowerTorso", (0, 0, 1.02), (0, 0, 1.44)), ("Head", "UpperTorso", (0, 0, 1.44), (0, 0, 1.78))]
godot_defs = [("Root", None, (0, 0, 0.0), (0, 0, 0.1)), ("Hips", "Root", (0, 0, 0.85), (0, 0, 1.02)),
              ("Spine", "Hips", (0, 0, 1.02), (0, 0, 1.22)), ("Chest", "Spine", (0, 0, 1.22), (0, 0, 1.44)),
              ("Neck", "Chest", (0, 0, 1.44), (0, 0, 1.54)), ("Head", "Neck", (0, 0, 1.54), (0, 0, 1.78))]
for pfx, sfx, sg in (("Left", ".L", -1), ("Right", ".R", 1)):
    r15_defs += [(f"{pfx}UpperArm", "UpperTorso", (sg*0.18, 0, 1.40), (sg*0.31, 0, 1.11)),
                 (f"{pfx}LowerArm", f"{pfx}UpperArm", (sg*0.31, 0, 1.11), (sg*0.31, 0, 0.82)),
                 (f"{pfx}Hand", f"{pfx}LowerArm", (sg*0.31, 0, 0.82), (sg*0.31, 0, 0.67)),
                 (f"{pfx}UpperLeg", "LowerTorso", (sg*0.12, 0, 0.81), (sg*0.12, 0, 0.43)),
                 (f"{pfx}LowerLeg", f"{pfx}UpperLeg", (sg*0.12, 0, 0.43), (sg*0.12, 0, 0.12)),
                 (f"{pfx}Foot", f"{pfx}LowerLeg", (sg*0.12, 0, 0.12), (sg*0.12, -0.18, 0.04))]
    godot_defs += [(f"Shoulder{sfx}", "Chest", (sg*0.05, 0, 1.40), (sg*0.18, 0, 1.40)),
                   (f"UpperArm{sfx}", f"Shoulder{sfx}", (sg*0.18, 0, 1.40), (sg*0.31, 0, 1.11)),
                   (f"LowerArm{sfx}", f"UpperArm{sfx}", (sg*0.31, 0, 1.11), (sg*0.31, 0, 0.82)),
                   (f"Hand{sfx}", f"LowerArm{sfx}", (sg*0.31, 0, 0.82), (sg*0.31, 0, 0.67)),
                   (f"UpperLeg{sfx}", "Hips", (sg*0.12, 0, 0.81), (sg*0.12, 0, 0.43)),
                   (f"LowerLeg{sfx}", f"UpperLeg{sfx}", (sg*0.12, 0, 0.43), (sg*0.12, 0, 0.12)),
                   (f"Foot{sfx}", f"LowerLeg{sfx}", (sg*0.12, 0, 0.12), (sg*0.12, -0.18, 0.04))]
open(sys.argv[-1], "w", encoding="utf-8").write(json.dumps({
    "r15": aas.extrair_sockets(build_armature("R15Rig", r15_defs)),
    "godot": aas.extrair_sockets(build_armature("GodotRig", godot_defs)),
}))
"""


@pytest.mark.blender
def test_blender_r15_sockets_schema_export_and_godot_unchanged(tmp_path: Path) -> None:
    blender = _exigir_blender()
    script, out_json = tmp_path / "sockets_check.py", tmp_path / "sockets.json"
    script.write_text(_BLENDER_SOCKET_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1",
         "--python", str(script), "--", str(_BLENDER_DIR), str(out_json)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    dados = json.loads(out_json.read_text(encoding="utf-8"))
    r15_socks = dados["r15"]
    schema_v7 = json.loads((RAIZ / "schemas" / "manifest.v7.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator({"$schema": schema_v7["$schema"], **schema_v7["properties"]["sockets"]}).validate(r15_socks)

    chaves_exatas = {"nome", "osso", "posicao_local", "rotacao_quat_wxyz", "frente_local"}
    por_nome = {s["nome"]: s for s in r15_socks}
    assert {"Hand.R", "Hand.L", "Back", "Head", "Shoulder.L", "Shoulder.R"} <= set(por_nome)
    for sock in r15_socks:
        assert set(sock.keys()) == chaves_exatas and sock["rotacao_quat_wxyz"] == [1.0, 0.0, 0.0, 0.0]
    assert por_nome["Hand.R"]["posicao_local"][0] < 0.0 and por_nome["Hand.R"]["posicao_local"][1] > 0.0
    assert por_nome["Hand.R"]["posicao_local"][2] < 0.0 and por_nome["Back"]["posicao_local"][2] > 0.0

    rbxlx = tmp_path / "r15_sock.rbxlx"
    rbx.exportar_r15(_LOTE_R15, "personagem.r15.guard.01", saida=rbxlx, sockets=r15_socks)
    root = ET.parse(rbxlx).getroot()
    att = next(el for el in root.iter("Item")
               if el.get("class") == "Attachment" and el.findtext("Properties/string[@name='Name']") == "RightGripAttachment")
    pos, rot = _cf_pos_rot(att.find("Properties/CoordinateFrame[@name='CFrame']"))
    assert pos[1] < 0.0 and rot == pytest.approx([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0], abs=1e-6)

    godot_by_name = {s["nome"]: s for s in dados["godot"]}
    assert godot_by_name["Hand.R"]["rotacao_quat_wxyz"] != [1.0, 0.0, 0.0, 0.0]
    assert godot_by_name["Hand.L"]["rotacao_quat_wxyz"] != [1.0, 0.0, 0.0, 0.0]


# ------------------------------------------------------------------ 3) Studio Lua laterality


def test_studio_lua_laterality() -> None:
    rbxlx_entries = re.findall(
        r"\b(Left\w+|Right\w+)\s*=\s*\{\s*([-+]?\d+(?:\.\d+)?)\s*,",
        (RAIZ / "tools" / "r15_rbxlx_test.lua").read_text(encoding="utf-8"),
    )
    left_r = [float(x) for n, x in rbxlx_entries if n.startswith("Left")]
    right_r = [float(x) for n, x in rbxlx_entries if n.startswith("Right")]
    assert len(left_r) == 6 and len(right_r) == 6 and all(x < 0.0 for x in left_r) and all(x > 0.0 for x in right_r)

    studio_entries = re.findall(
        r'name\s*=\s*"((?:Left|Right)\w+)"[^}]*head\s*=\s*\{\s*([-+]?\d+(?:\.\d+)?)[^}]*\}\s*,\s*tail\s*=\s*\{\s*([-+]?\d+(?:\.\d+)?)',
        (RAIZ / "tools" / "r15_studio_test.lua").read_text(encoding="utf-8"),
    )
    left_s = [(float(hx), float(tx)) for n, hx, tx in studio_entries if n.startswith("Left")]
    right_s = [(float(hx), float(tx)) for n, hx, tx in studio_entries if n.startswith("Right")]
    assert len(left_s) == 6 and len(right_s) == 6
    assert all(hx < 0.0 and tx < 0.0 for hx, tx in left_s) and all(hx > 0.0 and tx > 0.0 for hx, tx in right_s)
