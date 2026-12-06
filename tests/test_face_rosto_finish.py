"""Independent behavioral contract tests for Round 2 face polish (`rosto_finish`, gain isolation, and `travar_metalico_rosto_pele`)."""

from __future__ import annotations

import json
import math
import subprocess
from array import array
from pathlib import Path

import pytest
from PIL import Image

from blender import bake_pbr_nativo_back, bake_pbr_rosto_finish
from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict) -> dict:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    cfg_path, script_path, out_json = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_run.py", tmp_path / f"{nome}_out.json"
    cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), **payload}), encoding="utf-8")
    script_path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


def test_suavizar_normal_rosto_buf_atenuacao_transicao_e_isolamento() -> None:
    px, nx0, ny0 = 64, 0.70, -0.30
    nz0 = math.sqrt(1.0 - nx0 * nx0 - ny0 * ny0)
    enc = array("f", [0.5 * nx0 + 0.5, 0.5 * ny0 + 0.5, 0.5 * nz0 + 0.5, 1.0])
    buf = array("f", [0.5, 0.5, 1.0, 1.0] * (px * px))
    for y in range(px):
        for x in range(px):
            if (8 <= x < 56 and 8 <= y < 56) or (x < 6 and y < 6):
                o = (y * px + x) * 4
                buf[o : o + 4] = enc

    orig = array("f", buf)
    face_mask = [18 <= x < 46 and 18 <= y < 46 for y in range(px) for x in range(px)]
    out_buf, n_mod = bake_pbr_rosto_finish.suavizar_normal_rosto_buf(
        buf, face_mask, px, fator_forca=0.35, margem_transicao_px=6,
    )
    assert n_mod > 0

    def _dec(x: int, y: int) -> tuple[float, float, float]:
        o = (y * px + x) * 4
        return out_buf[o] * 2.0 - 1.0, out_buf[o + 1] * 2.0 - 1.0, out_buf[o + 2] * 2.0 - 1.0

    for y in range(24, 40):
        for x in range(24, 40):
            nx, ny, nz = _dec(x, y)
            assert abs(nx - 0.35 * nx0) < 0.02 and abs(ny - 0.35 * ny0) < 0.02
            assert abs(math.sqrt(nx * nx + ny * ny + nz * nz) - 1.0) < 0.01

    orig_mag = math.hypot(nx0, ny0)
    mags = [math.hypot(*_dec(x, 32)[:2]) for x in range(11, 25)]
    for x in range(11, 25):
        nx, ny, nz = _dec(x, 32)
        assert abs(math.sqrt(nx * nx + ny * ny + nz * nz) - 1.0) < 0.01
    assert all(0.35 * orig_mag < m < orig_mag for m in mags[1:-1])
    assert all(mags[i] > mags[i + 1] for i in range(len(mags) - 1))
    assert max(mags[i] - mags[i + 1] for i in range(len(mags) - 1)) < 0.25 * (orig_mag - 0.35 * orig_mag)

    for y in range(px):
        for x in range(px):
            if x < 12 or x >= 52 or y < 12 or y >= 52:
                o = (y * px + x) * 4
                assert out_buf[o : o + 4] == orig[o : o + 4]


def test_remover_specks_ao_rosto_buf_cura_pinholes_e_preserva_concavidade() -> None:
    px = 64
    head_mask = [10 <= x < 54 and 10 <= y < 54 for y in range(px) for x in range(px)]
    ao_buf = array("f", [0.95, 0.95, 0.95, 1.0] * (px * px))

    def _set(x: int, y: int, v: float) -> None:
        o = (y * px + x) * 4
        ao_buf[o : o + 4] = array("f", [v, v, v, 1.0])

    _set(16, 16, 0.0)
    for y in (16, 17):
        for x in (28, 29):
            _set(x, y, 0.0)
    for y in range(30, 42):
        for x in range(30, 42):
            _set(x, y, 0.20)
    _set(4, 4, 0.0)

    out_ao, n_fix = bake_pbr_rosto_finish.remover_specks_ao_rosto_buf(
        ao_buf, head_mask, px, limiar_speck=0.35, limiar_vizinho=0.72, raio=2,
    )
    assert n_fix >= 5 and out_ao[(16 * px + 16) * 4] >= 0.85
    assert all(out_ao[(y * px + x) * 4] >= 0.85 for y in (16, 17) for x in (28, 29))
    assert all(out_ao[(y * px + x) * 4] <= 0.25 for y in range(32, 40) for x in range(32, 40))
    assert out_ao[(4 * px + 4) * 4] <= 0.05


def test_mesclar_vista_buffers_isola_ganho_em_dieletrico_com_fallback() -> None:
    px = 32
    n_px = px * px
    s_nat_m = bake_pbr_nativo_back._linear_to_srgb_val(0.90)
    s_vw_m = bake_pbr_nativo_back._linear_to_srgb_val(0.25)
    s_skin = bake_pbr_nativo_back._linear_to_srgb_val(0.30)
    valid_hints = [True] * n_px

    def _rodar_merge(diel_mask) -> tuple[float, int]:
        bc, vw, w = array("f"), array("f"), array("f", [0.85, 0.85, 0.85, 1.0] * n_px)
        for y in range(px):
            is_skin = y >= px // 2
            c_nat, c_vw = (s_skin, s_skin) if is_skin else (s_nat_m, s_vw_m)
            bc.extend([c_nat, c_nat, c_nat, 1.0] * px)
            vw.extend([c_vw, c_vw, c_vw, 1.0] * px)
        return bake_pbr_nativo_back._mesclar_vista_buffers(bc, vw, w, px, 1.0, valid_hints, diel_mask=diel_mask)

    gain_iso, n_blend = _rodar_merge([y >= px // 2 for y in range(px) for _ in range(px)])
    assert n_blend == n_px and 0.95 <= gain_iso <= 1.05

    gain_none, _ = _rodar_merge(None)
    assert gain_none >= 1.20

    sparse_mask = [y == px // 2 for y in range(px) for _ in range(px)]
    assert sum(sparse_mask) == 32
    gain_sparse, _ = _rodar_merge(sparse_mask)
    assert gain_sparse >= 1.20


_BLENDER_ROSTO_SCRIPT = """
import json, math, sys, bpy, bmesh
from array import array
from pathlib import Path

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_bleed_pele as bpb, bake_pbr_config as bcfg, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene
bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=1.0)
obj = bpy.context.active_object
obj.name = "hum_rosto"
bm = bmesh.new()
bm.from_mesh(obj.data)
for v in bm.verts:
    v.co.x *= 0.275
    v.co.y *= 0.175
    v.co.z = (v.co.z + 1.0) * 0.90
uv_lay = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
for f in bm.faces:
    u_off = 0.05 if f.calc_center_median().y >= 0.0 else 0.55
    for lp in f.loops:
        lp[uv_lay].uv = (u_off + 0.40 * ((lp.vert.co.x + 0.275) / 0.55), 0.05 + 0.90 * (lp.vert.co.z / 1.80))
bm.normal_update()
bm.to_mesh(obj.data)
bm.free()
obj.data.update()

px, fx, fy = 128, 32, 112
def _s2l(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def _mk_img(name, cs, rgba):
    im = bpy.data.images.new(name, width=px, height=px, alpha=False)
    im.colorspace_settings.name = cs
    im.pixels.foreach_set(array("f", list(rgba) * (px * px)))
    return im

def _rodar_caso(tag, bc_srgb, met_v, path_nm):
    bc_lin = (_s2l(bc_srgb[0]), _s2l(bc_srgb[1]), _s2l(bc_srgb[2]), 1.0)
    img_bc = _mk_img(f"{tag}_bc", "sRGB", bc_lin)
    img_hints = _mk_img(f"{tag}_hints", "Non-Color", (met_v, 0.4, 1.0, 1.0))
    nz = math.sqrt(1.0 - 0.70 * 0.70)
    img_nm = _mk_img(f"{tag}_nm", "Non-Color", (0.85, 0.50, 0.50 + 0.50 * nz, 1.0))
    est = bcfg._capturar_estado_cena(cena)
    try:
        bcfg._configurar_render_png_linear(cena)
        img_nm.save_render(filepath=path_nm, scene=cena)
    finally:
        bcfg._restaurar_estado_cena(cena, est)
    img_ao = _mk_img(f"{tag}_ao", "Non-Color", (0.95, 0.95, 0.95, 1.0))
    ao_b = array("f", [0.0] * (px * px * 4))
    img_ao.pixels.foreach_get(ao_b)
    o = (fy * px + fx) * 4
    ao_b[o : o + 4] = array("f", [0.0, 0.0, 0.0, 1.0])
    img_ao.pixels.foreach_set(ao_b)

    nm_bytes_pre = Path(path_nm).read_bytes()
    nm_px_pre, ao_px_pre = list(img_nm.pixels), list(img_ao.pixels)
    res = bpb.travar_metalico_rosto_pele(
        cena, obj, img_hints, img_bc, px, tag, tipo_item="personagem_humanoide",
        img_nm=img_nm, path_nm=path_nm, img_ao_tmp=img_ao,
    )
    ao_after = array("f", [0.0] * (px * px * 4))
    img_ao.pixels.foreach_get(ao_after)
    return {
        "res": res,
        "ao_speck_after": float(ao_after[o]),
        "nm_disk_unchanged": Path(path_nm).read_bytes() == nm_bytes_pre,
        "nm_px_unchanged": list(img_nm.pixels) == nm_px_pre,
        "ao_px_unchanged": list(ao_after) == ao_px_pre,
    }

out_a = _rodar_caso("case_a", (0.76, 0.54, 0.45), 0.0, cfg["path_nm_a"])
out_b = _rodar_caso("case_b", (0.50, 0.50, 0.50), 0.90, cfg["path_nm_b"])
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({"a": out_a, "b": out_b}))
"""


@pytest.mark.blender
def test_blender_travar_metalico_rosto_pele_rosto_descoberto_vs_elmo_metalico(tmp_path: Path) -> None:
    path_nm_a, path_nm_b = tmp_path / "nm_a.png", tmp_path / "nm_b.png"
    dados = _rodar_blender(tmp_path, "rosto_finish", _BLENDER_ROSTO_SCRIPT, {"path_nm_a": str(path_nm_a), "path_nm_b": str(path_nm_b)})

    res_a = dados["a"]["res"]
    assert res_a["rosto_descoberto"] is True
    assert int(res_a["normal_rosto_suavizado"]) > 0
    assert int(res_a["ao_specks_rosto_removidos"]) >= 1
    assert dados["a"]["ao_speck_after"] >= 0.85

    with Image.open(path_nm_a) as im_nm:
        rgb = im_nm.convert("RGB")
        px_f = rgb.getpixel((32, 128 - 1 - 112))
        nx_face, ny_face, nz_face = ((c / 255.0) * 2.0 - 1.0 for c in px_f)
        nx_torso = (rgb.getpixel((32, 128 - 1 - 20))[0] / 255.0) * 2.0 - 1.0
    assert abs(nx_face - 0.35 * 0.70) < 0.03 and abs(ny_face) < 0.03 and nz_face > 0.90
    assert abs(nx_torso - 0.70) < 0.03

    res_b = dados["b"]["res"]
    assert res_b["elmo_metalico_fechado"] is True and res_b["aplicado"] is False
    assert dados["b"]["nm_disk_unchanged"] is True
    assert dados["b"]["nm_px_unchanged"] is True and dados["b"]["ao_px_unchanged"] is True
    assert dados["b"]["ao_speck_after"] <= 0.05
