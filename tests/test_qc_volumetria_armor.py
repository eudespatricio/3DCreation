"""Independent behavioral contract tests for G15b paired and hollow armor volumetry."""

from __future__ import annotations

import json
import math
import struct
from typing import Any

import pytest

from forge3d import qc_glb, qc_volumetria


def _eval_glb(
    verts: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    item: dict[str, Any],
    *,
    permitir_pares_smartfit: bool = True,
) -> dict[str, Any]:
    """Pack geometry into a custom-contract GLB in memory and evaluate G15b."""
    assert len(tris) > 48
    pos_bin = b"".join(struct.pack("<fff", *p) for p in verts)
    idx_bin = b"".join(struct.pack("<III", *t) for t in tris)
    raw_bin = pos_bin + idx_bin
    gltf = {
        "asset": {"version": "2.0", "generator": "custom-contract"},
        "buffers": [{"byteLength": len(raw_bin)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bin)}, {"buffer": 0, "byteOffset": len(pos_bin), "byteLength": len(idx_bin)}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(verts), "type": "VEC3",
             "min": [min(p[i] for p in verts) for i in range(3)], "max": [max(p[i] for p in verts) for i in range(3)]},
            {"bufferView": 1, "componentType": 5125, "count": len(tris) * 3, "type": "SCALAR"},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "nodes": [{"mesh": 0}],
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * (-len(jb) % 4)
    raw = struct.pack("<III", 0x46546C67, 2, 28 + len(jb) + len(raw_bin)) + struct.pack("<II", len(jb), 0x4E4F534A) + jb
    raw += struct.pack("<II", len(raw_bin), 0x004E4942) + raw_bin
    parsed_gltf, binario = qc_glb.ler_glb_bin(raw)
    return qc_volumetria.avaliar_volumetria_glb(
        parsed_gltf, binario, item, {}, permitir_pares_smartfit=permitir_pares_smartfit
    )


def _subdivided_box(
    x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, *, n: int = 2, offset: int = 0
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Build a closed watertight axis-aligned box subdivided n x n per face."""
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    pts: dict[tuple[int, int, int], int] = {}

    def vid(ix: int, iy: int, iz: int) -> int:
        k = (ix, iy, iz)
        if k not in pts:
            pts[k] = offset + len(verts)
            verts.append((x0 + (x1 - x0) * ix / n, y0 + (y1 - y0) * iy / n, z0 + (z1 - z0) * iz / n))
        return pts[k]

    for i in range(n):
        for j in range(n):
            for a, b, c, d in (
                (vid(0, i, j), vid(0, i, j + 1), vid(0, i + 1, j + 1), vid(0, i + 1, j)),
                (vid(n, i, j), vid(n, i + 1, j), vid(n, i + 1, j + 1), vid(n, i, j + 1)),
                (vid(i, 0, j), vid(i + 1, 0, j), vid(i + 1, 0, j + 1), vid(i, 0, j + 1)),
                (vid(i, n, j), vid(i, n, j + 1), vid(i + 1, n, j + 1), vid(i + 1, n, j)),
                (vid(i, j, 0), vid(i, j + 1, 0), vid(i + 1, j + 1, 0), vid(i + 1, j, 0)),
                (vid(i, j, n), vid(i + 1, j, n), vid(i + 1, j + 1, n), vid(i, j + 1, n)),
            ):
                tris.extend(((a, b, c), (a, c, d)))
    return verts, tris


def _tube_shell(
    ring_o: list[tuple[float, float]], ring_i: list[tuple[float, float]], height: float, *, seg_y: int = 1
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Build a closed double-walled open-top/open-bottom tube from CCW 2D rings."""
    seg = len(ring_o)
    verts = [(x, height * iy / seg_y, z) for iy in range(seg_y + 1) for ring in (ring_o, ring_i) for x, z in ring]
    tris: list[tuple[int, int, int]] = []
    for iy in range(seg_y):
        bo, bi, uo, ui = 2 * iy * seg, (2 * iy + 1) * seg, 2 * (iy + 1) * seg, (2 * iy + 3) * seg
        for s in range(seg):
            n = (s + 1) % seg
            tris.extend(((bo + s, uo + s, uo + n), (bo + s, uo + n, bo + n), (bi + s, ui + n, ui + s), (bi + s, bi + n, ui + n)))
    bo0, bi0, to0, ti0 = 0, seg, 2 * seg_y * seg, (2 * seg_y + 1) * seg
    for s in range(seg):
        n = (s + 1) % seg
        tris.extend(((to0 + s, ti0 + s, ti0 + n), (to0 + s, ti0 + n, to0 + n), (bo0 + s, bi0 + n, bi0 + s), (bo0 + s, bo0 + n, bi0 + n)))
    return verts, tris


def _ellipse_ring(rx: float, rz: float, seg: int = 24) -> list[tuple[float, float]]:
    return [(rx * math.cos(2.0 * math.pi * s / seg), rz * math.sin(2.0 * math.pi * s / seg)) for s in range(seg)]


def _open_back_arc(rx: float, rz: float, height: float, seg: int = 32) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Build a single-walled front arc (missing back wall) for negative cuirass checks."""
    st = seg + 1
    verts = [(rx * math.cos(math.pi + math.pi * s / seg), height * r / 2.0, rz * math.sin(math.pi + math.pi * s / seg)) for r in range(3) for s in range(st)]
    tris = [t for r in range(2) for s in range(seg) for t in ((r * st + s, (r + 1) * st + s, (r + 1) * st + s + 1), (r * st + s, (r + 1) * st + s + 1, r * st + s + 1))]
    return verts, tris


def _paired_tilted_shells(
    verts: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    height: float,
    x_bottom: float,
    x_top: float,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Duplicate a limb shell into symmetric left/right A-pose halves tilted in X."""
    dx_tilt = x_top - x_bottom
    vl = [(-x_bottom - dx_tilt * (y / height) + x, y, z) for x, y, z in verts]
    vr = [(x_bottom + dx_tilt * (y / height) + x, y, z) for x, y, z in verts]
    n = len(verts)
    tr = [(a + n, b + n, c + n) for a, b, c in tris]
    return vl + vr, tris + tr


@pytest.mark.parametrize("parte", ["ombreiras", "luvas", "botas"])
def test_paired_armor_spread_depth_passes_and_flat_fails(parte: str) -> None:
    """Paired spread armor uses per-half width for depth_ratio_z while flat pairs fail."""
    item = {"id": f"equip.{parte}.01", "tipo": "equipamento", "parte": parte, "rota": "i23d"}
    v_l, t_l = _subdivided_box(-0.33, -0.17, 0.0, 0.14, -0.035, 0.035)
    v_r, t_r = _subdivided_box(0.17, 0.33, 0.0, 0.14, -0.035, 0.035, offset=len(v_l))
    res_ok = _eval_glb(v_l + v_r, t_l + t_r, item)
    assert res_ok["aplicavel"] is True and res_ok["aprovado"] is True and res_ok["motivos"] == [] and res_ok["depth_ratio_z"] > 0.40
    vf_l, tf_l = _subdivided_box(-0.33, -0.17, 0.0, 0.14, -0.0025, 0.0025)
    vf_r, tf_r = _subdivided_box(0.17, 0.33, 0.0, 0.14, -0.0025, 0.0025, offset=len(vf_l))
    res_flat = _eval_glb(vf_l + vf_r, tf_l + tf_r, item)
    assert res_flat["aprovado"] is False and "colapso_profundidade_z" in res_flat["motivos"]


def test_hollow_cuirass_shell_passes_and_defective_shells_fail() -> None:
    """Closed wearable hollow cuirass passes volume_baixo_aabb; open-back/collapsed shells fail."""
    item = {"id": "equip.peitoral.01", "tipo": "equipamento", "parte": "peitoral", "permitir_vazado": True, "rota": "i23d"}
    res_ok = _eval_glb(*_tube_shell(_ellipse_ring(0.18, 0.14), _ellipse_ring(0.175, 0.136), 0.55), item)
    assert 0.028 <= res_ok["aabb_fill"] <= 0.058 and res_ok["aabb_fill"] < 0.06
    assert res_ok["aprovado"] is True and "volume_baixo_aabb" not in res_ok["motivos"] and res_ok["motivos"] == []
    res_ob = _eval_glb(*_open_back_arc(0.18, 0.14, 0.55), item)
    assert res_ob["aprovado"] is False and res_ob["back_cov"] < 0.90 and "cavidade_ou_cobertura_traseira" in res_ob["motivos"]
    res_flat = _eval_glb(*_tube_shell(_ellipse_ring(0.18, 0.008), _ellipse_ring(0.175, 0.005), 0.55), item)
    assert res_flat["aprovado"] is False and "colapso_profundidade_z" in res_flat["motivos"]


def test_hollow_box_non_armor_or_without_permitir_vazado_fails() -> None:
    """Hollow shell exemption requires both an armor part and permitir_vazado=True."""
    ro = [(0.18, -0.14), (0.18, 0.14), (-0.18, 0.14), (-0.18, -0.14)]
    ri = [(0.176, -0.136), (0.176, 0.136), (-0.176, 0.136), (-0.176, -0.136)]
    v_box, t_box = _tube_shell(ro, ri, 0.55, seg_y=3)
    res_ok = _eval_glb(v_box, t_box, {"id": "arm.ok", "parte": "peitoral", "permitir_vazado": True, "rota": "i23d"})
    assert res_ok["aprovado"] is True and res_ok["aabb_fill"] < 0.06
    res_nv = _eval_glb(v_box, t_box, {"id": "arm.nv", "parte": "peitoral", "permitir_vazado": False, "rota": "i23d"})
    assert res_nv["aprovado"] is False and "volume_baixo_aabb" in res_nv["motivos"]
    res_na = _eval_glb(v_box, t_box, {"id": "prop.01", "tipo": "prop_estatico", "permitir_vazado": True, "rota": "i23d"})
    assert res_na["aprovado"] is False and "volume_baixo_aabb" in res_na["motivos"]


@pytest.mark.parametrize("parte", ["calcas", "peitoral"])
def test_hollow_armor_shell_with_apose_flag_disabled(parte: str) -> None:
    """Hollow armor shell still passes when A-pose disables smart-fit pair spread; defects still fail."""
    v_ok, t_ok = _tube_shell(_ellipse_ring(0.18, 0.14), _ellipse_ring(0.175, 0.136), 0.55)
    base_item: dict[str, Any] = {
        "id": f"equip.{parte}.apose",
        "tipo": "equipamento",
        "parte": parte,
        "permitir_vazado": True,
        "rota": "i23d",
    }
    res_ok = _eval_glb(v_ok, t_ok, base_item, permitir_pares_smartfit=False)
    assert res_ok["aplicavel"] is True
    assert 0.025 <= res_ok["aabb_fill"] < 0.06 and res_ok["shell_solidity"] < 0.11
    assert res_ok["depth_ratio_z"] >= 0.25 and res_ok["z_fill_ratio"] >= 0.35
    assert res_ok["front_cov"] >= 0.90 and res_ok["back_cov"] >= 0.90 and res_ok["thin_slice_frac"] <= 0.25
    assert res_ok["aprovado"] is True and "volume_baixo_aabb" not in res_ok["motivos"] and res_ok["motivos"] == []

    res_nv = _eval_glb(v_ok, t_ok, {**base_item, "permitir_vazado": False}, permitir_pares_smartfit=False)
    assert res_nv["aprovado"] is False and "volume_baixo_aabb" in res_nv["motivos"]

    res_prop = _eval_glb(
        v_ok,
        t_ok,
        {"id": "prop.apose.01", "tipo": "prop_estatico", "permitir_vazado": True, "rota": "i23d"},
        permitir_pares_smartfit=False,
    )
    assert res_prop["aprovado"] is False and "volume_baixo_aabb" in res_prop["motivos"]

    v_ob, t_ob = _open_back_arc(0.18, 0.14, 0.55)
    res_ob = _eval_glb(v_ob, t_ob, base_item, permitir_pares_smartfit=False)
    assert res_ob["aprovado"] is False and "cavidade_ou_cobertura_traseira" in res_ob["motivos"]

    v_fl, t_fl = _tube_shell(_ellipse_ring(0.18, 0.008), _ellipse_ring(0.175, 0.005), 0.55)
    res_fl = _eval_glb(v_fl, t_fl, base_item, permitir_pares_smartfit=False)
    assert res_fl["aprovado"] is False and "colapso_profundidade_z" in res_fl["motivos"]


@pytest.mark.parametrize("parte", ["luvas", "botas", "ombreiras"])
def test_paired_hollow_thin_shell_armor_passes_and_requires_metadata(parte: str) -> None:
    """Tilted A-pose 1.2mm paired hollow shells pass only with permitir_vazado and armor parte."""
    h = 0.28
    v_ok, t_ok = _paired_tilted_shells(
        *_tube_shell(_ellipse_ring(0.032, 0.042), _ellipse_ring(0.0308, 0.0408), h, seg_y=4),
        h,
        0.34,
        0.20,
    )
    base_item: dict[str, Any] = {
        "id": f"equip.{parte}.hollow",
        "tipo": "equipamento",
        "parte": parte,
        "permitir_vazado": True,
        "rota": "i23d",
    }
    res_ok = _eval_glb(v_ok, t_ok, base_item)
    assert res_ok["aplicavel"] is True
    assert res_ok["aabb_fill"] < 0.025 and 0.055 <= res_ok["shell_solidity"] <= 0.105
    assert res_ok["depth_ratio_z"] >= 0.25 and res_ok["z_fill_ratio"] >= 0.22
    assert res_ok["front_cov"] >= 0.90 and res_ok["back_cov"] >= 0.90 and res_ok["thin_slice_frac"] <= 0.20
    assert res_ok["aprovado"] is True and "volume_baixo_aabb" not in res_ok["motivos"] and res_ok["motivos"] == []

    res_nv = _eval_glb(v_ok, t_ok, {**base_item, "permitir_vazado": False})
    assert res_nv["aprovado"] is False and "volume_baixo_aabb" in res_nv["motivos"]

    res_prop = _eval_glb(
        v_ok,
        t_ok,
        {"id": f"prop.{parte}.hollow", "tipo": "prop_estatico", "permitir_vazado": True, "rota": "i23d"},
    )
    assert res_prop["aprovado"] is False and "volume_baixo_aabb" in res_prop["motivos"]


def test_paired_hollow_thin_shell_defects_and_spread_gate_fail() -> None:
    """Paired hollow shell exemption rejects non-paired parts, unspread pairs, paper walls, open backs, and flat Z."""
    h = 0.28
    item_luvas: dict[str, Any] = {
        "id": "equip.luvas.defects",
        "tipo": "equipamento",
        "parte": "luvas",
        "permitir_vazado": True,
        "rota": "i23d",
    }
    v_valid, t_valid = _paired_tilted_shells(
        *_tube_shell(_ellipse_ring(0.032, 0.042), _ellipse_ring(0.0308, 0.0408), h, seg_y=4),
        h,
        0.34,
        0.20,
    )
    res_non_paired = _eval_glb(v_valid, t_valid, {**item_luvas, "parte": "peitoral"})
    assert res_non_paired["aprovado"] is False and "volume_baixo_aabb" in res_non_paired["motivos"]

    h_tall = 0.35
    v_tall, t_tall = _tube_shell(_ellipse_ring(0.032, 0.048), _ellipse_ring(0.0308, 0.0468), h_tall, seg_y=4)
    v_sp, t_sp = _paired_tilted_shells(v_tall, t_tall, h_tall, 0.14, 0.09)
    item_botas = {**item_luvas, "id": "equip.botas.spread", "parte": "botas"}
    res_sp_on = _eval_glb(v_sp, t_sp, item_botas, permitir_pares_smartfit=True)
    assert res_sp_on["aprovado"] is True and res_sp_on["aabb_fill"] < 0.025 and res_sp_on["motivos"] == []
    res_sp_off = _eval_glb(v_sp, t_sp, item_botas, permitir_pares_smartfit=False)
    assert res_sp_off["depth_ratio_z"] >= 0.25 and res_sp_off["aprovado"] is False
    assert "volume_baixo_aabb" in res_sp_off["motivos"]

    v_narrow, t_narrow = _paired_tilted_shells(v_tall, t_tall, h_tall, 0.10, 0.05)
    res_narrow = _eval_glb(v_narrow, t_narrow, item_botas, permitir_pares_smartfit=True)
    assert res_narrow["aprovado"] is False and "volume_baixo_aabb" in res_narrow["motivos"]

    v_thin, t_thin = _paired_tilted_shells(
        *_tube_shell(_ellipse_ring(0.032, 0.042), _ellipse_ring(0.0311, 0.0411), h, seg_y=4),
        h,
        0.34,
        0.20,
    )
    res_thin = _eval_glb(v_thin, t_thin, item_luvas)
    assert res_thin["shell_solidity"] < 0.055 and res_thin["aprovado"] is False
    assert "volume_baixo_aabb" in res_thin["motivos"]

    v_ob, t_ob = _paired_tilted_shells(*_open_back_arc(0.032, 0.042, h), h, 0.34, 0.20)
    res_ob = _eval_glb(v_ob, t_ob, item_luvas)
    assert res_ob["aprovado"] is False and res_ob["back_cov"] < 0.90
    assert "cavidade_ou_cobertura_traseira" in res_ob["motivos"]

    v_fl, t_fl = _paired_tilted_shells(
        *_tube_shell(_ellipse_ring(0.032, 0.004), _ellipse_ring(0.0308, 0.0028), h, seg_y=4),
        h,
        0.34,
        0.20,
    )
    res_fl = _eval_glb(v_fl, t_fl, item_luvas)
    assert res_fl["aprovado"] is False and "colapso_profundidade_z" in res_fl["motivos"]

