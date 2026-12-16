"""Testes de skinning geodésico topológico em ``blender/autorig.py``."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from forge3d import post, profiles

RAIZ = Path(__file__).resolve().parents[1]


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        if ok:
            return post.binario()
    except Exception:
        pass
    pytest.skip("Blender 5.2 nao disponivel neste ambiente")


def _tem_mpfb2() -> bool:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    cfg_root = Path(xdg) if xdg else (Path.home() / ".config")
    base = cfg_root / "blender" / "5.2" / "extensions"
    return base.is_dir() and any(base.glob("**/mpfb/__init__.py"))


_SCRIPT_BLENDER = """
import json
import sys
import time
import bpy
import bmesh

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import autorig
import postprocess

bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()


def make_tube(x0, x1, y0, y1, z_vals):
    rings = []
    for z in z_vals:
        v00 = bm.verts.new((x0, y0, z))
        v10 = bm.verts.new((x1, y0, z))
        v11 = bm.verts.new((x1, y1, z))
        v01 = bm.verts.new((x0, y1, z))
        rings.append((v00, v10, v11, v01))
    for k in range(len(rings) - 1):
        a, b = rings[k], rings[k + 1]
        for i in range(4):
            ni = (i + 1) % 4
            bm.faces.new((a[i], a[ni], b[ni], b[i]))
    bm.faces.new((rings[0][3], rings[0][2], rings[0][1], rings[0][0]))
    bm.faces.new(rings[-1])
    return rings


# Torso+hips X in [-0.14, 0.14], arms hanging at |X| in [0.17, 0.25] (vao aereo 0.03 m)
torso = make_tube(-0.14, 0.14, -0.08, 0.08, [0.77, 0.90, 1.05, 1.24, 1.34])
leg_l = make_tube(0.03, 0.13, -0.06, 0.06, [0.0, 0.12, 0.42, 0.77])
leg_r = make_tube(-0.13, -0.03, -0.06, 0.06, [0.0, 0.12, 0.42, 0.77])
head = make_tube(-0.09, 0.09, -0.09, 0.09, [1.34, 1.48, 1.84])
arm_l = make_tube(0.17, 0.25, -0.04, 0.04, [0.68, 0.80, 1.05, 1.24, 1.34])
arm_r = make_tube(-0.25, -0.17, -0.04, 0.04, [0.68, 0.80, 1.05, 1.24, 1.34])

if cfg.get("com_capa"):
    cape = make_tube(-0.14, 0.14, -0.18, -0.13, [0.45, 0.85, 1.24, 1.34])
    bm.edges.new((torso[4][0], cape[3][3]))
    bm.edges.new((torso[4][1], cape[3][2]))

for a, b in zip(torso[-1], head[0]):
    bm.edges.new((a, b))
bm.edges.new((torso[0][1], leg_l[-1][1]))
bm.edges.new((torso[0][2], leg_l[-1][2]))
bm.edges.new((torso[0][0], leg_r[-1][0]))
bm.edges.new((torso[0][3], leg_r[-1][3]))

# Bracos conectados APENAS na regiao do ombro (z in [1.24, 1.34])
for k in (3, 4):
    bm.edges.new((torso[k][1], arm_l[k][0]))
    bm.edges.new((torso[k][2], arm_l[k][3]))
    bm.edges.new((torso[k][0], arm_r[k][1]))
    bm.edges.new((torso[k][3], arm_r[k][2]))

bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=int(cfg["cuts"]), use_grid_fill=True)

# Ilha desconexa pequena: belt pouch no quadril frontal direito
ret = bmesh.ops.create_cube(bm, size=1.0)
for v in ret["verts"]:
    v.co.x = v.co.x * 0.06 - 0.10
    v.co.y = v.co.y * 0.05 + 0.12
    v.co.z = v.co.z * 0.08 + 0.86
pouch_edges = [e for e in bm.edges if e.verts[0].co.y > 0.094 and e.verts[1].co.y > 0.094]
bmesh.ops.subdivide_edges(bm, edges=pouch_edges, cuts=2, use_grid_fill=True)

me = bpy.data.meshes.new("humanoide_arms_down")
bm.to_mesh(me)
bm.free()
obj = bpy.data.objects.new("humanoide_arms_down", me)
bpy.context.collection.objects.link(obj)

t0 = time.perf_counter()
rig_obj, grupos = autorig.auto_rigar_humanoide(obj, cfg["esqueleto"], postprocess.criar_armadura)
duracao_s = time.perf_counter() - t0

vgs = {vg.index: vg.name for vg in obj.vertex_groups}
sem_peso = 0
max_inf = 0
max_soma_err = 0.0
hip_max_arm = 0.0
arm_max_torso_leg = 0.0
arm_min_arm = 1.0
cape_max_leg_arm = 0.0
pouch_weights = []

for v in obj.data.vertices:
    ws = {vgs[g.group]: g.weight for g in v.groups if g.weight > 1e-6}
    if not ws:
        sem_peso += 1
        continue
    max_inf = max(max_inf, len(ws))
    max_soma_err = max(max_soma_err, abs(sum(ws.values()) - 1.0))

    if abs(v.co.x) <= 0.1401 and 0.77 <= v.co.z <= 1.00 and abs(v.co.y) <= 0.0801:
        aw = sum(w for n, w in ws.items() if "Arm" in n or "Hand" in n)
        hip_max_arm = max(hip_max_arm, aw)

    if abs(v.co.x) >= 0.1699 and 0.68 <= v.co.z <= 1.05 and abs(v.co.y) <= 0.0401:
        tw = sum(w for n, w in ws.items() if n in autorig._OSSOS_TRONCO or n in autorig._OSSOS_PERNA)
        aw = sum(w for n, w in ws.items() if n in autorig._OSSOS_BRACO)
        arm_max_torso_leg = max(arm_max_torso_leg, tw)
        arm_min_arm = min(arm_min_arm, aw)

    if cfg.get("com_capa") and v.co.y < -0.12 and v.co.z < 1.00:
        cw = sum(w for n, w in ws.items() if n in autorig._OSSOS_PERNA or n in autorig._OSSOS_BRACO)
        cape_max_leg_arm = max(cape_max_leg_arm, cw)

    if v.co.y > 0.094:
        pouch_weights.append(ws)

rel = {
    "n_verts": len(obj.data.vertices),
    "duracao_s": duracao_s,
    "ossos": [b.name for b in rig_obj.data.bones],
    "sem_peso": sem_peso,
    "max_inf": max_inf,
    "max_soma_err": max_soma_err,
    "hip_max_arm": hip_max_arm,
    "arm_max_torso_leg": arm_max_torso_leg,
    "arm_min_arm": arm_min_arm,
    "cape_max_leg_arm": cape_max_leg_arm,
    "pouch_count": len(pouch_weights),
    "pouch_bones": sorted({k for pw in pouch_weights for k in pw}),
    "pouch_arm_max": max(
        (sum(w for n, w in pw.items() if "Arm" in n or "Hand" in n) for pw in pouch_weights),
        default=0.0,
    ),
    "grupos_qtd": len(grupos),
}
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(rel))
"""


def _executar_blender_geodesico(
    tmp_path: Path,
    esqueleto: str,
    cuts: int = 4,
    com_capa: bool = False,
) -> dict:
    blender = _blender_bin()
    tag = f"{esqueleto.replace('@', '_')}_c{cuts}_{'capa' if com_capa else 'base'}"
    script = tmp_path / f"geo_{tag}.py"
    cfg_path = tmp_path / f"cfg_{tag}.json"
    out_json = tmp_path / f"out_{tag}.json"

    script.write_text(_SCRIPT_BLENDER, encoding="utf-8")
    cfg_path.write_text(
        json.dumps(
            {
                "blender_dir": str(RAIZ / "blender"),
                "esqueleto": esqueleto,
                "cuts": cuts,
                "com_capa": com_capa,
                "out_json": str(out_json),
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python", str(script), "--", str(cfg_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out_json.is_file()
    return json.loads(out_json.read_text(encoding="utf-8"))


@pytest.mark.blender
@pytest.mark.parametrize(
    ("perfil_nome", "esqueleto", "ossos_tronco_pelve"),
    [
        ("godot4", "godot-humanoid@1", {"Hips", "Spine", "Spine1", "Chest"}),
        ("roblox-r15", "r15@1", {"LowerTorso", "UpperTorso"}),
    ],
)
def test_autorig_geodesico_arms_down_sem_sangramento_e_pouch(
    tmp_path: Path,
    perfil_nome: str,
    esqueleto: str,
    ossos_tronco_pelve: set[str],
):
    rel = _executar_blender_geodesico(tmp_path, esqueleto, cuts=4, com_capa=False)
    perfil = profiles.carregar(perfil_nome)
    mapa_esperado = perfil["rig"]["mapas"][esqueleto]

    assert len(rel["ossos"]) == len(mapa_esperado)
    assert set(rel["ossos"]) == set(mapa_esperado)
    assert rel["sem_peso"] == 0
    assert 1 <= rel["max_inf"] <= 4
    assert rel["max_soma_err"] < 1e-4

    # Quadril ao lado do vao aereo de 0.03 m nao recebe pesos de braco/mao
    assert rel["hip_max_arm"] < 0.01
    # Antebraco/mao nao sangra para tronco/pernas e mantem dominio de braco
    assert rel["arm_max_torso_leg"] < 0.05
    assert rel["arm_min_arm"] > 0.90

    # Belt pouch desconexo liga-se de modo coerente a um unico osso de torso/pelve
    assert rel["pouch_count"] > 0
    assert len(rel["pouch_bones"]) == 1
    assert set(rel["pouch_bones"]) <= ossos_tronco_pelve
    assert rel["pouch_arm_max"] == 0.0


@pytest.mark.blender
def test_autorig_geodesico_capa_solta_e_desempenho_12k(tmp_path: Path):
    rel = _executar_blender_geodesico(tmp_path, "godot-humanoid@1", cuts=10, com_capa=False)
    assert rel["n_verts"] >= 10000
    assert rel["sem_peso"] == 0
    assert rel["max_inf"] <= 4
    assert rel["max_soma_err"] < 1e-4
    assert rel["hip_max_arm"] < 0.01
    assert rel["arm_max_torso_leg"] < 0.05
    assert rel["duracao_s"] < 1.2, f"auto_rigar_humanoide lento para {rel['n_verts']} verts: {rel['duracao_s']:.3f}s"

    rel_capa = _executar_blender_geodesico(tmp_path, "godot-humanoid@1", cuts=5, com_capa=True)
    assert rel_capa["sem_peso"] == 0
    assert rel_capa["cape_max_leg_arm"] < 0.01
    assert rel_capa["hip_max_arm"] < 0.01
    assert len(rel_capa["pouch_bones"]) == 1
