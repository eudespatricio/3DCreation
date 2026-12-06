"""Independent black-box behavioral tests for saturated metallic PBR calibration in blender/bake_pbr_nativo_blend.py."""

from __future__ import annotations

import sys
import types
from array import array
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ / "blender") not in sys.path:
    sys.path.insert(0, str(RAIZ / "blender"))

import bake_pbr_nativo_blend as bnb  # noqa: E402


class _FakePixels:
    def __init__(self, data: list[float]) -> None:
        self._buf = array("f", data)

    def foreach_get(self, dst: array) -> None:
        dst[:] = self._buf

    def foreach_set(self, src: array) -> None:
        self._buf = array("f", src)


class _FakeImage:
    def __init__(
        self,
        width: int,
        height: int,
        texels_rgba: list[tuple[float, float, float, float]],
        *,
        colorspace: str = "Non-Color",
        source: str = "GENERATED",
        filepath: str = "",
    ) -> None:
        assert len(texels_rgba) == width * height
        self.size = (width, height)
        self.colorspace_settings = types.SimpleNamespace(name=colorspace)
        self.source = source
        self.filepath = filepath
        self.pixels = _FakePixels([c for rgba in texels_rgba for c in rgba])

    def texel_xy(self, x: int, y: int) -> tuple[float, float, float, float]:
        off = (y * self.size[0] + x) * 4
        b = self.pixels._buf
        return (float(b[off]), float(b[off + 1]), float(b[off + 2]), float(b[off + 3]))


def _srgb_to_lin(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _build_patch_bc(
    width: int,
    height: int,
    *,
    linear_payload: bool,
    source: str,
    filepath: str,
) -> _FakeImage:
    gold_srgb = (0.72, 0.56, 0.28)
    ivory_srgb = (0.84, 0.80, 0.73)
    gem_srgb = (0.20, 0.52, 0.88)

    def _enc(rgb: tuple[float, float, float]) -> tuple[float, float, float, float]:
        if linear_payload:
            return (_srgb_to_lin(rgb[0]), _srgb_to_lin(rgb[1]), _srgb_to_lin(rgb[2]), 1.0)
        return (rgb[0], rgb[1], rgb[2], 1.0)

    texels: list[tuple[float, float, float, float]] = []
    for by in range(height):
        for _bx in range(width):
            if by < height // 3:
                texels.append(_enc(gold_srgb))
            elif by < (2 * height) // 3:
                texels.append(_enc(ivory_srgb))
            else:
                texels.append(_enc(gem_srgb))
    return _FakeImage(
        width,
        height,
        texels,
        colorspace="sRGB",
        source=source,
        filepath=filepath,
    )


@pytest.mark.parametrize(
    ("linear_payload", "source", "filepath"),
    [
        (False, "FILE", "albedo_srgb.png"),
        (True, "GENERATED", ""),
    ],
)
def test_metal_saturado_calibra_ouro_couro_marfim_e_gema_azul_com_resolucao_bc_diferente(
    linear_payload: bool,
    source: str,
    filepath: str,
) -> None:
    px_sub = 12
    n_tex = px_sub * px_sub
    nat_texels = [(0.94, 0.18 if (i % 2 == 0) else 0.24, 1.0, 1.0) for i in range(n_tex)]
    ao_texels = [(0.75, 0.75, 0.75, 1.0) for _ in range(n_tex)]
    # frac_dl_met = 2/144 = 0.0139 (< 0.05) across valid front texels
    dl_texels = [(0.65 if i < 2 else 0.05, 0.68, 1.0, 1.0) for i in range(n_tex)]

    img_nat = _FakeImage(px_sub, px_sub, nat_texels)
    img_ao = _FakeImage(px_sub, px_sub, ao_texels)
    img_dl = _FakeImage(px_sub, px_sub, dl_texels)
    img_bc = _build_patch_bc(36, 24, linear_payload=linear_payload, source=source, filepath=filepath)

    res = bnb.modular_hints_pbr_nativo(img_nat, img_ao, px_sub, img_dl_hints=img_dl, img_bc=img_bc)

    assert res["delight_hints_aplicados"] is True
    assert res["metal_saturado_calibrado"] is True
    assert res["nativo_puro_preservado"] is False
    assert res["p50_met"] > 0.85

    for y in range(px_sub):
        for x in range(px_sub):
            met, rough, valid, _ = img_nat.texel_xy(x, y)
            assert valid == pytest.approx(1.0, abs=1e-6)
            if y < 4:
                # Warm champagne gold patch
                assert met >= 0.78
                assert 0.22 <= rough <= 0.46
            elif y < 8:
                # Pale ivory leather patch
                assert met <= 0.20
                assert 0.46 <= rough <= 0.72
            else:
                # Blue diamond accent patch
                assert met <= 0.15
                assert rough <= 0.20


def test_metal_saturado_sem_img_bc_calibra_ouro_puro() -> None:
    px_sub = 10
    n_tex = px_sub * px_sub
    img_nat = _FakeImage(px_sub, px_sub, [(0.92, 0.20, 1.0, 1.0) for _ in range(n_tex)])
    img_ao = _FakeImage(px_sub, px_sub, [(0.70, 0.70, 0.70, 1.0) for _ in range(n_tex)])
    img_dl = _FakeImage(px_sub, px_sub, [(0.02, 0.72, 1.0, 1.0) for _ in range(n_tex)])

    res = bnb.modular_hints_pbr_nativo(img_nat, img_ao, px_sub, img_dl_hints=img_dl, img_bc=None)

    assert res["delight_hints_aplicados"] is True
    assert res["metal_saturado_calibrado"] is True
    assert res["nativo_puro_preservado"] is False
    for y in range(px_sub):
        for x in range(px_sub):
            met, rough, _, _ = img_nat.texel_xy(x, y)
            assert met >= 0.78 - 1e-6
            assert 0.22 - 1e-6 <= rough <= 0.48 + 1e-6


def test_regressao_ferro_lamacento_misto_e_dl_hints_none() -> None:
    px_sub = 10
    n_tex = px_sub * px_sub
    ao_texels = [(0.80, 0.80, 0.80, 1.0) for _ in range(n_tex)]

    # 1) Mixed native ORM: p50_met < 0.55 and p90_met >= 0.70 (ferro_lamacento)
    nat_mixed = [
        (0.06, 0.78, 1.0, 1.0) if i < 65 else ((0.42, 0.46, 1.0, 1.0) if i < 82 else (0.85, 0.26, 1.0, 1.0))
        for i in range(n_tex)
    ]
    dl_high_met = [(0.92, 0.24, 1.0, 1.0) for _ in range(n_tex)]
    img_nat_mix = _FakeImage(px_sub, px_sub, nat_mixed)
    img_ao_mix = _FakeImage(px_sub, px_sub, ao_texels)
    img_dl_mix = _FakeImage(px_sub, px_sub, dl_high_met)
    img_bc_mix = _build_patch_bc(20, 20, linear_payload=False, source="FILE", filepath="mixed.png")

    res_mix = bnb.modular_hints_pbr_nativo(img_nat_mix, img_ao_mix, px_sub, img_dl_hints=img_dl_mix, img_bc=img_bc_mix)
    assert res_mix["p50_met"] < 0.55 and res_mix["p90_met"] >= 0.70
    assert res_mix["delight_hints_aplicados"] is True
    assert res_mix["nativo_puro_preservado"] is False
    assert not res_mix.get("metal_saturado_calibrado")
    # Non-metallic texels (nm < 0.20) must not be contaminated into metal by delight hints
    assert img_nat_mix.texel_xy(0, 0)[0] < 0.25
    assert img_nat_mix.texel_xy(0, 0)[1] >= 0.56
    # Metallic texels (nm >= 0.20) receive calibrated metallic boost
    assert img_nat_mix.texel_xy(5, 7)[0] >= 0.70
    assert img_nat_mix.texel_xy(5, 9)[0] >= 0.80

    # 2) img_dl_hints=None on saturated native metal with varied roughness -> preserved verbatim
    nat_sat_var = [(0.92, 0.22 if (i % 2 == 0) else 0.44, 1.0, 1.0) for i in range(n_tex)]
    img_nat_none_var = _FakeImage(px_sub, px_sub, nat_sat_var)
    res_none_var = bnb.modular_hints_pbr_nativo(img_nat_none_var, _FakeImage(px_sub, px_sub, ao_texels), px_sub, img_dl_hints=None)
    assert res_none_var["delight_hints_aplicados"] is False
    assert not res_none_var.get("metal_saturado_calibrado")
    assert img_nat_none_var.texel_xy(0, 0)[0] == pytest.approx(0.92, abs=1e-6)
    assert img_nat_none_var.texel_xy(0, 0)[1] == pytest.approx(0.22, abs=1e-6)

    # 3) img_dl_hints=None on saturated flat-roughness metal -> preserves metallic >= 0.85, gentle AO modulation
    nat_sat_flat = [(0.92, 0.24, 1.0, 1.0) for _ in range(n_tex)]
    img_nat_none_flat = _FakeImage(px_sub, px_sub, nat_sat_flat)
    res_none_flat = bnb.modular_hints_pbr_nativo(
        img_nat_none_flat,
        _FakeImage(px_sub, px_sub, [(0.25, 0.25, 0.25, 1.0) for _ in range(n_tex)]),
        px_sub,
        img_dl_hints=None,
    )
    assert res_none_flat["delight_hints_aplicados"] is False
    assert not res_none_flat.get("metal_saturado_calibrado")
    assert img_nat_none_flat.texel_xy(0, 0)[0] == pytest.approx(0.92, abs=1e-6)
    assert img_nat_none_flat.texel_xy(0, 0)[1] > 0.24
