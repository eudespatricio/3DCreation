"""Testes comportamentais Red-phase (@pytest.mark.blender) no Blender 5.2 para Forge3D v0.9.15."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from forge3d import plan, post, profiles, qc_geom, qc_glb, qc_volumetria
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"
_RENDER_PREVIEW = RAIZ / "tools" / "render_preview.py"


def _exigir_blender() -> str:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


_P0_1_ESPUMA_SCRIPT = """
import json, math, sys, traceback
import bpy, bmesh

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_config, postprocess

def _open_edges(obj):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return sum(1 for e in bm.edges if len(e.link_faces) == 1)
    finally:
        bm.free()

def _comps_faces(obj):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        seen, comps = set(), 0
        for f0 in bm.faces:
            if f0.index in seen:
                continue
            comps += 1
            st = [f0]
            seen.add(f0.index)
            while st:
                f = st.pop()
                for e in f.edges:
                    for fn in e.link_faces:
                        if fn.index not in seen:
                            seen.add(fn.index)
                            st.append(fn)
        return comps
    finally:
        bm.free()

out = {}

# (a) Copo/concha concava fechada (cilindro r=1.0 com bolso fundo estreito r=0.18, 0 bordas abertas)
try:
    postprocess.limpar_cena()
    bm = bmesh.new()
    n_seg = 32
    # Perfil fechado no plano (r, z): centro fundo -> parede externa -> borda topo -> bolso fundo estreito -> centro bolso
    perfil = []
    for k in range(1, 14):
        perfil.append((1.0, 2.0 * k / 13.0))
    for k in range(1, 15):
        perfil.append((0.18, 2.0 - 1.8 * k / 14.0))
    aneis = []
    for r, z in perfil:
        anel = [bm.verts.new((r * math.cos(2.0 * math.pi * i / n_seg), r * math.sin(2.0 * math.pi * i / n_seg), z)) for i in range(n_seg)]
        aneis.append(anel)
    v_bot = bm.verts.new((0.0, 0.0, 0.0))
    v_in_bot = bm.verts.new((0.0, 0.0, 0.2))
    for i in range(n_seg):
        ni = (i + 1) % n_seg
        bm.faces.new((v_bot, aneis[0][ni], aneis[0][i]))
        bm.faces.new((v_in_bot, aneis[-1][i], aneis[-1][ni]))
    for r_idx in range(len(aneis) - 1):
        a0, a1 = aneis[r_idx], aneis[r_idx + 1]
        for i in range(n_seg):
            ni = (i + 1) % n_seg
            bm.faces.new((a0[i], a0[ni], a1[ni]))
            bm.faces.new((a0[i], a1[ni], a1[i]))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new("concha_concava")
    bm.to_mesh(me)
    bm.free()
    obj_a = bpy.data.objects.new("concha_concava", me)
    bpy.context.collection.objects.link(obj_a)

    open_before_a = _open_edges(obj_a)
    faces_before_a = len(obj_a.data.polygons)
    res_a = bake_pbr_config.remover_espuma_interna_malha(obj_a)
    out["case_a"] = {
        "ok": True,
        "open_before": int(open_before_a),
        "open_after": int(_open_edges(obj_a)),
        "faces_before": int(faces_before_a),
        "faces_after": len(obj_a.data.polygons),
        "res": res_a,
    }
except Exception:
    out["case_a"] = {"ok": False, "erro": traceback.format_exc()}

# (b) Esfera externa fechada + esfera interna concentrica desconectada (espuma)
try:
    postprocess.limpar_cena()
    bm_b = bmesh.new()
    bmesh.ops.create_uvsphere(bm_b, u_segments=24, v_segments=16, radius=1.0)
    bmesh.ops.create_uvsphere(bm_b, u_segments=16, v_segments=10, radius=0.4)
    bmesh.ops.triangulate(bm_b, faces=list(bm_b.faces))
    bm_b.normal_update()
    me_b = bpy.data.meshes.new("espuma_concentrica")
    bm_b.to_mesh(me_b)
    bm_b.free()
    obj_b = bpy.data.objects.new("espuma_concentrica", me_b)
    bpy.context.collection.objects.link(obj_b)

    open_before_b = _open_edges(obj_b)
    comps_before_b = _comps_faces(obj_b)
    faces_before_b = len(obj_b.data.polygons)
    res_b = bake_pbr_config.remover_espuma_interna_malha(obj_b)
    out["case_b"] = {
        "ok": True,
        "open_before": int(open_before_b),
        "open_after": int(_open_edges(obj_b)),
        "comps_before": int(comps_before_b),
        "comps_after": int(_comps_faces(obj_b)),
        "faces_before": int(faces_before_b),
        "faces_after": len(obj_b.data.polygons),
        "res": res_b,
    }
except Exception:
    out["case_b"] = {"ok": False, "erro": traceback.format_exc()}

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out))
"""


def _caixa_perfurada(nx: int = 16, ny: int = 16) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    buracos = {(2, 3), (6, 3), (10, 3), (4, 11), (10, 11)}
    vmap: dict[tuple[int, int, int], int] = {}
    verts: list[tuple[float, float, float]] = []

    def vid(ix: int, iy: int, iz: int) -> int:
        k = (ix, iy, iz)
        if k not in vmap:
            vmap[k] = len(verts)
            verts.append(((ix / nx) - 0.5, iy / ny, -0.5 if iz == 0 else 0.5))
        return vmap[k]

    tris: list[tuple[int, int, int]] = []
    for ix in range(nx):
        for iy in range(ny):
            if (ix, iy) in buracos:
                continue
            b00, b10, b11, b01 = vid(ix, iy, 0), vid(ix + 1, iy, 0), vid(ix + 1, iy + 1, 0), vid(ix, iy + 1, 0)
            t00, t10, t11, t01 = vid(ix, iy, 1), vid(ix + 1, iy, 1), vid(ix + 1, iy + 1, 1), vid(ix, iy + 1, 1)
            tris.extend(((b00, b01, b11), (b00, b11, b10), (t00, t11, t01), (t00, t10, t11)))
    borda = (
        [((ix, 0), (ix + 1, 0)) for ix in range(nx)]
        + [((nx, iy), (nx, iy + 1)) for iy in range(ny)]
        + [((ix + 1, ny), (ix, ny)) for ix in range(nx - 1, -1, -1)]
        + [((0, iy + 1), (0, iy)) for iy in range(ny - 1, -1, -1)]
    )
    for p0, p1 in borda:
        wb0, wb1, wt0, wt1 = vid(p0[0], p0[1], 0), vid(p1[0], p1[1], 0), vid(p0[0], p0[1], 1), vid(p1[0], p1[1], 1)
        tris.extend(((wb0, wb1, wt1), (wb0, wt1, wt0)))
    return verts, tris


@pytest.mark.blender
def test_p0_1_blender_espuma_interna_preserva_concavo_e_remove_esfera_interna(tmp_path: Path) -> None:
    blender = _exigir_blender()
    cfg_p, script_p, out_p = tmp_path / "cfg.json", tmp_path / "run_p01.py", tmp_path / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_p)}), encoding="utf-8")
    script_p.write_text(_P0_1_ESPUMA_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender P0-1 falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    dados = json.loads(out_p.read_text(encoding="utf-8"))

    ca = dados["case_a"]
    assert ca["ok"] is True, ca.get("erro")
    assert ca["open_before"] == 0 and ca["open_after"] == 0, ca

    cb = dados["case_b"]
    assert cb["ok"] is True, cb.get("erro")
    assert cb["open_before"] == 0 and cb["comps_before"] == 2
    assert cb["res"]["aplicado"] is True and cb["res"]["faces_removidas"] >= 200
    assert cb["open_after"] == 0 and cb["comps_after"] == 1


@pytest.mark.blender
def test_p0_2_blender_retry_voxel_solidify_recupera_malha_perfurada(tmp_path: Path) -> None:
    _exigir_blender()
    bruto, final = tmp_path / "bruto", tmp_path / "final"
    bruto.mkdir()
    final.mkdir()

    pos, tris = _caixa_perfurada()
    glb_raw = _glb_bytes(verts=pos, tris=tris, uvs=[(0.2, 0.2)] * len(pos))
    (bruto / "modelo.glb").write_bytes(glb_raw)
    (bruto / "modelo.json").write_text(
        json.dumps({"schema": "forge3d/bruto-arquivo@1", "arquivo": "modelo.glb", "origem_nome": "modelo.glb", "canonicalizar": False, "textura_px": 64, "pivos": {}}),
        encoding="utf-8",
    )

    item = {
        "id": "prop.perfurado.01", "tipo": "prop_estatico", "rota": "i23d",
        "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 5000,
        "colisao": "none", "lod": [100], "auto_rig": False, "tags": [],
    }
    topo_in = qc_geom.topologia(pos, tris)
    assert topo_in["bordas_abertas"] > 0
    bur_in = qc_volumetria.avaliar_buracos_silhueta_glb(pos, tris, item)
    assert bur_in["aprovado"] is False and "silhueta_buracos_internos" in bur_in["motivos"]

    perfil = profiles.carregar("godot4-aa")
    job = {
        "bruto_dir": str(bruto), "bruto_arquivo": "modelo.json",
        "saida_dir": str(final), "saida_resultado": str(final / "resultado.json"),
        "perfil": plan.perfil_resolvido(perfil), "item": item,
        "nome_base": item["id"], "nome_arquivo": f"{item['id']}.glb",
    }
    res = post.executar(
        job,
        env_extra={"FORGE3D_POST_RETRY": "1", "FORGE3D_SKIP_ESPUMA_INTERNA": "1", "FORGE3D_RETRY_VOXEL_SOLIDIFY": "1"},
    )
    assert res["ok"] is True

    gltf_out, bin_out = qc_glb.ler_glb_bin(final / f"{item['id']}.glb")
    pos_out, tris_out = qc_glb.malha(gltf_out, bin_out)
    topo_out = qc_geom.topologia(pos_out, tris_out)
    assert topo_out["bordas_abertas"] == 0 and topo_out["boundary_loops"] == 0
    bur_out = qc_volumetria.avaliar_buracos_silhueta_glb(pos_out, tris_out, item)
    assert bur_out["aprovado"] is True and bur_out["max_interior_hole_count"] == 0


@pytest.mark.blender
def test_p1_6_blender_render_preview_all_gera_orientacao_3v(tmp_path: Path) -> None:
    blender = _exigir_blender()
    glb = tmp_path / "cubo.glb"
    glb.write_bytes(_glb_bytes())
    saida = tmp_path / "prev"

    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(_RENDER_PREVIEW), "--", str(glb), str(saida), "--render-all", "--size", "160", "--samples", "4"],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"render_preview --render-all falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"

    img_3v = tmp_path / "prev_orientacao_3v.png"
    assert img_3v.is_file(), f"esperado {img_3v.name} em {tmp_path}"
    with Image.open(img_3v) as im:
        w, h = im.size
        assert w > h, f"orientacao_3v precisa ter 3 vistas lado a lado (w={w}, h={h})"
        rgb = im.convert("RGB")
        arrow_px = sum(1 for r, g, b in rgb.getdata() if r >= 135 and r > b + 45 and r >= g)
        assert arrow_px > 0, "nenhum pixel vermelho/laranja de seta de orientacao detectado"
