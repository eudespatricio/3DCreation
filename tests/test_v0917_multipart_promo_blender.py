"""Clean-room headless Blender 5.2.5 LTS tests for v0.9.17 orientation, elbow blend, UV region boost, chin/neck detection, and kitbash weld."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import forge3d.config as config
import forge3d.post as post

pytestmark = pytest.mark.blender

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
_ANTIGRAVITY_BLENDER = Path.home() / ".gemini/antigravity/bin/blender"


@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    if _ANTIGRAVITY_BLENDER.is_file():
        return str(_ANTIGRAVITY_BLENDER)
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


def _rodar_blender(tmp_path: Path, nome: str, script: str, payload: dict[str, Any]) -> dict[str, Any]:
    blender = _exigir_blender()
    cfg_path, script_path, out_json = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_run.py", tmp_path / f"{nome}_out.json"
    cfg_path.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json), **payload}), encoding="utf-8")
    preamble = (
        "import inspect, json, math, sys, bpy, bmesh\nfrom array import array\n"
        "from mathutils import Euler, Matrix, Vector\nfrom pathlib import Path\n"
        "cfg = json.loads(Path(sys.argv[-1]).read_text(encoding='utf-8'))\n"
        "sys.path.insert(0, cfg['blender_dir'])\nimport postprocess\n"
        "postprocess.limpar_cena()\ncena = bpy.context.scene\n"
    )
    script_path.write_text(preamble + script, encoding="utf-8")
    cmd = [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
    assert proc.returncode == 0, f"Blender {nome} falhou:\nSTDOUT={proc.stdout[-2500:]}\nSTDERR={proc.stderr[-2500:]}"
    return json.loads(out_json.read_text(encoding="utf-8"))


_SCRIPT_FRENTE_ORIGEM = r"""
import postprocess_canon as canon_mod

def _criar_humanoide_assimetrico(nome, rot_mat):
    bm = bmesh.new()
    boxes = [
        (-0.10, -0.02, 0.42, 0.12, 0.16, 0.76), (+0.10, -0.02, 0.42, 0.12, 0.16, 0.76),
        (-0.10, +0.08, 0.05, 0.12, 0.28, 0.10), (+0.10, +0.08, 0.05, 0.12, 0.28, 0.10),
        (0.00, -0.04, 1.12, 0.34, 0.24, 0.58), (-0.28, -0.02, 1.15, 0.16, 0.14, 0.50),
        (+0.28, -0.02, 1.15, 0.16, 0.14, 0.50), (0.00, +0.01, 1.60, 0.20, 0.16, 0.24),
        (0.00, +0.16, 1.60, 0.06, 0.16, 0.07),
    ]
    for cx, cy, cz, sx, sy, sz in boxes:
        res = bmesh.ops.create_cube(bm, size=1.0)
        for v in res["verts"]:
            v.co = Vector((cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz))
    bmesh.ops.transform(bm, matrix=rot_mat, verts=bm.verts)
    bm.normal_update()
    mesh = bpy.data.meshes.new(f"{nome}_m")
    bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new(nome, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj

rx_n90 = Euler((-math.pi / 2.0, 0.0, 0.0), "XYZ").to_matrix()
rz_180 = Euler((0.0, 0.0, math.pi), "XYZ").to_matrix()
casos = {"+Y": Matrix.Identity(4), "-Y": rz_180.to_4x4(), "-Z": rx_n90.to_4x4(), "+Z": (rx_n90 @ rz_180).to_4x4()}

saida = {}
for eixo, mat in casos.items():
    postprocess.limpar_cena()
    obj = _criar_humanoide_assimetrico(f"hum_{eixo}", mat)
    canon_mod.canonicalizar(obj, tipo="personagem_humanoide", frente_origem=eixo)
    bpy.context.view_layer.update()
    mw = obj.matrix_world
    pts = [mw @ v.co for v in obj.data.vertices]
    z_min, z_max = min(p.z for p in pts), max(p.z for p in pts)
    h = max(z_max - z_min, 1e-6)
    nose = [p for p in pts if (z_min + 0.85 * h) <= p.z <= (z_min + 0.96 * h)]
    toes = [p for p in pts if p.z <= (z_min + 0.10 * h)]
    bm_c = bmesh.new(); bm_c.from_mesh(obj.data)
    bmesh.ops.transform(bm_c, matrix=mw, verts=bm_c.verts)
    bmesh.ops.triangulate(bm_c, faces=bm_c.faces)
    vol6 = sum(f.verts[0].co.dot(f.verts[1].co.cross(f.verts[2].co)) for f in bm_c.faces)
    bm_c.free()
    saida[eixo] = {
        "det_mw": float(mw.to_3x3().determinant()), "signed_vol": float(vol6),
        "span_x": max(p.x for p in pts) - min(p.x for p in pts), "span_y": max(p.y for p in pts) - min(p.y for p in pts), "span_z": h,
        "nose_max_y": max(p.y for p in nose), "nose_min_y": min(p.y for p in nose), "toe_max_y": max(p.y for p in toes), "toe_min_y": min(p.y for p in toes),
    }
Path(cfg["out_json"]).write_text(json.dumps(saida), encoding="utf-8")
"""


@pytest.mark.blender
def test_canonicalizar_frente_origem_quatro_eixos(tmp_path: Path) -> None:
    dados = _rodar_blender(tmp_path, "frente_origem_4", _SCRIPT_FRENTE_ORIGEM, {})
    for eixo in ("-Y", "+Y", "-Z", "+Z"):
        d = dados[eixo]
        assert d["det_mw"] > 0.99 and d["signed_vol"] > 0.01
        assert d["span_z"] > 1.5 * d["span_x"] and d["span_z"] > 1.5 * d["span_y"]
        assert d["nose_max_y"] > abs(d["nose_min_y"]) + 0.05
        assert d["toe_max_y"] > abs(d["toe_min_y"]) + 0.02


_SCRIPT_AMBIGUO_E_NCC = r"""
import postprocess_canon as canon_mod

def _band_rgb_front(tz):
    return (0.94, 0.80, 0.68) if tz >= 0.84 else ((0.95, 0.92, 0.85) if tz >= 0.64 else ((0.06, 0.06, 0.07) if tz >= 0.50 else ((0.90, 0.86, 0.78) if tz >= 0.28 else (0.08, 0.08, 0.09))))

def _criar_humanoide_simetrico(nome, img_tex=None):
    blocos = [(-0.10, 0.0, 0.40, 0.12, 0.14, 0.80), (+0.10, 0.0, 0.40, 0.12, 0.14, 0.80), (0.00, 0.0, 1.12, 0.36, 0.18, 0.64), (-0.27, 0.0, 1.14, 0.16, 0.14, 0.54), (+0.27, 0.0, 1.14, 0.16, 0.14, 0.54), (0.00, 0.0, 1.60, 0.22, 0.20, 0.32)]
    bm = bmesh.new()
    for cx, cy, cz, sx, sy, sz in blocos:
        bp = bmesh.new(); bmesh.ops.create_cube(bp, size=1.0)
        bmesh.ops.subdivide_edges(bp, edges=list(bp.edges), cuts=2, use_grid_fill=True)
        vmap = {v: bm.verts.new((cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz)) for v in bp.verts}
        for f in bp.faces: bm.faces.new([vmap[v] for v in f.verts])
        bp.free()
    uv_lay = bm.loops.layers.uv.new("UVMap"); bm.normal_update()
    for f in bm.faces:
        u_base = 0.25 if f.calc_center_median().y >= 0.0 else 0.75
        for lp in f.loops:
            lp[uv_lay].uv = (u_base - 0.20 + 0.40 * max(0.0, min(1.0, (lp.vert.co.x + 0.36) / 0.72)), 0.02 + 0.96 * max(0.0, min(1.0, lp.vert.co.z / 1.76)))
    mesh = bpy.data.meshes.new(f"{nome}_m"); bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new(nome, mesh); cena.collection.objects.link(obj)
    if img_tex is not None:
        mat = bpy.data.materials.new(f"{nome}_mat"); mat.use_nodes = True; nt = mat.node_tree
        tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = img_tex
        nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
        obj.data.materials.append(mat)
    return obj

def _invocar_canon_frente(obj, concept_path):
    avisos_ext, kw_c, has_cpt = [], {"tipo": "personagem_humanoide", "frente_origem": None}, False
    for pname in inspect.signature(canon_mod.canonicalizar).parameters:
        if pname in ("concept_path", "caminho_concept", "origem_textura"): kw_c[pname] = concept_path; has_cpt = True
        elif pname == "avisos": kw_c["avisos"] = avisos_ext
    res_c = canon_mod.canonicalizar(obj, **kw_c)
    res_v = {}
    if not has_cpt and hasattr(canon_mod, "verificar_frente_import_humanoide"):
        fn_v = canon_mod.verificar_frente_import_humanoide
        kw_v = {p: (concept_path if p != "avisos" else avisos_ext) for p in inspect.signature(fn_v).parameters if p in ("concept_path", "caminho_concept", "origem_textura", "avisos")}
        res_v = fn_v(obj, **kw_v) or {}
    merged = {**(res_c if isinstance(res_c, dict) else {}), **(res_v if isinstance(res_v, dict) else {})}
    merged["_all_avisos"] = [str(a) for a in (list(avisos_ext) + list(merged.get("avisos") or []))]
    return merged

obj_sym = _criar_humanoide_simetrico("hum_sym_nocpt")
coords_before = [tuple(obj_sym.matrix_world @ v.co) for v in obj_sym.data.vertices]
res_amb = _invocar_canon_frente(obj_sym, None)
bpy.context.view_layer.update()
max_delta_amb = max(math.dist(a, tuple(obj_sym.matrix_world @ v.co)) for a, v in zip(coords_before, obj_sym.data.vertices))

px, buf = 128, [0.0] * (128 * 128 * 4)
for py in range(px):
    cf = _band_rgb_front(max(0.0, min(1.0, ((py / float(px - 1)) - 0.02) / 0.96)))
    cb = (1.0 - cf[0], 1.0 - cf[1], 1.0 - cf[2])
    for px_i in range(px):
        c = cf if (px_i / float(px - 1)) < 0.5 else cb
        buf[(py * px + px_i) * 4 : (py * px + px_i + 1) * 4] = [c[0], c[1], c[2], 1.0]
img_tex = bpy.data.images.new("sym_fb_tex", width=px, height=px, alpha=False); img_tex.colorspace_settings.name = "sRGB"
img_tex.pixels.foreach_set(array("f", buf)); img_tex.pack()
obj_aln = _criar_humanoide_simetrico("hum_sym_aln", img_tex)
idx_cf = max(range(len(obj_aln.data.vertices)), key=lambda i: obj_aln.data.vertices[i].co.y if abs(obj_aln.data.vertices[i].co.z - 1.15) < 0.15 else -99.0)
res_aln = _invocar_canon_frente(obj_aln, cfg["concept_png"]); bpy.context.view_layer.update()
y_chest_aln = float((obj_aln.matrix_world @ obj_aln.data.vertices[idx_cf].co).y)
obj_bwd = _criar_humanoide_simetrico("hum_sym_bwd", img_tex)
bm_r = bmesh.new(); bm_r.from_mesh(obj_bwd.data); bmesh.ops.transform(bm_r, matrix=Euler((0.0, 0.0, math.pi), "XYZ").to_matrix().to_4x4(), verts=bm_r.verts)
bm_r.normal_update(); bm_r.to_mesh(obj_bwd.data); bm_r.free(); obj_bwd.data.update()
y_bwd_before = float((obj_bwd.matrix_world @ obj_bwd.data.vertices[idx_cf].co).y)
res_bwd = _invocar_canon_frente(obj_bwd, cfg["concept_png"]); bpy.context.view_layer.update()
y_bwd_after = float((obj_bwd.matrix_world @ obj_bwd.data.vertices[idx_cf].co).y)
Path(cfg["out_json"]).write_text(json.dumps({"limiar": float(getattr(canon_mod, "LIMIAR_SCORE_FRENTE", 0.0)), "res_amb": res_amb, "max_delta_amb": max_delta_amb, "res_aln": res_aln, "y_chest_aln": y_chest_aln, "res_bwd": res_bwd, "y_chest_bwd_before": y_bwd_before, "y_chest_bwd_after": y_bwd_after}), encoding="utf-8")
"""


def _gerar_concept_simetrico_frontal(path_png: Path) -> None:
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    x0, x1, y0, y1 = 28, 227, 12, 243
    for py in range(y0, y1 + 1):
        tz = 1.0 - (py - y0) / float(y1 - y0)
        tx_span = 0.16 if tz >= 0.84 else (0.48 if tz >= 0.48 else 0.24)
        rgb = (240, 204, 173) if tz >= 0.84 else ((242, 235, 217) if tz >= 0.64 else ((15, 15, 18) if tz >= 0.50 else ((230, 219, 199) if tz >= 0.28 else (20, 20, 23))))
        for px_i in range(x0, x1 + 1):
            if abs((px_i - 0.5 * (x0 + x1)) / (0.5 * (x1 - x0))) <= tx_span:
                im.putpixel((px_i, py), (*rgb, 255))
    im.save(path_png)


@pytest.mark.blender
def test_verificar_frente_import_humanoide_simetrico_ambiguo_e_concept_ncc(tmp_path: Path) -> None:
    concept_png = tmp_path / "concept_front_bands.png"
    _gerar_concept_simetrico_frontal(concept_png)
    dados = _rodar_blender(tmp_path, "ambiguo_ncc", _SCRIPT_AMBIGUO_E_NCC, {"concept_png": str(concept_png)})
    assert dados["limiar"] > 0.0
    assert dados["res_amb"].get("orientacao_ambigua_frente") is True
    assert any("orientacao_ambigua_frente" in a for a in dados["res_amb"].get("_all_avisos", []))
    assert dados["max_delta_amb"] < 1e-5
    assert dados["y_chest_aln"] > 0.05
    if "ncc_0" in dados["res_aln"] and "ncc_180" in dados["res_aln"]:
        assert float(dados["res_aln"]["ncc_0"]) >= float(dados["res_aln"]["ncc_180"])
    assert dados["y_chest_bwd_before"] < -0.05 and dados["y_chest_bwd_after"] > 0.05
    if "ncc_0" in dados["res_bwd"] and "ncc_180" in dados["res_bwd"]:
        assert float(dados["res_bwd"]["ncc_180"]) > float(dados["res_bwd"]["ncc_0"]) + 0.05


_SCRIPT_ELBOW_SEAM = r"""
import autorig_pesos_coerencia as coh

bm = bmesh.new()
rings = [[bm.verts.new((-0.90 + 0.10 * i, 0.06 * math.cos(2 * math.pi * k / 8), 1.35 + 0.06 * math.sin(2 * math.pi * k / 8))) for k in range(8)] for i in range(19)]
for r0, r1 in zip(rings, rings[1:]):
    for k in range(8):
        bm.faces.new((r0[k], r1[k], r1[(k + 1) % 8], r0[(k + 1) % 8]))
mesh = bpy.data.meshes.new("arm_bar_m"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("arm_bar", mesh); cena.collection.objects.link(obj)

grupos = ("Torso", "UpperTorso", "UpperArm.L", "LowerArm.L", "Hand.L", "UpperArm.R", "LowerArm.R", "Hand.R")
for g in grupos:
    obj.vertex_groups.new(name=g)

pesos_dict = {}
for v in obj.data.vertices:
    x = v.co.x
    gn = "UpperTorso" if abs(x) <= 0.15 else (("UpperArm.L" if x <= 0.45 else ("LowerArm.L" if x <= 0.72 else "Hand.L")) if x > 0 else ("UpperArm.R" if x >= -0.45 else ("LowerArm.R" if x >= -0.72 else "Hand.R")))
    obj.vertex_groups[gn].add([v.index], 1.0, "REPLACE")
    pesos_dict[v.index] = [(gn, 1.0)]

adj_w = [[] for _ in obj.data.vertices]
for e in obj.data.edges:
    u, w = e.vertices[0], e.vertices[1]
    d_len = float((obj.data.vertices[u].co - obj.data.vertices[w].co).length)
    adj_w[u].append((w, d_len)); adj_w[w].append((u, d_len))

parents = {"UpperTorso": "Torso", "UpperArm.L": "UpperTorso", "LowerArm.L": "UpperArm.L", "Hand.L": "LowerArm.L", "UpperArm.R": "UpperTorso", "LowerArm.R": "UpperArm.R", "Hand.R": "LowerArm.R"}
g_adj = {g: set() for g in grupos}
for ch, pa in parents.items():
    g_adj[ch].add(pa); g_adj[pa].add(ch)
dist_hier = {}
for g0 in grupos:
    dist_hier[g0] = {g0: 0}; q = [g0]
    while q:
        cur = q.pop(0)
        for nb in g_adj[cur]:
            if nb not in dist_hier[g0]:
                dist_hier[g0][nb] = dist_hier[g0][cur] + 1; q.append(nb)

coords_xyz = [(float(v.co.x), float(v.co.y), float(v.co.z)) for v in obj.data.vertices]
coh._suavizar_costura_cotovelo(set(range(len(obj.data.vertices))), adj_w, pesos_dict, dist_hier, max_k=3, coords_xyz=coords_xyz)
pesos_out = [dict(pesos_dict[v.index]) for v in obj.data.vertices]
sample_elbow = [pesos_out[v.index] for v in obj.data.vertices if abs(v.co.x - 0.40) < 0.02 or abs(v.co.x - 0.50) < 0.02][:4]
blended, leak_lr, leak_ht, leak_hand, leak_torso = 0, 0.0, 0.0, 0.0, 0.0
for v, pw in zip(obj.data.vertices, pesos_out):
    x = v.co.x
    if abs(x - 0.40) < 0.02 or abs(x - 0.50) < 0.02:
        blended += int(pw.get("UpperArm.L", 0.0) > 0.03 and pw.get("LowerArm.L", 0.0) > 0.03)
        leak_ht = max(leak_ht, pw.get("Hand.L", 0.0), pw.get("Torso", 0.0), pw.get("UpperTorso", 0.0))
    if x > 0.18: leak_lr = max(leak_lr, pw.get("UpperArm.R", 0.0), pw.get("LowerArm.R", 0.0), pw.get("Hand.R", 0.0))
    if x < -0.18: leak_lr = max(leak_lr, pw.get("UpperArm.L", 0.0), pw.get("LowerArm.L", 0.0), pw.get("Hand.L", 0.0))
    if x > 0.85: leak_hand = max(leak_hand, pw.get("UpperArm.L", 0.0))
    if abs(x) < 0.05: leak_torso = max(leak_torso, pw.get("LowerArm.L", 0.0), pw.get("LowerArm.R", 0.0))
Path(cfg["out_json"]).write_text(json.dumps({"elbow_blended": blended, "sample": sample_elbow, "leak_lr": leak_lr, "leak_ht": leak_ht, "leak_hand": leak_hand, "leak_torso": leak_torso}), encoding="utf-8")
"""


@pytest.mark.blender
def test_autorig_suavizar_costura_cotovelo_sem_vazamento(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "elbow_seam", _SCRIPT_ELBOW_SEAM, {})
    assert d["elbow_blended"] >= 8, f"elbow not blended: {d}"
    assert d["leak_lr"] == 0.0 and d["leak_ht"] == 0.0 and d["leak_hand"] == 0.0 and d["leak_torso"] == 0.0


_SCRIPT_UV_BOOST_REGIOES = r"""
import postprocess_uv_regioes as uv_reg

tem_uv_sobreposta = getattr(uv_reg, "tem_uv_sobreposta", None) or getattr(postprocess, "tem_uv_sobreposta", None)
if tem_uv_sobreposta is None:
    import postprocess_uv_boost as _uvb
    tem_uv_sobreposta = _uvb.tem_uv_sobreposta

def _criar_humanoide_uv(nome):
    bm, vgs = bmesh.new(), []
    def _append(bp, gn):
        vmap = {v: bm.verts.new(v.co) for v in bp.verts}
        vgs.extend([gn] * len(bp.verts))
        for f in bp.faces: bm.faces.new([vmap[v] for v in f.verts])
        bp.free()
    bh = bmesh.new(); bmesh.ops.create_uvsphere(bh, u_segments=20, v_segments=12, radius=0.13)
    for v in bh.verts: v.co.z += 1.62
    _append(bh, "Head")
    for cx, cy, cz, sx, sy, sz, gn in [
        (0.0, 0.0, 1.24, 0.34, 0.20, 0.44, "UpperTorso"), (0.0, 0.0, 0.92, 0.30, 0.18, 0.20, "LowerTorso"),
        (+0.26, 0.0, 1.30, 0.16, 0.12, 0.28, "UpperArm.L"), (+0.44, 0.0, 1.30, 0.18, 0.10, 0.26, "LowerArm.L"),
        (-0.26, 0.0, 1.30, 0.16, 0.12, 0.28, "UpperArm.R"), (-0.44, 0.0, 1.30, 0.18, 0.10, 0.26, "LowerArm.R"),
        (+0.10, 0.0, 0.60, 0.14, 0.14, 0.42, "UpperLeg.L"), (+0.10, 0.0, 0.20, 0.12, 0.12, 0.38, "LowerLeg.L"),
        (-0.10, 0.0, 0.60, 0.14, 0.14, 0.42, "UpperLeg.R"), (-0.10, 0.0, 0.20, 0.12, 0.12, 0.38, "LowerLeg.R"),
    ]:
        bp = bmesh.new(); bmesh.ops.create_cube(bp, size=1.0); bmesh.ops.subdivide_edges(bp, edges=list(bp.edges), cuts=2, use_grid_fill=True)
        for v in bp.verts: v.co = Vector((cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz))
        _append(bp, gn)
    bm.normal_update(); mesh = bpy.data.meshes.new(f"{nome}_m"); bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new(nome, mesh); cena.collection.objects.link(obj)
    for gn in ("Head", "UpperTorso", "LowerTorso", "UpperArm.L", "LowerArm.L", "UpperArm.R", "LowerArm.R", "UpperLeg.L", "LowerLeg.L", "UpperLeg.R", "LowerLeg.R"):
        obj.vertex_groups.new(name=gn)
    for idx, gn in enumerate(vgs): obj.vertex_groups[gn].add([idx], 1.0, "REPLACE")
    bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True); bpy.context.view_layer.objects.active = obj; obj.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.008); bpy.ops.object.mode_set(mode="OBJECT")
    bm_u = bmesh.new(); bm_u.from_mesh(obj.data); lay = bm_u.loops.layers.uv.active
    # Place Head front (fc.y >= 0) and Head rear (fc.y < 0) in clean separate initial UV islands, body below v=0.74
    for f in bm_u.faces:
        fc = f.calc_center_median()
        if fc.z > 1.47:
            u_off = 0.12 if fc.y >= 0.0 else 0.36
            for lp in f.loops:
                lp[lay].uv = (u_off + 0.65 * (lp.vert.co.x + 0.13), 0.78 + 0.65 * (lp.vert.co.z - 1.49))
        else:
            for lp in f.loops:
                lp[lay].uv = (0.04 + 0.80 * lp[lay].uv.x, 0.03 + 0.68 * lp[lay].uv.y)
    bm_u.to_mesh(obj.data); bm_u.free(); obj.data.update()
    return obj

def _medir_uv(obj):
    idx_name = {vg.index: vg.name for vg in obj.vertex_groups}
    v_dom = {v.index: max(v.groups, key=lambda g: g.weight, default=None) for v in obj.data.vertices}
    v_dom = {k: (idx_name[g.group] if g else "") for k, g in v_dom.items()}
    bm = bmesh.new(); bm.from_mesh(obj.data); bmesh.ops.triangulate(bm, faces=bm.faces); bm.normal_update()
    lay = bm.loops.layers.uv.active
    tot = face = hair = limbs = 0.0
    limb_set = {"UpperArm.L", "LowerArm.L", "UpperArm.R", "LowerArm.R", "UpperLeg.L", "LowerLeg.L", "UpperLeg.R", "LowerLeg.R"}
    for f in bm.faces:
        (u0, v0), (u1, v1), (u2, v2) = (f.loops[0][lay].uv, f.loops[1][lay].uv, f.loops[2][lay].uv)
        a = 0.5 * abs((u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0)); tot += a
        gs = [v_dom.get(v.index, "") for v in f.verts]
        if gs.count("Head") >= 2:
            if f.normal.y > 0.25 and f.calc_center_median().y > 0.01: face += a
            elif f.normal.y < -0.25 and f.calc_center_median().y < -0.01: hair += a
        elif sum(1 for g in gs if g in limb_set) >= 2: limbs += a
    bm.free()
    return {"total": tot, "face": face, "hair": hair, "limbs": limbs}

base, ab = _criar_humanoide_uv("hum_uv_base"), None
ab = _medir_uv(base)
def _clonar(t):
    cp = base.copy(); cp.data = base.data.copy(); cp.name = f"hum_uv_{t}"; cena.collection.objects.link(cp); return cp
obj_u, obj_a = _clonar("ultra"), _clonar("agg")
res_u = uv_reg.aplicar_uv_boost_regioes(obj_u, tipo_item="personagem_humanoide", qualidade="ultra")
res_a = uv_reg.aplicar_uv_boost_regioes(obj_a, tipo_item="personagem_humanoide", qualidade="ultra", fator_face=6.0, fator_torso=3.0)
Path(cfg["out_json"]).write_text(json.dumps({"counts_before": [len(base.data.vertices), len(base.data.polygons), [vg.name for vg in base.vertex_groups]], "counts_after": [len(obj_u.data.vertices), len(obj_u.data.polygons), [vg.name for vg in obj_u.vertex_groups]], "ab": ab, "au": _medir_uv(obj_u), "aa": _medir_uv(obj_a), "res_u": res_u, "ov_u": bool(tem_uv_sobreposta(obj_u)), "res_a": res_a, "ov_a": bool(tem_uv_sobreposta(obj_a)), "res_std": uv_reg.aplicar_uv_boost_regioes(_clonar("std"), tipo_item="personagem_humanoide", qualidade="standard"), "res_prop": uv_reg.aplicar_uv_boost_regioes(_clonar("prop"), tipo_item="prop_estatico", qualidade="ultra")}), encoding="utf-8")
"""


@pytest.mark.blender
def test_postprocess_uv_regioes_boost_invariantes_recuo_e_skip(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "uv_boost_regioes", _SCRIPT_UV_BOOST_REGIOES, {})
    assert d["counts_before"][1] >= 400 and d["counts_after"] == d["counts_before"]
    ab, au, aa = d["ab"], d["au"], d["aa"]
    assert d["res_u"]["aplicado"] is True and d["ov_u"] is False
    assert au["face"] > ab["face"], f"ab={ab} au={au} res={d['res_u']}"
    assert (au["hair"] / max(ab["hair"], 1e-9)) < 2.0, f"ab={ab} au={au} res={d['res_u']}"
    assert (au["limbs"] / max(ab["limbs"], 1e-9)) >= 0.95 and au["total"] >= 0.55
    assert int(d["res_a"].get("passos_recuo", 0)) > 0 and d["ov_a"] is False
    assert (aa["limbs"] / max(ab["limbs"], 1e-9)) >= 0.95 and float(d["res_a"].get("densidade_razao_est", 0.0)) < 850.0
    assert d["res_std"]["aplicado"] is False and d["res_prop"]["aplicado"] is False


_SCRIPT_CHIN_NECK_Z = r"""
import bake_pbr_rosto_proj as rosto_proj

bm = bmesh.new()
rings = []
for iz in range(37):
    z = 1.80 * iz / 36.0
    rad = 0.045 if 1.42 <= z <= 1.52 else (0.11 if z > 1.52 else 0.16)
    rings.append([bm.verts.new((rad * math.cos(2 * math.pi * k / 12), rad * math.sin(2 * math.pi * k / 12), z)) for k in range(12)])
for r0, r1 in zip(rings, rings[1:]):
    for k in range(12):
        bm.faces.new((r0[k], r1[k], r1[(k + 1) % 12], r0[(k + 1) % 12]))
mesh = bpy.data.meshes.new("chin_m"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("chin_obj", mesh); cena.collection.objects.link(obj)

def _call_chin(o):
    xs, ys, zs = [v.co.x for v in o.data.vertices], [v.co.y for v in o.data.vertices], [v.co.z for v in o.data.vertices]
    min_v = Vector((min(xs), min(ys), min(zs)))
    max_v = Vector((max(xs), max(ys), max(zs)))
    ret = rosto_proj._detectar_chin_neck_z_3d(o, min_v, max_v)
    vals = [ret] if isinstance(ret, (int, float)) else (list(ret.values()) if isinstance(ret, dict) else list(ret))
    return [float(x) for x in vals if isinstance(x, (int, float))]

u1 = _call_chin(obj)
vg = obj.vertex_groups.new(name="Head")
vg.add([v.index for v in obj.data.vertices if v.co.z >= 1.24], 1.0, "REPLACE")
rg = _call_chin(obj)
obj.vertex_groups.remove(vg)
u2 = _call_chin(obj)
Path(cfg["out_json"]).write_text(json.dumps({"u1": u1, "rg": rg, "u2": u2}), encoding="utf-8")
"""


@pytest.mark.blender
def test_detectar_chin_neck_z_3d_usa_head_vertex_group_e_fallback(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "chin_neck_z", _SCRIPT_CHIN_NECK_Z, {})
    u1, rg, u2 = d["u1"], d["rg"], d["u2"]
    assert len(u1) >= 2 and len(rg) == len(u1)
    assert all(abs(a - b) < 1e-6 for a, b in zip(u1, u2))
    assert rg[0] < u1[0] - 0.04 and rg[1] < u1[1], f"unrigged={u1}, rigged={rg}"


_SCRIPT_KITBASH_WELD = r"""
import kitbash_weld_helper as kw_mod
import postprocess_repair as rep_mod

bm = bmesh.new()
nx, nz, windows = 9, 3, {(1, 1), (3, 1), (5, 1), (7, 1)}
fv = {(ix, iz): bm.verts.new((-0.90 + 0.20 * ix, +0.08, 0.20 + 0.25 * iz)) for ix in range(nx + 1) for iz in range(nz + 1)}
bv = {(ix, iz): bm.verts.new((-0.90 + 0.20 * ix, -0.08, 0.20 + 0.25 * iz)) for ix in range(nx + 1) for iz in range(nz + 1)}
active = {(ix, iz) for ix in range(nx) for iz in range(nz) if (ix, iz) not in windows}
for ix, iz in sorted(active):
    f00, f10, f11, f01 = fv[(ix, iz)], fv[(ix + 1, iz)], fv[(ix + 1, iz + 1)], fv[(ix, iz + 1)]
    b00, b10, b11, b01 = bv[(ix, iz)], bv[(ix + 1, iz)], bv[(ix + 1, iz + 1)], bv[(ix, iz + 1)]
    bm.faces.new((f00, f10, f11, f01)); bm.faces.new((b00, b01, b11, b10))
    for nb, fa, fb, ba, bb in (((ix, iz - 1), f00, f10, b00, b10), ((ix + 1, iz), f10, f11, b10, b11), ((ix, iz + 1), f11, f01, b11, b01), ((ix - 1, iz), f01, f00, b01, b00)):
        if nb not in active:
            bm.faces.new((fa, ba, bb, fb))
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

bm.faces.remove(next(f for f in bm.faces if f.calc_center_median().y > 0.075 and f.calc_center_median().z < 0.30))
seams = [e for e in bm.edges if not e.is_boundary and abs(e.verts[0].co.x) < 0.15 and e.verts[0].co.y < -0.075][:12]
for e in bmesh.ops.split_edges(bm, edges=seams).get("edges", []):
    for v in e.verts: v.co.x += 1.5e-5
t0, t1, t2, t3 = bm.verts.new((1.6, 1.6, 1.6)), bm.verts.new((1.606, 1.6, 1.6)), bm.verts.new((1.603, 1.605, 1.6)), bm.verts.new((1.603, 1.602, 1.605))
for tri in ((t0, t2, t1), (t0, t1, t3), (t1, t2, t3), (t2, t0, t3)):
    bm.faces.new(tri)

mesh = bpy.data.meshes.new("pierced_4arch_m"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("pierced_4arch", mesh); cena.collection.objects.link(obj)

def _topo(o):
    b = bmesh.new(); b.from_mesh(o.data)
    bnd = sum(1 for e in b.edges if e.is_boundary)
    nm = sum(1 for e in b.edges if not e.is_manifold)
    unv, comps = set(b.verts), 0
    while unv:
        comps += 1; st = [unv.pop()]
        while st:
            for e in st.pop().link_edges:
                for nb in e.verts:
                    if nb in unv: unv.remove(nb); st.append(nb)
    genus = comps - ((len(b.verts) - len(b.edges) + len(b.faces)) / 2.0)
    bmesh.ops.triangulate(b, faces=b.faces); n_tris = len(b.faces); b.free()
    return {"bnd": bnd, "nm": nm, "comps": comps, "genus": genus, "tris": n_tris}

t_before = _topo(obj)
rw = kw_mod.sellar_costuras_kitbash(obj, permitir_vazado=True)
t_weld = _topo(obj)
rep_mod.decimar(obj, 1500, permitir_bordas_abertas=False, permitir_vazado=True)
t_dec = _topo(obj)
Path(cfg["out_json"]).write_text(json.dumps({"before": t_before, "rw": rw, "weld": t_weld, "dec": t_dec}), encoding="utf-8")
"""


@pytest.mark.blender
def test_kitbash_weld_e_decimar_preservam_arcos_vazados_genus_4(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "kitbash_weld_g4", _SCRIPT_KITBASH_WELD, {})
    assert d["before"]["bnd"] > 4 and d["before"]["comps"] == 2 and d["before"]["tris"] > 2000
    rw, tw, td = d["rw"], d["weld"], d["dec"]
    assert rw["aplicado"] is True and rw["conflito_winding"] is False
    assert rw["estanque"] is True and rw["bnd_depois"] == 0 and rw["nm_depois"] == 0
    assert rw["ilhas_removidas"] >= 1 and rw["buracos_fechados"] >= 1 and rw["genus_est"] >= 4
    assert tw["bnd"] == 0 and tw["nm"] == 0 and tw["comps"] == 1 and tw["genus"] >= 4.0 - 1e-6
    assert td["tris"] <= 1500 and td["bnd"] == 0 and td["nm"] == 0 and td["genus"] >= 4.0 - 1e-6


_APOSE_BOXES: tuple[tuple[float, float, float, float, float, float, str], ...] = (
    (0.00, 0.0, 1.62, 0.24, 0.22, 0.26, "Head"),
    (0.00, 0.0, 1.25, 0.34, 0.20, 0.44, "UpperTorso"),
    (0.00, 0.0, 0.92, 0.30, 0.18, 0.22, "LowerTorso"),
    (+0.26, 0.0, 1.32, 0.18, 0.12, 0.20, "UpperArm.L"),
    (+0.43, 0.0, 1.24, 0.16, 0.10, 0.18, "LowerArm.L"),
    (+0.55, 0.0, 1.20, 0.08, 0.08, 0.10, "Hand.L"),
    (-0.26, 0.0, 1.32, 0.18, 0.12, 0.20, "UpperArm.R"),
    (-0.43, 0.0, 1.24, 0.16, 0.10, 0.18, "LowerArm.R"),
    (-0.55, 0.0, 1.20, 0.08, 0.08, 0.10, "Hand.R"),
    (+0.09, 0.0, 0.60, 0.14, 0.14, 0.42, "UpperLeg.L"),
    (+0.09, 0.0, 0.20, 0.12, 0.12, 0.38, "LowerLeg.L"),
    (-0.09, 0.0, 0.60, 0.14, 0.14, 0.42, "UpperLeg.R"),
    (-0.09, 0.0, 0.20, 0.12, 0.12, 0.38, "LowerLeg.R"),
)


def _cor_apose_2d(x: float, z: float, *, frente: bool, sharp: bool) -> tuple[float, float, float]:
    if z >= 1.49:
        if not frente:
            return (0.20, 0.13, 0.09)
        if 1.61 <= z <= 1.66 and 0.03 <= abs(x) <= 0.08:
            return (0.12, 0.14, 0.22)
        if 1.54 <= z <= 1.57 and abs(x) <= 0.05:
            return (0.66, 0.24, 0.26)
        return (0.86, 0.69, 0.57)
    if 0.81 <= z < 1.49 and abs(x) <= 0.175:
        if not frente:
            return (0.24, 0.21, 0.20) if int(z * 18.0) % 2 == 0 else (0.42, 0.36, 0.30)
        band = (math.sin(x * 55.0) * math.cos(z * 48.0)) > 0.0 if sharp else (int((z - 0.81) * 16.0) % 2 == 0)
        cross = abs(x) < 0.035 or abs(z - 1.25) < 0.035
        return (0.88, 0.72, 0.30) if (cross or band) else (0.28, 0.25, 0.24)
    return (0.62, 0.58, 0.54) if frente else (0.38, 0.35, 0.33)


def _salvar_vista_apose(path_png: Path, x_lim: tuple[float, float], z_lim: tuple[float, float], *, frente: bool, sharp: bool) -> None:
    size = 256
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pad = 16
    span = float(size - 1 - 2 * pad)
    for py in range(pad, size - pad):
        tz = 1.0 - (py - pad) / span
        z = z_lim[0] + tz * (z_lim[1] - z_lim[0])
        for px_i in range(pad, size - pad):
            tu = (px_i - pad) / span
            tx = (1.0 - tu) if frente else tu
            x = x_lim[0] + tx * (x_lim[1] - x_lim[0])
            if any(abs(x - cx) <= 0.5 * sx and abs(z - cz) <= 0.5 * sz for cx, _, cz, sx, _, sz, _ in _APOSE_BOXES):
                r, g, b = _cor_apose_2d(x, z, frente=frente, sharp=sharp)
                im.putpixel((px_i, py), (round(r * 255), round(g * 255), round(b * 255), 255))
    im.save(path_png)


_SCRIPT_PROJ_APOSE_INT = r"""
import importlib
import bake_pbr_config as cfg_mod
import bake_pbr_proj_regioes as proj_reg
np = importlib.import_module("numpy")
cfg_mod._configurar_dispositivo_cycles(cena, preferir_gpu=True)
cena.cycles.use_denoising = False
cena.cycles.samples = 1

partes = cfg["boxes"]
bm, vgs = bmesh.new(), []
for cx, cy, cz, sx, sy, sz, gn in partes:
    bp = bmesh.new(); bmesh.ops.create_cube(bp, size=1.0)
    bmesh.ops.subdivide_edges(bp, edges=list(bp.edges), cuts=1, use_grid_fill=True)
    for v in bp.verts: v.co = Vector((cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz))
    vmap = {v: bm.verts.new(v.co) for v in bp.verts}; vgs.extend([gn] * len(bp.verts))
    for f in bp.faces: bm.faces.new([vmap[v] for v in f.verts])
    bp.free()
bmesh.ops.triangulate(bm, faces=bm.faces); bm.normal_update()
uv_lay = bm.loops.layers.uv.new("UVMap")
side_faces = [f for f in bm.faces if abs(f.normal.y) <= 0.5]
for idx_s, f in enumerate(side_faces):
    u0 = 0.01 + 0.98 * (idx_s / max(len(side_faces), 1))
    u1 = u0 + (0.90 / max(len(side_faces), 1))
    f.loops[0][uv_lay].uv, f.loops[1][uv_lay].uv, f.loops[2][uv_lay].uv = (u0, 0.004), (u1, 0.004), (u0, 0.018)
for f in bm.faces:
    if f.normal.y > 0.5:
        for lp in f.loops:
            lp[uv_lay].uv = (0.03 + 0.44 * (1.0 - (lp.vert.co.x + 0.59) / 1.18), 0.03 + 0.94 * ((lp.vert.co.z - 0.01) / 1.74))
    elif f.normal.y < -0.5:
        for lp in f.loops:
            lp[uv_lay].uv = (0.53 + 0.44 * ((lp.vert.co.x + 0.59) / 1.18), 0.03 + 0.94 * ((lp.vert.co.z - 0.01) / 1.74))

mesh = bpy.data.meshes.new("apose_m"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("apose_hum", mesh); cena.collection.objects.link(obj)
for gn in sorted({p[6] for p in partes}): obj.vertex_groups.new(name=gn)
for idx, gn in enumerate(vgs): obj.vertex_groups[gn].add([idx], 1.0, "REPLACE")
for v in obj.data.vertices:
    if 0.33 <= abs(v.co.x) <= 0.37 and v.co.z > 1.10:
        s = "L" if v.co.x > 0 else "R"
        obj.vertex_groups[f"UpperArm.{s}"].add([v.index], 0.5, "REPLACE"); obj.vertex_groups[f"LowerArm.{s}"].add([v.index], 0.5, "REPLACE")

px = 256
bc_buf = [0.45, 0.42, 0.40, 1.0] * (px * px)
for py in range(px):
    v = py / float(px - 1)
    if v >= 0.03:
        z = 0.01 + ((v - 0.03) / 0.94) * 1.74
        for px_i in range(px):
            u = px_i / float(px - 1)
            frente = u < 0.50
            tx = (1.0 - (u - 0.03) / 0.44) if frente else ((u - 0.53) / 0.44)
            x = -0.59 + max(0.0, min(1.0, tx)) * 1.18
            if z >= 1.49: c = (0.20, 0.13, 0.09) if not frente else ((0.12, 0.14, 0.22) if (1.61 <= z <= 1.66 and 0.03 <= abs(x) <= 0.08) else ((0.66, 0.24, 0.26) if (1.54 <= z <= 1.57 and abs(x) <= 0.05) else (0.86, 0.69, 0.57)))
            elif 0.81 <= z < 1.49 and abs(x) <= 0.175: c = ((0.24, 0.21, 0.20) if int(z * 18.0) % 2 == 0 else (0.42, 0.36, 0.30)) if not frente else ((0.88, 0.72, 0.30) if (abs(x) < 0.035 or abs(z - 1.25) < 0.035 or int((z - 0.81) * 16.0) % 2 == 0) else (0.28, 0.25, 0.24))
            else: c = (0.62, 0.58, 0.54) if frente else (0.38, 0.35, 0.33)
            bc_buf[(py * px + px_i) * 4 : (py * px + px_i) * 4 + 3] = list(c)

img_bc = bpy.data.images.new("apose_bc", width=px, height=px, alpha=False); img_bc.colorspace_settings.name = "sRGB"
img_bc.pixels.foreach_set(array("f", bc_buf)); img_bc.filepath_raw = cfg["bc_png"]; img_bc.file_format = "PNG"; img_bc.save()
img_nm = bpy.data.images.new("apose_nm", width=px, height=px, alpha=False); img_nm.colorspace_settings.name = "Non-Color"
img_nm.pixels.foreach_set(array("f", [0.5, 0.5, 1.0, 1.0] * (px * px))); img_nm.filepath_raw = cfg["nm_png"]; img_nm.file_format = "PNG"; img_nm.save()

mat = bpy.data.materials.new("apose_mat"); mat.use_nodes = True; nt = mat.node_tree
tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = img_bc
nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"]); obj.data.materials.append(mat)

# Second occluding MESH object right across front & back of obj with hide_render=False (+ a third hidden mesh)
bm_occ = bmesh.new(); bmesh.ops.create_cube(bm_occ, size=2.2)
m_occ = bpy.data.meshes.new("occ_m"); bm_occ.to_mesh(m_occ); bm_occ.free()
occ_obj = bpy.data.objects.new("occluder_high", m_occ); occ_obj.location = (0.0, 0.0, 0.9); occ_obj.hide_render = False; cena.collection.objects.link(occ_obj)
hid_obj = bpy.data.objects.new("helper_hidden", m_occ.copy()); hid_obj.hide_render = True; cena.collection.objects.link(hid_obj)

img_bc, img_nm, info_proj, baked_masks = proj_reg.aplicar_projecao_regioes_apose(
    cena, obj, img_bc, cfg["bc_png"], img_nm, cfg["nm_png"], px, px, "apose_int",
    front_path=cfg["front_png"], back_path=cfg["back_png"],
    closeups={"rosto": cfg["rosto_png"], "torso_frente": cfg["torso_png"]},
)

bc_out = np.empty(px * px * 4, dtype=np.float32); img_bc.pixels.foreach_get(bc_out); bc_arr = bc_out.reshape((px, px, 4))
nm_out = np.empty(px * px * 4, dtype=np.float32); img_nm.pixels.foreach_get(nm_out); nm_arr = nm_out.reshape((px, px, 4))
# Interior front UpperTorso UV patch: x in [-0.12..+0.12] -> u in [0.20..0.30], z in [1.08..1.40] -> v in [0.60..0.78]
nm_center = nm_arr[int(0.60 * px):int(0.78 * px), int(0.20 * px):int(0.30 * px), :3]
bc_center = bc_arr[int(0.60 * px):int(0.78 * px), int(0.20 * px):int(0.30 * px), :3]

Path(cfg["out_json"]).write_text(json.dumps({
    "n_tris": len(obj.data.polygons),
    "aplicado": bool(info_proj.get("aplicado")),
    "occ_hide_after": bool(occ_obj.hide_render),
    "hid_hide_after": bool(hid_obj.hide_render),
    "bc_finite": bool(np.all(np.isfinite(bc_arr))),
    "nm_finite": bool(np.all(np.isfinite(nm_arr))),
    "bc_mean": float(np.mean(bc_center)),
    "nm_min_b": float(np.min(nm_arr[:, :, 2])),
    "nm_center_max_xy_dev": float(np.max(np.abs(nm_center[:, :, :2] - 0.5))),
    "nm_non_neutral_px": int(np.count_nonzero(np.linalg.norm(nm_arr[:, :, :2] - 0.5, axis=-1) > 0.004)),
    "mask_keys": sorted(list(baked_masks.keys())),
    "mask_finite": bool(all(np.all(np.isfinite(np.asarray(v))) for v in baked_masks.values())),
    "mask_nonzero": {k: int(np.count_nonzero(np.asarray(v) > 0.05)) for k, v in baked_masks.items()},
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_aplicar_projecao_regioes_apose_com_oclusor_e_closeups(tmp_path: Path) -> None:
    front_png, back_png = tmp_path / "apose_front.png", tmp_path / "apose_back.png"
    rosto_png, torso_png = tmp_path / "apose_rosto.png", tmp_path / "apose_torso.png"
    _salvar_vista_apose(front_png, (-0.59, +0.59), (0.01, 1.75), frente=True, sharp=True)
    _salvar_vista_apose(back_png, (-0.59, +0.59), (0.01, 1.75), frente=False, sharp=False)
    _salvar_vista_apose(rosto_png, (-0.22, +0.22), (1.40, 1.75), frente=True, sharp=True)
    _salvar_vista_apose(torso_png, (-0.30, +0.30), (0.74, 1.54), frente=True, sharp=True)

    d = _rodar_blender(
        tmp_path,
        "proj_apose_int",
        _SCRIPT_PROJ_APOSE_INT,
        {
            "boxes": [list(b) for b in _APOSE_BOXES],
            "front_png": str(front_png),
            "back_png": str(back_png),
            "rosto_png": str(rosto_png),
            "torso_png": str(torso_png),
            "bc_png": str(tmp_path / "apose_bc.png"),
            "nm_png": str(tmp_path / "apose_nm.png"),
            "out_dir": str(tmp_path),
        },
    )
    assert d["n_tris"] >= 400
    assert d["aplicado"] is True
    assert d["occ_hide_after"] is False and d["hid_hide_after"] is True
    assert d["bc_finite"] is True and d["nm_finite"] is True
    assert d["bc_mean"] > 0.15
    assert d["nm_min_b"] > 0.50
    assert d["nm_center_max_xy_dev"] > 0.005 and d["nm_non_neutral_px"] >= 10
    expected_masks = {"w_head", "w_torso", "w_arms", "w_legs", "w_hands", "w_joints", "valid"}
    assert expected_masks.issubset(set(d["mask_keys"]))
    assert d["mask_finite"] is True
    assert d["mask_nonzero"]["valid"] > 100 and d["mask_nonzero"]["w_torso"] > 20 and d["mask_nonzero"]["w_head"] > 10


_SCRIPT_KITBASH_WINDING_CONFLICT = r"""
import kitbash_weld_helper as kw_mod

def _criar_rp2_fechado(nome, split_uma_aresta=False):
    # 6-vertex, 10-triangle hemi-icosahedron (RP^2, Euler chi = 6 - 15 + 10 = +1):
    # Every one of the 15 edges has len(link_faces) == 2 (0 boundary, 0 T-junctions),
    # and odd chi=+1 makes orientable winding mathematically impossible after recalc_face_normals.
    bm = bmesh.new()
    z_offsets = (0.00, 0.05, -0.04, 0.06, -0.03)
    vs = [
        bm.verts.new((0.50 * math.cos(2.0 * math.pi * k / 5.0), 0.50 * math.sin(2.0 * math.pi * k / 5.0), z_offsets[k]))
        for k in range(5)
    ]
    vs.append(bm.verts.new((0.0, 0.0, 0.55)))
    tris = (
        (5, 0, 2), (5, 2, 4), (5, 4, 1), (5, 1, 3), (5, 0, 3),
        (0, 1, 2), (1, 2, 3), (2, 3, 4), (3, 4, 0), (4, 0, 1),
    )
    for a, b, c in tris:
        bm.faces.new((vs[a], vs[b], vs[c]))
    if split_uma_aresta:
        bmesh.ops.split_edges(bm, edges=list(vs[5].link_edges)[:4])
    mesh = bpy.data.meshes.new(f"{nome}_m"); bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new(nome, mesh); cena.collection.objects.link(obj)
    return obj

# Case A: already-closed RP^2 (0 boundary, 0 >2-face non-manifold), commit_se_conflito=False
obj_closed = _criar_rp2_fechado("rp2_closed", split_uma_aresta=False)
bm_chk = bmesh.new(); bm_chk.from_mesh(obj_closed.data)
all_deg2 = all(len(e.link_faces) == 2 for e in bm_chk.edges)
n_edges_closed = len(bm_chk.edges)
bm_chk.free()

snap_closed_before = (
    len(obj_closed.data.vertices),
    len(obj_closed.data.polygons),
    [list(p.vertices) for p in obj_closed.data.polygons],
)
res_closed = kw_mod.sellar_costuras_kitbash(obj_closed, permitir_vazado=False, commit_se_conflito=False)
snap_closed_after = (
    len(obj_closed.data.vertices),
    len(obj_closed.data.polygons),
    [list(p.vertices) for p in obj_closed.data.polygons],
)

# Case B: RP^2 with 1 UV-split seam edge (8 verts before weld -> would become 6 if committed), commit_se_conflito=False
obj_split = _criar_rp2_fechado("rp2_split", split_uma_aresta=True)
snap_split_before = (
    len(obj_split.data.vertices),
    len(obj_split.data.polygons),
    [list(p.vertices) for p in obj_split.data.polygons],
)
res_split = kw_mod.sellar_costuras_kitbash(obj_split, permitir_vazado=True, commit_se_conflito=False)
snap_split_after = (
    len(obj_split.data.vertices),
    len(obj_split.data.polygons),
    [list(p.vertices) for p in obj_split.data.polygons],
)

Path(cfg["out_json"]).write_text(json.dumps({
    "all_deg2": all_deg2,
    "n_edges_closed": n_edges_closed,
    "res_closed": res_closed,
    "closed_unchanged": snap_closed_before == snap_closed_after,
    "closed_counts": [snap_closed_before[0], snap_closed_after[0], snap_closed_before[1], snap_closed_after[1]],
    "res_split": res_split,
    "split_unchanged": snap_split_before == snap_split_after,
    "split_counts": [snap_split_before[0], snap_split_after[0], snap_split_before[1], snap_split_after[1]],
}), encoding="utf-8")
"""


@pytest.mark.blender
def test_sellar_costuras_kitbash_rollback_conflito_winding_nao_orientavel(tmp_path: Path) -> None:
    d = _rodar_blender(tmp_path, "kitbash_winding_conflict", _SCRIPT_KITBASH_WINDING_CONFLICT, {})
    assert d["all_deg2"] is True and d["n_edges_closed"] == 15

    assert d["split_counts"][0] > 6
    for key_res, key_unch, key_cnt, exp_v in (
        ("res_closed", "closed_unchanged", "closed_counts", 6),
        ("res_split", "split_unchanged", "split_counts", d["split_counts"][0]),
    ):
        r = d[key_res]
        assert r["aplicado"] is False, f"{key_res} nao deveria comitar: {r}"
        assert r["estanque"] is False, f"{key_res} nao pode ser estanque com conflito_winding: {r}"
        assert r["conflito_winding"] is True, f"{key_res} deveria detectar conflito_winding: {r}"
        assert r["bnd_depois"] == 0 and r["nm_depois"] == 0, f"{key_res} deveria ter bnd=0, nm=0: {r}"
        assert d[key_unch] is True, f"obj.data foi mutado em {key_res}: counts={d[key_cnt]}"
        assert d[key_cnt] == [exp_v, exp_v, 10, 10]
