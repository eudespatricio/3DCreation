"""Testes headless de Onda 3 (extrude_2d + decimate protegido) e Onda 1 (UV proj + ORM hints)."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from forge3d import plan, post, profiles, qc

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"


def _rodar_blender_py(codigo: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    blender = post.binario()
    return subprocess.run(
        [blender, "--background", "--factory-startup", "--python-expr", codigo],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_blender_scripts_sem_pil_ou_numpy():
    """I9: todos os scripts em blender/*.py usam apenas stdlib e modulos do Blender."""
    proibidos = {"PIL", "Pillow", "numpy", "np", "cv2", "torch"}
    for arq in sorted(BLENDER_DIR.glob("*.py")):
        arvore = ast.parse(arq.read_text(encoding="utf-8"))
        encontrados: set[str] = set()
        for node in ast.walk(arvore):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    encontrados.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                encontrados.add(node.module.split(".")[0])
        violacoes = encontrados & proibidos
        assert not violacoes, f"{arq.name} importou modulos proibidos: {violacoes}"


@pytest.mark.blender
def test_extrude_2d_espada_e_capa_manifold_e_qc_verde(tmp_path: Path):
    """Silhueta PNG de espada e capa geram malhas estanques (0 nao-manifold) aprovadas no QC."""
    bruto_arma = tmp_path / "bruto_arma"
    final_arma = tmp_path / "final_arma"
    bruto_arma.mkdir()
    final_arma.mkdir()

    # Espada RGBA com lamina + guarda + cabo + pomo
    espada_png = bruto_arma / "espada.png"
    im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.polygon([(256, 20), (288, 95), (282, 340), (230, 340), (224, 95)], fill=(210, 220, 235, 255))
    draw.rectangle([(175, 340), (337, 370)], fill=(215, 175, 55, 255))
    draw.rectangle([(242, 370), (270, 462)], fill=(115, 65, 30, 255))
    draw.ellipse([(234, 458), (278, 496)], fill=(215, 175, 55, 255))
    im.save(espada_png)

    (bruto_arma / "modelo.json").write_text(
        json.dumps(
            {
                "schema": "forge3d/bruto-extrude@1",
                "imagem": "espada.png",
                "modo": "arma",
            }
        ),
        encoding="utf-8",
    )

    perfil = profiles.carregar("godot4")
    item_arma = {
        "id": "prop.espada.extrude.01",
        "tipo": "prop_equipavel",
        "rota": "mesh",
        "parte": "arma",
        "altura_metros": 1.10,
        "pivot": "empunhadura",
        "limite_triangulos": 800,
        "colisao": "convex",
        "lod": [100],
        "auto_rig": False,
        "tags": [],
    }
    job_arma = {
        "bruto_dir": str(bruto_arma),
        "bruto_arquivo": "modelo.json",
        "saida_dir": str(final_arma),
        "saida_resultado": str(final_arma / "resultado.json"),
        "perfil": plan.perfil_resolvido(perfil),
        "item": item_arma,
        "nome_base": item_arma["id"],
        "nome_arquivo": f"{item_arma['id']}.glb",
    }
    res_arma = post.executar(job_arma)
    assert res_arma["ok"] is True
    assert res_arma["medidas"]["nao_manifold"] == 0
    assert res_arma["medidas"]["degeneradas"] == 0
    assert res_arma["medidas"]["triangulos"] <= 800
    assert res_arma["medidas"]["gerada"]["extrude_2d"]["modo"] == "arma"
    res_arma["licenca"] = {"modelo": "procedural", "uso_comercial": True, "notice": "teste"}

    rel_arma = qc.verificar(item_arma, perfil, final_arma, res_arma)
    assert rel_arma["aprovado"] is True, [g for g in rel_arma["gates"] if g["status"] != "ok"]
    gltf_arma = qc.ler_glb(final_arma / f"{item_arma['id']}.glb")
    info_arma = qc.analisar(gltf_arma)
    assert info_arma["sem_uv"] == 0
    assert info_arma["com_textura"] == 1
    assert info_arma["imagens_externas"] == []

    # Capa com dimensao nao-POT e fundo opaco uniforme (deve normalizar para POT e curvar em Y)
    bruto_capa = tmp_path / "bruto_capa"
    final_capa = tmp_path / "final_capa"
    bruto_capa.mkdir()
    final_capa.mkdir()

    capa_png = bruto_capa / "capa.png"
    imc = Image.new("RGB", (300, 500), (242, 242, 242))
    dc = ImageDraw.Draw(imc)
    dc.polygon([(95, 35), (205, 35), (258, 470), (42, 470)], fill=(155, 25, 35))
    imc.save(capa_png)

    (bruto_capa / "modelo.json").write_text(
        json.dumps(
            {
                "schema": "forge3d/bruto-extrude@1",
                "imagem": "capa.png",
                "modo": "capa",
            }
        ),
        encoding="utf-8",
    )
    item_capa = {
        "id": "prop.capa.extrude.01",
        "tipo": "prop_estatico",
        "rota": "mesh",
        "parte": "capa",
        "altura_metros": 0.90,
        "pivot": "topo",
        "limite_triangulos": 800,
        "colisao": "none",
        "lod": [100],
        "auto_rig": False,
        "tags": [],
    }
    job_capa = {
        "bruto_dir": str(bruto_capa),
        "bruto_arquivo": "modelo.json",
        "saida_dir": str(final_capa),
        "saida_resultado": str(final_capa / "resultado.json"),
        "perfil": plan.perfil_resolvido(perfil),
        "item": item_capa,
        "nome_base": item_capa["id"],
        "nome_arquivo": f"{item_capa['id']}.glb",
    }
    res_capa = post.executar(job_capa)
    assert res_capa["ok"] is True
    assert res_capa["medidas"]["nao_manifold"] == 0
    assert res_capa["medidas"]["degeneradas"] == 0
    assert res_capa["medidas"]["triangulos"] <= 800
    res_capa["licenca"] = {"modelo": "procedural", "uso_comercial": True, "notice": "teste"}

    rel_capa = qc.verificar(item_capa, perfil, final_capa, res_capa)
    assert rel_capa["aprovado"] is True, [g for g in rel_capa["gates"] if g["status"] != "ok"]


@pytest.mark.blender
@pytest.mark.lento
def test_postprocess_bruto_arquivo_com_uv_proj_hints_e_proteger_decimate(tmp_path: Path):
    """Pipeline completo bruto-arquivo@1 com origem_textura, hints ORM e proteger_decimate."""
    bruto = tmp_path / "bruto"
    final = tmp_path / "final"
    bruto.mkdir()
    final.mkdir()

    raw_glb = bruto / "modelo.glb"
    proc_raw = _rodar_blender_py(
        f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=0.8)
o = bpy.context.active_object
for v in o.data.vertices:
    v.co.y *= 0.65
    v.co.z = (v.co.z + 0.8) * 1.1
o.data.update()
ca = o.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
for i in range(len(o.data.vertices)):
    ca.data[i].color = (0.15, 0.25, 0.85, 1.0)
bpy.ops.export_scene.gltf(filepath={str(raw_glb)!r}, export_format="GLB")
"""
    )
    assert proc_raw.returncode == 0, proc_raw.stderr

    Image.new("RGB", (256, 256), (210, 60, 45)).save(bruto / "origem_delit.png")
    Image.new("L", (256, 256), 220).save(bruto / "metallic_hint.png")
    Image.new("L", (256, 256), 60).save(bruto / "roughness_hint.png")

    (bruto / "modelo.json").write_text(
        json.dumps(
            {
                "schema": "forge3d/bruto-arquivo@1",
                "arquivo": "modelo.glb",
                "canonicalizar": True,
                "textura_px": 256,
                "origem_textura": "origem_delit.png",
                "metallic_hint": "metallic_hint.png",
                "roughness_hint": "roughness_hint.png",
                "proteger_decimate": True,
                "pivos": {},
            }
        ),
        encoding="utf-8",
    )

    perfil = profiles.carregar("godot4")
    item = {
        "id": "personagem.proj.teste.01",
        "tipo": "personagem_humanoide",
        "rota": "mesh",
        "altura_metros": 1.80,
        "pivot": "base",
        "limite_triangulos": 800,
        "colisao": "convex",
        "lod": [100],
        "auto_rig": False,
        "tags": [],
    }
    job = {
        "bruto_dir": str(bruto),
        "bruto_arquivo": "modelo.json",
        "saida_dir": str(final),
        "saida_resultado": str(final / "resultado.json"),
        "perfil": plan.perfil_resolvido(perfil),
        "item": item,
        "nome_base": item["id"],
        "nome_arquivo": f"{item['id']}.glb",
    }
    res = post.executar(job)
    assert res["ok"] is True
    bake = res["medidas"]["gerada"]["bake"]
    assert bake["origem_textura_aplicada"] is True
    assert bake["metallic_hint_aplicado"] is True
    assert bake["roughness_hint_aplicado"] is True
    assert res["medidas"]["triangulos"] <= 800

    res["licenca"] = {"modelo": "procedural", "uso_comercial": True, "notice": "teste"}
    rel = qc.verificar(item, perfil, final, res)
    assert rel["aprovado"] is True, [g for g in rel["gates"] if g["status"] != "ok"]

    with Image.open(final / f"{item['id']}_orm.png") as im_orm:
        assert im_orm.getextrema()[2][1] > 150  # canal B (Metallic) > 0.5


@pytest.mark.blender
def test_extrude_2d_forma_diamante_curva_capa_e_hints_orm(tmp_path: Path):
    """Arma tem perfil lenticular (centro > borda), capa curva -0.12*x^2, e aceita hints ORM."""
    espada_png = tmp_path / "espada.png"
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.polygon([(128, 12), (160, 80), (156, 230), (100, 230), (96, 80)], fill=(190, 200, 220, 255))
    im.save(espada_png)

    capa_png = tmp_path / "capa.png"
    imc = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    dc = ImageDraw.Draw(imc)
    dc.rectangle([(24, 24), (232, 232)], fill=(140, 20, 30, 255))
    imc.save(capa_png)

    met_png = tmp_path / "met.png"
    Image.new("L", (256, 256), 210).save(met_png)
    rough_png = tmp_path / "rough.png"
    Image.new("L", (256, 256), 70).save(rough_png)

    probe = tmp_path / "forma.json"
    saida_orm = tmp_path / "orm_out"
    saida_orm.mkdir()

    codigo = f"""
import json, sys
sys.path.insert(0, {str(BLENDER_DIR)!r})
import extrude_2d, postprocess, bake_pbr

postprocess.limpar_cena()
arma = extrude_2d.construir_malha_2d({str(espada_png)!r}, modo="arma", nome="arma")
ys_centro = [abs(v.co.y) for v in arma.data.vertices if abs(v.co.x) < 0.04 and 0.35 < v.co.z < 0.75]
ys_borda = [abs(v.co.y) for v in arma.data.vertices if abs(v.co.x) > 0.08 and 0.35 < v.co.z < 0.75]
res_h = bake_pbr.aplicar_hints_orm_em_material(
    arma, {str(saida_orm)!r}, "arma", 128,
    metallic_hint_png={str(met_png)!r},
    roughness_hint_png={str(rough_png)!r},
)

postprocess.limpar_cena()
capa = extrude_2d.construir_malha_2d({str(capa_png)!r}, modo="capa", nome="capa")
y_c = [v.co.y for v in capa.data.vertices if abs(v.co.x) < 0.05]
y_lat = [v.co.y for v in capa.data.vertices if abs(v.co.x) > 0.35]

with open({str(probe)!r}, "w", encoding="utf-8") as fh:
    json.dump({{
        "max_y_centro_arma": max(ys_centro),
        "max_y_borda_arma": max(ys_borda),
        "media_y_centro_capa": sum(y_c) / len(y_c),
        "media_y_lateral_capa": sum(y_lat) / len(y_lat),
        "orm_gerado": bool(res_h),
    }}, fh)
print("FORMA_OK")
"""
    proc = _rodar_blender_py(codigo, timeout=120)
    assert proc.returncode == 0 and "FORMA_OK" in proc.stdout, proc.stdout + proc.stderr

    info = json.loads(probe.read_text(encoding="utf-8"))
    assert info["max_y_centro_arma"] > info["max_y_borda_arma"] * 1.4, info
    assert info["media_y_lateral_capa"] < info["media_y_centro_capa"] - 0.01, info
    assert info["orm_gerado"] is True
    with Image.open(saida_orm / "arma_orm.png") as im_orm:
        assert im_orm.getextrema()[2][1] > 150
