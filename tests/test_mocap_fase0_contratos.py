"""Testes independentes de contrato para Fase 0 MoCap (schemas, BVH, motion_clip, rbx_anim, G10/G14/G16 e CLI)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import jsonschema
import pytest
import yaml
from tests._mocap_bvh import (
    _escrever_bvh_mixamo,
)

from forge3d import (
    config,
    migrate,
    profiles,
    publish,
    rbx_anim,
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
