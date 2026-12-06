"""Independent black-box contract tests for organic thigh preservation and winding-conflict decimation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import config, post, qc, qc_geom

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


_PREAMBLE = """
import json, math, sys, bpy, bmesh
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import postprocess, postprocess_repair
postprocess.limpar_cena()
cena = bpy.context.scene

def _cap_fan(bm, ring, center_co, flip=False):
    vc, n = bm.verts.new(center_co), len(ring)
    for k in range(n):
        bm.faces.new((vc, ring[k], ring[(k + 1) % n]) if flip else (vc, ring[(k + 1) % n], ring[k]))

def _grid_rings(bm, rings):
    nu = len(rings[0])
    for r in range(len(rings) - 1):
        a, b = rings[r], rings[r + 1]
        for i in range(nu):
            inext = (i + 1) % nu
            bm.faces.new((a[i], a[inext], b[inext], b[i]))

def _construir_humanoide(nome, leg_rings=96, torso_rings=32, head_rings=24, head_cuts=1, detail_cuts=1, nuca_detalhe=False):
    bm, n_leg, legs = bmesh.new(), 24, []
    for cx in (-0.11, 0.11):
        rings = [
            [bm.verts.new((cx + (0.064 + 0.014 * math.sin(math.pi * 0.65 * (ir / (leg_rings - 1)))) * math.cos(2.0 * math.pi * k / n_leg),
                           (0.064 + 0.014 * math.sin(math.pi * 0.65 * (ir / (leg_rings - 1)))) * math.sin(2.0 * math.pi * k / n_leg),
                           0.88 * (ir / (leg_rings - 1))))
             for k in range(n_leg)]
            for ir in range(leg_rings)
        ]
        _grid_rings(bm, rings)
        _cap_fan(bm, rings[0], (cx, 0.0, 0.0), flip=False)
        legs.append(rings[-1])

    lt, rt = legs
    bm.faces.new((lt[23], lt[0], rt[12], rt[13]))
    bm.faces.new((lt[0], lt[1], rt[11], rt[12]))
    pelvis = [lt[k] for k in range(1, 24)] + [rt[k] for k in range(13, 24)] + [rt[k] for k in range(0, 12)]
    nt, torso_list = len(pelvis), []
    torso_list.append(pelvis)
    for ir in range(1, torso_rings):
        t = ir / (torso_rings - 1)
        z, blend = 0.88 + 0.52 * t, min(1.0, t / 0.18)
        sh, neck = math.exp(-((t - 0.78) / 0.18) ** 2), max(0.0, (t - 0.84) / 0.16)
        rx, ry = (0.195 + 0.035 * sh) * (1.0 - neck) + 0.062 * neck, (0.118 + 0.015 * sh) * (1.0 - neck) + 0.062 * neck
        ring = []
        for i in range(nt):
            phi = 0.5 * math.pi + 2.0 * math.pi * (i + 0.5) / nt
            bump = 1.0 + (0.045 * math.cos(6.0 * phi) * math.sin(4.0 * math.pi * t) if 0.08 < t < 0.84 else 0.0)
            tx, ty = rx * bump * math.cos(phi), ry * bump * math.sin(phi)
            ring.append(bm.verts.new((pelvis[i].co.x * (1.0 - blend) + tx * blend, pelvis[i].co.y * (1.0 - blend) + ty * blend, z)))
        torso_list.append(ring)
    _grid_rings(bm, torso_list)

    bm.faces.ensure_lookup_table()
    r0, r1 = int(0.66 * (torso_rings - 1)), int(0.79 * (torso_rings - 1))
    for sgn, i0 in ((-1.0, 9), (1.0, 32)):
        bmesh.ops.delete(bm, geom=[torso_list[r][i % nt] for r in range(r0 + 1, r1) for i in range(i0 + 1, i0 + 4)], context="VERTS")
        sh_loop = (
            [torso_list[r0][i % nt] for i in range(i0, i0 + 4)]
            + [torso_list[r][(i0 + 4) % nt] for r in range(r0, r1)]
            + [torso_list[r1][i % nt] for i in range(i0 + 4, i0, -1)]
            + [torso_list[r][i0 % nt] for r in range(r1, r0, -1)]
        )
        arm_rings, n_arm = [sh_loop], len(sh_loop)
        for ia in range(1, 22):
            u = ia / 21.0
            cx, cz = sgn * (0.21 + 0.13 * math.sin(min(1.0, u / 0.35) * 0.5 * math.pi)), 1.26 - 0.35 * max(0.0, u - 0.12) / 0.88
            ra = 0.044 + (0.012 * math.sin(6.0 * math.pi * u) if u > 0.55 else 0.0)
            ar = []
            for k in range(n_arm):
                ang = 2.0 * math.pi * k / n_arm
                mod = 1.0 + (0.14 * math.cos(5.0 * ang) if u > 0.65 else 0.0)
                ar.append(bm.verts.new((cx + (0.0 if u < 0.25 else ra * mod * math.cos(ang)), ra * mod * math.sin(ang), cz + (ra * mod * math.cos(ang) if u < 0.25 else 0.0))))
            arm_rings.append(ar)
        _grid_rings(bm, arm_rings)
        _cap_fan(bm, arm_rings[-1], (sgn * 0.34, 0.0, 0.905), flip=True)

    head_list = [torso_list[-1]]
    for ih in range(1, head_rings):
        ang = -0.37 * math.pi + (0.85 * math.pi) * (ih / (head_rings - 1))
        zh, rh = max(1.402, min(1.736, 1.57 + 0.17 * math.sin(ang))), max(0.018, 0.17 * math.cos(ang))
        ring = []
        for i in range(nt):
            phi = 0.5 * math.pi + 2.0 * math.pi * (i + 0.5) / nt
            vx, vy, vz = rh * math.cos(phi), rh * math.sin(phi), zh
            if vy > 0.04 and 1.49 <= vz <= 1.66:
                vy += 0.032 * math.exp(-((vx / 0.04) ** 2 + ((vz - 1.57) / 0.04) ** 2)) + 0.014 * math.exp(-((abs(vx) - 0.05) ** 2 / 0.001 + (vz - 1.61) ** 2 / 0.0008))
            if nuca_detalhe and vy < -0.04 and 1.41 <= vz <= 1.56:
                vy -= 0.105 * math.exp(-((vx / 0.075) ** 2 + ((vz - 1.48) / 0.055) ** 2))
            ring.append(bm.verts.new((vx, vy, vz)))
        head_list.append(ring)
    _grid_rings(bm, head_list)
    _cap_fan(bm, head_list[-1], (0.0, 0.0, 1.74), flip=True)

    if detail_cuts > 0:
        bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if all(v.co.z >= 0.92 for v in e.verts)], cuts=detail_cuts, use_grid_fill=True)
    if head_cuts > 0:
        bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if all(v.co.z >= 1.415 for v in e.verts)], cuts=head_cuts, use_grid_fill=True)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); cena.collection.objects.link(obj)
    return obj

def _medir_coxa(obj, z_min, h):
    z0, z1 = z_min + 0.20 * h, z_min + 0.48 * h
    vs = [v.co for v in obj.data.vertices]
    coxa, bandas = [p for p in vs if z0 <= p.z <= z1], []
    for sb in range(3):
        bz0, bz1 = z0 + (z1 - z0) * (sb / 3.0), z0 + (z1 - z0) * ((sb + 1) / 3.0)
        bandas.append({
            lado: {"n": len(pts), "min_esp": min(max(p.x for p in pts) - min(p.x for p in pts), max(p.y for p in pts) - min(p.y for p in pts)) if len(pts) >= 3 else 0.0}
            for lado, cond in (("L", lambda p: p.x < 0.0), ("R", lambda p: p.x > 0.0))
            for pts in [[p for p in coxa if bz0 <= p.z <= bz1 and cond(p)]]
        })
    return {"total_verts": len(vs), "coxa_verts": len(coxa), "bandas": bandas}

def _extrair_malha_e_nm(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data)
    nm_e = sum(1 for e in bm.edges if not e.is_manifold)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    verts = [(float(v.co.x), float(v.co.y), float(v.co.z)) for v in bm.verts]
    tris = [[lp.vert.index for lp in f.loops] for f in bm.faces]
    bm.free()
    return nm_e, verts, tris
"""


def _rodar_blender(tmp_path: Path, nome: str, script: str) -> dict[str, Any]:
    blender = _exigir_blender()
    cfg_path, script_path, out_json = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_run.py", tmp_path / f"{nome}_out.json"
    cfg_path.write_text(json.dumps({"blender_dir": str(_BLENDER_DIR), "out_json": str(out_json), "work_dir": str(tmp_path)}), encoding="utf-8")
    script_path.write_text(_PREAMBLE + script, encoding="utf-8")
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


_SCRIPT_COXA = """
obj_prot = _construir_humanoide("hum_prot")
obj_unw = bpy.data.objects.new("hum_unw", obj_prot.data.copy()); cena.collection.objects.link(obj_unw)
zs = [v.co.z for v in obj_prot.data.vertices]
z_min, h_ini = min(zs), max(zs) - min(zs)
tris_ini, nm_ini = postprocess_repair.malha_triangulada(obj_prot), postprocess_repair._contar_nao_manifold(obj_prot)[0]
coxa_ini = _medir_coxa(obj_prot, z_min, h_ini)

tris_prot = postprocess_repair.decimar(obj_prot, alvo_tris=8000, proteger_cabeca_maos=True, eh_organico=True)
tris_unw = postprocess_repair.decimar(obj_unw, alvo_tris=8000, proteger_cabeca_maos=False, eh_organico=True)
nm_prot, verts_p, tris_p = _extrair_malha_e_nm(obj_prot)
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "tris_ini": tris_ini, "h_ini": h_ini, "nm_ini": nm_ini, "tris_prot": tris_prot, "tris_unw": tris_unw,
    "head_prot": sum(1 for v in obj_prot.data.vertices if v.co.z >= 1.40),
    "head_unprot": sum(1 for v in obj_unw.data.vertices if v.co.z >= 1.40),
    "coxa_ini": coxa_ini, "coxa_prot": _medir_coxa(obj_prot, z_min, h_ini), "nm_prot": nm_prot, "verts_p": verts_p, "tris_p": tris_p,
}))
"""

_SCRIPT_WINDING = """
obj = _construir_humanoide("hum_winding", leg_rings=72, torso_rings=28, head_rings=20, head_cuts=0, detail_cuts=1, nuca_detalhe=True)
zs = [v.co.z for v in obj.data.vertices]
z_min, h_ini = min(zs), max(zs) - min(zs)
bm = bmesh.new(); bm.from_mesh(obj.data)
e_alvo = next(e for e in bm.edges if 0.45 * h_ini <= e.verts[0].co.z <= 0.65 * h_ini and e.verts[0].co.y < -0.05 and (e.verts[0].co - e.verts[1].co).length > 0.005)
mid = 0.5 * (e_alvo.verts[0].co + e_alvo.verts[1].co)
bm.faces.new((e_alvo.verts[0], e_alvo.verts[1], bm.verts.new((mid.x * 0.85, mid.y * 0.75, mid.z))))
bm.to_mesh(obj.data); bm.free(); obj.data.update()

tris_ini = postprocess_repair.malha_triangulada(obj)
nm_weld_ini = postprocess_repair._contar_nao_manifold(obj, weld_dist=1.8e-5)[0]
conflito_ini = postprocess_repair._tem_conflito_winding_bm(obj)
y_min_nuca = min(v.co.y for v in obj.data.vertices if abs(v.co.z - (z_min + 0.85 * h_ini)) <= 0.05 * h_ini)

tris_pos = postprocess_repair.decimar(obj, alvo_tris=6000, proteger_cabeca_maos=True, eh_organico=True)
nm_pos, verts_pos, tris_lista = _extrair_malha_e_nm(obj)
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "tris_ini": tris_ini, "h_ini": h_ini, "y_min_nuca": y_min_nuca, "nm_weld_ini": nm_weld_ini, "conflito_ini": conflito_ini,
    "tris_pos": tris_pos, "conflito_pos": postprocess_repair._tem_conflito_winding_bm(obj),
    "nm_pos": nm_pos, "nm_weld_pos": postprocess_repair._contar_nao_manifold(obj, weld_dist=1.8e-5)[0],
    "verts_pos": verts_pos, "tris_lista": tris_lista,
}))
"""


@pytest.mark.blender
def test_decimate_organico_preserva_equilibrio_coxa_e_cabeca(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "coxa_equilibrio", _SCRIPT_COXA)
    assert d["tris_ini"] >= 30_000 and 1.70 <= d["h_ini"] <= 1.78 and d["nm_ini"] == 0
    assert d["tris_prot"] <= 8000 and d["tris_unw"] <= 8000 and d["head_prot"] > d["head_unprot"]

    ci, cp = d["coxa_ini"], d["coxa_prot"]
    assert cp["coxa_verts"] / cp["total_verts"] >= 0.05
    for b_ini, b_pos in zip(ci["bandas"], cp["bandas"]):
        for lado in ("L", "R"):
            assert b_pos[lado]["n"] >= 6 and b_pos[lado]["min_esp"] >= 0.50 * b_ini[lado]["min_esp"]

    topo = qc.topologia([tuple(p) for p in d["verts_p"]], [tuple(t) for t in d["tris_p"]])
    assert d["nm_prot"] == 0 and topo["nao_manifold"] == 0 and topo["invertidas"] == 0 and topo["volume_total"] > 0.0


@pytest.mark.blender
def test_decimate_resolve_conflito_winding_pre_decimacao(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "winding_conflito", _SCRIPT_WINDING)
    assert d["tris_ini"] >= 20_000 and d["y_min_nuca"] < -0.10
    assert 1 <= d["nm_weld_ini"] <= 19 and d["conflito_ini"] is True
    assert d["conflito_pos"] is False and d["tris_pos"] <= 6000 and d["nm_pos"] == 0 and d["nm_weld_pos"] == 0

    topo = qc.topologia([tuple(p) for p in d["verts_pos"]], [tuple(t) for t in d["tris_lista"]])
    assert topo["nao_manifold"] == 0 and topo["invertidas"] == 0 and topo["triangulos"] <= 6000 and topo["volume_total"] > 0.0


_SCRIPT_HOLLOW_HELMET = """
bm = bmesh.new()
n_seg, n_rings, r_ox, r_oy, h_out, thick = 48, 20, 0.115, 0.130, 0.250, 0.015
r_ix, r_iy, h_in = r_ox - thick, r_oy - thick, h_out - thick
rings_o, rings_i = [], []
for ir in range(n_rings):
    t = ir / float(n_rings)
    if t < 0.45:
        s, zo, zi = 1.0, (t / 0.45) * 0.11, (t / 0.45) * 0.11
    else:
        ang = ((t - 0.45) / 0.55) * (0.48 * math.pi)
        s, zo, zi = math.cos(ang), 0.11 + (h_out - 0.11) * math.sin(ang), 0.11 + (h_in - 0.11) * math.sin(ang)
    rings_o.append([bm.verts.new((r_ox * s * math.cos(2 * math.pi * k / n_seg), r_oy * s * math.sin(2 * math.pi * k / n_seg), zo)) for k in range(n_seg)])
    rings_i.append([bm.verts.new((r_ix * s * math.cos(2 * math.pi * k / n_seg), r_iy * s * math.sin(2 * math.pi * k / n_seg), zi)) for k in range(n_seg)])
_grid_rings(bm, rings_o)
for ir in range(n_rings - 1):
    for k in range(n_seg):
        kn = (k + 1) % n_seg
        bm.faces.new((rings_i[ir][kn], rings_i[ir][k], rings_i[ir + 1][k], rings_i[ir + 1][kn]))
_cap_fan(bm, rings_o[-1], (0.0, 0.0, h_out), flip=True)
_cap_fan(bm, rings_i[-1], (0.0, 0.0, h_in), flip=False)
for k in range(2, n_seg):
    kn = (k + 1) % n_seg
    bm.faces.new((rings_i[0][k], rings_i[0][kn], rings_o[0][kn], rings_o[0][k]))
bmesh.ops.triangulate(bm, faces=list(bm.faces))
bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
bm.faces.ensure_lookup_table()
flipped = 0
for f in bm.faces:
    c = f.calc_center_median()
    if c.y > 0.05 and 0.08 <= c.z <= 0.18:
        f.normal_flip(); flipped += 1
rings_o[0][1].co = rings_o[0][0].co.lerp(rings_o[0][1].co, 0.05)
me = bpy.data.meshes.new("Helmet"); bm.to_mesh(me); bm.free()
obj = bpy.data.objects.new("Helmet", me); cena.collection.objects.link(obj)
ini_glb, pos_glb = cfg["work_dir"] + "/helmet_ini.glb", cfg["work_dir"] + "/helmet_pos.glb"
postprocess.exportar(ini_glb, [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
tris_pos = postprocess_repair.decimar(obj, alvo_tris=1200, eh_organico=False)
postprocess.exportar(pos_glb, [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({"ini_glb": ini_glb, "pos_glb": pos_glb, "flipped": flipped, "tris_pos": tris_pos}))
"""

_SCRIPT_HOLLOW_GUARD = """
bm = bmesh.new()
def _ring(rx, ry, z):
    return [bm.verts.new((-rx, -ry, z)), bm.verts.new((rx, -ry, z)), bm.verts.new((rx, ry, z)), bm.verts.new((-rx, ry, z))]
rxo, ryo, h, thick = 0.16, 0.16, 0.32, 0.008
rxi, ryi = rxo - thick, ryo - thick
ro0, ro1, ri0, ri1 = _ring(rxo, ryo, 0.0), _ring(rxo, ryo, h), _ring(rxi, ryi, 0.0), _ring(rxi, ryi, h - thick)
for k in range(4):
    kn = (k + 1) % 4
    bm.faces.new((ro0[k], ro0[kn], ro1[kn], ro1[k]))
    bm.faces.new((ri0[kn], ri0[k], ri1[k], ri1[kn]))
    bm.faces.new((ri0[k], ri0[kn], ro0[kn], ro0[k]))
bm.faces.new(tuple(ro1)); bm.faces.new(tuple(reversed(ri1)))
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=4, use_grid_fill=True)
bmesh.ops.triangulate(bm, faces=list(bm.faces))
bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
me = bpy.data.meshes.new("HollowBox"); bm.to_mesh(me); bm.free()
hb = bpy.data.objects.new("HollowBox", me); cena.collection.objects.link(hb)
hb_naive = bpy.data.objects.new("HollowBoxNaive", hb.data.copy()); cena.collection.objects.link(hb_naive)
hb_dec = bpy.data.objects.new("HollowBoxDec", hb.data.copy()); cena.collection.objects.link(hb_dec)

ini_glb, naive_glb = cfg["work_dir"] + "/hb_ini.glb", cfg["work_dir"] + "/hb_naive.glb"
guard_glb, dec_glb = cfg["work_dir"] + "/hb_guard.glb", cfg["work_dir"] + "/hb_dec.glb"
postprocess.exportar(ini_glb, [hb], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")

bpy.ops.object.select_all(action="DESELECT"); hb_naive.select_set(True); bpy.context.view_layer.objects.active = hb_naive
mod = hb_naive.modifiers.new("NaiveVoxel", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.016
bpy.ops.object.modifier_apply(modifier=mod.name)
postprocess.exportar(naive_glb, [hb_naive], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")

postprocess_repair._remesh_voxel_preservando_partes(hb, eh_organico=False, max_encolhimento_h=0.10)
postprocess.exportar(guard_glb, [hb], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
tris_dec = postprocess_repair.decimar(hb_dec, alvo_tris=500, eh_organico=False)
postprocess.exportar(dec_glb, [hb_dec], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({"ini_glb": ini_glb, "naive_glb": naive_glb, "guard_glb": guard_glb, "dec_glb": dec_glb, "tris_dec": tris_dec}))
"""


def _glb_extents(glb_path: str) -> tuple[dict[str, Any], tuple[float, float, float]]:
    g, b = qc.ler_glb_bin(Path(glb_path))
    pts, _ = qc.malha(g, b)
    ext = (max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts), max(p[2] for p in pts) - min(p[2] for p in pts))
    return qc_geom.topologia(g, b), ext


@pytest.mark.blender
def test_decimate_hollow_helmet_winding_conflicts_preserves_bounds_and_hollow_shell(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "hollow_helmet", _SCRIPT_HOLLOW_HELMET)
    topo_ini, ext_ini = _glb_extents(d["ini_glb"])
    topo_pos, ext_pos = _glb_extents(d["pos_glb"])

    assert d["flipped"] > 0 and topo_ini["nao_manifold"] > 0 and topo_ini["invertidas"] > 0 and topo_ini["triangulos"] > 1200
    assert topo_pos["nao_manifold"] == 0 and topo_pos["invertidas"] == 0
    assert topo_pos["volume_total"] > 0.0 and topo_pos["aabb_fill"] > 0.005 and topo_pos["triangulos"] <= 1350
    for i in range(3):
        assert 0.90 * ext_ini[i] <= ext_pos[i] <= 1.12 * ext_ini[i], (i, ext_ini, ext_pos)


@pytest.mark.blender
def test_remesh_hollow_guard_rejects_fill_collapse_on_closed_manifold(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "hollow_guard", _SCRIPT_HOLLOW_GUARD)
    topo_ini, ext_ini = _glb_extents(d["ini_glb"])
    topo_naive, _ = _glb_extents(d["naive_glb"])
    topo_guard, ext_guard = _glb_extents(d["guard_glb"])
    topo_dec, ext_dec = _glb_extents(d["dec_glb"])

    assert topo_ini["nao_manifold"] == 0 and topo_ini["invertidas"] == 0 and topo_ini["volume_total"] > 0.0
    assert topo_naive["aabb_fill"] < 0.60 * topo_ini["aabb_fill"] and topo_naive["volume_total"] < 0.60 * topo_ini["volume_total"]
    assert topo_guard["nao_manifold"] == 0 and topo_guard["invertidas"] == 0
    assert topo_guard["volume_total"] >= 0.95 * topo_ini["volume_total"] and topo_guard["aabb_fill"] >= 0.95 * topo_ini["aabb_fill"]
    for i in range(3):
        assert 0.98 * ext_ini[i] <= ext_guard[i] <= 1.02 * ext_ini[i], (i, ext_ini, ext_guard)
    assert topo_dec["nao_manifold"] == 0 and topo_dec["invertidas"] == 0 and topo_dec["triangulos"] <= 550
    assert topo_dec["volume_total"] >= 0.90 * topo_ini["volume_total"] and topo_dec["aabb_fill"] >= 0.90 * topo_ini["aabb_fill"]
    for i in range(3):
        assert 0.95 * ext_ini[i] <= ext_dec[i] <= 1.05 * ext_ini[i], (i, ext_ini, ext_dec)
