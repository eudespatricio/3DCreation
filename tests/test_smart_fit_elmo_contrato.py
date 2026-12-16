"""Smart fit elmo contrato. """

from __future__ import annotations

import math
import re
import sys
import types
from types import SimpleNamespace

import pytest
from blender import smart_fit, smart_fit_elmo

from forge3d import profiles
from forge3d.qc_gates import _avaliar_g2
from tests.test_smart_fit_elmo import (
    POST_IMPORT_RIG_GD,
)
from tests.test_smart_fit_elmo import (
    _elmo_bundle as _elmo_bundle,
)

# ------------------------------------------------------------------ 1. Pure-Python unit contract tests


def test_normalizar_subtipo() -> None:
    assert smart_fit_elmo.HAS_BPY is False
    assert callable(smart_fit.posicionar_e_moldar_elmo)

    for alias in ("diadema", "circlet", "anel", "tiara", " Tiara ", "CIRCLET"):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "tiara"
    for alias in ("crown", "coroa", "Crown", " COROA "):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "coroa"
    for alias in ("helmet", "helm", "elmo", "capacete", "HELMET", " Helm "):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "capacete"
    for unknown in ("", "auto", "capuz", "hat", "desconhecido"):
        assert smart_fit_elmo._normalizar_subtipo(unknown) == "auto"


def test_detectar_subtipo_e_medir_cavidade_elmo() -> None:
    pts_tiara: list[tuple[float, float, float]] = []
    pts_coroa: list[tuple[float, float, float]] = []
    pts_helm: list[tuple[float, float, float]] = []
    for i in range(24):
        ang = 2.0 * math.pi * (i / 24.0)
        ca, sa = math.cos(ang), math.sin(ang)
        for z in (0.0, 0.036):
            pts_tiara.extend([(0.1275 * ca, 0.1275 * sa, z), (0.1425 * ca, 0.1425 * sa, z)])
        for z in (0.0, 0.09, 0.18):
            pts_coroa.extend([(0.125 * ca, 0.125 * sa, z), (0.145 * ca, 0.145 * sa, z)])
        for k in range(6):
            alpha = 0.5 * math.pi * (k / 5.0)
            ri, ro = 0.125 * math.cos(alpha), 0.145 * math.cos(alpha)
            zi, zo = 0.10 + 0.12 * math.sin(alpha), 0.10 + 0.14 * math.sin(alpha)
            pts_helm.extend([(ri * ca, ri * sa, zi), (ro * ca, ro * sa, zo)])

    assert smart_fit_elmo._detectar_subtipo_elmo(pts_tiara) == "tiara"
    assert smart_fit_elmo._detectar_subtipo_elmo(pts_coroa) == "coroa"
    assert smart_fit_elmo._detectar_subtipo_elmo(pts_helm) == "capacete"

    cav = smart_fit_elmo._medir_cavidade_elmo(pts_tiara, "tiara", n_sectors=24)
    assert math.isclose(2.0 * cav["piece_rx_in"], 0.255, abs_tol=0.01)
    assert math.isclose(2.0 * cav["piece_ry_in"], 0.255, abs_tol=0.01)


def test_suavizar_perfil_polar_preserva_elipse_e_amortece_pico() -> None:
    n = 24
    const_out = smart_fit_elmo._suavizar_perfil_polar([0.105] * n, harmonicos=3)
    assert len(const_out) == n
    assert all(math.isfinite(v) and abs(v - 0.105) <= 1e-6 for v in const_out)

    a, b = 0.098, 0.118
    ellipse = [
        1.0 / math.hypot(math.cos(2.0 * math.pi * i / n) / a, math.sin(2.0 * math.pi * i / n) / b)
        for i in range(n)
    ]
    smoothed = smart_fit_elmo._suavizar_perfil_polar(ellipse, harmonicos=3)
    assert len(smoothed) == n
    assert all(math.isfinite(v) and v > 0.0 for v in smoothed)
    assert max(abs(s - e) for s, e in zip(smoothed, ellipse)) <= 0.0015

    spike_idx, spike_amp = 5, 0.080
    spiked = list(ellipse)
    spiked[spike_idx] += spike_amp
    smoothed_spiked = smart_fit_elmo._suavizar_perfil_polar(spiked, harmonicos=3)
    assert len(smoothed_spiked) == n
    assert all(math.isfinite(v) and v > 0.0 for v in smoothed_spiked)
    assert abs(smoothed_spiked[spike_idx] - ellipse[spike_idx]) <= 0.50 * spike_amp


def test_interpolar_setores_vazios_c_arch() -> None:
    n = 24
    gap_indices = {15, 16, 17, 18, 19, 20}
    vals: list[float | None] = [
        None if i in gap_indices else (0.102 + 0.010 * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    ]
    filled = smart_fit_elmo._interpolar_setores_vazios(vals)
    assert len(filled) == n
    assert all(math.isfinite(v) and v > 0.0 for v in filled)
    for i, orig in enumerate(vals):
        if orig is not None:
            assert abs(filled[i] - orig) <= 1e-9

    left_edge, right_edge = vals[14], vals[21]
    assert left_edge is not None and right_edge is not None
    lo, hi = min(left_edge, right_edge), max(left_edge, right_edge)
    for i in sorted(gap_indices):
        assert lo - 1e-6 <= filled[i] <= hi + 1e-6

    seq = [filled[14], *(filled[i] for i in range(15, 21)), filled[21]]
    assert max(abs(b - a) for a, b in zip(seq, seq[1:])) <= abs(right_edge - left_edge) + 1e-6

    wrap_gap = {22, 23, 0, 1, 2, 3}
    vals_wrap: list[float | None] = [
        None if i in wrap_gap else (0.105 + 0.008 * math.cos(2.0 * math.pi * i / n))
        for i in range(n)
    ]
    filled_wrap = smart_fit_elmo._interpolar_setores_vazios(vals_wrap)
    assert len(filled_wrap) == n and all(math.isfinite(v) and v > 0.0 for v in filled_wrap)


def test_sincronizar_pos_smart_fit_elmo_rig_none(monkeypatch: pytest.MonkeyPatch) -> None:
    mod_mu = types.ModuleType("mathutils")
    mod_mu.Vector, mod_mu.Matrix, mod_mu.Quaternion = object, object, object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "bpy", types.ModuleType("bpy"))
    monkeypatch.setitem(sys.modules, "bmesh", types.ModuleType("bmesh"))
    monkeypatch.setitem(sys.modules, "mathutils", mod_mu)
    pre_mods = set(sys.modules)
    bl_pkg = sys.modules.get("blender")
    pre_bl_attrs = set(vars(bl_pkg)) if bl_pkg is not None else set()
    try:
        from blender import postprocess_export_pipe as pep

        obj = SimpleNamespace(vertex_groups=[])
        _, _, esc_on = pep._sincronizar_pos_smart_fit(
            obj, rig_obj=None, grupos={}, info_gerada={"smart_fit": {"posicionar_elmo": {"aplicado": True}}},
            esqueleto_efetivo=None, escala_preservada=False,
        )
        assert esc_on is True
        _, _, esc_off = pep._sincronizar_pos_smart_fit(
            obj, rig_obj=None, grupos={}, info_gerada={"smart_fit": {"posicionar_elmo": {"aplicado": False}}},
            esqueleto_efetivo=None, escala_preservada=False,
        )
        assert esc_off is False
    finally:
        for name in list(sys.modules):
            if name not in pre_mods:
                sys.modules.pop(name, None)
        if bl_pkg is not None:
            for attr in list(vars(bl_pkg)):
                if attr not in pre_bl_attrs:
                    delattr(bl_pkg, attr)


@pytest.mark.parametrize(("altura_real", "altura_esperada"), [(0.085, 0.10), (0.31, 0.22)])
def test_g2_escala_preservada_elmo_rigido_encolhido_e_ampliado(altura_real: float, altura_esperada: float) -> None:
    perfil = profiles.carregar("godot4")
    item = {
        "id": "equip.elmo.teste", "tipo": "prop_estatico", "parte": "elmo",
        "altura_metros": altura_esperada, "pivot": "base", "anexo": {"parte": "elmo", "skinned": False},
    }
    info = {"bbox_m": [0.21, altura_real, 0.25], "min": [-0.105, 0.0, -0.125], "max": [0.105, altura_real, 0.125]}
    gate, _ = _avaliar_g2({}, b"", item, perfil, info, {"escala_preservada": True, "bbox_m": info["bbox_m"]}, 1.0, True)
    assert gate["status"] == "ok" and gate["medido"].get("escala_preservada") is True, gate
    gate_sem, _ = _avaliar_g2({}, b"", item, perfil, info, {"bbox_m": info["bbox_m"]}, 1.0, True)
    assert gate_sem["status"] == "falhou"


def test_post_import_rig_gd_contrato_elmo_adaptativo() -> None:
    src = POST_IMPORT_RIG_GD.read_text(encoding="utf-8")
    assert re.search(r"static\s+func\s+_medir_envelope_cabeca_skel\s*\(", src)

    m_aj = re.search(r"static\s+func\s+ajustar_elmo_a_cabeca\s*\((?s:.*?)(?=\nstatic\s+func\s+|\Z)", src)
    assert m_aj is not None, "ajustar_elmo_a_cabeca nao definida em post_import_rig.gd"
    aj_body = m_aj.group(0)
    assert re.search(r"_basis_orthonormal_positiva\([^)]*\)\s*\*\s*Basis\.from_scale\(Vector3\(sx, sy, sz\)\)", aj_body)
    assert not re.search(r"\.\s*(?:scaled(?:_local)?|from_scale)\s*\(\s*Vector3\s*\([^)]*-", aj_body)
    assert not re.search(r"\bscale\s*=\s*Vector3\s*\([^)]*-", aj_body)
    assert "smart_fit" in aj_body and "corpo_glb" in aj_body and "0.12" in aj_body

    m_mc = re.search(r"static\s+func\s+montar_character_body\s*\((?s:.*?)(?=\nstatic\s+func\s+)", src)
    assert m_mc is not None, "montar_character_body nao definida em post_import_rig.gd"
    mc_body = m_mc.group(0)
    assert re.search(r"""["']elmo["']""", mc_body) and "ajustar_elmo_a_cabeca(" in mc_body
