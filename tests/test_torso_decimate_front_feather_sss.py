"""Independent behavioral contract tests for torso decimation, front feathering, semantic ORM+SSS, and Godot/Roblox wiring."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import shutil
import struct
import subprocess
from array import array
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from blender import bake_pbr_nativo_back, bake_pbr_sss
from forge3d import config, post, sync_godot, sync_godot_sidecars, upload_glb

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"
_REAL_HOME = Path.home()
_GODOT_PROJ = RAIZ / "tools" / "godot_project"
_POST_IMPORT_GD = RAIZ / "addons" / "forge3d" / "post_import.gd"
_POST_IMPORT_MATERIALS_GD = RAIZ / "addons" / "forge3d" / "post_import_materials.gd"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict[str, Any], *, timeout: int = 240) -> dict[str, Any]:
    ok, _ = post.preflight()
    blender = post.binario() if ok else None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    cfg_path = tmp_path / f"{nome}_cfg.json"
    script_path = tmp_path / f"{nome}_run.py"
    out_json = tmp_path / f"{nome}_out.json"
    cfg_path.write_text(
        json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), **payload}),
        encoding="utf-8",
    )
    script_path.write_text(script, encoding="utf-8")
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
        timeout=timeout,
        check=False,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout[-3000:]}\nSTDERR={proc.stderr[-3000:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


def _exigir_godot() -> str:
    env_g = os.environ.get("FORGE3D_GODOT")
    if env_g and Path(env_g).is_file():
        return env_g
    if achado := shutil.which("godot"):
        return achado
    for base in (Path.home(), _REAL_HOME):
        cand = base / ".gemini" / "antigravity" / "bin" / "godot"
        if cand.is_file():
            return str(cand)
    pytest.skip("Godot 4 headless nao disponivel neste host")


def _rodar_godot(godot: str, args: list[str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for sub in ("data", "config", "cache"):
        d = tmp_path / "_godot_xdg" / sub
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{sub.upper()}_HOME"] = str(d)
    return subprocess.run(
        [godot, "--headless", "--path", str(_GODOT_PROJ), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _ler_params_import(caminho_import: Path) -> dict[str, str]:
    secao, params = "", {}
    for raw in caminho_import.read_text(encoding="utf-8").splitlines():
        linha = raw.strip()
        if linha.startswith("[") and linha.endswith("]"):
            secao = linha[1:-1].strip()
        elif secao == "params" and "=" in linha and not linha.startswith(";"):
            k, v = linha.split("=", 1)
            params[k.strip()] = v.strip()
    return params


# =====================================================================
# Target 1: Torso-preserving humanoid decimation & scale invariance
# =====================================================================

_BLENDER_DECIMATE_SCRIPT = """
import json, math, sys, bpy, bmesh
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import postprocess, postprocess_repair

postprocess.limpar_cena()

def _cap_fan(bm, ring, center_co, flip=False):
    vc = bm.verts.new(center_co)
    n = len(ring)
    for k in range(n):
        bm.faces.new((vc, ring[k], ring[(k + 1) % n]) if flip else (vc, ring[(k + 1) % n], ring[k]))

def _grid_rings(bm, rings):
    nu = len(rings[0])
    for r in range(len(rings) - 1):
        a, b = rings[r], rings[r + 1]
        for i in range(nu):
            inext = (i + 1) % nu
            bm.faces.new((a[i], a[inext], b[inext], b[i]))

def _construir_humanoide(nome, escala=1.0):
    bm = bmesh.new()
    n_leg, leg_rings, torso_rings, head_rings = 28, 72, 42, 30
    half_leg = n_leg // 2
    legs = []
    for cx in (-0.11, 0.11):
        rings = []
        for ir in range(leg_rings):
            u = ir / float(leg_rings - 1)
            rad = 0.064 + 0.016 * math.sin(math.pi * 0.68 * u) + (0.015 if u < 0.08 else 0.0)
            z = 0.90 * u
            rings.append([
                bm.verts.new((
                    cx + rad * math.cos(2.0 * math.pi * k / n_leg),
                    rad * math.sin(2.0 * math.pi * k / n_leg) * (1.35 if u < 0.08 else 1.0),
                    z,
                ))
                for k in range(n_leg)
            ])
        _grid_rings(bm, rings)
        _cap_fan(bm, rings[0], (cx, 0.0, 0.0), flip=False)
        legs.append(rings[-1])

    lt, rt = legs
    bm.faces.new((lt[n_leg - 1], lt[0], rt[half_leg], rt[half_leg + 1]))
    bm.faces.new((lt[0], lt[1], rt[half_leg - 1], rt[half_leg]))
    pelvis = [lt[k] for k in range(1, n_leg)] + [rt[k] for k in range(half_leg + 1, n_leg)] + [rt[k] for k in range(0, half_leg)]
    nt = len(pelvis)
    torso_list = [pelvis]
    for ir in range(1, torso_rings):
        t = ir / float(torso_rings - 1)
        z = 0.90 + 0.50 * t
        blend = min(1.0, t / 0.16)
        waist = math.exp(-((t - 0.30) / 0.14) ** 2)
        bust = math.exp(-((t - 0.66) / 0.16) ** 2)
        neck = max(0.0, (t - 0.85) / 0.15)
        rx = (0.185 - 0.042 * waist + 0.036 * bust) * (1.0 - neck) + 0.058 * neck
        ry = (0.115 - 0.025 * waist + 0.024 * bust) * (1.0 - neck) + 0.058 * neck
        ring = []
        for i in range(nt):
            phi = 0.5 * math.pi + 2.0 * math.pi * (i + 0.5) / nt
            bump = 1.0 + (0.040 * math.cos(5.0 * phi) * math.sin(4.0 * math.pi * t) if 0.06 < t < 0.84 else 0.0)
            tx, ty = rx * bump * math.cos(phi), ry * bump * math.sin(phi)
            ring.append(bm.verts.new((
                pelvis[i].co.x * (1.0 - blend) + tx * blend,
                pelvis[i].co.y * (1.0 - blend) + ty * blend,
                z,
            )))
        torso_list.append(ring)
    _grid_rings(bm, torso_list)

    bm.faces.ensure_lookup_table()
    r0, r1 = int(0.62 * (torso_rings - 1)), int(0.76 * (torso_rings - 1))
    for sgn, i0 in ((-1.0, 11), (1.0, 38)):
        bmesh.ops.delete(
            bm,
            geom=[torso_list[r][i % nt] for r in range(r0 + 1, r1) for i in range(i0 + 1, i0 + 5)],
            context="VERTS",
        )
        sh_loop = (
            [torso_list[r0][i % nt] for i in range(i0, i0 + 5)]
            + [torso_list[r][(i0 + 5) % nt] for r in range(r0, r1)]
            + [torso_list[r1][i % nt] for i in range(i0 + 5, i0, -1)]
            + [torso_list[r][i0 % nt] for r in range(r1, r0, -1)]
        )
        arm_rings, n_arm = [sh_loop], len(sh_loop)
        for ia in range(1, 28):
            u = ia / 27.0
            cx = sgn * (0.20 + 0.34 * u)
            cz = 1.24 - 0.36 * u
            ra = 0.042 + (0.015 * math.sin(math.pi * (u - 0.65) / 0.35) if u > 0.65 else 0.0)
            ar = []
            for k in range(n_arm):
                ang = 2.0 * math.pi * k / n_arm
                mod = 1.0 + (0.12 * math.cos(4.0 * ang) if u > 0.72 else 0.0)
                ar.append(bm.verts.new((
                    cx + 0.25 * ra * mod * math.cos(ang),
                    ra * mod * math.sin(ang),
                    cz + ra * mod * math.cos(ang),
                )))
            arm_rings.append(ar)
        _grid_rings(bm, arm_rings)
        _cap_fan(bm, arm_rings[-1], (sgn * 0.55, 0.0, 0.875), flip=True)

    head_list = [torso_list[-1]]
    for ih in range(1, head_rings):
        ang = -0.35 * math.pi + 0.83 * math.pi * (ih / float(head_rings - 1))
        zh = max(1.402, min(1.795, 1.60 + 0.20 * math.sin(ang)))
        rh = max(0.016, 0.165 * math.cos(ang))
        ring = []
        for i in range(nt):
            phi = 0.5 * math.pi + 2.0 * math.pi * (i + 0.5) / nt
            bump = 1.0 + 0.035 * math.cos(4.0 * phi) * math.cos(ang)
            ring.append(bm.verts.new((rh * bump * math.cos(phi), rh * 1.12 * bump * math.sin(phi), zh)))
        head_list.append(ring)
    _grid_rings(bm, head_list)
    _cap_fan(bm, head_list[-1], (0.0, 0.0, 1.80), flip=True)

    if escala != 1.0:
        for v in bm.verts:
            v.co *= float(escala)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(nome)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(nome, me)
    bpy.context.collection.objects.link(obj)
    return obj

def _contar_regioes(obj):
    mw = obj.matrix_world
    cos = [mw @ v.co for v in obj.data.vertices]
    zs = [c.z for c in cos]
    xs = [c.x for c in cos]
    z_min = min(zs)
    h = max(zs) - z_min
    cx = 0.5 * (min(xs) + max(xs))
    counts = {"total": len(cos), "head": 0, "hands": 0, "torso": 0, "waist": 0, "bust": 0, "legs": 0, "feet": 0}
    for c in cos:
        zf = (c.z - z_min) / h
        ax = abs(c.x - cx) / h
        if zf >= 0.78:
            counts["head"] += 1
        elif zf <= 0.14:
            counts["feet"] += 1
        elif 0.30 <= zf <= 0.70 and ax >= 0.20:
            counts["hands"] += 1
        elif zf <= 0.50:
            counts["legs"] += 1
        else:
            counts["torso"] += 1
            if 0.50 < zf <= 0.63:
                counts["waist"] += 1
            elif 0.63 < zf < 0.78:
                counts["bust"] += 1
    return counts

def _inspecionar_vg(obj):
    vg_name = postprocess_repair._criar_vg_protecao(obj)
    vg = obj.vertex_groups.get(vg_name)
    mw = obj.matrix_world
    cos = [mw @ v.co for v in obj.data.vertices]
    zs = [c.z for c in cos]
    xs = [c.x for c in cos]
    z_min, h = min(zs), max(zs) - min(zs)
    cx = 0.5 * (min(xs) + max(xs))
    res = {"vg_name": vg_name, "head": [], "hands": [], "torso": [], "legs": [], "feet": []}
    for v, c in zip(obj.data.vertices, cos):
        w = vg.weight(v.index)
        zf = (c.z - z_min) / h
        ax = abs(c.x - cx) / h
        if zf >= 0.78:
            res["head"].append(w)
        elif zf <= 0.14:
            res["feet"].append(w)
        elif 0.30 <= zf <= 0.70 and ax >= 0.20:
            res["hands"].append(w)
        elif zf <= 0.50:
            res["legs"].append(w)
        else:
            res["torso"].append(w)
    obj.vertex_groups.remove(vg)
    return {k: (round(min(v), 4), round(max(v), 4)) if k != "vg_name" and v else v for k, v in res.items()}

alvo = int(cfg["alvo_tris"])
obj_dec = _construir_humanoide("HumDec", 1.0)
topo_init = postprocess_repair._contar_topo_bm(obj_dec, weld_dist=0.0)
tris_init = postprocess_repair.malha_triangulada(obj_dec)
vg_weights = _inspecionar_vg(obj_dec)
c_init = _contar_regioes(obj_dec)
tris_dec = postprocess_repair.decimar(obj_dec, alvo, proteger_cabeca_maos=True)
c_dec = _contar_regioes(obj_dec)

obj_1x = _construir_humanoide("Hum1x", 1.0)
obj_2x = _construir_humanoide("Hum2x", 2.0)
c_1x_pre = _contar_regioes(obj_1x)
c_2x_pre = _contar_regioes(obj_2x)
tris_1x = postprocess_repair._decimar_progressivo(obj_1x, alvo, proteger_cabeca_maos=True)
tris_2x = postprocess_repair._decimar_progressivo(obj_2x, alvo, proteger_cabeca_maos=True)
c_1x_pos = _contar_regioes(obj_1x)
c_2x_pos = _contar_regioes(obj_2x)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "topo_init": list(topo_init),
    "tris_init": tris_init,
    "vg_weights": vg_weights,
    "decimar": {"tris": tris_dec, "pre": c_init, "pos": c_dec},
    "scale_1x": {"tris": tris_1x, "pre": c_1x_pre, "pos": c_1x_pos},
    "scale_2x": {"tris": tris_2x, "pre": c_2x_pre, "pos": c_2x_pos},
}))
"""


@pytest.mark.blender
def test_blender_decimar_humanoide_preserva_torso_cabeca_e_maos_e_invariancia_escala(tmp_path: Path) -> None:
    alvo_tris = 4400
    dados = _rodar_blender(tmp_path, "decimate_torso", _BLENDER_DECIMATE_SCRIPT, {"alvo_tris": alvo_tris})

    assert dados["topo_init"] == [0, 0, 0], f"Malha inicial deve ser fechada/manifold: {dados['topo_init']}"
    assert dados["tris_init"] > 3.5 * alvo_tris

    vg = dados["vg_weights"]
    assert vg["head"] == [0.35, 0.35]
    assert vg["hands"] == [0.45, 0.45]
    assert vg["feet"] == [0.75, 0.75]
    assert vg["legs"] == [0.85, 0.85]
    assert vg["torso"] == [1.0, 1.0]

    dec = dados["decimar"]
    assert dec["tris"] <= alvo_tris
    pre, pos = dec["pre"], dec["pos"]
    rh = pos["head"] / pre["head"]
    rm = pos["hands"] / pre["hands"]
    rt = pos["torso"] / pre["torso"]
    r_waist = pos["waist"] / pre["waist"]
    r_bust = pos["bust"] / pre["bust"]

    assert rt >= 0.055 and pos["torso"] >= 150, f"Torso starved: rt={rt:.4f}, n={pos['torso']}"
    assert r_waist >= 0.05 and pos["waist"] >= 60, f"Waist starved: r_waist={r_waist:.4f}, n={pos['waist']}"
    assert r_bust >= 0.05 and pos["bust"] >= 60, f"Bust starved: r_bust={r_bust:.4f}, n={pos['bust']}"
    assert rh > rt, f"Head retention rh={rh:.4f} must exceed torso rt={rt:.4f}"
    assert rm > rt, f"Hands retention rm={rm:.4f} must exceed torso rt={rt:.4f}"

    s1, s2 = dados["scale_1x"], dados["scale_2x"]
    assert s1["tris"] <= alvo_tris and s2["tris"] <= alvo_tris
    for label, s in (("1x", s1), ("2x", s2)):
        rh_s = s["pos"]["head"] / s["pre"]["head"]
        rm_s = s["pos"]["hands"] / s["pre"]["hands"]
        rt_s = s["pos"]["torso"] / s["pre"]["torso"]
        assert rt_s >= 0.055 and s["pos"]["torso"] >= 150, f"{label} torso starved: rt={rt_s:.4f}, n={s['pos']['torso']}"
        assert s["pos"]["waist"] >= 60 and s["pos"]["bust"] >= 60
        assert rh_s > rt_s and rm_s > rt_s, f"{label} retention ordering broken: rh={rh_s:.4f}, rm={rm_s:.4f}, rt={rt_s:.4f}"

    for reg in ("head", "hands", "torso"):
        share_1 = s1["pos"][reg] / s1["pos"]["total"]
        share_2 = s2["pos"][reg] / s2["pos"]["total"]
        assert abs(share_1 - share_2) <= 0.035, f"Scale drift in {reg} share: 1x={share_1:.4f}, 2x={share_2:.4f}"
        ret_1 = s1["pos"][reg] / s1["pre"][reg]
        ret_2 = s2["pos"][reg] / s2["pre"][reg]
        assert abs(ret_1 - ret_2) <= 0.035, f"Scale drift in {reg} retention: 1x={ret_1:.4f}, 2x={ret_2:.4f}"


# =====================================================================
# Target 2: Front projection alpha erosion + smoothstep feathering
# =====================================================================


def test_erodir_suavizar_alpha_vista_buf_puro_python() -> None:
    assert bake_pbr_nativo_back.np is None, ".venv test expects pure-Python path without numpy"

    w = h = 32
    fg_rgb = (0.20, 0.45, 0.80)
    bg_rgb = (0.92, 0.92, 0.92)
    buf = array("f")
    for y in range(h):
        for x in range(w):
            if x < 24 and y < 24:
                buf.extend((*fg_rgb, 1.0))
            else:
                buf.extend((*bg_rgb, 0.0))
    orig = array("f", buf)

    out = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(buf, w, h, erode_px=2, feather_px=4)
    assert isinstance(out, array)
    assert buf == orig, "Input buffer must not be mutated in-place"

    def _alpha(x: int, y: int) -> float:
        return float(out[(y * w + x) * 4 + 3])

    for y in range(h):
        for x in range(w):
            o = (y * w + x) * 4
            assert tuple(out[o : o + 3]) == tuple(orig[o : o + 3])

    # Outermost 2px rim bordering transparency (x in {22,23} or y in {22,23}) and outside are zeroed
    for y in range(h):
        for x in range(w):
            if x >= 22 or y >= 22:
                assert _alpha(x, y) == 0.0, f"Expected zero alpha at ({x},{y}), got {_alpha(x, y)}"

    # Smooth monotonically rising smoothstep over feather_px=4 inward along x (at y=10) and y (at x=10)
    ramp_x = [_alpha(22 - step, 10) for step in range(1, 6)]
    ramp_y = [_alpha(10, 22 - step) for step in range(1, 6)]
    for step, (ax, ay) in enumerate(zip(ramp_x, ramp_y), start=1):
        t = min(1.0, step / 5.0)
        exp = t * t * (3.0 - 2.0 * t)
        assert abs(ax - exp) < 1e-5 and abs(ay - exp) < 1e-5
    assert all(0.0 < ramp_x[i] < ramp_x[i + 1] <= 1.0 for i in range(4))
    assert ramp_x[-1] == 1.0 and ramp_y[-1] == 1.0

    # Foreground adjacent to image frame boundaries (x=0 or y=0, away from transparency) stays 1.0
    for x in range(17):
        assert _alpha(x, 0) == 1.0
    for y in range(17):
        assert _alpha(0, y) == 1.0

    # Uniform full-alpha and uniform zero-alpha edge cases
    full = array("f", [0.4, 0.5, 0.6, 1.0] * (8 * 8))
    out_full = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(full, 8, 8, erode_px=2, feather_px=4)
    assert all(abs(out_full[i * 4 + 3] - 1.0) < 1e-6 for i in range(64))

    zero = array("f", [0.4, 0.5, 0.6, 0.0] * (8 * 8))
    out_zero = bake_pbr_nativo_back._erodir_suavizar_alpha_vista_buf(zero, 8, 8, erode_px=2, feather_px=4)
    assert all(out_zero[i * 4 + 3] == 0.0 for i in range(64))


_BLENDER_FRONT_FEATHER_SCRIPT = """
import json, math, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_nativo_back as bnb, bake_pbr_config as bcfg, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene

# Symmetric humanoid-proportioned mesh with:
# - contour strip near x=0.30 (ny=1.0)
# - front interior panel (ny=1.0)
# - lateral chamfer panel (ny=0.50, nx=sqrt(0.75))
# - back panel (ny=-1.0)
# - symmetric left/right/head/bottom closure for head-alignment & valid bbox
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_quad(pts, uv_box):
    vs = [bm.verts.new(p) for p in pts]
    f = bm.faces.new(vs)
    u0, u1, v0, v1 = uv_box
    uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    for lp, uv in zip(f.loops, uvs):
        lp[uv_lay].uv = uv
    return f

ny_lat = 0.50
nx_lat = math.sqrt(1.0 - ny_lat * ny_lat)
# Chamfer displacement from (x1=0.14, y=0.18) along tangent (0.50, -sqrt(0.75), 0) -> outward normal (sqrt(0.75), 0.50, 0)
w_lat = 0.12
x_c0, y_c0 = 0.14, 0.18
x_c1, y_c1 = x_c0 + w_lat * ny_lat, y_c0 - w_lat * nx_lat  # (0.20, 0.07608)

# Dedicated non-overlapping UV islands in UVMap:
# contour_r: [0.04, 0.18] x [0.04, 0.18]
# front_int: [0.24, 0.44] x [0.24, 0.44]
# lat_050:   [0.50, 0.70] x [0.24, 0.44]
# back_face: [0.76, 0.94] x [0.24, 0.44]
f_front = _add_quad([(0.14, 0.18, 0.35), (-0.14, 0.18, 0.35), (-0.14, 0.18, 1.35), (0.14, 0.18, 1.35)], (0.24, 0.44, 0.24, 0.44))
f_lat_r = _add_quad([(x_c1, y_c1, 0.35), (x_c0, y_c0, 0.35), (x_c0, y_c0, 1.35), (x_c1, y_c1, 1.35)], (0.50, 0.70, 0.24, 0.44))
f_lat_l = _add_quad([(-x_c0, y_c0, 0.35), (-x_c1, y_c1, 0.35), (-x_c1, y_c1, 1.35), (-x_c0, y_c0, 1.35)], (0.04, 0.18, 0.50, 0.70))
f_contour_r = _add_quad([(0.300, 0.02, 0.40), (0.298, 0.02, 0.40), (0.298, 0.02, 1.30), (0.300, 0.02, 1.30)], (0.04, 0.18, 0.04, 0.18))
f_contour_l = _add_quad([(-0.298, 0.02, 0.40), (-0.300, 0.02, 0.40), (-0.300, 0.02, 1.30), (-0.298, 0.02, 1.30)], (0.04, 0.18, 0.76, 0.94))
f_back = _add_quad([(-0.14, -0.18, 0.35), (0.14, -0.18, 0.35), (0.14, -0.18, 1.35), (-0.14, -0.18, 1.35)], (0.76, 0.94, 0.24, 0.44))
# Symmetric head & bottom bounding elements (UV tucked in small corner [0.95, 0.99])
_add_quad([(0.10, 0.12, 1.45), (-0.10, 0.12, 1.45), (-0.10, 0.12, 1.80), (0.10, 0.12, 1.80)], (0.95, 0.99, 0.95, 0.99))
_add_quad([(0.10, 0.12, 0.00), (-0.10, 0.12, 0.00), (-0.10, 0.12, 0.25), (0.10, 0.12, 0.25)], (0.95, 0.99, 0.88, 0.92))

bm.normal_update()
ny_check = {
    "front": float(f_front.normal.y),
    "lat_r": float(f_lat_r.normal.y),
    "contour_r": float(f_contour_r.normal.y),
    "back": float(f_back.normal.y),
}

me = bpy.data.meshes.new("FrontFeatherMesh")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("FrontFeatherObj", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj

px = 256
def _s2l(v):
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

init_srgb = 0.16
img_bc = bpy.data.images.new("bc_init", width=px, height=px, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", [init_srgb, init_srgb, init_srgb, 1.0] * (px * px)))

img_hints = bpy.data.images.new("hints_diel", width=px, height=px, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.0, 0.55, 1.0, 1.0] * (px * px)))

res = bnb.aplicar_vista_frontal_pbr_nativo(
    cena, obj, img_bc, cfg["path_bc"], px, "lyra_front", cfg["path_front"],
    img_hints_valid=img_hints, tipo_item="personagem_humanoide",
)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "ny_check": ny_check,
    "res": res,
    "init_srgb_255": int(round(init_srgb * 255)),
}))
"""


@pytest.mark.blender
def test_blender_aplicar_vista_frontal_suprime_halo_e_preserva_lateral_ny050(tmp_path: Path) -> None:
    # Build 512x512 front cutout: transparent outside [64..447], 2px bright #EBEBEB halo on rim,
    # dark textured subject inside [66..445]
    sz = 512
    im_front = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    px_f = im_front.load()
    assert px_f is not None
    for y in range(64, 448):
        for x in range(64, 448):
            if x < 66 or x >= 446 or y < 66 or y >= 446:
                px_f[x, y] = (235, 235, 235, 255)
            else:
                checker = ((x // 16) + (y // 16)) % 2
                px_f[x, y] = (28, 72, 138, 255) if checker == 0 else (46, 102, 178, 255)
    path_front = tmp_path / "front_cutout.png"
    im_front.save(path_front, format="PNG")
    path_bc = tmp_path / "lyra_baseColor.png"

    dados = _rodar_blender(
        tmp_path,
        "front_feather",
        _BLENDER_FRONT_FEATHER_SCRIPT,
        {"path_front": str(path_front), "path_bc": str(path_bc)},
    )
    ny = dados["ny_check"]
    assert abs(ny["front"] - 1.0) < 1e-4
    assert abs(ny["lat_r"] - 0.50) < 1e-3
    assert abs(ny["contour_r"] - 1.0) < 1e-4
    assert abs(ny["back"] + 1.0) < 1e-4

    res = dados["res"]
    assert res["vista_front_aplicada"] is True and res["pixels_mesclados"] > 0
    assert path_bc.is_file()

    with Image.open(path_bc) as im_bc:
        rgb = im_bc.convert("RGB")
        w, h = rgb.size
        base_c = dados["init_srgb_255"]

        def _sample_uv_box(u0: float, u1: float, v0: float, v1: float) -> list[tuple[int, int, int]]:
            xs = range(int(u0 * w) + 2, int(u1 * w) - 1)
            ys = range(int((1.0 - v1) * h) + 2, int((1.0 - v0) * h) - 1)
            return [rgb.getpixel((x, y)) for y in ys for x in xs]

        def _mean_delta(samples: list[tuple[int, int, int]]) -> float:
            return sum(math.sqrt((r - base_c) ** 2 + (g - base_c) ** 2 + (b - base_c) ** 2) for r, g, b in samples) / len(samples)

        contour_px = _sample_uv_box(0.04, 0.18, 0.04, 0.18)
        front_px = _sample_uv_box(0.24, 0.44, 0.24, 0.44)
        lat_px = _sample_uv_box(0.50, 0.70, 0.24, 0.44)
        back_px = _sample_uv_box(0.76, 0.94, 0.24, 0.44)

    # 2px #EBEBEB (235) halo along contour is suppressed (nowhere near 235)
    assert max(max(c) for c in contour_px) <= 80, f"Halo leaked into contour: max={max(max(c) for c in contour_px)}"
    assert _mean_delta(contour_px) < 15.0

    # Crisp interior front projection: large shift + preserved texture modulation
    delta_front = _mean_delta(front_px)
    blue_vals = [b for _, _, b in front_px]
    assert delta_front >= 40.0
    assert (max(blue_vals) - min(blue_vals)) >= 12

    # Lateral ny=0.50 surface keeps delta >= 0.70 * front (ny=1.0) delta
    delta_lat = _mean_delta(lat_px)
    assert delta_lat >= 0.70 * delta_front, f"Lateral delta={delta_lat:.2f} < 0.70 * front={delta_front:.2f}"

    # Back face untouched
    assert _mean_delta(back_px) <= 2.0


# =====================================================================
# Target 3: Semantic ORM + SSS (pure Python, Blender numpy, Cycles, budget)
# =====================================================================


def _construir_fixture_orm_sss(px: int = 32) -> tuple[array, array, array, array, dict[str, list[tuple[int, int, tuple[float, ...]]]]]:
    """Builds deterministic spatially-separated semantic test patches for refinar_orm_e_gerar_sss_buf."""
    n_px = px * px
    hints = array("f", [0.05, 0.50, 0.25, 1.0] * n_px)
    bc = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
    sem = array("f", [0.88, 0.0, 0.0, 0.0] * n_px)
    thick = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
    pontos: dict[str, list[tuple[int, int, tuple[float, ...]]]] = {
        "skin_thin": [],
        "skin_thick": [],
        "eyes": [],
        "lips": [],
        "hair": [],
        "hair_bright": [],
        "cloth": [],
        "metal_skin": [],
        "invalid_uv": [],
    }

    def _fill_block(x0: int, y0: int, bw_b: int, bh_b: int, tag: str, srgb: tuple[float, float, float], sem_rgba: tuple[float, float, float, float], met: float, rough_list: list[float], fw: float, tk_val: float) -> None:
        for dy in range(bh_b):
            for dx in range(bw_b):
                x, y = x0 + dx, y0 + dy
                off = (y * px + x) * 4
                r_c = rough_list[(dy * bw_b + dx) % len(rough_list)]
                hints[off : off + 4] = array("f", [met, r_c, fw, 1.0])
                bc[off : off + 4] = array("f", [_srgb_to_linear(srgb[0]), _srgb_to_linear(srgb[1]), _srgb_to_linear(srgb[2]), 1.0])
                sem[off : off + 4] = array("f", sem_rgba)
                thick[off : off + 4] = array("f", [tk_val, tk_val, tk_val, 1.0])
                if 1 <= dx <= bw_b - 2 and 1 <= dy <= bh_b - 2:
                    pontos[tag].append((x, y, (met, r_c, fw)))

    _fill_block(0, 0, 5, 5, "skin_thin", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.25, [0.15, 0.68, 0.90], 0.20, 0.12)
    _fill_block(7, 0, 5, 5, "skin_thick", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.10, [0.62, 0.68, 0.76], 0.40, 0.88)
    _fill_block(16, 0, 5, 5, "eyes", (0.92, 0.94, 0.96), (0.90, 0.85, 1.0, 1.0), 0.20, [0.02, 0.15, 0.75], 0.30, 0.20)
    _fill_block(24, 0, 5, 5, "lips", (0.70, 0.30, 0.30), (0.90, 0.50, 1.0, 1.0), 0.10, [0.10, 0.40, 0.75], 0.20, 0.25)
    _fill_block(0, 16, 5, 5, "hair", (0.15, 0.14, 0.18), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.76, 0.90], 0.15, 0.20)
    _fill_block(8, 16, 5, 5, "hair_bright", (0.90, 0.90, 0.90), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.50, 0.80], 0.35, 0.20)
    _fill_block(16, 16, 5, 5, "cloth", (0.15, 0.25, 0.55), (0.45, 0.0, 0.0, 1.0), 0.10, [0.30, 0.86, 0.98], 0.10, 0.20)
    _fill_block(24, 16, 5, 5, "metal_skin", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.65, [0.31, 0.62, 0.88], 0.40, 0.20)
    _fill_block(0, 24, 5, 5, "invalid_uv", (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 0.0), 0.12, [0.33, 0.61, 0.77], 0.20, 0.20)
    return hints, bc, sem, thick, pontos


def _verificar_contrato_orm_sss(hints_out: Any, sss_buf: Any, info: dict[str, Any], pontos: dict[str, list[tuple[int, int, tuple[float, ...]]]], px: int = 32) -> None:
    assert info["aplicado"] is True and info["sss_gerado"] is True
    assert info["pixels_pele"] == 50 and info["pixels_olhos"] == 25 and info["pixels_labios"] == 25
    assert info["pixels_cabelo"] == 25 and info["pixels_tecido"] == 25

    def _h(x: int, y: int) -> tuple[float, float, float]:
        o = (y * px + x) * 4
        return float(hints_out[o]), float(hints_out[o + 1]), float(hints_out[o + 2])

    def _sss(x: int, y: int) -> float:
        return float(sss_buf[(y * px + x) * 4])

    eps = 1e-5
    for x, y, _ in pontos["skin_thin"] + pontos["skin_thick"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.62 - eps) <= rgh <= (0.76 + eps) and fw >= 1.0
        assert _sss(x, y) > 0.20

    # Thin skin SSS exceeds thick skin SSS
    cx_t, cy_t, _ = pontos["skin_thin"][len(pontos["skin_thin"]) // 2]
    cx_k, cy_k, _ = pontos["skin_thick"][len(pontos["skin_thick"]) // 2]
    assert _sss(cx_t, cy_t) > _sss(cx_k, cy_k) + 0.15

    for x, y, _ in pontos["eyes"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.10 - eps) <= rgh <= (0.22 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, _ in pontos["lips"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.34 - eps) <= rgh <= (0.46 + eps) and fw >= 1.0
        assert _sss(x, y) > 0.20

    for x, y, _ in pontos["hair"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.72 - eps) <= rgh <= (0.85 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, orig in pontos["hair_bright"]:
        met, rgh, fw = _h(x, y)
        assert abs(met - orig[0]) < 1e-5 and abs(rgh - orig[1]) < 1e-5 and abs(fw - orig[2]) < 1e-5

    for x, y, _ in pontos["cloth"]:
        met, rgh, fw = _h(x, y)
        assert met == 0.0 and (0.82 - eps) <= rgh <= (0.95 + eps) and fw >= 1.0
        assert _sss(x, y) == 0.0

    for x, y, orig in pontos["metal_skin"] + pontos["invalid_uv"]:
        met, rgh, fw = _h(x, y)
        assert abs(met - orig[0]) < 1e-5 and abs(rgh - orig[1]) < 1e-5 and abs(fw - orig[2]) < 1e-5
        assert _sss(x, y) == 0.0


def test_refinar_orm_e_gerar_sss_buf_pure_python_e_limiar() -> None:
    assert bake_pbr_sss.np is None, ".venv test expects pure-Python path without numpy"
    hints, bc, sem, thick, pontos = _construir_fixture_orm_sss(32)
    sss_buf, info = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(hints, bc, sem, thick, 32, 32, 32, 32, bc_linear=True)
    _verificar_contrato_orm_sss(hints, sss_buf, info, pontos, 32)

    # Exact sss_gerado threshold: skin_frac >= 0.015 on 20x20 (400 valid UV pixels)
    for n_skin, expected_sss in ((5, False), (6, True)):
        n_px = 20 * 20
        h_t = array("f", [0.0, 0.5, 1.0, 1.0] * n_px)
        b_t = array("f", [_srgb_to_linear(0.15), _srgb_to_linear(0.25), _srgb_to_linear(0.55), 1.0] * n_px)
        s_t = array("f", [0.45, 0.0, 0.0, 1.0] * n_px)
        for i in range(n_skin):
            o = i * 4
            b_t[o : o + 4] = array("f", [_srgb_to_linear(0.78), _srgb_to_linear(0.56), _srgb_to_linear(0.45), 1.0])
            s_t[o : o + 4] = array("f", [0.50, 0.0, 0.0, 1.0])
        _, inf_t = bake_pbr_sss.refinar_orm_e_gerar_sss_buf(h_t, b_t, s_t, None, 20, 20, 20, 20, bc_linear=True)
        assert inf_t["sss_gerado"] is expected_sss


_BLENDER_SSS_SCRIPT = """
import json, math, os, sys, bpy, bmesh
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_sss as bsss, bake_pbr_config as bcfg, postprocess

def _s2l(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

# 1. Parity check of numpy path inside Blender
px = 32
n_px = px * px
h_np = array("f", [0.05, 0.50, 0.25, 1.0] * n_px)
bc_np = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)
sem_np = array("f", [0.88, 0.0, 0.0, 0.0] * n_px)
tk_np = array("f", [0.50, 0.50, 0.50, 1.0] * n_px)

def _fill(x0, y0, bw_b, bh_b, srgb, sem_rgba, met, rlist, fw, tk_v):
    for dy in range(bh_b):
        for dx in range(bw_b):
            o = ((y0 + dy) * px + (x0 + dx)) * 4
            rc = rlist[(dy * bw_b + dx) % len(rlist)]
            h_np[o : o + 4] = array("f", [met, rc, fw, 1.0])
            bc_np[o : o + 4] = array("f", [_s2l(srgb[0]), _s2l(srgb[1]), _s2l(srgb[2]), 1.0])
            sem_np[o : o + 4] = array("f", sem_rgba)
            tk_np[o : o + 4] = array("f", [tk_v, tk_v, tk_v, 1.0])

_fill(0, 0, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.25, [0.15, 0.68, 0.90], 0.20, 0.12)
_fill(7, 0, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.10, [0.62, 0.68, 0.76], 0.40, 0.88)
_fill(16, 0, 5, 5, (0.92, 0.94, 0.96), (0.90, 0.85, 1.0, 1.0), 0.20, [0.02, 0.15, 0.75], 0.30, 0.20)
_fill(24, 0, 5, 5, (0.70, 0.30, 0.30), (0.90, 0.50, 1.0, 1.0), 0.10, [0.10, 0.40, 0.75], 0.20, 0.25)
_fill(0, 16, 5, 5, (0.15, 0.14, 0.18), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.76, 0.90], 0.15, 0.20)
_fill(8, 16, 5, 5, (0.90, 0.90, 0.90), (0.85, 0.0, 1.0, 1.0), 0.15, [0.20, 0.50, 0.80], 0.35, 0.20)
_fill(16, 16, 5, 5, (0.15, 0.25, 0.55), (0.45, 0.0, 0.0, 1.0), 0.10, [0.30, 0.86, 0.98], 0.10, 0.20)
_fill(24, 16, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 1.0), 0.65, [0.31, 0.62, 0.88], 0.40, 0.20)
_fill(0, 24, 5, 5, (0.78, 0.56, 0.45), (0.50, 0.0, 0.0, 0.0), 0.12, [0.33, 0.61, 0.77], 0.20, 0.20)

sss_np, info_np = bsss.refinar_orm_e_gerar_sss_buf(h_np, bc_np, sem_np, tk_np, px, px, px, px, bc_linear=True)
th_checks = []
for n_s in (5, 6):
    ht = array("f", [0.0, 0.5, 1.0, 1.0] * 400)
    bt = array("f", [_s2l(0.15), _s2l(0.25), _s2l(0.55), 1.0] * 400)
    st = array("f", [0.45, 0.0, 0.0, 1.0] * 400)
    for i in range(n_s):
        bt[i * 4 : i * 4 + 4] = array("f", [_s2l(0.78), _s2l(0.56), _s2l(0.45), 1.0])
        st[i * 4 : i * 4 + 4] = array("f", [0.50, 0.0, 0.0, 1.0])
    _, inf = bsss.refinar_orm_e_gerar_sss_buf(ht, bt, st, None, 20, 20, 20, 20, bc_linear=True)
    th_checks.append(bool(inf["sss_gerado"]))

# 2. Full Blender integration test of aplicar_orm_semantico_e_sss
postprocess.limpar_cena()
cena = bpy.context.scene
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")

def _add_subdiv_box(min_xyz, max_xyz, cuts, uv_quad):
    ret = bmesh.ops.create_cube(bm, size=1.0)
    verts = ret["verts"]
    faces = list({f for v in verts for f in v.link_faces})
    edges = list({e for f in faces for e in f.edges})
    cx = 0.5 * (min_xyz[0] + max_xyz[0])
    cy = 0.5 * (min_xyz[1] + max_xyz[1])
    cz = 0.5 * (min_xyz[2] + max_xyz[2])
    sx = max_xyz[0] - min_xyz[0]
    sy = max_xyz[1] - min_xyz[1]
    sz = max_xyz[2] - min_xyz[2]
    for v in verts:
        v.co = (v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz)
    sub = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)
    all_faces = list({g for g in sub["geom"] if isinstance(g, bmesh.types.BMFace)} | set(faces))
    u0, u1, v0, v1 = uv_quad
    for f in all_faces:
        if not f.is_valid:
            continue
        for lp in f.loops:
            # Map face local coords cleanly inside its UV quadrant
            fx = (lp.vert.co.x - min_xyz[0]) / max(sx, 1e-6)
            fz = (lp.vert.co.z - min_xyz[2]) / max(sz, 1e-6)
            fy = (lp.vert.co.y - min_xyz[1]) / max(sy, 1e-6)
            uu = u0 + (0.65 * fx + 0.35 * fy) * (u1 - u0)
            vv = v0 + (0.65 * fz + 0.35 * fy) * (v1 - v0)
            lp[uv_lay].uv = (max(u0, min(u1, uu)), max(v0, min(v1, vv)))

# Lower cloth band (z=0..0.75) in UV [0.05, 0.42] x [0.05, 0.42]
_add_subdiv_box((-0.22, -0.18, 0.00), (0.22, 0.18, 0.75), cuts=4, uv_quad=(0.05, 0.42, 0.05, 0.42))
# Thick skin torso/head (z=0.75..1.80, thickness 0.36 > 2*0.135) in UV [0.55, 0.92] x [0.05, 0.42]
_add_subdiv_box((-0.20, -0.18, 0.75), (0.20, 0.18, 1.80), cuts=4, uv_quad=(0.55, 0.92, 0.05, 0.42))
# Thin skin ear slab (y thickness = 0.018 << 0.135) in UV [0.05, 0.42] x [0.55, 0.92]
_add_subdiv_box((0.22, -0.009, 1.44), (0.29, 0.009, 1.66), cuts=4, uv_quad=(0.05, 0.42, 0.55, 0.92))

bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
me = bpy.data.meshes.new("HumanSssMesh")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("HumanSssObj", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj

px_sub = 192
skin_lin = (_s2l(0.78), _s2l(0.56), _s2l(0.45), 1.0)
cloth_lin = (_s2l(0.15), _s2l(0.25), _s2l(0.55), 1.0)
img_bc = bpy.data.images.new("hum_bc", width=px_sub, height=px_sub, alpha=False)
img_bc.colorspace_settings.name = "sRGB"
bc_pix = array("f", list(cloth_lin) * (px_sub * px_sub))
for y in range(px_sub):
    for x in range(px_sub):
        if x >= px_sub // 2 or y >= px_sub // 2:
            o = (y * px_sub + x) * 4
            bc_pix[o : o + 4] = array("f", skin_lin)
img_bc.pixels.foreach_set(bc_pix)

img_hints = bpy.data.images.new("hum_hints", width=px_sub, height=px_sub, alpha=False)
img_hints.colorspace_settings.name = "Non-Color"
img_hints.pixels.foreach_set(array("f", [0.10, 0.50, 1.0, 1.0] * (px_sub * px_sub)))

info_elmo = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["skip_dir"], "lyra_elmo", px_sub,
    tipo_item="personagem_humanoide", elmo_fechado=True,
)
info_prop = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["skip_dir"], "lyra_prop", px_sub,
    tipo_item="prop_estatico",
)
info_ok = bsss.aplicar_orm_semantico_e_sss(
    cena, obj, img_hints, img_bc, cfg["out_dir"], "lyra_sss_ok", px_sub,
    tipo_item="personagem_humanoide",
)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "np_loaded": bsss.np is not None,
    "np_hints": list(h_np),
    "np_sss": list(sss_np),
    "np_info": info_np,
    "th_checks": th_checks,
    "poly_count": len(obj.data.polygons),
    "info_elmo": info_elmo,
    "info_prop": info_prop,
    "info_ok": info_ok,
}))
"""


@pytest.mark.blender
def test_blender_refinar_orm_numpy_e_aplicar_orm_semantico_sss(tmp_path: Path) -> None:
    out_dir = tmp_path / "sss_out"
    skip_dir = tmp_path / "sss_skip"
    out_dir.mkdir()
    skip_dir.mkdir()
    dados = _rodar_blender(
        tmp_path,
        "orm_sss",
        _BLENDER_SSS_SCRIPT,
        {"out_dir": str(out_dir), "skip_dir": str(skip_dir)},
    )
    assert dados["np_loaded"] is True
    _, _, _, _, pontos = _construir_fixture_orm_sss(32)
    _verificar_contrato_orm_sss(dados["np_hints"], dados["np_sss"], dados["np_info"], pontos, 32)
    assert dados["th_checks"] == [False, True]

    assert dados["poly_count"] >= 400
    assert dados["info_elmo"]["sss_gerado"] is False and dados["info_elmo"]["aplicado"] is False
    assert dados["info_prop"]["sss_gerado"] is False and dados["info_prop"]["aplicado"] is False
    assert not (skip_dir / "lyra_elmo_sss.png").exists()
    assert not (skip_dir / "lyra_prop_sss.png").exists()

    info_ok = dados["info_ok"]
    assert info_ok["aplicado"] is True and info_ok["sss_gerado"] is True
    sss_path = out_dir / "lyra_sss_ok_sss.png"
    assert sss_path.is_file() and info_ok["caminho"] == "lyra_sss_ok_sss.png"

    with Image.open(sss_path) as im_sss:
        w, h = im_sss.size
        assert w == h and w > 0 and (w & (w - 1)) == 0, f"SSS size must be POT, got {(w, h)}"
        assert w == 128, f"Expected px_sub=192 clamped down to POT 128, got {w}"
        gray = im_sss.convert("L")

        def _mean_quad(u0: float, u1: float, v0: float, v1: float) -> float:
            xs = range(int(u0 * w) + 4, int(u1 * w) - 4)
            ys = range(int((1.0 - v1) * h) + 4, int((1.0 - v0) * h) - 4)
            vals = [gray.getpixel((x, y)) / 255.0 for y in ys for x in xs]
            return sum(vals) / len(vals)

        cloth_sss = _mean_quad(0.05, 0.42, 0.05, 0.42)
        torso_sss = _mean_quad(0.55, 0.92, 0.05, 0.42)
        ear_sss = _mean_quad(0.05, 0.42, 0.55, 0.92)

    assert cloth_sss <= 0.02, f"Cloth should have ~0 SSS, got {cloth_sss:.4f}"
    assert torso_sss >= 0.25, f"Thick skin torso should have nonzero SSS, got {torso_sss:.4f}"
    assert ear_sss > torso_sss + 0.12, f"Thin ear slab ({ear_sss:.4f}) must exceed thick torso ({torso_sss:.4f})"


_BLENDER_BUDGET_SCRIPT = """
import json, os, sys, bpy
from array import array
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_maps as bmaps, bake_pbr_config as bcfg, postprocess

postprocess.limpar_cena()
cena = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
mat = bpy.data.materials.new("BudgetMat")
mat.use_nodes = True
nt = mat.node_tree
obj.data.materials.append(mat)

saida = cfg["saida_dir"]
specs = [
    ("lyra_sss.png", "Non-Color", (0.8, 0.8, 0.8, 1.0)),
    ("lyra_emissive.png", "sRGB", (0.2, 0.6, 0.9, 1.0)),
    ("lyra_baseColor.png", "sRGB", (0.5, 0.4, 0.3, 1.0)),
    ("lyra_normal.png", "Non-Color", (0.5, 0.5, 1.0, 1.0)),
    ("lyra_orm.png", "Non-Color", (0.9, 0.5, 0.0, 1.0)),
]
sz_init = 2560
est = bcfg._capturar_estado_cena(cena)
bcfg._configurar_render_png_linear(cena)
cena.render.image_settings.compression = 90
try:
    for idx, (fname, cs, rgba) in enumerate(specs):
        cam = os.path.join(saida, fname)
        im = bpy.data.images.new(fname, width=sz_init, height=sz_init, alpha=False)
        im.colorspace_settings.name = cs
        im.pixels.foreach_set(array("f", list(rgba) * (sz_init * sz_init)))
        im.save_render(filepath=cam, scene=cena)
        bpy.data.images.remove(im)
        loaded = bpy.data.images.load(cam, check_existing=False)
        loaded.colorspace_settings.name = cs
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = loaded
finally:
    bcfg._restaurar_estado_cena(cena, est)

glb_path = cfg["glb_path"]
limite = 1000
open(glb_path, "wb").write(b"X" * 5000)

texturas = [
    {"caminho": "lyra_sss.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_sss.png"))},
    {"caminho": "lyra_emissive.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_emissive.png"))},
    {"caminho": "lyra_baseColor.png", "papel": "textura", "bytes": os.path.getsize(os.path.join(saida, "lyra_baseColor.png"))},
    {"caminho": "lyra_normal.png", "papel": "normal", "bytes": os.path.getsize(os.path.join(saida, "lyra_normal.png"))},
    {"caminho": "lyra_orm.png", "papel": "orm", "bytes": os.path.getsize(os.path.join(saida, "lyra_orm.png"))},
]

historico = []
def _snapshot():
    snap = {}
    for nd in nt.nodes:
        if nd.type == "TEX_IMAGE" and nd.image is not None:
            bn = os.path.basename(nd.image.filepath or nd.image.name)
            snap[bn] = list(nd.image.size)
    return snap

def _reexportar():
    historico.append(_snapshot())
    # Stay oversized through call #1 (2048 submaps) and #2 (2048 baseColor), shrink on call #3 (1024 submaps)
    open(glb_path, "wb").write(b"X" * (800 if len(historico) >= 3 else 5000))

bmaps.ajustar_resolucao_orcamento(obj, saida, texturas, glb_path, limite, _reexportar)

open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "historico": historico,
    "final_snap": _snapshot(),
}))
"""


@pytest.mark.blender
def test_blender_ajustar_resolucao_orcamento_2048_antes_1024_e_pula_sss_emissive(tmp_path: Path) -> None:
    saida_dir = tmp_path / "budget"
    saida_dir.mkdir()
    glb_path = tmp_path / "lyra.glb"
    dados = _rodar_blender(
        tmp_path,
        "budget_2048",
        _BLENDER_BUDGET_SCRIPT,
        {"saida_dir": str(saida_dir), "glb_path": str(glb_path)},
    )
    hist = dados["historico"]
    assert len(hist) == 3

    # Call 1: submaps stepped to 2048 BEFORE 1024 and BEFORE baseColor
    assert hist[0]["lyra_normal.png"] == [2048, 2048]
    assert hist[0]["lyra_orm.png"] == [2048, 2048]
    assert hist[0]["lyra_baseColor.png"] == [2560, 2560]

    # Call 2: baseColor stepped to 2048
    assert hist[1]["lyra_baseColor.png"] == [2048, 2048]

    # Call 3: submaps stepped from 2048 to 1024
    assert hist[2]["lyra_normal.png"] == [1024, 1024]
    assert hist[2]["lyra_orm.png"] == [1024, 1024]

    # _sss.png and _emissive.png were NEVER touched even with papel="textura" and size=2560
    for snap in (*hist, dados["final_snap"]):
        assert snap["lyra_sss.png"] == [2560, 2560]
        assert snap["lyra_emissive.png"] == [2560, 2560]
    for fname in ("lyra_sss.png", "lyra_emissive.png"):
        with Image.open(saida_dir / fname) as im:
            assert im.size == (2560, 2560)


# =====================================================================
# Target 4: Godot & Roblox wiring
# =====================================================================


@pytest.mark.parametrize("nome_arq", ["lyra_sss.png", "sss.png"])
def test_sync_godot_sidecars_sss_linear_sem_normal_map(tmp_path: Path, nome_arq: str) -> None:
    png_path = tmp_path / nome_arq
    Image.new("L", (8, 8), 128).save(png_path, format="PNG")
    sidecars = sync_godot_sidecars.aplicar_sidecars_godot(png_path, "test-sss")
    imp = Path(f"{png_path}.import")
    assert sidecars == [imp.resolve(strict=False)] and imp.is_file()

    params = _ler_params_import(imp)
    assert params["process/hdr_as_srgb"] == "false"
    assert params["compress/normal_map"] == "0"
    assert params["compress/mode"] == "2"

    # Existing stale .import gets corrected
    imp.write_text(
        '[remap]\n\nimporter="texture"\ntype="CompressedTexture2D"\n\n[params]\n\nprocess/hdr_as_srgb=true\ncompress/normal_map=1\n',
        encoding="utf-8",
    )
    sync_godot_sidecars.aplicar_sidecars_godot(png_path, "test-sss-fix")
    params_fix = _ler_params_import(imp)
    assert params_fix["process/hdr_as_srgb"] == "false"
    assert params_fix["compress/normal_map"] == "0"

    # Contrast with normal and baseColor
    norm_path = tmp_path / "lyra_normal.png"
    bc_path = tmp_path / "lyra_baseColor.png"
    Image.new("RGB", (8, 8), (128, 128, 255)).save(norm_path, format="PNG")
    Image.new("RGB", (8, 8), (180, 140, 120)).save(bc_path, format="PNG")
    sync_godot_sidecars.aplicar_sidecars_godot(norm_path, "test-nm")
    sync_godot_sidecars.aplicar_sidecars_godot(bc_path, "test-bc")
    assert _ler_params_import(Path(f"{norm_path}.import"))["compress/normal_map"] == "1"
    bc_params = _ler_params_import(Path(f"{bc_path}.import"))
    assert bc_params["compress/normal_map"] == "0"
    assert "process/hdr_as_srgb" not in bc_params


def test_sync_godot_index_registra_sss_sem_sobrescrever_basecolor(tmp_path: Path) -> None:
    destino_gd = tmp_path / "Forge3DAssets.gd"
    recs = [
        {
            "asset_id": "lyra.sss.antes",
            "perfil": "godot4-aa",
            "files": [
                {"caminho": "lyra.glb", "papel": "mesh"},
                {"caminho": "lyra_sss.png", "papel": "textura"},
                {"caminho": "lyra_emissive.png", "papel": "textura"},
                {"caminho": "lyra_baseColor.png", "papel": "textura"},
                {"caminho": "lyra_normal.png", "papel": "normal"},
                {"caminho": "lyra_orm.png", "papel": "orm"},
            ],
        },
        {
            "asset_id": "lyra.sss.depois",
            "perfil": "godot4-aa",
            "files": [
                {"caminho": "hero.glb", "papel": "mesh"},
                {"caminho": "baseColor.png", "papel": "textura"},
                {"caminho": "sss.png", "papel": "textura"},
            ],
        },
    ]
    res = sync_godot.gerar_assets_gd(recs, destino_gd, res_prefix="res://assets")
    assert res["ok"] is True and res["total"] == 2

    tex_antes = res["assets"]["lyra.sss.antes"]["textures"]
    assert tex_antes["sss"] == "res://assets/lyra_sss.png"
    assert tex_antes["emissive"] == "res://assets/lyra_emissive.png"
    assert tex_antes["baseColor"] == "res://assets/lyra_baseColor.png"
    assert tex_antes["normal"] == "res://assets/lyra_normal.png"
    assert tex_antes["orm"] == "res://assets/lyra_orm.png"

    tex_depois = res["assets"]["lyra.sss.depois"]["textures"]
    assert tex_depois["sss"] == "res://assets/sss.png"
    assert tex_depois["baseColor"] == "res://assets/baseColor.png"

    gd_text = destino_gd.read_text(encoding="utf-8")
    assert '"sss": "res://assets/lyra_sss.png"' in gd_text
    assert '"baseColor": "res://assets/lyra_baseColor.png"' in gd_text


def test_upload_glb_inferir_papel_textura_roblox_ignora_sss() -> None:
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("nested/dir/lyra_sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", None) is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", "sss") is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_baseColor.png", "textura") == "ColorMap"
    assert upload_glb.inferir_papel_textura_roblox("lyra_orm.png", "orm") == "OrmPacked"


def _construir_glb_2_superficies(caminho: Path) -> None:
    verts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    norms = [(0.0, 0.0, 1.0)] * 3
    uvs = [(0.1, 0.1), (0.9, 0.1), (0.1, 0.9)]
    tris = [(0, 1, 2)]
    dados = bytearray()
    views: list[dict[str, Any]] = []

    def add_view(blob: bytes, target: int) -> int:
        dados.extend(b"\x00" * ((-len(dados)) % 4))
        off = len(dados)
        dados.extend(blob)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob), "target": target})
        return len(views) - 1

    accs = [
        {"bufferView": add_view(b"".join(struct.pack("<3f", *p) for p in verts), 34962), "componentType": 5126, "count": 3, "type": "VEC3", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 0.0]},
        {"bufferView": add_view(b"".join(struct.pack("<3f", *n) for n in norms), 34962), "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": add_view(b"".join(struct.pack("<2f", *u) for u in uvs), 34962), "componentType": 5126, "count": 3, "type": "VEC2"},
        {"bufferView": add_view(b"".join(struct.pack("<3H", *t) for t in tris), 34963), "componentType": 5123, "count": 3, "type": "SCALAR"},
    ]
    gltf: dict[str, Any] = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "LyraBody", "mesh": 0}],
        "meshes": [{
            "name": "LyraMesh",
            "primitives": [
                {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0},
                {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 1},
            ],
        }],
        "materials": [
            {"name": "SkinMat", "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.6, 0.5, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.5}},
            {"name": "ArmorMat", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.75, 1.0], "metallicFactor": 0.9, "roughnessFactor": 0.25}},
        ],
        "accessors": accs,
        "bufferViews": views,
        "buffers": [{"byteLength": len(dados)}],
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((-len(jb)) % 4)
    bb = bytes(dados) + b"\x00" * ((-len(dados)) % 4)
    raw = struct.pack("<3I", 0x46546C67, 2, 28 + len(jb) + len(bb)) + struct.pack("<2I", len(jb), 0x4E4F534A) + jb + struct.pack("<2I", len(bb), 0x004E4942) + bb
    caminho.write_bytes(raw)


def test_godot_headless_post_import_sss_e_compatibilidade(tmp_path: Path) -> None:
    godot = _exigir_godot()
    asset_dir = tmp_path / "asset"
    fallback_dir = tmp_path / "fallback"
    asset_dir.mkdir()
    fallback_dir.mkdir()

    glb_path = asset_dir / "lyra.glb"
    _construir_glb_2_superficies(glb_path)
    bc_path = asset_dir / "lyra_baseColor.png"
    nm_path = asset_dir / "lyra_normal.png"
    orm_path = asset_dir / "lyra_orm.png"
    em_path = asset_dir / "lyra_emissive.png"
    sss_path = asset_dir / "lyra_sss.png"
    Image.new("RGBA", (16, 16), (200, 150, 120, 255)).save(bc_path, format="PNG")
    Image.new("RGB", (16, 16), (128, 128, 255)).save(nm_path, format="PNG")
    Image.new("RGB", (16, 16), (220, 130, 0)).save(orm_path, format="PNG")
    Image.new("RGB", (16, 16), (40, 180, 220)).save(em_path, format="PNG")
    Image.new("RGB", (16, 16), (180, 180, 180)).save(sss_path, format="PNG")

    fb_glb = fallback_dir / "hero.glb"
    fb_sss = fallback_dir / "sss.png"
    fb_glb.write_bytes(b"")
    Image.new("RGB", (16, 16), (150, 150, 150)).save(fb_sss, format="PNG")

    # Manifest written next to GLB with _sss.png and _emissive.png BEFORE _baseColor.png under papel="textura"
    manifesto = {
        "schema": "forge3d/manifest@7",
        "asset_id": "lyra",
        "tipo": "personagem_humanoide",
        "rota": "mesh",
        "perfil": "godot4-aa",
        "files": [
            {"caminho": "lyra.glb", "papel": "mesh"},
            {"caminho": "lyra_sss.png", "papel": "textura"},
            {"caminho": "lyra_emissive.png", "papel": "textura"},
            {"caminho": "lyra_baseColor.png", "papel": "textura"},
            {"caminho": "lyra_normal.png", "papel": "normal"},
            {"caminho": "lyra_orm.png", "papel": "orm"},
        ],
    }
    (asset_dir / "lyra.manifest.json").write_text(json.dumps(manifesto), encoding="utf-8")

    check_gd = tmp_path / "check_sss.gd"
    check_gd.write_text(
        f"""extends SceneTree
const PostImport := preload({str(_POST_IMPORT_GD)!r})
const Materials := preload({str(_POST_IMPORT_MATERIALS_GD)!r})

func _fail(msg: String, n: Node = null) -> void:
\tprinterr("SSS_GD_FAIL: " + msg)
\tif n != null:
\t\tn.free()
\tquit(1)

func _mk_tex(col: Color) -> Texture2D:
\tvar img := Image.create(8, 8, false, Image.FORMAT_RGBA8)
\timg.fill(col)
\treturn ImageTexture.create_from_image(img)

func _initialize() -> void:
\tvar orm_tex := _mk_tex(Color(0.9, 0.5, 0.0, 1.0))
\tvar nm_tex := _mk_tex(Color(0.5, 0.5, 1.0, 1.0))
\tvar bc_tex := _mk_tex(Color(0.8, 0.6, 0.5, 1.0))
\tvar em_tex := _mk_tex(Color(0.1, 0.7, 0.9, 1.0))
\tvar sss_tex := _mk_tex(Color(0.75, 0.75, 0.75, 1.0))

\t# 1. 5-arg legacy call preserves SSS disabled
\tvar m5 := PostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false)
\tif not (m5 is ORMMaterial3D): _fail("5-arg nao virou ORMMaterial3D"); return
\tif (m5 as BaseMaterial3D).subsurf_scatter_enabled: _fail("5-arg habilitou SSS indevidamente"); return

\t# 2. 6-arg call enables emission and preserves SSS disabled
\tvar m6 := PostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false, em_tex)
\tvar bm6 := m6 as BaseMaterial3D
\tif not bm6.emission_enabled or bm6.emission_texture != em_tex: _fail("6-arg emission falhou"); return
\tif bm6.subsurf_scatter_enabled: _fail("6-arg habilitou SSS indevidamente"); return

\t# 3. 7-arg call with sss_tex (both ORMMaterial3D and StandardMaterial3D)
\tfor caso in [
\t\tPostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false, null, sss_tex),
\t\tPostImport._processar_material(StandardMaterial3D.new(), null, nm_tex, bc_tex, false, null, sss_tex),
\t]:
\t\tvar bm := caso as BaseMaterial3D
\t\tif not bm.subsurf_scatter_enabled or not bm.subsurf_scatter_skin_mode: _fail("7-arg SSS/skin_mode false"); return
\t\tif bm.subsurf_scatter_texture != sss_tex: _fail("7-arg subsurf_scatter_texture errado"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_strength, 0.35): _fail("7-arg strength != 0.35"); return
\t\tif not bm.subsurf_scatter_transmittance_enabled: _fail("7-arg transmittance_enabled false"); return
\t\tif bm.subsurf_scatter_transmittance_texture != sss_tex: _fail("7-arg transmittance_texture errado"); return
\t\tif not bm.subsurf_scatter_transmittance_color.is_equal_approx(Color(0.85, 0.32, 0.18, 1.0)): _fail("7-arg transmittance_color errado"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_transmittance_depth, 0.15): _fail("7-arg transmittance_depth != 0.15"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_transmittance_boost, 0.25): _fail("7-arg transmittance_boost != 0.25"); return

\t# 4. _caminho_textura_irma ignores _sss.png/_emissive.png while _caminho_textura_sss resolves it
\tvar glb := {str(glb_path)!r}
\tvar man_tex := {{
\t\t"asset_id": "lyra",
\t\t"files": [
\t\t\t{{"caminho": "lyra_sss.png", "papel": "textura"}},
\t\t\t{{"caminho": "lyra_emissive.png", "papel": "textura"}},
\t\t\t{{"caminho": "lyra_baseColor.png", "papel": "textura"}},
\t\t],
\t}}
\tvar resolved_bc := Materials._caminho_textura_irma(glb, man_tex, "textura", "_baseColor.png")
\tif resolved_bc != {str(bc_path)!r}: _fail("irma retornou " + resolved_bc); return
\tvar resolved_sss := PostImport._caminho_textura_sss(glb, man_tex)
\tif resolved_sss != {str(sss_path)!r}: _fail("sss (papel=textura) retornou " + resolved_sss); return

\tvar man_only_sss := {{"asset_id": "lyra", "files": [{{"caminho": "lyra_sss.png", "papel": "textura"}}]}}
\tvar resolved_bc_fb := Materials._caminho_textura_irma(glb, man_only_sss, "textura", "_baseColor.png")
\tif resolved_bc_fb != {str(bc_path)!r}: _fail("irma fallback retornou " + resolved_bc_fb); return

\tvar man_papel_sss := {{"asset_id": "lyra", "files": [{{"caminho": "lyra_sss.png", "papel": "sss"}}]}}
\tif PostImport._caminho_textura_sss(glb, man_papel_sss) != {str(sss_path)!r}: _fail("sss (papel=sss) falhou"); return
\tif PostImport._caminho_textura_sss({str(fb_glb)!r}, {{}}) != {str(fb_sss)!r}: _fail("sss fallback sss.png falhou"); return

\t# 5. End-to-end GLB scene import wiring via PostImport.aplicar
\tvar doc := GLTFDocument.new()
\tvar st := GLTFState.new()
\tif doc.append_from_file(glb, st) != OK: _fail("append_from_file falhou"); return
\tvar cena := doc.generate_scene(st)
\tPostImport.aplicar(cena, glb)
\tvar mis := cena.find_children("*", "MeshInstance3D", true, false)
\tif mis.size() != 1: _fail("esperado 1 MeshInstance3D", cena); return
\tvar mesh := (mis[0] as MeshInstance3D).mesh
\tvar m_skin := mesh.surface_get_material(0) as BaseMaterial3D
\tvar m_armor := mesh.surface_get_material(1) as BaseMaterial3D
\tif m_skin == null or not m_skin.subsurf_scatter_enabled or m_skin.subsurf_scatter_texture == null:
\t\t_fail("superficie 0 sem SSS apos PostImport.aplicar", cena); return
\tif m_armor == null or m_armor.subsurf_scatter_enabled:
\t\t_fail("superficie metalica 1 recebeu SSS indevidamente", cena); return
\tcena.free()
\tprint("GODOT_SSS_WIRING_OK")
\tquit(0)
""",
        encoding="utf-8",
    )
    proc = _rodar_godot(godot, ["--script", str(check_gd)], tmp_path)
    assert proc.returncode == 0 and "GODOT_SSS_WIRING_OK" in proc.stdout, f"STDOUT={proc.stdout}\nSTDERR={proc.stderr}"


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
