"""Torso glb. """

from __future__ import annotations

import importlib.util
from types import SimpleNamespace
from typing import Any

from tests.test_torso_decimate_front_feather_sss import (
    RAIZ,
)
from tests.test_torso_decimate_front_feather_sss import (
    _isolar_forge3d as _isolar_forge3d,
)

# =====================================================================
# Target 5: trellis2_infer._executar_to_glb_seguro at decimation_target=100000
# =====================================================================


def _construir_faces_bordas(bordas_abertas: int, total_arestas: int) -> list[tuple[int, int, int]]:
    """Builds a pure triangle list whose exact (open, total) edge counts equal (bordas_abertas, total_arestas)."""
    assert bordas_abertas >= 4 and bordas_abertas % 2 == 0
    k = (bordas_abertas - 2) // 2
    faces: list[tuple[int, int, int]] = []
    for i in range(k):
        a, b, c, d = 2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 3
        faces.append((a, b, d))
        faces.append((a, d, c))
    v_off = 2 * k + 2
    rem = total_arestas - (4 * k + 1)
    assert rem >= 0

    while rem % 3 != 0:
        assert rem >= 13
        o = v_off
        faces.extend([
            (o + 4, o + 0, o + 1), (o + 4, o + 1, o + 2), (o + 4, o + 2, o + 3), (o + 4, o + 3, o + 0),
            (o + 5, o + 1, o + 0), (o + 5, o + 2, o + 1), (o + 5, o + 3, o + 2), (o + 5, o + 0, o + 3),
            (o + 0, o + 2, o + 1), (o + 0, o + 2, o + 3),
        ])
        v_off += 6
        rem -= 13

    if rem % 6 == 3:
        assert rem >= 9
        o = v_off
        faces.extend([
            (o + 3, o + 0, o + 1), (o + 3, o + 1, o + 2), (o + 3, o + 2, o + 0),
            (o + 4, o + 1, o + 0), (o + 4, o + 2, o + 1), (o + 4, o + 0, o + 2),
        ])
        v_off += 5
        rem -= 9

    assert rem % 6 == 0
    for _ in range(rem // 6):
        o = v_off
        faces.extend([(o, o + 1, o + 2), (o, o + 2, o + 3), (o, o + 3, o + 1), (o + 1, o + 3, o + 2)])
        v_off += 4
    return faces


def test_executar_to_glb_seguro_limiar_bordas_decimation_100k() -> None:
    caminho = RAIZ / "tools" / "trellis2_infer.py"
    spec = importlib.util.spec_from_file_location("_tools_t2_infer_dec100k", caminho)
    assert spec is not None and spec.loader is not None
    t2_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t2_mod)

    mesh_out = SimpleNamespace(vertices=[1], faces=[1], attrs="a", coords="c", layout={}, voxel_size=0.01)
    closed_faces = [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)]

    def _rodar_caso(faces_primeira: list[tuple[int, int, int]]) -> tuple[Any, dict[str, Any], int, list[Any]]:
        rnb_flags: list[Any] = []
        calls = 0

        def fake_rnb(grid: Any, band: float = 1.0, remove_inner_faces: bool = False) -> str:
            rnb_flags.append(remove_inner_faces)
            return f"dc:{grid}:{remove_inner_faces}"

        class FakeCuMesh:
            def uv_unwrap(self, *_a: Any, **_kw: Any) -> str:
                return "uv_ok"

        cumesh_mod = SimpleNamespace(remeshing=SimpleNamespace(remesh_narrow_band_dc=fake_rnb), CuMesh=FakeCuMesh)

        def fake_to_glb(**_kw: Any) -> Any:
            nonlocal calls
            calls += 1
            cumesh_mod.remeshing.remesh_narrow_band_dc("g", 1.0)
            cumesh_mod.CuMesh().uv_unwrap()
            return SimpleNamespace(faces=faces_primeira if calls == 1 else closed_faces, tag=f"call_{calls}")

        glb, meta = t2_mod._executar_to_glb_seguro(
            SimpleNamespace(postprocess=SimpleNamespace(to_glb=fake_to_glb)),
            cumesh_mod,
            mesh_out,
            decimation_target=100000,
            texture_size=1024,
            remesh=True,
            remesh_project=0.9,
            timeout_s=5.0,
        )
        return glb, meta, calls, rnb_flags

    # Case A: 788 open edges out of 144324 total edges (~0.55%, <= max(500, 100000*0.015)=1500) -> no fallback
    faces_a = _construir_faces_bordas(788, 144324)
    glb_a, meta_a, calls_a, flags_a = _rodar_caso(faces_a)
    assert calls_a == 1 and flags_a == [True] and glb_a.tag == "call_1"
    assert meta_a["bordas_abertas"] == 788 and meta_a["arestas_totais"] == 144324
    assert abs(meta_a["frac_bordas_abertas"] - (788.0 / 144324.0)) < 1e-5
    assert meta_a["remove_inner_faces_aplicado"] is True
    assert meta_a["remove_inner_faces_fallback"] is False

    # Case B1: 1600 open edges out of 144324 total edges (> 1500) -> triggers fallback
    faces_b1 = _construir_faces_bordas(1600, 144324)
    glb_b1, meta_b1, calls_b1, flags_b1 = _rodar_caso(faces_b1)
    assert calls_b1 == 2 and flags_b1 == [True, False] and glb_b1.tag == "call_2"
    assert meta_b1["bordas_abertas_com_remove_inner_faces"] == 1600
    assert meta_b1["remove_inner_faces_fallback"] is True
    assert meta_b1["remove_inner_faces_aplicado"] is False

    # Case B2: >5% open ratio (200/2000 = 10%) even when <= 1500 -> also triggers fallback
    faces_b2 = _construir_faces_bordas(200, 2000)
    glb_b2, meta_b2, calls_b2, flags_b2 = _rodar_caso(faces_b2)
    assert calls_b2 == 2 and flags_b2 == [True, False] and glb_b2.tag == "call_2"
    assert meta_b2["bordas_abertas_com_remove_inner_faces"] == 200
    assert meta_b2["remove_inner_faces_fallback"] is True
    assert meta_b2["remove_inner_faces_aplicado"] is False
