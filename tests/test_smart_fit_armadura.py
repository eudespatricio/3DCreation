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

from forge3d import post, profiles, qc, qc_deformacao, qc_geom, qc_uv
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


# ------------------------------------------------------------------ 2. Headless Blender armor placement, skinning & postprocess


_BLENDER_ARMOR_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector
sys.path.insert(0, __BLENDER_DIR__)
import autorig, postprocess, postprocess_repair, smart_fit, smart_fit_armadura, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))

def _shell_volumes_and_nm(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bmesh.ops.transform(bm, matrix=obj.matrix_world, verts=bm.verts)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    nm_edges = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    visited, vols = set(), []
    for f0 in bm.faces:
        if f0.index in visited: continue
        comp, stack = [f0], [f0]; visited.add(f0.index)
        while stack:
            fc = stack.pop()
            for v in fc.verts:
                for fn in v.link_faces:
                    if fn.index not in visited: visited.add(fn.index); comp.append(fn); stack.append(fn)
        pts = [v.co for f in comp for v in f.verts]
        c = sum(pts, Vector((0.0, 0.0, 0.0))) / max(len(pts), 1)
        vol = sum(vs[0].dot(vs[k].cross(vs[k + 1])) / 6.0 for f in comp for vs in [[v.co - c for v in f.verts]] for k in range(1, len(vs) - 1))
        vols.append(float(vol))
    bm.free()
    return vols, int(nm_edges)

def _add_tube_shell(bm, cx, cy, z0, z1, rix0, riy0, rix1, riy1, thick, n_seg=24, n_z=6):
    rings_in, rings_out = [], []
    for iz in range(n_z + 1):
        t = iz / float(n_z)
        z, rix, riy = z0 + (z1 - z0) * t, rix0 + (rix1 - rix0) * t, riy0 + (riy1 - riy0) * t
        ri, ro = [], []
        for ia in range(n_seg):
            ang = 2.0 * math.pi * ia / n_seg; ca, sa = math.cos(ang), math.sin(ang)
            ri.append(bm.verts.new((cx + rix * ca, cy + riy * sa, z)))
            ro.append(bm.verts.new((cx + (rix + thick) * ca, cy + (riy + thick) * sa, z)))
        rings_in.append(ri); rings_out.append(ro)
    for iz in range(n_z):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm.faces.new((rings_out[iz][ia], rings_out[iz][ib], rings_out[iz + 1][ib], rings_out[iz + 1][ia]))
            bm.faces.new((rings_in[iz][ib], rings_in[iz][ia], rings_in[iz + 1][ia], rings_in[iz + 1][ib]))
    for ia in range(n_seg):
        ib = (ia + 1) % n_seg
        bm.faces.new((rings_in[0][ia], rings_in[0][ib], rings_out[0][ib], rings_out[0][ia]))
        bm.faces.new((rings_out[-1][ia], rings_out[-1][ib], rings_in[-1][ib], rings_in[-1][ia]))

def _add_closed_boot_loft(bm, cx, z_min=0.0, z_max=0.30, n_seg=12):
    rings = []
    for z, yb, yf, hw in ((z_min, .055, -.175, .055), (z_min + .045, .055, -.170, .055), (z_min + .095, .055, -.095, .052),
                          (z_min + .145, .052, -.052, .050), (z_min + .220, .052, -.052, .052), (z_max, .055, -.055, .055)):
        yc, hy = 0.5 * (yb + yf), 0.5 * (yb - yf)
        rings.append([bm.verts.new((cx + hw * math.cos(2.0 * math.pi * (ia + 0.5) / n_seg), yc + hy * math.sin(2.0 * math.pi * (ia + 0.5) / n_seg), z)) for ia in range(n_seg)])
    for ir in range(len(rings) - 1):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm.faces.new((rings[ir][ia], rings[ir][ib], rings[ir + 1][ib], rings[ir + 1][ia]))
    for k in range((n_seg // 2) - 1):
        bm.faces.new((rings[0][k], rings[0][n_seg - 1 - k], rings[0][n_seg - 2 - k], rings[0][k + 1]))
        bm.faces.new((rings[-1][k], rings[-1][k + 1], rings[-1][n_seg - 2 - k], rings[-1][n_seg - 1 - k]))

def _make_piece_mesh(parte, with_uv_mat=False):
    bm = bmesh.new()
    if parte == "peitoral": _add_tube_shell(bm, 0.0, 0.0, -0.21, 0.21, 0.145, 0.095, 0.155, 0.100, 0.022, 28, 6)
    elif parte == "calcas":
        _add_tube_shell(bm, 0.0, 0.0, 0.15, 0.36, 0.148, 0.095, 0.155, 0.098, 0.022, 24, 4)
        _add_tube_shell(bm, -0.095, 0.0, -0.36, 0.13, 0.056, 0.056, 0.062, 0.062, 0.020, 20, 6)
        _add_tube_shell(bm, 0.095, 0.0, -0.36, 0.13, 0.056, 0.056, 0.062, 0.062, 0.020, 20, 6)
    elif parte == "botas":
        _add_closed_boot_loft(bm, -0.11); _add_closed_boot_loft(bm, 0.11)
    elif parte == "luvas":
        _add_tube_shell(bm, -0.12, 0.0, 0.0, 0.34, 0.044, 0.040, 0.036, 0.032, 0.016, 20, 6)
        _add_tube_shell(bm, 0.12, 0.0, 0.0, 0.34, 0.044, 0.040, 0.036, 0.032, 0.016, 20, 6)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(f"Peca_{parte}"); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(f"Peca_{parte}", me); bpy.context.collection.objects.link(obj)
    if with_uv_mat:
        bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True); bpy.context.view_layer.objects.active = obj
        me.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
        mat = bpy.data.materials.new(f"{parte}_Mat"); mat.use_nodes = True
        img = bpy.data.images.new(f"{parte}_Tex", width=64, height=64); img.pixels[:] = [0.45, 0.50, 0.58, 1.0] * (64 * 64)
        tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
        mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
        me.materials.append(mat)
    return obj

def _build_corpo_humanoide_glb(glb_path, *, with_uv_seams=False):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]: v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y"); mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]: v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.34,.20,.18)), ((0,0,1.05),(.30,.18,.16)), ((0,0,1.27),(.36,.21,.30)), ((0,0,1.48),(.10,.10,.12)), ((0,0,1.63),(.20,.22,.24))): box(c, sz)
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        seg((s*.13,0,.88),(s*.17,0,.45),.12,.12); seg((s*.17,0,.47),(s*.20,0,.06),.10,.10); box((s*.20,.075,.045),(.10,.24,.09))
        sh = Vector((s*.21,0,1.38)); d_arm = Vector((s*math.sin(aa),0,-math.cos(aa))); el = sh+d_arm*.28; wr = el+d_arm*.26; tip = wr+d_arm*.16
        seg(sh,el,.095,.095); seg(el,wr,.085,.085); seg(wr,tip,.075,.045)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBase", me); bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.032
    bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update()
    if with_uv_seams:
        corpo.data.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    return {"ossos": [b.name for b in rig.data.bones], "upper_leg_l_x": float(rig.data.bones["UpperLeg.L"].head_local.x), "foot_l_x": float(rig.data.bones["Foot.L"].head_local.x)}

def _inspect_part(parte, folga_m, corpo_glb):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_piece_mesh(parte, with_uv_mat=(parte == "botas"))
    res_sf = smart_fit.aplicar_smart_fit_job(peca, {"parte": parte, "smart_fit": {"ativo": True, "parte": parte, "folga_m": folga_m, "corpo_glb": corpo_glb, "skinned": True}})
    corpo_obj, corpo_rig, _ = smart_fit_contato._importar_corpo_glb(corpo_glb); bpy.context.view_layer.update()
    bvh, bm_c = smart_fit_armadura._bvh_mundo(corpo_obj)
    try:
        c_pts = [corpo_obj.matrix_world @ v.co for v in corpo_obj.data.vertices]; c_min_z = min(p.z for p in c_pts)
        cx, cy = 0.5 * (min(p.x for p in c_pts) + max(p.x for p in c_pts)), 0.5 * (min(p.y for p in c_pts) + max(p.y for p in c_pts))
        mw = peca.matrix_world; pts_w = [mw @ v.co for v in peca.data.vertices]; sds = []
        for pw in pts_w:
            loc, norm, _f, _d = bvh.find_nearest(pw)
            if loc is not None and norm is not None: sds.append(float((pw - loc).dot(norm)))
    finally:
        bm_c.free()
    vols, nm_edges = _shell_volumes_and_nm(peca); rig_fit = peca.parent; vgn = {vg.index: vg.name for vg in peca.vertex_groups}
    max_sum_err, non_root_count, forbidden_peitoral, lr_leaks, left_cnt, right_cnt = 0.0, 0, 0, 0, 0, 0
    for v in peca.data.vertices:
        ws = [(vgn[g.group], float(g.weight)) for g in v.groups if g.group in vgn and g.weight > 1e-6]
        if ws: max_sum_err = max(max_sum_err, abs(sum(w for _, w in ws) - 1.0))
        if any(bn not in ("Root", "HumanoidRootPart") for bn, _ in ws): non_root_count += 1
        if parte == "peitoral":
            if any(bn.startswith(("UpperArm.", "LowerArm.", "Hand.", "UpperLeg.", "LowerLeg.", "Foot.")) for bn, _ in ws): forbidden_peitoral += 1
        else:
            vx = float((mw @ v.co).x)
            if vx < cx - 0.02: left_cnt += 1; lr_leaks += int(any(bn.endswith(".R") or bn.startswith("Right") for bn, _ in ws))
            elif vx > cx + 0.02: right_cnt += 1; lr_leaks += int(any(bn.endswith(".L") or bn.startswith("Left") for bn, _ in ws))
    extra, bones, mr = {}, corpo_rig.data.bones, corpo_rig.matrix_world
    if parte == "peitoral":
        xs, ys, zs = [p.x for p in pts_w], [p.y for p in pts_w], [p.z for p in pts_w]
        extra = {"wraps_xy": min(xs)<cx<max(xs) and min(ys)<cy<max(ys), "max_abs_x": max(abs(x-cx) for x in xs),
                 "lower_arm_x": min(abs(float((mr@bones["LowerArm.L"].head_local).x)-cx), abs(float((mr@bones["LowerArm.R"].head_local).x)-cx)),
                 "z_min": min(zs), "z_max": max(zs), "hip_z": float((mr@bones["Hips"].head_local).z), "neck_z": float((mr@bones["Neck"].tail_local).z)}
    elif parte == "calcas":
        hip_z = float((mr@bones["Hips"].head_local).z); zc = hip_z - 0.05
        l_xs, r_xs = [p.x for p in pts_w if p.z < zc and p.x < cx], [p.x for p in pts_w if p.z < zc and p.x > cx]
        lb = 0.25*sum(float((mr@bones[b].head_local).x+(mr@bones[b].tail_local).x) for b in ("UpperLeg.L","LowerLeg.L"))
        rb = 0.25*sum(float((mr@bones[b].head_local).x+(mr@bones[b].tail_local).x) for b in ("UpperLeg.R","LowerLeg.R"))
        extra = {"z_max": max(p.z for p in pts_w), "hip_z": hip_z, "l_err": abs(sum(l_xs)/len(l_xs)-lb), "r_err": abs(sum(r_xs)/len(r_xs)-rb)}
    elif parte == "botas":
        sides = {}
        for side, pred in (("L", lambda p: p.x < cx), ("R", lambda p: p.x > cx)):
            sp = [p for p in pts_w if pred(p)]; pz0, pz1 = min(p.z for p in sp), max(p.z for p in sp); ph = max(pz1-pz0, 1e-4)
            ly, hy = [p.y for p in sp if p.z <= pz0+0.30*ph], [p.y for p in sp if p.z >= pz0+0.70*ph]
            sides[side] = {"n": len(sp), "min_z": pz0, "low_mean_y": sum(ly)/len(ly), "high_mean_y": sum(hy)/len(hy)}
        extra = {"sides": sides, "c_min_z": c_min_z}
    elif parte == "luvas":
        arms = {}
        for side, pred in (("L", lambda p: p.x < cx), ("R", lambda p: p.x > cx)):
            sp = [p for p in pts_w if pred(p)]; la, m3 = bones[f"LowerArm.{side}"], bones[f"Middle3.{side}"]
            p_cuff, p_tip = (mr@la.head_local).lerp(mr@la.tail_local, 0.30), mr@m3.tail_local
            u_exp = (p_tip - p_cuff).normalized(); projs = [(p-p_cuff).dot(u_exp) for p in sp]
            lo_p = [p for p, pr in zip(sp, projs) if pr <= min(projs)+0.15*(max(projs)-min(projs))]
            hi_p = [p for p, pr in zip(sp, projs) if pr >= max(projs)-0.15*(max(projs)-min(projs))]
            c_lo, c_hi = sum(lo_p, Vector((0,0,0)))/len(lo_p), sum(hi_p, Vector((0,0,0)))/len(hi_p)
            u_fit = (c_hi-c_lo).normalized(); ey = (Vector((0,1,0))-u_fit*u_fit.y).normalized(); ex = ey.cross(u_fit).normalized()
            arms[side] = {"dot_axis": float(u_fit.dot(u_exp)), "cuff_near_arm": (c_lo-p_cuff).length < (c_lo-p_tip).length,
                          "tip_dist": float((c_hi-p_tip).length), "det": float(Matrix((ex,ey,u_fit)).transposed().determinant())}
        extra = {"arms": arms}
    return {"sf": res_sf, "vols": vols, "nm_edges": nm_edges, "min_sd": min(sds) if sds else -999.0,
            "max_sum_err": max_sum_err, "non_root_count": non_root_count, "vert_count": len(peca.data.vertices),
            "forbidden_peitoral": forbidden_peitoral, "lr_leaks": lr_leaks, "left_cnt": left_cnt, "right_cnt": right_cnt,
            "pruned_bones": sorted(b.name for b in rig_fit.data.bones) if rig_fit else [], **extra}

def _run_postprocess_pipeline():
    bpy.ops.wm.read_factory_settings(use_empty=True); botas = _make_piece_mesh("botas", with_uv_mat=True)
    bruto_dir, saida_dir = Path(CFG["post_bruto_dir"]), Path(CFG["post_saida_dir"])
    postprocess.exportar(str(bruto_dir / "botas_brutas.glb"), [botas], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    (bruto_dir / "bruto.json").write_text(json.dumps({"schema": "forge3d/bruto-arquivo@1", "arquivo": "botas_brutas.glb", "armadura_modular": True}), encoding="utf-8")
    return postprocess.processar({"bruto_dir": str(bruto_dir), "bruto_arquivo": "bruto.json", "saida_dir": str(saida_dir),
                                  "nome_base": "equip.botas.pipe", "nome_arquivo": "equip.botas.pipe.glb", "perfil": CFG["perfil"], "item": CFG["item_pipe"]})

corpo_glb, corpo_uv_glb = CFG["corpo_glb"], CFG["corpo_uv_glb"]
corpo_meta = _build_corpo_humanoide_glb(corpo_glb, with_uv_seams=False)
_build_corpo_humanoide_glb(corpo_uv_glb, with_uv_seams=True)
partes_res = {p: _inspect_part(p, fl, corpo_glb) for p, fl in (("peitoral", .010), ("calcas", .009), ("botas", .008), ("luvas", .007))}
uv_seamed = {p: _inspect_part(p, fl, corpo_uv_glb) for p, fl in (("peitoral", .010), ("calcas", .009), ("botas", .008), ("luvas", .007))}
Path(sys.argv[-1]).write_text(json.dumps({"corpo": corpo_meta, "partes": partes_res, "uv_seamed": uv_seamed, "pipe": _run_postprocess_pipeline()}), encoding="utf-8")
'''


@pytest.fixture(scope="module")
def _armor_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    work = tmp_path_factory.mktemp("smart_fit_armadura_blender")
    bruto_dir, saida_dir = work / "post_bruto", work / "post_saida"
    bruto_dir.mkdir()
    saida_dir.mkdir()
    corpo_glb, corpo_uv_glb = work / "corpo_aa56.glb", work / "corpo_aa56_uv.glb"
    perfil = profiles.carregar("godot4-aa")
    item_pipe = {
        "id": "equip.botas.pipe", "tipo": "prop_estatico", "parte": "botas", "rota": "i23d",
        "altura_metros": 1.75, "pivot": "base", "limite_triangulos": 8000, "colisao": "none",
        "lod": [100, 50], "esqueleto": "godot-humanoid-aa@1", "anexo": {"parte": "botas", "skinned": True},
        "smart_fit": {"ativo": True, "parte": "botas", "skinned": True, "corpo_glb": str(corpo_glb)},
    }
    cfg_path = work / "cfg.json"
    cfg_path.write_text(json.dumps({
        "corpo_glb": str(corpo_glb), "corpo_uv_glb": str(corpo_uv_glb),
        "post_bruto_dir": str(bruto_dir), "post_saida_dir": str(saida_dir), "perfil": perfil, "item_pipe": item_pipe,
    }), encoding="utf-8")
    script = _BLENDER_ARMOR_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(work, script, tag="armadura_bundle")
    data["_saida_dir"], data["_item_pipe"], data["_perfil"] = str(saida_dir), item_pipe, perfil
    return data


@pytest.mark.blender
def test_blender_armor_placement_4_partes_anatomicas(_armor_bundle: dict[str, Any]) -> None:
    corpo = _armor_bundle["corpo"]
    assert len(corpo["ossos"]) == 56 and "Middle3.L" in corpo["ossos"] and "Toe.R" in corpo["ossos"]
    assert abs(corpo["foot_l_x"]) > abs(corpo["upper_leg_l_x"])
    partes = _armor_bundle["partes"]

    pei = partes["peitoral"]
    assert pei["sf"]["aplicado"] is True and "posicionar_peitoral" in pei["sf"]["operacoes"]
    assert pei["nm_edges"] == 0 and len(pei["vols"]) >= 1 and all(v > 0.0 for v in pei["vols"])
    assert pei["wraps_xy"] is True and pei["max_abs_x"] < pei["lower_arm_x"]
    assert pei["z_min"] >= pei["hip_z"] - 0.14 and pei["z_max"] <= pei["neck_z"] + 0.08 and pei["min_sd"] >= 0.008

    cal = partes["calcas"]
    assert cal["sf"]["aplicado"] is True and "posicionar_calcas" in cal["sf"]["operacoes"]
    assert cal["nm_edges"] == 0 and len(cal["vols"]) == 3 and all(v > 0.0 for v in cal["vols"])
    assert cal["z_max"] >= cal["hip_z"] and cal["l_err"] <= 0.045 and cal["r_err"] <= 0.045 and cal["min_sd"] >= 0.007

    bot = partes["botas"]
    assert bot["sf"]["aplicado"] is True and bot["sf"]["posicionar_botas"]["rotacionados_180"] == 2
    assert bot["nm_edges"] == 0 and len(bot["vols"]) == 2 and all(v > 0.0 for v in bot["vols"])
    for side in ("L", "R"):
        st = bot["sides"][side]
        assert st["n"] > 0 and st["low_mean_y"] > st["high_mean_y"] + 0.01 and st["min_z"] >= max(-1e-4, bot["c_min_z"] - 1e-4)
    assert bot["min_sd"] >= 0.006

    luv = partes["luvas"]
    assert luv["sf"]["aplicado"] is True and "posicionar_luvas" in luv["sf"]["operacoes"]
    assert luv["nm_edges"] == 0 and len(luv["vols"]) == 2 and all(v > 0.0 for v in luv["vols"])
    for side in ("L", "R"):
        arm = luv["arms"][side]
        assert arm["det"] > 0.0 and arm["dot_axis"] >= 0.92 and arm["cuff_near_arm"] is True and arm["tip_dist"] <= 0.08
    assert luv["min_sd"] >= 0.005


@pytest.mark.blender
def test_blender_cross_asset_skinning_isolation_4_partes(_armor_bundle: dict[str, Any]) -> None:
    partes = _armor_bundle["partes"]
    for nome, p in partes.items():
        assert p["sf"]["transferir_pesos"]["aplicado"] is True and p["max_sum_err"] <= 1e-4 and p["non_root_count"] == p["vert_count"] > 0, nome
    pei = partes["peitoral"]
    assert pei["forbidden_peitoral"] == 0
    assert not any(bn.startswith(("UpperArm.", "LowerArm.", "Hand.", "UpperLeg.", "LowerLeg.", "Foot.")) for bn in pei["pruned_bones"])
    for nome in ("calcas", "botas", "luvas"):
        assert partes[nome]["left_cnt"] > 0 and partes[nome]["right_cnt"] > 0 and partes[nome]["lr_leaks"] == 0, nome


@pytest.mark.blender
def test_blender_postprocess_pipeline_g15_apose_ref_escala_preservada_e_qc(_armor_bundle: dict[str, Any]) -> None:
    res_pipe = _armor_bundle["pipe"]
    saida_dir, item_pipe, perfil = Path(_armor_bundle["_saida_dir"]), _armor_bundle["_item_pipe"], _armor_bundle["_perfil"]
    assert res_pipe["ok"] is True and res_pipe["medidas"]["escala_preservada"] is True
    assert res_pipe["medidas"]["esqueleto"] == "godot-humanoid-aa@1" and res_pipe["g15_apose_ref"] == "_g15_apose_ref.glb"

    apose_ref, final_glb = saida_dir / "_g15_apose_ref.glb", saida_dir / "equip.botas.pipe.glb"
    assert apose_ref.is_file() and final_glb.is_file()

    g_ref, b_ref = qc.ler_glb_bin(apose_ref)
    pos_ref, _ = qc.malha(g_ref, b_ref)
    my0, my1 = min(p[1] for p in pos_ref), max(p[1] for p in pos_ref)
    lz_ref = [p[2] for p in pos_ref if p[1] <= my0 + 0.30 * (my1 - my0)]
    hz_ref = [p[2] for p in pos_ref if p[1] >= my0 + 0.70 * (my1 - my0)]
    assert qc.analisar(g_ref, b_ref)["ossos"] == 0 and (sum(lz_ref) / len(lz_ref)) > (sum(hz_ref) / len(hz_ref))

    g_fin, b_fin = qc.ler_glb_bin(final_glb)
    pos_fin, _ = qc.malha(g_fin, b_fin)
    fy0, fy1 = min(p[1] for p in pos_fin), max(p[1] for p in pos_fin)
    lz_fin = [p[2] for p in pos_fin if p[1] <= fy0 + 0.30 * (fy1 - fy0)]
    hz_fin = [p[2] for p in pos_fin if p[1] >= fy0 + 0.70 * (fy1 - fy0)]
    assert qc.analisar(g_fin, b_fin)["ossos"] > 0 and (sum(lz_fin) / len(lz_fin)) < (sum(hz_fin) / len(hz_fin))

    rel = qc.verificar(item_pipe, perfil, saida_dir, {**res_pipe, "licenca": {"modelo": "MIT", "uso_comercial": True}})
    gates = {g["id"]: g for g in rel["gates"]}
    for gid in ("G1", "G2", "G3", "G4", "G5", "G6", "G9", "G16"):
        assert gates[gid]["status"] == "ok", (gid, gates[gid])
    assert rel["aprovado"] is True, rel["gates"]


@pytest.mark.blender
def test_blender_smart_fit_corpo_glb_com_costura_uv_preserva_clearance(_armor_bundle: dict[str, Any]) -> None:
    """Real-world textured corpo_glb exports split vertices on UV seams; BVH push must preserve outward clearance."""
    uv_partes = _armor_bundle["uv_seamed"]
    for parte, folga in (("peitoral", 0.010), ("calcas", 0.009), ("botas", 0.008), ("luvas", 0.007)):
        assert uv_partes[parte]["min_sd"] >= folga - 0.002, (parte, uv_partes[parte]["min_sd"])


_BLENDER_CUIRASS_CAPE_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector
sys.path.insert(0, __BLENDER_DIR__)
import autorig, postprocess, postprocess_repair, smart_fit_armadura, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))

def _build_corpo_with_back_hair_glb(glb_path):
    bpy.ops.wm.read_factory_settings(use_empty=True); bm = bmesh.new()
    def _box(c, sz):
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = Vector((v.co.x * sz[0] + c[0], v.co.y * sz[1] + c[1], v.co.z * sz[2] + c[2]))
    def _seg(p0, p1, w, d):
        p0, p1 = Vector(p0), Vector(p1); q = (p1 - p0).normalized().to_track_quat("Z", "Y"); mid, ln = (p0 + p1) * 0.5, (p1 - p0).length
        for v in bmesh.ops.create_cube(bm, size=1.0)["verts"]:
            v.co = q @ Vector((v.co.x * w, v.co.y * d, v.co.z * ln)) + mid
    for c, sz in (((0,0,.90),(.34,.20,.18)), ((0,0,1.05),(.30,.18,.16)), ((0,0,1.27),(.36,.21,.30)), ((0,0,1.48),(.10,.10,.12)), ((0,0,1.63),(.20,.22,.24))):
        _box(c, sz)
    for v in bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)["verts"]:
        v.co = Vector((v.co.x * 0.11, v.co.y * 0.055 - 0.15, v.co.z * 0.15 + 1.38))
    aa = math.radians(45.0)
    for s in (1.0, -1.0):
        _seg((s*.13,0,.88),(s*.17,0,.45),.12,.12); _seg((s*.17,0,.47),(s*.20,0,.06),.10,.10); _box((s*.20,.075,.045),(.10,.24,.09))
        sh = Vector((s*.21,0,1.38)); d_arm = Vector((s*math.sin(aa),0,-math.cos(aa))); el = sh+d_arm*.28; wr = el+d_arm*.26; tip = wr+d_arm*.16
        _seg(sh,el,.095,.095); _seg(el,wr,.085,.085); _seg(wr,tip,.075,.045)
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("CorpoBase", me); bpy.context.collection.objects.link(corpo)
    bpy.context.view_layer.objects.active = corpo; corpo.select_set(True)
    mod = corpo.modifiers.new("VoxelWeld", "REMESH"); mod.mode = "VOXEL"; mod.voxel_size = 0.028
    bpy.ops.object.modifier_apply(modifier=mod.name); postprocess_repair.reparar_malha(corpo)
    bm_d = bmesh.new(); bm_d.from_mesh(corpo.data)
    back_edges = [e for e in bm_d.edges if all(v.co.y < -0.10 and 1.18 <= v.co.z <= 1.54 for v in e.verts)]
    bmesh.ops.subdivide_edges(bm_d, edges=back_edges, cuts=2, use_grid_fill=True)
    bmesh.ops.triangulate(bm_d, faces=list(bm_d.faces)); bm_d.to_mesh(corpo.data); bm_d.free()
    back_dense_verts = sum(1 for v in corpo.data.vertices if v.co.y < -0.10 and 1.18 <= v.co.z <= 1.54)
    for p in corpo.data.polygons: p.use_smooth = True
    corpo.data.update()
    rig, _ = autorig.auto_rigar_humanoide(corpo, "godot-humanoid-aa@1", postprocess.criar_armadura)
    bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True); corpo.select_set(True)
    postprocess.exportar(glb_path, [rig, corpo], com_rig=True, com_animacao=False, export_tangents=False, export_image_format="NONE")
    return {"ossos": [b.name for b in rig.data.bones], "back_dense_verts": back_dense_verts}

def _make_cuirass_textured(nome, scale_xyz, offset_xyz):
    bm_c = bmesh.new()
    n_seg, n_z, rings_in, rings_out = 28, 8, [], []
    for iz in range(n_z + 1):
        t = iz / float(n_z); z = -0.21 + 0.42 * t
        if t > 0.72:
            u = (t - 0.72) / 0.28
            rix, riy = 0.155 * (1.0 - u) + 0.085 * u, 0.100 * (1.0 - u) + 0.072 * u
        else:
            rix, riy = 0.145 + 0.010 * t, 0.095 + 0.005 * t
        ri, ro = [], []
        for ia in range(n_seg):
            ang = 2.0 * math.pi * ia / n_seg; ca, sa = math.cos(ang), math.sin(ang)
            ri.append(bm_c.verts.new((rix * ca, riy * sa, z)))
            ro.append(bm_c.verts.new(((rix + 0.018) * ca, (riy + 0.030) * sa, z)))
        rings_in.append(ri); rings_out.append(ro)
    for iz in range(n_z):
        for ia in range(n_seg):
            ib = (ia + 1) % n_seg
            bm_c.faces.new((rings_out[iz][ia], rings_out[iz][ib], rings_out[iz + 1][ib], rings_out[iz + 1][ia]))
            bm_c.faces.new((rings_in[iz][ib], rings_in[iz][ia], rings_in[iz + 1][ia], rings_in[iz + 1][ib]))
    for ia in range(n_seg):
        ib = (ia + 1) % n_seg
        bm_c.faces.new((rings_in[0][ia], rings_in[0][ib], rings_out[0][ib], rings_out[0][ia]))
        bm_c.faces.new((rings_out[-1][ia], rings_out[-1][ib], rings_in[-1][ib], rings_in[-1][ia]))
    bmesh.ops.recalc_face_normals(bm_c, faces=list(bm_c.faces))
    me_c = bpy.data.meshes.new(nome); bm_c.to_mesh(me_c); bm_c.free()
    obj_c = bpy.data.objects.new(nome, me_c); bpy.context.collection.objects.link(obj_c)
    obj_c.scale = scale_xyz; obj_c.location = offset_xyz
    bpy.ops.object.select_all(action="DESELECT"); obj_c.select_set(True); bpy.context.view_layer.objects.active = obj_c
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me_c.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.03); bpy.ops.object.mode_set(mode="OBJECT")
    mat = bpy.data.materials.new(nome + "_Mat"); mat.use_nodes = True
    img = bpy.data.images.new(nome + "_Tex", width=64, height=64); img.pixels[:] = [0.45, 0.50, 0.58, 1.0] * (64 * 64)
    tx = mat.node_tree.nodes.new("ShaderNodeTexImage"); tx.image = img
    mat.node_tree.links.new(tx.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    me_c.materials.append(mat)
    return obj_c

corpo_meta = _build_corpo_with_back_hair_glb(CFG["corpo_glb"])
cases = {}
for tag, sc, off, out_glb in CFG["cases"]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    peca = _make_cuirass_textured("Peitoral_" + tag, sc, off)
    corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
    bpy.context.view_layer.update()
    res = smart_fit_armadura.posicionar_peitoral_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=0.010)
    bvh, bm_c = smart_fit_armadura._bvh_mundo(corpo_obj)
    try:
        pts_w = [peca.matrix_world @ v.co for v in peca.data.vertices]
        sds = [float((pw - loc).dot(norm)) for pw in pts_w for loc, norm, _f, _d in [bvh.find_nearest(pw)] if loc is not None and norm is not None]
    finally:
        bm_c.free()
    c_zs = [(corpo_obj.matrix_world @ v.co).z for v in corpo_obj.data.vertices]
    mr = rig_obj.matrix_world
    zs = [p.z for p in pts_w]
    postprocess.exportar(out_glb, [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
    cases[tag] = {
        "res": res, "min_sd": min(sds), "z_min": min(zs), "z_max": max(zs),
        "hip_z": float((mr @ rig_obj.data.bones["Hips"].head_local).z),
        "neck_head_z": float((mr @ rig_obj.data.bones["Neck"].head_local).z),
        "s_corpo": max(c_zs) - min(c_zs), "glb": out_glb,
    }
Path(sys.argv[-1]).write_text(json.dumps({"corpo": corpo_meta, "cases": cases}), encoding="utf-8")
'''


@pytest.mark.blender
def test_blender_cuirass_smart_fit_with_back_hair_cluster_and_uv_density(tmp_path: Path) -> None:
    corpo_glb = tmp_path / "corpo_cape_aa56.glb"
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({
        "corpo_glb": str(corpo_glb),
        "cases": [
            ["oversized", [1.30, 1.30, 1.25], [0.05, -0.04, 0.18], str(tmp_path / "cuirass_over.glb")],
            ["undersized", [0.85, 0.85, 0.85], [-0.03, 0.03, -0.06], str(tmp_path / "cuirass_under.glb")],
        ],
    }), encoding="utf-8")
    script = _BLENDER_CUIRASS_CAPE_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(tmp_path, script, tag="cuirass_cape")

    ossos = set(data["corpo"]["ossos"])
    assert len(data["corpo"]["ossos"]) == 56 and data["corpo"]["back_dense_verts"] >= 1000
    assert {"Hips", "Spine", "Chest", "Neck", "Head", "Shoulder.L", "Shoulder.R", "UpperArm.L", "UpperArm.R"} <= ossos
    g_body, b_body = qc.ler_glb_bin(corpo_glb)
    topo_body = qc_geom.topologia(g_body, b_body)
    assert topo_body["nao_manifold"] == 0 and topo_body["invertidas"] == 0

    for tag, m in data["cases"].items():
        assert m["res"]["aplicado"] is True, tag
        assert m["z_max"] >= m["neck_head_z"] - 0.005, (tag, m["z_max"], m["neck_head_z"])
        assert m["z_min"] >= m["hip_z"] - 0.03 * m["s_corpo"], (tag, m["z_min"], m["hip_z"], m["s_corpo"])
        assert m["min_sd"] >= 0.008, (tag, m["min_sd"])

        g_p, b_p = qc.ler_glb_bin(Path(m["glb"]))
        pos_p, _ = qc.malha(g_p, b_p)
        assert abs(min(p[1] for p in pos_p) - m["z_min"]) <= 1e-3 and abs(max(p[1] for p in pos_p) - m["z_max"]) <= 1e-3
        topo_p = qc_geom.topologia(g_p, b_p)
        assert topo_p["nao_manifold"] == 0 and topo_p["invertidas"] == 0, (tag, topo_p)
        uv_p = qc_uv._uv_status(g_p, b_p)
        assert uv_p["total_uv"] > 0 and uv_p["densidade_extrema"] == 0 and uv_p["uv_colapsada"] == 0 and uv_p["fora_intervalo"] == 0, (tag, uv_p)


_BLENDER_CUIRASS_GENUS3_SCRIPT = r'''
import json, math, sys
from pathlib import Path
import bmesh, bpy
sys.path.insert(0, __BLENDER_DIR__)
import postprocess, smart_fit_contato

CFG = json.loads(Path(__CFG_PATH__).read_text(encoding="utf-8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()
n_seg, n_z, thick = 24, 10, 0.024
holes = {(i % n_seg, j) for ic in (0, 12) for i in (ic - 1, ic, ic + 1) for j in (5, 6, 7)}
vi, vo = {}, {}
for i in range(n_seg):
    for j in range(n_z + 1):
        fi, fj = float(i), float(j)
        for ic in (0, 12):
            di = ((i - (ic + 0.5) + n_seg / 2.0) % n_seg) - n_seg / 2.0
            dj = j - 6.5
            if abs(abs(di) - 1.5) < 1e-6 and abs(abs(dj) - 1.5) < 1e-6:
                fi -= 0.38 if di > 0 else -0.38
                fj -= 0.38 if dj > 0 else -0.38
        t = fj / float(n_z)
        z = -0.24 + 0.48 * t
        ang = 2.0 * math.pi * fi / float(n_seg)
        taper = 0.0 if t <= 0.72 else (t - 0.72) / 0.28
        rix, riy = 0.155 * (1.0 - 0.24 * taper), 0.105 * (1.0 - 0.20 * taper)
        ca, sa = math.cos(ang), math.sin(ang)
        vi[(i, j)] = bm.verts.new((rix * ca, riy * sa, z))
        vo[(i, j)] = bm.verts.new(((rix + thick) * ca, (riy + thick) * sa, z))
for i in range(n_seg):
    i1 = (i + 1) % n_seg
    im = (i - 1) % n_seg
    for j in range(n_z):
        if (i, j) in holes:
            continue
        c00, c10, c11, c01 = (i, j), (i1, j), (i1, j + 1), (i, j + 1)
        bm.faces.new((vo[c00], vo[c10], vo[c11], vo[c01]))
        bm.faces.new((vi[c00], vi[c01], vi[c11], vi[c10]))
        edges_adj = (
            (c00, c10, j == 0 or (i, j - 1) in holes),
            (c10, c11, (i1, j) in holes),
            (c11, c01, j + 1 == n_z or (i, j + 1) in holes),
            (c01, c00, (im, j) in holes),
        )
        for a, b, is_bnd in edges_adj:
            if is_bnd:
                bm.faces.new((vi[a], vi[b], vo[b], vo[a]))
bmesh.ops.triangulate(bm, faces=list(bm.faces))
bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
bm.normal_update()
me = bpy.data.meshes.new("CuirassGenus3")
bm.to_mesh(me)
bm.free()
for p in me.polygons:
    p.use_smooth = True
me.update()
obj = bpy.data.objects.new("CuirassGenus3", me)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
postprocess.exportar(CFG["ini_glb"], [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
res = smart_fit_contato._limpar_topologia_smart_fit(obj)
postprocess.exportar(CFG["pos_glb"], [obj], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="NONE")
Path(sys.argv[-1]).write_text(json.dumps({"res": res}), encoding="utf-8")
'''


@pytest.mark.blender
def test_blender_limpar_topologia_smart_fit_genus3_inverted_hollow_cuirass(tmp_path: Path) -> None:
    ini_glb, pos_glb = tmp_path / "cuirass_g3_ini.glb", tmp_path / "cuirass_g3_pos.glb"
    cfg_path = tmp_path / "cfg_g3.json"
    cfg_path.write_text(json.dumps({"ini_glb": str(ini_glb), "pos_glb": str(pos_glb)}), encoding="utf-8")
    script = _BLENDER_CUIRASS_GENUS3_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    _rodar_blender_script(tmp_path, script, tag="cuirass_g3")

    g_ini, b_ini = qc.ler_glb_bin(ini_glb)
    topo_ini = qc_geom.topologia(g_ini, b_ini)
    assert topo_ini["nao_manifold"] == 0, topo_ini
    assert topo_ini["bordas_abertas"] == 0 and topo_ini["boundary_loops"] == 0, topo_ini
    assert topo_ini["invertidas"] >= 1 and topo_ini["volume_total"] < 0.0, topo_ini
    assert topo_ini["genus"] >= 2, topo_ini

    g_pos, b_pos = qc.ler_glb_bin(pos_glb)
    topo_pos = qc_geom.topologia(g_pos, b_pos)
    assert topo_pos["nao_manifold"] == 0, topo_pos
    assert topo_pos["invertidas"] == 0, topo_pos
    assert topo_pos["volume_total"] > 0.0, topo_pos
    assert topo_pos["genus"] >= 2, topo_pos


@pytest.mark.blender
def test_smart_fit_peitoral_normalizes_post_fit_uv_density(tmp_path: Path) -> None:
    corpo_glb, pre_glb, post_glb = tmp_path / "corpo.glb", tmp_path / "pre.glb", tmp_path / "post.glb"
    cfg_path = tmp_path / "cfg_uv.json"
    cfg_path.write_text(json.dumps({"corpo_glb": str(corpo_glb), "pre_glb": str(pre_glb), "post_glb": str(post_glb)}), encoding="utf-8")
    prefix = _BLENDER_CUIRASS_CAPE_SCRIPT.split("corpo_meta =", 1)[0]
    tail = """
_build_corpo_with_back_hair_glb(CFG["corpo_glb"])
bpy.ops.wm.read_factory_settings(use_empty=True)
peca = _make_cuirass_textured("Peitoral_UVOutlier", [1.0, 1.0, 1.0], [0.0, 0.0, 0.0])
bm = bmesh.new(); bm.from_mesh(peca.data); bmesh.ops.triangulate(bm, faces=list(bm.faces))
uv_lay = bm.loops.layers.uv.active
for i, f in enumerate(bm.faces):
    for j, lp in enumerate(f.loops):
        if i < 2:
            lp[uv_lay].uv = ((0.90, 0.90), (0.9002, 0.90), (0.90, 0.9002))[j % 3]
        else:
            uv = lp[uv_lay].uv
            lp[uv_lay].uv = (0.06 + 0.58 * float(uv.x), 0.06 + 0.58 * float(uv.y))
bm.to_mesh(peca.data); bm.free(); peca.data.update()
postprocess.exportar(CFG["pre_glb"], [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
corpo_obj, rig_obj, _ = smart_fit_contato._importar_corpo_glb(CFG["corpo_glb"])
bpy.context.view_layer.update()
res = smart_fit_armadura.posicionar_peitoral_anatomico(peca, corpo_obj, rig_obj=rig_obj, folga_m=0.005)
postprocess.exportar(CFG["post_glb"], [peca], com_rig=False, com_animacao=False, export_tangents=False, export_image_format="AUTO")
Path(sys.argv[-1]).write_text(json.dumps({"res": res}), encoding="utf-8")
"""
    script = (prefix + tail).replace("__BLENDER_DIR__", repr(str(BLENDER_DIR))).replace("__CFG_PATH__", repr(str(cfg_path)))
    data = _rodar_blender_script(tmp_path, script, tag="peitoral_uv_norm")
    assert data["res"]["aplicado"] is True
    pre_uv = qc_uv._uv_status(*qc.ler_glb_bin(pre_glb))
    assert pre_uv["densidade_extrema"] >= 1, pre_uv
    post_uv = qc_uv._uv_status(*qc.ler_glb_bin(post_glb))
    assert post_uv["total_uv"] > 0 and post_uv["densidade_extrema"] == 0, post_uv
    assert post_uv["uv_sobreposta"] == 0 and post_uv["uv_colapsada"] == 0 and post_uv["fora_intervalo"] == 0, post_uv
