"""V0916 montaria. """

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from forge3d import spec
from tests.test_v0916_p2 import (
    _GODOT_PROJ,
    _LOTE_12,
    _POST_IMPORT_RIG_GD,
    _REAL_HOME,
)
from tests.test_v0916_p2 import (
    _isolar_ambiente as _isolar_ambiente,
)

# ------------------------------------------------------------------ 3. ride_fly example & Godot mount


def test_lote_12_creatures_mounts_includes_ride_fly_and_validates() -> None:
    raw = yaml.safe_load(_LOTE_12.read_text(encoding="utf-8"))
    hero = next(it for it in raw["lote"] if it["id"] == "hero.arcane.warden.01")
    clipes = hero.get("clipes") or []
    assert "ride_idle" in clipes and "ride_fly" in clipes, clipes

    doc = spec.carregar_arquivo(_LOTE_12)
    spec_doc, _perfil, _avisos = spec.preparar(doc)
    hero_prep = next(it for it in spec_doc["lote"] if it["id"] == "hero.arcane.warden.01")
    assert "ride_fly" in hero_prep["clipes"]


def _encontrar_godot() -> str | None:
    env_g = os.environ.get("FORGE3D_GODOT")
    if env_g and Path(env_g).is_file():
        return env_g
    if achado := shutil.which("godot"):
        return achado
    for base in (Path.home(), _REAL_HOME):
        cand = base / ".gemini" / "antigravity" / "bin" / "godot"
        if cand.is_file():
            return str(cand)
    return None


def _rodar_godot(tmp_path: Path, script_nome: str, codigo: str) -> subprocess.CompletedProcess[str]:
    godot = _encontrar_godot()
    if not godot:
        pytest.skip("Godot 4 headless nao disponivel neste host")
    script = tmp_path / script_nome
    script.write_text(codigo, encoding="utf-8")
    env = dict(os.environ)
    for sub in ("data", "config", "cache"):
        d = tmp_path / "_godot_xdg" / sub
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{sub.upper()}_HOME"] = str(d)
    return subprocess.run(
        [godot, "--headless", "--path", str(_GODOT_PROJ), "--script", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_godot_montar_cavaleiro_ride_fly_with_fallback_and_backcompat(tmp_path: Path) -> None:
    proc = _rodar_godot(
        tmp_path,
        "check_ride_fly.gd",
        f"""extends SceneTree
const Rig := preload({str(_POST_IMPORT_RIG_GD)!r})

func _fail(msg: String, n: Node = null) -> void:
\tprinterr("RIDE_FLY_FAIL: " + msg)
\tif n != null:
\t\tn.free()
\tquit(1)

func _mk_rider(clips: Array) -> Dictionary:
\tvar rider := Node3D.new()
\tvar ap := AnimationPlayer.new()
\tvar lib := AnimationLibrary.new()
\tfor cname in clips:
\t\tvar a := Animation.new()
\t\ta.length = 1.0
\t\ta.loop_mode = Animation.LOOP_NONE
\t\tlib.add_animation(str(cname), a)
\tap.add_animation_library("", lib)
\trider.add_child(ap)
\treturn {{"rider": rider, "ap": ap}}

func _mk_mount() -> Node3D:
\tvar mount := Node3D.new()
\tvar sk := Skeleton3D.new()
\tsk.add_bone("MountSeat")
\tmount.add_child(sk)
\treturn mount

func _initialize() -> void:
\t# Case A: 3-arg "ride_fly" when ride_fly exists -> plays ride_fly with LOOP_LINEAR
\tvar m1 := _mk_mount()
\tvar d1 := _mk_rider(["ride_idle", "ride_fly"])
\tvar r1 := d1["rider"] as Node3D
\tvar ap1 := d1["ap"] as AnimationPlayer
\troot.add_child(m1)
\tRig.montar_cavaleiro_em_montaria(r1, m1, "ride_fly")
\tif ap1.current_animation != "ride_fly" or ap1.autoplay != "ride_fly":
\t\t_fail("nao tocou ride_fly: cur=%s auto=%s" % [ap1.current_animation, ap1.autoplay], m1)
\t\treturn
\tif ap1.get_animation("ride_fly").loop_mode != Animation.LOOP_LINEAR:
\t\t_fail("ride_fly sem LOOP_LINEAR", m1)
\t\treturn
\tm1.queue_free()

\t# Case B: 3-arg "ride_fly" when ride_fly absent -> falls back to ride_idle
\tvar m2 := _mk_mount()
\tvar d2 := _mk_rider(["ride_idle"])
\tvar r2 := d2["rider"] as Node3D
\tvar ap2 := d2["ap"] as AnimationPlayer
\troot.add_child(m2)
\tRig.montar_cavaleiro_em_montaria(r2, m2, "ride_fly")
\tif ap2.current_animation != "ride_idle" or ap2.autoplay != "ride_idle":
\t\t_fail("nao caiu em fallback ride_idle: cur=%s auto=%s" % [ap2.current_animation, ap2.autoplay], m2)
\t\treturn
\tif ap2.get_animation("ride_idle").loop_mode != Animation.LOOP_LINEAR:
\t\t_fail("fallback ride_idle sem LOOP_LINEAR", m2)
\t\treturn
\tm2.queue_free()

\t# Case C: 2-arg call keeps playing ride_idle
\tvar m3 := _mk_mount()
\tvar d3 := _mk_rider(["ride_idle", "ride_fly"])
\tvar r3 := d3["rider"] as Node3D
\tvar ap3 := d3["ap"] as AnimationPlayer
\troot.add_child(m3)
\tRig.montar_cavaleiro_em_montaria(r3, m3)
\tif ap3.current_animation != "ride_idle" or ap3.autoplay != "ride_idle":
\t\t_fail("2-arg nao manteve ride_idle: cur=%s auto=%s" % [ap3.current_animation, ap3.autoplay], m3)
\t\treturn
\tm3.queue_free()

\tprint("RIDE_FLY_OK")
\tquit(0)
""",
    )
    assert proc.returncode == 0 and "RIDE_FLY_OK" in proc.stdout, proc.stdout + proc.stderr


# ------------------------------------------------------------------ 4. Sword grip/hilt offset & Socket_HandR basis


def test_godot_socket_hand_r_array_basis_and_grip_offset(tmp_path: Path) -> None:
    proc = _rodar_godot(
        tmp_path,
        "check_sword_grip_basis.gd",
        f"""extends SceneTree
const Rig := preload({str(_POST_IMPORT_RIG_GD)!r})

func _fail(msg: String, n: Node = null) -> void:
\tprinterr("GRIP_BASIS_FAIL: " + msg)
\tif n != null:
\t\tn.free()
\tquit(1)

func _mk_hero_body() -> Dictionary:
\tvar body := Node3D.new()
\tvar skel := Skeleton3D.new()
\tskel.name = "GeneralSkeleton"
\tskel.add_bone("Hips")
\tskel.set_bone_rest(0, Transform3D(Basis.IDENTITY, Vector3(0.0, 0.9, 0.0)))
\tvar idx_r := skel.add_bone("Hand.R")
\tskel.set_bone_parent(idx_r, 0)
\tvar b_rest := Basis(Vector3(0.0, 0.0, 1.0), deg_to_rad(-155.0)).orthonormalized()
\tskel.set_bone_rest(idx_r, Transform3D(b_rest, Vector3(0.35, 0.10, 0.0)))
\tbody.add_child(skel)
\treturn {{"body": body, "skel": skel, "idx_r": idx_r}}

func _initialize() -> void:
\t# 1. Array manifest.sockets with Hand.R quat = bone_rest_basis.inverse() -> +Y points forward (-Z)
\tvar h1 := _mk_hero_body()
\tvar body1 := h1["body"] as Node3D
\tvar skel1 := h1["skel"] as Skeleton3D
\tvar idx1 := int(h1["idx_r"])
\tvar bone_rest_basis := skel1.get_bone_global_rest(idx1).basis.orthonormalized()
\tvar q_inv := bone_rest_basis.inverse().get_rotation_quaternion()
\tvar man1 := {{
\t\t"sockets": [
\t\t\t{{
\t\t\t\t"nome": "Hand.R",
\t\t\t\t"osso": "Hand.R",
\t\t\t\t"posicao_local": [0.0, 0.0, 0.0],
\t\t\t\t"rotacao_quat_wxyz": [q_inv.w, q_inv.x, q_inv.y, q_inv.z],
\t\t\t\t"frente_local": [0.0, 0.0, -1.0],
\t\t\t}}
\t\t]
\t}}
\tRig._configurar_sockets(body1, man1)
\tvar sock_r := body1.find_child("Socket_HandR", true, false) as Marker3D
\tif sock_r == null:
\t\t_fail("Socket_HandR ausente", body1)
\t\treturn
\tvar skel_basis := bone_rest_basis * sock_r.basis
\tvar sock_y := (skel_basis * Vector3(0.0, 1.0, 0.0)).normalized()
\tvar sock_x := (skel_basis * Vector3(1.0, 0.0, 0.0)).normalized()
\tif sock_y.dot(Vector3(0.0, 0.0, -1.0)) <= 0.9:
\t\t_fail("Socket_HandR +Y nao aponta para frente (-Z): " + str(sock_y), body1)
\t\treturn
\tif absf(sock_x.y) <= 0.9:
\t\t_fail("Socket_HandR +X nao esta vertical: " + str(sock_x), body1)
\t\treturn

\t# 2. montar_character_body with Grip socket [0, 0.12, 0] -> n3d.position == -Vector3(0, 0.12, 0)
\tvar sword_grip := MeshInstance3D.new()
\tsword_grip.name = "EspadaGrip"
\tsword_grip.set_meta("forge3d_manifest", {{
\t\t"anexo": {{"parte": "arma", "osso": "Hand.R"}},
\t\t"sockets": [{{"nome": "Grip", "osso": "EspadaGrip", "posicao_local": [0.0, 0.12, 0.0], "rotacao_quat_wxyz": [1.0, 0.0, 0.0, 0.0], "frente_local": [0.0, 0.0, -1.0]}}],
\t}})
\tvar cb1 := Rig.montar_character_body(body1, {{"Hand.R": sword_grip}})
\troot.add_child(cb1)
\tawait process_frame
\tif not sword_grip.position.is_equal_approx(Vector3(0.0, -0.12, 0.0)):
\t\t_fail("Grip offset nao aplicado em n3d.position: " + str(sword_grip.position), cb1)
\t\treturn
\tvar blade_fwd := (sword_grip.global_transform.basis * Vector3(0.0, 1.0, 0.0)).normalized()
\tif blade_fwd.dot(Vector3(0.0, 0.0, -1.0)) <= 0.9:
\t\t_fail("Espada nao aponta para -Z: " + str(blade_fwd), cb1)
\t\treturn
\tcb1.queue_free()

\t# 3. montar_character_body with anexo.offset_pos [0.0, -0.05, 0.0] -> n3d.position == (0, -0.05, 0)
\tvar h2 := _mk_hero_body()
\tvar body2 := h2["body"] as Node3D
\tRig._configurar_sockets(body2, man1)
\tvar sword_off := MeshInstance3D.new()
\tsword_off.name = "EspadaOffset"
\tsword_off.set_meta("forge3d_manifest", {{
\t\t"anexo": {{"parte": "arma", "osso": "Hand.R", "offset_pos": [0.0, -0.05, 0.0]}},
\t}})
\tvar cb2 := Rig.montar_character_body(body2, {{"Hand.R": sword_off}})
\troot.add_child(cb2)
\tawait process_frame
\tif not sword_off.position.is_equal_approx(Vector3(0.0, -0.05, 0.0)):
\t\t_fail("anexo.offset_pos nao aplicado em n3d.position: " + str(sword_off.position), cb2)
\t\treturn
\tcb2.queue_free()

\tprint("GRIP_BASIS_OK")
\tquit(0)
""",
    )
    assert proc.returncode == 0 and "GRIP_BASIS_OK" in proc.stdout, proc.stdout + proc.stderr
