"""Behavioral QA tests for v0.9.16 fixes: voxel+shrinkwrap fidelity, TRELLIS.2 multiview axes, sRGB SSS/back blend, and inter-finger cutout."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import types
from array import array
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d import config, post
from forge3d.errors import ForgeError
from forge3d.providers import cloud_ai, concept_views_origem, mesh_diag, mesh_trellis

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
TOOLS_DIR = RAIZ / "tools"
VENV_I23D_PY = Path.home() / ".cache/forge3d/venv-i23d/bin/python"
VENV_TRELLIS2_PY = Path.home() / ".cache/forge3d/trellis2/venv/bin/python"
_ANTIGRAVITY_BLENDER = Path.home() / ".gemini/antigravity/bin/blender"

for _d in (str(BLENDER_DIR), str(TOOLS_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import bake_pbr_bleed_pele  # noqa: E402
import bake_pbr_nativo_back  # noqa: E402
import bake_pbr_sss  # noqa: E402
import cutout_clean  # noqa: E402
import pose_guard  # noqa: E402
import trellis2_infer  # noqa: E402
import trellis2_worker  # noqa: E402


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    env_bin = _ANTIGRAVITY_BLENDER
    if env_bin.is_file():
        return str(env_bin)
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


def _rodar_blender_script(tmp_path: Path, script_code: str, cfg_payload: dict[str, Any]) -> dict[str, Any]:
    blender = _exigir_blender()
    out_json = tmp_path / "out.json"
    cfg_path = tmp_path / "cfg.json"
    script_path = tmp_path / "run_blender.py"
    payload = {**cfg_payload, "blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    script_path.write_text(script_code, encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            str(cfg_path),
        ],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout[-2500:]}\nSTDERR={proc.stderr[-2500:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. Voxel + Shrinkwrap Geometric Fidelity


_VOXEL_CONTRACT_SCRIPT = r"""
import json, math, sys
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import postprocess
import postprocess_repair as pr


def _extremos(obj):
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    return {
        "min_x": min(xs), "max_x": max(xs), "span_x": max(xs) - min(xs),
        "min_y": min(ys), "max_y": max(ys), "span_y": max(ys) - min(ys),
        "min_z": min(zs), "max_z": max(zs), "span_z": max(zs) - min(zs),
    }


def _construir_humanoide_com_protrusoes(nome: str, n_open_edges: int = 20):
    postprocess.limpar_cena()
    bm = bmesh.new()

    # Corpo humanoide fechado ~1.74m (Z in [0.0, 1.74], X in [-0.14, 0.14], Y in [-0.10, 0.10])
    ret_body = bmesh.ops.create_uvsphere(bm, u_segments=n_open_edges, v_segments=24, radius=1.0)
    for v in ret_body["verts"]:
        v.co.x *= 0.14
        v.co.y *= 0.10
        v.co.z = (v.co.z + 1.0) * 0.87

    if n_open_edges > 0:
        # Remove exatamente o polo inferior (n_open_edges triangulos -> loop aberto)
        bm.verts.ensure_lookup_table()
        v_polo = min(ret_body["verts"], key=lambda v: v.co.z)
        bmesh.ops.delete(bm, geom=[v_polo], context="VERTS")

    # Protrusoes finas de 5mm de raio (dedos/orelhas) firmemente conectadas ao tronco e estendendo spans X/Y
    protrusoes = [
        (0.16, Matrix.Translation((0.14, 0.0, 1.50)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")),
        (0.16, Matrix.Translation((-0.14, 0.0, 0.90)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")),
        (0.14, Matrix.Translation((0.0, 0.13, 1.20)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")),
        (0.14, Matrix.Translation((0.0, -0.13, 1.20)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")),
    ]
    for depth_p, xform in protrusoes:
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=True,
            segments=16,
            radius1=0.005,
            radius2=0.005,
            depth=depth_p,
            matrix=xform,
        )

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    mesh = bpy.data.meshes.new(nome)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


out = {}

# Case A: Organico True em malha ~1.74m com protrusoes de 5mm e loop aberto de ~20 arestas
obj_a = _construir_humanoide_com_protrusoes("case_a", n_open_edges=20)
topo_a_antes = pr._contar_topo_bm(obj_a, weld_dist=1.8e-5)
ext_a_antes = _extremos(obj_a)
ok_a = pr._remesh_voxel_preservando_partes(obj_a, eh_organico=True)
topo_a_depois = pr._contar_topo_bm(obj_a, weld_dist=1.8e-5)
winding_a = pr._tem_conflito_winding_bm(obj_a)
ext_a_depois = _extremos(obj_a)
out["case_a"] = {
    "ok": bool(ok_a),
    "topo_antes": list(topo_a_antes),
    "topo_depois": list(topo_a_depois),
    "winding_conflito": bool(winding_a),
    "ext_antes": ext_a_antes,
    "ext_depois": ext_a_depois,
    "n_polys": len(obj_a.data.polygons),
}

# Case B: eh_organico=False -> no-op estrito retornando False com geometria inalterada
obj_b = _construir_humanoide_com_protrusoes("case_b", n_open_edges=20)
verts_b_antes = [(round(v.co.x, 7), round(v.co.y, 7), round(v.co.z, 7)) for v in obj_b.data.vertices]
polys_b_antes = len(obj_b.data.polygons)
mesh_b_ptr_antes = obj_b.data.as_pointer()
ok_b = pr._remesh_voxel_preservando_partes(obj_b, eh_organico=False)
verts_b_depois = [(round(v.co.x, 7), round(v.co.y, 7), round(v.co.z, 7)) for v in obj_b.data.vertices]
out["case_b"] = {
    "ok": bool(ok_b),
    "same_ptr": obj_b.data.as_pointer() == mesh_b_ptr_antes,
    "same_verts": verts_b_antes == verts_b_depois,
    "polys_antes": polys_b_antes,
    "polys_depois": len(obj_b.data.polygons),
}

# Case C: Folha fina aberta (min(ext)/max(ext) < 0.08, 1.0 x 0.02 x 1.0)
postprocess.limpar_cena()
bm_c = bmesh.new()
bmesh.ops.create_grid(bm_c, x_segments=16, y_segments=16, size=0.5)
for v in bm_c.verts:
    # Rotaciona para plano XZ (1.0 x 0.02 x 1.0) com leve ondulacao em Y = 0.02m
    x0, y0 = v.co.x, v.co.y
    v.co.x = x0
    v.co.z = y0 + 0.5
    v.co.y = 0.01 * math.sin(math.pi * (x0 + 0.5))
mesh_c = bpy.data.meshes.new("case_c")
bm_c.to_mesh(mesh_c)
bm_c.free()
obj_c = bpy.data.objects.new("case_c", mesh_c)
bpy.context.collection.objects.link(obj_c)
ext_c_antes = _extremos(obj_c)
ok_c = pr._remesh_voxel_preservando_partes(obj_c, eh_organico=True)
topo_c_depois = pr._contar_topo_bm(obj_c, weld_dist=1.8e-5)
winding_c = pr._tem_conflito_winding_bm(obj_c)
ext_c_depois = _extremos(obj_c)
out["case_c"] = {
    "ok": bool(ok_c),
    "topo_depois": list(topo_c_depois),
    "winding_conflito": bool(winding_c),
    "ext_antes": ext_c_antes,
    "ext_depois": ext_c_depois,
    "n_polys": len(obj_c.data.polygons),
}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract1_voxel_shrinkwrap_geometric_fidelity(tmp_path: Path) -> None:
    report = _rodar_blender_script(tmp_path, _VOXEL_CONTRACT_SCRIPT, {})

    # Case A: ~1.74m mesh with 5mm-radius protrusions & ~20 open edges
    ca = report["case_a"]
    assert ca["ok"] is True
    assert ca["topo_antes"][2] >= 18
    assert ca["topo_depois"] == [0, 0, 0], f"Malha nao-manifold ou aberta apos remesh: {ca['topo_depois']}"
    assert ca["winding_conflito"] is False
    assert ca["n_polys"] > 0

    dz = abs(ca["ext_depois"]["span_z"] - ca["ext_antes"]["span_z"])
    dx = abs(ca["ext_depois"]["span_x"] - ca["ext_antes"]["span_x"])
    dy = abs(ca["ext_depois"]["span_y"] - ca["ext_antes"]["span_y"])
    assert dz < 0.0025, f"Encolhimento/inchaco Z excessivo: {dz:.5f} m"
    assert dx < 0.0025, f"Desvio X nas protrusoes 5mm: {dx:.5f} m"
    assert dy < 0.0025, f"Desvio Y nas protrusoes 5mm: {dy:.5f} m"

    # Case B: eh_organico=False strict no-op
    cb = report["case_b"]
    assert cb["ok"] is False
    assert cb["same_ptr"] is True
    assert cb["same_verts"] is True
    assert cb["polys_antes"] == cb["polys_depois"]

    # Case C: Ultra-thin open sheet (1.0 x 0.02 x 1.0) remains valid closed/non-collapsed manifold
    cc = report["case_c"]
    assert cc["ok"] is True
    assert cc["n_polys"] > 0
    assert cc["topo_depois"] == [0, 0, 0]
    assert cc["winding_conflito"] is False
    h_before = cc["ext_antes"]["span_z"]
    h_after = cc["ext_depois"]["span_z"]
    assert abs(h_after - h_before) <= 0.10 * h_before


# ------------------------------------------------------------------ 2. TRELLIS.2 MultiView Axis Patch


class _ShimTensor:
    """Minimal pure-Python N-dimensional tensor supporting ops used by multiview weights."""

    def __init__(self, data: Any) -> None:
        self.data = data

    @property
    def shape(self) -> tuple[int, ...]:
        s: list[int] = []
        cur = self.data
        while isinstance(cur, list):
            s.append(len(cur))
            cur = cur[0] if cur else None
        return tuple(s)

    def _map(self, fn: Any, other: Any = None) -> _ShimTensor:
        def _rec(a: Any, b: Any = None) -> Any:
            if isinstance(a, list):
                if isinstance(b, list):
                    return [_rec(ai, bi) for ai, bi in zip(a, b)]
                return [_rec(ai, b) for ai in a]
            return fn(a, b) if other is not None else fn(a)

        return _ShimTensor(_rec(self.data, other.data if isinstance(other, _ShimTensor) else other))

    def __getitem__(self, item: Any) -> _ShimTensor:
        if isinstance(item, tuple) and len(item) == 2 and item[0] == slice(None) and isinstance(item[1], int):
            col = item[1]
            return _ShimTensor([row[col] for row in self.data])
        return _ShimTensor(self.data[item])

    def float(self) -> _ShimTensor:
        return self._map(float)

    def __add__(self, other: Any) -> _ShimTensor:
        return self._map(lambda a, b: a + b, other)

    def __sub__(self, other: Any) -> _ShimTensor:
        return self._map(lambda a, b: a - b, other)

    def __mul__(self, other: Any) -> _ShimTensor:
        return self._map(lambda a, b: a * b, other)

    def __rmul__(self, other: Any) -> _ShimTensor:
        return self._map(lambda a, b: b * a, other)

    def __truediv__(self, other: Any) -> _ShimTensor:
        return self._map(lambda a, b: a / b, other)

    def __neg__(self) -> _ShimTensor:
        return self._map(lambda a: -a)

    def tolist(self) -> Any:
        return self.data


class _ShimTorch:
    @staticmethod
    def zeros_like(t: _ShimTensor) -> _ShimTensor:
        return t._map(lambda _: 0.0)

    @staticmethod
    def full_like(t: _ShimTensor, val: float) -> _ShimTensor:
        return t._map(lambda _: float(val))

    @staticmethod
    def linspace(start: float, end: float, steps: int, device: Any = None) -> _ShimTensor:
        _ = device
        if steps <= 1:
            return _ShimTensor([float(start)])
        step = (float(end) - float(start)) / float(steps - 1)
        return _ShimTensor([float(start) + i * step for i in range(steps)])

    @staticmethod
    def meshgrid(gx: _ShimTensor, gy: _ShimTensor, gz: _ShimTensor, indexing: str = "ij") -> tuple[_ShimTensor, ...]:
        assert indexing == "ij"
        dx, dy, dz = gx.tolist(), gy.tolist(), gz.tolist()
        out_x = [[[vx for _ in dz] for _ in dy] for vx in dx]
        out_y = [[[vy for _ in dz] for vy in dy] for _ in dx]
        out_z = [[[vz for vz in dz] for _ in dy] for _ in dx]
        return _ShimTensor(out_x), _ShimTensor(out_y), _ShimTensor(out_z)

    @staticmethod
    def stack(tensors: list[_ShimTensor], dim: int = 0) -> _ShimTensor:
        raws = [t.data for t in tensors]
        if dim == 0:
            return _ShimTensor(raws)
        if dim == 1:
            n = len(raws[0])
            return _ShimTensor([[r[i] for r in raws] for i in range(n)])
        raise NotImplementedError(dim)

    @staticmethod
    def softmax(t: _ShimTensor, dim: int = 0) -> _ShimTensor:
        if dim == 1:
            out = []
            for row in t.data:
                m = max(row)
                exps = [math.exp(v - m) for v in row]
                s = sum(exps)
                out.append([e / s for e in exps])
            return _ShimTensor(out)
        if dim == 0:
            # shape: (V, X, Y, Z)
            v_cnt = len(t.data)
            nx, ny, nz = len(t.data[0]), len(t.data[0][0]), len(t.data[0][0][0])
            out = [[[[0.0 for _ in range(nz)] for _ in range(ny)] for _ in range(nx)] for _ in range(v_cnt)]
            for ix in range(nx):
                for iy in range(ny):
                    for iz in range(nz):
                        vals = [t.data[iv][ix][iy][iz] for iv in range(v_cnt)]
                        m = max(vals)
                        exps = [math.exp(v - m) for v in vals]
                        s = sum(exps)
                        for iv in range(v_cnt):
                            out[iv][ix][iy][iz] = exps[iv] / s
            return _ShimTensor(out)
        raise NotImplementedError(dim)


def _verificar_matriz_eixos(sampler: Any, to_tensor: Any, to_list: Any) -> None:
    res = sampler.resolution
    views_2 = ["front", "back"]

    # Sparse (N, 4) layout = (batch, x, y, z)
    # Test front_axis="-y": y=0 -> front > 0.8, y=res -> back > 0.8, varying x at fixed y is symmetric
    coords_minus_y = to_tensor(
        [
            [0, 0, 0, res // 2],
            [0, res // 2, 0, res // 2],
            [0, res, 0, res // 2],
            [0, 0, res, res // 2],
            [0, res, res, res // 2],
            [0, res // 4, res // 3, res // 2],
            [0, (3 * res) // 4, res // 3, res // 2],
        ]
    )
    w_my = to_list(sampler._compute_view_weights_sparse(coords_minus_y, views_2, front_axis="-y", blend_temperature=2.0))
    for idx in (0, 1, 2):
        assert w_my[idx][0] > 0.8, f"y=0 deve dar front > 0.8, obtido {w_my[idx]}"
        assert w_my[idx][0] > w_my[idx][1]
    assert abs(w_my[0][0] - w_my[1][0]) < 1e-5 and abs(w_my[1][0] - w_my[2][0]) < 1e-5
    assert abs(w_my[5][0] - w_my[6][0]) < 1e-5 and abs(w_my[5][1] - w_my[6][1]) < 1e-5
    for idx in (3, 4):
        assert w_my[idx][1] > 0.8, f"y=res deve dar back > 0.8, obtido {w_my[idx]}"
        assert w_my[idx][1] > w_my[idx][0]

    # Test all 6 axes on extreme voxels (sparse) and dense (B, C, X, Y, Z) = (1, 4, 5, 7, 9)
    axis_corners = {
        "-y": ([0, res // 2, 0, res // 2], [0, res // 2, res, res // 2], 2),
        "y": ([0, res // 2, res, res // 2], [0, res // 2, 0, res // 2], 2),
        "-x": ([0, 0, res // 2, res // 2], [0, res, res // 2, res // 2], 1),
        "x": ([0, res, res // 2, res // 2], [0, 0, res // 2, res // 2], 1),
        "-z": ([0, res // 2, res // 2, 0], [0, res // 2, res // 2, res], 3),
        "z": ([0, res // 2, res // 2, res], [0, res // 2, res // 2, 0], 3),
    }
    dense_shape = (1, 4, 5, 7, 9)  # D=X=5, H=Y=7, W=Z=9
    for fa, (c_front, c_back, dim_idx) in axis_corners.items():
        sp_in = to_tensor([c_front, c_back])
        sp_w = to_list(sampler._compute_view_weights_sparse(sp_in, views_2, front_axis=fa, blend_temperature=2.0))
        assert sp_w[0][0] > 0.8 and sp_w[0][0] > sp_w[0][1], f"Sparse front falhou para eixo {fa}: {sp_w}"
        assert sp_w[1][1] > 0.8 and sp_w[1][1] > sp_w[1][0], f"Sparse back falhou para eixo {fa}: {sp_w}"

        dn_w = to_list(sampler._compute_view_weights_dense(dense_shape, "cpu", views_2, front_axis=fa, blend_temperature=2.0))
        assert len(dn_w) == 2
        assert (len(dn_w[0]), len(dn_w[0][0]), len(dn_w[0][0][0])) == (5, 7, 9)
        pos_f = (0, 2, 3, 4) if fa.startswith("-") else (0, 4 if dim_idx == 1 else 2, 6 if dim_idx == 2 else 3, 8 if dim_idx == 3 else 4)
        pos_b = (1, 4 if dim_idx == 1 else 2, 6 if dim_idx == 2 else 3, 8 if dim_idx == 3 else 4) if fa.startswith("-") else (1, 2, 3, 4)
        # Index explicit min/max along active axis at center of the other two axes
        idx_min = [2, 3, 4]
        idx_max = [2, 3, 4]
        idx_min[dim_idx - 1] = 0
        idx_max[dim_idx - 1] = dense_shape[dim_idx + 1] - 1
        lo = idx_min if fa.startswith("-") else idx_max
        hi = idx_max if fa.startswith("-") else idx_min
        assert dn_w[0][lo[0]][lo[1]][lo[2]] > 0.8
        assert dn_w[1][hi[0]][hi[1]][hi[2]] > 0.8
        _ = (pos_f, pos_b)

    # Check 4-view right/left symmetry for front_axis="-y" on dense grid (X=5, Y=7, Z=9)
    dn4 = to_list(sampler._compute_view_weights_dense(dense_shape, "cpu", ["front", "back", "right", "left"], front_axis="-y", blend_temperature=2.0))
    assert abs(dn4[0][0][0][4] - dn4[0][4][0][4]) < 1e-5  # front(x=-1) == front(x=+1)
    assert dn4[2][4][3][4] > dn4[3][4][3][4]  # +X favors right
    assert dn4[3][0][3][4] > dn4[2][0][3][4]  # -X favors left


def test_contract2_multiview_axis_patch_shim_and_idempotency() -> None:
    class FlowEulerMultiViewSampler:
        resolution = 32

    mod_samplers = types.SimpleNamespace(FlowEulerMultiViewSampler=FlowEulerMultiViewSampler)
    assert trellis2_infer._aplicar_patch_multiview_eixo(mod_samplers, _ShimTorch) is True
    assert trellis2_infer._aplicar_patch_multiview_eixo(mod_samplers, _ShimTorch) is True  # idempotent
    assert getattr(FlowEulerMultiViewSampler, "_forge3d_multiview_eixo_patch", False) is True

    sampler = FlowEulerMultiViewSampler()
    _verificar_matriz_eixos(sampler, lambda data: _ShimTensor(data), lambda t: t.tolist())


def test_contract2_multiview_axis_patch_real_torch_subprocess(tmp_path: Path) -> None:
    if not VENV_TRELLIS2_PY.is_file():
        pytest.skip("venv trellis2 com torch nao disponivel")

    script = tmp_path / "verify_torch_axis.py"
    script.write_text(
        f"""
import sys
sys.path.insert(0, {str(TOOLS_DIR)!r})
import types, torch, trellis2_infer

class FlowEulerMultiViewSampler:
    resolution = 32

mod = types.SimpleNamespace(FlowEulerMultiViewSampler=FlowEulerMultiViewSampler)
assert trellis2_infer._aplicar_patch_multiview_eixo(mod, torch) is True
assert trellis2_infer._aplicar_patch_multiview_eixo(mod, torch) is True

s = FlowEulerMultiViewSampler()
res = s.resolution
views2 = ["front", "back"]

# Sparse (N, 4) = (batch, x, y, z)
c_my = torch.tensor([
    [0, 0, 0, 16],
    [0, 16, 0, 16],
    [0, 32, 0, 16],
    [0, 0, 32, 16],
    [0, 32, 32, 16],
], dtype=torch.int32)
w_my = s._compute_view_weights_sparse(c_my, views2, front_axis="-y", blend_temperature=2.0)
assert torch.all(w_my[:3, 0] > 0.8), w_my
assert torch.all(w_my[3:, 1] > 0.8), w_my
assert torch.allclose(w_my[0], w_my[1], atol=1e-6) and torch.allclose(w_my[1], w_my[2], atol=1e-6)

# All 6 axes sparse + dense (1, 4, 5, 7, 9)
axes_expected = {{
    "-y": (0, 2, 2, 1), "y": (2, 0, 2, 1),
    "-x": (0, 2, 1, 0), "x": (2, 0, 1, 0),
    "-z": (0, 2, 3, 2), "z": (2, 0, 3, 2),
}}
for fa, (vf, vb, sp_col, dn_axis) in axes_expected.items():
    p_f = [0, 16, 16, 16]
    p_b = [0, 16, 16, 16]
    p_f[sp_col] = 0 if vf == 0 else 32
    p_b[sp_col] = 0 if vb == 0 else 32
    sw = s._compute_view_weights_sparse(torch.tensor([p_f, p_b], dtype=torch.int32), views2, front_axis=fa, blend_temperature=2.0)
    assert sw[0, 0].item() > 0.8 and sw[1, 1].item() > 0.8, (fa, sw)

    dw = s._compute_view_weights_dense((1, 4, 5, 7, 9), "cpu", views2, front_axis=fa, blend_temperature=2.0)
    assert tuple(dw.shape) == (2, 5, 7, 9)
    idx_f = [2, 3, 4]
    idx_b = [2, 3, 4]
    hi = [5, 7, 9][dn_axis] - 1
    idx_f[dn_axis] = 0 if vf == 0 else hi
    idx_b[dn_axis] = 0 if vb == 0 else hi
    assert dw[0, idx_f[0], idx_f[1], idx_f[2]].item() > 0.8, (fa, idx_f)
    assert dw[1, idx_b[0], idx_b[1], idx_b[2]].item() > 0.8, (fa, idx_b)

print("TORCH_AXIS_OK")
""",
        encoding="utf-8",
    )
    proc = subprocess.run([str(VENV_TRELLIS2_PY), str(script)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Falha no venv trellis2 torch:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    assert "TORCH_AXIS_OK" in proc.stdout


def test_contract2_cli_worker_defaults_and_provider_front_axis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # CLI & worker defaults stay "z"
    parser = trellis2_infer._construir_parser()
    cli_args = parser.parse_args(["--imagem", "a.png", "--saida-dir", "out", "--resultado", "r.json"])
    assert cli_args.front_axis == "z"
    assert cli_args.blend_temperature == 2.0

    wk_args = trellis2_worker._req_para_args({"imagem": "a.png", "saida_dir": "out", "resultado": "r.json"})
    assert wk_args.front_axis == "z"
    assert wk_args.blend_temperature == 2.0

    # Provider mesh_trellis forwards --front-axis -y by default when back_src is present and honors env override
    t2_root = tmp_path / "t2"
    venv_py = t2_root / "venv" / "bin" / "python"
    repo_dir = t2_root / "repo"
    models_dir = t2_root / "models"
    (t2_root / "venv" / "bin").mkdir(parents=True)
    venv_py.write_text("#!/bin/sh\n", encoding="utf-8")
    (repo_dir / "trellis2_gguf").mkdir(parents=True)
    models_dir.mkdir(parents=True)
    shim = tmp_path / "shim.py"
    shim.write_text("# shim\n", encoding="utf-8")

    monkeypatch.setattr(mesh_trellis, "dir_venv_trellis2", lambda: t2_root / "venv")
    monkeypatch.setattr(mesh_trellis, "dir_repo_trellis2", lambda: repo_dir)
    monkeypatch.setattr(mesh_trellis, "dir_models_trellis2", lambda: models_dir)
    monkeypatch.setattr(mesh_trellis, "script_trellis2_infer", lambda: shim)
    monkeypatch.setattr(mesh_trellis, "pesos_trellis2_ok", lambda **_kw: (True, "ok"))
    monkeypatch.setattr(mesh_trellis, "env_subprocesso_trellis2", lambda _e=None: dict(os.environ))
    monkeypatch.setattr(mesh_diag, "_device", lambda: "cuda")

    front_png = tmp_path / "front.png"
    back_png = tmp_path / "back.png"
    Image.new("RGBA", (64, 64), (200, 120, 80, 255)).save(front_png)
    Image.new("RGBA", (64, 64), (80, 120, 200, 255)).save(back_png)

    captured_cmds: list[list[str]] = []

    def _fake_subproc_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        captured_cmds.append([str(c) for c in cmd])
        out_idx = cmd.index("--resultado") + 1
        dir_idx = cmd.index("--saida-dir") + 1
        out_dir = Path(cmd[dir_idx])
        (out_dir / "modelo.glb").write_bytes(b"glTF-dummy")
        Path(cmd[out_idx]).write_text(json.dumps({"ok": True, "modelo": "microsoft/TRELLIS.2-4B"}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(mesh_diag, "subproc_run", _fake_subproc_run)
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "0")
    monkeypatch.delenv("FORGE3D_TRELLIS2_FRONT_AXIS", raising=False)

    item = {"id": "hero.axis.01", "tipo": "personagem_humanoide", "qualidade": "standard", "seed": 1}
    mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "run_def", front_png, dict(os.environ), imagem_back=back_png
    )
    cmd_def = captured_cmds[-1]
    assert "--front-axis" in cmd_def
    assert cmd_def[cmd_def.index("--front-axis") + 1] == "-y"

    env_ovr = {**os.environ, "FORGE3D_TRELLIS2_FRONT_AXIS": "x"}
    mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "run_x", front_png, env_ovr, imagem_back=back_png
    )
    cmd_ovr = captured_cmds[-1]
    assert cmd_ovr[cmd_ovr.index("--front-axis") + 1] == "x"

    env_bad = {**os.environ, "FORGE3D_TRELLIS2_FRONT_AXIS": "invalid_axis"}
    mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "run_bad", front_png, env_bad, imagem_back=back_png
    )
    cmd_bad = captured_cmds[-1]
    assert cmd_bad[cmd_bad.index("--front-axis") + 1] == "-y"

    mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "run_no_back", front_png, dict(os.environ), imagem_back=None
    )
    cmd_no_back = captured_cmds[-1]
    assert "--front-axis" not in cmd_no_back


# ------------------------------------------------------------------ 3. sRGB Segmentation & Shadow-Preserving Blend


def _buf_solid_block_setup(px: int = 32) -> tuple[array, array, array]:
    hints = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
    bc = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
    sem = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
    return hints, bc, sem


def _pintar_faixa(
    bc: array, sem: array, px: int, y0: int, y1: int, rgb: tuple[float, float, float], sem_rgba: tuple[float, float, float, float]
) -> None:
    for y in range(y0, y1):
        for x in range(px):
            o = (y * px + x) * 4
            bc[o], bc[o + 1], bc[o + 2], bc[o + 3] = rgb[0], rgb[1], rgb[2], 1.0
            sem[o], sem[o + 1], sem[o + 2], sem[o + 3] = sem_rgba


def test_contract3_srgb_segmentation_and_dark_skin_guard_pure_py() -> None:
    px = 32
    # Case 1: Fair skin + dark chestnut hair + dark brown shorts with >= 4px non-UV spacers
    hints, bc, sem = _buf_solid_block_setup(px)
    _pintar_faixa(bc, sem, px, 0, 8, (0.78, 0.63, 0.55), (0.90, 0.0, 1.0, 1.0))  # fair face skin
    _pintar_faixa(bc, sem, px, 12, 20, (0.16, 0.11, 0.09), (0.90, 0.0, 1.0, 1.0))  # dark chestnut hair
    _pintar_faixa(bc, sem, px, 24, 32, (0.27, 0.21, 0.15), (0.48, 0.0, 0.0, 1.0))  # dark brown shorts

    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(
        hints, bc, sem, None, px, px, px, px, bc_linear=False
    )
    assert info["aplicado"] is True
    assert info["pixels_cabelo"] == 8 * px
    assert info["pixels_tecido"] == 8 * px
    assert info["pixels_pele"] == 8 * px

    # Verify metallic, roughness, and SSS values in interior rows of each band
    eps = 1e-5
    for x in range(4, px - 4):
        o_skin = (4 * px + x) * 4
        assert hints[o_skin] == 0.0 and (0.62 - eps) <= hints[o_skin + 1] <= (0.76 + eps)
        assert sss_buf[o_skin] > 0.2

        o_hair = (16 * px + x) * 4
        assert hints[o_hair] == 0.0 and (0.72 - eps) <= hints[o_hair + 1] <= (0.85 + eps)
        assert sss_buf[o_hair] == 0.0

        o_cloth = (28 * px + x) * 4
        assert hints[o_cloth] == 0.0 and (0.82 - eps) <= hints[o_cloth + 1] <= (0.95 + eps)
        assert sss_buf[o_cloth] == 0.0

    # Case 2: Fitzpatrick V-VI adaptive dark-skin guard: face + body dark skin stay skin with SSS > 0.2
    hints_d, bc_d, sem_d = _buf_solid_block_setup(px)
    _pintar_faixa(bc_d, sem_d, px, 2, 12, (0.32, 0.22, 0.16), (0.90, 0.0, 1.0, 1.0))  # dark face skin
    _pintar_faixa(bc_d, sem_d, px, 16, 28, (0.32, 0.22, 0.16), (0.50, 0.0, 0.0, 1.0))  # dark body skin

    sss_d, info_d = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(
        hints_d, bc_d, sem_d, None, px, px, px, px, bc_linear=False
    )
    assert info_d["pixels_cabelo"] == 0
    assert info_d["pixels_tecido"] == 0
    assert info_d["pixels_pele"] == 22 * px
    assert sss_d[(7 * px + 16) * 4] > 0.2
    assert sss_d[(22 * px + 16) * 4] > 0.2


def test_contract3_imagem_bc_pixels_lineares_and_mesclar_vista_pure_py() -> None:
    # _imagem_bc_pixels_lineares checks source/filepath vs colorspace
    img_file_srgb = types.SimpleNamespace(
        source="FILE", filepath="/tmp/a.png", colorspace_settings=types.SimpleNamespace(name="sRGB")
    )
    img_gen_srgb = types.SimpleNamespace(
        source="GENERATED", filepath="", colorspace_settings=types.SimpleNamespace(name="sRGB")
    )
    img_file_noncolor = types.SimpleNamespace(
        source="FILE", filepath="/tmp/b.png", colorspace_settings=types.SimpleNamespace(name="Non-Color")
    )
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_file_srgb) is False
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_gen_srgb) is True
    assert bake_pbr_bleed_pele._imagem_bc_pixels_lineares(img_file_noncolor) is True

    # _mesclar_vista_buffers (pure-Python path): shadow preservation at gain > 1.0 & darkening at gain < 1.0
    px = 16
    n_px = px * px
    bc_buf = array("f", [0.85, 0.70, 0.60, 1.0] * n_px)
    vw_buf = array("f", [0.68, 0.56, 0.48, 1.0] * n_px)
    w_buf = array("f", [1.0, 0.0, 0.0, 1.0] * n_px)
    # Put deep shadow pixels at row 0..3 (<= 0.12 sRGB / lum < 0.02 linear)
    for idx in range(0, 4 * px):
        o = idx * 4
        bc_buf[o], bc_buf[o + 1], bc_buf[o + 2] = 0.10, 0.10, 0.10
        vw_buf[o], vw_buf[o + 1], vw_buf[o + 2] = 0.10, 0.10, 0.10
    # Put midtone skin pixel at row 8, col 8
    mid_o = (8 * px + 8) * 4
    vw_mid_orig = (vw_buf[mid_o], vw_buf[mid_o + 1], vw_buf[mid_o + 2])

    gain_hi, n_hi = bake_pbr_nativo_back._mesclar_vista_buffers(
        bc_buf, vw_buf, w_buf, px, peso_max=1.0, valid_hints=[True] * n_px
    )
    assert gain_hi > 1.05 and n_hi == n_px
    # Shadow pixel remains un-lifted (< 0.005 of original vw)
    assert abs(bc_buf[0] - 0.10) < 0.005
    assert abs(bc_buf[1] - 0.10) < 0.005
    assert abs(bc_buf[2] - 0.10) < 0.005
    # Midtone skin scales up by gain
    assert bc_buf[mid_o] > vw_mid_orig[0] + 0.03

    # Darker bc -> gain < 1.0 darkens toward bc
    bc_dark = array("f", [0.40, 0.32, 0.28, 1.0] * n_px)
    vw_bright = array("f", [0.75, 0.65, 0.58, 1.0] * n_px)
    gain_lo, _ = bake_pbr_nativo_back._mesclar_vista_buffers(
        bc_dark, vw_bright, w_buf, px, peso_max=1.0, valid_hints=[True] * n_px
    )
    assert gain_lo < 0.90
    assert bc_dark[mid_o] < vw_bright[mid_o] - 0.05


_BLENDER_SSS_AND_BLEND_SCRIPT = r"""
import json, math, sys
from array import array
from pathlib import Path
import bpy, bmesh

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_bleed_pele as bleed
import bake_pbr_nativo_back as bnb_back
import bake_pbr_sss as bsss
import postprocess

assert bsss.np is not None and bnb_back.np is not None

out = {}

# 1. NumPy refinar_orm_e_gerar_sss_buf (fair+hair+shorts & dark-skin guard)
px = 32
hints = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
bc = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
sem = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
for y in range(px):
    for x in range(px):
        o = (y * px + x) * 4
        if 0 <= y < 8:
            bc[o:o+4] = array("f", [0.78, 0.63, 0.55, 1.0])
            sem[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 12 <= y < 20:
            bc[o:o+4] = array("f", [0.16, 0.11, 0.09, 1.0])
            sem[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 24 <= y < 32:
            bc[o:o+4] = array("f", [0.27, 0.21, 0.15, 1.0])
            sem[o:o+4] = array("f", [0.48, 0.0, 0.0, 1.0])

sss_np, info_np = bsss.refinar_orm_e_gerar_sss_buf(hints, bc, sem, None, px, px, px, px, bc_linear=False)
out["np_seg"] = {
    "info": info_np,
    "hair_met": hints[(16 * px + 16) * 4],
    "hair_rough": hints[(16 * px + 16) * 4 + 1],
    "hair_sss": sss_np[(16 * px + 16) * 4],
    "cloth_met": hints[(28 * px + 16) * 4],
    "cloth_rough": hints[(28 * px + 16) * 4 + 1],
    "cloth_sss": sss_np[(28 * px + 16) * 4],
    "skin_sss": sss_np[(4 * px + 16) * 4],
}

hints_d = array("f", [0.0, 0.5, 1.0, 1.0] * (px * px))
bc_d = array("f", [0.0, 0.0, 0.0, 1.0] * (px * px))
sem_d = array("f", [0.0, 0.0, 0.0, 0.0] * (px * px))
for y in range(px):
    for x in range(px):
        o = (y * px + x) * 4
        if 2 <= y < 12:
            bc_d[o:o+4] = array("f", [0.32, 0.22, 0.16, 1.0])
            sem_d[o:o+4] = array("f", [0.90, 0.0, 1.0, 1.0])
        elif 16 <= y < 28:
            bc_d[o:o+4] = array("f", [0.32, 0.22, 0.16, 1.0])
            sem_d[o:o+4] = array("f", [0.50, 0.0, 0.0, 1.0])
sss_d_np, info_d_np = bsss.refinar_orm_e_gerar_sss_buf(hints_d, bc_d, sem_d, None, px, px, px, px, bc_linear=False)
out["np_dark_skin"] = {
    "info": info_d_np,
    "face_sss": sss_d_np[(7 * px + 16) * 4],
    "body_sss": sss_d_np[(22 * px + 16) * 4],
}

# 2. NumPy _mesclar_vista_buffers
px_m = 16
n_m = px_m * px_m
bc_m = array("f", [0.85, 0.70, 0.60, 1.0] * n_m)
vw_m = array("f", [0.68, 0.56, 0.48, 1.0] * n_m)
w_m = array("f", [1.0, 0.0, 0.0, 1.0] * n_m)
for idx in range(0, 4 * px_m):
    o = idx * 4
    bc_m[o:o+3] = array("f", [0.10, 0.10, 0.10])
    vw_m[o:o+3] = array("f", [0.10, 0.10, 0.10])
gain_hi, _ = bnb_back._mesclar_vista_buffers(bc_m, vw_m, w_m, px_m, peso_max=1.0, valid_hints=[True] * n_m)

bc_lo = array("f", [0.40, 0.32, 0.28, 1.0] * n_m)
vw_lo = array("f", [0.75, 0.65, 0.58, 1.0] * n_m)
gain_lo, _ = bnb_back._mesclar_vista_buffers(bc_lo, vw_lo, w_m, px_m, peso_max=1.0, valid_hints=[True] * n_m)
out["np_blend"] = {
    "gain_hi": gain_hi,
    "shadow_r": bc_m[0],
    "mid_r": bc_m[(8 * px_m + 8) * 4],
    "mid_orig_r": vw_m[(8 * px_m + 8) * 4],
    "gain_lo": gain_lo,
    "lo_mid_r": bc_lo[(8 * px_m + 8) * 4],
    "lo_orig_r": vw_lo[(8 * px_m + 8) * 4],
}

# 3. Real Blender FILE-backed sRGB vs GENERATED image + full aplicar_orm_semantico_e_sss
postprocess.limpar_cena()
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
obj.name = "humanoide_sss_test"
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=8, use_grid_fill=True)
bmesh.ops.triangulate(bm, faces=list(bm.faces))
for v in bm.verts:
    v.co.x *= 0.36
    v.co.y *= 0.24
    v.co.z = (v.co.z + 0.5) * 1.74
bm.normal_update()
uv_lay = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
for f in bm.faces:
    cz = f.calc_center_median().z / 1.74
    ny = f.normal.y
    for lp in f.loops:
        co = lp.vert.co
        tx = max(0.05, min(0.95, (co.x + 0.18) / 0.36))
        tz = max(0.05, min(0.95, co.z / 1.74))
        if cz >= 0.78 and ny >= -0.1:
            # Quadrant top-left: face skin
            lp[uv_lay].uv = (0.05 + tx * 0.40, 0.55 + (tz - 0.78) / 0.22 * 0.40)
        elif cz >= 0.78 and ny < -0.1:
            # Quadrant top-right: dark chestnut hair (back of head)
            lp[uv_lay].uv = (0.55 + tx * 0.40, 0.55 + (tz - 0.78) / 0.22 * 0.40)
        else:
            # Bottom half: dark brown shorts/body
            lp[uv_lay].uv = (0.05 + tx * 0.90, 0.05 + min(1.0, tz / 0.78) * 0.40)
bm.to_mesh(obj.data)
bm.free()
obj.data.update()

img_bc_file = bpy.data.images.load(cfg["bc_png"])
img_bc_file.colorspace_settings.name = "sRGB"
img_bc_gen = bpy.data.images.new("gen_img", width=16, height=16, alpha=False)
img_bc_gen.colorspace_settings.name = "sRGB"
out["is_lin_file_srgb"] = bleed._imagem_bc_pixels_lineares(img_bc_file)
out["is_lin_gen_srgb"] = bleed._imagem_bc_pixels_lineares(img_bc_gen)

px_sub = 64
img_hints = bpy.data.images.new("hints_tmp", width=px_sub, height=px_sub, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.0, 0.5, 1.0, 1.0] * (px_sub * px_sub)))

info_full = bsss.aplicar_orm_semantico_e_sss(
    bpy.context.scene,
    obj,
    img_hints,
    img_bc_file,
    cfg["saida_dir"],
    "hero_sss",
    px_sub,
    tipo_item="personagem_humanoide",
)
sss_path = Path(cfg["saida_dir"]) / str(info_full.get("caminho", ""))
hair_sss_val = None
if sss_path.is_file():
    im_s = bpy.data.images.load(str(sss_path))
    sw, sh = im_s.size
    buf_s = list(im_s.pixels)
    # Interior of hair quadrant: u in [0.65, 0.85], v in [0.65, 0.85]
    vals = []
    for py in range(int(sh * 0.65), int(sh * 0.85)):
        for px_i in range(int(sw * 0.65), int(sw * 0.85)):
            vals.append(buf_s[(py * sw + px_i) * 4])
    hair_sss_val = max(vals) if vals else None
out["blender_full"] = {"info": info_full, "hair_sss_max": hair_sss_val}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract3_blender_numpy_and_file_srgb_sss(tmp_path: Path) -> None:
    # Build 64x64 sRGB PNG matching the 3 UV regions of the Blender humanoid mesh:
    # PIL y=0 is top (v=1.0); UV v >= 0.55 maps to y < 0.45*64 = 28
    w, h = 64, 64
    bc_im = Image.new("RGB", (w, h), (int(round(0.27 * 255)), int(round(0.21 * 255)), int(round(0.15 * 255))))
    draw = ImageDraw.Draw(bc_im)
    # Top-left (u in [0, 0.5], v in [0.5, 1.0] -> x < 32, y < 32): fair skin
    draw.rectangle((0, 0, 31, 31), fill=(int(round(0.78 * 255)), int(round(0.63 * 255)), int(round(0.55 * 255))))
    # Top-right (u in [0.5, 1.0], v in [0.5, 1.0] -> x >= 32, y < 32): dark chestnut hair
    draw.rectangle((32, 0, 63, 31), fill=(int(round(0.16 * 255)), int(round(0.11 * 255)), int(round(0.09 * 255))))
    bc_png = tmp_path / "hero_baseColor.png"
    bc_im.save(bc_png, format="PNG")
    saida_dir = tmp_path / "out_sss"
    saida_dir.mkdir()

    report = _rodar_blender_script(
        tmp_path,
        _BLENDER_SSS_AND_BLEND_SCRIPT,
        {"bc_png": str(bc_png), "saida_dir": str(saida_dir)},
    )

    seg = report["np_seg"]
    assert seg["info"]["pixels_cabelo"] > 0
    assert seg["info"]["pixels_tecido"] > 0
    assert seg["info"]["pixels_pele"] > 0
    eps = 1e-5
    assert seg["hair_met"] == 0.0 and (0.72 - eps) <= seg["hair_rough"] <= (0.85 + eps) and seg["hair_sss"] == 0.0
    assert seg["cloth_met"] == 0.0 and (0.82 - eps) <= seg["cloth_rough"] <= (0.95 + eps) and seg["cloth_sss"] == 0.0
    assert seg["skin_sss"] > 0.2

    ds = report["np_dark_skin"]
    assert ds["info"]["pixels_cabelo"] == 0
    assert ds["info"]["pixels_tecido"] == 0
    assert ds["info"]["pixels_pele"] > 0
    assert ds["face_sss"] > 0.2 and ds["body_sss"] > 0.2

    bl = report["np_blend"]
    assert bl["gain_hi"] > 1.05
    assert abs(bl["shadow_r"] - 0.10) < 0.005
    assert bl["mid_r"] > bl["mid_orig_r"] + 0.03
    assert bl["gain_lo"] < 0.90
    assert bl["lo_mid_r"] < bl["lo_orig_r"] - 0.05

    assert report["is_lin_file_srgb"] is False
    assert report["is_lin_gen_srgb"] is True

    bf = report["blender_full"]["info"]
    assert bf["aplicado"] is True
    assert bf["pixels_cabelo"] > 0
    assert bf["pixels_tecido"] > 0
    assert bf["pixels_pele"] > 0
    assert bf["sss_gerado"] is True
    assert report["blender_full"]["hair_sss_max"] == 0.0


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


# ------------------------------------------------------------------ 5. Residual Micro-Island Pruning


_REPARAR_MALHA_ISLANDS_SCRIPT = r"""
import json, sys
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import postprocess
import postprocess_repair as pr


def _contar_comps(obj):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return len(pr._componentes_faces_bm(bm))
    finally:
        bm.free()


def _criar_esfera_com_scrap(nome: str):
    postprocess.limpar_cena()
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=0.8)
    n_main = len(bm.faces)
    # Tiny detached 2-triangle open loop (< 0.5% of faces) with inverted normal
    v0 = bm.verts.new((2.5, 0.0, 0.0))
    v1 = bm.verts.new((2.52, 0.0, 0.0))
    v2 = bm.verts.new((2.51, 0.02, 0.0))
    v3 = bm.verts.new((2.51, -0.02, 0.0))
    bm.faces.new((v0, v2, v1))
    bm.faces.new((v0, v1, v3))
    mesh = bpy.data.meshes.new(nome)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.collection.objects.link(obj)
    return obj, n_main


out = {}

# Case A: Main closed sphere + tiny < 0.5% scrap open island -> scrap pruned
obj_a, n_main_a = _criar_esfera_com_scrap("island_case_a")
res_a = pr.reparar_malha(obj_a, permitir_bordas_abertas=False)
out["case_a"] = {
    "res": res_a, "n_main": n_main_a, "n_polys": len(obj_a.data.polygons),
    "comps": _contar_comps(obj_a), "topo": list(pr._contar_topo_bm(obj_a)),
}

# Case B: Two equal ~50%/50% closed spheres -> both preserved
postprocess.limpar_cena()
bm_b = bmesh.new()
bmesh.ops.create_icosphere(bm_b, subdivisions=3, radius=0.5, matrix=Matrix.Translation((-1.2, 0.0, 0.0)))
bmesh.ops.create_icosphere(bm_b, subdivisions=3, radius=0.5, matrix=Matrix.Translation((1.2, 0.0, 0.0)))
mesh_b = bpy.data.meshes.new("island_case_b")
bm_b.to_mesh(mesh_b)
bm_b.free()
obj_b = bpy.data.objects.new("island_case_b", mesh_b)
bpy.context.collection.objects.link(obj_b)
n_antes_b = len(obj_b.data.polygons)
res_b = pr.reparar_malha(obj_b, permitir_bordas_abertas=False)
out["case_b"] = {
    "res": res_b, "n_antes": n_antes_b, "n_polys": len(obj_b.data.polygons),
    "comps": _contar_comps(obj_b), "topo": list(pr._contar_topo_bm(obj_b)),
}

# Case C: permitir_bordas_abertas=True -> scrap open island is NOT deleted
obj_c, n_main_c = _criar_esfera_com_scrap("island_case_c")
n_antes_c = len(obj_c.data.polygons)
res_c = pr.reparar_malha(obj_c, permitir_bordas_abertas=True)
out["case_c"] = {
    "res": res_c, "n_antes": n_antes_c, "n_polys": len(obj_c.data.polygons),
    "comps": _contar_comps(obj_c),
}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.mark.blender
def test_contract5_reparar_malha_residual_micro_island_pruning(tmp_path: Path) -> None:
    report = _rodar_blender_script(tmp_path, _REPARAR_MALHA_ISLANDS_SCRIPT, {})

    ca = report["case_a"]
    assert ca["comps"] == 1
    assert ca["n_polys"] == ca["n_main"]
    assert ca["topo"] == [0, 0, 0]
    assert ca["res"]["ilhas_removidas"] >= 1

    cb = report["case_b"]
    assert cb["comps"] == 2
    assert cb["n_polys"] == cb["n_antes"]
    assert cb["topo"] == [0, 0, 0]
    assert cb["res"]["ilhas_removidas"] == 0

    cc = report["case_c"]
    assert cc["comps"] == 2
    assert cc["n_polys"] == cc["n_antes"]
    assert cc["res"]["ilhas_removidas"] == 0


# ------------------------------------------------------------------ 6. Sibling concept_back.png Fallback


def test_contract6_sibling_concept_back_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = {"id": "hero.back.01", "tipo": "personagem_humanoide"}
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    front_png = src_dir / "concept_front.png"
    sibling_back = src_dir / "concept_back.png"
    Image.new("RGBA", (32, 32), (200, 120, 90, 255)).save(front_png)
    Image.new("RGBA", (32, 32), (60, 90, 190, 255)).save(sibling_back)

    # Case A: Gemini raises ForgeError (HTTP 402) and sibling concept_back.png exists
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (True, "ok"))
    monkeypatch.setattr(cloud_ai, "modelo_gemini_escolhido", lambda: "gemini-2.5-flash-image")

    def _raise_402(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ForgeError("FORGE-E-PROVIDER-RUN", "HTTP 402 payment required", 5)

    monkeypatch.setattr(concept_views_origem, "gerar_vista_traseira_de_origem", _raise_402)
    dst_a = tmp_path / "dst_a"
    res_a = concept_views_origem.anexar_vista_back_trellis(item, front_png, {"vistas": {"front": str(front_png)}}, dst_a, {})
    assert res_a["vistas"]["front"] == str(front_png)
    assert Path(res_a["vistas"]["back"]) == dst_a / "concept_back.png"
    assert (dst_a / "concept_back.png").read_bytes() == sibling_back.read_bytes()
    assert res_a["vista_back_textura_trellis"] is True
    assert res_a["vista_back_fallback_irmao"] is True

    # Case B: Gemini unavailable and sibling concept_back.png exists
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (False, "sem_chave"))
    dst_b = tmp_path / "dst_b"
    res_b = concept_views_origem.anexar_vista_back_trellis(item, front_png, None, dst_b, {})
    assert res_b["vistas"]["front"] == str(front_png)
    assert Path(res_b["vistas"]["back"]) == dst_b / "concept_back.png"
    assert (dst_b / "concept_back.png").is_file()
    assert res_b["vista_back_textura_trellis"] is True
    assert res_b["vista_back_fallback_irmao"] is True

    # Case C: Gemini raises ForgeError and NO sibling concept_back.png exists -> clean 1-view fallback
    src_c = tmp_path / "src_no_sibling"
    src_c.mkdir()
    front_c = src_c / "concept_front.png"
    Image.new("RGBA", (32, 32), (200, 120, 90, 255)).save(front_c)
    monkeypatch.setattr(cloud_ai, "gemini_disponivel", lambda: (True, "ok"))
    dst_c = tmp_path / "dst_c"
    res_c = concept_views_origem.anexar_vista_back_trellis(item, front_c, {"vistas": {"front": str(front_c)}}, dst_c, {})
    assert res_c["vistas"] == {"front": str(front_c)}
    assert "vista_back_textura_trellis" not in res_c
    assert "vista_back_fallback_irmao" not in res_c
