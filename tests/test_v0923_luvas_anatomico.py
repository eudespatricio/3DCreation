"""Independent black-box behavioral tests for blender/smart_fit_luvas.py and smart_fit.py."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from forge3d import post, qc, qc_uv

pytestmark = pytest.mark.blender
RAIZ = Path(__file__).resolve().parents[1]


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


_BLENDER_HELPERS = """
import json, math, sys
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_ray_tri

sys.path.insert(0, {blender_dir!r})
import smart_fit, smart_fit_luvas

def mirror_lr(bm, created, faces):
    vmap = {{v: bm.verts.new((-v.co.x, v.co.y, v.co.z)) for v in created}}
    for f in faces:
        bm.faces.new([vmap[v] for v in reversed(f.verts)])

def _bridge(bm, fs, la, lb, rev=False):
    for i in range(len(la)):
        f = [la[i], la[(i + 1) % len(la)], lb[(i + 1) % len(la)], lb[i]]
        fs.append(bm.faces.new(f[::-1] if rev else f))

def _cap(bm, fs, vs, ring, pt, rev=False):
    c, n = bm.verts.new(pt), len(ring)
    vs.append(c)
    fs.extend(bm.faces.new([ring[i], ring[(i + 1) % n], c][::-1] if rev else [ring[i], ring[(i + 1) % n], c]) for i in range(n))

def build_hand_arm(bm, p0, ed, er, ey, *, d0=-0.50, r_s=1.0, l_s=1.0, hollow=False, emb=0.0):
    created, fs = [], []
    def loop_arc(d, w, h, n_half, curve, eflag=False):
        P, w2, h2, pts = p0 + ed * (d * l_s), w * r_s, h * r_s, []
        for sgn, seq in ((-1.0, range(n_half)), (1.0, range(n_half - 1, -1, -1))):
            for i in seq:
                u = -1.0 + 2.0 * i / (n_half - 1)
                yo = sgn * h2 * math.sqrt(max(0.08 if n_half == 20 else 0.10, 1.0 - curve * u * u))
                if sgn < 0 and eflag and -0.45 <= u <= 0.35:
                    yo -= emb * (1.0 - abs(u + 0.05) / 0.42)
                pts.append(P + er * (u * w2) + ey * yo)
        ring = [bm.verts.new(p) for p in pts]
        created.extend(ring)
        return ring
    def extrude(ring, fn):
        nxt = [bm.verts.new(fn(v)) for v in ring]
        created.extend(nxt)
        _bridge(bm, fs, ring, nxt)
        return nxt
    prof = [p for p in [(-0.50,0.042,0.038),(-0.35,0.038,0.034),(-0.25,0.034,0.030),(-0.14,0.030,0.024),(-0.08,0.028,0.021),(-0.05,0.027,0.019),(-0.02,0.026,0.017),(0.0,0.026,0.016),(0.032,0.035,0.014)] if p[0] >= d0 - 1e-6]
    rings = [loop_arc(d, w, h, 20, 0.72, emb > 0 and 0.02 <= d <= 0.08) for d, w, h in prof]
    for k in range(len(rings) - 1):
        _bridge(bm, fs, rings[k], rings[k + 1])
    sp_r = rings[-1]
    fs.append(bm.faces.new([sp_r[15], sp_r[16], sp_r[23], sp_r[24]]))
    tr, pr = [sp_r[16 + k] for k in range(8)], [sp_r[i] for i in range(16)] + [sp_r[i] for i in range(24, 40)]
    td, tb = (ed * 0.86 + er * 0.48).normalized(), sum((v.co for v in tr), Vector()) / 8.0
    for frc, rad in [(0.3, 1.0), (0.6, 0.9), (0.82, 0.72), (1.0, 0.42)]:
        tr = extrude(tr, lambda v, f=frc, r=rad: tb + td * (0.068 * l_s * f) + (v.co - tb) * r)
    fs.append(bm.faces.new(tr))
    for d, ws, hs in [(0.065, 0.046 * 0.95, 0.012), (0.095, 0.046, 0.012 * 0.92)]:
        nxt = loop_arc(d, ws, hs, 16, 0.65, emb > 0)
        _bridge(bm, fs, pr, nxt)
        pr = nxt
    fs.extend(bm.faces.new([pr[wi], pr[wi + 1], pr[31 - (wi + 1)], pr[31 - wi]]) for wi in (3, 7, 11))
    for st, spl, fl in [(0, -0.14, 0.066), (4, -0.04, 0.086), (8, 0.02, 0.096), (12, 0.10, 0.086)]:
        fr = [pr[st + k] for k in range(4)] + [pr[31 - (st + 3 - k)] for k in range(4)]
        fb, fd = sum((v.co for v in fr), Vector()) / 8.0, (ed + er * spl).normalized()
        for frc, rad in [(0.3, 0.95), (0.62, 0.88), (0.88, 0.72), (1.0, 0.42)]:
            fr = extrude(fr, lambda v, f=frc, r=rad, b=fb, d=fd, ln=fl: b + d * (ln * l_s * f) + (v.co - b) * r)
        fs.append(bm.faces.new(fr))
    if hollow:
        in_rings = [loop_arc(d0 + (0.01 - d0) * k / 5.0, 0.028 * 0.72, 0.020 * 0.72, 20, 0.72) for k in range(6)]
        _bridge(bm, fs, rings[0], in_rings[0], rev=True)
        for k in range(5):
            _bridge(bm, fs, in_rings[k], in_rings[k + 1], rev=True)
        fs.append(bm.faces.new(in_rings[-1][::-1]))
    else:
        fs.append(bm.faces.new(rings[0][::-1]))
    mirror_lr(bm, created, fs)

def build_tube_or_mitten(bm, p0, ed, er, ey, prof, *, hollow=False, open_ends=False, r_in=0.0, dc=0.01):
    nseg, fs, vs = 24, [], []
    def mk(pts, rev=False):
        rs = [[bm.verts.new(p0 + ed * d + er * (rw * math.cos(2 * math.pi * i / nseg)) + ey * (rh * math.sin(2 * math.pi * i / nseg))) for i in range(nseg)] for d, rw, rh in pts]
        vs.extend(v for rg in rs for v in rg)
        for k in range(len(rs) - 1):
            _bridge(bm, fs, rs[k], rs[k + 1], rev=rev)
        return rs
    rgs = mk(prof)
    if open_ends:
        ri = mk([(d, r_in, r_in) for d, _, _ in prof], True)
        _bridge(bm, fs, ri[0], rgs[0])
        _bridge(bm, fs, rgs[-1], ri[-1])
    else:
        _cap(bm, fs, vs, rgs[-1], p0 + ed * (prof[-1][0] + 0.005))
        if hollow:
            inr = mk([(prof[0][0] + (dc - prof[0][0]) * k / 6, r_in, r_in * 0.78) for k in range(7)], True)
            _bridge(bm, fs, inr[0], rgs[0])
            _cap(bm, fs, vs, inr[-1], p0 + ed * (dc + 0.004), rev=True)
        else:
            _cap(bm, fs, vs, rgs[0], p0 + ed * (prof[0][0] - 0.005), rev=True)
    mirror_lr(bm, vs, fs)

def make_body_and_rig(ang=10.0, *, torso=True, five_fingers=True):
    r = math.radians(ang)
    ed, ey = Vector((-math.cos(r), 0.0, -math.sin(r))).normalized(), Vector((0.0, 1.0, 0.0))
    er, psh = ey.cross(ed).normalized(), Vector((-0.18, 0.0, 1.42))
    pwr = psh + ed * 0.50
    arm = bpy.data.armatures.new("RigData")
    rig = bpy.data.objects.new("Rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.edit_bones
    def ab(name, head, tail, parent=None, sx=1.0):
        b = eb.new(name)
        b.head, b.tail, b.parent = Vector((head[0] * sx, head[1], head[2])), Vector((tail[0] * sx, tail[1], tail[2])), parent
        return b
    sp = ab("Spine", (0, 0, 1.05), (0, 0, 1.42), ab("Pelvis", (0, 0, 0.86), (0, 0, 1.05)))
    for side, sx in [("L", 1.0), ("R", -1.0)]:
        fa = ab(f"Forearm.{{side}}", psh + ed * 0.25, pwr, ab(f"UpperArm.{{side}}", psh, psh + ed * 0.25, sp, sx), sx)
        ha = ab(f"Hand.{{side}}", pwr, pwr + ed * 0.095, fa, sx)
        if five_fingers:
            td, t0 = (ed * 0.86 + er * 0.48).normalized(), pwr + ed * 0.032 + er * 0.032
            ab(f"Thumb2.{{side}}", t0 + td * 0.035, t0 + td * 0.068, ab(f"Thumb1.{{side}}", t0, t0 + td * 0.035, ha, sx), sx)
            for fn, ro, sp_f, fl in [("Pinky",-0.026,-0.14,0.066),("Ring",-0.008,-0.04,0.086),("Middle",0.008,0.02,0.096),("Index",0.026,0.10,0.086)]:
                f0, fd = pwr + ed * 0.095 + er * ro, (ed + er * sp_f).normalized()
                ab(f"{{fn}}2.{{side}}", f0 + fd * fl * 0.5, f0 + fd * fl, ab(f"{{fn}}1.{{side}}", f0, f0 + fd * fl * 0.5, ha, sx), sx)
    bpy.ops.object.mode_set(mode="OBJECT")
    bm = bmesh.new()
    if torso:
        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.10, matrix=Matrix.Translation((0, 0, 1.64)))
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=16, radius1=0.14, radius2=0.155, depth=0.62, matrix=Matrix.Translation((0, 0, 1.18)))
        for sx in (-1, 1):
            bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=12, radius1=0.06, radius2=0.08, depth=0.84, matrix=Matrix.Translation((sx * 0.08, 0, 0.44)))
    if five_fingers:
        build_hand_arm(bm, pwr, ed, er, ey, d0=-0.50)
    else:
        build_tube_or_mitten(bm, pwr, ed, er, ey, [(-0.26 + 0.43 * k / 16, 0.036 - 0.008 * (k / 16), 0.030 - 0.014 * (k / 16)) for k in range(17)])
    body, _ = make_peca("Body", bm)
    body.parent, body.modifiers.new("Armature", "ARMATURE").object = rig, rig
    for b in rig.data.bones:
        body.vertex_groups.new(name=b.name)
    bones_seg = [(b.name, b.head_local.copy(), b.tail_local.copy()) for b in rig.data.bones]
    for v in body.data.vertices:
        best = min(((bn, (v.co - (bh + (bt - bh) * max(0.0, min(1.0, (v.co - bh).dot(bt - bh) / max(1e-9, (bt - bh).length_squared))))).length) for bn, bh, bt in bones_seg if not (bn.endswith(".L") and v.co.x >= -0.01) and not (bn.endswith(".R") and v.co.x <= 0.01)), key=lambda t: t[1])[0]
        body.vertex_groups[best].add([v.index], 1.0, "REPLACE")
    return ey, abs(pwr.x), rig, max([o for o in bpy.data.objects if o.type == "MESH" and not o.name.startswith(("Icosphere", "COL"))], key=lambda o: len(o.data.vertices))

def make_peca(name, bm, *, uvs=False):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    if uvs:
        uv_lay, fs = bm.loops.layers.uv.verify(), list(bm.faces)
        cols = int(math.ceil(math.sqrt(len(fs))))
        cell, pad = 0.86 / cols, (0.86 / cols) * 0.12
        for idx_f, f in enumerate(fs):
            r, c = divmod(idx_f, cols)
            u0, v0, s = 0.07 + c * cell + pad, 0.07 + r * cell + pad, cell - 2 * pad
            for li, uv in enumerate(((u0, v0), (u0 + s, v0), (u0, v0 + s))):
                f.loops[li][uv_lay].uv = uv
    pre_faces, me = len(bm.faces), bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj, pre_faces

def make_5f_scene(*, uvs=False):
    _, wx, rig, corpo = make_body_and_rig(10.0, torso=True, five_fingers=True)
    bm, ged, gey = bmesh.new(), Vector((0, 0, 1)), Vector((0, 1, 0))
    build_hand_arm(bm, Vector((-0.25, 0, 0.10)), ged, gey.cross(ged), gey, d0=-0.05, r_s=1.15, l_s=0.94, hollow=True, emb=0.006)
    peca, pre_faces = make_peca("Gloves5", bm, uvs=uvs)
    return wx, rig, corpo, peca, pre_faces

def verify_geometry(peca, body, wrist_x):
    bm_p, bm_b = bmesh.new(), bmesh.new()
    bm_p.from_mesh(peca.data)
    bm_b.from_mesh(body.data)
    for bm_t, ob in ((bm_p, peca), (bm_b, body)):
        bmesh.ops.transform(bm_t, matrix=ob.matrix_world, verts=bm_t.verts)
        bmesh.ops.triangulate(bm_t, faces=bm_t.faces)
        bm_t.faces.ensure_lookup_table()
    bvh_p, bvh_b = BVHTree.FromBMesh(bm_p), BVHTree.FromBMesh(bm_b)
    def tri_hit(a0, a1, a2, b0, b1, b2):
        for p0, p1 in ((a0, a1), (a1, a2), (a2, a0)):
            d, ln = p1 - p0, (p1 - p0).length
            if ln > 1e-9 and (hit := intersect_ray_tri(b0, b1, b2, d / ln, p0, True)) is not None and (hit - p0).length <= ln - 1e-7:
                return True
        return False
    cols = sum(1 for ip, ib in bvh_p.overlap(bvh_b) if tri_hit(*(v.co for v in bm_p.faces[ip].verts), *(v.co for v in bm_b.faces[ib].verts)) or tri_hit(*(v.co for v in bm_b.faces[ib].verts), *(v.co for v in bm_p.faces[ip].verts)))
    pens, smin, dirs = 0, 1e9, [Vector(dv).normalized() for dv in ((1.0, 0.13, 0.07), (-0.11, 1.0, 0.17), (0.09, -0.15, 1.0))]
    for v in bm_p.verts:
        _, _, _, dist = bvh_b.find_nearest(v.co)
        votes = 0
        for dn in dirs:
            orig, hits = v.co + dn * 1e-6, 0
            while hits < 32 and (hit := bvh_b.ray_cast(orig, dn)[0]) is not None:
                hits, orig = hits + 1, hit + dn * 1e-6
            votes += hits % 2
        sd = -dist if votes >= 2 else dist
        pens, smin = pens + (1 if sd < -1e-5 else 0), min(smin, sd)
    nm, seen, islands = sum(1 for e in bm_p.edges if not e.is_manifold), set(), []
    for f in bm_p.faces:
        if f not in seen:
            stack, comp = [f], []
            seen.add(f)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                stack.extend(nf for v in cur.verts for nf in v.link_faces if nf not in seen and not seen.add(nf))
            bm_i, vm = bmesh.new(), {{}}
            for cf in comp:
                bm_i.faces.new([vm.setdefault(v, bm_i.verts.new(v.co)) for v in cf.verts])
            islands.append((sum(v.co.x for v in bm_i.verts) / max(1, len(bm_i.verts)), bm_i.calc_volume(signed=True)))
            bm_i.free()
    islands.sort(key=lambda t: t[0])
    palm_span = lambda sign: [min(ys), max(ys)] if (ys := [v.co.y for v in bm_p.verts if v.co.x * sign > 0 and wrist_x + 0.08 <= abs(v.co.x) <= wrist_x + 0.125]) else None
    res_g = {{"colisoes_tri": cols, "penetracoes_verts": pens, "signed_dist_min_m": smin, "nao_manifold": nm, "island_vols": [v for _, v in islands], "palm_y_l": palm_span(-1), "palm_y_r": palm_span(1)}}
    bm_p.free()
    bm_b.free()
    return res_g

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
args = sys.argv[sys.argv.index("--") + 1:]
"""


def _run_blender(driver: str, *, export_glb: bool = False) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    blender = _blender_bin()
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        out_json, glb_path, script = td_p / "out.json", td_p / "out.glb", td_p / "run.py"
        tail = "\nif len(args) > 1:\n    bpy.ops.object.select_all(action='DESELECT')\n    peca.select_set(True)\n    bpy.context.view_layer.objects.active = peca\n    bpy.ops.export_scene.gltf(filepath=args[1], use_selection=True, export_format='GLB')\nPath(args[0]).write_text(json.dumps(out))\n"
        script.write_text(_BLENDER_HELPERS.format(blender_dir=str(RAIZ / "blender")) + driver + tail, encoding="utf-8")
        cmd = [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(out_json)]
        if export_glb:
            cmd.append(str(glb_path))
        proc = subprocess.run(cmd, cwd=str(RAIZ), capture_output=True, text=True, timeout=240)
        assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        data, topo, uv_info = json.loads(out_json.read_text(encoding="utf-8")), None, None
        if export_glb:
            gltf, bin_data = qc.ler_glb_bin(glb_path)
            topo = qc.topologia(gltf, bin_data)
            gltf.update({"materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}], "textures": [{"source": 0}], "images": [{"uri": "tex.png"}]})
            for mesh in gltf.get("meshes", []):
                for prim in mesh.get("primitives", []):
                    prim["material"] = 0
            uv_info = qc_uv._uv_status(gltf, bin_data, forcar_area=True)
        return data, topo, uv_info


def _assert_clean_geom(res: dict[str, Any], geom: dict[str, Any], min_sd: float | None = None) -> None:
    assert res["aplicado"] is True
    assert res["colisoes_tri"] == 0 and geom["colisoes_tri"] == 0
    assert res["penetracoes_verts"] == 0 and geom["penetracoes_verts"] == 0
    assert len(geom["island_vols"]) == 2 and all(v > 0.0 for v in geom["island_vols"])
    if min_sd is not None:
        assert res["signed_dist_min_m"] >= min_sd and geom["signed_dist_min_m"] >= min_sd


def test_luvas_tubos_abertos_sem_casca_oca():
    data, _, _ = _run_blender("""
ey, wx, rig, corpo = make_body_and_rig(25.0, torso=True, five_fingers=False)
bm = bmesh.new()
build_tube_or_mitten(bm, Vector((-0.25, 0, 0.10)), Vector((0, 0, 1)), Vector((1, 0, 0)), ey, [(-0.08 + 0.16 * k / 12, 0.044, 0.044) for k in range(13)], open_ends=True, r_in=0.036)
peca, _ = make_peca("Tubes", bm)
out = {"res": smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.007), "geom": verify_geometry(peca, corpo, wx)}
""")
    _assert_clean_geom(data["res"], data["geom"], min_sd=0.005)
    assert data["res"]["casca_oca_reconstruida"] is False
    assert data["res"]["nao_manifold"] == 0 and data["geom"]["nao_manifold"] == 0


def test_luvas_casca_oca_5dedos_pca_e_uv():
    data, topo, uv_info = _run_blender("""
wx, rig, corpo, peca, pre_faces = make_5f_scene(uvs=True)
res = smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.0035)
out = {"pre_faces": pre_faces, "res": res, "geom": verify_geometry(peca, corpo, wx)}
""", export_glb=True)
    assert data["pre_faces"] > 450 and data["res"]["casca_oca_reconstruida"] is True
    _assert_clean_geom(data["res"], data["geom"], min_sd=0.0034)
    assert topo is not None and uv_info is not None
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0 and topo["island_count"] == 2
    assert all(py is not None and py[0] < -0.015 and py[0] > -0.030 and abs(py[0]) > abs(py[1]) + 0.002 for py in (data["geom"]["palm_y_l"], data["geom"]["palm_y_r"]))
    assert uv_info["uv_sobreposta"] == 0 and uv_info["densidade_extrema"] == 0 and uv_info["uv_colapsada"] == 0 and uv_info["fora_intervalo"] == 0


def test_luvas_mitene_sem_5_dedos_fallback():
    data, topo, _ = _run_blender("""
ey, wx, rig, corpo = make_body_and_rig(25.0, torso=False, five_fingers=False)
bm = bmesh.new()
mit_prof = [(-0.08,0.032,0.025),(-0.04,0.033,0.025),(0.0,0.035,0.026),(0.04,0.045,0.028),(0.08,0.048,0.028),(0.12,0.046,0.025),(0.15,0.038,0.020),(0.17,0.022,0.012)]
build_tube_or_mitten(bm, Vector((-0.25, 0, 0.10)), Vector((0, 0, 1)), Vector((1, 0, 0)), ey, mit_prof, hollow=True, r_in=0.024, dc=0.01)
peca, pre_faces = make_peca("Mitten", bm)
out = {"pre_faces": pre_faces, "res": smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.005), "geom": verify_geometry(peca, corpo, wx)}
""", export_glb=True)
    assert data["pre_faces"] > 450 and topo is not None and topo["invertidas"] == 0
    _assert_clean_geom(data["res"], data["geom"])


def test_luvas_job_peso_sem_vazamento_lr():
    data, _, _ = _run_blender("""
_, rig, corpo, peca, _ = make_5f_scene(uvs=False)
job_res = smart_fit.aplicar_smart_fit_job(peca, {"parte": "luvas", "folga_m": 0.0035, "skinned": True}, corpo_obj=corpo, rig_obj=rig)
vgs = {vg.index: vg.name for vg in peca.vertex_groups}
l_leak = max((w.weight for v in peca.data.vertices if v.co.x < 0 for w in v.groups if vgs[w.group].endswith(".R")), default=0.0)
r_leak = max((w.weight for v in peca.data.vertices if v.co.x > 0 for w in v.groups if vgs[w.group].endswith(".L")), default=0.0)
l_ok = min((sum(w.weight for w in v.groups if vgs[w.group].endswith(".L")) for v in peca.data.vertices if v.co.x < 0), default=0.0)
r_ok = min((sum(w.weight for w in v.groups if vgs[w.group].endswith(".R")) for v in peca.data.vertices if v.co.x > 0), default=0.0)
out = {"job_res": job_res, "l_leak": l_leak, "r_leak": r_leak, "l_ok": l_ok, "r_ok": r_ok}
""")
    assert data["job_res"]["aplicado"] is True
    assert data["l_leak"] <= 1e-4 and data["r_leak"] <= 1e-4
    assert data["l_ok"] > 0.5 and data["r_ok"] > 0.5


def test_luvas_orcamento_triangulos_alta_densidade():
    data, topo, uv_info = _run_blender("""
_, wx, rig, corpo = make_body_and_rig(10.0, torso=True, five_fingers=True)
bm, ged, gey = bmesh.new(), Vector((0, 0, 1)), Vector((0, 1, 0))
build_hand_arm(bm, Vector((-0.25, 0, 0.10)), ged, gey.cross(ged), gey, d0=-0.05, r_s=1.15, l_s=0.94, hollow=True, emb=0.006)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=2, use_grid_fill=True)
peca, pre_faces = make_peca("GlovesHi", bm, uvs=True)
outer_faces = sum(1 for p in peca.data.polygons if p.center.z > 0.112)
res = smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.0035, limite_triangulos=11488)
out = {"pre_faces": pre_faces, "outer_faces": outer_faces, "res": res, "geom": verify_geometry(peca, corpo, wx)}
""", export_glb=True)
    assert data["outer_faces"] > 6500
    assert data["res"]["casca_oca_reconstruida"] is True
    _assert_clean_geom(data["res"], data["geom"], min_sd=0.002)
    assert topo is not None and uv_info is not None
    assert 7500 < topo["triangulos"] <= 11488
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0 and topo["island_count"] == 2
    assert uv_info["uv_sobreposta"] == 0 and uv_info["densidade_extrema"] == 0 and uv_info["uv_colapsada"] == 0 and uv_info["fora_intervalo"] == 0


def test_luvas_constricao_pulso_lowerarm_na_palma():
    data, topo, _ = _run_blender("""
r = math.radians(10.0)
ed, ey = Vector((-math.cos(r), 0.0, -math.sin(r))).normalized(), Vector((0.0, 1.0, 0.0))
er, psh = ey.cross(ed).normalized(), Vector((-0.18, 0.0, 1.42))
pwr = psh + ed * 0.50
pwr_in_palm = pwr + ed * 0.055
arm = bpy.data.armatures.new("RigData")
rig = bpy.data.objects.new("Rig", arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.edit_bones
def ab(name, head, tail, parent=None, sx=1.0):
    b = eb.new(name)
    b.head, b.tail, b.parent = Vector((head[0] * sx, head[1], head[2])), Vector((tail[0] * sx, tail[1], tail[2])), parent
    return b
sp = ab("Spine", (0, 0, 1.05), (0, 0, 1.42), ab("Pelvis", (0, 0, 0.86), (0, 0, 1.05)))
for side, sx in [("L", 1.0), ("R", -1.0)]:
    la = ab(f"LowerArm.{side}", psh + ed * 0.25, pwr_in_palm, ab(f"UpperArm.{side}", psh, psh + ed * 0.25, sp, sx), sx)
    ha = ab(f"Hand.{side}", pwr_in_palm, pwr + ed * 0.115, la, sx)
    td, t0 = (ed * 0.86 + er * 0.48).normalized(), pwr + ed * 0.032 + er * 0.032
    ab(f"Thumb2.{side}", t0 + td * 0.035, t0 + td * 0.068, ab(f"Thumb1.{side}", t0, t0 + td * 0.035, ha, sx), sx)
    for fn, ro, sp_f, fl in [("Pinky",-0.026,-0.14,0.066),("Ring",-0.008,-0.04,0.086),("Middle",0.008,0.02,0.096),("Index",0.026,0.10,0.086)]:
        f0, fd = pwr + ed * 0.095 + er * ro, (ed + er * sp_f).normalized()
        ab(f"{fn}2.{side}", f0 + fd * fl * 0.5, f0 + fd * fl, ab(f"{fn}1.{side}", f0, f0 + fd * fl * 0.5, ha, sx), sx)
bpy.ops.object.mode_set(mode="OBJECT")
bm_b = bmesh.new()
bmesh.ops.create_icosphere(bm_b, subdivisions=2, radius=0.10, matrix=Matrix.Translation((0, 0, 1.64)))
bmesh.ops.create_cone(bm_b, cap_ends=True, cap_tris=False, segments=16, radius1=0.14, radius2=0.155, depth=0.62, matrix=Matrix.Translation((0, 0, 1.18)))
for sx in (-1, 1):
    bmesh.ops.create_cone(bm_b, cap_ends=True, cap_tris=False, segments=12, radius1=0.06, radius2=0.08, depth=0.84, matrix=Matrix.Translation((sx * 0.08, 0, 0.44)))
build_hand_arm(bm_b, pwr, ed, er, ey, d0=-0.50)
corpo, _ = make_peca("Body", bm_b)
corpo.parent, corpo.modifiers.new("Armature", "ARMATURE").object = rig, rig
for b in rig.data.bones:
    corpo.vertex_groups.new(name=b.name)
bones_seg = [(b.name, b.head_local.copy(), b.tail_local.copy()) for b in rig.data.bones]
for v in corpo.data.vertices:
    best = min(((bn, (v.co - (bh + (bt - bh) * max(0.0, min(1.0, (v.co - bh).dot(bt - bh) / max(1e-9, (bt - bh).length_squared))))).length) for bn, bh, bt in bones_seg if not (bn.endswith(".L") and v.co.x >= -0.01) and not (bn.endswith(".R") and v.co.x <= 0.01)), key=lambda t: t[1])[0]
    corpo.vertex_groups[best].add([v.index], 1.0, "REPLACE")
bm_g, ged, gey = bmesh.new(), Vector((0, 0, 1)), Vector((0, 1, 0))
build_hand_arm(bm_g, Vector((-0.25, 0, 0.10)), ged, gey.cross(ged), gey, d0=-0.05, r_s=1.15, l_s=0.94, hollow=True, emb=0.006)
peca, _ = make_peca("Gloves5", bm_g, uvs=True)
def p96(vals):
    s = sorted(vals)
    return s[min(len(s) - 1, int(0.96 * (len(s) - 1)))]
pre_palm = [v.co.y for v in peca.data.vertices if v.co.x < 0 and 0.025 <= (v.co.z - 0.10) / 0.94 <= 0.095]
pre_fing = [abs(v.co.y) for v in peca.data.vertices if v.co.x < 0 and (v.co.z - 0.10) / 0.94 > 0.096]
pre_palm_span, pre_fing_p96 = max(pre_palm) - min(pre_palm), p96(pre_fing)
res = smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.0035)
wx = abs(pwr.x)
geom = verify_geometry(peca, corpo, wx)
pwr_r, ed_r = Vector((-pwr.x, pwr.y, pwr.z)), Vector((-ed.x, ed.y, ed.z))
palm_l = [v.co.y for v in peca.data.vertices if v.co.x < 0 and 0.025 <= (v.co - pwr).dot(ed) <= 0.095]
palm_r = [v.co.y for v in peca.data.vertices if v.co.x > 0 and 0.025 <= (v.co - pwr_r).dot(ed_r) <= 0.095]
fing_l = [abs(v.co.y) for v in peca.data.vertices if v.co.x < 0 and (v.co - pwr).dot(ed) > 0.096]
fing_r = [abs(v.co.y) for v in peca.data.vertices if v.co.x > 0 and (v.co - pwr_r).dot(ed_r) > 0.096]
out = {
    "res": res,
    "geom": geom,
    "palm_ratio_l": ((max(palm_l) - min(palm_l)) / pre_palm_span) if palm_l else None,
    "palm_ratio_r": ((max(palm_r) - min(palm_r)) / pre_palm_span) if palm_r else None,
    "fing_p96_ratio_l": (p96(fing_l) / pre_fing_p96) if fing_l else None,
    "fing_p96_ratio_r": (p96(fing_r) / pre_fing_p96) if fing_r else None,
}
""", export_glb=True)
    _assert_clean_geom(data["res"], data["geom"])
    assert topo is not None and topo["invertidas"] == 0 and topo["nao_manifold"] == 0
    assert data["palm_ratio_l"] is not None and data["palm_ratio_l"] <= 1.55
    assert data["palm_ratio_r"] is not None and data["palm_ratio_r"] <= 1.55
    assert data["fing_p96_ratio_l"] is not None and data["fing_p96_ratio_l"] <= 1.55
    assert data["fing_p96_ratio_r"] is not None and data["fing_p96_ratio_r"] <= 1.55


def test_luvas_pinhole_len4_diagonal_interna():
    data, topo, uv_info = _run_blender("""
_, wx, rig, corpo = make_body_and_rig(10.0, torso=True, five_fingers=True)
bm, ged, gey = bmesh.new(), Vector((0, 0, 1)), Vector((0, 1, 0))
build_hand_arm(bm, Vector((-0.25, 0, 0.10)), ged, gey.cross(ged), gey, d0=-0.05, r_s=1.15, l_s=0.94, hollow=True, emb=0.006)
bmesh.ops.triangulate(bm, faces=bm.faces)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
cand = min(
    [f for f in bm.faces if f.calc_center_median().x < -0.20 and f.calc_center_median().y < -0.005 and 0.14 <= f.calc_center_median().z <= 0.18],
    key=lambda f: f.calc_center_median().y,
)
v0, v2, v3 = cand.verts[0], cand.verts[1], cand.verts[2]
c, nrm = cand.calc_center_median(), cand.normal.copy()
bm.faces.remove(cand)
v1 = bm.verts.new(v0.co * 0.5 + v2.co * 0.5 + (c - (v0.co + v2.co) * 0.5) * 0.35 + nrm * 0.0003)
bm.faces.new([v0, v2, v1])
peca, pre_faces = make_peca("GlovesPinhole", bm, uvs=True)
bm_chk = bmesh.new()
bm_chk.from_mesh(peca.data)
b_pre = [e for e in bm_chk.edges if e.is_boundary]
min_bz = min((min(v.co.z for v in e.verts) for e in b_pre), default=0.0)
hf_pre = bmesh.ops.holes_fill(bm_chk, edges=b_pre, sides=0)
bm_chk.free()
res = smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.0035)
out = {
    "pre_faces": pre_faces,
    "pre_boundary_edges": len(b_pre),
    "pre_min_boundary_z": min_bz,
    "holes_fill_blocked": len(hf_pre.get("faces", [])),
    "res": res,
    "geom": verify_geometry(peca, corpo, wx),
}
""", export_glb=True)
    assert data["pre_boundary_edges"] == 4 and data["pre_min_boundary_z"] > 0.12
    assert data["holes_fill_blocked"] == 0
    assert data["res"]["aplicado"] is True and data["res"]["casca_oca_reconstruida"] is True
    assert topo is not None and uv_info is not None
    assert topo["bordas_abertas"] == 0 and topo["nao_manifold"] == 0 and topo["invertidas"] == 0
    assert topo["island_count"] == 2
    assert isinstance(topo["genus"], int) and 0 <= topo["genus"] <= 2 and topo["volume_total"] > 0.0
    assert len(data["geom"]["island_vols"]) == 2 and all(v > 0.0 for v in data["geom"]["island_vols"])
    assert uv_info["uv_sobreposta"] == 0 and uv_info["densidade_extrema"] == 0
    assert uv_info["uv_colapsada"] == 0 and uv_info["fora_intervalo"] == 0
