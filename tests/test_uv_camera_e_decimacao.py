"""Uv camera e decimacao. """

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from tests.test_extrude_e_uv_proj import (
    BLENDER_DIR,
    _rodar_blender_py,
)


@pytest.mark.blender
@pytest.mark.lento
def test_bake_pbr_camera_uv_proj_dot_blend_e_hints_orm(tmp_path: Path):
    """Projecao frontal +Y usa origem_textura na frente, VertexColor atras, e assa ORM metallic/roughness."""
    saida = tmp_path / "saida"
    saida.mkdir()

    # Textura frontal 256x256: esquerda vermelho (230,25,25), direita verde (25,215,40)
    origem_png = tmp_path / "origem.png"
    im_orig = Image.new("RGB", (256, 256))
    px_orig = im_orig.load()
    for y in range(256):
        for x in range(256):
            px_orig[x, y] = (230, 25, 25) if x < 128 else (25, 215, 40)
    im_orig.save(origem_png)

    # Metallic hint: metade superior metalica (240), metade inferior dielétrica (0)
    met_png = tmp_path / "metallic_hint.png"
    im_met = Image.new("L", (256, 256), 0)
    for y in range(128):
        for x in range(256):
            im_met.putpixel((x, y), 240)
    im_met.save(met_png)

    # Roughness hint: metade superior lisa (40), metade inferior fosca (215)
    rough_png = tmp_path / "roughness_hint.png"
    im_rough = Image.new("L", (256, 256), 215)
    for y in range(128):
        for x in range(256):
            im_rough.putpixel((x, y), 40)
    im_rough.save(rough_png)

    meta_path = tmp_path / "meta.json"
    probe_path = tmp_path / "probe.json"

    codigo = f"""
import json, sys
sys.path.insert(0, {str(BLENDER_DIR)!r})
import bpy, bmesh
import postprocess, bake_pbr

postprocess.limpar_cena()
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=0.8)
obj = bpy.context.active_object
while obj.data.uv_layers:
    obj.data.uv_layers.remove(obj.data.uv_layers[0])

# VertexColor traseiro/geral azul intenso (0.08, 0.22, 0.90)
ca = obj.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
for i in range(len(obj.data.vertices)):
    ca.data[i].color = (0.08, 0.22, 0.90, 1.0)

res = bake_pbr.executar_bake_high_low(
    obj=obj,
    saida_dir={str(saida)!r},
    nome_base="proj_test",
    px=256,
    limite_triangulos=2000,
    reparo_fn=postprocess.reparar_malha,
    decimar_fn=postprocess.decimar,
    suavizar_fn=postprocess.suavizar_por_angulo,
    uv_fn=postprocess.desdobrar_uv,
    origem_textura={str(origem_png)!r},
    metallic_hint_png={str(met_png)!r},
    roughness_hint_png={str(rough_png)!r},
)

# Amostra UV nas faces frontais (+Y, +X e -X) e traseira (-Y) na malha low-poly assada
img_bc = bpy.data.images.load({str(saida / "proj_test_baseColor.png")!r}, check_existing=False)
img_orm = bpy.data.images.load({str(saida / "proj_test_orm.png")!r}, check_existing=False)
w_bc, h_bc = img_bc.size
w_o, h_o = img_orm.size
px_bc = list(img_bc.pixels)
px_orm = list(img_orm.pixels)

def sample_px(buf, w, h, u, v):
    x = max(0, min(w - 1, int(u * (w - 1))))
    y = max(0, min(h - 1, int(v * (h - 1))))
    idx = (y * w + x) * 4
    return (buf[idx], buf[idx+1], buf[idx+2])

amostras = {{"frente_esq": [], "frente_dir": [], "frente_topo": [], "tras": []}}
uv_layer = obj.data.uv_layers[0].data
for poly in obj.data.polygons:
    n = poly.normal
    c = poly.center
    u = sum(uv_layer[li].uv[0] for li in poly.loop_indices) / len(poly.loop_indices)
    v = sum(uv_layer[li].uv[1] for li in poly.loop_indices) / len(poly.loop_indices)
    rgb_bc = sample_px(px_bc, w_bc, h_bc, u, v)
    rgb_orm = sample_px(px_orm, w_o, h_o, u, v)
    if n.y > 0.7 and c.x > 0.25:
        amostras["frente_esq"].append(rgb_bc)
    elif n.y > 0.7 and c.x < -0.25:
        amostras["frente_dir"].append(rgb_bc)
    if n.y > 0.7 and c.z > 0.3:
        amostras["frente_topo"].append(rgb_orm)
    elif n.y < -0.7:
        amostras["tras"].append((rgb_bc, rgb_orm))

with open({str(meta_path)!r}, "w", encoding="utf-8") as fh:
    json.dump(res, fh)
with open({str(probe_path)!r}, "w", encoding="utf-8") as fh:
    json.dump(amostras, fh)
print("PROJ_BAKE_OK")
"""
    proc = _rodar_blender_py(codigo, timeout=180)
    assert proc.returncode == 0 and "PROJ_BAKE_OK" in proc.stdout, proc.stdout + proc.stderr

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["bake"]["origem_textura_aplicada"] is True
    assert meta["bake"]["metallic_hint_aplicado"] is True
    assert meta["bake"]["roughness_hint_aplicado"] is True

    amostras = json.loads(probe_path.read_text(encoding="utf-8"))
    assert amostras["frente_esq"] and amostras["frente_dir"] and amostras["tras"]

    # +X (lado esquerdo na visao +Y) deve ser vermelho; -X (lado direito) deve ser verde
    r_fe = sum(c[0] for c in amostras["frente_esq"]) / len(amostras["frente_esq"])
    g_fe = sum(c[1] for c in amostras["frente_esq"]) / len(amostras["frente_esq"])
    assert r_fe > g_fe + 0.3, (r_fe, g_fe)

    r_fd = sum(c[0] for c in amostras["frente_dir"]) / len(amostras["frente_dir"])
    g_fd = sum(c[1] for c in amostras["frente_dir"]) / len(amostras["frente_dir"])
    assert g_fd > r_fd + 0.3, (r_fd, g_fd)

    # Traseira (-Y) deve manter azul do VertexColor (nao projetado)
    b_tras = sum(item[0][2] for item in amostras["tras"]) / len(amostras["tras"])
    r_tras = sum(item[0][0] for item in amostras["tras"]) / len(amostras["tras"])
    assert b_tras > r_tras + 0.3, (b_tras, r_tras)

    # ORM frontal superior deve ter Metallic (B) > 0.5 e Roughness (G) baixa (~0.16)
    met_topo = sum(c[2] for c in amostras["frente_topo"]) / len(amostras["frente_topo"])
    rough_topo = sum(c[1] for c in amostras["frente_topo"]) / len(amostras["frente_topo"])
    assert met_topo > 0.5, met_topo
    assert rough_topo < 0.35, rough_topo

    # ORM traseiro deve cair no fallback dielectrico (Metallic ~ 0.0, Roughness AO >= 0.45)
    met_tras = sum(item[1][2] for item in amostras["tras"]) / len(amostras["tras"])
    rough_tras = sum(item[1][1] for item in amostras["tras"]) / len(amostras["tras"])
    assert met_tras < 0.1, met_tras
    assert rough_tras >= 0.45, rough_tras


@pytest.mark.blender
def test_decimar_protegido_preserva_mais_vertices_na_cabeca(tmp_path: Path):
    """decimar(..., proteger_cabeca_maos=True) preserva cabeca e limpa grupo temporario."""
    out_json = tmp_path / "decimate_cmp.json"
    codigo = f"""
import json, sys
sys.path.insert(0, {str(BLENDER_DIR)!r})
import bpy
import postprocess

postprocess.limpar_cena()
# Cria corpo composto subdividido (~5120 tris): esfera alongada Z in [0, 1.8]
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5, radius=1.0)
obj_prot = bpy.context.active_object
for v in obj_prot.data.vertices:
    v.co.z = (v.co.z + 1.0) * 0.9
obj_prot.data.update()

obj_unif = obj_prot.copy()
obj_unif.data = obj_prot.data.copy()
bpy.context.collection.objects.link(obj_unif)

head_antes = sum(1 for v in obj_prot.data.vertices if v.co.z >= 0.76 * 1.8)
tris_prot = postprocess.decimar(obj_prot, 2200, proteger_cabeca_maos=True)
tris_unif = postprocess.decimar(obj_unif, 2200, proteger_cabeca_maos=False)

head_prot = sum(1 for v in obj_prot.data.vertices if v.co.z >= 0.76 * 1.8)
head_unif = sum(1 for v in obj_unif.data.vertices if v.co.z >= 0.76 * 1.8)

assert "forge3d_decimate_peso" not in obj_prot.vertex_groups
with open({str(out_json)!r}, "w", encoding="utf-8") as fh:
    json.dump({{
        "head_antes": head_antes,
        "head_prot": head_prot,
        "head_unif": head_unif,
        "tris_prot": tris_prot,
        "tris_unif": tris_unif,
    }}, fh)
print("DECIMATE_CMP_OK")
"""
    proc = _rodar_blender_py(codigo, timeout=120)
    assert proc.returncode == 0 and "DECIMATE_CMP_OK" in proc.stdout, proc.stdout + proc.stderr

    res = json.loads(out_json.read_text(encoding="utf-8"))
    assert res["tris_prot"] <= 2200
    assert res["tris_unif"] <= 2200
    assert res["head_prot"] > res["head_unif"] * 1.5, res
    assert res["head_prot"] >= res["head_antes"] * 0.90, res
