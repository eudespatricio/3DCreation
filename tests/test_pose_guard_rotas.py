"""Pose guard rotas. """

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageFilter

from forge3d.providers import concept, mesh
from tests.test_pose_guard_delight import (
    BENCH_PATH,
    I23D_PATH,
    MESH_PY_PATH,
    POSE_GUARD_PATH,
    _carregar_modulo,
    _criar_glb_cubo_com_textura,
    _desenhar_silhueta_arms_down,
    _desenhar_silhueta_tpose,
)

# ------------------------------------------------------------------ mesh.py wiring


def test_mesh_py_nao_importa_deps_pesadas_no_nucleo():
    arvore = ast.parse(MESH_PY_PATH.read_text(encoding="utf-8"))
    proibidos = {"numpy", "cv2", "torch", "rembg"}
    encontrados: set[str] = set()
    for node in ast.walk(arvore):
        if isinstance(node, ast.Import):
            for alias in node.names:
                encontrados.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            encontrados.add(node.module.split(".")[0])
    assert not (encontrados & proibidos), f"imports proibidos em mesh.py: {encontrados & proibidos}"


def test_mesh_extrude_2d_emite_bruto_extrude_sem_triposr(monkeypatch, tmp_path):
    prov = mesh.MeshProvider()
    monkeypatch.setattr(prov, "preflight_item", lambda item: (True, "ok"))
    monkeypatch.setattr("forge3d.post.binario", lambda: "/usr/bin/blender")

    arma_png = tmp_path / "espada.png"
    Image.new("RGBA", (64, 64), (180, 190, 200, 255)).save(arma_png)
    destino = tmp_path / "bruto_arma"
    comandos: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        comandos.append(cmd)
        script_nome = Path(cmd[1]).name
        if script_nome == "pose_guard.py":
            out_png = Path(cmd[cmd.index("--saida-png") + 1])
            out_res = Path(cmd[cmd.index("--resultado") + 1])
            Image.new("RGBA", (32, 64), (200, 200, 210, 255)).save(out_png)
            out_res.write_text(json.dumps({"ok": True}), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if script_nome == "delight.py":
            Image.new("RGBA", (32, 64), (190, 190, 200, 255)).save(
                Path(cmd[cmd.index("--saida-albedo") + 1])
            )
            Image.new("L", (32, 64), 230).save(Path(cmd[cmd.index("--saida-metallic") + 1]))
            Image.new("L", (32, 64), 80).save(Path(cmd[cmd.index("--saida-roughness") + 1]))
            Path(cmd[cmd.index("--resultado") + 1]).write_text(
                json.dumps({"ok": True}), encoding="utf-8"
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise AssertionError(f"TripoSR nao deveria rodar em extrudir_2d: {cmd}")

    monkeypatch.setattr(mesh.subprocess, "run", fake_run)
    raw = prov.gerar(
        {
            "id": "arma.espada.01",
            "tipo": "prop_equipavel",
            "parte": "arma",
            "extrudir_2d": True,
            "origem": str(arma_png),
        },
        {"perfil": "godot4"},
        destino,
    )
    assert raw.schema == "forge3d/bruto-extrude@1"
    modelo = json.loads((destino / "modelo.json").read_text(encoding="utf-8"))
    assert modelo["schema"] == "forge3d/bruto-extrude@1"
    assert modelo["modo"] == "arma"
    assert modelo["imagem"] == "input_cutout.png"
    assert modelo["metallic_hint"] == "metallic_hint.png"
    assert modelo["roughness_hint"] == "roughness_hint.png"
    assert not any("i23d_infer.py" in str(c) for c in comandos)


def test_mesh_humanoide_hero_ativa_pose_guard_delight_e_proteger_decimate(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_MODELO_MESH", "triposr")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    (
        tmp_path
        / "hf"
        / "hub"
        / ("models--" + concept.CONTROLNET_MODELO_PADRAO.replace("/", "--"))
    ).mkdir(parents=True)

    prov = mesh.MeshProvider()
    monkeypatch.setattr(prov, "preflight_item", lambda item: (True, "ok"))
    monkeypatch.setattr("forge3d.post.binario", lambda: "/usr/bin/blender")

    origem_png = _desenhar_silhueta_arms_down(tmp_path / "hero_arms_down.png")
    destino = tmp_path / "bruto_hero"
    capturado: dict = {"i23d_img": None, "repose_chamado": False}

    def fake_run(cmd, **_kwargs):
        script_nome = Path(cmd[1]).name
        if script_nome == "pose_guard.py":
            out_res = Path(cmd[cmd.index("--resultado") + 1])
            out_res.write_text(
                json.dumps(
                    {
                        "ok": True,
                        "pose": "arms_down",
                        "razao_flanco": 0.05,
                        "largura_ombros": 0.31,
                        "precisa_repose": True,
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if script_nome == "concept_infer.py":
            capturado["repose_chamado"] = True
            assert "--init-imagem" in cmd
            assert "--controlnet" in cmd
            assert "--pose-imagem" in cmd
            saida = Path(cmd[cmd.index("--saida") + 1])
            _desenhar_silhueta_tpose(saida)
            Path(cmd[cmd.index("--resultado") + 1]).write_text(
                json.dumps({"ok": True, "modo": "controlnet_img2img"}), encoding="utf-8"
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if script_nome == "i23d_infer.py":
            capturado["i23d_img"] = cmd[cmd.index("--imagem") + 1]
            out_dir = Path(cmd[cmd.index("--saida-dir") + 1])
            (out_dir / "modelo.glb").write_bytes(b"glTF")
            Image.new("RGB", (64, 64), (160, 140, 120)).save(out_dir / "input.png")
            Path(cmd[cmd.index("--resultado") + 1]).write_text(
                json.dumps(
                    {
                        "ok": True,
                        "torch": "2.4.1",
                        "faces": 15000,
                        "rembg_modelo": "u2net",
                        "rembg_fallback": True,
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if script_nome == "delight.py":
            Image.new("RGBA", (64, 64), (150, 130, 115, 255)).save(
                Path(cmd[cmd.index("--saida-albedo") + 1])
            )
            Image.new("L", (64, 64), 0).save(Path(cmd[cmd.index("--saida-metallic") + 1]))
            Image.new("L", (64, 64), 200).save(Path(cmd[cmd.index("--saida-roughness") + 1]))
            Path(cmd[cmd.index("--resultado") + 1]).write_text(
                json.dumps({"ok": True}), encoding="utf-8"
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise AssertionError(f"comando inesperado: {cmd}")

    monkeypatch.setattr(mesh.subprocess, "run", fake_run)
    raw = prov.gerar(
        {
            "id": "hero.sentinel.01",
            "tipo": "personagem_humanoide",
            "qualidade": "hero",
            "pose_guard": "repose",
            "origem": str(origem_png),
        },
        {"perfil": "godot4"},
        destino,
    )
    assert raw.schema == "forge3d/bruto-arquivo@1"
    assert capturado["repose_chamado"] is True
    assert capturado["i23d_img"] == str(destino / "origem_repose.png")

    modelo = json.loads((destino / "modelo.json").read_text(encoding="utf-8"))
    assert modelo["proteger_decimate"] is True
    assert modelo["origem_textura"] == "input_delit.png"
    assert modelo["metallic_hint"] == "metallic_hint.png"
    assert modelo["roughness_hint"] == "roughness_hint.png"

    res_i23d = json.loads((destino / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res_i23d["pose_guard"]["pose"] == "arms_down"
    assert res_i23d["pose_guard"]["repose_aplicado"] is True
    assert res_i23d["rembg_modelo"] == "u2net"
    assert res_i23d["rembg_fallback"] is True

    # Verifica versao preserva tokens esperados
    vers = prov.versao
    assert "+rm" in vers and "+pg" in vers and "+dl" in vers and "+q" in vers
    assert "rembgauto2" in vers and "@" in vers and "+cut2" in vers

    # Modo 'auto' detecta arms_down sem sobrescrever arte original nitida
    capturado["repose_chamado"] = False
    capturado["i23d_img"] = None
    destino_auto = tmp_path / "bruto_hero_auto"
    prov.gerar(
        {
            "id": "hero.sentinel.02",
            "tipo": "personagem_humanoide",
            "qualidade": "hero",
            "pose_guard": "auto",
            "origem": str(origem_png),
        },
        {"perfil": "godot4"},
        destino_auto,
    )
    assert capturado["repose_chamado"] is False
    assert capturado["i23d_img"] == str(origem_png)
    res_auto = json.loads((destino_auto / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res_auto["pose_guard"]["pose"] == "arms_down"
    assert res_auto["pose_guard"]["precisa_repose"] is True
    assert res_auto["pose_guard"]["repose_aplicado"] is False


# ------------------------------------------------------------------ bench_i23d


def test_bench_i23d_help_e_metricas_puras(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(BENCH_PATH), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--modo" in proc.stdout

    bench = _carregar_modulo("bench_i23d_test", BENCH_PATH)

    # Nitidez Laplaciana: tabuleiro nitido >> borrado > uniforme
    nitida = Image.new("L", (64, 64), 40)
    for y in range(64):
        for x in range(64):
            if (x // 4 + y // 4) % 2 == 0:
                nitida.putpixel((x, y), 220)
    borrada = nitida.filter(ImageFilter.GaussianBlur(radius=3))
    uniforme = Image.new("L", (64, 64), 128)

    s_nitida = bench.laplacian_sharpness(nitida)
    s_borrada = bench.laplacian_sharpness(borrada)
    s_uniforme = bench.laplacian_sharpness(uniforme)
    assert s_uniforme == 0.0
    assert s_nitida > s_borrada * 4.0 > 0.0

    # Silhueta 4 vistas e extracao de baseColor em GLB sintetico
    glb = _criar_glb_cubo_com_textura(tmp_path / "cubo.glb", nitida.convert("RGBA"))
    sil = bench.silhouette_4view(glb, resolucao=64)
    assert set(sil["vistas"]) == {"frente", "lado", "topo", "tres_quartos"}
    assert 0.5 < sil["media"] <= 1.0
    for cov in sil["vistas"].values():
        assert 0.4 < cov <= 1.0

    med = bench.medir_glb(glb, resolucao=64)
    assert med["triangulos"] == 12
    assert med["g1_nao_manifold"] == 0
    assert med["basecolor_laplacian_var"] == pytest.approx(s_nitida, rel=0.01)


def test_bench_i23d_triposg_probe_json():
    proc = subprocess.run(
        [sys.executable, str(BENCH_PATH), "--modo", "triposg_probe", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    dados = json.loads(proc.stdout)
    assert dados["ok"] is True
    assert dados["modo"] == "triposg_probe"
    assert "viavel_local" in dados


def test_mesh_template_humanoide_usa_mpfb2_sem_triposr(monkeypatch, tmp_path):
    prov = mesh.MeshProvider()
    monkeypatch.setattr(prov, "preflight_item", lambda item: (True, "ok"))
    monkeypatch.setattr("forge3d.post.binario", lambda: "/usr/bin/blender")

    foto_png = tmp_path / "hero.png"
    Image.new("RGBA", (64, 128), (200, 150, 120, 255)).save(foto_png)
    destino = tmp_path / "bruto_tmpl"
    chamadas: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        chamadas.append(cmd)
        if any("template_prep.py" in str(c) for c in cmd):
            out_dir = Path(cmd[cmd.index("--saida-dir") + 1])
            res_json = Path(cmd[cmd.index("--resultado") + 1])
            tex = out_dir / "input_template.png"
            Image.new("RGBA", (64, 128), (195, 145, 118, 255)).save(tex)
            res_json.write_text(
                json.dumps(
                    {
                        "ok": True,
                        "foto_template": str(tex),
                        "marcos": {"olhos_frac": 0.93, "boca_frac": 0.89},
                        "delight": {"executado": True},
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if any("template_body.py" in str(c) for c in cmd):
            job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
            out_dir = Path(job["saida"])
            (out_dir / "template_body.glb").write_bytes(b"glTF")
            Image.new("RGBA", (64, 64), (195, 145, 118, 255)).save(out_dir / "baseColor.png")
            (out_dir / "relatorio.json").write_text(
                json.dumps({"triangulos": 27036, "template": "mpfb2 (CC0)"}), encoding="utf-8"
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise AssertionError(f"TripoSR nao deveria rodar em template_humanoide: {cmd}")

    monkeypatch.setattr(mesh.subprocess, "run", fake_run)
    raw = prov.gerar(
        {
            "id": "hero.tmpl.01",
            "tipo": "personagem_humanoide",
            "parte": "corpo",
            "template_humanoide": True,
            "origem": str(foto_png),
        },
        {"perfil": "godot4", "material": {"textura_max": 1024}},
        destino,
    )
    assert raw.schema == "forge3d/bruto-arquivo@1"
    modelo = json.loads((destino / "modelo.json").read_text(encoding="utf-8"))
    assert modelo["arquivo"] == "template_body.glb"
    assert modelo["proteger_decimate"] is True
    res = json.loads((destino / "i23d_resultado.json").read_text(encoding="utf-8"))
    assert res["modo"] == "mpfb2_template"
    assert raw.meta["modelo"] == "mpfb2"
    assert not any("i23d_infer.py" in str(c) for c in chamadas)

    from forge3d import providers

    lic_mpfb = providers.LICENCAS["mpfb2"]
    assert lic_mpfb["uso_comercial"] is True
    assert "CC0" in lic_mpfb["notice"]


def test_pose_guard_metricas_ai_stack_e_concept_retry(monkeypatch, tmp_path):
    from PIL import ImageDraw

    pg = _carregar_modulo("pose_guard_ai", POSE_GUARD_PATH)
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([(56, 8), (72, 24)], fill=(255, 255, 255, 255))
    d.rectangle([(52, 24), (76, 72)], fill=(255, 255, 255, 255))
    d.rectangle([(20, 28), (52, 38)], fill=(255, 255, 255, 255))
    d.rectangle([(76, 28), (108, 38)], fill=(255, 255, 255, 255))
    d.rectangle([(52, 72), (60, 120)], fill=(255, 255, 255, 255))
    d.rectangle([(68, 72), (76, 120)], fill=(255, 255, 255, 255))
    p_ok = tmp_path / "tpose_simetrico.png"
    img.save(p_ok)
    rep = pg.detectar_pose_imagem(p_ok)
    assert rep["pose"] == "tpose_apose"
    assert rep["cabeca_ok"] is True
    assert rep["simetria_iou"] >= 0.8
    assert rep["pernas_separadas"] is True
    assert rep["apto_rig"] is True
    assert rep["score_pose"] >= 0.8

    from forge3d.providers import concept as _concept

    tentativas: list[int] = []

    class FakeConcept:
        def gerar(self, item, dest):
            dest.mkdir(parents=True, exist_ok=True)
            tentativas.append(int(item["seed"]))
            png_out = dest / "concept.png"
            img.save(png_out)
            return {"png": png_out, "meta": {"seed": item["seed"]}}

    monkeypatch.setattr(_concept, "ConceptProvider", FakeConcept)
    monkeypatch.setattr(
        mesh.subprocess,
        "run",
        lambda cmd, **_kw: (
            Path(cmd[cmd.index("--resultado") + 1]).write_text(
                json.dumps({"score_pose": 0.91 if len(tentativas) == 2 else 0.30, "apto_rig": len(tentativas) == 2}),
                encoding="utf-8",
            ),
            subprocess.CompletedProcess(cmd, 0, "", ""),
        )[1],
    )
    prov = mesh.MeshProvider()
    png_res, meta_res = prov._gerar_concept_com_retry(
        {"id": "h.retry", "tipo": "personagem_humanoide", "auto_rig": True, "seed": 10},
        tmp_path / "out_retry",
        {},
        max_tentativas=3,
    )
    assert len(tentativas) == 2
    assert meta_res["seed"] == 111
    assert meta_res["concept_score_pose"] == 0.91
    assert png_res.is_file()

    # Verifica resize cap <= 1024px no i23d_infer
    infer_mod = _carregar_modulo("i23d_infer_cap", I23D_PATH)
    grande = tmp_path / "grande.png"
    Image.new("RGBA", (2048, 1024), (100, 120, 140, 255)).save(grande)
    res_cap = infer_mod._preparar_imagem(str(grande), False, 0.85)
    assert max(res_cap.size) == 1024 and min(res_cap.size) == 512
