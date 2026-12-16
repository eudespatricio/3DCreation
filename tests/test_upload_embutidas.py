"""Upload embutidas. """

from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge3d import upload
from tests.test_upload import (
    _empacotar_glb,
)


def test_remover_imagens_glb_compacta_imagem_antes_de_malha_e_intercalado(tmp_path: Path):
    from forge3d import qc

    img_bytes = b"\x89PNG\r\n\x1a\n" + (b"\xEE" * 2040)
    pos_bytes = b"POS_DATA_123"
    uv_bytes = b"UV_DATA_"
    tan_bytes = b"TANGENT_DATA_XYZ"
    bin_raw = img_bytes + pos_bytes + uv_bytes + tan_bytes
    off_pos = len(img_bytes)
    off_uv = off_pos + len(pos_bytes)

    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_raw)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img_bytes)},
            {"buffer": 0, "byteOffset": off_pos, "byteLength": len(pos_bytes)},
            {"buffer": 0, "byteOffset": off_uv, "byteLength": len(uv_bytes)},
            {"buffer": 0, "byteOffset": off_pos, "byteLength": len(pos_bytes) + len(uv_bytes) + len(tan_bytes)},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "samplers": [{}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "accessors": [
            {"bufferView": 1, "componentType": 5126, "count": 1, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5126, "count": 1, "type": "VEC2"},
            {"bufferView": 3, "componentType": 5126, "count": 1, "type": "VEC4"},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1, "TANGENT": 2}}]}
        ],
    }

    glb_out, info = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf, bin_raw))
    assert info["imagens_removidas"] == 1
    assert info["bytes_depois"] <= info["bytes_antes"] - 2000

    out_path = tmp_path / "compacto.glb"
    out_path.write_bytes(glb_out)
    gltf_out, bin_out = qc.ler_glb_bin(out_path)

    assert "images" not in gltf_out
    assert "textures" not in gltf_out
    assert "samplers" not in gltf_out
    assert gltf_out["buffers"][0]["byteLength"] == len(bin_out)
    assert len(gltf_out["bufferViews"]) == 3
    assert gltf_out["meshes"][0]["primitives"][0]["attributes"] == {
        "POSITION": 0,
        "TEXCOORD_0": 1,
        "TANGENT": 2,
    }
    assert gltf_out["accessors"][0]["bufferView"] == 0
    assert gltf_out["accessors"][1]["bufferView"] == 1
    assert gltf_out["accessors"][2]["bufferView"] == 2

    bv0 = gltf_out["bufferViews"][0]
    bv1 = gltf_out["bufferViews"][1]
    bv2 = gltf_out["bufferViews"][2]
    assert bin_out[bv0["byteOffset"] : bv0["byteOffset"] + bv0["byteLength"]] == pos_bytes
    assert bin_out[bv1["byteOffset"] : bv1["byteOffset"] + bv1["byteLength"]] == uv_bytes
    assert (
        bin_out[bv2["byteOffset"] : bv2["byteOffset"] + bv2["byteLength"]]
        == pos_bytes + uv_bytes + tan_bytes
    )


def test_remover_imagens_glb_preserva_shared_uri_sparse_e_bin_vazio(tmp_path: Path):
    from forge3d import qc

    # 1. Shared bufferView + sparse accessor re-indexing
    img_only = b"\x89PNG" + (b"\xAA" * 1020)
    shared = b"SHARED_BYTES"
    sparse_idx = b"\x01\x00\x02\x00"
    sparse_val = b"SPARSE_VAL12"
    bin_raw = img_only + shared + sparse_idx + sparse_val
    off_shared = len(img_only)
    off_sidx = off_shared + len(shared)
    off_sval = off_sidx + len(sparse_idx)

    gltf_shared = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_raw)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img_only)},
            {"buffer": 0, "byteOffset": off_shared, "byteLength": len(shared)},
            {"buffer": 0, "byteOffset": off_sidx, "byteLength": len(sparse_idx)},
            {"buffer": 0, "byteOffset": off_sval, "byteLength": len(sparse_val)},
        ],
        "images": [
            {"bufferView": 0, "mimeType": "image/png"},
            {"bufferView": 1, "mimeType": "image/png"},
        ],
        "accessors": [
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": 1,
                "type": "VEC3",
                "sparse": {
                    "count": 1,
                    "indices": {"bufferView": 2, "componentType": 5123},
                    "values": {"bufferView": 3},
                },
            }
        ],
    }
    glb_shared_out, _ = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_shared, bin_raw))
    p_shared = tmp_path / "shared.glb"
    p_shared.write_bytes(glb_shared_out)
    g_s, b_s = qc.ler_glb_bin(p_shared)
    assert len(g_s["bufferViews"]) == 3
    assert g_s["accessors"][0]["bufferView"] == 0
    assert g_s["accessors"][0]["sparse"]["indices"]["bufferView"] == 1
    assert g_s["accessors"][0]["sparse"]["values"]["bufferView"] == 2
    assert b_s[g_s["bufferViews"][0]["byteOffset"] : g_s["bufferViews"][0]["byteOffset"] + len(shared)] == shared

    # 2. URI image preserves geometry BIN unchanged
    gltf_uri = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 12}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 12}],
        "images": [{"uri": "externo.png"}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    glb_uri_out, info_uri = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_uri, b"GEOM_12_BYTE"))
    assert info_uri["imagens_removidas"] == 1
    p_uri = tmp_path / "uri.glb"
    p_uri.write_bytes(glb_uri_out)
    g_u, b_u = qc.ler_glb_bin(p_uri)
    assert b_u == b"GEOM_12_BYTE"
    assert g_u["buffers"][0]["byteLength"] == 12

    # 3. Empty remaining BIN omits BIN chunk and sets byteLength=0
    gltf_empty = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(img_only)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(img_only)}],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
    }
    glb_empty_out, _ = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_empty, img_only))
    p_empty = tmp_path / "empty.glb"
    p_empty.write_bytes(glb_empty_out)
    g_e, b_e = qc.ler_glb_bin(p_empty)
    assert b_e == b""
    assert g_e["buffers"][0]["byteLength"] == 0


def test_cli_upload_model_strip_embedded_textures_dry_run(tmp_path, monkeypatch, capsys):
    from forge3d.cli.comandos import despachar

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("FORGE3D_ROBLOX_API_KEY", raising=False)
    monkeypatch.delenv("FORGE3D_ROBLOX_API_KEY_FILE", raising=False)

    img_bytes = b"\x89PNG\r\n\x1a\n" + (b"\x99" * 4088)
    geom_bytes = b"VERTEX_BYTES"
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(img_bytes) + len(geom_bytes)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img_bytes)},
            {"buffer": 0, "byteOffset": len(img_bytes), "byteLength": len(geom_bytes)},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "accessors": [{"bufferView": 1, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    glb_path = tmp_path / "modelo_tex.glb"
    glb_path.write_bytes(_empacotar_glb(gltf, img_bytes + geom_bytes))

    rc = despachar(
        [
            "upload-model",
            str(glb_path),
            "--creator-id",
            "123",
            "--strip-embedded-textures",
            "--dry-run",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["strip_embedded_textures"]["imagens_removidas"] == 1
    assert payload["bytes"] == payload["strip_embedded_textures"]["bytes_depois"]
    assert payload["bytes"] <= glb_path.stat().st_size - 4000


def test_remover_imagens_glb_preserva_alinhamento_4b_adjacente_e_sobreposto(tmp_path: Path):
    import struct

    from forge3d import qc

    img_bytes = b"\x89PNG" + (b"\xAA" * 98)  # len=102 (% 4 == 2)
    idx_bytes = struct.pack("<3H", 0, 1, 2)  # len=6, offset=102 (% 2 == 0, ends at 108)
    pos_bytes = struct.pack("<3f", 1.0, 2.0, 3.0)  # len=12, offset=108 (% 4 == 0)
    bin_adj = img_bytes + idx_bytes + pos_bytes

    gltf_adj = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_adj)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img_bytes)},
            {"buffer": 0, "byteOffset": len(img_bytes), "byteLength": len(idx_bytes)},
            {"buffer": 0, "byteOffset": len(img_bytes) + len(idx_bytes), "byteLength": len(pos_bytes)},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "accessors": [
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": 1, "type": "VEC3"},
        ],
    }
    glb_adj, _ = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_adj, bin_adj))
    p_adj = tmp_path / "adj.glb"
    p_adj.write_bytes(glb_adj)
    g_adj, b_adj = qc.ler_glb_bin(p_adj)
    bv_idx_adj = g_adj["bufferViews"][0]
    bv_pos_adj = g_adj["bufferViews"][1]
    assert bv_idx_adj["byteOffset"] % 2 == 0
    assert bv_pos_adj["byteOffset"] % 4 == 0
    assert b_adj[bv_idx_adj["byteOffset"] : bv_idx_adj["byteOffset"] + len(idx_bytes)] == idx_bytes
    assert b_adj[bv_pos_adj["byteOffset"] : bv_pos_adj["byteOffset"] + len(pos_bytes)] == pos_bytes

    # Caso sobreposto com inicio nao-alinhado (offset 102 + len 10 -> [102, 112), e offset 108 + len 12 -> [108, 120))
    # Bytes [108..112) sao compartilhados entre bv_u16[6:10] e bv_f32[0:4]
    shared_ov = b"\x01\x00\x02\x00\x03\x00" + struct.pack("<3f", 4.0, 5.0, 6.0)
    bin_ov = img_bytes + shared_ov
    gltf_ov = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_ov)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img_bytes)},
            {"buffer": 0, "byteOffset": 102, "byteLength": 10},
            {"buffer": 0, "byteOffset": 108, "byteLength": 12},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "accessors": [
            {"bufferView": 1, "componentType": 5123, "count": 5, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": 1, "type": "VEC3"},
        ],
    }
    glb_ov, _ = upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_ov, bin_ov))
    p_ov = tmp_path / "ov.glb"
    p_ov.write_bytes(glb_ov)
    g_ov, b_ov = qc.ler_glb_bin(p_ov)
    bv_u16 = g_ov["bufferViews"][0]
    bv_f32 = g_ov["bufferViews"][1]
    assert bv_u16["byteOffset"] % 2 == 0
    assert bv_f32["byteOffset"] % 4 == 0
    assert b_ov[bv_u16["byteOffset"] : bv_u16["byteOffset"] + 10] == bin_ov[102:112]
    assert b_ov[bv_f32["byteOffset"] : bv_f32["byteOffset"] + 12] == bin_ov[108:120]


def test_remover_imagens_glb_rejeita_glb_truncado_ou_corrompido():
    import struct

    img = b"\x89PNG" + (b"\x11" * 256)
    pos = struct.pack("<3f", 1.0, 2.0, 3.0)
    gltf_img = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(img) + len(pos)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(img)},
            {"buffer": 0, "byteOffset": len(img), "byteLength": len(pos)},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "accessors": [{"bufferView": 1, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    glb_img = _empacotar_glb(gltf_img, img + pos)
    with pytest.raises(ValueError):
        upload.remover_imagens_embutidas_glb(glb_img[: len(glb_img) - 40])

    gltf_no_img = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(pos)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    glb_no_img = _empacotar_glb(gltf_no_img, pos)
    with pytest.raises(ValueError):
        upload.remover_imagens_embutidas_glb(glb_no_img[:-4])
    with pytest.raises(ValueError):
        upload.remover_imagens_embutidas_glb(glb_no_img + b"\x00\x00\x00\x00")

    # Versao != 2
    bad_ver = bytearray(glb_no_img)
    struct.pack_into("<I", bad_ver, 4, 1)
    with pytest.raises(ValueError):
        upload.remover_imagens_embutidas_glb(bytes(bad_ver))

    # bufferView fora dos limites mesmo sem imagens removiveis
    gltf_oob = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 4}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 64}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    with pytest.raises(ValueError):
        upload.remover_imagens_embutidas_glb(_empacotar_glb(gltf_oob, b"\x00\x01\x02\x03"))

    # chunk JSON que nao seja objeto JSON (ex: lista) deve falhar com ValueError
    json_lista = b"[]  "
    glb_lista = (
        struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(json_lista))
        + struct.pack("<II", len(json_lista), 0x4E4F534A)
        + json_lista
    )
    with pytest.raises(ValueError, match="objeto"):
        upload.remover_imagens_embutidas_glb(glb_lista)
