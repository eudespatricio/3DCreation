"""Independent RED-phase tests for Forge3D P2 polish (v0.9.16)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
import yaml

from forge3d import config, doctor, pipeline, publish, qc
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
    # Um item mantido entra no G11 e precisa ter manifesto e malha reais.
    _instalar_stubs_pipeline(monkeypatch)
    legado = _escrever_spec_props(tmp_path, destino, ("prop.legado.01",))
    assert pipeline.executar(legado)[1] == EXIT_OK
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
