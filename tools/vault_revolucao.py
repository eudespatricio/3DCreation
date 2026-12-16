"""Vault revolucao."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any


def construir_glb_revolucao_manifold(
    caminho_glb: Path,
    *,
    aneis: list[tuple[float, float, float]],
    segmentos: int = 8,
    cor_rgba: tuple[float, float, float, float] = (0.65, 0.68, 0.72, 1.0),
    nome_malha: str = "kitbash_part",
) -> Path:
    """Gera um arquivo binario ``.glb`` (glTF 2.0) fechado e 100% manifold sem depender de GPU.

    No glTF 2.0 o eixo vertical e ``+Y`` (que o Blender converte para ``+Z`` ao importar).
    Cada aresta e compartilhada por exatamente 2 triangulos com orientacao consistente.
    """
    n_seg = max(4, int(segmentos))
    if len(aneis) < 2:
        raise ValueError("aneis deve conter pelo menos 2 niveis (y, rx, rz)")

    y_min = float(aneis[0][0])
    y_max = float(aneis[-1][0])
    alt = max(1e-4, y_max - y_min)
    y_polo_inf = y_min - 0.02 * alt
    y_polo_sup = y_max + 0.02 * alt

    vertices: list[tuple[float, float, float]] = [(0.0, y_polo_inf, 0.0)]
    normais: list[tuple[float, float, float]] = [(0.0, -1.0, 0.0)]

    for y_val, rx, rz in aneis:
        for k in range(n_seg):
            ang = (2.0 * math.pi * k) / float(n_seg)
            ca = math.cos(ang)
            sa = math.sin(ang)
            vx = float(rx) * ca
            vy = float(y_val)
            vz = float(rz) * sa
            vertices.append((vx, vy, vz))
            nx = ca / max(1e-4, float(rx))
            nz = sa / max(1e-4, float(rz))
            nl = math.hypot(nx, nz) or 1.0
            normais.append((nx / nl, 0.0, nz / nl))

    idx_topo = len(vertices)
    vertices.append((0.0, y_polo_sup, 0.0))
    normais.append((0.0, 1.0, 0.0))

    indices: list[int] = []
    # Calota inferior (polo 0)
    for k in range(n_seg):
        k_next = (k + 1) % n_seg
        indices.extend([0, 1 + k, 1 + k_next])

    # Faixas laterais entre aneis
    n_aneis = len(aneis)
    for r in range(n_aneis - 1):
        base0 = 1 + r * n_seg
        base1 = 1 + (r + 1) * n_seg
        for k in range(n_seg):
            k_next = (k + 1) % n_seg
            i00 = base0 + k
            i01 = base0 + k_next
            i10 = base1 + k
            i11 = base1 + k_next
            indices.extend([i00, i10, i11])
            indices.extend([i00, i11, i01])

    # Calota superior (polo idx_topo)
    base_ult = 1 + (n_aneis - 1) * n_seg
    for k in range(n_seg):
        k_next = (k + 1) % n_seg
        indices.extend([idx_topo, base_ult + k_next, base_ult + k])

    pos_bytes = b"".join(struct.pack("<3f", *v) for v in vertices)
    norm_bytes = b"".join(struct.pack("<3f", *n) for n in normais)
    idx_bytes = b"".join(struct.pack("<H", idx) for idx in indices)
    while len(idx_bytes) % 4 != 0:
        idx_bytes += b"\x00"

    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]

    bin_blob = pos_bytes + norm_bytes + idx_bytes
    while len(bin_blob) % 4 != 0:
        bin_blob += b"\x00"

    off_pos = 0
    len_pos = len(pos_bytes)
    off_norm = len_pos
    len_norm = len(norm_bytes)
    off_idx = off_norm + len_norm
    len_idx_raw = len(indices) * 2

    gltf_dict: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "Forge3D VaultCC0 Manifold Builder"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": nome_malha, "mesh": 0}],
        "materials": [
            {
                "name": f"{nome_malha}_mat",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(c) for c in cor_rgba],
                    "metallicFactor": 0.45,
                    "roughnessFactor": 0.55,
                },
            }
        ],
        "meshes": [
            {
                "name": nome_malha,
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1},
                        "indices": 2,
                        "material": 0,
                        "mode": 4,
                    }
                ],
            }
        ],
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": off_pos, "byteLength": len_pos, "target": 34962},
            {"buffer": 0, "byteOffset": off_norm, "byteLength": len_norm, "target": 34962},
            {"buffer": 0, "byteOffset": off_idx, "byteLength": len_idx_raw, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "byteOffset": 0,
                "componentType": 5126,
                "count": len(vertices),
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            },
            {
                "bufferView": 1,
                "byteOffset": 0,
                "componentType": 5126,
                "count": len(normais),
                "type": "VEC3",
            },
            {
                "bufferView": 2,
                "byteOffset": 0,
                "componentType": 5123,
                "count": len(indices),
                "type": "SCALAR",
            },
        ],
    }

    json_bytes = json.dumps(gltf_dict, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    chunk_json = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    chunk_bin = struct.pack("<II", len(bin_blob), 0x004E4942) + bin_blob

    caminho_glb.parent.mkdir(parents=True, exist_ok=True)
    caminho_glb.write_bytes(header + chunk_json + chunk_bin)
    return caminho_glb
