"""Mocap glb. """

from __future__ import annotations

import json
import struct

from forge3d import (
    qc,
)


def _pack_glb(gltf: dict, buf: bytearray) -> bytes:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    gltf["buffers"] = [{"byteLength": len(buf)}]
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(buf)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(jb), 0x4E4F534A) + jb
        + struct.pack("<II", len(buf), 0x004E4942) + bytes(buf)
    )


def _add_bv(buf: bytearray, bvs: list[dict], raw: bytes, target: int | None = None) -> int:
    buf.extend(b"\x00" * ((4 - len(buf) % 4) % 4))
    bv: dict = {"buffer": 0, "byteOffset": len(buf), "byteLength": len(raw)}
    if target is not None:
        bv["target"] = target
    buf.extend(raw)
    bvs.append(bv)
    return len(bvs) - 1


def _box_geom(center: tuple[float, float, float], half: tuple[float, float, float]):
    cx, cy, cz = center
    hx, hy, hz = half
    verts = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]
    return verts, tris


def _skinned_glb_custom_anim(
    *,
    anim_nome: str,
    tempos: list[float],
    rots_xyzw: list[tuple[float, float, float, float]],
    tear_def06: bool = False,
) -> tuple[dict, bytes]:
    """Cria GLB skinned com sampler arbitrario em UpperLeg.L (slot 2) para testes G10/G16."""
    v_leg, t_leg = _box_geom((0.10, 0.25, 0.0), (0.05, 0.20, 0.05))
    v_hand, t_hand = _box_geom((0.45, 0.80, 0.0), (0.01, 0.01, 0.01))
    verts = v_leg + v_hand
    tris = t_leg + [(a + 8, b + 8, c + 8) for a, b, c in t_hand]
    j_weights = [(2, 1.0)] * 8 + [(5, 1.0)] * 8
    if tear_def06:
        j_weights[8] = j_weights[9] = (2, 1.0)
    joint_specs = [
        ("Root", None, (0.0, 0.0, 0.0)),
        ("Hips", 0, (0.0, 0.50, 0.0)),
        ("UpperLeg.L", 1, (0.10, 0.45, 0.0)),
        ("Chest", 1, (0.0, 0.75, 0.0)),
        ("UpperArm.L", 3, (0.25, 0.80, 0.0)),
        ("Hand.L", 4, (0.45, 0.80, 0.0)),
    ]
    nodes: list[dict] = [{"name": "MeshNode", "mesh": 0, "skin": 0}]
    world_pos = [pos for _, _, pos in joint_specs]
    children_map: dict[int, list[int]] = {i: [] for i in range(len(joint_specs))}
    for i, (_, p_i, _) in enumerate(joint_specs):
        if p_i is not None:
            children_map[p_i].append(i + 1)
    for i, (nome, p_i, pos) in enumerate(joint_specs):
        p_pos = world_pos[p_i] if p_i is not None else (0.0, 0.0, 0.0)
        nd: dict = {"name": nome, "translation": [pos[k] - p_pos[k] for k in range(3)]}
        if children_map[i]:
            nd["children"] = children_map[i]
        nodes.append(nd)

    buf, bvs = bytearray(), []
    bv_p = _add_bv(buf, bvs, b"".join(struct.pack("<3f", *v) for v in verts), 34962)
    bv_n = _add_bv(buf, bvs, b"".join(struct.pack("<3f", 0.0, 1.0, 0.0) for _ in verts), 34962)
    bv_u = _add_bv(buf, bvs, b"".join(struct.pack("<2f", (i % 2) * 0.8 + 0.1, ((i // 2) % 2) * 0.8 + 0.1) for i in range(len(verts))), 34962)
    bv_j = _add_bv(buf, bvs, b"".join(struct.pack("<4B", slot, 0, 0, 0) for slot, _ in j_weights), 34962)
    bv_w = _add_bv(buf, bvs, b"".join(struct.pack("<4f", w, 0.0, 0.0, 0.0) for _, w in j_weights), 34962)
    bv_i = _add_bv(buf, bvs, b"".join(struct.pack("<3H", *t) for t in tris), 34963)
    bv_ibm = _add_bv(buf, bvs, b"".join(struct.pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -px, -py, -pz, 1) for px, py, pz in world_pos))
    bv_t = _add_bv(buf, bvs, b"".join(struct.pack("<f", t) for t in tempos))
    bv_r = _add_bv(buf, bvs, b"".join(struct.pack("<4f", *q) for q in rots_xyzw))
    bv_r2 = _add_bv(buf, bvs, b"".join(struct.pack("<4f", *q) for q in rots_xyzw))
    xs, ys, zs = [v[0] for v in verts], [v[1] for v in verts], [v[2] for v in verts]
    accessors = [
        {"bufferView": bv_p, "componentType": 5126, "count": len(verts), "type": "VEC3", "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
        {"bufferView": bv_n, "componentType": 5126, "count": len(verts), "type": "VEC3"},
        {"bufferView": bv_u, "componentType": 5126, "count": len(verts), "type": "VEC2"},
        {"bufferView": bv_j, "componentType": 5121, "count": len(verts), "type": "VEC4"},
        {"bufferView": bv_w, "componentType": 5126, "count": len(verts), "type": "VEC4"},
        {"bufferView": bv_i, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
        {"bufferView": bv_ibm, "componentType": 5126, "count": len(joint_specs), "type": "MAT4"},
        {"bufferView": bv_t, "componentType": 5126, "count": len(tempos), "type": "SCALAR", "min": [min(tempos)], "max": [max(tempos)]},
        {"bufferView": bv_r, "componentType": 5126, "count": len(rots_xyzw), "type": "VEC4"},
        {"bufferView": bv_r2, "componentType": 5126, "count": len(rots_xyzw), "type": "VEC4"},
    ]
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": nodes,
        "skins": [{"joints": list(range(1, len(joint_specs) + 1)), "inverseBindMatrices": 6}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2, "JOINTS_0": 3, "WEIGHTS_0": 4}, "indices": 5, "material": 0}]}],
        "materials": [{"name": "mat0", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.7, 1.0]}}],
        "accessors": accessors,
        "bufferViews": bvs,
        "animations": [
            {
                "name": anim_nome,
                "channels": [
                    {"sampler": 0, "target": {"node": 3, "path": "rotation"}},
                    {"sampler": 1, "target": {"node": 5, "path": "rotation"}},
                ],
                "samplers": [
                    {"input": 7, "interpolation": "LINEAR", "output": 8},
                    {"input": 7, "interpolation": "LINEAR", "output": 9},
                ],
            }
        ],
    }
    raw = _pack_glb(gltf, buf)
    return qc.ler_glb_bin(raw)
