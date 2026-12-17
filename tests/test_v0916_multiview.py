"""V0916 multiview. """

from __future__ import annotations

import json
import math
import os
import subprocess
import types
from pathlib import Path
from typing import Any

import pytest
import trellis2_infer
import trellis2_worker
from PIL import Image

from forge3d.providers import mesh_diag, mesh_trellis
from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    TOOLS_DIR,
    VENV_TRELLIS2_PY,
)
from tests.test_v0916_axis_voxel_hair_cutout_fixes import (
    _isolar_forge3d as _isolar_forge3d,
)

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


@pytest.mark.recursos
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
