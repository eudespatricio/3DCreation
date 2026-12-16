"""V0917 kitbash projecao. """

from __future__ import annotations

import math
from pathlib import Path

import pytest
from PIL import Image

from tests.test_v0917_multipart_promo_blender import (
    _isolar_ambiente as _isolar_ambiente,
)
from tests.test_v0917_multipart_promo_blender import (
    _rodar_blender,
)
from tests.test_v0917_multipart_promo_blender import (
    pytestmark as pytestmark,
)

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
