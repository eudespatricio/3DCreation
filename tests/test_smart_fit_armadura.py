"""Independent black-box contract tests for armor Smart-Fit, cross-asset skinning, and QC G6/G15/G15b/G16."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d import post, profiles, qc, qc_deformacao
from forge3d.qc_gates_ext import _avaliar_g6, _avaliar_g15, _resolver_apose_ref_g15

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
if str(BLENDER_DIR) not in sys.path:
    sys.path.insert(0, str(BLENDER_DIR))

import smart_fit  # noqa: E402
import smart_fit_armadura  # noqa: E402


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


def _rodar_blender_script(tmp_path: Path, codigo: str, tag: str = "armadura") -> dict[str, Any]:
    blender = _blender_bin()
    out_json, script = tmp_path / f"out_{tag}.json", tmp_path / f"run_{tag}.py"
    script.write_text(codigo, encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(out_json)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=240,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ GLB & geometry builders


def _png_bytes(w: int = 32, h: int = 32) -> bytes:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x90\x96\xa0" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


def _pack_glb(gltf: dict[str, Any], buf: bytearray) -> bytes:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    gltf["buffers"] = [{"byteLength": len(buf)}]
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(buf)
    return struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(jb), 0x4E4F534A) + jb + struct.pack("<II", len(buf), 0x004E4942) + bytes(buf)


def _add_bv(buf: bytearray, bvs: list[dict[str, Any]], raw: bytes, target: int | None = None) -> int:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    bv: dict[str, Any] = {"buffer": 0, "byteOffset": len(buf), "byteLength": len(raw)}
    if target is not None:
        bv["target"] = target
    buf.extend(raw)
    bvs.append(bv)
    return len(bvs) - 1


def _norm3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-12 else (0.0, 1.0, 0.0)


def _cross3(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _bone_world_mat4(pos: tuple[float, float, float], tail: tuple[float, float, float]) -> list[float]:
    c1 = _norm3((tail[0] - pos[0], tail[1] - pos[1], tail[2] - pos[2]))
    c0 = _norm3(_cross3(c1, (0.0, 1.0, 0.0) if abs(c1[2]) > 0.92 else (0.0, 0.0, -1.0)))
    c2 = _norm3(_cross3(c0, c1))
    return [c0[0], c0[1], c0[2], 0.0, c1[0], c1[1], c1[2], 0.0, c2[0], c2[1], c2[2], 0.0, pos[0], pos[1], pos[2], 1.0]


def _inv_rigid_col(m: list[float]) -> list[float]:
    tx, ty, tz = m[12], m[13], m[14]
    return [
        m[0], m[4], m[8], 0.0, m[1], m[5], m[9], 0.0, m[2], m[6], m[10], 0.0,
        -(m[0] * tx + m[1] * ty + m[2] * tz), -(m[4] * tx + m[5] * ty + m[6] * tz), -(m[8] * tx + m[9] * ty + m[10] * tz), 1.0,
    ]


def _mat4_col_mul(a: list[float], b: list[float]) -> list[float]:
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def _box_mesh(
    center: tuple[float, float, float], half: tuple[float, float, float], *, nx: int = 1, ny: int = 1, nz: int = 1,
    uv_tile: tuple[float, float, float, float] = (0.05, 0.05, 0.95, 0.95),
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]], list[tuple[float, float]], list[tuple[float, float, float]]]:
    cx, cy, cz = center
    hx, hy, hz = half
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    uvs: list[tuple[float, float]] = []
    norms: list[tuple[float, float, float]] = []
    u0, v0, u1, v1 = uv_tile
    du, dv = (u1 - u0) / 3.0, (v1 - v0) / 2.0
    face_defs = (
        ((-hx, -hy, -hz), (0.0, 2 * hy, 0.0), (2 * hx, 0.0, 0.0), (0.0, 0.0, -1.0), ny, nx),
        ((-hx, -hy, hz), (2 * hx, 0.0, 0.0), (0.0, 2 * hy, 0.0), (0.0, 0.0, 1.0), nx, ny),
        ((-hx, -hy, -hz), (2 * hx, 0.0, 0.0), (0.0, 0.0, 2 * hz), (0.0, -1.0, 0.0), nx, nz),
        ((-hx, hy, -hz), (0.0, 0.0, 2 * hz), (2 * hx, 0.0, 0.0), (0.0, 1.0, 0.0), nz, nx),
        ((-hx, -hy, -hz), (0.0, 0.0, 2 * hz), (0.0, 2 * hy, 0.0), (-1.0, 0.0, 0.0), nz, ny),
        ((hx, -hy, -hz), (0.0, 2 * hy, 0.0), (0.0, 0.0, 2 * hz), (1.0, 0.0, 0.0), ny, nz),
    )
    pad = 0.015 * min(du, dv)
    for f_idx, (orig, ud, vd, nrm, nu, nv) in enumerate(face_defs):
        tu0, tv0 = u0 + (f_idx % 3) * du + pad, v0 + (f_idx // 3) * dv + pad
        tu_span, tv_span = du - 2 * pad, dv - 2 * pad
        base = len(verts)
        for iv in range(nv + 1):
            tv = iv / float(nv)
            for iu in range(nu + 1):
                tu = iu / float(nu)
                verts.append((cx + orig[0] + ud[0] * tu + vd[0] * tv, cy + orig[1] + ud[1] * tu + vd[1] * tv, cz + orig[2] + ud[2] * tu + vd[2] * tv))
                uvs.append((tu0 + tu_span * tu, tv0 + tv_span * tv))
                norms.append(nrm)
        stride = nu + 1
        for iv in range(nv):
            for iu in range(nu):
                i00 = base + iv * stride + iu
                tris.extend(((i00, i00 + 1, i00 + stride + 1), (i00, i00 + stride + 1, i00 + stride)))
    return verts, tris, uvs, norms


def _merge_boxes(boxes: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]]) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]], list[tuple[float, float]], list[tuple[float, float, float]]]:
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    uvs: list[tuple[float, float]] = []
    norms: list[tuple[float, float, float]] = []
    cols = max(1, math.ceil(math.sqrt(len(boxes))))
    rows = max(1, math.ceil(len(boxes) / cols))
    cw, ch = 0.90 / cols, 0.90 / rows
    for idx, (ctr, hlf, segs) in enumerate(boxes):
        ux0, vy0 = 0.05 + (idx % cols) * cw, 0.05 + (idx // cols) * ch
        v, t, u, n = _box_mesh(ctr, hlf, nx=segs[0], ny=segs[1], nz=segs[2], uv_tile=(ux0, vy0, ux0 + cw * 0.96, vy0 + ch * 0.96))
        off = len(verts)
        verts.extend(v)
        tris.extend((a + off, b + off, c + off) for a, b, c in t)
        uvs.extend(u)
        norms.extend(n)
    return verts, tris, uvs, norms


def _build_gltf_glb(
    verts: list[tuple[float, float, float]], tris: list[tuple[int, int, int]], uvs: list[tuple[float, float]], norms: list[tuple[float, float, float]], *,
    joint_specs: list[tuple[str, int | None, tuple[float, float, float], tuple[float, float, float]]] | None = None,
    vert_weights: list[list[tuple[int, float]]] | None = None, anim_clip: tuple[str, int, float] | None = None,
) -> bytes:
    buf = bytearray()
    bvs: list[dict[str, Any]] = []
    bv_p = _add_bv(buf, bvs, b"".join(struct.pack("<3f", *v) for v in verts), 34962)
    bv_n = _add_bv(buf, bvs, b"".join(struct.pack("<3f", *n) for n in norms), 34962)
    bv_u = _add_bv(buf, bvs, b"".join(struct.pack("<2f", *u) for u in uvs), 34962)
    bv_i = _add_bv(buf, bvs, b"".join(struct.pack("<3H", *t) for t in tris), 34963)
    bv_img = _add_bv(buf, bvs, _png_bytes(32, 32))
    xs, ys, zs = [p[0] for p in verts], [p[1] for p in verts], [p[2] for p in verts]
    accs: list[dict[str, Any]] = [
        {"bufferView": bv_p, "componentType": 5126, "count": len(verts), "type": "VEC3", "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
        {"bufferView": bv_n, "componentType": 5126, "count": len(verts), "type": "VEC3"},
        {"bufferView": bv_u, "componentType": 5126, "count": len(verts), "type": "VEC2"},
        {"bufferView": bv_i, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
    ]
    attrs: dict[str, int] = {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}
    nodes: list[dict[str, Any]] = [{"name": "ArmorMesh", "mesh": 0}]
    skins: list[dict[str, Any]] = []

    if joint_specs and vert_weights is not None:
        j_buf, w_buf = bytearray(), bytearray()
        for infs in vert_weights:
            padded = list(infs[:4]) + [(0, 0.0)] * max(0, 4 - len(infs))
            j_buf.extend(struct.pack("<4B", *(j for j, _ in padded)))
            w_buf.extend(struct.pack("<4f", *(w for _, w in padded)))
        bv_j, bv_w = _add_bv(buf, bvs, bytes(j_buf), 34962), _add_bv(buf, bvs, bytes(w_buf), 34962)
        accs.extend([
            {"bufferView": bv_j, "componentType": 5121, "count": len(verts), "type": "VEC4"},
            {"bufferView": bv_w, "componentType": 5126, "count": len(verts), "type": "VEC4"},
        ])
        attrs["JOINTS_0"], attrs["WEIGHTS_0"] = len(accs) - 2, len(accs) - 1
        world_mats = [_bone_world_mat4(pos, tail) for _, _, pos, tail in joint_specs]
        children_map: dict[int, list[int]] = {i: [] for i in range(len(joint_specs))}
        for i, (_, p_i, _, _) in enumerate(joint_specs):
            if p_i is not None:
                children_map[p_i].append(i + 1)
        for i, (nome, p_i, _, _) in enumerate(joint_specs):
            local_m = world_mats[i] if p_i is None else _mat4_col_mul(_inv_rigid_col(world_mats[p_i]), world_mats[i])
            nodes.append({"name": nome, "matrix": local_m, **({"children": children_map[i]} if children_map[i] else {})})
        bv_ibm = _add_bv(buf, bvs, b"".join(struct.pack("<16f", *_inv_rigid_col(wm)) for wm in world_mats))
        accs.append({"bufferView": bv_ibm, "componentType": 5126, "count": len(joint_specs), "type": "MAT4"})
        skins = [{"joints": list(range(1, len(joint_specs) + 1)), "inverseBindMatrices": len(accs) - 1}]
        nodes[0]["skin"] = 0

    gltf: dict[str, Any] = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1] if skins else [0]}],
        "nodes": nodes, "meshes": [{"primitives": [{"attributes": attrs, "indices": 3, "material": 0}]}],
        "images": [{"mimeType": "image/png", "bufferView": bv_img}], "textures": [{"source": 0}],
        "materials": [{"name": "ArmorMat", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "accessors": accs, "bufferViews": bvs, **({"skins": skins} if skins else {}),
    }
    if anim_clip and joint_specs:
        clip_name, target_slot, deg = anim_clip
        hr = math.radians(deg) * 0.5
        bv_t = _add_bv(buf, bvs, struct.pack("<3f", 0.0, 0.5, 1.0))
        bv_r = _add_bv(buf, bvs, struct.pack("<12f", 0, 0, 0, 1, math.sin(hr), 0, 0, math.cos(hr), 0, 0, 0, 1))
        accs.extend([
            {"bufferView": bv_t, "componentType": 5126, "count": 3, "type": "SCALAR", "min": [0.0], "max": [1.0]},
            {"bufferView": bv_r, "componentType": 5126, "count": 3, "type": "VEC4"},
        ])
        gltf["animations"] = [{
            "name": clip_name, "channels": [{"sampler": 0, "target": {"node": target_slot + 1, "path": "rotation"}}],
            "samplers": [{"input": len(accs) - 2, "interpolation": "LINEAR", "output": len(accs) - 1}],
        }]
    return _pack_glb(gltf, buf)


# ------------------------------------------------------------------ 1. Pure-Python & QC G6 / G15 / G15b / G16 contracts


def test_armadura_pure_python_bone_sets_e_lr_isolation() -> None:
    assert smart_fit_armadura.HAS_BPY is False and callable(smart_fit.aplicar_smart_fit_job)
    aa_bones = set(profiles.carregar("godot4-aa")["rig"]["mapas"]["godot-humanoid-aa@1"])
    p_chest = smart_fit_armadura.ossos_permitidos_parte("peitoral", aa_bones)
    assert {"Hips", "Spine", "Chest", "Neck"} <= p_chest
    assert not (p_chest & {"UpperArm.L", "LowerArm.L", "Hand.L", "UpperLeg.L", "LowerLeg.L", "Foot.L", "Root"})
    assert {"LowerArm.L", "Hand.L", "Middle3.L", "LowerArm.R", "Hand.R", "Middle3.R"} <= smart_fit_armadura.ossos_permitidos_parte("luvas", aa_bones)

    pares = [("LowerLeg.L", 0.5), ("LowerLeg.R", 0.5), ("Foot.L", 0.3), ("Foot.R", 0.3)]
    assert [n for n, _ in smart_fit_armadura.filtrar_pares_lado_lr("botas", -0.15, 0.0, pares, sign_l=-1.0)] == ["LowerLeg.L", "Foot.L"]
    assert [n for n, _ in smart_fit_armadura.filtrar_pares_lado_lr("botas", 0.15, 0.0, pares, sign_l=-1.0)] == ["LowerLeg.R", "Foot.R"]

    rig_neg = SimpleNamespace(data=SimpleNamespace(bones={"UpperLeg.L": SimpleNamespace(head_local=SimpleNamespace(x=-0.12, y=0.0, z=0.85)), "UpperLeg.R": SimpleNamespace(head_local=SimpleNamespace(x=0.12, y=0.0, z=0.85))}))
    rig_pos = SimpleNamespace(data=SimpleNamespace(bones={"UpperLeg.L": SimpleNamespace(head_local=SimpleNamespace(x=0.12, y=0.0, z=0.85)), "UpperLeg.R": SimpleNamespace(head_local=SimpleNamespace(x=-0.12, y=0.0, z=0.85))}))
    assert smart_fit_armadura.sign_lado_esquerdo_rig(rig_neg) == -1.0 and smart_fit_armadura.sign_lado_esquerdo_rig(rig_pos) == 1.0


def test_qc_g6_e_g9_armadura_parcial_skinned_passa_e_rig_completo_vazio_falha(tmp_path: Path) -> None:
    perfil = profiles.carregar("godot4-aa")
    pruned_joints = [
        ("Root", None, (0.0, 0.0, 0.0), (0.0, 0.10, 0.0)),
        ("Hips", 0, (0.0, 0.85, 0.0), (0.0, 0.95, 0.0)),
        ("UpperLeg.L", 1, (-0.15, 0.82, 0.0), (-0.17, 0.44, 0.0)),
        ("LowerLeg.L", 2, (-0.17, 0.44, 0.0), (-0.18, 0.08, 0.0)),
        ("Foot.L", 3, (-0.18, 0.08, 0.0), (-0.18, 0.02, -0.12)),
        ("Toe.L", 4, (-0.18, 0.02, -0.12), (-0.18, 0.01, -0.18)),
        ("UpperLeg.R", 1, (0.15, 0.82, 0.0), (0.17, 0.44, 0.0)),
        ("LowerLeg.R", 6, (0.17, 0.44, 0.0), (0.18, 0.08, 0.0)),
        ("Foot.R", 7, (0.18, 0.08, 0.0), (0.18, 0.02, -0.12)),
        ("Toe.R", 8, (0.18, 0.02, -0.12), (0.18, 0.01, -0.18)),
    ]

    def _make_boot_lod(segs: tuple[int, int, int]) -> tuple[bytes, int]:
        v, t, u, n = _merge_boxes([((-0.18, 0.16, 0.0), (0.07, 0.16, 0.08), segs), ((0.18, 0.16, 0.0), (0.07, 0.16, 0.08), segs)])
        half_v = len(v) // 2
        weights = [
            ([(3, 0.5), (4, 0.5)] if pt[1] > 0.14 else [(4, 0.6), (5, 0.4)]) if idx < half_v
            else ([(7, 0.5), (8, 0.5)] if pt[1] > 0.14 else [(8, 0.6), (9, 0.4)])
            for idx, pt in enumerate(v)
        ]
        return _build_gltf_glb(v, t, u, n, joint_specs=pruned_joints, vert_weights=weights), len(t)

    part_dir = tmp_path / "g6_partial"
    part_dir.mkdir()
    raw_lod0, tris0 = _make_boot_lod((2, 3, 2))
    raw_lod1, tris1 = _make_boot_lod((1, 2, 1))
    (part_dir / "botas.glb").write_bytes(raw_lod0)
    (part_dir / "botas_LOD1.glb").write_bytes(raw_lod1)

    item_p = {
        "id": "equip.botas.parcial", "tipo": "prop_estatico", "parte": "botas", "rota": "i23d",
        "auto_rig": False, "skinned": True, "anexo": {"parte": "botas", "skinned": True},
        "esqueleto": "godot-humanoid-aa@1", "altura_metros": 1.75, "pivot": "base",
        "limite_triangulos": 5000, "colisao": "none", "lod": [100, 50],
    }
    res_p = {
        "medidas": {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0, "escala_preservada": True, "esqueleto": "godot-humanoid-aa@1"},
        "arquivos": [{"caminho": "botas.glb", "papel": "mesh", "nivel": 0, "triangulos": tris0}, {"caminho": "botas_LOD1.glb", "papel": "lod", "nivel": 1, "triangulos": tris1}],
        "licenca": {"modelo": "MIT", "uso_comercial": True},
    }
    rel = qc.verificar(item_p, perfil, part_dir, res_p)
    g6, g9 = next(g for g in rel["gates"] if g["id"] == "G6"), next(g for g in rel["gates"] if g["id"] == "G9")
    assert g6["status"] == "ok" and g6["medido"]["skin"]["ossos_membro_vazios"] == [], g6
    assert g9["status"] == "ok" and g9["medido"]["lods"][0]["skin_ok"] is True, g9
    assert rel["aprovado"] is True, rel["gates"]

    neg_dir = tmp_path / "g6_neg"
    neg_dir.mkdir()
    aa_names: list[str] = list(perfil["rig"]["mapas"]["godot-humanoid-aa@1"])
    full_joints = [(bn, 0 if i > 0 else None, (0.1 * ((i % 5) - 2), 0.1 * (i % 7), 0.0), (0.1 * ((i % 5) - 2), 0.1 * (i % 7) + 0.1, 0.0)) for i, bn in enumerate(aa_names)]
    v_f, t_f, u_f, n_f = _box_mesh((0.0, 0.88, 0.0), (0.30, 0.88, 0.15), nx=4, ny=4, nz=3)
    assert len(v_f) >= 120
    core_non_empty = ("UpperArm.R", "LowerArm.L", "LowerArm.R", "UpperLeg.L", "UpperLeg.R", "LowerLeg.L", "LowerLeg.R")
    slot_map = {bn: i for i, bn in enumerate(aa_names)}
    w_f = [[(slot_map[core_non_empty[idx % len(core_non_empty)]], 1.0)] for idx in range(len(v_f))]
    (neg_dir / "hero_empty_arm.glb").write_bytes(_build_gltf_glb(v_f, t_f, u_f, n_f, joint_specs=full_joints, vert_weights=w_f))
    gltf_n, bin_n = qc.ler_glb_bin(neg_dir / "hero_empty_arm.glb")
    g6_neg = _avaliar_g6(gltf_n, bin_n, {"id": "hero.neg.g6", "tipo": "personagem_humanoide", "auto_rig": True, "esqueleto": "godot-humanoid-aa@1"}, perfil, qc.analisar(gltf_n, bin_n), {"esqueleto": "godot-humanoid-aa@1"}, {})
    assert g6_neg["status"] == "falhou" and g6_neg["codigo"] == "FORGE-E-QC" and "UpperArm.L" in g6_neg["medido"]["skin"]["ossos_membro_vazios"]


def test_qc_g15_g15b_apose_ref_positivo_negativo_e_path_traversal(tmp_path: Path) -> None:
    perfil = profiles.carregar("godot4-aa")

    def _write_concept(dst: Path) -> None:
        im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle([24, 16, 104, 112], fill=(180, 190, 210, 255))
        im.save(dst)

    vp, tp, up, np = _merge_boxes([((-0.65, 0.80, 0.0), (0.06, 0.14, 0.04), (2, 2, 2)), ((0.65, 0.80, 0.0), (0.06, 0.14, 0.04), (2, 2, 2))])
    paired_glb = _build_gltf_glb(vp, tp, up, np)
    vs, ts, us, ns = _box_mesh((0.0, 0.50, 0.0), (0.20, 0.24, 0.16), nx=3, ny=2, nz=2)
    assert len(ts) > 48
    solid_ref_glb = _build_gltf_glb(vs, ts, us, ns)

    pos_dir = tmp_path / "g15_pos"
    pos_dir.mkdir()
    (pos_dir / "luvas.glb").write_bytes(paired_glb)
    (pos_dir / "_g15_apose_ref.glb").write_bytes(solid_ref_glb)
    _write_concept(pos_dir / "concept.png")
    gltf_p, bin_p = qc.ler_glb_bin(pos_dir / "luvas.glb")
    info_p = qc.analisar(gltf_p, bin_p)
    item_p = {"id": "equip.luvas.01", "tipo": "prop_estatico", "rota": "i23d", "parte": "luvas", "smart_fit": {"ativo": True}}
    res_p = {"concept_png": "concept.png", "g15_apose_ref": "_g15_apose_ref.glb"}
    g15_pos = _avaliar_g15(gltf_p, bin_p, item_p, perfil, info_p, pos_dir, res_p)
    assert g15_pos["status"] == "ok" and g15_pos["medido"].get("comparado_em_apose") is True
    assert g15_pos["medido"]["volumetrico"]["aprovado"] is True and g15_pos["medido"]["volumetrico"].get("avaliado_em_apose") is True

    vt, tt, ut, nt = _box_mesh((0.0, 0.50, 0.0), (0.20, 0.24, 0.005), nx=3, ny=2, nz=2)
    neg_dir = tmp_path / "g15_thin_neg"
    neg_dir.mkdir()
    (neg_dir / "luvas.glb").write_bytes(paired_glb)
    (neg_dir / "_g15_apose_ref.glb").write_bytes(_build_gltf_glb(vt, tt, ut, nt))
    _write_concept(neg_dir / "concept.png")
    g15_thin = _avaliar_g15(gltf_p, bin_p, item_p, perfil, info_p, neg_dir, res_p)
    assert g15_thin["status"] == "falhou" and g15_thin["codigo"] == "FORGE-E-QC"
    assert g15_thin["medido"]["volumetrico"]["aprovado"] is False and "colapso_profundidade_z" in g15_thin["medido"]["volumetrico"]["motivos"]

    esc_root = tmp_path / "g15_traversal"
    asset_dir = esc_root / "sub"
    asset_dir.mkdir(parents=True)
    (esc_root / "escape.glb").write_bytes(solid_ref_glb)
    (asset_dir / "luvas.glb").write_bytes(paired_glb)
    _write_concept(asset_dir / "concept.png")
    for bad_ref in ("../escape.glb", str(esc_root / "escape.glb")):
        bad_res = {"concept_png": "concept.png", "g15_apose_ref": bad_ref}
        assert _resolver_apose_ref_g15(asset_dir, bad_res) is None
        g15_esc = _avaliar_g15(gltf_p, bin_p, item_p, perfil, info_p, asset_dir, bad_res)
        assert g15_esc["status"] == "falhou" and g15_esc["codigo"] == "FORGE-E-QC"


def test_qc_g16_armadura_parcial_skinned_nao_falha(tmp_path: Path) -> None:
    perfil = profiles.carregar("godot4-aa")
    pruned_joints = [
        ("Root", None, (0.0, 0.0, 0.0), (0.0, 0.10, 0.0)), ("Hips", 0, (0.0, 0.85, 0.0), (0.0, 0.95, 0.0)),
        ("UpperLeg.L", 1, (-0.15, 0.82, 0.0), (-0.17, 0.44, 0.0)), ("LowerLeg.L", 2, (-0.17, 0.44, 0.0), (-0.18, 0.08, 0.0)),
        ("Foot.L", 3, (-0.18, 0.08, 0.0), (-0.18, 0.02, -0.12)),
    ]
    v, t, u, n = _box_mesh((-0.17, 0.26, 0.0), (0.06, 0.16, 0.06), nx=2, ny=2, nz=2)
    w = [[(3, 1.0)] for _ in v]
    item = {"id": "equip.grevas.01", "auto_rig": False, "anexo": {"parte": "botas", "skinned": True}}
    g_st, b_st = qc.ler_glb_bin(_build_gltf_glb(v, t, u, n, joint_specs=pruned_joints, vert_weights=w))
    r_st = qc_deformacao.verificar_g16_deformacao(g_st, b_st, item, perfil, tmp_path, {}, {})
    assert r_st["id"] == "G16" and r_st["status"] == "ok" and r_st["medido"]["aplicavel"] is False
    g_an, b_an = qc.ler_glb_bin(_build_gltf_glb(v, t, u, n, joint_specs=pruned_joints, vert_weights=w, anim_clip=("walk", 3, 35.0)))
    r_an = qc_deformacao.verificar_g16_deformacao(g_an, b_an, {**item, "animacoes_base": ["walk"]}, perfil, tmp_path, {}, {})
    assert r_an["id"] == "G16" and r_an["status"] == "ok" and r_an["medido"]["aplicavel"] is True and float(r_an["medido"]["max_stretch"]) <= 1.25
