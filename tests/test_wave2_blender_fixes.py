"""Testes comportamentais independentes (@pytest.mark.blender, Wave 2 Red-phase) no Blender 5.2."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


def _exigir_blender() -> str:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


_WAVE2_BLENDER_SCRIPT = """
import inspect, json, math, os, sys, traceback
import bpy, bmesh
from mathutils import Vector

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import postprocess, postprocess_normals_uv, postprocess_repair, postprocess_uv_boost

out = {}

def _topo_counts(obj):
    raw = postprocess_repair._contar_topo_bm(obj)
    if isinstance(raw, dict):
        return (int(raw["nm_edges"]), int(raw["nm_verts"]), int(raw["bordas_abertas"]))
    return (int(raw[0]), int(raw[1]), int(raw[2]))

def _aabb_e_comps(obj):
    fn = postprocess_repair._aabb_fill_e_comps_bm
    params = list(inspect.signature(fn).parameters.keys())
    if params and params[0] == "obj":
        return fn(obj)
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return fn(bm)
    finally:
        bm.free()

def _new_obj(nome, bm):
    me = bpy.data.meshes.new(nome)
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()
    return obj

def _add_box(bm, sx, sy, z0, z1, cuts=0):
    cz = 0.5 * (z0 + z1)
    ret = bmesh.ops.create_cube(bm, size=1.0)
    verts = ret["verts"]
    for v in verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z = cz + v.co.z * (z1 - z0)
    if cuts > 0:
        edges = [e for e in bm.edges if all(v in verts for v in e.verts)]
        bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)

# ==============================================================================
# TEST A: reparar_malha + _contar_topo_bm + _aabb_fill_e_comps_bm
# ==============================================================================
try:
    postprocess.limpar_cena()
    bm_c = bmesh.new()
    bmesh.ops.create_cube(bm_c, size=1.0)
    bmesh.ops.triangulate(bm_c, faces=list(bm_c.faces))
    obj_c = _new_obj("cubo_unit", bm_c)
    fill_cube, comps_cube = _aabb_e_comps(obj_c)

    bm_s = bmesh.new()
    bmesh.ops.create_uvsphere(bm_s, u_segments=16, v_segments=10, radius=0.5)
    bmesh.ops.triangulate(bm_s, faces=list(bm_s.faces))
    bm_s.faces.ensure_lookup_table()
    # Perfura 4 faces + adiciona face degenerada (sliver) + aba T-edge nao-manifold
    del_faces = [bm_s.faces[i] for i in (4, 5, 6, 7)]
    bmesh.ops.delete(bm_s, geom=del_faces, context="FACES")
    bm_s.edges.ensure_lookup_table()
    bm_s.verts.ensure_lookup_table()
    e_t = next(e for e in bm_s.edges if len(e.link_faces) == 2)
    v_ext = bm_s.verts.new((0.0, 0.0, 0.9))
    bm_s.faces.new((e_t.verts[0], e_t.verts[1], v_ext))
    v_d1 = bm_s.verts.new((0.0, 0.0, 0.5))
    v_d2 = bm_s.verts.new((1e-8, 0.0, 0.5))
    v_d3 = bm_s.verts.new((0.0, 1e-8, 0.5))
    bm_s.faces.new((v_d1, v_d2, v_d3))
    obj_s = _new_obj("esfera_defeitos", bm_s)

    antes_topo = _topo_counts(obj_s)
    rep_res = postprocess_repair.reparar_malha(obj_s)
    depois_topo = _topo_counts(obj_s)
    out["test_a"] = {
        "ok": True,
        "fill_cube": float(fill_cube),
        "comps_cube": int(comps_cube),
        "antes_topo": antes_topo,
        "depois_topo": depois_topo,
        "faces_depois": len(obj_s.data.polygons),
        "rep_res": rep_res,
    }
except Exception:
    out["test_a"] = {"ok": False, "erro": traceback.format_exc()}

# ==============================================================================
# TEST B: voxel preserve volume on perforated ellipsoid, solidify on flat sheet, shrinkage reject
# ==============================================================================
try:
    postprocess.limpar_cena()
    # 1) Elipsoide perfurado com volume solido (depth_ratio >= 0.08, bo > 0)
    bm_el = bmesh.new()
    bmesh.ops.create_uvsphere(bm_el, u_segments=20, v_segments=12, radius=0.5)
    for v in bm_el.verts:
        v.co.x *= 0.9
        v.co.y *= 0.9
        v.co.z *= 1.1
    bmesh.ops.triangulate(bm_el, faces=list(bm_el.faces))
    bm_el.faces.ensure_lookup_table()
    bmesh.ops.delete(bm_el, geom=[bm_el.faces[10], bm_el.faces[11], bm_el.faces[12]], context="FACES")
    obj_el = _new_obj("elipsoide_perfurado", bm_el)
    ret_el = postprocess_repair._remesh_voxel_preservando_partes(obj_el, eh_organico=True)
    topo_el = _topo_counts(obj_el)
    fill_el, comps_el = _aabb_e_comps(obj_el)

    # 2) Folha plana genuina (dz == 0 < 0.08, bo > 0) -> recebe SOLIDIFY e fecha
    bm_sh = bmesh.new()
    bmesh.ops.create_grid(bm_sh, x_segments=6, y_segments=6, size=0.5)
    bmesh.ops.triangulate(bm_sh, faces=list(bm_sh.faces))
    obj_sh = _new_obj("folha_plana", bm_sh)
    ret_sh = postprocess_repair._remesh_voxel_preservando_partes(obj_sh, eh_organico=True)
    topo_sh = _topo_counts(obj_sh)
    zs_sh = [v.co.z for v in obj_sh.data.vertices]
    dz_sh = (max(zs_sh) - min(zs_sh)) if zs_sh else 0.0

    # 3) Rejeicao por queda de aabb_fill > 40% mantendo extents (hollowing)
    bm_hk = bmesh.new()
    _add_box(bm_hk, 1.0, 1.0, 0.0, 1.0, cuts=2)
    bmesh.ops.triangulate(bm_hk, faces=list(bm_hk.faces))
    obj_hk = _new_obj("cubo_oco_guard", bm_hk)
    orig_faces_hk = len(obj_hk.data.polygons)
    orig_fill_hk, _ = _aabb_e_comps(obj_hk)

    orig_rodar = postprocess_repair._rodar_tentativa_voxel
    def _fake_hollow_voxel(alvo, _sw, _vs):
        bm_f = bmesh.new()
        _add_box(bm_f, 1.0, 1.0, 0.0, 0.04, cuts=0)
        _add_box(bm_f, 0.04, 0.04, 0.0, 1.0, cuts=0)
        bmesh.ops.triangulate(bm_f, faces=list(bm_f.faces))
        bm_f.to_mesh(alvo.data)
        bm_f.free()
        alvo.data.update()

    postprocess_repair._rodar_tentativa_voxel = _fake_hollow_voxel
    try:
        ret_hk = postprocess_repair._remesh_voxel_preservando_partes(obj_hk, eh_organico=True)
    finally:
        postprocess_repair._rodar_tentativa_voxel = orig_rodar
    final_fill_hk, _ = _aabb_e_comps(obj_hk)

    out["test_b"] = {
        "ok": True,
        "ret_el": bool(ret_el), "topo_el": topo_el, "fill_el": float(fill_el), "comps_el": int(comps_el),
        "ret_sh": bool(ret_sh), "topo_sh": topo_sh, "dz_sh": float(dz_sh),
        "ret_hk": bool(ret_hk), "orig_faces_hk": int(orig_faces_hk),
        "final_faces_hk": len(obj_hk.data.polygons),
        "orig_fill_hk": float(orig_fill_hk), "final_fill_hk": float(final_fill_hk),
    }
except Exception:
    out["test_b"] = {"ok": False, "erro": traceback.format_exc()}

# ==============================================================================
# TEST C: retopologizar_quadriflow hard-surface on perforated cube
# ==============================================================================
try:
    postprocess.limpar_cena()
    bm_q = bmesh.new()
    _add_box(bm_q, 1.0, 1.0, 0.0, 1.0, cuts=5)
    bmesh.ops.triangulate(bm_q, faces=list(bm_q.faces))
    bm_q.faces.ensure_lookup_table()
    bmesh.ops.delete(bm_q, geom=[bm_q.faces[0], bm_q.faces[1]], context="FACES")
    obj_q = _new_obj("cubo_perfurado_qf", bm_q)
    orig_faces_q = len(obj_q.data.polygons)
    orig_verts_q = len(obj_q.data.vertices)
    ret_q = postprocess.retopologizar_quadriflow(
        obj_q, 1200, eh_organico=False, forcar_hard_surface=True
    )
    topo_q = _topo_counts(obj_q)
    tris_q = postprocess.malha_triangulada(obj_q)
    out["test_c"] = {
        "ok": True,
        "ret_q": bool(ret_q),
        "topo_q": topo_q,
        "tris_q": int(tris_q),
        "orig_faces_q": int(orig_faces_q),
        "orig_verts_q": int(orig_verts_q),
        "final_faces_q": len(obj_q.data.polygons),
        "final_verts_q": len(obj_q.data.vertices),
    }
except Exception:
    out["test_c"] = {"ok": False, "erro": traceback.format_exc()}

# ==============================================================================
# TEST D: desdobrar_uv head boost gating + strict overlap escalation
# ==============================================================================
try:
    postprocess.limpar_cena()
    def _medir_razao_uv(nome, tipo_item):
        bm_u = bmesh.new()
        _add_box(bm_u, 1.0, 1.0, 0.0, 2.2, cuts=6)
        _add_box(bm_u, 0.45, 0.45, 2.2, 3.0, cuts=5)
        bmesh.ops.triangulate(bm_u, faces=list(bm_u.faces))
        ob = _new_obj(nome, bm_u)
        postprocess_normals_uv.desdobrar_uv(ob, eh_organico=True, tipo_item=tipo_item)
        bm_m = bmesh.new()
        bm_m.from_mesh(ob.data)
        uvl = bm_m.loops.layers.uv.active
        uv_top = a3_top = uv_mid = a3_mid = 0.0
        for f in bm_m.faces:
            if abs(f.normal.z) > 0.5:
                continue
            cz = f.calc_center_median().z
            a3 = max(1e-9, float(f.calc_area()))
            uvs = [lp[uvl].uv for lp in f.loops]
            auv = 0.5 * abs((uvs[1].x - uvs[0].x) * (uvs[2].y - uvs[0].y) - (uvs[2].x - uvs[0].x) * (uvs[1].y - uvs[0].y)) if len(uvs) == 3 else 0.0
            if cz >= 2.40:
                uv_top += auv
                a3_top += a3
            elif 0.60 <= cz <= 1.80:
                uv_mid += auv
                a3_mid += a3
        bm_m.free()
        return (uv_top / max(1e-9, a3_top)) / max(1e-12, uv_mid / max(1e-9, a3_mid))

    r_prop = _medir_razao_uv("uv_prop", "prop_estatico")
    r_hum = _medir_razao_uv("uv_hum", "personagem_humanoide")
    r_none = _medir_razao_uv("uv_none", None)

    # Prop complexo + FORGE3D_UV_FALLBACK_STRICT=1 garante tem_uv_sobreposta(obj) == False
    bm_ov = bmesh.new()
    for k in range(12):
        _add_box(bm_ov, 0.8 - 0.04 * k, 0.15, 0.1 * k, 0.1 * k + 0.09, cuts=2)
    bmesh.ops.triangulate(bm_ov, faces=list(bm_ov.faces))
    obj_ov = _new_obj("prop_uv_strict", bm_ov)

    os.environ["FORGE3D_UV_FALLBACK_STRICT"] = "1"
    postprocess.desdobrar_uv(obj_ov, eh_organico=False, tipo_item="prop_estatico")
    uv_ov_strict = postprocess_uv_boost.tem_uv_sobreposta(obj_ov)

    out["test_d"] = {
        "ok": True,
        "r_prop": float(r_prop),
        "r_hum": float(r_hum),
        "r_none": float(r_none),
        "uv_ov_strict": bool(uv_ov_strict),
    }
except Exception:
    out["test_d"] = {"ok": False, "erro": traceback.format_exc()}

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out))
"""


@pytest.fixture(scope="module")
def _dados_blender_wave2(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    pasta = tmp_path_factory.mktemp("wave2_blender")
    mp = pytest.MonkeyPatch()
    mp.setenv("FORGE3D_HOME", str(pasta / "forge_home"))
    mp.setenv("FORGE3D_CONFIG", str(pasta / "forge_cfg"))
    config.adicionar(pasta)
    try:
        cfg_path, script_path, out_json = pasta / "cfg.json", pasta / "run_wave2.py", pasta / "out.json"
        cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
        script_path.write_text(_WAVE2_BLENDER_SCRIPT, encoding="utf-8")
        proc = subprocess.run(
            [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
            capture_output=True, text=True, timeout=180,
        )
        assert proc.returncode == 0, f"Blender Wave 2 falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
        return json.loads(out_json.read_text(encoding="utf-8"))
    finally:
        mp.undo()


@pytest.mark.blender
def test_wave2_a_reparar_malha_zero_pinch_t_edge_bordas_e_helpers(_dados_blender_wave2: dict[str, Any]) -> None:
    ta = _dados_blender_wave2["test_a"]
    assert ta["ok"] is True, ta.get("erro")
    assert ta["fill_cube"] == pytest.approx(1.0, abs=0.05) and ta["comps_cube"] == 1
    assert max(ta["antes_topo"]) > 0
    assert tuple(ta["depois_topo"]) == (0, 0, 0), f"Topologia residual apos reparar_malha: {ta}"
    assert ta["faces_depois"] >= 100


@pytest.mark.blender
def test_wave2_b_voxel_fecha_elipsoide_solidify_folha_plana_e_guarda_encolhimento(
    _dados_blender_wave2: dict[str, Any],
) -> None:
    tb = _dados_blender_wave2["test_b"]
    assert tb["ok"] is True, tb.get("erro")
    assert tb["ret_el"] is True and tuple(tb["topo_el"]) == (0, 0, 0), tb
    assert tb["fill_el"] >= 0.35, f"Elipsoide perfurado foi ocado pelo SOLIDIFY: fill={tb['fill_el']}"
    assert tb["ret_sh"] is True and tuple(tb["topo_sh"]) == (0, 0, 0), tb
    assert tb["dz_sh"] > 0.005, f"Folha plana nao recebeu espessura SOLIDIFY: dz={tb['dz_sh']}"
    assert tb["ret_hk"] is False, f"Queda >40% de aabb_fill deveria rejeitar voxel: {tb}"
    assert tb["final_faces_hk"] == tb["orig_faces_hk"]
    assert tb["final_fill_hk"] == pytest.approx(tb["orig_fill_hk"], abs=0.02)


@pytest.mark.blender
def test_wave2_c_quadriflow_hard_surface_cubo_perfurado_valido_ou_restaura(
    _dados_blender_wave2: dict[str, Any],
) -> None:
    tc = _dados_blender_wave2["test_c"]
    assert tc["ok"] is True, tc.get("erro")
    if tc["ret_q"]:
        assert tuple(tc["topo_q"]) == (0, 0, 0) and tc["tris_q"] <= int(1.25 * 1200), tc
    else:
        assert (tc["final_faces_q"], tc["final_verts_q"]) == (tc["orig_faces_q"], tc["orig_verts_q"])


@pytest.mark.blender
def test_wave2_d_desdobrar_uv_gating_prop_vs_humanoide_e_strict_overlap(
    _dados_blender_wave2: dict[str, Any],
) -> None:
    td = _dados_blender_wave2["test_d"]
    assert td["ok"] is True, td.get("erro")
    assert td["r_prop"] == pytest.approx(1.0, abs=0.22), td
    assert td["r_hum"] > td["r_prop"] * 1.25 and td["r_none"] > td["r_prop"] * 1.25, td
    assert td["uv_ov_strict"] is False, td
