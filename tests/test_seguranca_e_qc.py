"""Testes dos pacotes 1 e 2: seguranca do publish/CLI/locks/upload e QC honesto (G1-G9)."""

from __future__ import annotations

import json
import os
import struct
import zlib
from pathlib import Path

import pytest

from forge3d import config, locks, profiles, publish, qc, upload
from forge3d.canonical import sha256_arquivo
from forge3d.cli.comandos import despachar
from forge3d.errors import ForgeError


def _png_bytes(w: int, h: int) -> bytes:
    def chunk(tipo: bytes, dados: bytes) -> bytes:
        crc = zlib.crc32(tipo + dados) & 0xFFFFFFFF
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _glb_bytes(
    *,
    verts: list[tuple[float, float, float]] | None = None,
    tris: list[tuple[int, int, int]] | None = None,
    uvs: list[tuple[float, float]] | None = None,
    png_wh: tuple[int, int] = (32, 32),
    materiais: list[dict] | None = None,
    ossos: list[str] | None = None,
    pesos_skin: list[tuple[float, float, float, float]] | None = None,
    no_nome: str = "Asset",
    com_uv: bool = True,
) -> bytes:
    # Cubo fechado valido com UVs disjuntas 3x2 por face (24 vertices, 12 triangulos)
    if verts is None and tris is None and uvs is None and pesos_skin is None:
        faces = [
            [(-0.5, 0.0, -0.5), (-0.5, 1.0, -0.5), (0.5, 1.0, -0.5), (0.5, 0.0, -0.5)],
            [(-0.5, 0.0, 0.5), (0.5, 0.0, 0.5), (0.5, 1.0, 0.5), (-0.5, 1.0, 0.5)],
            [(-0.5, 0.0, -0.5), (0.5, 0.0, -0.5), (0.5, 0.0, 0.5), (-0.5, 0.0, 0.5)],
            [(-0.5, 1.0, -0.5), (-0.5, 1.0, 0.5), (0.5, 1.0, 0.5), (0.5, 1.0, -0.5)],
            [(-0.5, 0.0, -0.5), (-0.5, 0.0, 0.5), (-0.5, 1.0, 0.5), (-0.5, 1.0, -0.5)],
            [(0.5, 0.0, -0.5), (0.5, 1.0, -0.5), (0.5, 1.0, 0.5), (0.5, 0.0, 0.5)],
        ]
        verts, tris, uvs = [], [], []
        du, dv = 0.9 / 3.0, 0.9 / 2.0
        p = 0.02
        for k, q in enumerate(faces):
            b = len(verts)
            verts.extend(q)
            tris.extend([(b, b + 1, b + 2), (b, b + 2, b + 3)])
            cu, cv = 0.05 + (k % 3) * du, 0.05 + (k // 3) * dv
            uvs.extend([(cu + p, cv + p), (cu + du - p, cv + p), (cu + du - p, cv + dv - p), (cu + p, cv + dv - p)])
    else:
        if verts is None:
            verts = [
                (-0.5, 0.0, -0.5),
                (0.5, 0.0, -0.5),
                (0.5, 1.0, -0.5),
                (-0.5, 1.0, -0.5),
                (-0.5, 0.0, 0.5),
                (0.5, 0.0, 0.5),
                (0.5, 1.0, 0.5),
                (-0.5, 1.0, 0.5),
            ]
        if tris is None:
            tris = [
                (0, 2, 1), (0, 3, 2),
                (4, 5, 6), (4, 6, 7),
                (0, 1, 5), (0, 5, 4),
                (2, 3, 7), (2, 7, 6),
                (0, 4, 7), (0, 7, 3),
                (1, 2, 6), (1, 6, 5),
            ]
        if uvs is None:
            padrao_uv = [(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)]
            uvs = [padrao_uv[i % 4] for i in range(len(verts))]

    buf = bytearray()

    def pad4():
        while len(buf) % 4:
            buf.append(0)

    pos_off = len(buf)
    for x, y, z in verts:
        buf.extend(struct.pack("<fff", x, y, z))
    pos_len = len(buf) - pos_off

    uv_off = len(buf)
    for u, v in uvs:
        buf.extend(struct.pack("<ff", u, v))
    uv_len = len(buf) - uv_off

    idx_off = len(buf)
    for a, b, c in tris:
        buf.extend(struct.pack("<HHH", a, b, c))
    idx_len = len(buf) - idx_off
    pad4()

    img_bytes = _png_bytes(*png_wh)
    img_off = len(buf)
    buf.extend(img_bytes)
    img_len = len(buf) - img_off
    pad4()

    xs = [p[0] for p in verts]
    ys = [p[1] for p in verts]
    zs = [p[2] for p in verts]

    bvs = [
        {"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len},
        {"buffer": 0, "byteOffset": uv_off, "byteLength": uv_len},
        {"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len},
        {"buffer": 0, "byteOffset": img_off, "byteLength": img_len},
    ]
    accs = [
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": len(verts),
            "type": "VEC3",
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        },
        {"bufferView": 1, "componentType": 5126, "count": len(verts), "type": "VEC2"},
        {"bufferView": 2, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
    ]
    attrs = {"POSITION": 0}
    if com_uv:
        attrs["TEXCOORD_0"] = 1

    mats = materiais if materiais is not None else [
        {"name": "m0", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
    ]
    nodes = [{"name": no_nome, "mesh": 0}]
    skins = []
    if ossos:
        j_off = len(buf)
        n_nao_raiz = max(1, len(ossos) - 1)
        for vi in range(len(verts)):
            j0 = 1 + (vi % n_nao_raiz) if len(ossos) >= 2 else 0
            buf.extend(struct.pack("<BBBB", j0, 0, 0, 0))
        j_len = len(buf) - j_off
        w_off = len(buf)
        pesos_v = pesos_skin if pesos_skin is not None else [(1.0, 0.0, 0.0, 0.0)] * len(verts)
        for w0, w1, w2, w3 in pesos_v:
            buf.extend(struct.pack("<ffff", w0, w1, w2, w3))
        w_len = len(buf) - w_off
        bvs.append({"buffer": 0, "byteOffset": j_off, "byteLength": j_len})
        accs.append({"bufferView": len(bvs) - 1, "componentType": 5121, "count": len(verts), "type": "VEC4"})
        attrs["JOINTS_0"] = len(accs) - 1
        bvs.append({"buffer": 0, "byteOffset": w_off, "byteLength": w_len})
        accs.append({"bufferView": len(bvs) - 1, "componentType": 5126, "count": len(verts), "type": "VEC4"})
        attrs["WEIGHTS_0"] = len(accs) - 1
        joint_indices = []
        for nome in ossos:
            joint_indices.append(len(nodes))
            nodes.append({"name": nome})
        skins = [{"joints": joint_indices}]
        nodes[0]["skin"] = 0

    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": bvs,
        "accessors": accs,
        "images": [{"mimeType": "image/png", "bufferView": 3}],
        "textures": [{"source": 0}],
        "materials": mats,
        "meshes": [{"primitives": [{"attributes": attrs, "indices": 2, "material": 0}]}],
        "nodes": nodes,
        **({"skins": skins} if skins else {}),
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    total = 12 + 8 + len(jb) + 8 + len(buf)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(jb), 0x4E4F534A)
        + jb
        + struct.pack("<II", len(buf), 0x004E4942)
        + bytes(buf)
    )


def _manifesto_min(destino: Path, staging: Path, nome_arq: str = "a.glb") -> dict:
    dados = b"glTF_dummy_" * 10
    (staging / nome_arq).write_bytes(dados)
    return {
        "schema": "forge3d/manifest@1",
        "asset_id": "asset.seg.01",
        "projeto": "demo",
        "perfil": "godot4",
        "rota": "blocky",
        "determinism": "D1",
        "pipeline_version": "0.1.0",
        "spec_hash": "a" * 64,
        "created_at": "2026-11-11T00:00:00Z",
        "geometry": {"triangulos": 12, "materiais": 1},
        "licenca": {"modelo": "CC0-1.0", "uso_comercial": True, "notice": "none"},
        "files": [
            {
                "caminho": nome_arq,
                "papel": "mesh",
                "sha256": sha256_arquivo(staging / nome_arq),
                "bytes": len(dados),
            }
        ],
        "qc": {"aprovado": True, "gates": []},
    }


# ------------------------------------------------------------------ Pacote 1


def test_limpar_orfaos_bloqueia_path_traversal(tmp_path):
    destino = tmp_path / "destino"
    destino.mkdir()
    alvo_externo = tmp_path / "segredo.txt"
    alvo_externo.write_text("nao apagar", encoding="utf-8")

    (destino / "asset.seg.01.manifest.json").write_text(
        json.dumps({"files": [{"caminho": "../segredo.txt"}]}),
        encoding="utf-8",
    )
    staging = tmp_path / "staging"
    staging.mkdir()
    man = _manifesto_min(destino, staging)

    with pytest.raises(ForgeError) as exc:
        publish.publicar(staging, destino, man, "run-sec-1")
    assert exc.value.codigo == "FORGE-E-MANIFEST"
    assert alvo_externo.is_file()


def test_orfaos_nao_sao_removidos_se_manifesto_falhar(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    destino = tmp_path / "destino"
    man = _manifesto_min(destino, staging, "novo.glb")
    (staging / "velho_LOD1.glb").write_bytes(b"velho")
    man["files"].append(
        {
            "caminho": "velho_LOD1.glb",
            "papel": "lod",
            "sha256": sha256_arquivo(staging / "velho_LOD1.glb"),
            "bytes": 5,
        }
    )
    publish.publicar(staging, destino, man, "run-1")

    man2 = _manifesto_min(destino, staging, "novo.glb")
    orig_replace = os.replace

    def falhar_no_manifesto(src, dst):
        if str(dst).endswith(".manifest.json"):
            raise OSError("falha simulada no manifesto")
        return orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", falhar_no_manifesto)
    with pytest.raises(OSError):
        publish.publicar(staging, destino, man2, "run-2")
    assert (destino / "velho_LOD1.glb").is_file()


def test_ler_cache_invalida_arquivo_corrompido(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    origem = tmp_path / "orig"
    origem.mkdir()
    arq = origem / "item.glb"
    arq.write_bytes(b"conteudo-integro")
    entrada = {
        "resultado": {
            "arquivos": [
                {"caminho": "item.glb", "papel": "mesh", "sha256": sha256_arquivo(arq)}
            ]
        }
    }
    publish.salvar_cache("chave-teste", origem, entrada)
    assert publish.ler_cache("chave-teste") is not None

    (tmp_path / "state" / "cache" / "chave-teste" / "final" / "item.glb").write_bytes(b"adulterado")
    assert publish.ler_cache("chave-teste") is None


def test_locks_estado_e_lock_destino(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    with locks.lock_gpu("run-a"):
        assert locks.estado()["ocupado"] is True
    assert locks.estado()["ocupado"] is False

    dest = tmp_path / "dest"
    with locks.lock_destino(dest, "run-a"):
        with pytest.raises(ForgeError) as exc:
            with locks.lock_destino(dest, "run-b", esperar=False):
                pass
        assert exc.value.codigo == "FORGE-E-RECURSO"


def test_cli_excecao_nao_tratada_vira_forge_e_interno_json(monkeypatch, capsys):
    import forge3d.cli.comandos as comandos

    monkeypatch.setattr(comandos, "_doctor", lambda _args: (_ for _ in ()).throw(RuntimeError("boom")))
    code = despachar(["doctor", "--json"])
    assert code == 4
    out = json.loads(capsys.readouterr().out)
    assert out["erro"]["codigo"] == "FORGE-E-INTERNO"
    assert "boom" in out["erro"]["mensagem"]


def test_config_permite_home_com_subpasta_mnt_e_isola_raiz_estado(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    p = tmp_path / "home" / "mnt" / "assets"
    config.validar_caminho(p)
    assert not config.destino_permitido(tmp_path / "state" / "cache")


def test_upload_rejeita_http_remoto_e_key_permissiva(tmp_path, monkeypatch):
    glb = tmp_path / "m.glb"
    glb.write_bytes(b"glTF" + b"x" * 16)
    key = tmp_path / "roblox.key"
    key.write_text("segredo", encoding="utf-8")
    os.chmod(key, 0o644)
    monkeypatch.delenv("FORGE3D_ROBLOX_API_KEY", raising=False)
    monkeypatch.setenv("FORGE3D_ROBLOX_API_KEY_FILE", str(key))
    with pytest.raises(ForgeError, match="chmod 600"):
        upload.chave_api()

    os.chmod(key, 0o600)
    with pytest.raises(ForgeError, match="https://"):
        upload.executar(
            glb,
            creator_id="1",
            api_url="http://apis.roblox.com",
            dry_run=True,
        )


# ------------------------------------------------------------------ Pacote 2


def _rodar_qc(tmp_path: Path, glb: bytes, *, perfil_nome: str = "godot4", item_extra: dict | None = None, col_glb: bytes | None = None):
    (tmp_path / "m.glb").write_bytes(glb)
    arquivos = [{"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12}]
    medidas = {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0}
    item = {
        "id": "prop.teste.01",
        "altura_metros": 1.0,
        "pivot": "base",
        "limite_triangulos": 500,
        "auto_rig": False,
        "colisao": "none",
    }
    if item_extra:
        item.update(item_extra)
    if col_glb is not None:
        (tmp_path / "m_col.glb").write_bytes(col_glb)
        arquivos.append({"caminho": "m_col.glb", "papel": "colisor", "partes": 1})
        medidas["partes_colisao"] = 1
    resultado = {
        "medidas": medidas,
        "arquivos": arquivos,
        "licenca": {"modelo": "CC0", "uso_comercial": True},
    }
    return qc.verificar(item, profiles.carregar(perfil_nome), tmp_path, resultado, escala_saida=1.0)


def _gate(relatorio: dict, gid: str) -> dict:
    return next(g for g in relatorio["gates"] if g["id"] == gid)


def _editar_gltf_glb(glb_base: bytes, mutator) -> bytes:
    magic, ver, _ = struct.unpack_from("<III", glb_base, 0)
    jlen, jtype = struct.unpack_from("<II", glb_base, 12)
    gltf = json.loads(glb_base[20 : 20 + jlen].decode("utf-8"))
    bin_hdr = 20 + jlen
    blen, btype = struct.unpack_from("<II", glb_base, bin_hdr)
    bin_data = bytearray(glb_base[bin_hdr + 8 : bin_hdr + 8 + blen])
    mutator(gltf, bin_data)
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    while len(bin_data) % 4:
        bin_data.append(0)
    return (
        struct.pack("<III", magic, ver, 12 + 8 + len(jb) + 8 + len(bin_data))
        + struct.pack("<II", len(jb), jtype)
        + jb
        + struct.pack("<II", len(bin_data), btype)
        + bytes(bin_data)
    )


def _quat_mul(q1, q2):
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return [
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    ]
