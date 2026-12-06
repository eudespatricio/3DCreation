"""Independent behavioral contract tests for anti-membrane PBR/ORM/SSS, glTF specular, and Godot preservation."""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
from array import array
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from blender import bake_pbr_sss
from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"
_GODOT_PROJ = RAIZ / "tools" / "godot_project"
_POST_IMPORT_MATERIALS_GD = RAIZ / "addons" / "forge3d" / "post_import_materials.gd"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _s2l(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict[str, Any], *, timeout: int = 240) -> dict[str, Any]:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    cfg_path, script_path, out_json = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_run.py", tmp_path / f"{nome}_out.json"
    cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), **payload}), encoding="utf-8")
    script_path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout[-3000:]}\nSTDERR={proc.stderr[-3000:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


def _exigir_godot() -> str:
    env_g = os.environ.get("FORGE3D_GODOT")
    if env_g and Path(env_g).is_file():
        return env_g
    if achado := shutil.which("godot"):
        return achado
    cand = Path.home() / ".gemini" / "antigravity" / "bin" / "godot"
    if cand.is_file():
        return str(cand)
    pytest.skip("Godot 4 headless nao disponivel neste host")


def _ler_glb_json(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    magic, version, _ = struct.unpack_from("<3I", raw, 0)
    assert magic == 0x46546C67 and version == 2
    offset = 12
    while offset < len(raw):
        chunk_len, chunk_type = struct.unpack_from("<2I", raw, offset)
        offset += 8
        if chunk_type == 0x4E4F534A:
            return json.loads(raw[offset : offset + chunk_len].decode("utf-8"))
        offset += chunk_len
    raise AssertionError(f"GLB sem chunk JSON: {glb_path}")


# --- Contract 1: Semantic ORM & SSS Segmentation (Pure-Python + NumPy) ---


def _fill_grid(
    px: int, hints: array, bc: array, sem: array,
    x0: int, y0: int, w: int, h: int,
    srgb: tuple[float, float, float], sem_rgba: tuple[float, float, float, float],
    roughs: list[float], met: float,
) -> list[tuple[int, int]]:
    pts: list[tuple[int, int]] = []
    lin = (_s2l(srgb[0]), _s2l(srgb[1]), _s2l(srgb[2]), 1.0)
    for dy in range(h):
        for dx in range(w):
            x, y = x0 + dx, y0 + dy
            off = (y * px + x) * 4
            hints[off : off + 4] = array("f", [met, roughs[(dy * w + dx) % len(roughs)], 0.25, 1.0])
            bc[off : off + 4] = array("f", lin)
            sem[off : off + 4] = array("f", sem_rgba)
            pts.append((x, y))
    return pts


def _construir_caso_anti_membrana(*, face_sem_g: float, incluir_labios: bool) -> dict[str, Any]:
    px, n_px = 40, 1600
    hints, bc, sem, thick = array("f", [0.08, 0.50, 0.25, 1.0] * n_px), array("f", [0.0, 0.0, 0.0, 1.0] * n_px), array("f", [0.0, 0.0, 0.0, 0.0] * n_px), array("f", [0.30, 0.30, 0.30, 1.0] * n_px)
    # 80% dark hair (256 px) vs 20% fair front-face skin (64 px), >=4px invalid-UV gaps
    regioes = {
        "hair": _fill_grid(px, hints, bc, sem, 1, 1, 16, 16, (0.16, 0.11, 0.09), (0.90, 0.0, 1.0, 1.0), [0.15, 0.78, 0.96], 0.12),
        "face": _fill_grid(px, hints, bc, sem, 21, 1, 8, 8, (0.78, 0.56, 0.48), (0.90, face_sem_g, 0.0, 1.0), [0.15, 0.68, 0.95], 0.15),
        "shirt": _fill_grid(px, hints, bc, sem, 21, 13, 8, 8, (0.86, 0.82, 0.76), (0.68, 0.0, 0.0, 1.0), [0.20, 0.88, 0.99], 0.10),
        "shorts": _fill_grid(px, hints, bc, sem, 1, 21, 8, 8, (0.30, 0.23, 0.16), (0.48, 0.0, 0.0, 1.0), [0.20, 0.88, 0.99], 0.10),
        "lips": _fill_grid(px, hints, bc, sem, 21, 25, 6, 6, (0.72, 0.30, 0.30), (0.90, 0.50, 0.0, 1.0), [0.12, 0.40, 0.90], 0.12) if incluir_labios else [],
    }
    return {"px": px, "hints": hints, "bc": bc, "sem": sem, "thick": thick, "regioes": regioes}


def _construir_caso_fitzpatrick_v_vi() -> dict[str, Any]:
    px, n_px = 40, 1600
    hints, bc, sem, thick = array("f", [0.08, 0.50, 0.25, 1.0] * n_px), array("f", [0.0, 0.0, 0.0, 1.0] * n_px), array("f", [0.0, 0.0, 0.0, 0.0] * n_px), array("f", [0.30, 0.30, 0.30, 1.0] * n_px)
    skin_pts = (
        _fill_grid(px, hints, bc, sem, 1, 1, 16, 16, (0.32, 0.22, 0.16), (0.90, 0.0, 1.0, 1.0), [0.15, 0.68, 0.95], 0.12)
        + _fill_grid(px, hints, bc, sem, 21, 1, 8, 8, (0.32, 0.22, 0.16), (0.90, 0.20, 0.0, 1.0), [0.15, 0.68, 0.95], 0.12)
        + _fill_grid(px, hints, bc, sem, 1, 21, 8, 8, (0.32, 0.22, 0.16), (0.50, 0.0, 0.0, 1.0), [0.15, 0.68, 0.95], 0.12)
    )
    return {"px": px, "hints": hints, "bc": bc, "sem": sem, "thick": thick, "skin_pts": skin_pts}


def _validar_anti_membrana(hints_out: Any, sss_buf: Any, info: dict[str, Any], caso: dict[str, Any], *, tem_labios: bool) -> None:
    px, reg, eps = caso["px"], caso["regioes"], 1e-5
    assert info["aplicado"] is True and info["sss_gerado"] is True
    assert info["pixels_cabelo"] == len(reg["hair"])
    assert info["pixels_tecido"] == len(reg["shirt"]) + len(reg["shorts"])
    assert info["pixels_pele"] == len(reg["face"])
    assert info["pixels_labios"] == (len(reg["lips"]) if tem_labios else 0)

    def _px(x: int, y: int) -> tuple[float, float, float]:
        o = (y * px + x) * 4
        return float(hints_out[o]), float(hints_out[o + 1]), float(sss_buf[o])

    assert all(_px(x, y)[0] == 0.0 and (0.72 - eps) <= _px(x, y)[1] <= (0.85 + eps) and _px(x, y)[2] == 0.0 for x, y in reg["hair"])
    assert all(_px(x, y)[0] == 0.0 and (0.82 - eps) <= _px(x, y)[1] <= (0.95 + eps) and _px(x, y)[2] == 0.0 for x, y in reg["shirt"] + reg["shorts"])
    assert all(_px(x, y)[0] == 0.0 and (0.62 - eps) <= _px(x, y)[1] <= (0.76 + eps) and _px(x, y)[2] > 0.20 for x, y in reg["face"])
    assert all(_px(x, y)[0] == 0.0 and (0.34 - eps) <= _px(x, y)[1] <= (0.46 + eps) and _px(x, y)[2] > 0.20 for x, y in reg["lips"])


def _validar_fitzpatrick(hints_out: Any, sss_buf: Any, info: dict[str, Any], caso: dict[str, Any]) -> None:
    px, eps = caso["px"], 1e-5
    assert info["aplicado"] is True and info["sss_gerado"] is True
    assert info["pixels_cabelo"] == 0 and info["pixels_tecido"] == 0 and info["pixels_labios"] == 0
    assert info["pixels_pele"] == len(caso["skin_pts"])
    for x, y in caso["skin_pts"]:
        o = (y * px + x) * 4
        assert float(hints_out[o]) == 0.0 and (0.62 - eps) <= float(hints_out[o + 1]) <= (0.76 + eps) and float(sss_buf[o]) > 0.20


@pytest.mark.parametrize(("face_sem_g", "tem_labios"), [(0.20, True), (0.0, False)])
def test_refinar_orm_anti_membrane_pure_python(face_sem_g: float, tem_labios: bool) -> None:
    assert bake_pbr_sss.np is None, ".venv deve exercitar caminho puro-Python (np is None)"
    caso = _construir_caso_anti_membrana(face_sem_g=face_sem_g, incluir_labios=tem_labios)
    px = caso["px"]
    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(caso["hints"], caso["bc"], caso["sem"], caso["thick"], px, px, px, px, bc_linear=True)
    _validar_anti_membrana(caso["hints"], sss_buf, info, caso, tem_labios=tem_labios)


def test_refinar_orm_fitzpatrick_v_vi_pure_python() -> None:
    assert bake_pbr_sss.np is None
    caso = _construir_caso_fitzpatrick_v_vi()
    px = caso["px"]
    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(caso["hints"], caso["bc"], caso["sem"], caso["thick"], px, px, px, px, bc_linear=True)
    _validar_fitzpatrick(caso["hints"], sss_buf, info, caso)


_BLENDER_NP_PARITY_SCRIPT = """
import json, sys
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_sss as bsss

saidas = []
for c in cfg["casos"]:
    px = int(c["px"])
    h, bc, sem, tk = array("f", c["hints"]), array("f", c["bc"]), array("f", c["sem"]), array("f", c["thick"])
    sss, info = bsss.refinar_orm_e_gerar_sss_buf(h, bc, sem, tk, px, px, px, px, bc_linear=True)
    saidas.append({"hints": list(h), "sss": list(sss), "info": info})
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({"np_loaded": bsss.np is not None, "saidas": saidas}))
"""


@pytest.mark.blender
def test_blender_refinar_orm_anti_membrane_numpy_parity(tmp_path: Path) -> None:
    casos_def = [
        ("face_g020", _construir_caso_anti_membrana(face_sem_g=0.20, incluir_labios=True), True),
        ("face_g000", _construir_caso_anti_membrana(face_sem_g=0.0, incluir_labios=False), False),
        ("fitzpatrick", _construir_caso_fitzpatrick_v_vi(), None),
    ]
    payload = [{"px": c["px"], "hints": list(c["hints"]), "bc": list(c["bc"]), "sem": list(c["sem"]), "thick": list(c["thick"])} for _, c, _ in casos_def]
    dados = _rodar_blender(tmp_path, "np_parity", _BLENDER_NP_PARITY_SCRIPT, {"casos": payload})
    assert dados["np_loaded"] is True

    for (tag, caso, tem_labios), saida_np in zip(casos_def, dados["saidas"]):
        px = caso["px"]
        sss_py, info_py = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(caso["hints"], caso["bc"], caso["sem"], caso["thick"], px, px, px, px, bc_linear=True)
        if tag == "fitzpatrick":
            _validar_fitzpatrick(saida_np["hints"], saida_np["sss"], saida_np["info"], caso)
        else:
            _validar_anti_membrana(saida_np["hints"], saida_np["sss"], saida_np["info"], caso, tem_labios=bool(tem_labios))
        assert saida_np["info"] == info_py
        assert max(abs(a - b) for a, b in zip(saida_np["hints"], caso["hints"])) <= 1e-4
        assert max(abs(a - b) for a, b in zip(saida_np["sss"], sss_py)) <= 1e-4


# --- Contract 2: 3D Blender aplicar_orm_semantico_e_sss ---

_BLENDER_3D_HUMANOID_SCRIPT = """
import json, os, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_sss as bsss, bake_pbr_config as bcfg, bake_pbr_maps as bmaps, bake_pbr_bleed_pele as bbleed, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")
h = 1.74

def _add_box_uv(x0, x1, y0, y1, z0, z1, cuts, uv_fn):
    ret = bmesh.ops.create_cube(bm, size=1.0)
    verts = ret["verts"]
    faces = list({f for v in verts for f in v.link_faces})
    edges = list({e for f in faces for e in f.edges})
    cx, cy, cz = 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)
    sx, sy, sz = x1 - x0, y1 - y0, z1 - z0
    for v in verts:
        v.co = (v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz)
    sub = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)
    all_faces = [f for f in ({g for g in sub["geom"] if isinstance(g, bmesh.types.BMFace)} | set(faces)) if f.is_valid]
    bmesh.ops.recalc_face_normals(bm, faces=all_faces)
    for f in all_faces:
        c, n = f.calc_center_median(), f.normal
        u0, u1, v0, v1, z_range = uv_fn(c, n)
        zr0, zr1 = z_range if z_range is not None else (z0, z1)
        for lp in f.loops:
            co = lp.vert.co
            fx, fy, fz = (co.x - x0) / max(sx, 1e-6), (co.y - y0) / max(sy, 1e-6), (co.z - zr0) / max(zr1 - zr0, 1e-6)
            su, sv = (fx, fz) if abs(n.y) >= 0.5 else ((fy, fz) if abs(n.x) >= 0.5 else (fx, fy))
            lp[uv_lay].uv = (u0 + max(0.0, min(1.0, su)) * (u1 - u0), v0 + max(0.0, min(1.0, sv)) * (v1 - v0))

_add_box_uv(-0.14, -0.03, -0.07, 0.07, 0.00, 0.41 * h, 4, lambda _c, _n: (0.76, 0.96, 0.54, 0.96, None))
_add_box_uv(0.03, 0.14, -0.07, 0.07, 0.00, 0.41 * h, 4, lambda _c, _n: (0.76, 0.96, 0.54, 0.96, None))
_add_box_uv(-0.17, 0.17, -0.10, 0.10, 0.42 * h, 0.58 * h, 3, lambda _c, _n: (0.54, 0.96, 0.04, 0.46, None))

def _torso_uv(c, n):
    return (0.04, 0.46, 0.54, 0.96, None) if (n.y < -0.15 and (c.z / h) >= 0.62) else (0.04, 0.46, 0.04, 0.46, None)
_add_box_uv(-0.19, 0.19, -0.11, 0.11, 0.60 * h, 0.75 * h, 4, _torso_uv)

head_faces_tot = head_hair_faces = 0
def _head_uv(c, n):
    global head_faces_tot, head_hair_faces
    head_faces_tot += 1
    if n.y > 0.35 and 0.85 <= (c.z / h) <= 0.95:
        return (0.54, 0.74, 0.54, 0.96, (0.85 * h, 0.95 * h))
    head_hair_faces += 1
    return (0.04, 0.46, 0.54, 0.96, None)
_add_box_uv(-0.13, 0.13, -0.11, 0.11, 0.80 * h, 1.00 * h, 7, _head_uv)

bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
me = bpy.data.meshes.new("HumanAntiMembrane")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("HumanAntiMembraneObj", me)
cena.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj

px_sub = 128
bc_pix = array("f", [0.0, 0.0, 0.0, 1.0] * (px_sub * px_sub))
for y in range(px_sub):
    v = (y + 0.5) / px_sub
    for x in range(px_sub):
        u = (x + 0.5) / px_sub
        col = ((0.16, 0.11, 0.09, 1.0) if u < 0.50 else (0.78, 0.56, 0.48, 1.0)) if v >= 0.50 else ((0.86, 0.82, 0.76, 1.0) if u < 0.50 else (0.30, 0.23, 0.16, 1.0))
        bc_pix[(y * px_sub + x) * 4 : (y * px_sub + x) * 4 + 4] = array("f", col)

img_bc_tmp = bpy.data.images.new("hum_bc_tmp", width=px_sub, height=px_sub, alpha=False)
img_bc_tmp.colorspace_settings.name = "sRGB"
img_bc_tmp.pixels.foreach_set(bc_pix)
est = bcfg._capturar_estado_cena(cena)
bcfg._configurar_render_png_linear(cena)
try:
    img_bc = bmaps._salvar_e_recarregar_png(img_bc_tmp, os.path.join(cfg["out_dir"], "hum_bc.png"), "sRGB", cena)
finally:
    bcfg._restaurar_estado_cena(cena, est)

img_hints = bpy.data.images.new("hum_hints", width=px_sub, height=px_sub, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.12, 0.25, 0.30, 1.0] * (px_sub * px_sub)))

info = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["out_dir"], "lyra_anti_mem", px_sub,
    tipo_item="personagem_humanoide", elmo_fechado=False, rosto_descoberto=True,
)
hints_out = array("f", [0.0]) * (px_sub * px_sub * 4)
img_hints.pixels.foreach_get(hints_out)
zs = [v.co.z for v in obj.data.vertices]
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "poly_count": len(obj.data.polygons), "height": max(zs) - min(zs),
    "head_hair_frac": head_hair_faces / float(max(1, head_faces_tot)),
    "bc_linear_flag": bbleed._imagem_bc_pixels_lineares(img_bc),
    "info": info, "px_sub": px_sub, "hints_out": list(hints_out),
}))
"""


@pytest.mark.blender
def test_blender_aplicar_orm_semantico_e_sss_anti_membrana(tmp_path: Path) -> None:
    out_dir = tmp_path / "sss_3d"
    out_dir.mkdir()
    dados = _rodar_blender(tmp_path, "hum_3d", _BLENDER_3D_HUMANOID_SCRIPT, {"out_dir": str(out_dir)})

    assert dados["poly_count"] >= 400 and dados["height"] == pytest.approx(1.74, abs=0.01)
    assert dados["head_hair_frac"] > 0.80 and dados["bc_linear_flag"] is False
    info = dados["info"]
    assert info["aplicado"] is True and info["sss_gerado"] is True
    assert 0.15 < info["skin_frac"] < 0.80 and info["pixels_cabelo"] > 0 and info["pixels_tecido"] > 0

    with Image.open(out_dir / "hum_bc.png") as im_bc:
        assert im_bc.convert("RGB").getpixel((32, 96)) == (219, 209, 194)

    px, hints_out = int(dados["px_sub"]), dados["hints_out"]
    sss_path = out_dir / "lyra_anti_mem_sss.png"
    assert sss_path.is_file()

    def _sample(u0: float, u1: float, v0: float, v1: float, gray: Image.Image) -> tuple[list[float], list[float], list[float]]:
        mets, rghs, ssss = [], [], []
        w_s, h_s = gray.size
        for y in range(int(v0 * px) + 3, int(v1 * px) - 3):
            ys_png = int((1.0 - (y + 0.5) / px) * h_s)
            for x in range(int(u0 * px) + 3, int(u1 * px) - 3):
                o = (y * px + x) * 4
                mets.append(hints_out[o])
                rghs.append(hints_out[o + 1])
                ssss.append(gray.getpixel((int(((x + 0.5) / px) * w_s), ys_png)) / 255.0)
        return mets, rghs, ssss

    with Image.open(sss_path) as im_sss:
        gray = im_sss.convert("L")
        m_hair, r_hair, s_hair = _sample(0.06, 0.44, 0.56, 0.94, gray)
        m_shirt, r_shirt, s_shirt = _sample(0.06, 0.44, 0.06, 0.44, gray)
        m_shorts, r_shorts, s_shorts = _sample(0.56, 0.94, 0.06, 0.44, gray)
        m_legs, r_legs, s_legs = _sample(0.78, 0.94, 0.56, 0.94, gray)
        m_face, r_face, s_face = _sample(0.56, 0.72, 0.77, 0.94, gray)

    eps = 0.004
    assert all(m == 0.0 and (0.72 - eps) <= r <= (0.85 + eps) for m, r in zip(m_hair, r_hair))
    assert all(m == 0.0 and (0.82 - eps) <= r <= (0.95 + eps) for m, r in zip(m_shirt + m_shorts, r_shirt + r_shorts))
    assert all(m == 0.0 and (0.62 - eps) <= r <= (0.76 + eps) for m, r in zip(m_legs + m_face, r_legs + r_face))
    assert max(s_hair) <= 0.02 and max(s_shirt) <= 0.02 and max(s_shorts) <= 0.02
    assert min(s_legs) > 0.20 and min(s_face) > 0.20


# --- Contract 3: Dielectric KHR_materials_specular (Organic vs Prop) ---

_BLENDER_GLTF_SPECULAR_SCRIPT = """
import json, os, sys, bpy, bmesh
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr, postprocess

def _s2l(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def _build_mesh(nome, sx, sy, sz, cuts):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=cuts, use_grid_fill=True)
    for v in bm.verts:
        v.co = (v.co.x * sx, v.co.y * sy, (v.co.z + 0.5) * sz)
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        u0, u1 = (0.05, 0.45) if f.calc_center_median().y >= 0.0 else (0.55, 0.95)
        for lp in f.loops:
            co = lp.vert.co
            lp[uv_lay].uv = (u0 + (u1 - u0) * ((co.x / sx) + 0.5), 0.05 + 0.90 * (co.z / sz))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(nome + "_mesh")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.scene.collection.objects.link(obj)
    ca = obj.data.color_attributes.new("COLOR_0", "FLOAT_COLOR", "CORNER")
    col = (_s2l(0.78), _s2l(0.56), _s2l(0.48), 1.0)
    for item in ca.data:
        item.color = col
    return obj

noop_dec, noop_rep, noop_sm, noop_uv = (lambda _o, _l: None), (lambda _o: {"aplicado": False}), (lambda _o: None), (lambda _o: "uv_existente")
res = {}
for tag, tipo_item, dims in (("organic", "personagem_humanoide", (0.40, 0.25, 1.74, 8)), ("prop", "prop_estatico", (0.80, 0.80, 0.80, 3))):
    postprocess.limpar_cena()
    obj = _build_mesh("obj_" + tag, *dims)
    out_dir = os.path.join(cfg["out_root"], tag)
    os.makedirs(out_dir, exist_ok=True)
    bake_pbr.executar_bake_high_low(obj, out_dir, tag, 64, 5000, noop_rep, noop_dec, noop_sm, noop_uv, tipo_item=tipo_item)
    bsdf = obj.data.materials[0].node_tree.nodes.get("Principled BSDF")
    glb_path = os.path.join(cfg["out_root"], tag + ".glb")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(filepath=glb_path, export_format="GLB", use_selection=True)
    res[tag] = {"spec_ior": float(bsdf.inputs["Specular IOR Level"].default_value), "glb": glb_path}
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(res))
"""


@pytest.mark.blender
def test_blender_gltf_specular_factor_organic_vs_prop(tmp_path: Path) -> None:
    out_root = tmp_path / "gltf_spec"
    out_root.mkdir()
    dados = _rodar_blender(tmp_path, "gltf_spec", _BLENDER_GLTF_SPECULAR_SCRIPT, {"out_root": str(out_root)})

    org = dados["organic"]
    assert org["spec_ior"] == pytest.approx(0.20, abs=1e-4)
    gltf_org = _ler_glb_json(Path(org["glb"]))
    assert "KHR_materials_specular" in (gltf_org.get("extensionsUsed") or [])
    assert "KHR_materials_specular" not in (gltf_org.get("extensionsRequired") or [])
    mat_org_ext = gltf_org["materials"][0].get("extensions") or {}
    assert "KHR_materials_specular" in mat_org_ext
    spec_factor = float(mat_org_ext["KHR_materials_specular"]["specularFactor"])
    assert 0.0 < spec_factor <= 0.45 and spec_factor == pytest.approx(0.40, abs=0.05)

    prop = dados["prop"]
    assert prop["spec_ior"] == pytest.approx(0.50, abs=1e-4)
    gltf_prop = _ler_glb_json(Path(prop["glb"]))
    assert "KHR_materials_specular" not in (gltf_prop["materials"][0].get("extensions") or {})


# --- Contract 4: Godot ORMMaterial3D metallic_specular Preservation ---


@pytest.mark.godot
def test_godot_orm_metallic_specular_preservation(tmp_path: Path) -> None:
    godot = _exigir_godot()
    env = dict(os.environ)
    for sub in ("data", "config", "cache"):
        d = tmp_path / "_godot_xdg" / sub
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{sub.upper()}_HOME"] = str(d)

    check_gd = tmp_path / "check_spec_preservation.gd"
    check_gd.write_text(
        f"""extends SceneTree
const Materials := preload({str(_POST_IMPORT_MATERIALS_GD)!r})

func _mk_orm() -> ImageTexture:
\tvar img := Image.create(8, 8, false, Image.FORMAT_RGBA8)
\timg.fill(Color(0.9, 0.7, 0.0, 1.0))
\treturn ImageTexture.create_from_image(img)

func _initialize() -> void:
\tvar orm_tex := _mk_orm()
\tvar src_copy := StandardMaterial3D.new()
\tsrc_copy.metallic_specular = 0.40
\tvar dst_copy := ORMMaterial3D.new()
\tMaterials._copiar_base_material(src_copy, dst_copy)

\tvar m_040 := StandardMaterial3D.new()
\tm_040.metallic_specular = 0.40
\tvar out_040 := Materials._processar_material(m_040, orm_tex, null, null, false)

\tvar m_022 := StandardMaterial3D.new()
\tm_022.metallic_specular = 0.22
\tvar out_022 := Materials._processar_material(m_022, orm_tex, null, null, false)

\tprint("GODOT_SPEC_JSON:" + JSON.stringify({{
\t\t"copy_spec": dst_copy.metallic_specular,
\t\t"is_orm_040": out_040 is ORMMaterial3D,
\t\t"spec_040": (out_040 as BaseMaterial3D).metallic_specular if out_040 is BaseMaterial3D else -1.0,
\t\t"is_orm_022": out_022 is ORMMaterial3D,
\t\t"spec_022": (out_022 as BaseMaterial3D).metallic_specular if out_022 is BaseMaterial3D else -1.0,
\t}}))
\tquit(0)
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [godot, "--headless", "--path", str(_GODOT_PROJ), "--script", str(check_gd)],
        env=env, capture_output=True, text=True, timeout=90, check=False,
    )
    assert proc.returncode == 0, f"Godot falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    linha_json = next((ln for ln in proc.stdout.splitlines() if ln.startswith("GODOT_SPEC_JSON:")), "")
    assert linha_json, f"Marcador GODOT_SPEC_JSON ausente:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    res = json.loads(linha_json.split("GODOT_SPEC_JSON:", 1)[1])

    assert res["copy_spec"] == pytest.approx(0.40, abs=0.01)
    assert res["is_orm_040"] is True and res["spec_040"] == pytest.approx(0.40, abs=0.01)
    assert res["is_orm_022"] is True and res["spec_022"] == pytest.approx(0.22, abs=0.01)
