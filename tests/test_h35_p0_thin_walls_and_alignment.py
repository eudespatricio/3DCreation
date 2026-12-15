"""Independent behavioral contract tests for H3.5 P0-1 (thin walls) and P0-2 (alinhamento_textura)."""

from __future__ import annotations

import importlib.util
import inspect
import json
import struct
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d import canonical, config, pipeline, post, spec, spec_canon
from forge3d.cli.main import main
from forge3d.errors import EXIT_SPEC, ForgeError
from forge3d.providers import mesh_trellis
from forge3d.qc_geom_extra import (
    LIMIAR_PAREDE_FINA_M, LIMIAR_PAREDES_FINAS_FRAC, LIMIAR_PAREDES_FINAS_MIN_FACES,
    auditar_malha_extra, detectar_paredes_finas,
)

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"


@pytest.fixture()
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


def _pack_glb(gltf: dict[str, Any], bin_data: bytes) -> bytes:
    bin_chunk = bin_data + b"\x00" * ((-len(bin_data)) % 4)
    doc = {**gltf, "asset": gltf.get("asset", {"version": "2.0"})}
    if bin_chunk:
        doc["buffers"] = [{"byteLength": len(bin_chunk)}]
    json_raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    json_chunk = json_raw + b" " * ((-len(json_raw)) % 4)
    total = 12 + 8 + len(json_chunk) + (8 + len(bin_chunk) if bin_chunk else 0)
    out = bytearray(struct.pack("<IIIII", 0x46546C67, 2, total, len(json_chunk), 0x4E4F534A))
    out.extend(json_chunk)
    if bin_chunk:
        out.extend(struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk)
    return bytes(out)


def _glb_minimo(posicoes: list[tuple[float, float, float]], triangulos: list[tuple[int, int, int]]) -> tuple[dict[str, Any], bytes]:
    buf, bvs, accs = bytearray(), [], []

    def _add_acc(payload: bytes, comp: int, typ: str, count: int, mn=None, mx=None) -> int:
        buf.extend(b"\x00" * ((-len(buf)) % 4))
        off = len(buf)
        buf.extend(payload)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(payload)})
        acc: dict[str, Any] = {"bufferView": len(bvs) - 1, "componentType": comp, "count": count, "type": typ}
        if mn is not None and mx is not None:
            acc["min"], acc["max"] = mn, mx
        accs.append(acc)
        return len(accs) - 1

    mn, mx = [min(p[d] for p in posicoes) for d in range(3)], [max(p[d] for p in posicoes) for d in range(3)]
    pos_acc = _add_acc(b"".join(struct.pack("<fff", *p) for p in posicoes), 5126, "VEC3", len(posicoes), mn, mx)
    uv_acc = _add_acc(b"".join(struct.pack("<ff", (i % 2) * 1.0, (i // 2 % 2) * 1.0) for i in range(len(posicoes))), 5126, "VEC2", len(posicoes))
    idx_flat = [i for tri in triangulos for i in tri]
    idx_acc = _add_acc(b"".join(struct.pack("<I", i) for i in idx_flat), 5125, "SCALAR", len(idx_flat))
    return {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "MeshNode", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": pos_acc, "TEXCOORD_0": uv_acc}, "indices": idx_acc, "material": 0}]}],
        "materials": [{"name": "Mat0", "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.65}}],
        "accessors": accs, "bufferViews": bvs, "buffers": [{"byteLength": len(buf)}],
    }, bytes(buf)


def _caixa_subdividida(sx: float, sy: float, sz: float, *, nx: int = 1, ny: int = 1, nz: int = 1) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Closed manifold box centered at origin with outward normals and subdivided XY grids."""
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    pos_idx: dict[tuple[float, float, float], int] = {}
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []

    def _vid(x: float, y: float, z: float) -> int:
        k = (round(x, 7), round(y, 7), round(z, 7))
        if (idx := pos_idx.get(k)) is None:
            idx = len(verts)
            pos_idx[k] = idx
            verts.append((float(x), float(y), float(z)))
        return idx

    def _quad(a: int, b: int, c: int, d: int) -> None:
        tris.extend(((a, b, c), (a, c, d)))

    xs = [-hx + sx * (i / float(nx)) for i in range(nx + 1)]
    ys = [-hy + sy * (j / float(ny)) for j in range(ny + 1)]
    zs = [-hz + sz * (k / float(nz)) for k in range(nz + 1)]
    for j in range(ny):
        for i in range(nx):
            _quad(_vid(xs[i], ys[j], hz), _vid(xs[i + 1], ys[j], hz), _vid(xs[i + 1], ys[j + 1], hz), _vid(xs[i], ys[j + 1], hz))
            _quad(_vid(xs[i], ys[j], -hz), _vid(xs[i], ys[j + 1], -hz), _vid(xs[i + 1], ys[j + 1], -hz), _vid(xs[i + 1], ys[j], -hz))
    for k in range(nz):
        for i in range(nx):
            _quad(_vid(xs[i], hy, zs[k]), _vid(xs[i], hy, zs[k + 1]), _vid(xs[i + 1], hy, zs[k + 1]), _vid(xs[i + 1], hy, zs[k]))
            _quad(_vid(xs[i], -hy, zs[k]), _vid(xs[i + 1], -hy, zs[k]), _vid(xs[i + 1], -hy, zs[k + 1]), _vid(xs[i], -hy, zs[k + 1]))
        for j in range(ny):
            _quad(_vid(hx, ys[j], zs[k]), _vid(hx, ys[j + 1], zs[k]), _vid(hx, ys[j + 1], zs[k + 1]), _vid(hx, ys[j], zs[k + 1]))
            _quad(_vid(-hx, ys[j], zs[k]), _vid(-hx, ys[j], zs[k + 1]), _vid(-hx, ys[j + 1], zs[k + 1]), _vid(-hx, ys[j + 1], zs[k]))
    return verts, tris


# ------------------------------------------------------------------ P0-1: thin walls


def test_p0_1_constantes_vazio_e_max_tris() -> None:
    import forge3d.qc_geom_extra as qge

    assert LIMIAR_PAREDE_FINA_M == pytest.approx(0.002)
    assert LIMIAR_PAREDES_FINAS_FRAC == pytest.approx(0.20)
    assert LIMIAR_PAREDES_FINAS_MIN_FACES == 8
    for sym in ("LIMIAR_PAREDE_FINA_M", "LIMIAR_PAREDES_FINAS_FRAC", "LIMIAR_PAREDES_FINAS_MIN_FACES", "detectar_paredes_finas"):
        assert sym in qge.__all__

    vazio = detectar_paredes_finas([], [])
    assert vazio == {
        "avaliado": True, "amostras": 0, "hits_opostos": 0, "faces_finas": 0, "frac_finas": 0.0,
        "espessura_min_m": None, "espessura_p10_m": None, "espessura_p50_m": None, "limiar_m": LIMIAR_PAREDE_FINA_M,
    }

    pos_c, tris_c = _caixa_subdividida(1.0, 1.0, 1.0, nx=2, ny=2, nz=2)
    over = detectar_paredes_finas(pos_c, tris_c, max_tris=len(tris_c) - 1, limiar_m=0.003)
    assert over == {
        "avaliado": False, "motivo": "acima_max_tris", "amostras": 0, "hits_opostos": 0,
        "faces_finas": 0, "frac_finas": 0.0, "espessura_min_m": None, "espessura_p10_m": None,
        "espessura_p50_m": None, "limiar_m": 0.003,
    }


def test_p0_1_cubo_grosso_placa_10mm_casca_0_5mm_e_auditar_malha_extra() -> None:
    pos_cube, tris_cube = _caixa_subdividida(1.0, 1.0, 1.0, nx=2, ny=2, nz=2)
    res_cube = detectar_paredes_finas(pos_cube, tris_cube)
    assert res_cube["avaliado"] is True and res_cube["amostras"] == len(tris_cube)
    assert res_cube["faces_finas"] == 0 and res_cube["frac_finas"] == 0.0

    pos_10mm, tris_10mm = _caixa_subdividida(0.20, 0.20, 0.010, nx=4, ny=4, nz=1)
    res_10mm = detectar_paredes_finas(pos_10mm, tris_10mm)
    assert res_10mm["avaliado"] is True and res_10mm["faces_finas"] == 0 and res_10mm["frac_finas"] == 0.0
    assert res_10mm["hits_opostos"] >= 16 and res_10mm["espessura_p50_m"] == pytest.approx(0.010, abs=1e-4)
    assert res_10mm["espessura_min_m"] == pytest.approx(0.010, abs=1e-4)

    gltf_10mm, bin_10mm = _glb_minimo(pos_10mm, tris_10mm)
    extra_10mm = auditar_malha_extra(gltf_10mm, bin_10mm)
    assert extra_10mm["paredes_finas"]["faces_finas"] == 0 and "paredes_finas_excessivas" not in extra_10mm["avisos"]

    pos_thin, tris_thin = _caixa_subdividida(0.40, 0.40, 0.0005, nx=4, ny=4, nz=1)
    res_thin = detectar_paredes_finas(pos_thin, tris_thin)
    assert res_thin["avaliado"] is True and res_thin["faces_finas"] >= LIMIAR_PAREDES_FINAS_MIN_FACES
    assert res_thin["frac_finas"] >= LIMIAR_PAREDES_FINAS_FRAC
    assert res_thin["espessura_min_m"] == pytest.approx(0.0005, abs=1e-4)
    assert res_thin["espessura_p10_m"] == pytest.approx(0.0005, abs=1e-4)
    assert res_thin["espessura_p50_m"] == pytest.approx(0.0005, abs=1e-4)

    gltf_thin, bin_thin = _glb_minimo(pos_thin, tris_thin)
    extra_thin = auditar_malha_extra(gltf_thin, bin_thin)
    assert extra_thin["paredes_finas"]["faces_finas"] >= LIMIAR_PAREDES_FINAS_MIN_FACES
    assert extra_thin["paredes_finas"]["frac_finas"] >= LIMIAR_PAREDES_FINAS_FRAC
    assert "paredes_finas_excessivas" in extra_thin["avisos"]


def test_p0_1_exclui_vertices_soldados_compartilhados() -> None:
    pos_wedge = [(0.0, 0.0, 0.0), (0.20, 0.0, 0.0), (0.10, 0.20, 0.0004), (0.10, 0.20, 0.0)]
    res = detectar_paredes_finas(pos_wedge, [(0, 1, 2), (0, 3, 1)])
    assert res["avaliado"] is True and res["hits_opostos"] == 0 and res["faces_finas"] == 0


def _spec7_doc(alinhamento: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "prop.elmo.01", "tipo": "prop_estatico", "rota": "blocky",
        "prompt": "capacete medieval aco escovado", "altura_metros": 0.30,
    }
    if alinhamento is not None:
        item["alinhamento_textura"] = alinhamento
    return {
        "schema": "forge3d/spec@7", "projeto": "lyra_align_test", "perfil": "godot4-aa",
        "destino_exportacao": "~/.local/state/forge3d/saida/lyra_align_test", "lote": [item],
    }


def test_p0_2_spec_v7_validate_cli_e_d6_hash(_isolar_forge3d: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import yaml

    assert "alinhamento_textura" in spec.CAMPOS_CANONICOS_ITEM
    assert "alinhamento_textura" in spec_canon.CAMPOS_CANONICOS_ITEM

    cache_hashes: dict[str, str] = {}
    spec_hashes: dict[str, str] = {}
    for mode in ("auto", "imagem", "geometria"):
        doc = _spec7_doc(mode)
        arq = tmp_path / f"lote_{mode}.yaml"
        arq.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        rc = main(["validate", str(arq), "--json"])
        capsys.readouterr()
        assert rc == 0

        prep, perfil, _avisos = spec.preparar(doc)
        it_res = spec.resolver_item(prep["lote"][0])
        assert it_res["alinhamento_textura"] == mode
        cache_hashes[mode] = canonical.chave_cache(it_res, "0.9.16", {"i23d": "1.0"}, perfil)
        spec_hashes[mode] = pipeline._spec_hash(prep)

    assert len(set(cache_hashes.values())) == 3
    assert len(set(spec_hashes.values())) == 3

    for bad_val in ("planar", 123):
        bad_doc = _spec7_doc(bad_val)
        bad_arq = tmp_path / f"lote_bad_{bad_val}.yaml"
        bad_arq.write_text(yaml.safe_dump(bad_doc, sort_keys=False), encoding="utf-8")
        rc_bad = main(["validate", str(bad_arq)])
        capsys.readouterr()
        assert rc_bad == EXIT_SPEC
        with pytest.raises(ForgeError):
            spec.preparar(bad_doc)


def test_p0_2_tex_guidance_trellis2_precedencia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FORGE3D_TRELLIS2_TEX_GUIDANCE", raising=False)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "prop"}) == pytest.approx(1.0)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "character"}) == pytest.approx(3.0)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "prop", "alinhamento_textura": "auto"}) == pytest.approx(1.0)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "character", "alinhamento_textura": "auto"}) == pytest.approx(3.0)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "prop", "alinhamento_textura": "imagem"}) == pytest.approx(3.0)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "character", "alinhamento_textura": "geometria"}) == pytest.approx(1.0)
    monkeypatch.setenv("FORGE3D_TRELLIS2_TEX_GUIDANCE", "2.25")
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "prop", "alinhamento_textura": "imagem"}) == pytest.approx(2.25)
    assert mesh_trellis.tex_guidance_trellis2({"categoria": "character", "alinhamento_textura": "geometria"}) == pytest.approx(2.25)


_BLENDER_H35_SCRIPT = r"""
import json, os, sys
from array import array
from pathlib import Path
import bpy, bmesh

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr, bake_pbr_config, postprocess

def _new_mesh_obj(nome, bm):
    mesh = bpy.data.meshes.new(f"{nome}_mesh")
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj

def _criar_cubo_nativo(nome, img_nat):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=2, use_grid_fill=True)
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        fy = f.calc_center_median().y
        u0, u1 = (0.05, 0.45) if fy >= 0.0 else (0.55, 0.95)
        for lp in f.loops:
            co = lp.vert.co
            lp[uv_lay].uv = (u0 + (u1 - u0) * (co.x + 0.5), 0.10 + 0.80 * (co.z + 0.5))
    obj = _new_mesh_obj(nome, bm)
    mat = bpy.data.materials.new(f"{nome}_mat")
    mat.use_nodes = True
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img_nat
    nt.links.new(tex.outputs["Color"], nt.nodes.get("Principled BSDF").inputs["Base Color"])
    obj.data.materials.append(mat)
    return obj

def _criar_casca_esferica_dupla(nome, r_out, r_in, dz_in=0.0):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=r_out)
    bm_in = bmesh.new()
    bmesh.ops.create_uvsphere(bm_in, u_segments=24, v_segments=16, radius=r_in)
    bmesh.ops.reverse_faces(bm_in, faces=list(bm_in.faces))
    for v in bm_in.verts:
        v.co.z += dz_in
    me_t = bpy.data.meshes.new(f"{nome}_tmp")
    bm_in.to_mesh(me_t)
    bm_in.free()
    bm.from_mesh(me_t)
    bpy.data.meshes.remove(me_t)
    return _new_mesh_obj(nome, bm)

def _signed_vol(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    vol = float(bm.calc_volume(signed=True))
    bm.free()
    return vol

px_nat = 64
noop_dec = lambda _o, _lim: None
noop_rep = lambda _o: {"aplicado": False}
noop_sm = lambda o: postprocess.suavizar_por_angulo(o)
noop_uv = lambda _o: "uv_existente"

res_out = {}
for tag, tipo_item, alinh, proteger in (
    ("geom_hum", "personagem_humanoide", "geometria", True),
    ("img_equip", "prop_equipavel", "imagem", False),
    ("auto_equip", "prop_equipavel", "auto", False),
):
    postprocess.limpar_cena()
    img_local = bpy.data.images.new(f"nat_{tag}", width=px_nat, height=px_nat, alpha=False)
    img_local.colorspace_settings.name = "sRGB"
    img_local.pixels.foreach_set(array("f", [0.12, 0.35, 0.45, 1.0] * (px_nat * px_nat)))
    out_dir = os.path.join(cfg["out_root"], tag)
    obj = _criar_cubo_nativo(f"obj_{tag}", img_local)
    info = bake_pbr.executar_bake_high_low(
        obj, out_dir, tag, 128, 5000, noop_rep, noop_dec, noop_sm, noop_uv,
        origem_textura=cfg["front_png"], proteger_superficie=proteger,
        vistas_ortograficas={"front": cfg["front_png"], "back": cfg["back_png"]},
        tipo_item=tipo_item, alinhamento_textura=alinh,
    )
    bc_rel = next(a["caminho"] for a in info["arquivos_textura"] if a["papel"] == "textura")
    res_out[tag] = {
        "top_alinh": info.get("alinhamento_textura"), "bake_alinh": info["bake"].get("alinhamento_textura"),
        "vista_back_nativo": info["bake"]["vista_back_nativo"], "vista_front_nativo": info["bake"]["vista_front_nativo"],
        "bc_path": os.path.join(out_dir, bc_rel),
    }

# P0-3a: thin helmet shell preserved under default preservar_casca_fina=True
postprocess.limpar_cena()
obj_helm = _criar_casca_esferica_dupla("ThinHelm", 0.25, 0.248, dz_in=0.0)
f0_h = len(obj_helm.data.polygons)
res_helm = bake_pbr_config.remover_espuma_interna_malha(obj_helm)
res_out["thin_helm"] = {"res": res_helm, "faces_before": f0_h, "faces_after": len(obj_helm.data.polygons)}

# P0-3b: solid organic body with ~50% welded inner cavity stripped under preservar_casca_fina=False
postprocess.limpar_cena()
obj_body = _criar_casca_esferica_dupla("SolidBodyCavity", 0.50, 0.498, dz_in=0.002)
f0_b, v0_b = len(obj_body.data.polygons), _signed_vol(obj_body)
res_body = bake_pbr_config.remover_espuma_interna_malha(obj_body, preservar_casca_fina=False)
res_out["solid_body"] = {
    "res": res_body, "faces_before": f0_b, "faces_after": len(obj_body.data.polygons),
    "vol_before": v0_b, "vol_after": _signed_vol(obj_body),
}

Path(cfg["out_json"]).write_text(json.dumps(res_out), encoding="utf-8")
"""


def _mean_tile_rgb(bc_path: str, u_lo: float, u_hi: float) -> tuple[float, float, float]:
    with Image.open(bc_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        pts = [rgb.getpixel((x, y)) for y in range(int(h * 0.25), int(h * 0.75)) for x in range(int(w * u_lo), int(w * u_hi))]
        n = float(len(pts)) * 255.0
        return sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n


@pytest.fixture(scope="module")
def _h35_blender_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    pasta = tmp_path_factory.mktemp("h35_blender")
    front_png, back_png = pasta / "front_orange.png", pasta / "back_green.png"
    for p, col in ((front_png, (245, 90, 20, 255)), (back_png, (30, 220, 60, 255))):
        im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle((10, 10, 117, 117), fill=col)
        im.save(p)
    cfg_p, script_p, out_p = pasta / "cfg.json", pasta / "run_h35.py", pasta / "out.json"
    cfg_p.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "front_png": str(front_png), "back_png": str(back_png), "out_root": str(pasta / "bakes"), "out_json": str(out_p)}), encoding="utf-8")
    script_p.write_text(_BLENDER_H35_SCRIPT, encoding="utf-8")
    proc = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)], cwd=str(RAIZ), capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender H35 falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_p.read_text(encoding="utf-8"))


@pytest.mark.blender
def test_p0_2_blender_bake_alinhamento_geometria_imagem_auto(_h35_blender_bundle: dict[str, Any]) -> None:
    if str(BLENDER_DIR) not in sys.path:
        sys.path.insert(0, str(BLENDER_DIR))
    import bake_pbr
    import bake_pbr_exec

    for mod in (bake_pbr, bake_pbr_exec):
        sig = inspect.signature(mod.executar_bake_high_low)
        assert "alinhamento_textura" in sig.parameters
        assert sig.parameters["alinhamento_textura"].default == "auto"

    dados = _h35_blender_bundle
    d_geom = dados["geom_hum"]
    assert d_geom["top_alinh"] == "geometria" and d_geom["bake_alinh"] == "geometria"
    assert d_geom["vista_back_nativo"]["vista_back_aplicada"] is False
    assert d_geom["vista_back_nativo"]["motivo"] == "alinhamento_geometria"
    assert d_geom["vista_front_nativo"]["vista_front_aplicada"] is False
    assert d_geom["vista_front_nativo"]["motivo"] == "alinhamento_geometria"
    rf, _gf, bf = _mean_tile_rgb(d_geom["bc_path"], 0.15, 0.35)
    rb, gb, bb = _mean_tile_rgb(d_geom["bc_path"], 0.65, 0.85)
    assert bf > rf and rf < 0.30 and bb > rb and gb < 0.50

    d_img = dados["img_equip"]
    assert d_img["top_alinh"] == "imagem" and d_img["bake_alinh"] == "imagem"
    assert d_img["vista_front_nativo"]["vista_front_aplicada"] is True
    rf_i, _gf_i, bf_i = _mean_tile_rgb(d_img["bc_path"], 0.15, 0.35)
    assert rf_i > 0.55 and rf_i > bf_i

    d_auto = dados["auto_equip"]
    assert d_auto["top_alinh"] == "auto" and d_auto["bake_alinh"] == "auto"
    assert d_auto["vista_front_nativo"]["vista_front_aplicada"] is False
    assert d_auto["vista_front_nativo"]["motivo"] == "ignorado_hard_surface"
    assert d_auto["vista_back_nativo"]["vista_back_aplicada"] is True
    rf_a, _gf_a, bf_a = _mean_tile_rgb(d_auto["bc_path"], 0.15, 0.35)
    _rb_a, gb_a, bb_a = _mean_tile_rgb(d_auto["bc_path"], 0.65, 0.85)
    assert bf_a > rf_a and rf_a < 0.30 and gb_a > 0.55 and gb_a > bb_a


@pytest.mark.blender
def test_thin_shell_helmet_preserved_default(_h35_blender_bundle: dict[str, Any]) -> None:
    d = _h35_blender_bundle["thin_helm"]
    assert d["res"]["aplicado"] is False
    assert d["res"].get("motivo") == "casca_fina_preservada"
    assert d["res"]["faces_removidas"] == 0
    assert d["faces_after"] == d["faces_before"]


@pytest.mark.blender
def test_solid_body_inner_cavity_stripped(_h35_blender_bundle: dict[str, Any]) -> None:
    d = _h35_blender_bundle["solid_body"]
    assert d["res"]["aplicado"] is True and d["res"]["faces_removidas"] > 0 and d["faces_after"] < d["faces_before"]
    assert d["vol_before"] < 0.05 and d["vol_after"] > d["vol_before"] and d["vol_after"] > 0.35


def test_to_glb_keeps_attempt1_when_remove_inner_fallback_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    spec_i = importlib.util.spec_from_file_location("trellis2_infer_h35", RAIZ / "tools" / "trellis2_infer.py")
    assert spec_i and spec_i.loader
    infer = importlib.util.module_from_spec(spec_i)
    spec_i.loader.exec_module(infer)

    glb_attempt1, calls = object(), []
    monkeypatch.setattr(infer._optim, "medir_bordas_glb", lambda _g: (3122, 246721))
    monkeypatch.setattr(infer._optim, "_importar_mod_opcional", lambda _n: None)

    def _orig_rnb(*, remove_inner_faces: bool = False) -> bool:
        return bool(remove_inner_faces)

    class _FakeCuMesh:
        def remove_duplicate_faces(self) -> None:
            return None

        def uv_unwrap(self) -> str:
            return "uv"

    cumesh_mod = types.SimpleNamespace(remeshing=types.SimpleNamespace(remesh_narrow_band_dc=_orig_rnb), CuMesh=_FakeCuMesh)
    orig_uv = _FakeCuMesh.uv_unwrap

    def _fake_to_glb(*, remesh: bool, **_kw: Any) -> Any:
        rim = cumesh_mod.remeshing.remesh_narrow_band_dc()
        calls.append((remesh, rim))
        if not remesh or len(calls) > 1:
            raise TimeoutError("o_voxel.postprocess.to_glb excedeu timeout de 240.0s")
        _FakeCuMesh().uv_unwrap()
        return glb_attempt1

    o_voxel_mod = types.SimpleNamespace(postprocess=types.SimpleNamespace(to_glb=_fake_to_glb))
    mesh_out = types.SimpleNamespace(vertices=0, faces=0, attrs=0, coords=0, layout=0, voxel_size=0.002)
    glb_out, meta = infer._executar_to_glb_seguro(
        o_voxel_mod, cumesh_mod, mesh_out,
        decimation_target=160000, texture_size=4096, remesh=True, remesh_project=0.0, timeout_s=240.0,
    )

    assert glb_out is glb_attempt1
    assert calls == [(True, True), (True, False)]
    assert meta["remesh_fallback"] is False and meta["remesh_aplicado"] is True
    assert meta["remove_inner_faces_injetado"] is True and meta["remove_inner_faces_aplicado"] is True
    assert meta["remove_inner_faces_fallback"] is False
    assert "timeout" in meta["remove_inner_faces_fallback_erro"].lower()
    assert meta["bordas_abertas"] == 3122 and meta["arestas_totais"] == 246721
    assert meta["frac_bordas_abertas"] == pytest.approx(round(3122 / 246721, 6))
    assert meta["pre_uv_limpezas"] == ["remove_duplicate_faces"]
    assert cumesh_mod.remeshing.remesh_narrow_band_dc is _orig_rnb
    assert cumesh_mod.CuMesh.uv_unwrap is orig_uv
