"""Behavioral QA tests for v0.9.16 fixes: voxel+shrinkwrap fidelity, TRELLIS.2 multiview axes, sRGB SSS/back blend, and inter-finger cutout."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from forge3d import config, post
from forge3d.errors import ForgeError
from forge3d.providers import cloud_ai, concept_views_origem

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
TOOLS_DIR = RAIZ / "tools"
VENV_I23D_PY = Path.home() / ".cache/forge3d/venv-i23d/bin/python"
VENV_TRELLIS2_PY = Path(os.getenv("FORGE3D_VENV_TRELLIS2",Path.home()/".cache/forge3d/trellis2/venv"))/"bin/python"
_ANTIGRAVITY_BLENDER = Path.home() / ".gemini/antigravity/bin/blender"

for _d in (str(BLENDER_DIR), str(TOOLS_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)



@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    env_bin = _ANTIGRAVITY_BLENDER
    if env_bin.is_file():
        return str(env_bin)
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


def _rodar_blender_script(tmp_path: Path, script_code: str, cfg_payload: dict[str, Any]) -> dict[str, Any]:
    blender = _exigir_blender()
    out_json = tmp_path / "out.json"
    cfg_path = tmp_path / "cfg.json"
    script_path = tmp_path / "run_blender.py"
    payload = {**cfg_payload, "blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    script_path.write_text(script_code, encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            str(cfg_path),
        ],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout[-2500:]}\nSTDERR={proc.stderr[-2500:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. Voxel + Shrinkwrap Geometric Fidelity


_VOXEL_CONTRACT_SCRIPT = r"""
import json, math, sys
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import postprocess
import postprocess_repair as pr


def _extremos(obj):
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    return {
        "min_x": min(xs), "max_x": max(xs), "span_x": max(xs) - min(xs),
        "min_y": min(ys), "max_y": max(ys), "span_y": max(ys) - min(ys),
        "min_z": min(zs), "max_z": max(zs), "span_z": max(zs) - min(zs),
    }


def _construir_humanoide_com_protrusoes(nome: str, n_open_edges: int = 20):
    postprocess.limpar_cena()
    bm = bmesh.new()

    # Corpo humanoide fechado ~1.74m (Z in [0.0, 1.74], X in [-0.14, 0.14], Y in [-0.10, 0.10])
    ret_body = bmesh.ops.create_uvsphere(bm, u_segments=n_open_edges, v_segments=24, radius=1.0)
    for v in ret_body["verts"]:
        v.co.x *= 0.14
        v.co.y *= 0.10
        v.co.z = (v.co.z + 1.0) * 0.87

    if n_open_edges > 0:
        # Remove exatamente o polo inferior (n_open_edges triangulos -> loop aberto)
        bm.verts.ensure_lookup_table()
        v_polo = min(ret_body["verts"], key=lambda v: v.co.z)
        bmesh.ops.delete(bm, geom=[v_polo], context="VERTS")

    # Protrusoes finas de 5mm de raio (dedos/orelhas) firmemente conectadas ao tronco e estendendo spans X/Y
    protrusoes = [
        (0.16, Matrix.Translation((0.14, 0.0, 1.50)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")),
        (0.16, Matrix.Translation((-0.14, 0.0, 0.90)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")),
        (0.14, Matrix.Translation((0.0, 0.13, 1.20)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")),
        (0.14, Matrix.Translation((0.0, -0.13, 1.20)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")),
    ]
    for depth_p, xform in protrusoes:
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=True,
            segments=16,
            radius1=0.005,
            radius2=0.005,
            depth=depth_p,
            matrix=xform,
        )

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    mesh = bpy.data.meshes.new(nome)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


out = {}

# Case A: Organico True em malha ~1.74m com protrusoes de 5mm e loop aberto de ~20 arestas
obj_a = _construir_humanoide_com_protrusoes("case_a", n_open_edges=20)
topo_a_antes = pr._contar_topo_bm(obj_a, weld_dist=1.8e-5)
ext_a_antes = _extremos(obj_a)
ok_a = pr._remesh_voxel_preservando_partes(obj_a, eh_organico=True)
topo_a_depois = pr._contar_topo_bm(obj_a, weld_dist=1.8e-5)
winding_a = pr._tem_conflito_winding_bm(obj_a)
ext_a_depois = _extremos(obj_a)
out["case_a"] = {
    "ok": bool(ok_a),
    "topo_antes": list(topo_a_antes),
    "topo_depois": list(topo_a_depois),
    "winding_conflito": bool(winding_a),
    "ext_antes": ext_a_antes,
    "ext_depois": ext_a_depois,
    "n_polys": len(obj_a.data.polygons),
}

# Case B: eh_organico=False -> no-op estrito retornando False com geometria inalterada
obj_b = _construir_humanoide_com_protrusoes("case_b", n_open_edges=20)
verts_b_antes = [(round(v.co.x, 7), round(v.co.y, 7), round(v.co.z, 7)) for v in obj_b.data.vertices]
polys_b_antes = len(obj_b.data.polygons)
mesh_b_ptr_antes = obj_b.data.as_pointer()
ok_b = pr._remesh_voxel_preservando_partes(obj_b, eh_organico=False)
verts_b_depois = [(round(v.co.x, 7), round(v.co.y, 7), round(v.co.z, 7)) for v in obj_b.data.vertices]
out["case_b"] = {
    "ok": bool(ok_b),
    "same_ptr": obj_b.data.as_pointer() == mesh_b_ptr_antes,
    "same_verts": verts_b_antes == verts_b_depois,
    "polys_antes": polys_b_antes,
    "polys_depois": len(obj_b.data.polygons),
}

# Case C: Folha fina aberta (min(ext)/max(ext) < 0.08, 1.0 x 0.02 x 1.0)
postprocess.limpar_cena()
bm_c = bmesh.new()
bmesh.ops.create_grid(bm_c, x_segments=16, y_segments=16, size=0.5)
for v in bm_c.verts:
    # Rotaciona para plano XZ (1.0 x 0.02 x 1.0) com leve ondulacao em Y = 0.02m
    x0, y0 = v.co.x, v.co.y
    v.co.x = x0
    v.co.z = y0 + 0.5
    v.co.y = 0.01 * math.sin(math.pi * (x0 + 0.5))
mesh_c = bpy.data.meshes.new("case_c")
bm_c.to_mesh(mesh_c)
bm_c.free()
obj_c = bpy.data.objects.new("case_c", mesh_c)
bpy.context.collection.objects.link(obj_c)
ext_c_antes = _extremos(obj_c)
ok_c = pr._remesh_voxel_preservando_partes(obj_c, eh_organico=True)
topo_c_depois = pr._contar_topo_bm(obj_c, weld_dist=1.8e-5)
winding_c = pr._tem_conflito_winding_bm(obj_c)
ext_c_depois = _extremos(obj_c)
out["case_c"] = {
    "ok": bool(ok_c),
    "topo_depois": list(topo_c_depois),
    "winding_conflito": bool(winding_c),
    "ext_antes": ext_c_antes,
    "ext_depois": ext_c_depois,
    "n_polys": len(obj_c.data.polygons),
}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract1_voxel_shrinkwrap_geometric_fidelity(tmp_path: Path) -> None:
    report = _rodar_blender_script(tmp_path, _VOXEL_CONTRACT_SCRIPT, {})

    # Case A: ~1.74m mesh with 5mm-radius protrusions & ~20 open edges
    ca = report["case_a"]
    assert ca["ok"] is True
    assert ca["topo_antes"][2] >= 18
    assert ca["topo_depois"] == [0, 0, 0], f"Malha nao-manifold ou aberta apos remesh: {ca['topo_depois']}"
    assert ca["winding_conflito"] is False
    assert ca["n_polys"] > 0

    dz = abs(ca["ext_depois"]["span_z"] - ca["ext_antes"]["span_z"])
    dx = abs(ca["ext_depois"]["span_x"] - ca["ext_antes"]["span_x"])
    dy = abs(ca["ext_depois"]["span_y"] - ca["ext_antes"]["span_y"])
    assert dz < 0.0025, f"Encolhimento/inchaco Z excessivo: {dz:.5f} m"
    assert dx < 0.0025, f"Desvio X nas protrusoes 5mm: {dx:.5f} m"
    assert dy < 0.0025, f"Desvio Y nas protrusoes 5mm: {dy:.5f} m"

    # Case B: eh_organico=False strict no-op
    cb = report["case_b"]
    assert cb["ok"] is False
    assert cb["same_ptr"] is True
    assert cb["same_verts"] is True
    assert cb["polys_antes"] == cb["polys_depois"]

    # Case C: Ultra-thin open sheet (1.0 x 0.02 x 1.0) remains valid closed/non-collapsed manifold
    cc = report["case_c"]
    assert cc["ok"] is True
    assert cc["n_polys"] > 0
    assert cc["topo_depois"] == [0, 0, 0]
    assert cc["winding_conflito"] is False
    h_before = cc["ext_antes"]["span_z"]
    h_after = cc["ext_depois"]["span_z"]
    assert abs(h_after - h_before) <= 0.10 * h_before


# ------------------------------------------------------------------ 5. Residual Micro-Island Pruning


_REPARAR_MALHA_ISLANDS_SCRIPT = r"""
import json, sys
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import postprocess
import postprocess_repair as pr


def _contar_comps(obj):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return len(pr._componentes_faces_bm(bm))
    finally:
        bm.free()


def _criar_esfera_com_scrap(nome: str):
    postprocess.limpar_cena()
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=0.8)
    n_main = len(bm.faces)
    # Tiny detached 2-triangle open loop (< 0.5% of faces) with inverted normal
    v0 = bm.verts.new((2.5, 0.0, 0.0))
    v1 = bm.verts.new((2.52, 0.0, 0.0))
    v2 = bm.verts.new((2.51, 0.02, 0.0))
    v3 = bm.verts.new((2.51, -0.02, 0.0))
    bm.faces.new((v0, v2, v1))
    bm.faces.new((v0, v1, v3))
    mesh = bpy.data.meshes.new(nome)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.collection.objects.link(obj)
    return obj, n_main


out = {}

# Case A: Main closed sphere + tiny < 0.5% scrap open island -> scrap pruned
obj_a, n_main_a = _criar_esfera_com_scrap("island_case_a")
res_a = pr.reparar_malha(obj_a, permitir_bordas_abertas=False)
out["case_a"] = {
    "res": res_a, "n_main": n_main_a, "n_polys": len(obj_a.data.polygons),
    "comps": _contar_comps(obj_a), "topo": list(pr._contar_topo_bm(obj_a)),
}

# Case B: Two equal ~50%/50% closed spheres -> both preserved
postprocess.limpar_cena()
bm_b = bmesh.new()
bmesh.ops.create_icosphere(bm_b, subdivisions=3, radius=0.5, matrix=Matrix.Translation((-1.2, 0.0, 0.0)))
bmesh.ops.create_icosphere(bm_b, subdivisions=3, radius=0.5, matrix=Matrix.Translation((1.2, 0.0, 0.0)))
mesh_b = bpy.data.meshes.new("island_case_b")
bm_b.to_mesh(mesh_b)
bm_b.free()
obj_b = bpy.data.objects.new("island_case_b", mesh_b)
bpy.context.collection.objects.link(obj_b)
n_antes_b = len(obj_b.data.polygons)
res_b = pr.reparar_malha(obj_b, permitir_bordas_abertas=False)
out["case_b"] = {
    "res": res_b, "n_antes": n_antes_b, "n_polys": len(obj_b.data.polygons),
    "comps": _contar_comps(obj_b), "topo": list(pr._contar_topo_bm(obj_b)),
}

# Case C: permitir_bordas_abertas=True -> scrap open island is NOT deleted
obj_c, n_main_c = _criar_esfera_com_scrap("island_case_c")
n_antes_c = len(obj_c.data.polygons)
res_c = pr.reparar_malha(obj_c, permitir_bordas_abertas=True)
out["case_c"] = {
    "res": res_c, "n_antes": n_antes_c, "n_polys": len(obj_c.data.polygons),
    "comps": _contar_comps(obj_c),
}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract5_reparar_malha_residual_micro_island_pruning(tmp_path: Path) -> None:
    report = _rodar_blender_script(tmp_path, _REPARAR_MALHA_ISLANDS_SCRIPT, {})

    ca = report["case_a"]
    assert ca["comps"] == 1
    assert ca["n_polys"] == ca["n_main"]
    assert ca["topo"] == [0, 0, 0]
    assert ca["res"]["ilhas_removidas"] >= 1

    cb = report["case_b"]
    assert cb["comps"] == 2
    assert cb["n_polys"] == cb["n_antes"]
    assert cb["topo"] == [0, 0, 0]
    assert cb["res"]["ilhas_removidas"] == 0

    cc = report["case_c"]
    assert cc["comps"] == 2
    assert cc["n_polys"] == cc["n_antes"]
    assert cc["res"]["ilhas_removidas"] == 0


# ------------------------------------------------------------------ 6. Sibling concept_back.png Fallback


def test_contract6_sibling_concept_back_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = {"id": "hero.back.01", "tipo": "personagem_humanoide"}
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    front_png = src_dir / "concept_front.png"
    sibling_back = src_dir / "concept_back.png"
    Image.new("RGBA", (32, 32), (200, 120, 90, 255)).save(front_png)
    Image.new("RGBA", (32, 32), (60, 90, 190, 255)).save(sibling_back)

    # Case A: Gemini raises ForgeError (HTTP 402) and sibling concept_back.png exists
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (True, "ok"))
    monkeypatch.setattr(cloud_ai, "modelo_gemini_escolhido", lambda: "gemini-2.5-flash-image")

    def _raise_402(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ForgeError("FORGE-E-PROVIDER-RUN", "HTTP 402 payment required", 5)

    monkeypatch.setattr(concept_views_origem, "gerar_vista_traseira_de_origem", _raise_402)
    dst_a = tmp_path / "dst_a"
    res_a = concept_views_origem.anexar_vista_back_trellis(item, front_png, {"vistas": {"front": str(front_png)}}, dst_a, {})
    assert res_a["vistas"]["front"] == str(front_png)
    assert Path(res_a["vistas"]["back"]) == dst_a / "concept_back.png"
    assert (dst_a / "concept_back.png").read_bytes() == sibling_back.read_bytes()
    assert res_a["vista_back_textura_trellis"] is True
    assert res_a["vista_back_fallback_irmao"] is True

    # Case B: Gemini unavailable and sibling concept_back.png exists
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (False, "sem_chave"))
    dst_b = tmp_path / "dst_b"
    res_b = concept_views_origem.anexar_vista_back_trellis(item, front_png, None, dst_b, {})
    assert res_b["vistas"]["front"] == str(front_png)
    assert Path(res_b["vistas"]["back"]) == dst_b / "concept_back.png"
    assert (dst_b / "concept_back.png").is_file()
    assert res_b["vista_back_textura_trellis"] is True
    assert res_b["vista_back_fallback_irmao"] is True

    # Case C: Gemini raises ForgeError and NO sibling concept_back.png exists -> clean 1-view fallback
    src_c = tmp_path / "src_no_sibling"
    src_c.mkdir()
    front_c = src_c / "concept_front.png"
    Image.new("RGBA", (32, 32), (200, 120, 90, 255)).save(front_c)
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (True, "ok"))
    dst_c = tmp_path / "dst_c"
    res_c = concept_views_origem.anexar_vista_back_trellis(item, front_c, {"vistas": {"front": str(front_c)}}, dst_c, {})
    assert res_c["vistas"] == {"front": str(front_c)}
    assert "vista_back_textura_trellis" not in res_c
    assert "vista_back_fallback_irmao" not in res_c
