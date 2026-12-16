"""Independent behavioral contract tests for torso decimation, front feathering, semantic ORM+SSS, and Godot/Roblox wiring."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import config, post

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
