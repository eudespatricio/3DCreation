"""Independent clean-room behavioral tests for face/nose/head bake and P2 protection fixes."""

from __future__ import annotations

import json
import subprocess
from array import array
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from blender import bake_pbr_proj
from forge3d import config, post

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


_PREAMBLE = """
import json, math, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import postprocess
postprocess.limpar_cena()
cena = bpy.context.scene
"""


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict) -> dict:
    blender = _exigir_blender()
    cfg_path, script_path, out_json = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_run.py", tmp_path / f"{nome}_out.json"
    cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), **payload}), encoding="utf-8")
    script_path.write_text(_PREAMBLE + script, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


class _FakePixels:
    def __init__(self, data: list[float]) -> None:
        self._buf = array("f", data)

    def foreach_get(self, dst) -> None:
        dst[:] = self._buf


class _FakeImg:
    def __init__(self, w: int, h: int, data: list[float]) -> None:
        self.size, self.pixels = (w, h), _FakePixels(data)


def _montar_rgba_retangulo(
    w: int, h: int, bg: tuple[float, float, float, float],
    fg: tuple[float, float, float, float] | None, box: tuple[int, int, int, int] | None,
) -> _FakeImg:
    buf = list(bg) * (w * h)
    if fg is not None and box is not None:
        x0, x1, y0, y1 = box
        for py in range(y0, y1 + 1):
            row = py * w * 4
            for px in range(x0, x1 + 1):
                buf[row + px * 4 : row + px * 4 + 4] = fg
    return _FakeImg(w, h, buf)


def test_detectar_bbox_uv_foreground_precisao_pixel_e_fundo_opaco() -> None:
    w, h = 257, 389
    tol = 1.0 / min(w, h)

    # 1) RGBA cutout with non-128-aligned foreground margins
    img_alpha = _montar_rgba_retangulo(w, h, (0.0, 0.0, 0.0, 0.0), (0.8, 0.3, 0.2, 1.0), (17, 213, 23, 351))
    u0, u1, v0, v1 = bake_pbr_proj._detectar_bbox_uv_foreground(img_alpha)
    for got, exp in zip((u0, u1, v0, v1), (17 / w, 214 / w, 23 / h, 352 / h)):
        assert abs(got - exp) < tol and abs(got - exp) < 1e-6
    assert abs(u0 - round(u0 * 128) / 128) > 1e-4 and abs(v0 - round(v0 * 128) / 128) > 1e-4

    # 2) Opaque image with uniform background corners and distinct foreground rect
    img_op = _montar_rgba_retangulo(w, h, (0.92, 0.92, 0.92, 1.0), (0.15, 0.45, 0.70, 1.0), (41, 199, 61, 319))
    for got, exp in zip(bake_pbr_proj._detectar_bbox_uv_foreground(img_op), (41 / w, 200 / w, 61 / h, 320 / h)):
        assert abs(got - exp) < tol and abs(got - exp) < 1e-6

    # 3) Completely uniform opaque image falls back to full (0, 1, 0, 1)
    assert bake_pbr_proj._detectar_bbox_uv_foreground(_montar_rgba_retangulo(w, h, (0.5, 0.5, 0.5, 1.0), None, None)) == (0.0, 1.0, 0.0, 1.0)


_SCRIPT_SOLDA_NORMAL = """
import bake_pbr_config as cfg_mod, bake_pbr_maps as maps_mod
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.5)
res_noop = cfg_mod.soldar_high_preservando_uv(bpy.context.active_object)

bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1.0)
low = bpy.context.active_object
low.name = "low_esfera_nariz"
for v in low.data.vertices:
    if v.co.y > 0.35:
        v.co.y += 0.16 * math.exp(-(v.co.x * v.co.x + (v.co.z - 0.10) ** 2) / 0.08)
low.data.update()

bm_low = bmesh.new()
bm_low.from_mesh(low.data)
uv_low = bm_low.loops.layers.uv.active or bm_low.loops.layers.uv.new("UVMap")
for f in bm_low.faces:
    fy = f.calc_center_median().y
    for lp in f.loops:
        co = lp.vert.co
        lp[uv_low].uv = (0.50 + 0.40 * co.x, 0.50 + 0.40 * co.z) if fy > 0.0 else (0.04 + 0.44 * (co.x + 1.0), 0.01 + 0.02 * (co.z + 1.0))
bm_low.to_mesh(low.data); bm_low.free(); low.data.update()

high_base = bpy.data.objects.new("high_base", low.data.copy())
cena.collection.objects.link(high_base)
bm_hi = bmesh.new()
bm_hi.from_mesh(high_base.data)
uv_hi = bm_hi.loops.layers.uv.active or bm_hi.loops.layers.uv.new("UVMap")
quad_map = {}
for f in bm_hi.faces:
    fc = f.calc_center_median()
    q = (1 if fc.x >= 0.0 else 0, 1 if fc.z >= 0.0 else 0)
    quad_map[f] = q
    ox, oz = (0.54 if q[0] else 0.06), (0.54 if q[1] else 0.06)
    for lp in f.loops:
        lp[uv_hi].uv = (ox + 0.19 * (lp.vert.co.x + 1.0), oz + 0.19 * (lp.vert.co.z + 1.0))
bmesh.ops.split_edges(bm_hi, edges=[e for e in bm_hi.edges if len(e.link_faces) == 2 and quad_map[e.link_faces[0]] != quad_map[e.link_faces[1]]])
bm_hi.normal_update(); bm_hi.to_mesh(high_base.data); bm_hi.free()

def _snap_uv(obj):
    bm_u = bmesh.new(); bm_u.from_mesh(obj.data)
    lay = bm_u.loops.layers.uv.active
    out = {(
        (round(f.calc_center_median().x, 4), round(f.calc_center_median().y, 4), round(f.calc_center_median().z, 4)),
        (round(lp.vert.co.x, 4), round(lp.vert.co.y, 4), round(lp.vert.co.z, 4)),
    ): (float(lp[lay].uv.x), float(lp[lay].uv.y)) for f in bm_u.faces for lp in f.loops}
    nf = len(bm_u.faces); bm_u.free(); return out, nf

uv_antes, faces_antes = _snap_uv(high_base)
postprocess.suavizar_por_angulo(low)
high_unwelded = bpy.data.objects.new("high_unwelded", high_base.data.copy())
cena.collection.objects.link(high_unwelded); postprocess.suavizar_por_angulo(high_unwelded)
high_welded = bpy.data.objects.new("high_welded", high_base.data.copy())
cena.collection.objects.link(high_welded)
res_weld = cfg_mod.soldar_high_preservando_uv(high_welded)
uv_depois, faces_depois = _snap_uv(high_welded)
max_uv_delta = max(max(abs(uv_depois[k][0] - v[0]), abs(uv_depois[k][1] - v[1])) for k, v in uv_antes.items() if k in uv_depois)
postprocess.suavizar_por_angulo(high_welded)

px = 128
cfg_mod._configurar_dispositivo_cycles(cena, preferir_gpu=True)
cena.cycles.use_denoising, cena.cycles.samples = False, 4
cena.render.bake.use_selected_to_active = cena.render.bake.use_cage = cena.render.bake.use_clear = True
cena.render.bake.cage_object, cena.render.bake.cage_extrusion, cena.render.bake.max_ray_distance, cena.render.bake.margin = None, 0.05, 0.12, 4
cena.render.bake.normal_space, cena.render.bake.normal_r, cena.render.bake.normal_g, cena.render.bake.normal_b = "TANGENT", "POS_X", "POS_Y", "POS_Z"
cfg_mod._configurar_render_png_linear(cena)
low_mat, tex_bake = maps_mod._criar_material_alvo_bake("low_nm_bake_tmp")
low.data.materials.clear(); low.data.materials.append(low_mat)

def _bake_normal(hi, out_png, tag):
    img_nm = bpy.data.images.new(f"nm_{tag}", width=px, height=px, alpha=False)
    img_nm.colorspace_settings.name = "Non-Color"
    tex_bake.image, tex_bake.select, low_mat.node_tree.nodes.active = img_nm, True, tex_bake
    cfg_mod._selecionar_high_para_low(hi, low); cfg_mod._executar_bake_seguro(cena, type="NORMAL")
    maps_mod._corrigir_normais_invertidas(img_nm, px)
    cena.render.image_settings.compression = 90
    img_nm.save_render(filepath=out_png, scene=cena); bpy.data.images.remove(img_nm)

high_welded.hide_render = True; _bake_normal(high_unwelded, cfg["png_unwelded"], "unwelded")
high_unwelded.hide_render = True; _bake_normal(high_welded, cfg["png_welded"], "welded")
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "res_noop": res_noop, "res_weld": res_weld, "faces_antes": faces_antes, "faces_depois": faces_depois,
    "uv_keys_matched": len(set(uv_antes) & set(uv_depois)), "uv_keys_total": len(uv_antes), "max_uv_delta": max_uv_delta,
}))
"""


@pytest.mark.blender
def test_soldar_high_preservando_uv_elimina_costura_normal_bake(tmp_path: Path) -> None:
    png_unwelded, png_welded = tmp_path / "unwelded_normal.png", tmp_path / "welded_normal.png"
    dados = _rodar_blender(tmp_path, "solda_normal", _SCRIPT_SOLDA_NORMAL, {"png_unwelded": str(png_unwelded), "png_welded": str(png_welded)})
    assert dados["res_noop"]["aplicado"] is False and dados["res_noop"]["bordas_abertas_antes"] == 0
    res_w = dados["res_weld"]
    assert res_w["aplicado"] is True and res_w["bordas_abertas_antes"] > 0 and res_w["bordas_abertas_depois"] == 0
    assert dados["faces_depois"] >= int(0.95 * dados["faces_antes"])
    assert dados["uv_keys_matched"] == dados["uv_keys_total"] and float(dados["max_uv_delta"]) < 1e-6

    def _medir_costura(path_png: Path) -> tuple[float, float]:
        with Image.open(path_png) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            cx = w // 2
            jumps, devs = [], []
            for y in range(int(h * 0.35), int(h * 0.65)):
                pl, pr = rgb.getpixel((cx - 2, y)), rgb.getpixel((cx + 2, y))
                jumps.append(max(abs(pl[c] - pr[c]) for c in range(3)))
                for x in range(cx - 4, cx + 5):
                    px_v = rgb.getpixel((x, y))
                    devs.append(max(abs(px_v[0] - 128), abs(px_v[1] - 128), abs(px_v[2] - 255)))
            return sum(jumps) / len(jumps), sum(devs) / len(devs)

    jump_unw, dev_unw = _medir_costura(png_unwelded)
    jump_wld, dev_wld = _medir_costura(png_welded)
    assert jump_unw > 15.0 and jump_wld < 0.25 * jump_unw and dev_wld < 0.25 * dev_unw


_SCRIPT_CABECA_SHIFT = """
import bake_pbr_config as cfg_mod, bake_pbr_proj as proj_mod
bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0)
for v in bm.verts:
    v.co.x, v.co.y, v.co.z = v.co.x * 0.40, v.co.y * 0.24, (v.co.z + 0.5) * 1.56
for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
    v.co.x, v.co.y, v.co.z = 0.20 + (v.co.x + 0.5) * 0.40, v.co.y * 0.20, 0.90 + (v.co.z + 0.5) * 0.50

ring_prev = None
for tz in (0.85, 0.88, 0.90, 0.92, 0.94, 0.96, 0.98, 1.00):
    r = 0.12 if tz < 1.00 else 0.06
    ring = [bm.verts.new((r * math.cos(2.0 * math.pi * k / 12), r * math.sin(2.0 * math.pi * k / 12), tz * 2.0)) for k in range(12)]
    if ring_prev is not None:
        for k in range(12):
            bm.faces.new((ring_prev[k], ring_prev[(k + 1) % 12], ring[(k + 1) % 12], ring[k]))
    else:
        bm.faces.new(list(reversed(ring)))
    ring_prev = ring
bm.faces.new(ring_prev)

mesh = bpy.data.meshes.new("humanoide_assimetrico"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("humanoide_assimetrico", mesh); cena.collection.objects.link(obj)
min_v, max_v = cfg_mod._calcular_bbox_mundo(obj)
w, h, x0, x1, y0, y1 = 256, 256, 20, 235, 16, 239
u0, u1 = x0 / float(w), (x1 + 1) / float(w)
u_3d_head = u0 + ((max_v.x - 0.0) / (max_v.x - min_v.x)) * (u1 - u0)

def _fazer_img_vista(nome, head_shift_u):
    buf = [0.0, 0.0, 0.0, 0.0] * (w * h)
    for py in range(y0, int(round((y0 / float(h) + 0.78 * ((y1 + 1 - y0) / float(h))) * (h - 1))) + 1):
        row = py * w * 4
        for px_i in range(x0, x1 + 1):
            buf[row + px_i * 4 : row + px_i * 4 + 4] = (0.3, 0.5, 0.7, 1.0)
    cx_2d = int(round((u_3d_head + head_shift_u) * w))
    for py in range(int(round((y0 / float(h) + 0.85 * ((y1 + 1 - y0) / float(h))) * (h - 1))), y1 + 1):
        row = py * w * 4
        for px_i in range(max(x0, cx_2d - 16), min(x1, cx_2d + 16) + 1):
            buf[row + px_i * 4 : row + px_i * 4 + 4] = (0.8, 0.6, 0.5, 1.0)
    im = bpy.data.images.new(nome, width=w, height=h, alpha=True); im.pixels.foreach_set(array("f", buf)); return im

target_du = 0.012
img_mod = _fazer_img_vista("vista_mod", target_du)
uv_bbox = proj_mod._detectar_bbox_uv_foreground(img_mod)
du_c, dv_c = proj_mod._calcular_deslocamento_uv_cabeca(obj, img_mod, min_v, max_v, uv_bbox)
proj_mod._projetar_uv_ortografica_bmesh(obj, "front", min_v, max_v, uv_bbox, "UV_NoShift", uv_shift_cabeca=(0.0, 0.0))
proj_mod._projetar_uv_ortografica_bmesh(obj, "front", min_v, max_v, uv_bbox, "UV_Shift", uv_shift_cabeca=(du_c, dv_c))

bm_chk = bmesh.new(); bm_chk.from_mesh(obj.data)
uv_no, uv_sh, dz = bm_chk.loops.layers.uv["UV_NoShift"], bm_chk.loops.layers.uv["UV_Shift"], max_v.z - min_v.z
torso_diffs, head_diffs, head_u_shifted = [], [], []
for f in bm_chk.faces:
    for lp in f.loops:
        tz, du_v = (lp.vert.co.z - min_v.z) / dz, float(lp[uv_sh].uv.x - lp[uv_no].uv.x)
        if tz <= 0.78:
            torso_diffs.append(abs(du_v))
        elif tz >= 0.86:
            head_diffs.append(du_v); head_u_shifted.append(float(lp[uv_sh].uv.x))
bm_chk.free()

img_ext = _fazer_img_vista("vista_ext", -0.10)
uv_bbox_ext = proj_mod._detectar_bbox_uv_foreground(img_ext)
du_ext, _ = proj_mod._calcular_deslocamento_uv_cabeca(obj, img_ext, min_v, max_v, uv_bbox_ext)
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "u_3d_head": u_3d_head, "target_du": target_du, "du_c": du_c, "dv_c": dv_c,
    "max_torso_diff": max(torso_diffs), "mean_head_diff": sum(head_diffs) / len(head_diffs),
    "mean_head_u_shifted": sum(head_u_shifted) / len(head_u_shifted), "du_ext": du_ext, "uv_bbox_ext": list(uv_bbox_ext),
}))
"""


@pytest.mark.blender
def test_cabeca_shift_e_projecao_banda_suave_blender(tmp_path: Path) -> None:
    dados = _rodar_blender(tmp_path, "cabeca_shift", _SCRIPT_CABECA_SHIFT, {})
    du_c, target_du = float(dados["du_c"]), float(dados["target_du"])
    assert dados["dv_c"] == 0.0 and du_c > 0.0 and abs(du_c - target_du) <= 2.0 / 256.0
    assert float(dados["max_torso_diff"]) < 1e-6 and abs(float(dados["mean_head_diff"]) - du_c) < 1e-5
    assert abs(float(dados["mean_head_u_shifted"]) - (float(dados["u_3d_head"]) + target_du)) <= 2.0 / 256.0
    du_box_e = float(dados["uv_bbox_ext"][1] - dados["uv_bbox_ext"][0])
    assert float(dados["du_ext"]) < 0.0 and 0.024 * du_box_e <= abs(float(dados["du_ext"])) <= 0.025 * du_box_e + 1e-7


_SCRIPT_FRONT_NOSE_SIDEWALL = """
import bake_pbr_nativo_back as bnb_back
bm = bmesh.new(); uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_panel(verts_co, uv_rect, target_ny):
    f = bm.faces.new([bm.verts.new(c) for c in verts_co]); f.smooth = False; bm.normal_update()
    if f.normal.y * target_ny < 0 or (abs(target_ny) < 0.2 and f.normal.y > 0.2):
        f.normal_flip()
    u0, u1, v0, v1 = uv_rect
    for lp, uv in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
        lp[uv_lay].uv = uv
    bm.normal_update(); return float(f.normal.y)

ny_front = _add_panel([(-0.25, 0.40, -0.60), (0.25, 0.40, -0.60), (0.25, 0.40, 0.60), (-0.25, 0.40, 0.60)], (0.06, 0.30, 0.25, 0.75), 1.0)
dy_sw = math.sqrt(3.0) * 0.40
ny_sidewall = _add_panel([(0.40, 0.40, -0.60), (0.80, 0.40 - dy_sw, -0.60), (0.80, 0.40 - dy_sw, 0.60), (0.40, 0.40, 0.60)], (0.38, 0.62, 0.25, 0.75), 0.50)
dy_side = (math.sqrt(1.0 - 0.10 * 0.10) / 0.10) * 0.05
ny_side = _add_panel([(-0.45, 0.40 - dy_side, -0.60), (-0.40, 0.40, -0.60), (-0.40, 0.40, 0.60), (-0.45, 0.40 - dy_side, 0.60)], (0.70, 0.94, 0.25, 0.75), 0.10)

mesh = bpy.data.meshes.new("nariz_lateral_mesh"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("nariz_lateral_obj", mesh); cena.collection.objects.link(obj)
for p in obj.data.polygons:
    p.use_smooth = False

px = 128
img_bc = bpy.data.images.new("nariz_bc", width=px, height=px, alpha=False); img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", [60.0 / 255.0, 85.0 / 255.0, 130.0 / 255.0, 1.0] * (px * px)))
img_bc.filepath_raw, img_bc.file_format = cfg["path_bc"], "PNG"; img_bc.save()
res = bnb_back.aplicar_vista_frontal_pbr_nativo(cena, obj, img_bc, cfg["path_bc"], px, "nariz_lat", cfg["front_png"], tipo_item="personagem_humanoide")
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({"res": res, "normals_y": {"front": ny_front, "sidewall": ny_sidewall, "side": ny_side}}))
"""


@pytest.mark.blender
def test_aplicar_vista_frontal_pbr_nativo_cobre_lateral_nariz(tmp_path: Path) -> None:
    front_png, path_bc = tmp_path / "front_cutout.png", tmp_path / "bc.png"
    im_cut = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(im_cut).rectangle((10, 10, 117, 117), fill=(120, 72, 35, 255))
    im_cut.save(front_png)

    dados = _rodar_blender(tmp_path, "front_nose_sidewall", _SCRIPT_FRONT_NOSE_SIDEWALL, {"front_png": str(front_png), "path_bc": str(path_bc)})
    ny, res = dados["normals_y"], dados["res"]
    assert ny["front"] > 0.99 and 0.48 <= ny["sidewall"] <= 0.52 and ny["side"] <= 0.15
    assert res["vista_front_aplicada"] is True and "deslocamento_uv_cabeca" in res
    assert 0.85 <= float(res["ganho_luminancia"]) <= 1.15

    def _srgb_lin(u: float) -> float:
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4

    base_srgb = (60, 85, 130)
    base_lin = tuple(_srgb_lin(c / 255.0) for c in base_srgb)
    with Image.open(path_bc) as im_bc:
        rgb = im_bc.convert("RGB")
        w, h = rgb.size

        def _patch_delta(u_lo: float, u_hi: float) -> tuple[float, float]:
            lin_d, max_srgb_d = [], 0
            for y in range(int(h * 0.35), int(h * 0.65)):
                for x in range(int(w * u_lo), int(w * u_hi)):
                    p = rgb.getpixel((x, y))
                    max_srgb_d = max(max_srgb_d, *(abs(p[c] - base_srgb[c]) for c in range(3)))
                    p_lin = tuple(_srgb_lin(p[c] / 255.0) for c in range(3))
                    lin_d.append(sum((p_lin[c] - base_lin[c]) ** 2 for c in range(3)) ** 0.5)
            return sum(lin_d) / len(lin_d), float(max_srgb_d)

        d_front, _ = _patch_delta(0.10, 0.26)
        d_sidewall, _ = _patch_delta(0.42, 0.58)
        _, max_side_delta = _patch_delta(0.74, 0.90)

    assert d_front > 0.15 and d_sidewall >= 0.70 * d_front and max_side_delta < 5.0


_SCRIPT_P2_PROTECTION = """
import postprocess_bruto, postprocess_repair

# Part A: _decimar_progressivo dense humanoid (> 3.5 * alvo_tris = 1200)
bm_d, bm_t = bmesh.new(), bmesh.new()
bmesh.ops.create_uvsphere(bm_d, u_segments=48, v_segments=28, radius=0.22)
for v in bm_d.verts:
    v.co.z += 1.76
bmesh.ops.create_uvsphere(bm_t, u_segments=48, v_segments=28, radius=0.22)
for v in bm_t.verts:
    v.co.y, v.co.z = v.co.y * 0.75, v.co.z * (0.50 / 0.22) + 0.90
tmp_me = bpy.data.meshes.new("tmp_torso"); bm_t.to_mesh(tmp_me); bm_t.free()
bm_d.from_mesh(tmp_me); bpy.data.meshes.remove(tmp_me)
b0, b1, b2, b3 = [bm_d.verts.new(c) for c in ((-0.10, -0.10, 0.0), (0.10, -0.10, 0.0), (0.0, 0.10, 0.0), (0.0, 0.0, 0.15))]
for tri in ((b0, b2, b1), (b0, b1, b3), (b1, b2, b3), (b2, b0, b3)):
    bm_d.faces.new(tri)
bmesh.ops.triangulate(bm_d, faces=list(bm_d.faces))
mesh_dec = bpy.data.meshes.new("dec_base"); bm_d.to_mesh(mesh_dec); bm_d.free()
obj_prot, obj_unprot = bpy.data.objects.new("dec_prot", mesh_dec.copy()), bpy.data.objects.new("dec_unprot", mesh_dec.copy())
cena.collection.objects.link(obj_prot); cena.collection.objects.link(obj_unprot); bpy.data.meshes.remove(mesh_dec)

tris_ini, alvo_tris = postprocess_repair.malha_triangulada(obj_prot), 1200
zs_ini = [v.co.z for v in obj_prot.data.vertices]
z_cab = min(zs_ini) + 0.76 * (max(zs_ini) - min(zs_ini))
tris_prot = postprocess_repair._decimar_progressivo(obj_prot, alvo_tris, True)
tris_unprot = postprocess_repair._decimar_progressivo(obj_unprot, alvo_tris, False)
head_verts_prot = sum(1 for v in obj_prot.data.vertices if v.co.z >= z_cab)
head_verts_unprot = sum(1 for v in obj_unprot.data.vertices if v.co.z >= z_cab)

# Part B: _aplicar_corrective_smooth_organico with nose protrusion + body ripple
bm_c = bmesh.new(); bmesh.ops.create_uvsphere(bm_c, u_segments=24, v_segments=32, radius=0.30)
for v in bm_c.verts:
    v.co.z, v.co.y = (v.co.z + 0.30) * (2.0 / 0.60), v.co.y * 0.80
z_vals = [v.co.z for v in bm_c.verts]
z_min_c, h_c = min(z_vals), max(z_vals) - min(z_vals)
ring_idx = {rz: idx for idx, rz in enumerate(sorted({round(v.co.z, 3) for v in bm_c.verts}))}
for v in bm_c.verts:
    tz = (v.co.z - z_min_c) / h_c
    if tz >= 0.86 and v.co.y > 0.05:
        v.co.y += 0.14 * math.exp(-(v.co.x * v.co.x + (v.co.z - (z_min_c + 0.91 * h_c)) ** 2) / 0.008)
    elif 0.20 <= tz <= 0.70:
        sgn = 1.0 if (ring_idx[round(v.co.z, 3)] % 2 == 0) else -1.0
        v.co.x, v.co.y = v.co.x * (1.0 + 0.08 * sgn), v.co.y * (1.0 + 0.08 * sgn)

mesh_cs = bpy.data.meshes.new("cs_base"); bm_c.to_mesh(mesh_cs); bm_c.free()
base_cos = [(v.co.x, v.co.y, v.co.z) for v in mesh_cs.vertices]
cs_prot, cs_unprot = bpy.data.objects.new("cs_prot", mesh_cs.copy()), bpy.data.objects.new("cs_unprot", mesh_cs.copy())
cena.collection.objects.link(cs_prot); cena.collection.objects.link(cs_unprot); bpy.data.meshes.remove(mesh_cs)

res_cs_prot = postprocess_bruto._aplicar_corrective_smooth_organico(cs_prot, iteracoes=2, fator=0.30, proteger_rosto=True)
res_cs_unprot = postprocess_bruto._aplicar_corrective_smooth_organico(cs_unprot, iteracoes=2, fator=0.30, proteger_rosto=False)

def _medir_deslocs(obj):
    nose_d, body_d = [], []
    for v, b in zip(obj.data.vertices, base_cos):
        d = math.sqrt((v.co.x - b[0]) ** 2 + (v.co.y - b[1]) ** 2 + (v.co.z - b[2]) ** 2)
        tz = (b[2] - z_min_c) / h_c
        if tz >= 0.84 and b[1] > 0.05:
            nose_d.append(d)
        elif 0.20 <= tz <= 0.70:
            body_d.append(d)
    return (sum(nose_d) / len(nose_d), max(nose_d), sum(body_d) / len(body_d))

nose_mean_p, nose_max_p, body_mean_p = _medir_deslocs(cs_prot)
nose_mean_u, nose_max_u, body_mean_u = _medir_deslocs(cs_unprot)
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "decimate": {
        "tris_ini": tris_ini, "alvo_tris": alvo_tris, "tris_prot": tris_prot, "tris_unprot": tris_unprot,
        "head_verts_prot": head_verts_prot, "head_verts_unprot": head_verts_unprot,
        "vg_prot_restante": obj_prot.vertex_groups.get("forge3d_decimate_peso") is not None,
    },
    "csmooth": {
        "res_prot": res_cs_prot, "res_unprot": res_cs_unprot,
        "nose_mean_p": nose_mean_p, "nose_mean_u": nose_mean_u, "nose_max_p": nose_max_p, "nose_max_u": nose_max_u,
        "body_mean_p": body_mean_p, "body_mean_u": body_mean_u,
        "vg_prot_restante": cs_prot.vertex_groups.get("forge3d_csmooth_peso") is not None,
        "vg_unprot_restante": cs_unprot.vertex_groups.get("forge3d_csmooth_peso") is not None,
    },
}))
"""


@pytest.mark.blender
def test_protecao_rosto_decimate_e_corrective_smooth(tmp_path: Path) -> None:
    dados = _rodar_blender(tmp_path, "p2_protection", _SCRIPT_P2_PROTECTION, {})
    dec, cs = dados["decimate"], dados["csmooth"]
    assert dec["tris_ini"] > int(3.5 * dec["alvo_tris"])
    assert dec["tris_prot"] <= dec["alvo_tris"] and dec["tris_unprot"] <= dec["alvo_tris"]
    assert dec["head_verts_prot"] > dec["head_verts_unprot"] and dec["vg_prot_restante"] is False
    assert cs["res_prot"]["aplicado"] is True and cs["res_prot"]["rosto_protegido"] is True
    assert cs["res_unprot"]["aplicado"] is True and cs["res_unprot"]["rosto_protegido"] is False
    assert cs["nose_mean_u"] > 1e-4 and cs["body_mean_u"] > 1e-4
    assert cs["nose_mean_p"] <= 0.45 * cs["nose_mean_u"] and cs["nose_max_p"] <= 0.45 * cs["nose_max_u"]
    assert cs["body_mean_p"] >= 0.90 * cs["body_mean_u"]
    assert cs["vg_prot_restante"] is False and cs["vg_unprot_restante"] is False
