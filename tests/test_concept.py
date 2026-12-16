"""Testes do estagio concept, ControlNet pose, negativo, CLIP e proveniencia (sem GPU)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from forge3d import publish
from forge3d.providers import LICENCAS
from forge3d.providers.concept import (
    ConceptProvider,
)
from forge3d.providers.mesh import MeshProvider

RAIZ = Path(__file__).resolve().parents[1]


def test_sd15_e_openpose_estao_na_allowlist_comercial():
    assert "sd15" in LICENCAS
    assert LICENCAS["sd15"]["uso_comercial"] is True
    assert "OpenRAIL" in LICENCAS["sd15"]["notice"]
    assert "sd15_openpose" in LICENCAS
    assert LICENCAS["sd15_openpose"]["uso_comercial"] is True
    assert "CreativeML OpenRAIL-M" in LICENCAS["sd15_openpose"]["notice"]


def test_concept_preflight_sem_venv_da_razao_acionavel(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_VENV_CONCEPT", str(tmp_path / "sem-venv"))
    monkeypatch.setenv("FORGE3D_PROVIDER_CONCEITO", "sd15")
    pronto, razao = ConceptProvider().preflight()
    assert pronto is False
    assert "venv" in razao.lower(), razao


def test_mesh_com_origem_nao_checa_concept(monkeypatch):
    monkeypatch.setattr(MeshProvider, "preflight", lambda self: (True, "mesh ok"))

    def nao_deveria(self):
        raise AssertionError("concept nao deveria ser checado quando ha origem")

    monkeypatch.setattr(ConceptProvider, "preflight", nao_deveria)
    pronto, razao = MeshProvider().preflight_item({"origem": "concept.png"})
    assert pronto is True
    assert razao == "mesh ok"


def test_mesh_sem_origem_checa_concept(monkeypatch):
    monkeypatch.setattr(MeshProvider, "preflight", lambda self: (True, "mesh ok"))
    monkeypatch.setattr(
        ConceptProvider, "preflight", lambda self: (False, "P3.5: venv ausente")
    )
    pronto, razao = MeshProvider().preflight_item({"prompt": "corpo", "seed": 1})
    assert pronto is False
    assert "P3.5" in razao


def test_mesh_gerar_origem_pula_concept_e_sem_origem_chama_concept(monkeypatch, tmp_path):
    # P0-7 (D82): fluxo concept<->mesh sem GPU — sem origem chama concept; com origem nao chama.
    from forge3d.providers import mesh as mesh_mod

    chamadas_concept: list[str] = []

    monkeypatch.setattr(
        mesh_mod.MeshProvider, "preflight_item", lambda self, item: (True, "mesh ok")
    )

    def _fake_concept_retry(self, item, destino, env):
        chamadas_concept.append(str(item.get("id")))
        png = destino / "concept.png"
        Image.new("RGB", (64, 64), (10, 20, 30)).save(png)
        return png, {
            "seed": item.get("seed"),
            "prompt_final": "x",
            "modelo": "gemini/gemini-nano-banana-2.1",
            "versao": "0.2.4",
            "licenca": {"modelo": "Gemini", "uso_comercial": True, "notice": "x"},
        }

    monkeypatch.setattr(mesh_mod.MeshProvider, "_gerar_concept_com_retry", _fake_concept_retry)
    monkeypatch.setattr(
        mesh_mod.MeshProvider,
        "_executar_pose_guard",
        lambda self, item, imagem, destino, env: (imagem, {}),
    )

    def _fake_run(comando, capture_output=True, text=True, timeout=None, env=None, **_kwargs):
        saida_dir = Path(comando[comando.index("--saida-dir") + 1])
        resultado_path = Path(comando[comando.index("--resultado") + 1])
        (saida_dir / "modelo.glb").write_bytes(b"glb-placeholder")
        resultado_path.write_text(
            json.dumps({"ok": True, "faces": 100, "mc_resolution": 256}), encoding="utf-8"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(mesh_mod.subprocess, "run", _fake_run)

    perfil = {"perfil": "godot4", "validacao": {}}
    prov = mesh_mod.MeshProvider()

    # sem origem -> chama concept
    item_sem = {
        "id": "mob.sem.origem",
        "tipo": "criatura",
        "prompt": "dragon",
        "seed": 5,
        "altura_metros": 2.0,
        "pivot": "base",
        "limite_triangulos": 5000,
        "material": "opaque",
        "colisao": "none",
    }
    prov.gerar(item_sem, perfil, tmp_path / "sem_origem")
    assert chamadas_concept == ["mob.sem.origem"]

    # com origem -> nao chama concept
    origem_png = tmp_path / "entrada.png"
    Image.new("RGB", (64, 64), (1, 2, 3)).save(origem_png)
    item_com = {
        "id": "mob.com.origem",
        "tipo": "criatura",
        "origem": str(origem_png),
        "altura_metros": 2.0,
        "pivot": "base",
        "limite_triangulos": 5000,
        "material": "opaque",
        "colisao": "none",
    }
    chamadas_concept.clear()
    prov.gerar(item_com, perfil, tmp_path / "com_origem")
    assert chamadas_concept == []


def test_manifesto_grava_providers_texture_e_licenca_combinada():
    resultado = {
        "arquivos": [
            {
                "caminho": "a.glb",
                "papel": "mesh",
                "nivel": 0,
                "triangulos": 1,
                "sha256": "sha256:" + "0" * 64,
                "bytes": 10,
            }
        ],
        "concept": {
            "modelo": "stable-diffusion-v1-5/stable-diffusion-v1-5",
            "versao": "0.1.0",
            "revisao": "451f4fe16113bff5a5d2269ed5ad43b0592e9a14",
            "seed": 7,
            "licenca": {
                "modelo": "Stable Diffusion 1.5",
                "uso_comercial": True,
                "notice": "Stable Diffusion 1.5 sob CreativeML OpenRAIL-M.",
            },
        },
    }
    relatorio = {
        "aprovado": True,
        "gates": [{"id": "G1", "status": "ok"}],
        "medidas": {
            "triangulos": 1,
            "vertices": 1,
            "bbox_m": [0.1, 0.1, 0.1],
            "materiais": 1,
            "ossos": 0,
            "partes_colisao": 0,
        },
    }
    manifesto = publish.montar_manifesto(
        item={"id": "a.b", "rota": "mesh", "seed": 7},
        spec_doc={"projeto": "demo", "perfil": "godot4", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "0" * 64,
        perfil_nome="godot4",
        provider={"nome": "mesh", "versao": "x", "determinism": "D2"},
        resultado=resultado,
        relatorio_qc=relatorio,
        licenca={"modelo": "TripoSR", "uso_comercial": True, "notice": "TripoSR (MIT)."},
        run_id="run-teste",
    )
    textura = manifesto["providers"]["texture"]
    assert textura["name"] == "concept/stable-diffusion-v1-5"
    assert textura["version"].startswith("0.1.0+451f4fe")
    assert textura["seed"] == 7
    assert "Concept:" in manifesto["licenca"]["notice"]
    assert "OpenRAIL" in manifesto["licenca"]["notice"]


def test_manifesto_sem_concept_nao_cria_provider_texture():
    resultado = {
        "arquivos": [
            {
                "caminho": "a.glb",
                "papel": "mesh",
                "nivel": 0,
                "triangulos": 1,
                "sha256": "sha256:" + "0" * 64,
                "bytes": 10,
            }
        ]
    }
    relatorio = {
        "aprovado": True,
        "gates": [{"id": "G1", "status": "ok"}],
        "medidas": {
            "triangulos": 1,
            "vertices": 1,
            "bbox_m": [0.1, 0.1, 0.1],
            "materiais": 1,
            "ossos": 0,
            "partes_colisao": 0,
        },
    }
    manifesto = publish.montar_manifesto(
        item={"id": "a.b", "rota": "mesh", "seed": 7},
        spec_doc={"projeto": "demo", "perfil": "godot4", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "0" * 64,
        perfil_nome="godot4",
        provider={"nome": "mesh", "versao": "x", "determinism": "D2"},
        resultado=resultado,
        relatorio_qc=relatorio,
        licenca={"modelo": "TripoSR", "uso_comercial": True, "notice": "TripoSR (MIT)."},
        run_id="run-teste",
    )
    assert "texture" not in manifesto["providers"]
    assert "Concept:" not in manifesto["licenca"]["notice"]


def test_manifesto_inclui_sidecar_concept_e_schema_aceita_papel_concept():
    # D-06: o sidecar concept.json entra em files com papel "concept" e o schema@6 o aceita.
    schema_v6 = json.loads(
        (RAIZ / "schemas" / "manifest.v6.schema.json").read_text(encoding="utf-8")
    )
    papel_enum = schema_v6["properties"]["files"]["items"]["properties"]["papel"]["enum"]
    assert "concept" in papel_enum

    resultado = {
        "arquivos": [
            {
                "caminho": "a.glb",
                "papel": "mesh",
                "nivel": 0,
                "triangulos": 1,
                "sha256": "sha256:" + "0" * 64,
                "bytes": 10,
            },
            {
                "caminho": "a_concept.json",
                "papel": "concept",
                "sha256": "sha256:" + "1" * 64,
                "bytes": 200,
            },
        ],
        "concept": {
            "modelo": "gemini/gemini-nano-banana-2.1",
            "versao": "0.2.4",
            "revisao": "abcdef123456",
            "seed": 7,
            "prompt_final": "armored paladin, game asset concept art",
            "negativo": "blurry, text",
            "licenca": {"modelo": "Gemini", "uso_comercial": True, "notice": "Gemini."},
        },
    }
    relatorio = {
        "aprovado": True,
        "gates": [{"id": "G1", "status": "ok"}],
        "medidas": {
            "triangulos": 1,
            "vertices": 1,
            "bbox_m": [0.1, 0.1, 0.1],
            "materiais": 1,
            "ossos": 0,
            "partes_colisao": 0,
        },
    }
    manifesto = publish.montar_manifesto(
        item={"id": "a.b", "rota": "mesh", "seed": 7},
        spec_doc={"projeto": "demo", "perfil": "godot4", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "0" * 64,
        perfil_nome="godot4",
        provider={"nome": "mesh", "versao": "x", "determinism": "D2"},
        resultado=resultado,
        relatorio_qc=relatorio,
        licenca={"modelo": "TripoSR", "uso_comercial": True, "notice": "TripoSR (MIT)."},
        run_id="run-teste",
    )
    papeis = {f["papel"] for f in manifesto["files"]}
    assert "concept" in papeis
    conceito_file = next(f for f in manifesto["files"] if f["papel"] == "concept")
    assert conceito_file["caminho"] == "a_concept.json"
