"""Independent behavioral Blender 5.2 tests for D1 botas Smart-Fit sole/cavity fixes."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_geom, qc_geom_extra, qc_uv

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


_BOTAS_D1_SCRIPT = r"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
CFG = json.loads(Path(sys.argv[-2]).read_text(encoding="utf-8"))
sys.path.insert(0, CFG["blender_dir"])
import autorig, postprocess, postprocess_repair, smart_fit_armadura

def _build_body(glb_path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm = bmesh.new()
    def _box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1)
        q = (p1 - p0).normalized().to_track_quat("Z", "Y")
        mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.32,.20,.18)), ((0,0,1.25),(.34,.20,.45)), ((0,0,1.62),(.18,.20,.22))):
        _box(c, sz)
    for s in (1.0, -1.0):
        _seg((s*.14, 0, .86), (s*.16, 0, .44), .11, .11)
        _seg((s*.16, 0, .46), (s*.16, 0, .06), .09, .09)
        _box((s*.16, .045, .038), (.095, .20, .076))
    me = bpy.data.meshes.new("CorpoBotas")
    bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBotas", me)
    bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VW", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.025
    bpy.ops.object.modifier_apply(modifier=mod.name)
    postprocess_repair.reparar_malha(corpo)
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    return corpo, rig

def _add_boot_pair(mode):
    bm = bmesh.new()
    n_seg, n_z = (10, 8) if mode == "simple" else ((36, 8) if mode == "uv_seamed_36" else (18, 8))
    seam_verts = set()
    uv_lay = bm.loops.layers.uv.new("UVMap") if mode == "uv_seamed_36" else None
    for sx in (-0.16, 0.16):
        rx_o, ry_o = (0.046, 0.088) if mode == "tight_sole" else (0.086, 0.132)
        ro_rings, ri_rings = [], []
        for iz in range(n_z + 1):
            t = iz / float(n_z)
            z = 0.38 * t
            cy = 0.045 * (1.0 - t)
            sc = 1.0 - 0.15 * t
            ro = [bm.verts.new((sx + rx_o * sc * math.cos(2 * math.pi * i / n_seg), cy + ry_o * sc * math.sin(2 * math.pi * i / n_seg), z)) for i in range(n_seg)]
            ro_rings.append(ro)
            seam_verts.add(ro[0])
            if mode in ("diaphragm", "uv_seamed_36") and iz >= 1:
                ri = [bm.verts.new((sx + (rx_o - 0.014) * sc * math.cos(2 * math.pi * i / n_seg), cy + (ry_o - 0.014) * sc * math.sin(2 * math.pi * i / n_seg), z)) for i in range(n_seg)]
                ri_rings.append(ri)
        for iz in range(n_z):
            for i in range(n_seg):
                j = (i + 1) % n_seg
                bm.faces.new((ro_rings[iz][i], ro_rings[iz][j], ro_rings[iz + 1][j], ro_rings[iz + 1][i]))
        if mode in ("diaphragm", "uv_seamed_36"):
            for iz in range(len(ri_rings) - 1):
                for i in range(n_seg):
                    j = (i + 1) % n_seg
                    bm.faces.new((ri_rings[iz][j], ri_rings[iz][i], ri_rings[iz + 1][i], ri_rings[iz + 1][j]))
            for i in range(n_seg):
                j = (i + 1) % n_seg
                bm.faces.new((ro_rings[-1][i], ro_rings[-1][j], ri_rings[-1][j], ri_rings[-1][i]))
            c_bot = bm.verts.new((sx, 0.045, 0.0))
            c_in = bm.verts.new((sx, 0.045 - 0.01, 0.048))
            c_dia = bm.verts.new((sx, 0.018, 0.24))
            dia_ring = ri_rings[4]
            for i in range(n_seg):
                j = (i + 1) % n_seg
                bm.faces.new((ro_rings[0][j], ro_rings[0][i], c_bot))
                bm.faces.new((ri_rings[0][i], ri_rings[0][j], c_in))
                bm.faces.new((dia_ring[i], dia_ring[j], c_dia))
        else:
            if mode == "tight_sole":
                sole_in = [bm.verts.new((sx + 0.55 * rx_o * math.cos(2 * math.pi * i / n_seg), 0.045 + 0.55 * ry_o * math.sin(2 * math.pi * i / n_seg), 0.0)) for i in range(n_seg)]
                c_bot = bm.verts.new((sx, 0.045, 0.0))
                for i in range(n_seg):
                    j = (i + 1) % n_seg
                    bm.faces.new((ro_rings[0][j], ro_rings[0][i], sole_in[i], sole_in[j]))
                    bm.faces.new((sole_in[j], sole_in[i], c_bot))
            else:
                c_bot = bm.verts.new((sx, 0.045, 0.0))
                for i in range(n_seg):
                    j = (i + 1) % n_seg
                    bm.faces.new((ro_rings[0][j], ro_rings[0][i], c_bot))
            c_top = bm.verts.new((sx, 0.0, 0.38))
            for i in range(n_seg):
                j = (i + 1) % n_seg
                bm.faces.new((ro_rings[-1][i], ro_rings[-1][j], c_top))
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    if uv_lay is not None:
        seam_edges = [e for e in bm.edges if e.verts[0] in seam_verts and e.verts[1] in seam_verts]
        if seam_edges:
            bmesh.ops.split_edges(bm, edges=seam_edges)
        for idx_f, f in enumerate(bm.faces):
            u0 = 0.05 + (idx_f % 52) * 0.016
            v0 = 0.05 + (idx_f // 52) * 0.016
            for k, lp in enumerate(f.loops):
                lp[uv_lay].uv = (u0 + (0.012 if k == 1 else 0.0), v0 + (0.012 if k == 2 else 0.0))
    me = bpy.data.meshes.new(f"Botas_{mode}")
    bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(f"Botas_{mode}", me)
    bpy.context.collection.objects.link(obj)
    if mode == "uv_seamed_36":
        mat = bpy.data.materials.new("BotasUVMat"); mat.use_nodes = True
        img = bpy.data.images.new("BotasUVTex", width=64, height=64); img.pixels[:] = [0.35, 0.30, 0.28, 1.0] * (64 * 64)
        tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
        mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
        me.materials.append(mat)
    return obj

corpo_glb = CFG["corpo_glb"]
_build_body(corpo_glb)
out = {}
for mode, glb_out in CFG["cases"].items():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=corpo_glb)
    rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
    corpo = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    peca = _add_boot_pair(mode)
    bpy.context.view_layer.update()
    f_before = len(peca.data.polygons)
    res = smart_fit_armadura.posicionar_botas_anatomico(peca, corpo, rig_obj=rig, folga_m=0.008)
    f_after = len(peca.data.polygons)
    fmt = "AUTO" if mode == "uv_seamed_36" else "NONE"
    postprocess.exportar(glb_out, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format=fmt)
    out[mode] = {"res": res, "f_before": f_before, "f_after": f_after, "glb": glb_out}
Path(sys.argv[-1]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.fixture(scope="module")
def _botas_d1_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _blender_bin()
    pasta = tmp_path_factory.mktemp("botas_d1")
    cases = {m: str(pasta / f"botas_{m}.glb") for m in ("diaphragm", "tight_sole", "simple", "uv_seamed_36")}
    cfg_p, script_p, out_p = pasta / "cfg.json", pasta / "run_botas.py", pasta / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "corpo_glb": str(pasta / "corpo.glb"), "cases": cases}), encoding="utf-8")
    script_p.write_text(_BOTAS_D1_SCRIPT, encoding="utf-8")
    proc = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p), str(out_p)], cwd=str(RAIZ), capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender botas D1 falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_p.read_text(encoding="utf-8"))


@pytest.mark.blender
def test_botas_d1_mid_shaft_diaphragm_and_cavity_watertight_removal(_botas_d1_bundle: dict[str, Any]) -> None:
    d = _botas_d1_bundle["diaphragm"]
    res = d["res"]
    assert res["aplicado"] is True and res["casca_limpa"] is True and d["f_after"] < d["f_before"]
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0 and res["signed_dist_min_m"] >= 0.006
    assert qc_geom.avaliar_smart_fit_colisao({"smart_fit": {"posicionar_botas": res}})["aprovado"] is True
    g, b = qc.ler_glb_bin(Path(d["glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0
    assert topo["island_count"] == 2 and topo["genus"] == 0
    assert "z_fighting_severo" not in qc_geom_extra.auditar_malha_extra(g, b)["avisos"]


@pytest.mark.blender
def test_botas_d1_sole_clearance_and_no_floor_z_crush(_botas_d1_bundle: dict[str, Any]) -> None:
    d = _botas_d1_bundle["tight_sole"]
    res = d["res"]
    assert res["aplicado"] is True and res["casca_limpa"] is True
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0
    assert qc_geom.avaliar_smart_fit_colisao({"smart_fit": {"posicionar_botas": res}})["aprovado"] is True
    g, b = qc.ler_glb_bin(Path(d["glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0
    extra = qc_geom_extra.auditar_malha_extra(g, b)
    assert extra["z_fighting"]["pares_mesmo_sentido"] / max(1, topo["triangulos"]) < 0.05 and "z_fighting_severo" not in extra["avisos"]


@pytest.mark.blender
def test_botas_d1_simple_closed_boot_loft_non_regression(_botas_d1_bundle: dict[str, Any]) -> None:
    d = _botas_d1_bundle["simple"]
    res = d["res"]
    assert res["aplicado"] is True and res["casca_limpa"] is False
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0
    topo = qc_geom.topologia(*qc.ler_glb_bin(Path(d["glb"])))
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0


@pytest.mark.blender
def test_botas_d1_uv_seamed_large_hole_closing_and_no_g3_overlap(_botas_d1_bundle: dict[str, Any]) -> None:
    d = _botas_d1_bundle["uv_seamed_36"]
    res = d["res"]
    assert res["aplicado"] is True and res["casca_limpa"] is True
    assert res["colisoes_tri"] == 0 and res["penetracoes_verts"] == 0
    g, b = qc.ler_glb_bin(Path(d["glb"]))
    topo = qc_geom.topologia(g, b)
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0
    assert topo["boundary_loops"] == 0 and topo["island_count"] == 2 and topo["genus"] == 0
    uv_s = qc_uv._uv_status(g, b)
    assert uv_s["total_uv"] > 0 and uv_s["uv_sobreposta"] == 0 and uv_s["uv_colapsada"] == 0
    assert uv_s["fora_intervalo"] == 0 and uv_s["densidade_extrema"] == 0
