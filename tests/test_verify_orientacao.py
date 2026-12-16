"""Verify orientacao. """

from __future__ import annotations

import json
from pathlib import Path

from forge3d import publish
from tests.test_verify_only import (
    EXEMPLO,
)


def test_publish_r15_traduz_osso_anexo_e_rig_esqueleto(tmp_path):
    from forge3d import profiles
    from forge3d.canonical import sha256_arquivo

    glb = tmp_path / "item.glb"
    glb.write_bytes(b"glTF-dummy")
    perfil_r15 = profiles.carregar("roblox-r15")

    esperados = {
        "corpo": "HumanoidRootPart",
        "calcas": "LowerTorso",
        "peitoral": "UpperTorso",
        "capa": "UpperTorso",
        "arma": "RightHand",
        "luvas": "RightHand",
        "escudo": "LeftLowerArm",
        "botas": "RightFoot",
        "ombreiras": "UpperTorso",
        "cabelo": "Head",
    }
    for parte, osso_r15 in esperados.items():
        man = publish.montar_manifesto(
            item={"id": f"kit.{parte}.01", "rota": "mesh", "parte": parte, "seed": 1},
            spec_doc={"projeto": "demo", "perfil": "roblox-r15", "_arquivo": "lote.yaml"},
            spec_hash="sha256:" + "0" * 64,
            perfil_nome="roblox-r15",
            perfil=perfil_r15,
            provider={"nome": "mesh", "versao": "0.1.8", "determinism": "D2"},
            resultado={
                "arquivos": [
                    {
                        "caminho": "item.glb",
                        "papel": "mesh",
                        "nivel": 0,
                        "triangulos": 100,
                        "sha256": sha256_arquivo(glb),
                        "bytes": glb.stat().st_size,
                    }
                ],
                "determinism": "D2",
            },
            relatorio_qc={
                "aprovado": True,
                "gates": [{"id": "G1", "status": "ok"}],
                "medidas": {
                    "triangulos": 100,
                    "vertices": 80,
                    "bbox_m": [0.5, 0.5, 0.5],
                    "materiais": 1,
                    "ossos": 16,
                    "partes_colisao": 0,
                },
            },
            licenca={"modelo": "MIT", "uso_comercial": True, "notice": "teste"},
            run_id="run-r15",
        )
        assert man["anexo"]["osso"] == osso_r15
        if man["anexo"]["skinned"]:
            assert man["rig"] == {"esqueleto": "r15@1", "ossos": 16}

    # Override explicito do usuario nao e sobrescrito
    man_override = publish.montar_manifesto(
        item={"id": "kit.arma.custom", "rota": "mesh", "parte": "arma", "osso": "LeftHand", "seed": 1},
        spec_doc={"projeto": "demo", "perfil": "roblox-r15", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "0" * 64,
        perfil_nome="roblox-r15",
        perfil=perfil_r15,
        provider={"nome": "mesh", "versao": "0.1.8", "determinism": "D2"},
        resultado={
            "arquivos": [
                {
                    "caminho": "item.glb",
                    "papel": "mesh",
                    "nivel": 0,
                    "triangulos": 100,
                    "sha256": sha256_arquivo(glb),
                    "bytes": glb.stat().st_size,
                }
            ],
            "determinism": "D2",
        },
        relatorio_qc={
            "aprovado": True,
            "gates": [{"id": "G1", "status": "ok"}],
            "medidas": {
                "triangulos": 100,
                "vertices": 80,
                "bbox_m": [0.5, 0.5, 0.5],
                "materiais": 1,
                "ossos": 0,
                "partes_colisao": 0,
            },
        },
        licenca={"modelo": "MIT", "uso_comercial": True, "notice": "teste"},
        run_id="run-r15",
    )
    assert man_override["anexo"]["osso"] == "LeftHand"


def test_verify_preserva_budget_hero_g9(tmp_path):
    from forge3d import profiles, qc
    from forge3d.canonical import sha256_arquivo
    from tests.test_seguranca_e_qc import _glb_bytes

    destino = tmp_path / "hero_dest"
    destino.mkdir()
    # GLB valido com ~2500 KB (> 2048 KB padrao do godot4, <= 4096 KB hero)
    glb_base = _glb_bytes()
    padding = b"\x00" * (2600 * 1024)
    glb_hero = glb_base + padding
    arq = destino / "hero.glb"
    arq.write_bytes(glb_hero)

    perfil = profiles.carregar("godot4")
    item = {
        "id": "hero.espada.01",
        "altura_metros": 1.0,
        "pivot": "base",
        "limite_triangulos": 1000,
        "qualidade": "hero",
        "auto_rig": False,
        "colisao": "none",
    }
    resultado = {
        "medidas": {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0},
        "arquivos": [
            {
                "caminho": "hero.glb",
                "papel": "mesh",
                "nivel": 0,
                "triangulos": 12,
                "sha256": sha256_arquivo(arq),
                "bytes": arq.stat().st_size,
            }
        ],
        "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "hero"},
        "determinism": "D2",
    }
    rel_qc = qc.verificar(item, perfil, destino, resultado, escala_saida=1.0)
    assert rel_qc["aprovado"] is True, rel_qc["gates"]
    man = publish.montar_manifesto(
        item={**item, "rota": "mesh", "seed": 7},
        spec_doc={"projeto": "demo", "perfil": "godot4", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "0" * 64,
        perfil_nome="godot4",
        perfil=perfil,
        provider={"nome": "mesh", "versao": "0.1.8", "determinism": "D2"},
        resultado=resultado,
        relatorio_qc=rel_qc,
        licenca={"modelo": "MIT", "uso_comercial": True, "notice": "hero"},
        run_id="run-hero",
    )
    (destino / "hero.espada.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")

    rel_verify = publish.verificar(destino)
    assert rel_verify["ok"] is True, rel_verify["erros"]


def test_verify_orientacao_legado_emite_warn_e_061_falha(tmp_path):
    """Compatibilidade legada: orientacao reprova apenas em manifest@4 com pipeline_version >= 0.6.1."""
    from forge3d import profiles, qc
    from forge3d.canonical import sha256_arquivo
    from tests.test_seguranca_e_qc import _editar_gltf_glb, _glb_bytes

    glb_rot = _editar_gltf_glb(_glb_bytes(), lambda g, _b: g["nodes"][0].update({"rotation": [0.0, 1.0, 0.0, 0.0]}))
    perfil = profiles.carregar("godot4")
    item = {
        "id": "legado.ori.01",
        "tipo": "prop_estatico",
        "rota": "mesh",
        "altura_metros": 1.0,
        "pivot": "base",
        "limite_triangulos": 1000,
        "auto_rig": False,
        "colisao": "none",
        "seed": 1,
    }

    def _montar_dest(nome: str, schema: str, pipeline_version: str) -> tuple[Path, dict]:
        dest = tmp_path / nome
        dest.mkdir()
        arq = dest / "ori.glb"
        arq.write_bytes(glb_rot)
        res = {
            "medidas": {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0},
            "arquivos": [
                {
                    "caminho": "ori.glb",
                    "papel": "mesh",
                    "nivel": 0,
                    "triangulos": 12,
                    "sha256": sha256_arquivo(arq),
                    "bytes": arq.stat().st_size,
                }
            ],
            "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "ok"},
            "determinism": "D2",
        }
        qc_warn = qc.verificar(item, perfil, dest, res, escala_saida=1.0, exigir_orientacao=False)
        man = publish.montar_manifesto(
            item=item,
            spec_doc={"projeto": "demo", "perfil": "godot4", "_arquivo": "lote.yaml"},
            spec_hash="sha256:" + "0" * 64,
            perfil_nome="godot4",
            perfil=perfil,
            provider={"nome": "mesh", "versao": "0.1.8", "determinism": "D2"},
            resultado=res,
            relatorio_qc=qc_warn,
            licenca={"modelo": "MIT", "uso_comercial": True, "notice": "ok"},
            run_id=f"run-{nome}",
        )
        man["schema"] = schema
        man["pipeline_version"] = pipeline_version
        if schema in ("forge3d/manifest@1", "forge3d/manifest@2", "forge3d/manifest@3", "forge3d/manifest@4"):
            man.pop("tipo", None)
        if schema == "forge3d/manifest@3":
            # Reusa EXEMPLO v3 minimo valido e troca mesh/asset
            man3 = json.loads(json.dumps(EXEMPLO))
            man3["asset_id"] = "legado.ori.01"
            man3["pipeline_version"] = pipeline_version
            man3["colisao"] = {"tipo": "none", "partes": 0}
            man3["files"] = [
                {
                    "caminho": "ori.glb",
                    "papel": "mesh",
                    "sha256": sha256_arquivo(arq),
                    "bytes": arq.stat().st_size,
                }
            ]
            man3["geometry"]["triangulos"] = 12
            man3["geometry"]["vertices"] = 8
            man3["qc"] = {"aprovado": qc_warn["aprovado"], "gates": qc_warn["gates"]}
            man = man3
        (dest / "legado.ori.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")
        return dest, qc_warn

    dest_v3, qc_v3 = _montar_dest("v3_051", "forge3d/manifest@3", "0.5.1")
    g2_v3 = next(g for g in qc_v3["gates"] if g["id"] == "G2")
    assert g2_v3["status"] == "warn", g2_v3
    rel_v3 = publish.verificar(dest_v3)
    assert rel_v3["ok"] is True, rel_v3["erros"]

    dest_v4_060, _ = _montar_dest("v4_060", "forge3d/manifest@4", "0.6.0")
    rel_v4_060 = publish.verificar(dest_v4_060)
    assert rel_v4_060["ok"] is True, rel_v4_060["erros"]

    dest_v4_061, _ = _montar_dest("v4_061", "forge3d/manifest@4", "0.6.1")
    rel_v4_061 = publish.verificar(dest_v4_061)
    assert rel_v4_061["ok"] is False
    assert any("G2" in str(e) for e in rel_v4_061["erros"])
