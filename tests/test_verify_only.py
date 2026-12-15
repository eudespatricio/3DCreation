"""`verify --only` (I8/I10) e as chaves de topo do `doctor --json` (I7/I9).

O `--only` recorta o veredito: `manifesto` nao abre o glb nem confere hash; `escala`/`pivo`
reexecutam o G2 e devolvem a medida; token desconhecido e erro de spec (exit 2).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge3d import doctor, publish
from forge3d.cli.main import main
from forge3d.errors import ForgeError

RAIZ = Path(__file__).resolve().parents[1]
EXEMPLO = json.loads((RAIZ / "examples/manifest.exemplo.v3.json").read_text(encoding="utf-8"))


def _destino(tmp_path: Path, mutar=None) -> Path:
    """Destino com um manifesto valido; sem arquivos, para provar o que o `--only` NAO faz."""
    man = json.loads(json.dumps(EXEMPLO))
    if mutar is not None:
        mutar(man)
    destino = tmp_path / "destino"
    destino.mkdir()
    (destino / f"{man['asset_id']}.manifest.json").write_text(
        json.dumps(man, ensure_ascii=False), encoding="utf-8"
    )
    return destino


def test_only_manifesto_em_manifesto_completo(tmp_path):
    relatorio = publish.verificar(_destino(tmp_path), only="manifesto")
    assert relatorio["ok"] is True, relatorio["erros"]
    assert relatorio["faltando"] == []
    assert relatorio["total"] == 1


def test_only_manifesto_nao_le_glb_nem_confere_hash(tmp_path):
    """O destino nao tem nenhum dos arquivos listados no manifesto: `manifesto` ainda passa."""
    relatorio = publish.verificar(_destino(tmp_path), only="manifesto")
    assert relatorio["ok"] is True, relatorio["erros"]
    assert all(item["qc_reexecutado"] is None for item in relatorio["itens"])


def test_only_manifesto_aponta_proveniencia_vazia(tmp_path):
    def sem_notice(man: dict) -> None:
        man["licenca"]["notice"] = ""

    relatorio = publish.verificar(_destino(tmp_path, sem_notice), only="manifesto")
    assert relatorio["ok"] is False
    assert {"manifesto": "weapon.sword.fire.01.manifest.json", "campo": "licenca.notice"} in relatorio[
        "faltando"
    ]


def test_aspecto_desconhecido_e_erro_de_spec():
    with pytest.raises(ForgeError) as exc:
        publish._pedidos_verificar("escala,xpto")
    assert exc.value.codigo == "FORGE-E-SPEC"


def test_aspectos_validos_sao_normalizados():
    assert publish._pedidos_verificar(" Escala , PIVO ") == {"escala", "pivo"}
    assert publish._pedidos_verificar(None) is None


def test_cli_verify_only_manifesto_json(tmp_path, capsys):
    destino = _destino(tmp_path)
    assert main(["verify", str(destino), "--only=manifesto", "--json"]) == 0
    relatorio = json.loads(capsys.readouterr().out)
    assert relatorio["faltando"] == []
    assert "escala" not in relatorio


def test_cli_verify_only_desconhecido_sai_2(tmp_path, capsys):
    destino = _destino(tmp_path)
    assert main(["verify", str(destino), "--only=xpto"]) == 2
    assert "FORGE-E-SPEC" in capsys.readouterr().err


def test_doctor_expoe_blender_e_modelos_aptos():
    """I7/I9 leem essas duas chaves no topo do JSON."""
    resultado = doctor.checar()
    assert "blender" in resultado
    assert resultado["blender"] is None or resultado["blender"].startswith("5.2")
    assert resultado["modelos_aptos"], "allowlist comercial vazia"
    assert any("TripoSR" in modelo for modelo in resultado["modelos_aptos"])
    assert all("hunyuan" not in modelo.lower() for modelo in resultado["modelos_aptos"])


def test_doctor_valida_schemas_v1_a_v6():
    resultado = doctor.checar()
    checks = {c["nome"]: c for c in resultado["checks"]}
    assert checks["schemas"]["ok"] is True
    assert checks["schemas"]["detalhe"] == "spec@1..@7, manifest@1..@8 e motion_clip@1 validos"


def test_sem_blender_o_doctor_responde_em_vez_de_derrubar(monkeypatch):
    """D17: ambiente faltando vira razao legivel. `erro_ambiente` e funcao, nao excecao — o
    `except erro_ambiente` dava TypeError e o doctor morria justamente no caso sem Blender."""
    from forge3d import post
    from forge3d.errors import erro_ambiente

    def sem_blender():
        raise erro_ambiente("blender nao encontrado")

    monkeypatch.setattr(post, "binario", sem_blender)
    ok, detalhe = post.preflight()
    assert ok is False
    assert "blender" in detalhe
    assert doctor.checar()["blender"] is None


def test_doctor_exigir_valida_checks_extras_e_recusa_desconhecido(monkeypatch):
    doctor.exigir(("python", "schemas", "perfis"))

    with pytest.raises(ForgeError) as exc_unk:
        doctor.exigir(("check_inexistente",))
    assert exc_unk.value.codigo == "FORGE-E-AMBIENTE"

    orig_checar = doctor.checar
    monkeypatch.setattr(
        doctor,
        "checar",
        lambda: {
            **orig_checar(),
            "checks": [
                {"nome": "python", "ok": True, "detalhe": "3.12", "critico": True},
                {"nome": "schemas", "ok": False, "detalhe": "schema quebrado", "critico": True},
            ],
        },
    )
    with pytest.raises(ForgeError) as exc_fail:
        doctor.exigir(("python", "schemas"))
    assert exc_fail.value.codigo == "FORGE-E-AMBIENTE"
    assert any("schemas" in p for p in exc_fail.value.detalhes.get("problemas", []))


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


def _montar_dest_partes_v6(dest: Path) -> tuple[Path, dict]:
    import struct
    from forge3d import profiles, qc
    from forge3d.canonical import sha256_arquivo
    from tests.test_red_r2_roblox import _R15_15, _box_glb
    from tests.test_seguranca_e_qc import _editar_gltf_glb

    perfil = profiles.carregar("roblox-r15")
    escala = float(perfil["unidades"]["escala_saida"])
    dest.mkdir(parents=True, exist_ok=True)

    def _add_r15_skin(g: dict, b: bytearray) -> None:
        ossos = ("HumanoidRootPart", *_R15_15)
        n_v = g["accessors"][0]["count"]
        while len(b) % 4:
            b.append(0)
        off_j = len(b)
        b.extend(b"".join(struct.pack("<4H", 1 + (vi % len(_R15_15)), 0, 0, 0) for vi in range(n_v)))
        off_w = len(b)
        b.extend(struct.pack("<4f", 1.0, 0.0, 0.0, 0.0) * n_v)
        bv_j, bv_w = len(g["bufferViews"]), len(g["bufferViews"]) + 1
        g["bufferViews"].append({"buffer": 0, "byteOffset": off_j, "byteLength": n_v * 8})
        g["bufferViews"].append({"buffer": 0, "byteOffset": off_w, "byteLength": n_v * 16})
        acc_j, acc_w = len(g["accessors"]), len(g["accessors"]) + 1
        g["accessors"].append({"bufferView": bv_j, "componentType": 5123, "count": n_v, "type": "VEC4"})
        g["accessors"].append({"bufferView": bv_w, "componentType": 5126, "count": n_v, "type": "VEC4"})
        g["meshes"][0]["primitives"][0]["attributes"].update({"JOINTS_0": acc_j, "WEIGHTS_0": acc_w})
        base_node = len(g["nodes"])
        for n in ossos:
            g["nodes"].append({"name": n})
        g["nodes"][0]["skin"] = 0
        g["skins"] = [{"joints": list(range(base_node, base_node + len(ossos)))}]
        g["buffers"][0]["byteLength"] = len(b)

    main_glb, part_glb, comb_glb = dest / "char.glb", dest / "Head.glb", dest / "partes_combinadas.glb"
    main_glb.write_bytes(_editar_gltf_glb(_box_glb(center=(0.0, 0.5 * escala, 0.0), half=(0.25 * escala, 0.5 * escala, 0.25 * escala)), _add_r15_skin))
    part_box = _box_glb(center=(0.0, 0.1 * escala, 0.0), half=(0.1 * escala, 0.1 * escala, 0.1 * escala))
    part_glb.write_bytes(part_box)
    comb_glb.write_bytes(_editar_gltf_glb(part_box, lambda g, _b: g["nodes"][0].update({"name": "Head"})))
    item = {"id": "char.01", "tipo": "criatura", "rota": "mesh", "seed": 42, "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 500, "colisao": "none", "lod": [100], "tags": ["teste"], "partes": [{"nome": "Head", "junta": "Neck", "ancora": [0.0, 0.0, 0.0], "bbox": [0.2 * escala, 0.2 * escala, 0.2 * escala], "triangulos": 12, "arquivo": "Head.glb"}], "rig": {"modo": "motor6d", "esqueleto": "r15@1", "partes_combinadas": "partes_combinadas.glb"}}
    res = {
        "determinism": "D2", "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "MIT"},
        "medidas": {**qc.topologia(*qc.ler_glb_bin(main_glb)), "partes_colisao": 0},
        "partes": item["partes"], "ancoras": {"Neck": [0.0, 0.0, 0.0]},
        "partes_combinadas": "partes_combinadas.glb",
        "arquivos": [
            {"caminho": "char.glb", "papel": "mesh", "sha256": sha256_arquivo(main_glb), "bytes": main_glb.stat().st_size, "nivel": 0, "triangulos": 12},
            {"caminho": "Head.glb", "papel": "parte", "sha256": sha256_arquivo(part_glb), "bytes": part_glb.stat().st_size},
            {"caminho": "partes_combinadas.glb", "papel": "partes_combinadas", "sha256": sha256_arquivo(comb_glb), "bytes": comb_glb.stat().st_size},
        ],
    }
    rel_qc = qc.verificar(item, perfil, dest, res, escala_saida=escala)
    assert rel_qc["aprovado"] is True, rel_qc
    man = publish.montar_manifesto(item=item, spec_doc={"projeto": "demo", "perfil": "roblox-r15"}, spec_hash="sha256:" + "a" * 64, perfil_nome="roblox-r15", perfil=perfil, provider={"nome": "mesh", "versao": "1.0", "determinism": "D2"}, resultado=res, relatorio_qc=rel_qc, licenca=res["licenca"], run_id="r-seg")
    (dest / "char.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")
    return part_glb, man


def test_verify_valida_partes_glb_e_rejeita_vazia_ou_referencia_ausente(tmp_path: Path) -> None:
    from forge3d.canonical import sha256_arquivo
    from tests.test_red_r2_roblox import _box_glb
    from tests.test_seguranca_e_qc import _editar_gltf_glb

    dest = tmp_path / "seg_ok"
    part_glb, man = _montar_dest_partes_v6(dest)
    rel_ok = publish.verificar(dest)
    assert rel_ok["ok"] is True, rel_ok["erros"]

    part_glb.unlink()
    assert publish.verificar(dest, only="manifesto")["ok"] is True

    sem_mesh = _editar_gltf_glb(_box_glb(), lambda g, _b: g.update({"meshes": [], "nodes": [{"name": "empty"}]}))
    part_glb.write_bytes(sem_mesh)
    man["files"][1].update({"sha256": sha256_arquivo(part_glb), "bytes": len(sem_mesh)})
    (dest / "char.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")
    assert publish.verificar(dest)["ok"] is False

    man["files"] = [f for f in man["files"] if f["papel"] != "parte"]
    (dest / "char.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")
    assert publish.verificar(dest)["ok"] is False


def test_verify_parte_accessor_invalido_reprova_sem_crash(tmp_path: Path) -> None:
    from forge3d.canonical import sha256_arquivo
    from tests.test_red_r2_roblox import _box_glb
    from tests.test_seguranca_e_qc import _editar_gltf_glb

    for nome_caso, mut in (
        ("bv_99", lambda g, _b: g["accessors"][0].update({"bufferView": 99})),
        ("acc_none", lambda g, _b: g.update({"accessors": [None]})),
    ):
        dest = tmp_path / nome_caso
        part_glb, man = _montar_dest_partes_v6(dest)
        assert man["schema"] == "forge3d/manifest@8"
        part_glb.write_bytes(_editar_gltf_glb(_box_glb(), mut))
        man["files"][1].update({"sha256": sha256_arquivo(part_glb), "bytes": part_glb.stat().st_size})
        (dest / "char.01.manifest.json").write_text(json.dumps(man), encoding="utf-8")
        rel = publish.verificar(dest)
        assert rel["ok"] is False
        assert not any(e.get("erro") == "schema" for e in rel["erros"]), rel["erros"]
        assert any("Head.glb" in str(e) and "ilegivel" in str(e) for e in rel["erros"]), rel["erros"]


def test_verify_aceita_anexo_skinned_com_subconjunto_ossos_e_rejeita_humanoide_incompleto(
    tmp_path: Path,
) -> None:
    """Anexo skinned (ex.: capa) com subconjunto podado de ossos passa G6; humanoide com os mesmos 5 ossos falha."""
    import struct
    from PIL import Image
    from forge3d import profiles, qc
    from forge3d.canonical import sha256_arquivo
    from tests.test_seguranca_e_qc import _editar_gltf_glb
    from tests.test_spec_v6_g11 import _cubo_fechado_glb

    ossos_capa = ("Root", "Hips", "Spine", "Chest", "Cape")

    def _add_capa_skin(g: dict, b: bytearray) -> None:
        n_v = g["accessors"][0]["count"]
        while len(b) % 4:
            b.append(0)
        off_j = len(b)
        b.extend(b"".join(struct.pack("<4H", vi % len(ossos_capa), 0, 0, 0) for vi in range(n_v)))
        off_w = len(b)
        b.extend(struct.pack("<4f", 1.0, 0.0, 0.0, 0.0) * n_v)
        bv_j, bv_w = len(g["bufferViews"]), len(g["bufferViews"]) + 1
        g["bufferViews"].append({"buffer": 0, "byteOffset": off_j, "byteLength": n_v * 8})
        g["bufferViews"].append({"buffer": 0, "byteOffset": off_w, "byteLength": n_v * 16})
        acc_j, acc_w = len(g["accessors"]), len(g["accessors"]) + 1
        g["accessors"].append({"bufferView": bv_j, "componentType": 5123, "count": n_v, "type": "VEC4"})
        g["accessors"].append({"bufferView": bv_w, "componentType": 5126, "count": n_v, "type": "VEC4"})
        g["meshes"][0]["primitives"][0]["attributes"].update({"JOINTS_0": acc_j, "WEIGHTS_0": acc_w})
        base_node = len(g["nodes"])
        for n in ossos_capa:
            g["nodes"].append({"name": n})
        g["nodes"][0]["skin"] = 0
        g["skins"] = [{"joints": list(range(base_node, base_node + len(ossos_capa)))}]
        g["buffers"][0]["byteLength"] = len(b)

    dest = tmp_path / "anexo_skinned"
    dest.mkdir()
    glb_path = dest / "capa.glb"
    glb_path.write_bytes(_editar_gltf_glb(_cubo_fechado_glb(1.0), _add_capa_skin))
    arqs = [
        {
            "caminho": "capa.glb",
            "papel": "mesh",
            "nivel": 0,
            "triangulos": 12,
            "sha256": sha256_arquivo(glb_path),
            "bytes": glb_path.stat().st_size,
        }
    ]
    for suf, papel, cor in (
        ("baseColor", "textura", (80, 90, 100)),
        ("normal", "normal", (128, 128, 255)),
        ("orm", "orm", (255, 165, 0)),
    ):
        tp = dest / f"capa_{suf}.png"
        Image.new("RGB", (64, 64), cor).save(tp, format="PNG")
        arqs.append({"caminho": tp.name, "papel": papel, "sha256": sha256_arquivo(tp), "bytes": tp.stat().st_size})

    perfil = profiles.carregar("godot4-aa")
    anexo_cfg = {"parte": "capa", "osso": "Chest", "attachment_roblox": "BodyBackAttachment", "skinned": True}
    item = {
        "id": "prop.capa.01",
        "tipo": "prop_estatico",
        "rota": "blocky",
        "altura_metros": 1.0,
        "pivot": "base",
        "limite_triangulos": 1000,
        "auto_rig": False,
        "colisao": "none",
        "material": "opaque",
        "tags": ["teste"],
        "anexo": anexo_cfg,
    }
    res = {
        "determinism": "D1",
        "licenca": {"modelo": "MIT", "uso_comercial": True, "notice": "MIT"},
        "medidas": {
            "nao_manifold": 0,
            "degeneradas": 0,
            "partes_colisao": 0,
            "ossos": 5,
            "esqueleto": "godot-humanoid-aa@1",
        },
        "arquivos": arqs,
        "orientacao_export": {"frente_gltf": "-Z", "cima_gltf": "+Y", "direita_gltf": "+X", "det_matriz": 1},
    }
    rel_qc = qc.verificar(item, perfil, dest, res, escala_saida=1.0)
    assert rel_qc["aprovado"] is True, rel_qc["gates"]
    man = publish.montar_manifesto(
        item={**item, "parte": "capa", "skinned": True, "seed": 1},
        spec_doc={"projeto": "demo", "perfil": "godot4-aa", "_arquivo": "lote.yaml"},
        spec_hash="sha256:" + "a" * 64,
        perfil_nome="godot4-aa",
        perfil=perfil,
        provider={"nome": "blocky", "versao": "0.1.0", "determinism": "D1"},
        resultado=res,
        relatorio_qc=rel_qc,
        licenca=res["licenca"],
        run_id="r-capa",
    )
    assert man["tipo"] == "prop_estatico"
    assert man["rig"] == {"esqueleto": "godot-humanoid-aa@1", "ossos": 5}
    man_path = dest / "prop.capa.01.manifest.json"
    man_path.write_text(json.dumps(man), encoding="utf-8")

    rel_ok = publish.verificar(dest)
    assert rel_ok["ok"] is True, rel_ok["erros"]
    assert rel_ok["itens"][0]["qc_reexecutado"] is True

    # Mutacao negativa: mesmo GLB de 5 ossos declarado como personagem_humanoide (corpo) deve falhar G6
    man_bad = json.loads(json.dumps(man))
    man_bad["tipo"] = "personagem_humanoide"
    man_bad["anexo"] = {"parte": "corpo", "osso": "Root", "attachment_roblox": "HumanoidRootPart", "skinned": True}
    man_path.write_text(json.dumps(man_bad), encoding="utf-8")
    rel_bad = publish.verificar(dest)
    assert rel_bad["ok"] is False
    g6_bad = next(e["gates"] for e in rel_bad["erros"] if "gates" in e)
    g6_entry = next(g for g in g6_bad if g["id"] == "G6")
    assert g6_entry["status"] == "falhou"
    assert len(g6_entry["medido"]["faltando_no_mapa"]) > 0
