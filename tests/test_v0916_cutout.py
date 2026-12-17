"""V0916 cutout. """

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import cutout_clean
import pose_guard
import pytest
from PIL import Image, ImageDraw

from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    TOOLS_DIR,
    VENV_I23D_PY,
)
from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    _isolar_forge3d as _isolar_forge3d,
)

# ------------------------------------------------------------------ 4. Inter-Finger Studio Webbing Cleanup


def _criar_cenario_dedos_estudio() -> tuple[Image.Image, Image.Image, dict[str, tuple[int, int, int, int]]]:
    """128x128 synthetic studio scene with webbing pocket, linen torso, interior pocket, and large armor plate."""
    bg = (191, 191, 191, 255)
    orig = Image.new("RGBA", (128, 128), bg)
    rec = Image.new("RGBA", (128, 128), (0, 0, 0, 0))

    boxes = {
        "armor": (10, 15, 50, 105),  # 40x90 = 3600 px (> 40% fg)
        "linen": (50, 15, 95, 105),  # 45x90 = 4050 px
        "interior": (70, 55, 75, 60),  # 5x5 = 25 px inside linen (>15px from ext)
        "finger1": (95, 30, 115, 38),  # 20x8 = 160 px
        "finger2": (95, 44, 115, 52),  # 20x8 = 160 px
        "webbing": (95, 38, 108, 44),  # 13x6 = 78 px (< 1% fg), touches ext at x=108
    }
    colors = {
        "armor": (191, 191, 191, 255),
        "linen": (212, 204, 190, 255),
        "interior": (191, 191, 191, 255),
        "finger1": (215, 175, 155, 255),
        "finger2": (215, 175, 155, 255),
        "webbing": (190, 185, 182, 255),
    }

    draw_orig = ImageDraw.Draw(orig)
    draw_rec = ImageDraw.Draw(rec)
    for k in ("armor", "linen", "interior", "finger1", "finger2", "webbing"):
        x0, y0, x1, y1 = boxes[k]
        col = colors[k]
        draw_orig.rectangle((x0, y0, x1 - 1, y1 - 1), fill=col)
        draw_rec.rectangle((x0, y0, x1 - 1, y1 - 1), fill=col)
    return rec, orig, boxes


def _assert_cenario_bolsos_limpo(limpo: Image.Image, boxes: dict[str, tuple[int, int, int, int]]) -> None:
    px = limpo.load()
    assert px is not None

    # 1. Small neutral webbing pocket between fingers MUST be erased (alpha == 0)
    wx0, wy0, wx1, wy1 = boxes["webbing"]
    web_alphas = [px[x, y][3] for y in range(wy0, wy1) for x in range(wx0, wx1)]
    assert max(web_alphas) == 0, f"Bolso entre dedos nao apagado: max_alpha={max(web_alphas)}"

    # 2. Warm off-white linen torso touching exterior MUST stay 100% opaque (exclude interior highlight box)
    lx0, ly0, lx1, ly1 = boxes["linen"]
    ix0, iy0, ix1, iy1 = boxes["interior"]
    for y in range(ly0, ly1):
        for x in range(lx0, lx1):
            if ix0 <= x < ix1 and iy0 <= y < iy1:
                continue
            assert px[x, y][3] >= 160, f"Torso linho perdido em ({x},{y}): alpha={px[x, y][3]}"

    # 3. Interior neutral highlight pocket surrounded by foreground MUST stay 100% opaque
    int_alphas = [px[x, y][3] for y in range(iy0, iy1) for x in range(ix0, ix1)]
    assert min(int_alphas) >= 160, f"Buraco criado em highlight interior: min_alpha={min(int_alphas)}"

    # 4. Large neutral-grey armor plate (>2% fg) touching exterior MUST stay 100% opaque
    ax0, ay0, ax1, ay1 = boxes["armor"]
    arm_alphas = [px[x, y][3] for y in range(ay0, ay1) for x in range(ax0, ax1)]
    assert min(arm_alphas) >= 160, f"Armadura cinza grande apagada: min_alpha={min(arm_alphas)}"


def test_contract4_limpar_bolsos_fundo_borda_pure_pil() -> None:
    assert cutout_clean._TEM_CV2 is False
    rec, orig, boxes = _criar_cenario_dedos_estudio()
    limpo, n_erased = cutout_clean.limpar_bolsos_fundo_borda(rec, orig, (191, 191, 191))
    assert n_erased == (108 - 95) * (44 - 38)
    _assert_cenario_bolsos_limpo(limpo, boxes)


@pytest.mark.recursos
def test_contract4_limpar_bolsos_fundo_borda_cv2_numpy_subprocess(tmp_path: Path) -> None:
    if not VENV_I23D_PY.is_file():
        pytest.skip("venv-i23d com cv2+numpy nao disponivel")

    rec, orig, boxes = _criar_cenario_dedos_estudio()
    rec_path = tmp_path / "rec.png"
    orig_path = tmp_path / "orig.png"
    out_path = tmp_path / "out.png"
    rec.save(rec_path)
    orig.save(orig_path)

    script = tmp_path / "run_cv2_cutout.py"
    script.write_text(
        f"""
import json, sys
from PIL import Image
sys.path.insert(0, {str(TOOLS_DIR)!r})
import cutout_clean

assert cutout_clean._TEM_CV2 is True
rec = Image.open({str(rec_path)!r})
orig = Image.open({str(orig_path)!r})
limpo, n_erased = cutout_clean.limpar_bolsos_fundo_borda(rec, orig, (191, 191, 191))
limpo.save({str(out_path)!r})
print(json.dumps({{"erased": n_erased}}))
""",
        encoding="utf-8",
    )
    proc = subprocess.run([str(VENV_I23D_PY), str(script)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Falha cv2 venv-i23d:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["erased"] == (108 - 95) * (44 - 38)
    with Image.open(out_path) as out_im:
        _assert_cenario_bolsos_limpo(out_im.convert("RGBA"), boxes)


def test_contract4_pose_guard_reports_bolsos_fundo_removidos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FORGE3D_REMBG_MODELO", raising=False)
    monkeypatch.setenv("FORGE3D_CUTOUT_FAST_STUDIO", "0")

    rec, orig, _boxes = _criar_cenario_dedos_estudio()
    src_png = tmp_path / "studio_fingers.png"
    out_png = tmp_path / "cutout_fingers.png"
    orig.save(src_png, format="PNG")

    rec_alpha = rec.getchannel("A")

    def _fake_remove(rgba: Image.Image, session: Any = None) -> Image.Image:
        _ = session
        res = rgba.copy()
        res.putalpha(rec_alpha)
        return res

    fake_rembg = types.SimpleNamespace(new_session=lambda m, **kw: (m, kw), remove=_fake_remove)
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    res = pose_guard.decompor_silhueta_arma(src_png, out_png)
    assert res["ok"] is True
    assert "bolsos_fundo_removidos" in res
    assert res["bolsos_fundo_removidos"] == (108 - 95) * (44 - 38)
    assert out_png.is_file()
