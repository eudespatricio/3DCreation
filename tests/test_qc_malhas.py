"""Qc malhas. """

from __future__ import annotations

import json
import struct

from forge3d import profiles, qc
from tests.test_seguranca_e_qc import (
    _gate,
    _glb_bytes,
    _rodar_qc,
)


def test_qc_g1_pega_nao_manifold_mesmo_com_medidas_zeradas(tmp_path):
    # Remove uma face do cubo -> borda aberta (nao_manifold > 0)
    tris_abertos = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3),
    ]
    rel = _rodar_qc(tmp_path, _glb_bytes(tris=tris_abertos))
    assert _gate(rel, "G1")["status"] == "falhou"


def test_qc_g2_reprova_pivo_descentralizado_em_xz(tmp_path):
    verts_deslocados = [
        (0.0, 0.0, -0.5), (1.0, 0.0, -0.5), (1.0, 1.0, -0.5), (0.0, 1.0, -0.5),
        (0.0, 0.0, 0.5), (1.0, 0.0, 0.5), (1.0, 1.0, 0.5), (0.0, 1.0, 0.5),
    ]
    rel = _rodar_qc(tmp_path, _glb_bytes(verts=verts_deslocados))
    assert _gate(rel, "G2")["status"] == "falhou"


def test_qc_g3_reprova_uv_fora_de_0_1(tmp_path):
    rel = _rodar_qc(tmp_path, _glb_bytes(uvs=[(1.5, 0.5)] * 8))
    assert _gate(rel, "G3")["status"] == "falhou"


def test_qc_g4_reprova_imagem_embutida_nao_pot(tmp_path):
    rel = _rodar_qc(tmp_path, _glb_bytes(png_wh=(10, 10)))
    assert _gate(rel, "G4")["status"] == "falhou"


def test_qc_g5_exige_textura_em_todos_os_materiais(tmp_path):
    mats = [
        {"name": "m0", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}},
        {"name": "m1", "pbrMetallicRoughness": {}},
    ]
    rel = _rodar_qc(tmp_path, _glb_bytes(materiais=mats))
    assert _gate(rel, "G5")["status"] == "falhou"


def test_qc_g6_reprova_osso_obrigatorio_ausente(tmp_path):
    rel = _rodar_qc(
        tmp_path,
        _glb_bytes(ossos=["Root", "Head"]),
        item_extra={"auto_rig": True, "esqueleto": "godot-humanoid@1"},
    )
    g6 = _gate(rel, "G6")
    assert g6["status"] == "falhou"
    assert "Hips" in g6["medido"]["faltando_no_mapa"]


def test_qc_g7_fail_closed_e_prefixo_colisor_invalido(tmp_path):
    col_ok = _glb_bytes(no_nome="UCX_col_00")
    gltf, binb = qc.ler_glb_bin(
        (lambda p: (p.write_bytes(col_ok), p)[1])(tmp_path / "c.glb")
    )
    med = qc.convexidade(gltf, binb, max_pares=5)
    assert med["convexo"] is False

    col_errado = _glb_bytes(no_nome="BadCollider")
    rel = _rodar_qc(
        tmp_path,
        _glb_bytes(),
        item_extra={"colisao": "convex"},
        col_glb=col_errado,
    )
    assert _gate(rel, "G7")["status"] == "falhou"


def test_qc_gates_inclui_g10():
    assert "G10" in qc.GATES


def test_qc_g2_libera_empunhadura_e_equipavel_assimetrico_em_xz(tmp_path):
    from forge3d.profiles import FRACAO_EMPUNHADURA

    y_lo, y_hi = -FRACAO_EMPUNHADURA, 1.0 - FRACAO_EMPUNHADURA
    verts_emp = [
        (0.2, y_lo, -0.5), (1.2, y_lo, -0.5), (1.2, y_hi, -0.5), (0.2, y_hi, -0.5),
        (0.2, y_lo, 0.5), (1.2, y_lo, 0.5), (1.2, y_hi, 0.5), (0.2, y_hi, 0.5),
    ]
    rel_emp = _rodar_qc(
        tmp_path,
        _glb_bytes(verts=verts_emp),
        item_extra={"tipo": "prop_equipavel", "pivot": "empunhadura"},
    )
    assert _gate(rel_emp, "G2")["status"] == "ok"

    # Centro continua exigindo centralizacao em XZ
    rel_centro = _rodar_qc(
        tmp_path,
        _glb_bytes(verts=[
            (0.2, -0.5, -0.5), (1.2, -0.5, -0.5), (1.2, 0.5, -0.5), (0.2, 0.5, -0.5),
            (0.2, -0.5, 0.5), (1.2, -0.5, 0.5), (1.2, 0.5, 0.5), (0.2, 0.5, 0.5),
        ]),
        item_extra={"tipo": "prop_equipavel", "pivot": "centro"},
    )
    assert _gate(rel_centro, "G2")["status"] == "falhou"


def test_qc_g5_aceita_base_color_factor_e_color_0(tmp_path):
    # 1. Material sem textura com baseColorFactor
    mats_factor = [{"name": "m0", "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.2, 0.2, 1.0]}}]
    rel_factor = _rodar_qc(tmp_path, _glb_bytes(materiais=mats_factor))
    assert _gate(rel_factor, "G5")["status"] == "ok"

    # 2. Material vazio com atributo COLOR_0 na primitiva
    glb_base = _glb_bytes(materiais=[{"name": "vc", "pbrMetallicRoughness": {}}])
    # Injeta COLOR_0 no JSON do GLB sintetico (reusa accessor 0 apenas para inspecao de atributo)
    magic, ver, _ = struct.unpack_from("<III", glb_base, 0)
    jlen, jtype = struct.unpack_from("<II", glb_base, 12)
    gltf = json.loads(glb_base[20 : 20 + jlen].decode("utf-8"))
    gltf["meshes"][0]["primitives"][0]["attributes"]["COLOR_0"] = 0
    bin_hdr = 20 + jlen
    blen, btype = struct.unpack_from("<II", glb_base, bin_hdr)
    bin_data = glb_base[bin_hdr + 8 : bin_hdr + 8 + blen]
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    glb_vc = (
        struct.pack("<III", magic, ver, 12 + 8 + len(jb) + 8 + len(bin_data))
        + struct.pack("<II", len(jb), jtype)
        + jb
        + struct.pack("<II", len(bin_data), btype)
        + bin_data
    )
    rel_vc = _rodar_qc(tmp_path, glb_vc)
    assert _gate(rel_vc, "G5")["status"] == "ok"


def test_qc_v2_g1_invertidas_g3_uv_e_g4_crc_webp(tmp_path):
    # G1 reprova cubo com winding invertido (volume negativo)
    tris_inv = [
        (0, 1, 2), (0, 2, 3),
        (4, 6, 5), (4, 7, 6),
        (0, 5, 1), (0, 4, 5),
        (2, 7, 3), (2, 6, 7),
        (0, 7, 4), (0, 3, 7),
        (1, 6, 2), (1, 5, 6),
    ]
    d_g1 = tmp_path / "g1_inv"
    d_g1.mkdir()
    rel_inv = _rodar_qc(d_g1, _glb_bytes(tris=tris_inv))
    g1_inv = _gate(rel_inv, "G1")
    assert g1_inv["status"] == "falhou"
    assert g1_inv["medido"]["invertidas"] == 1

    # G3 reprova UV colapsada e permite tiling apenas quando item pede
    d_g3c = tmp_path / "g3_col"
    d_g3c.mkdir()
    rel_col = _rodar_qc(d_g3c, _glb_bytes(uvs=[(0.5, 0.5)] * 8))
    assert _gate(rel_col, "G3")["status"] == "falhou"
    assert _gate(rel_col, "G3")["medido"]["uv_colapsada"] == 1

    d_g3t = tmp_path / "g3_tile"
    d_g3t.mkdir()
    faces_t = [
        [(-0.5, 0.0, -0.5), (-0.5, 1.0, -0.5), (0.5, 1.0, -0.5), (0.5, 0.0, -0.5)],
        [(-0.5, 0.0, 0.5), (0.5, 0.0, 0.5), (0.5, 1.0, 0.5), (-0.5, 1.0, 0.5)],
        [(-0.5, 0.0, -0.5), (0.5, 0.0, -0.5), (0.5, 0.0, 0.5), (-0.5, 0.0, 0.5)],
        [(-0.5, 1.0, -0.5), (-0.5, 1.0, 0.5), (0.5, 1.0, 0.5), (0.5, 1.0, -0.5)],
        [(-0.5, 0.0, -0.5), (-0.5, 0.0, 0.5), (-0.5, 1.0, 0.5), (-0.5, 1.0, -0.5)],
        [(0.5, 0.0, -0.5), (0.5, 1.0, -0.5), (0.5, 1.0, 0.5), (0.5, 0.0, 0.5)],
    ]
    verts_t, tris_t, uvs_t = [], [], []
    for q in faces_t:
        b = len(verts_t)
        verts_t.extend(q)
        tris_t.extend([(b, b + 1, b + 2), (b, b + 2, b + 3)])
        uvs_t.extend([(0.1, 0.1), (2.4, 0.1), (2.4, 2.4), (0.1, 2.4)])
    rel_tile = _rodar_qc(
        d_g3t,
        _glb_bytes(verts=verts_t, tris=tris_t, uvs=uvs_t),
        item_extra={"permitir_tiling": True},
    )
    assert _gate(rel_tile, "G3")["status"] == "ok"

    # G4 reprova PNG com CRC adulterado e aceita WEBP valido
    from PIL import Image

    d_png = tmp_path / "g4_crc"
    d_png.mkdir()
    glb_crc = bytearray(_glb_bytes())
    idx_iend = glb_crc.rfind(b"IEND")
    assert idx_iend > 0
    glb_crc[idx_iend + 4] ^= 0xFF
    assert _gate(_rodar_qc(d_png, bytes(glb_crc)), "G4")["status"] == "falhou"

    d_webp = tmp_path / "g4_webp"
    d_webp.mkdir()
    Image.new("RGBA", (32, 32), (120, 40, 20, 255)).save(d_webp / "m_albedo.webp", format="WEBP")
    (d_webp / "m.glb").write_bytes(_glb_bytes(materiais=[{"name": "m0", "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}}]))
    rel_webp = qc.verificar(
        {"id": "prop.webp.01", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 500, "colisao": "none"},
        profiles.carregar("godot4"),
        d_webp,
        {
            "medidas": {"nao_manifold": 0, "degeneradas": 0},
            "arquivos": [
                {"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12},
                {"caminho": "m_albedo.webp", "papel": "textura"},
            ],
            "licenca": {"modelo": "CC0", "uso_comercial": True},
        },
        escala_saida=1.0,
    )
    assert _gate(rel_webp, "G4")["status"] == "ok"


def test_qc_v2_g5_tangent_g6_pesos_g7_coplanar_e_g9_lod(tmp_path):
    # G5 exige TANGENT quando ha normalTexture
    mats_norm = [{
        "name": "m0",
        "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
        "normalTexture": {"index": 0},
    }]
    d_g5 = tmp_path / "g5"
    d_g5.mkdir()
    assert _gate(_rodar_qc(d_g5, _glb_bytes(materiais=mats_norm)), "G5")["status"] == "falhou"

    # G6 valida soma de WEIGHTS_0
    d_g6 = tmp_path / "g6"
    d_g6.mkdir()
    ossos_godot = profiles.carregar("godot4")["rig"]["mapas"]["godot-humanoid@1"]
    rel_g6 = _rodar_qc(
        d_g6,
        _glb_bytes(ossos=ossos_godot, pesos_skin=[(0.2, 0.0, 0.0, 0.0)] * 8),
        item_extra={"auto_rig": True, "esqueleto": "godot-humanoid@1"},
    )
    assert _gate(rel_g6, "G6")["status"] == "falhou"

    # G7 reprova colisor coplanar e colisor fora da AABB
    d_g7_cop = tmp_path / "g7_cop"
    d_g7_cop.mkdir()
    col_cop = _glb_bytes(
        verts=[(0.0, 0.0, 0.0), (0.5, 0.0, 0.0), (0.0, 0.5, 0.0), (0.5, 0.5, 0.0)],
        tris=[(0, 1, 2), (1, 3, 2)],
        uvs=[(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)],
        no_nome="UCX_cop",
    )
    assert _gate(_rodar_qc(d_g7_cop, _glb_bytes(), item_extra={"colisao": "convex"}, col_glb=col_cop), "G7")["status"] == "falhou"

    d_g7_oob = tmp_path / "g7_oob"
    d_g7_oob.mkdir()
    verts_oob = [(x + 5.0, y, z) for (x, y, z) in [
        (-0.5, 0.0, -0.5), (0.5, 0.0, -0.5), (0.5, 1.0, -0.5), (-0.5, 1.0, -0.5),
        (-0.5, 0.0, 0.5), (0.5, 0.0, 0.5), (0.5, 1.0, 0.5), (-0.5, 1.0, 0.5),
    ]]
    assert _gate(
        _rodar_qc(d_g7_oob, _glb_bytes(), item_extra={"colisao": "convex"}, col_glb=_glb_bytes(verts=verts_oob, no_nome="UCX_oob")),
        "G7",
    )["status"] == "falhou"

    # G9 reprova LOD com silhueta divergente
    d_g9 = tmp_path / "g9_lod"
    d_g9.mkdir()
    (d_g9 / "m.glb").write_bytes(_glb_bytes())
    verts_mini = [
        (-0.05, 0.0, -0.05), (0.05, 0.0, -0.05), (0.05, 0.1, -0.05), (-0.05, 0.1, -0.05),
        (-0.05, 0.0, 0.05), (0.05, 0.0, 0.05), (0.05, 0.1, 0.05), (-0.05, 0.1, 0.05),
    ]
    (d_g9 / "m_LOD1.glb").write_bytes(_glb_bytes(verts=verts_mini))
    rel_g9 = qc.verificar(
        {"id": "prop.lod.01", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 500, "colisao": "none"},
        profiles.carregar("godot4"),
        d_g9,
        {
            "medidas": {"nao_manifold": 0, "degeneradas": 0},
            "arquivos": [
                {"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12},
                {"caminho": "m_LOD1.glb", "papel": "lod", "nivel": 1, "triangulos": 12},
            ],
            "licenca": {"modelo": "CC0", "uso_comercial": True},
        },
        escala_saida=1.0,
    )
    assert _gate(rel_g9, "G9")["status"] == "falhou"
