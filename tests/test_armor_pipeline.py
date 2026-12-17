"""Armor pipeline. """

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.test_armor_rig_e_materiais import (
    _tem_mpfb2_clothes,
)


@pytest.mark.blender
@pytest.mark.mpfb
def test_e2e_forge3d_run_modular_armor_e_extrude_2d(tmp_path):
    """E2E real `forge3d plan` + `forge3d run`: peitoral, botas, elmo, escudo e espada extrude_2d (G1-G9)."""
    if not _tem_mpfb2_clothes():
        pytest.fail("Pacote MPFB2 clothes nao instalado no ambiente")

    import sys

    from PIL import Image, ImageDraw

    f_home = tmp_path / "f_home"
    f_cfg = tmp_path / "f_cfg"
    saida = f_home / "saida" / "e2e_armadura"
    f_home.mkdir(parents=True)
    f_cfg.mkdir(parents=True)
    saida.mkdir(parents=True)

    # Espada desenhada de ponta-cabeca (ponta no topo Y=490 da imagem PIL -> bottom Z=0 no Blender antes do fix!)
    espada_png = tmp_path / "espada_inv.png"
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    # Cabo e pomo em cima (y pequeno = topo da imagem = z alto antes da correcao)
    draw.ellipse([(116, 10), (140, 28)], fill=(215, 175, 55, 255))
    draw.rectangle([(120, 26), (136, 60)], fill=(115, 65, 30, 255))
    draw.rectangle([(84, 58), (172, 72)], fill=(215, 175, 55, 255))
    # Lamina apontando para baixo (y=246)
    draw.polygon([(114, 72), (142, 72), (139, 200), (128, 246), (117, 200)], fill=(205, 215, 230, 255))
    im.save(espada_png)

    from forge3d.canonical import sha256_arquivo

    spec_doc = {
        "schema": "forge3d/spec@3",
        "projeto": "e2e_armor_test",
        "perfil": "godot4",
        "destino_exportacao": str(saida),
        "requisicao": {
            "id": "req-e2e-01",
            "isolamento": "estrito",
            "base_externa": {
                "origem": str(espada_png),
                "sha256": sha256_arquivo(espada_png),
                "tipo": "prop_equipavel",
            },
        },
        "lote": [
            {
                "id": "e2e.peitoral.01",
                "tipo": "prop_equipavel",
                "rota": "mesh",
                "parte": "peitoral",
                "altura_metros": 1.65,
                "esqueleto": "godot-humanoid@1",
                "prompt": "peitoral de armadura esmeralda e ouro",
                "paleta": ["#198f57", "#d9ad3d"],
                "colisao": "none",
                "seed": 201,
            },
            {
                "id": "e2e.botas.01",
                "tipo": "prop_equipavel",
                "rota": "mesh",
                "parte": "botas",
                "altura_metros": 0.35,
                "esqueleto": "godot-humanoid@1",
                "prompt": "botas de ferro escuro",
                "colisao": "none",
                "seed": 202,
            },
            {
                "id": "e2e.elmo.01",
                "tipo": "prop_equipavel",
                "rota": "mesh",
                "parte": "elmo",
                "altura_metros": 0.32,
                "pivot": "base",
                "prompt": "elmo de cavaleiro prateado",
                "colisao": "none",
                "seed": 203,
            },
            {
                "id": "e2e.escudo.01",
                "tipo": "prop_equipavel",
                "rota": "mesh",
                "parte": "escudo",
                "altura_metros": 0.78,
                "pivot": "centro",
                "prompt": "escudo real de ouro e rubi",
                "colisao": "none",
                "seed": 204,
            },
            {
                "id": "e2e.espada.01",
                "tipo": "prop_equipavel",
                "rota": "mesh",
                "parte": "arma",
                "extrudir_2d": True,
                "origem": str(espada_png),
                "altura_metros": 1.05,
                "pivot": "empunhadura",
                "prompt": "espada longa de aco",
                "colisao": "convex",
                "seed": 205,
            },
        ],
    }
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(spec_doc, indent=2), encoding="utf-8")

    env = dict(os.environ)
    env["FORGE3D_HOME"] = str(f_home)
    env["FORGE3D_CONFIG"] = str(f_cfg)
    env["FORGE3D_DEVICE"] = "cpu"

    cli_bin = str(Path(sys.executable).parent / "forge3d")

    # 1. `forge3d plan`: zero VRAM para todas as pecas
    p_plan = subprocess.run(
        [cli_bin, "plan", "--json", "--no-cache", str(spec_file)],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert p_plan.returncode == 0, p_plan.stderr + p_plan.stdout
    plano = json.loads(p_plan.stdout)
    for it in plano.get("itens", []):
        assert it["custo"]["vram_mb"] == 0, f"VRAM nao zerada para {it['id']}: {it['custo']}"

    # 2. `forge3d run`: G1-G9 verdes, licenca G8 correta e escala exata
    p_run = subprocess.run(
        [cli_bin, "run", "--json", "--no-cache", str(spec_file)],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    assert p_run.returncode == 0, p_run.stderr + p_run.stdout
    rel_run = json.loads(p_run.stdout)
    assert rel_run.get("resumo", {}).get("publicados") == 5, rel_run

    licencas_esperadas = {
        "e2e.peitoral.01": "MPFB2 / MakeHuman Base Mesh",
        "e2e.botas.01": "MPFB2 / MakeHuman Base Mesh",
        "e2e.elmo.01": "MPFB2 / MakeHuman Base Mesh",
        "e2e.escudo.01": "MPFB2 / MakeHuman Base Mesh",
        "e2e.espada.01": "procedural (sem modelo de terceiro)",
    }
    for item_id, mod_esp in licencas_esperadas.items():
        man = json.loads((saida / f"{item_id}.manifest.json").read_text(encoding="utf-8"))
        assert man["qc"]["aprovado"] is True, f"QC falhou para {item_id}: {man['qc']}"
        assert man["licenca"]["modelo"] == mod_esp, f"Licenca incorreta para {item_id}: {man['licenca']}"
        for g_res in man["qc"]["gates"]:
            assert g_res["status"] == "ok", f"{item_id} falhou {g_res['id']}: {g_res}"

    import struct

    def _ler_positions_glb(glb_bytes: bytes) -> list[tuple[float, float, float]]:
        jlen = struct.unpack_from("<I", glb_bytes, 12)[0]
        g_json = json.loads(glb_bytes[20 : 20 + jlen])
        bin_off = 20 + jlen + 8
        acc = g_json["accessors"][g_json["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
        bv = g_json["bufferViews"][acc["bufferView"]]
        return [
            struct.unpack_from(
                "<fff", glb_bytes, bin_off + bv.get("byteOffset", 0) + acc.get("byteOffset", 0) + i * 12
            )
            for i in range(acc["count"])
        ]

    # Confirma altura exata de botas no POSITION do GLB (sem distorcao de Icosphere)
    pts_botas = _ler_positions_glb((saida / "e2e.botas.01.glb").read_bytes())
    alt_botas = max(p[1] for p in pts_botas) - min(p[1] for p in pts_botas)
    assert abs(alt_botas - 0.35) < 0.002, f"altura botas glTF={alt_botas}"

    # Confirma baseColor standalone da espada e ponta orientada para cima (+Y no glTF)
    assert (saida / "e2e.espada.01_baseColor.png").is_file()
    pts_espada = _ler_positions_glb((saida / "e2e.espada.01.glb").read_bytes())
    y_min = min(p[1] for p in pts_espada)
    y_max = max(p[1] for p in pts_espada)
    topo_xs = [abs(p[0]) for p in pts_espada if p[1] > y_min + 0.90 * (y_max - y_min)]
    guarda_xs = [
        abs(p[0])
        for p in pts_espada
        if (y_min + 0.12 * (y_max - y_min)) <= p[1] <= (y_min + 0.38 * (y_max - y_min))
    ]
    # Guarda na metade inferior e ponta fina no topo (+Y)
    assert max(topo_xs) < max(guarda_xs) * 0.5, f"espada invertida: topo={max(topo_xs)}, guarda={max(guarda_xs)}"
