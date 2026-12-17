"""V0916 registro rosto. """

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d.providers import mesh, mesh_diag, mesh_i23d, mesh_trellis
from tests.test_seguranca_e_qc import _glb_bytes
from tests.test_v0916_face_4dof_and_normal_weld_fixes import (
    _NUMPY_4DOF_SCRIPT,
    BLENDER_DIR,
    _python_com_numpy,
    _rodar_blender,
)
from tests.test_v0916_face_4dof_and_normal_weld_fixes import (
    _isolar_ambiente as _isolar_ambiente,
)


@pytest.mark.recursos
def test_registrar_rosto_4dof_ncc_recupera_transformacao_e_guarda_identidade(tmp_path: Path) -> None:
    py_np = _python_com_numpy()
    cfg_path = tmp_path / "ncc_cfg.json"
    out_json = tmp_path / "ncc_out.json"
    script_path = tmp_path / "ncc_run.py"
    cfg_path.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
    script_path.write_text(_NUMPY_4DOF_SCRIPT, encoding="utf-8")
    proc = subprocess.run([py_np, str(script_path), str(cfg_path)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Subprocesso NumPy falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    dados = json.loads(out_json.read_text(encoding="utf-8"))

    reg = dados["reg_ok"]
    assert reg["convergiu"] is True
    assert float(reg["ncc_after"]) > float(reg["ncc_before"]) + 0.05
    assert abs(float(reg["du"]) - 0.006) <= 0.005
    assert abs(float(reg["dv"]) - (-0.014)) <= 0.005
    assert abs(float(reg["su"]) - 1.10) <= 0.06
    assert abs(float(reg["sv"]) - 0.94) <= 0.06

    for key in ("reg_flat", "reg_empty", "reg_aligned", "reg_noise"):
        g = dados[key]
        assert g["convergiu"] is False, f"{key} deveria retornar identidade: {g}"
        assert (g["du"], g["dv"], g["su"], g["sv"]) == (0.0, 0.0, 1.0, 1.0), g


# ------------------------------------------------------------------ 3. aplicar_vista_frontal_pbr_nativo (somente_rosto=True)


_SCRIPT_FRONT_SOMENTE_ROSTO = r"""
import bake_pbr_nativo_back as bnb_back

engine_antes = str(cena.render.engine)

bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_grid_panel(x0, x1, z0, z1, y0, y1, nx, nz, uv_rect, flip=False):
    verts = []
    for iz in range(nz + 1):
        tz = iz / float(nz)
        z = z0 + (z1 - z0) * tz
        row = []
        for ix in range(nx + 1):
            tx = ix / float(nx)
            x = x0 + (x1 - x0) * tx
            y = y0 + (y1 - y0) * tx
            row.append(bm.verts.new((x, y, z)))
        verts.append(row)
    u0, u1, v0, v1 = uv_rect
    for iz in range(nz):
        for ix in range(nx):
            v00, v10, v11, v01 = verts[iz][ix], verts[iz][ix + 1], verts[iz + 1][ix + 1], verts[iz + 1][ix]
            quad = (v00, v10, v11, v01) if flip else (v00, v01, v11, v10)
            f = bm.faces.new(quad)
            f.smooth = False
            for lp in f.loops:
                lx = (lp.vert.co.x - x0) / max(x1 - x0, 1e-6)
                lz = (lp.vert.co.z - z0) / max(z1 - z0, 1e-6)
                lp[uv_lay].uv = (u0 + (u1 - u0) * lx, v0 + (v1 - v0) * lz)

# 1) Torso/shorts front panel (tz in [0.0, 0.793] <= 0.80) -> UV [0.04..0.24, 0.04..0.44]
_add_grid_panel(-0.18, 0.18, 0.00, 1.38, 0.10, 0.10, 6, 10, (0.04, 0.24, 0.04, 0.44))
# 2) Outstretched right/left hand panels (tz in [0.43..0.52] <= 0.80) -> UV [0.28..0.46, 0.04..0.44]
_add_grid_panel(0.32, 0.45, 0.75, 0.90, 0.10, 0.10, 3, 3, (0.28, 0.46, 0.04, 0.44))
_add_grid_panel(-0.45, -0.32, 0.75, 0.90, 0.10, 0.10, 3, 3, (0.28, 0.46, 0.04, 0.44))
# 3) Neck column (z in [1.40, 1.49], tz in [0.805..0.856], front y=0.05) -> UV [0.50..0.68, 0.04..0.44]
_add_grid_panel(-0.045, 0.045, 1.40, 1.49, 0.05, 0.05, 6, 20, (0.50, 0.68, 0.04, 0.44))
# 4) Back panel (N.y = -1) -> UV [0.72..0.94, 0.04..0.44]
_add_grid_panel(-0.18, 0.18, 0.00, 1.74, -0.10, -0.10, 4, 8, (0.72, 0.94, 0.04, 0.44), flip=True)
# 5) Head front face (z in [1.50, 1.74], tz in [0.862..1.00], y=0.115 > y_neck+0.018) -> UV [0.04..0.46, 0.54..0.96]
_add_grid_panel(-0.095, 0.095, 1.50, 1.74, 0.115, 0.115, 12, 24, (0.04, 0.46, 0.54, 0.96))
# 6) Grazing jawline / cheek sidewalls (N.y ~ 0.20 < 0.42) -> UV [0.54..0.96, 0.54..0.96]
_add_grid_panel(-0.135, -0.095, 1.51, 1.72, -0.075, 0.115, 3, 10, (0.54, 0.96, 0.54, 0.96))
_add_grid_panel(0.095, 0.135, 1.51, 1.72, 0.115, -0.075, 3, 10, (0.54, 0.96, 0.54, 0.96))

mesh = bpy.data.meshes.new("hum_somente_rosto_mesh")
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("hum_somente_rosto", mesh)
cena.collection.objects.link(obj)

px = 256
# Pre-paint img_bc with baseline grey-tan (0.50, 0.39, 0.31) + soft face landmarks in head UV tile
base_rgb = (0.50, 0.39, 0.31)
buf = [base_rgb[0], base_rgb[1], base_rgb[2], 1.0] * (px * px)
for py in range(px):
    v = py / float(px - 1)
    for px_i in range(px):
        u = px_i / float(px - 1)
        if 0.04 <= u <= 0.46 and 0.54 <= v <= 0.96:
            lx = (u - 0.04) / 0.42
            lz = (v - 0.54) / 0.42
            # Soft eyes & mouth corresponding to 3D face coords
            if (abs(lx - 0.36) < 0.10 or abs(lx - 0.64) < 0.10) and abs(lz - 0.52) < 0.07:
                c = (0.14, 0.12, 0.15)
            elif abs(lx - 0.50) < 0.13 and abs(lz - 0.25) < 0.05:
                c = (0.42, 0.18, 0.19)
            else:
                c = base_rgb
            idx = (py * px + px_i) * 4
            buf[idx : idx + 3] = [c[0], c[1], c[2]]

img_bc = bpy.data.images.new("hum_bc", width=px, height=px, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", buf))
img_bc.filepath_raw = cfg["path_bc"]
img_bc.file_format = "PNG"
img_bc.save()

res = bnb_back.aplicar_vista_frontal_pbr_nativo(
    cena, obj, img_bc, cfg["path_bc"], px, "hum_rosto", cfg["front_png"],
    tipo_item="personagem_humanoide", somente_rosto=True,
)
engine_depois = str(cena.render.engine)
Path(cfg["out_json"]).write_text(json.dumps({
    "res": res,
    "poly_count": len(obj.data.polygons),
    "engine_antes": engine_antes,
    "engine_depois": engine_depois,
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_aplicar_vista_frontal_pbr_nativo_somente_rosto_preserva_corpo_maos_e_laterais(tmp_path: Path) -> None:
    front_png = tmp_path / "front_cutout.png"
    path_bc = tmp_path / "bc.png"
    w, h = 256, 256
    im_cut = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im_cut)
    # Full humanoid foreground bbox covering [0..1] in (x, z)
    x0, x1, y0_pil, y1_pil = 16, 239, 12, 243
    # Torso & hand bright contrasting blocks (magenta & cyan) that must NOT leak onto body/hand!
    dr.rectangle((x0, y0_pil, x1, y1_pil), fill=(245, 30, 220, 255))
    dr.rectangle((180, 110, x1, 160), fill=(20, 245, 245, 255))
    # Upper head region (v in [0.85..1.00] -> y_pil near top) with skin + sharp dark eyes/mouth shifted slightly
    head_y0 = y0_pil
    head_y1 = int(y1_pil - 0.85 * (y1_pil - y0_pil))
    dr.rectangle((96, head_y0, 160, head_y1), fill=(215, 165, 130, 255))
    # Eyes + mouth inside upper head (slightly shifted by ~2px to exercise 4-DOF registration)
    dr.rectangle((112, head_y0 + 10, 121, head_y0 + 16), fill=(15, 20, 45, 255))
    dr.rectangle((137, head_y0 + 10, 146, head_y0 + 16), fill=(15, 20, 45, 255))
    dr.rectangle((119, head_y0 + 21, 139, head_y0 + 26), fill=(175, 35, 45, 255))
    im_cut.save(front_png)

    dados = _rodar_blender(
        tmp_path,
        "front_somente_rosto",
        _SCRIPT_FRONT_SOMENTE_ROSTO,
        {"front_png": str(front_png), "path_bc": str(path_bc)},
    )
    res = dados["res"]
    assert dados["poly_count"] >= 50
    assert dados["engine_antes"] != "CYCLES"
    assert dados["engine_depois"] == dados["engine_antes"]
    assert res["vista_front_aplicada"] is True
    assert res["modo_rosto_4dof"] is True
    assert isinstance(res.get("registro_rosto_4dof"), dict)

    # Note: Blender saves PNG with v=0 at bottom -> PIL y = h - 1 - round(v * (h - 1))
    base_srgb = (round(0.50 * 255), round(0.39 * 255), round(0.31 * 255))
    with Image.open(path_bc) as im_out:
        rgb = im_out.convert("RGB")
        px_w, px_h = rgb.size

        def _tile_max_delta(u_lo: float, u_hi: float, v_lo: float, v_hi: float) -> float:
            max_d = 0.0
            for v_i in range(int(v_lo * (px_h - 1)), int(v_hi * (px_h - 1)) + 1):
                y_p = px_h - 1 - v_i
                for u_i in range(int(u_lo * (px_w - 1)), int(u_hi * (px_w - 1)) + 1):
                    p = rgb.getpixel((u_i, y_p))
                    max_d = max(max_d, *(abs(p[c] - base_srgb[c]) / 255.0 for c in range(3)))
            return max_d

        # Interior frontal face (around mouth/eyes in head tile [0.04..0.46, 0.54..0.96])
        face_delta = _tile_max_delta(0.16, 0.34, 0.65, 0.86)
        assert face_delta > 0.05, f"Esperava detalhe projetado no rosto interior, obteve {face_delta}"

        # Torso, outstretched hand, neck, and grazing jawline sidewalls stay untouched
        tol = 2.0 / 255.0 + 1e-6
        assert _tile_max_delta(0.06, 0.22, 0.06, 0.42) <= tol, "Torso foi alterado indevidamente"
        assert _tile_max_delta(0.30, 0.44, 0.06, 0.42) <= tol, "Mao/palma estendida foi alterada"
        assert _tile_max_delta(0.52, 0.66, 0.06, 0.42) <= tol, "Pescoco foi alterado"
        assert _tile_max_delta(0.56, 0.94, 0.56, 0.94) <= tol, "Lateral rasante (N.y < 0.42) foi alterada"


# ------------------------------------------------------------------ 4. multiview_back propagation & skip


def test_mesh_i23d_propaga_multiview_back_em_modelo_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v_f = tmp_path / "front.png"
    v_b = tmp_path / "back.png"
    Image.new("RGBA", (32, 32), (180, 120, 90, 255)).save(v_f)
    Image.new("RGBA", (32, 32), (90, 130, 180, 255)).save(v_b)
    cmeta = {"vistas": {"front": str(v_f), "back": str(v_b)}}
    state = {"mv_back": True}

    def _fake_trellis(_it, dest: Path, _im: Path, _env: dict[str, str], **_kw: Any):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "modelo.glb").write_bytes(_glb_bytes())
        return {"ok": True, "provedor": "trellis2_local", **({"multiview_back": True} if state["mv_back"] else {})}

    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", _fake_trellis)
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {"report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []}  # noqa: E731

    d_true = tmp_path / "mv_true"
    mesh_i23d.executar_i23d_step(
        {"id": "lyra.mv.01", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4},
        d_true, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    modelo_true = json.loads((d_true / "modelo.json").read_text(encoding="utf-8"))
    assert modelo_true.get("multiview_back") is True
    assert "back" in (modelo_true.get("vistas_ortograficas") or {})

    state["mv_back"] = False
    d_false = tmp_path / "mv_false"
    mesh_i23d.executar_i23d_step(
        {"id": "lyra.mv.02", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4},
        d_false, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    modelo_false = json.loads((d_false / "modelo.json").read_text(encoding="utf-8"))
    assert modelo_false.get("multiview_back") is not True
