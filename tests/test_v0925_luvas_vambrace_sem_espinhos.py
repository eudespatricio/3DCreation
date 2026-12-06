"""Independent black-box behavioral anti-spike test for paired long-vambrace 5-finger gauntlets."""

from __future__ import annotations

import pytest

from tests.test_v0923_luvas_anatomico import _run_blender

pytestmark = pytest.mark.blender

_DRIVER = """
def extrude_seg(bm, vs, fs, ring, base, d_vec, ln):
    cur = ring
    for frc, rad in [(0.30, 0.96), (0.60, 0.90), (0.84, 0.76), (0.95, 0.50)]:
        rc = sum((v.co for v in cur), Vector()) / len(cur)
        nxt = [bm.verts.new(base + d_vec * (ln * frc) + (v.co - rc) * rad) for v in cur]
        vs.extend(nxt)
        _bridge(bm, fs, cur, nxt)
        cur = nxt
    _cap(bm, fs, vs, cur, base + d_vec * ln)

def build_limb(bm, prof, frame_fn, f_specs, *, thumb_deg, r_s=1.0, hollow=False):
    vs, outer_fs, inner_fs = [], [], []
    def loop_arc(d, w, h, nh, curve):
        P, _, er, ey = frame_fn(d)
        pts = [P + er * ((-1.0 + 2.0 * i / (nh - 1)) * w * r_s) + ey * (sgn * h * r_s * math.sqrt(max(0.08, 1.0 - curve * (-1.0 + 2.0 * i / (nh - 1)) ** 2))) for sgn, seq in ((-1.0, range(nh)), (1.0, range(nh - 1, -1, -1))) for i in seq]
        ring = [bm.verts.new(p) for p in pts]
        vs.extend(ring)
        return ring
    rings = [loop_arc(d, w, h, 20, 0.72) for d, w, h in prof]
    for k in range(len(rings) - 1):
        _bridge(bm, outer_fs, rings[k], rings[k + 1])
    sp_r, (_, ed_h, er_h, ey_h) = rings[-1], frame_fn(prof[-1][0])
    for idx, doff, yoff in [(14, -0.003, -0.001), (15, -0.007, -0.002), (16, -0.007, -0.002), (23, 0.004, 0.002), (24, 0.004, 0.002), (25, 0.002, 0.001)]:
        sp_r[idx].co += ed_h * doff + ey_h * yoff
    outer_fs.append(bm.faces.new([sp_r[15], sp_r[16], sp_r[23], sp_r[24]]))
    tr, pr = [sp_r[16 + k] for k in range(8)], [sp_r[i] for i in range(16)] + [sp_r[i] for i in range(24, 40)]
    th_r = math.radians(thumb_deg)
    extrude_seg(bm, vs, outer_fs, tr, sum((v.co for v in tr), Vector()) / 8.0, (ed_h * math.cos(th_r) + er_h * math.sin(th_r)).normalized(), 0.068)
    for d_p, ws_p, hs_p in [(0.065, 0.042, 0.012), (0.095, 0.042, 0.011)]:
        nxt = loop_arc(d_p, ws_p, hs_p, 16, 0.65)
        _bridge(bm, outer_fs, pr, nxt)
        pr = nxt
    outer_fs.extend(bm.faces.new([pr[wi], pr[wi + 1], pr[31 - (wi + 1)], pr[31 - wi]]) for wi in (3, 7, 11))
    for st, spl, fl in f_specs:
        fr = [pr[st + k] for k in range(4)] + [pr[31 - (st + 3 - k)] for k in range(4)]
        extrude_seg(bm, vs, outer_fs, fr, sum((v.co for v in fr), Vector()) / 8.0, (ed_h + er_h * spl).normalized(), fl)
    if hollow:
        iwh = lambda dq: next(((a[1] + (b[1] - a[1]) * (dq - a[0]) / max(1e-9, b[0] - a[0]), a[2] + (b[2] - a[2]) * (dq - a[0]) / max(1e-9, b[0] - a[0])) for a, b in zip(prof, prof[1:]) if a[0] - 1e-6 <= dq <= b[0] + 1e-6), (prof[-1][1], prof[-1][2]))
        in_r = [loop_arc(dq, iwh(dq)[0] * 0.68, iwh(dq)[1] * 0.68, 20, 0.72) for dq in [prof[0][0] + (0.010 - prof[0][0]) * k / 5.0 for k in range(6)]]
        _bridge(bm, inner_fs, rings[0], in_r[0], rev=True)
        for k in range(5):
            _bridge(bm, inner_fs, in_r[k], in_r[k + 1], rev=True)
        inner_fs.append(bm.faces.new(in_r[-1][::-1]))
    else:
        outer_fs.append(bm.faces.new(rings[0][::-1]))
    mirror_lr(bm, vs, outer_fs + inner_fs)
    return len(outer_fs) * 2

def make_body_and_rig_angled():
    r_a, r_p = math.radians(12.0), math.radians(14.0)
    ed_a, ey_a = Vector((-math.cos(r_a), 0.0, -math.sin(r_a))).normalized(), Vector((0.0, 1.0, 0.0))
    er, psh = ey_a.cross(ed_a).normalized(), Vector((-0.18, 0.0, 1.42))
    ed_h = (ed_a * math.cos(r_p) - ey_a * math.sin(r_p)).normalized()
    ey_h, pwr = ed_h.cross(er).normalized(), psh + ed_a * 0.50
    arm = bpy.data.armatures.new("RigData")
    rig = bpy.data.objects.new("Rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    def ab(name, h, t, par=None, sx=1.0):
        b = arm.edit_bones.new(name)
        b.head, b.tail, b.parent = Vector((h[0] * sx, h[1], h[2])), Vector((t[0] * sx, t[1], t[2])), par
        return b
    sp = ab("Spine", (0, 0, 1.05), (0, 0, 1.42), ab("Pelvis", (0, 0, 0.86), (0, 0, 1.05)))
    f_specs = [(0, -0.08, 0.066), (4, -0.025, 0.086), (8, 0.020, 0.096), (12, 0.075, 0.086)]
    for side, sx in [("L", 1.0), ("R", -1.0)]:
        ha = ab(f"Hand.{side}", pwr, pwr + ed_h * 0.095, ab(f"Forearm.{side}", psh + ed_a * 0.25, pwr, ab(f"UpperArm.{side}", psh, psh + ed_a * 0.25, sp, sx), sx), sx)
        td = (ed_h * math.cos(math.radians(38.0)) + er * math.sin(math.radians(38.0))).normalized()
        t0 = pwr + ed_h * 0.032 + er * 0.028
        ab(f"Thumb2.{side}", t0 + td * 0.035, t0 + td * 0.068, ab(f"Thumb1.{side}", t0, t0 + td * 0.035, ha, sx), sx)
        for (fn, ro), (_, sp_f, fl) in zip([("Pinky", -0.034), ("Ring", -0.011), ("Middle", 0.011), ("Index", 0.034)], f_specs):
            f0, fd = pwr + ed_h * 0.095 + er * ro, (ed_h + er * sp_f).normalized()
            ab(f"{fn}2.{side}", f0 + fd * fl * 0.5, f0 + fd * fl, ab(f"{fn}1.{side}", f0, f0 + fd * fl * 0.5, ha, sx), sx)
    bpy.ops.object.mode_set(mode="OBJECT")
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.10, matrix=Matrix.Translation((0, 0, 1.64)))
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=16, radius1=0.14, radius2=0.155, depth=0.62, matrix=Matrix.Translation((0, 0, 1.18)))
    for sx in (-1, 1):
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=12, radius1=0.06, radius2=0.08, depth=0.84, matrix=Matrix.Translation((sx * 0.08, 0, 0.44)))
    prof_b = [(-0.50,0.042,0.038),(-0.35,0.038,0.034),(-0.22,0.033,0.029),(-0.12,0.029,0.023),(-0.05,0.026,0.019),(-0.02,0.025,0.017),(0.0,0.026,0.016),(0.032,0.033,0.014)]
    fr_b = lambda d: (pwr + ed_a * d, ed_a, er, ey_a) if d < -1e-6 else ((pwr, (ed_a + ed_h).normalized(), er, (ey_a + ey_h).normalized()) if d <= 1e-6 else (pwr + ed_h * d, ed_h, er, ey_h))
    build_limb(bm, prof_b, fr_b, f_specs, thumb_deg=38.0)
    body, _ = make_peca("Body", bm)
    body.parent, body.modifiers.new("Armature", "ARMATURE").object = rig, rig
    for b in rig.data.bones:
        body.vertex_groups.new(name=b.name)
    bseg = [(b.name, b.head_local.copy(), b.tail_local.copy()) for b in rig.data.bones]
    for v in body.data.vertices:
        best = min(((bn, (v.co - (bh + (bt - bh) * max(0.0, min(1.0, (v.co - bh).dot(bt - bh) / max(1e-9, (bt - bh).length_squared))))).length) for bn, bh, bt in bseg if not (bn.endswith(".L") and v.co.x >= -0.01) and not (bn.endswith(".R") and v.co.x <= 0.01)), key=lambda t: t[1])[0]
        body.vertex_groups[best].add([v.index], 1.0, "REPLACE")
    return rig, body, pwr, ed_h

def verify_all(peca, body, pwr_l, ed_hand_l):
    bm_p, bm_b = bmesh.new(), bmesh.new()
    for bm_t, ob in ((bm_p, peca), (bm_b, body)):
        bm_t.from_mesh(ob.data)
        bmesh.ops.transform(bm_t, matrix=ob.matrix_world, verts=bm_t.verts)
        bmesh.ops.triangulate(bm_t, faces=bm_t.faces)
        bm_t.faces.ensure_lookup_table()
    bvh_p, bvh_b = BVHTree.FromBMesh(bm_p), BVHTree.FromBMesh(bm_b)
    tri_hit = lambda a0, a1, a2, b0, b1, b2: any((ln := (p1 - p0).length) > 1e-9 and (h := intersect_ray_tri(b0, b1, b2, (p1 - p0) / ln, p0, True)) is not None and (h - p0).length <= ln - 1e-7 for p0, p1 in ((a0, a1), (a1, a2), (a2, a0)))
    seen, islands = set(), []
    for f in bm_p.faces:
        if f not in seen:
            st, comp = [f], []
            seen.add(f)
            while st:
                cur = st.pop()
                comp.append(cur)
                st.extend(nf for v in cur.verts for nf in v.link_faces if nf not in seen and not seen.add(nf))
            bm_i, vm = bmesh.new(), {}
            for cf in comp:
                bm_i.faces.new([vm.setdefault(v, bm_i.verts.new(v.co)) for v in cf.verts])
            islands.append((sum(v.co.x for v in bm_i.verts) / max(1, len(bm_i.verts)), bm_i.calc_volume(signed=True), set(comp), {v for cf in comp for v in cf.verts}))
            bm_i.free()
    islands.sort(key=lambda t: t[0])
    f_l, v_l, cols, pens = islands[0][2], islands[0][3], [0, 0], [0, 0]
    for ip, ib in bvh_p.overlap(bvh_b):
        fp, fb = bm_p.faces[ip], bm_b.faces[ib]
        if tri_hit(*(v.co for v in fp.verts), *(v.co for v in fb.verts)) or tri_hit(*(v.co for v in fb.verts), *(v.co for v in fp.verts)):
            cols[0 if fp in f_l else 1] += 1
    dirs = [Vector(dv).normalized() for dv in ((1.0, 0.13, 0.07), (-0.11, 1.0, 0.17), (0.09, -0.15, 1.0))]
    for v in bm_p.verts:
        votes = 0
        for dn in dirs:
            orig, hits = v.co + dn * 1e-6, 0
            while hits < 32 and (hit := bvh_b.ray_cast(orig, dn)[0]) is not None:
                hits, orig = hits + 1, hit + dn * 1e-6
            votes += hits % 2
        if votes >= 2 and bvh_b.find_nearest(v.co)[3] > 1e-5:
            pens[0 if v in v_l else 1] += 1
    sides = {}
    for name, (_, _, fset, vset), sx in [("L", islands[0], 1.0), ("R", islands[1], -1.0)]:
        pwr_s, ed_s = Vector((pwr_l.x * sx, pwr_l.y, pwr_l.z)), Vector((ed_hand_l.x * sx, ed_hand_l.y, ed_hand_l.z)).normalized()
        body_max_d = max((v.co - pwr_s).dot(ed_s) for v in bm_b.verts if v.co.x * (-sx) > 0.25)
        eset = {e for f in fset for e in f.edges}
        sides[name] = {"max_hand_edge_m": max(((e.verts[0].co - e.verts[1].co).length for e in eset if (((e.verts[0].co + e.verts[1].co) * 0.5) - pwr_s).dot(ed_s) >= 0.0), default=0.0), "fingertip_distal_overshoot_m": max((v.co - pwr_s).dot(ed_s) for v in vset) - body_max_d, "max_hand_dist_to_body_m": max((bvh_b.find_nearest(v.co)[3] for v in vset if (v.co - pwr_s).dot(ed_s) >= 0.0), default=0.0)}
    nm = sum(1 for e in bm_p.edges if not e.is_manifold)
    bm_p.free()
    bm_b.free()
    return {"colisoes_tri": sum(cols), "cols_l": cols[0], "cols_r": cols[1], "penetracoes_verts": sum(pens), "pens_l": pens[0], "pens_r": pens[1], "nao_manifold": nm, "island_vols": [t[1] for t in islands], "sides": sides}

rig, corpo, pwr_l, ed_hand_l = make_body_and_rig_angled()
bm_g, gp0, ged, gey = bmesh.new(), Vector((-0.25, 0.0, 0.22)), Vector((0.0, 0.0, 1.0)), Vector((0.0, 1.0, 0.0))
prof_g = [(-0.190,0.046,0.038),(-0.155,0.039,0.032),(-0.115,0.031,0.025),(-0.076,0.025,0.017),(-0.040,0.027,0.018),(-0.005,0.030,0.020),(0.005,0.031,0.020),(0.032,0.040,0.018)]
pre_outer_faces = build_limb(bm_g, prof_g, lambda d: (gp0 + ged * d, ged, gey.cross(ged).normalized(), gey), [(0,-0.09,0.066),(4,-0.03,0.086),(8,0.02,0.096),(12,0.08,0.086)], thumb_deg=26.0, r_s=1.14, hollow=True)
zs = [v.co.z for v in bm_g.verts]
z0, z1 = min(zs), max(zs)
peca, _ = make_peca("Gauntlets5", bm_g, uvs=True)
res = smart_fit_luvas.posicionar_luvas_anatomico(peca, corpo, rig, folga_m=0.0022, limite_triangulos=11488)
out = {"pre_outer_faces": pre_outer_faces, "waist_pct": (gp0.z - 0.076 - z0) / (z1 - z0), "wrist_pct": (gp0.z - 0.005 - z0) / (z1 - z0), "res": res, "geom": verify_all(peca, corpo, pwr_l, ed_hand_l)}
"""

def test_luvas_vambrace_sem_espinhos_5dedos():
    data, topo, uv_info = _run_blender(_DRIVER, export_glb=True)
    res, geom = data["res"], data["geom"]
    assert data["pre_outer_faces"] >= 450 and 0.27 <= data["waist_pct"] <= 0.33 and 0.47 <= data["wrist_pct"] <= 0.51
    assert res["aplicado"] is True and geom["nao_manifold"] == 0
    assert geom["colisoes_tri"] == 0 and geom["cols_l"] == 0 and geom["cols_r"] == 0
    assert geom["penetracoes_verts"] == 0 and geom["pens_l"] == 0 and geom["pens_r"] == 0
    assert len(geom["island_vols"]) == 2 and all(v > 0.0 for v in geom["island_vols"])
    assert topo is not None and uv_info is not None
    assert topo["nao_manifold"] == 0 and topo["bordas_abertas"] == 0 and topo["invertidas"] == 0 and topo["island_count"] == 2
    assert topo["triangulos"] <= 11488
    assert uv_info["uv_sobreposta"] == 0 and uv_info["densidade_extrema"] == 0 and uv_info["uv_colapsada"] == 0 and uv_info["fora_intervalo"] == 0
    for side in ("L", "R"):
        s = geom["sides"][side]
        assert s["max_hand_edge_m"] <= 0.055, f"{side} max_hand_edge_m={s['max_hand_edge_m']}"
        assert s["fingertip_distal_overshoot_m"] <= 0.015, f"{side} overshoot={s['fingertip_distal_overshoot_m']}"
        assert s["max_hand_dist_to_body_m"] <= 0.032, f"{side} max_dist={s['max_hand_dist_to_body_m']}"
