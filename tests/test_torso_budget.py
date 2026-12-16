"""Torso budget. """

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from tests.test_torso_decimate_front_feather_sss import (
    _isolar_forge3d as _isolar_forge3d,
)
from tests.test_torso_decimate_front_feather_sss import (
    _rodar_blender,
)

_BLENDER_BUDGET_SCRIPT = """
import json, os, sys, bpy
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_maps as bmaps, bake_pbr_config as bcfg, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
mat = bpy.data.materials.new("BudgetMat")
mat.use_nodes = True
nt = mat.node_tree
obj.data.materials.append(mat)

saida = cfg["saida_dir"]
specs = [
    ("lyra_sss.png", "Non-Color", (0.8, 0.8, 0.8, 1.0)),
    ("lyra_emissive.png", "sRGB", (0.2, 0.6, 0.9, 1.0)),
    ("lyra_baseColor.png", "sRGB", (0.5, 0.4, 0.3, 1.0)),
    ("lyra_normal.png", "Non-Color", (0.5, 0.5, 1.0, 1.0)),
    ("lyra_orm.png", "Non-Color", (0.9, 0.5, 0.0, 1.0)),
]
sz_init = 2560
est = bcfg._capturar_estado_cena(cena)
bcfg._configurar_render_png_linear(cena)
cena.render.image_settings.compression = 90
try:
    for idx, (fname, cs, rgba) in enumerate(specs):
        cam = os.path.join(saida, fname)
        im = bpy.data.images.new(fname, width=sz_init, height=sz_init, alpha=False)
        im.colorspace_settings.name = cs
        im.pixels.foreach_set(array("f", list(rgba) * (sz_init * sz_init)))
        im.save_render(filepath=cam, scene=cena)
        bpy.data.images.remove(im)
        loaded = bpy.data.images.load(cam, check_existing=False)
        loaded.colorspace_settings.name = cs
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = loaded
finally:
    bcfg._restaurar_estado_cena(cena, est)

glb_path = cfg["glb_path"]
limite = 1000
open(glb_path, "wb").write(b"X" * 5000)

texturas = [
    {"caminho": "lyra_sss.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_sss.png"))},
    {"caminho": "lyra_emissive.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_emissive.png"))},
    {"caminho": "lyra_baseColor.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_baseColor.png"))},
    {"caminho": "lyra_normal.png", "papel": "normal", "bytes": os.path.getsize(os.path.join(saida, "lyra_normal.png"))},
    {"caminho": "lyra_orm.png", "papel": "orm", "bytes": os.path.getsize(os.path.join(saida, "lyra_orm.png"))},
]

historico = []
def _snapshot():
    snap = {}
    for nd in nt.nodes:
        if nd.type == "TEX_IMAGE" and nd.image is not None:
            bn = os.path.basename(nd.image.filepath or nd.image.name)
            snap[bn] = list(nd.image.size)
    return snap

def _reexportar():
    historico.append(_snapshot())
    # Stay oversized through call #1 (2048 submaps) and #2 (2048 baseColor), shrink on call #3 (1024 submaps)
    open(glb_path, "wb").write(b"X" * (800 if len(historico) >= 3 else 5000))

bmaps.ajustar_resolucao_orcamento(obj, saida, texturas, glb_path, limite, _reexportar)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "historico": historico,
    "final_snap": _snapshot(),
}))
"""


@pytest.mark.blender
def test_blender_ajustar_resolucao_orcamento_2048_antes_1024_e_pula_sss_emissive(tmp_path: Path) -> None:
    saida_dir = tmp_path / "budget"
    saida_dir.mkdir()
    glb_path = tmp_path / "lyra.glb"
    dados = _rodar_blender(
        tmp_path,
        "budget_2048",
        _BLENDER_BUDGET_SCRIPT,
        {"saida_dir": str(saida_dir), "glb_path": str(glb_path)},
    )
    hist = dados["historico"]
    assert len(hist) == 3

    # Call 1: submaps stepped to 2048 BEFORE 1024 and BEFORE baseColor
    assert hist[0]["lyra_normal.png"] == [2048, 2048]
    assert hist[0]["lyra_orm.png"] == [2048, 2048]
    assert hist[0]["lyra_baseColor.png"] == [2560, 2560]

    # Call 2: baseColor stepped to 2048
    assert hist[1]["lyra_baseColor.png"] == [2048, 2048]

    # Call 3: submaps stepped from 2048 to 1024
    assert hist[2]["lyra_normal.png"] == [1024, 1024]
    assert hist[2]["lyra_orm.png"] == [1024, 1024]

    # _sss.png and _emissive.png were NEVER touched even with papel="textura" and size=2560
    for snap in (*hist, dados["final_snap"]):
        assert snap["lyra_sss.png"] == [2560, 2560]
        assert snap["lyra_emissive.png"] == [2560, 2560]
    for fname in ("lyra_sss.png", "lyra_emissive.png"):
        with Image.open(saida_dir / fname) as im:
            assert im.size == (2560, 2560)
