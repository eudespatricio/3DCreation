"""Pbr bake e critico. """

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from tests.test_pbr_zonas_roblox_v09 import (
    RAIZ,
    _rodar_blender_py,
)
from tests.test_pbr_zonas_roblox_v09 import (
    _isolar_allowlist as _isolar_allowlist,
)


@pytest.mark.blender
def test_blender_detalhe_alto_pbr_zonas_e_alpha_cards(tmp_path: Path) -> None:
    saida = tmp_path / "saida_zonas"
    saida.mkdir()
    meta_path = tmp_path / "meta_zonas.json"
    nome_base = "prop.citadel.cannon.01"

    codigo = f"""
import json, sys
sys.path.insert(0, {str(RAIZ / "blender")!r})
import bpy, bmesh
import postprocess, bake_pbr

postprocess.limpar_cena()
bpy.ops.mesh.primitive_cube_add(size=1.2)
obj = bpy.context.active_object

# Subdivide cubo base e pinta 2 zonas cromaticas em Color attribute (#5C6066 pedra, #F59E0B ouro)
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
bm.to_mesh(obj.data)
bm.free()
obj.data.update()

ca = obj.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
for i, v in enumerate(obj.data.vertices):
    if v.co.z >= 0.0:
        ca.data[i].color = (0.96, 0.62, 0.04, 1.0)
    else:
        ca.data[i].color = (0.36, 0.38, 0.40, 1.0)

zonas = [
    {{"nome": "pedra", "cor_hex": "#5C6066", "preset": "pedra_musgo"}},
    {{
        "nome": "ouro",
        "cor_hex": "#F59E0B",
        "uv_faixa": [0.0, 0.0, 1.0, 1.0],
        "preset": "ouro_ornamentado",
        "metallic_override": 0.92,
        "roughness_escala": 0.6,
        "normal_forca": 1.2,
    }},
]
detalhe = {{
    "ativo": True,
    "subdiv_niveis": 1,
    "chanfro_bevel_m": 0.01,
    "crease_angulo_graus": 35.0,
    "ao_cavidade_forca": 0.4,
}}

res = bake_pbr.executar_bake_high_low(
    obj=obj,
    saida_dir={str(saida)!r},
    nome_base={nome_base!r},
    px=256,
    limite_triangulos=400,
    reparo_fn=postprocess.reparar_malha,
    decimar_fn=postprocess.decimar,
    suavizar_fn=postprocess.suavizar_por_angulo,
    uv_fn=postprocess.desdobrar_uv,
    perfil_nome="roblox-aa-80",
    detalhe_alto=detalhe,
    pbr_zonas=zonas,
)

# Testa alpha_cards: preserva bordas abertas na malha visual mas fecha colisor convexo
bpy.ops.mesh.primitive_plane_add(size=1.0)
card_obj = bpy.context.active_object
postprocess.reparar_malha(card_obj, permitir_bordas_abertas=True)
geom_card = postprocess.medir_geometria(card_obj, permitir_bordas_abertas=True)
cols = postprocess.criar_colisor(card_obj, "convex", "card_test", 4)
geom_col = postprocess.medir_geometria(cols[0], permitir_bordas_abertas=False)

res["card_check"] = {{
    "materiais_low": len(obj.data.materials),
    "card_bordas_abertas": geom_card["bordas_abertas"],
    "card_nao_manifold_permitido": geom_card["nao_manifold"],
    "colisor_nao_manifold": geom_col["nao_manifold"],
}}

with open({str(meta_path)!r}, "w", encoding="utf-8") as fh:
    json.dump(res, fh)
print("ZONAS_BLENDER_OK")
"""
    proc = _rodar_blender_py(codigo, timeout=180)
    assert proc.returncode == 0 and "ZONAS_BLENDER_OK" in proc.stdout, proc.stdout + proc.stderr

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["bake"]["detalhe_alto"]["aplicado"] is True
    assert meta["bake"]["detalhe_alto"]["tris_high_enriquecido"] > meta["bake"]["detalhe_alto"][
        "tris_high_inicial"
    ]
    assert meta["bake"]["pbr_zonas"] == 2
    assert meta["card_check"]["materiais_low"] == 1
    assert meta["card_check"]["card_bordas_abertas"] >= 4
    assert meta["card_check"]["card_nao_manifold_permitido"] == 0
    assert meta["card_check"]["colisor_nao_manifold"] == 0

    papeis = {a["papel"]: a["caminho"] for a in meta["arquivos_textura"]}
    assert set(papeis) == {"textura", "normal", "orm", "roughness", "metallic"}
    for cam in papeis.values():
        with Image.open(saida / cam) as im:
            assert im.size == (256, 256)
            assert im.mode == "RGB"
    with Image.open(saida / papeis["metallic"]) as im_met:
        r_ext, _, _ = im_met.getextrema()
        assert r_ext[1] > 150, f"zona metalica ouro nao assada no mapa metallic: {r_ext}"


def test_obelisk_aa_v3_esfera_32_segmentos_sem_intersecao_com_coroa(tmp_path: Path) -> None:
    from forge3d import qc, vault

    glb_path = tmp_path / "runestone_obelisk.glb"
    vault.construir_obelisk_aa_manifold_glb(glb_path)
    gltf, binario = qc.ler_glb_bin(glb_path)
    topo = qc.topologia(gltf, binario)
    assert topo["nao_manifold"] == 0
    assert topo["degeneradas"] == 0
    assert topo["triangulos"] >= 1200

    prim = gltf["meshes"][0]["primitives"][0]
    pos = qc._accessor(gltf, binario, prim["attributes"]["POSITION"])
    uvs = qc._accessor(gltf, binario, prim["attributes"]["TEXCOORD_0"])
    ys_gema = [p[1] for p, uv in zip(pos, uvs) if uv[0] >= 0.67]
    ys_fuste = [p[1] for p, uv in zip(pos, uvs) if 0.34 <= uv[0] < 0.67]
    assert len(ys_gema) >= 400
    assert len(ys_fuste) >= 150
    assert min(ys_gema) > max(ys_fuste) + 0.003, (
        f"V3: coroa do obelisco ({max(ys_fuste):.4f}) intercepta a gema ({min(ys_gema):.4f})"
    )


def test_visual_qa_critic_detecta_v1_v2_e_aprova_v091() -> None:
    import importlib.util

    spec_mod = importlib.util.spec_from_file_location(
        "visual_qa_critic_mod",
        RAIZ / "tools" / "visual_qa_critic.py",
    )
    assert spec_mod and spec_mod.loader
    vqa = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(vqa)

    old_hero = RAIZ / "docs" / "preview" / "v09_aa_hero_1600.png"
    if old_hero.is_file():
        rel_old = vqa.avaliar_turntable_png(old_hero, usar_gemini=False)
        txt_old = " ".join(rel_old["defeitos"])
        assert rel_old["aprovado"] is False
        assert "boot_interpenetration" in txt_old
        assert "tunic_texture_step" in txt_old

    for nome_ok in ("v091_aa_prop_1600.png", "v091_aa_roblox_1600.png", "v091_aa_hero_1600.png"):
        p_ok = RAIZ / "docs" / "preview" / nome_ok
        if p_ok.is_file():
            rel_ok = vqa.avaliar_turntable_png(p_ok, usar_gemini=False)
            assert rel_ok["aprovado"] is True, f"{nome_ok} reprovado: {rel_ok['defeitos']}"
