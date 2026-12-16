""" helpers texturas."""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path
from typing import Any
from PIL import Image
from ._helpers_exec import (
    run_blender_expr,
)


def make_two_tone_png_bytes(width: int = 512, height: int = 512) -> bytes:
    """Create a sharp half-white / half-black PNG to expose Sobel normal contamination."""
    img = Image.new("RGBA", (width, height), (245, 245, 245, 255))
    img.paste((12, 12, 12, 255), (width // 2, 0, width, height))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def write_two_tone_glb(path: Path, *, png_wh: tuple[int, int] = (512, 512)) -> Path:
    """Build a minimal closed-cube GLB with sharp two-tone `baseColorTexture` for bake tests."""
    from tests.e2e.conftest import _build_cube_geometry

    verts, normals, uvs, tris = _build_cube_geometry(1.0, 1.0, 1.0)
    buf = bytearray()

    def _add(raw: bytes) -> tuple[int, int]:
        while len(buf) % 4:
            buf.append(0)
        off = len(buf)
        buf.extend(raw)
        return off, len(raw)

    po, pl = _add(b"".join(struct.pack("<fff", *v) for v in verts))
    no, nl = _add(b"".join(struct.pack("<fff", *n) for n in normals))
    uo, ul = _add(b"".join(struct.pack("<ff", *uv) for uv in uvs))
    io_off, il = _add(b"".join(struct.pack("<HHH", *t) for t in tris))
    imo, iml = _add(make_two_tone_png_bytes(*png_wh))
    while len(buf) % 4:
        buf.append(0)
    xs, ys, zs = [p[0] for p in verts], [p[1] for p in verts], [p[2] for p in verts]
    gltf = {
        "asset": {"version": "2.0", "generator": "forge3d-e2e-visual3d"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "TwoToneCube", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
        "materials": [{"name": "TwoToneMat", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0, "roughnessFactor": 0.8}}],
        "textures": [{"source": 0}], "images": [{"mimeType": "image/png", "bufferView": 4}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": po, "byteLength": pl},
            {"buffer": 0, "byteOffset": no, "byteLength": nl},
            {"buffer": 0, "byteOffset": uo, "byteLength": ul},
            {"buffer": 0, "byteOffset": io_off, "byteLength": il},
            {"buffer": 0, "byteOffset": imo, "byteLength": iml},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(verts), "type": "VEC3", "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
            {"bufferView": 1, "componentType": 5126, "count": len(verts), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5126, "count": len(verts), "type": "VEC2"},
            {"bufferView": 3, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
        ],
        "buffers": [{"byteLength": len(buf)}],
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(buf)
    glb = struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(jb), 0x4E4F534A) + jb
    glb += struct.pack("<II", len(buf), 0x004E4942) + bytes(buf)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(glb)
    return path


def inspect_glb_textures(glb_path: Path) -> list[dict[str, Any]]:
    """Read embedded PNG dimensions and color channel variance directly from a GLB binary."""
    data = glb_path.read_bytes()
    assert len(data) >= 20 and struct.unpack_from("<I", data, 0)[0] == 0x46546C67
    off, gltf, bin_chunk = 12, None, b""
    while off + 8 <= len(data):
        length, ctype = struct.unpack_from("<II", data, off)
        chunk = data[off + 8 : off + 8 + length]
        off += 8 + length
        if ctype == 0x4E4F534A:
            gltf = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_chunk = chunk
    assert gltf is not None
    bvs, results = gltf.get("bufferViews") or [], []
    for idx, img in enumerate(gltf.get("images") or []):
        bv_idx = img.get("bufferView")
        if bv_idx is None:
            results.append({"index": idx, "uri": img.get("uri"), "embedded": False})
            continue
        bv = bvs[int(bv_idx)]
        raw = bin_chunk[int(bv.get("byteOffset", 0)) : int(bv.get("byteOffset", 0)) + int(bv["byteLength"])]
        with Image.open(io.BytesIO(raw)) as im:
            rgb = im.convert("RGB")
            results.append({
                "index": idx, "embedded": True, "width": im.width, "height": im.height,
                "extrema": rgb.getextrema(), "unique_sample": len(set(rgb.resize((64, 64)).getdata())),
            })
    return results


def inspect_glb_overlay_gaps_mm(glb_path: Path) -> dict[str, list[float]]:
    """Measure opaque-box min gap (mm) from forearm bracelets, boot cuffs, and belt to body in a published GLB."""
    code = f"""
import json, bpy, bmesh
from mathutils.bvhtree import BVHTree
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath={str(glb_path)!r})
m = next(o for o in bpy.data.objects if o.type == "MESH")
bm = bmesh.new(); bm.from_mesh(m.data); bm.transform(m.matrix_world)
bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-4)
verts = list(bm.verts); zs = [v.co.z for v in verts]; z0, h = min(zs), max(zs) - min(zs)
seen, comps = set(), []
for v in verts:
    if v.index in seen: continue
    stack, comp = [v], []
    seen.add(v.index)
    while stack:
        cur = stack.pop(); comp.append(cur)
        for e in cur.link_edges:
            nb = e.other_vert(cur)
            if nb.index not in seen: seen.add(nb.index); stack.append(nb)
    comps.append(comp)
comps.sort(key=len, reverse=True)
def _bvh_for(subset):
    b_idx = {{v.index for v in subset}}; bm_s = bmesh.new()
    vmap = {{v.index: bm_s.verts.new(v.co) for v in subset}}
    for f in bm.faces:
        if all(v.index in b_idx for v in f.verts):
            try: bm_s.faces.new([vmap[v.index] for v in f.verts])
            except ValueError: pass
    return BVHTree.FromBMesh(bm_s), bm_s
bvh_body, bm_body = _bvh_for(comps[0])
bvh_torso, bm_torso = _bvh_for([v for c in comps if len(c) >= 200 for v in c])
bracelets_mm, boots_mm, belt_mm = [], [], []
for c in comps[1:]:
    czs = [(v.co.z - z0) / h for v in c]; cxs = [abs(v.co.x) / h for v in c]
    z_lo, z_hi, x_hi = min(czs), max(czs), max(cxs)
    if 0.55 <= z_lo and z_hi <= 0.78 and x_hi >= 0.16 and len(c) >= 24:
        bracelets_mm.append(round(min(bvh_body.find_nearest(v.co)[3] for v in c) * 1000.0, 3))
    elif 0.03 <= z_lo and z_hi <= 0.28 and len(c) >= 100:
        boots_mm.append(round(min(bvh_body.find_nearest(v.co)[3] for v in c) * 1000.0, 3))
    elif 0.45 <= z_lo and z_hi <= 0.56 and 60 <= len(c) <= 150:
        belt_mm.append(round(min(bvh_torso.find_nearest(v.co)[3] for v in c) * 1000.0, 3))
bm_body.free(); bm_torso.free(); bm.free()
print("OVERLAY_JSON:" + json.dumps({{"bracelets_mm": bracelets_mm, "boots_mm": boots_mm, "belt_mm": belt_mm}}))
"""
    proc = run_blender_expr(code)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for line in proc.stdout.splitlines():
        if line.startswith("OVERLAY_JSON:"):
            return json.loads(line.split("OVERLAY_JSON:", 1)[1])
    raise AssertionError(f"missing OVERLAY_JSON in Blender stdout:\n{proc.stdout}")


def inspect_glb_chestplate_fit(arm_glb: Path, body_glb: Path) -> dict[str, Any]:
    """Inspect manifoldness and torso-conforming chestplate dimensions of `arm_glb` vs `body_glb`."""
    code = f"""
import json, bpy, bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath={str(arm_glb)!r})
m_a = next(o for o in bpy.data.objects if o.type == "MESH")
bm_a = bmesh.new(); bm_a.from_mesh(m_a.data); bm_a.transform(m_a.matrix_world)
bmesh.ops.remove_doubles(bm_a, verts=list(bm_a.verts), dist=1e-4)
nm = sum(1 for e in bm_a.edges if len(e.link_faces) != 2)
vs_a = [v.co for v in bm_a.verts]
ax_lo, ax_hi = min(v.x for v in vs_a), max(v.x for v in vs_a)
ay_lo, ay_hi = min(v.y for v in vs_a), max(v.y for v in vs_a)
az_lo, az_hi = min(v.z for v in vs_a), max(v.z for v in vs_a)
bm_a.free()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath={str(body_glb)!r})
m_b = next(o for o in bpy.data.objects if o.type == "MESH")
bm_b = bmesh.new(); bm_b.from_mesh(m_b.data); bm_b.transform(m_b.matrix_world)
torso = [v.co for v in bm_b.verts if 1.05 <= v.co.z <= 1.45 and abs(v.co.x) <= 0.22]
bw = max(v.x for v in torso) - min(v.x for v in torso)
bd = max(v.y for v in torso) - min(v.y for v in torso)
bm_b.free()
print("CHEST_JSON:" + json.dumps({{
    "verts": len(vs_a), "nao_manifold": nm,
    "w": round(ax_hi - ax_lo, 4), "d": round(ay_hi - ay_lo, 4), "h": round(az_hi - az_lo, 4),
    "center_x": round(0.5 * (ax_lo + ax_hi), 4),
    "body_torso_w": round(bw, 4), "body_torso_d": round(bd, 4),
}}))
"""
    proc = run_blender_expr(code)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for line in proc.stdout.splitlines():
        if line.startswith("CHEST_JSON:"):
            return json.loads(line.split("CHEST_JSON:", 1)[1])
    raise AssertionError(f"missing CHEST_JSON in Blender stdout:\n{proc.stdout}")
