"""Independent RED-phase tests for Forge3D P2 polish (v0.9.16)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
import yaml

from forge3d import config, doctor, pipeline, publish, qc, spec
from forge3d.errors import EXIT_OK, EXIT_PARCIAL, erro_provider_run
from forge3d.providers import mesh
from tests.test_spec_v6_g11 import _cubo_fechado_glb

RAIZ = Path(__file__).resolve().parents[1]
_REAL_HOME = Path.home()
_POST_IMPORT_RIG_GD = RAIZ / "addons" / "forge3d" / "post_import_rig.gd"
_GODOT_PROJ = RAIZ / "tools" / "godot_project"
_LOTE_12 = RAIZ / "examples" / "lote_12_creatures_mounts.yaml"
_MANIFEST_V7_SCHEMA = RAIZ / "schemas" / "manifest.v7.schema.json"


@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    (tmp_path / "home").mkdir(exist_ok=True)
    config.adicionar(tmp_path)


class _StubMeshProvider(mesh.MeshProvider):
    nome = "blocky"
    versao = "0.1.0-test"
    determinism = "D1"
    usa_gpu = False
    licenca = {"modelo": "MIT", "uso_comercial": True, "notice": "test"}

    def __init__(self, fail_ids: set[str] | None = None) -> None:
        super().__init__()
        self._fail_ids = fail_ids or set()

    def preflight(self):
        return True, "ok"

    def preflight_item(self, _item):
        return True, "ok"

    def custo(self, _item, _perfil):
        return {"segundos_estimados": 0.1, "vram_mb": 0}

    def gerar(self, item, _perfil, staging):
        if item["id"] in self._fail_ids:
            raise erro_provider_run("simulated provider failure", id=item["id"])
        return SimpleNamespace(dir=staging, meta={})


def _instalar_stubs_pipeline(monkeypatch: pytest.MonkeyPatch, *, fail_ids: set[str] | None = None) -> None:
    monkeypatch.setattr(doctor, "exigir", lambda _c: None)
    prov = _StubMeshProvider(fail_ids=fail_ids)
    monkeypatch.setattr("forge3d.providers.obter", lambda _r: prov)

    def _fake_post(job, **_kw):
        out = Path(job["saida_dir"])
        out.mkdir(parents=True, exist_ok=True)
        (out / job["nome_arquivo"]).write_bytes(_cubo_fechado_glb(1.0))
        return {
            "ok": True,
            "arquivos": [
                {
                    "caminho": job["nome_arquivo"],
                    "papel": "mesh",
                    "nivel": 0,
                    "triangulos": 12,
                }
            ],
            "medidas": {
                "nao_manifold": 0,
                "degeneradas": 0,
                "partes_colisao": 0,
            },
        }

    monkeypatch.setattr("forge3d.post.executar", _fake_post)


def _escrever_spec_props(tmp_path: Path, destino: Path, ids: tuple[str, ...]) -> Path:
    doc = {
        "schema": "forge3d/spec@6",
        "projeto": "p2_clean_dest",
        "perfil": "godot4-aa",
        "destino_exportacao": str(destino),
        "politica": {"falha": "continuar"},
        "lote": [
            {
                "id": iid,
                "tipo": "prop_estatico",
                "rota": "blocky",
                "altura_metros": 1.0,
                "pivot": "base",
                "colisao": "none",
                "material": "opaque",
                "limite_triangulos": 5000,
                "prompt": "test cube",
                "seed": 1,
            }
            for iid in ids
        ],
    }
    spec_path = tmp_path / "lote_p2.yaml"
    spec_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec_path


def _semear_orfaos(destino: Path) -> dict[str, Path]:
    destino.mkdir(parents=True, exist_ok=True)
    legado_man = destino / "prop.legado.01.manifest.json"
    legado_glb = destino / "prop.legado.01.glb"
    orfao_png = destino / "orfao_antigo.png"
    readme = destino / "README.txt"
    legado_man.write_text(
        json.dumps({"asset_id": "prop.legado.01", "files": [{"caminho": "prop.legado.01.glb"}]}),
        encoding="utf-8",
    )
    legado_glb.write_bytes(b"glbfake")
    orfao_png.write_bytes(b"pngorfao")
    readme.write_text("user note", encoding="utf-8")
    return {
        "legado_man": legado_man,
        "legado_glb": legado_glb,
        "orfao_png": orfao_png,
        "readme": readme,
    }


# ------------------------------------------------------------------ 1. --clean-dest on partial failure


def test_clean_dest_partial_failure_preserves_orphans_and_records_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destino = tmp_path / "saida_parcial"
    orfaos = _semear_orfaos(destino)
    _instalar_stubs_pipeline(monkeypatch, fail_ids={"prop.fail.02"})
    spec_path = _escrever_spec_props(tmp_path, destino, ("prop.ok.01", "prop.fail.02"))

    rel, codigo = pipeline.executar(
        spec_path, plano_apenas=False, publicar_arquivos=True, clean_dest=True
    )
    assert codigo == EXIT_PARCIAL
    assert (destino / "prop.ok.01.glb").is_file()
    assert (destino / "prop.ok.01.manifest.json").is_file()
    for p in orfaos.values():
        assert p.is_file(), f"Orphan file removed on partial failure: {p}"
    assert "expurgados" not in rel
    assert rel.get("clean_dest_ignorado_motivo") == "exit_parcial"


def test_clean_dest_exit_ok_purges_orphans_without_ignore_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destino = tmp_path / "saida_ok"
    orfaos = _semear_orfaos(destino)
    _instalar_stubs_pipeline(monkeypatch, fail_ids=set())
    spec_path = _escrever_spec_props(tmp_path, destino, ("prop.ok.01",))

    rel, codigo = pipeline.executar(
        spec_path, plano_apenas=False, publicar_arquivos=True, clean_dest=True
    )
    assert codigo == EXIT_OK
    assert "clean_dest_ignorado_motivo" not in rel
    assert not orfaos["legado_man"].exists()
    assert not orfaos["legado_glb"].exists()
    assert not orfaos["orfao_png"].exists()
    assert orfaos["readme"].is_file()
    assert "prop.legado.01.manifest.json" in rel.get("expurgados", [])
    assert "prop.legado.01.glb" in rel.get("expurgados", [])
    assert "orfao_antigo.png" in rel.get("expurgados", [])


# ------------------------------------------------------------------ 2. Promoted PBR/bake metrics in manifest


def test_qc_and_manifest_promote_bake_pbr_telemetry_valid_v7_and_verify(tmp_path: Path) -> None:
    from PIL import Image

    from forge3d import profiles
    from forge3d.canonical import sha256_bytes

    staging = tmp_path / "staging"
    destino = tmp_path / "destino"
    staging.mkdir(parents=True)
    glb_path = staging / "prop.bake.01.glb"
    glb_bytes = _cubo_fechado_glb(1.0)
    glb_path.write_bytes(glb_bytes)

    arqs = [
        {
            "caminho": "prop.bake.01.glb",
            "papel": "mesh",
            "nivel": 0,
            "triangulos": 12,
            "bytes": len(glb_bytes),
            "sha256": sha256_bytes(glb_bytes),
        }
    ]
    for suf, papel, cor in (
        ("baseColor", "textura", (80, 90, 100)),
        ("normal", "normal", (128, 128, 255)),
        ("orm", "orm", (255, 165, 0)),
    ):
        tp = staging / f"prop.bake.01_{suf}.png"
        Image.new("RGB", (64, 64), cor).save(tp, format="PNG")
        tb = tp.read_bytes()
        arqs.append({"caminho": tp.name, "papel": papel, "bytes": len(tb), "sha256": sha256_bytes(tb)})

    perfil = profiles.carregar("godot4-aa")
    item = {
        "id": "prop.bake.01",
        "tipo": "prop_estatico",
        "rota": "blocky",
        "altura_metros": 1.0,
        "pivot": "base",
        "colisao": "none",
        "material": "opaque",
        "limite_triangulos": 5000,
        "tags": ["p2"],
    }
    spec_doc = {
        "schema": "forge3d/spec@6",
        "projeto": "p2_bake_metrics",
        "perfil": "godot4-aa",
        "destino_exportacao": str(destino),
        "lote": [item],
        "_arquivo": "lote.yaml",
    }
    bake_tel = {
        "textura_px": 1024,
        "pbr_nativo_preservado": True,
        "emissive_aplicado": True,
        "dispositivo_cycles": "OPTIX",
        "rosto_pele_metalico": {
            "aplicado": True,
            "rosto_descoberto": True,
            "pixels_travados": 477,
            "pixels_cabelo_travados": 312,
        },
        "vista_front_nativo": {"vista_front_aplicada": True},
        "vista_back_nativo": {"vista_back_aplicada": True},
        "ray_miss_heal": {"aplicado": True, "pixels_curados": 48},
    }
    licenca = {"modelo": "MIT", "uso_comercial": True, "notice": "p2"}
    resultado = {
        "ok": True,
        "determinism": "D1",
        "licenca": licenca,
        "arquivos": arqs,
        "medidas": {
            "nao_manifold": 0,
            "degeneradas": 0,
            "partes_colisao": 0,
            "gerada": {"bake": bake_tel},
        },
    }

    rel_qc = qc.verificar(item, perfil, staging, resultado)
    assert rel_qc["aprovado"] is True, rel_qc
    g4_qc = next(g for g in rel_qc["gates"] if g["id"] == "G4")
    assert isinstance(g4_qc["medido"].get("bake_pbr"), dict), g4_qc

    manifesto = publish.montar_manifesto(
        item=item,
        spec_doc=spec_doc,
        spec_hash="sha256:" + "a" * 64,
        perfil_nome="godot4-aa",
        perfil=perfil,
        provider={"nome": "blocky", "versao": "0.1.0", "determinism": "D1"},
        resultado=resultado,
        relatorio_qc=rel_qc,
        licenca={"modelo": "MIT", "uso_comercial": True, "notice": "p2"},
        run_id="run-p2-bake",
    )

    g4_man = next(g for g in manifesto["qc"]["gates"] if g["id"] == "G4")
    bp = g4_man["medido"].get("bake_pbr")
    assert isinstance(bp, dict) and bp, g4_man
    assert len(json.dumps(bp)) < 2048
    assert bp.get("pbr_nativo_preservado") is True
    assert bp.get("emissive_aplicado") is True
    assert bp.get("dispositivo_cycles") == "OPTIX"
    bp_dump = json.dumps(bp)
    assert "477" in bp_dump and "312" in bp_dump, bp
    assert "vista_front" in bp_dump and "vista_back" in bp_dump and "ray_miss_heal" in bp_dump, bp

    schema_v8 = json.loads((RAIZ / "schemas" / "manifest.v8.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=manifesto, schema=schema_v8)

    publish.publicar(staging, destino, manifesto, "run-p2-bake")
    rel_verify = publish.verificar(destino)
    assert rel_verify["ok"] is True, rel_verify

    # Control: without gerada.bake telemetry, G4.medido does not inject bogus bake_pbr
    res_plain = {
        **resultado,
        "medidas": {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0},
    }
    rel_plain = qc.verificar(item, perfil, staging, res_plain)
    g4_plain = next(g for g in rel_plain["gates"] if g["id"] == "G4")
    assert "bake_pbr" not in g4_plain["medido"], g4_plain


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
