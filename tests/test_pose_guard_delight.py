"""Testes de Pose Guard, Delight/PBR Hints, BiRefNet fallback, Extrude 2D wiring e bench_i23d."""

from __future__ import annotations

import importlib.util
import json
import struct
from pathlib import Path

from PIL import Image, ImageDraw

RAIZ = Path(__file__).resolve().parents[1]
POSE_GUARD_PATH = RAIZ / "tools" / "pose_guard.py"
DELIGHT_PATH = RAIZ / "tools" / "delight.py"
I23D_PATH = RAIZ / "tools" / "i23d_infer.py"
CONCEPT_INFER_PATH = RAIZ / "tools" / "concept_infer.py"
BENCH_PATH = RAIZ / "tools" / "bench_i23d.py"
MESH_PY_PATH = RAIZ / "src" / "forge3d" / "providers" / "mesh.py"


def _carregar_modulo(nome: str, caminho: Path):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _desenhar_silhueta_tpose(caminho: Path) -> Path:
    img = Image.new("RGBA", (256, 256), (128, 128, 128, 255))
    d = ImageDraw.Draw(img)
    # Cabeca
    d.ellipse((112, 20, 144, 52), fill=(210, 180, 160, 255))
    # Tronco
    d.rectangle((104, 54, 152, 148), fill=(70, 90, 140, 255))
    # Bracos horizontais em T-pose (20%..32%)
    d.rectangle((24, 58, 232, 78), fill=(190, 195, 205, 255))
    # Pernas
    d.rectangle((106, 148, 124, 232), fill=(50, 55, 70, 255))
    d.rectangle((132, 148, 150, 232), fill=(50, 55, 70, 255))
    img.save(caminho)
    return caminho


def _desenhar_silhueta_apose(caminho: Path) -> Path:
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((112, 20, 144, 52), fill=(210, 180, 160, 255))
    d.rectangle((106, 54, 150, 148), fill=(70, 90, 140, 255))
    # Bracos abertos em ~40 graus deixando espaco de ar entre torso e bracos
    d.polygon([(106, 58), (98, 72), (50, 136), (62, 144)], fill=(190, 195, 205, 255))
    d.polygon([(150, 58), (158, 72), (206, 136), (194, 144)], fill=(190, 195, 205, 255))
    d.rectangle((108, 148, 124, 232), fill=(50, 55, 70, 255))
    d.rectangle((132, 148, 148, 232), fill=(50, 55, 70, 255))
    img.save(caminho)
    return caminho


def _desenhar_silhueta_arms_down(caminho: Path) -> Path:
    img = Image.new("RGBA", (256, 256), (128, 128, 128, 255))
    d = ImageDraw.Draw(img)
    d.ellipse((112, 20, 144, 52), fill=(210, 180, 160, 255))
    # Tronco + bracos colados ao lado sem fresta de ar
    d.rectangle((92, 54, 164, 152), fill=(70, 90, 140, 255))
    # Pernas coladas
    d.rectangle((106, 152, 150, 232), fill=(50, 55, 70, 255))
    img.save(caminho)
    return caminho


def _criar_glb_cubo_com_textura(caminho: Path, tex_img: Image.Image) -> Path:
    """Constroi um GLB valido minimo (cubo unitario + textura baseColor PNG embutida)."""
    import io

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
    tris = [
        (0, 1, 2),
        (0, 2, 3),
        (4, 6, 5),
        (4, 7, 6),
        (0, 4, 5),
        (0, 5, 1),
        (3, 2, 6),
        (3, 6, 7),
        (0, 3, 7),
        (0, 7, 4),
        (1, 5, 6),
        (1, 6, 2),
    ]
    pos_bytes = b"".join(struct.pack("<fff", *v) for v in verts)
    idx_bytes = b"".join(struct.pack("<HHH", *t) for t in tris)
    buf_png = io.BytesIO()
    tex_img.save(buf_png, format="PNG")
    png_bytes = buf_png.getvalue()

    def _pad4(b: bytes) -> bytes:
        rem = len(b) % 4
        return b + (b"\x00" * (4 - rem) if rem else b"")

    pos_off = 0
    idx_off = len(_pad4(pos_bytes))
    png_off = idx_off + len(_pad4(idx_bytes))
    bin_chunk = _pad4(pos_bytes) + _pad4(idx_bytes) + _pad4(png_bytes)

    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0},
                        "indices": 1,
                        "material": 0,
                    }
                ]
            }
        ],
        "materials": [
            {
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.8,
                }
            }
        ],
        "textures": [{"source": 0}],
        "images": [{"bufferView": 2, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": len(pos_bytes)},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": len(idx_bytes)},
            {"buffer": 0, "byteOffset": png_off, "byteLength": len(png_bytes)},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(verts),
                "type": "VEC3",
                "min": [-0.5, 0.0, -0.5],
                "max": [0.5, 1.0, 0.5],
            },
            {
                "bufferView": 1,
                "componentType": 5123,
                "count": len(tris) * 3,
                "type": "SCALAR",
            },
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    pad_j = (4 - len(json_bytes) % 4) % 4
    json_chunk = json_bytes + b" " * pad_j

    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    glb = (
        struct.pack("<III", 0x46546C67, 2, total_len)
        + struct.pack("<II", len(json_chunk), 0x4E4F534A)
        + json_chunk
        + struct.pack("<II", len(bin_chunk), 0x004E4942)
        + bin_chunk
    )
    caminho.write_bytes(glb)
    return caminho


# ------------------------------------------------------------------ Pose Guard


def test_pose_guard_distingue_tpose_apose_de_arms_down(tmp_path):
    pg = _carregar_modulo("pose_guard_test", POSE_GUARD_PATH)

    tpose = _desenhar_silhueta_tpose(tmp_path / "tpose.png")
    apose = _desenhar_silhueta_apose(tmp_path / "apose.png")
    arms_down = _desenhar_silhueta_arms_down(tmp_path / "arms_down.png")

    r_t = pg.detectar_pose_imagem(str(tpose))
    r_a = pg.detectar_pose_imagem(str(apose))
    r_d = pg.detectar_pose_imagem(str(arms_down))

    assert r_t["pose"] == "tpose_apose", r_t
    assert r_t["precisa_repose"] is False
    assert r_t["largura_ombros"] > 0.7

    assert r_a["pose"] == "tpose_apose", r_a
    assert r_a["precisa_repose"] is False
    assert r_a["razao_flanco"] > 0.25

    assert r_d["pose"] == "arms_down", r_d
    assert r_d["precisa_repose"] is True
    assert r_d["largura_ombros"] < 0.45


def test_pose_guard_decompor_silhueta_arma_recorta_espada(tmp_path):
    pg = _carregar_modulo("pose_guard_arma_test", POSE_GUARD_PATH)
    src = tmp_path / "espada.png"
    out = tmp_path / "espada_cutout.png"

    # Espada vertical centralizada em imagem com alpha transparente
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((60, 14, 68, 92), fill=(200, 205, 215, 255))
    d.rectangle((46, 92, 82, 98), fill=(210, 170, 50, 255))
    d.rectangle((61, 98, 67, 118), fill=(110, 70, 40, 255))
    # Pequeno ruido isolado no canto que deve ser descartado
    img.putpixel((2, 2), (255, 0, 0, 255))
    img.save(src)

    info = pg.decompor_silhueta_arma(str(src), str(out))
    assert info["ok"] is True
    assert out.is_file()
    with Image.open(out) as cut:
        assert cut.mode == "RGBA"
        assert cut.width < 60  # recortou margens transparentes
        assert cut.getpixel((0, 0))[3] == 0


# ------------------------------------------------------------------ Delight & PBR


def test_delight_achata_ponto_especular_e_preserva_alfa(tmp_path):
    dl = _carregar_modulo("delight_test", DELIGHT_PATH)

    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Pano azul medio uniforme com mancha especular branca no centro
    d.rectangle((16, 16, 112, 112), fill=(55, 85, 160, 255))
    d.ellipse((56, 56, 72, 72), fill=(255, 255, 255, 255))
    img.putpixel((20, 20), (55, 85, 160, 180))

    delit = dl.delight_imagem(img)
    assert delit.mode == "RGBA"
    assert delit.size == img.size
    # Canal alfa intacto
    assert delit.getpixel((0, 0))[3] == 0
    assert delit.getpixel((20, 20))[3] == 180
    assert delit.getpixel((64, 64))[3] == 255
    # Ponto especular foi achatado significativamente abaixo de 255
    assert max(delit.getpixel((64, 64))[:3]) < 225
    # Azul base permanece preservado (B dominante)
    r_b, g_b, b_b, _ = delit.getpixel((28, 28))
    assert b_b > r_b + 40 and b_b > g_b + 20


def _desenhar_placa_pbr(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    # Bloco prata com sombreamento/chanfro metalico realista
    d.rectangle((10, 10, 54, 54), fill=(180, 185, 195, 255))
    for offset in range(12, 52, 6):
        d.line((10, offset, 54, offset), fill=(225, 230, 238, 255), width=2)
        d.line((10, offset + 3, 54, offset + 3), fill=(110, 115, 125, 255), width=2)
    # Bloco ouro/latao (H ~ 43 deg, S ~ 185, V = 215)
    d.rectangle((70, 10, 114, 54), fill=(215, 170, 58, 255))
    # Bloco pano azul fosco
    d.rectangle((10, 70, 54, 114), fill=(50, 72, 138, 255))
    # Bloco pele/couro
    d.rectangle((70, 70, 114, 114), fill=(150, 95, 58, 255))


def test_estimar_mapas_pbr_metal_prata_ouro_vs_pano():
    dl = _carregar_modulo("delight_pbr_test", DELIGHT_PATH)

    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    _desenhar_placa_pbr(img)

    metallic, roughness = dl.estimar_mapas_pbr(img)
    assert metallic.mode == "L"
    assert roughness.mode == "L"
    assert metallic.getpixel((24, 24)) > 180  # prata (chanfro/armadura)
    assert metallic.getpixel((92, 32)) > 180  # ouro
    assert metallic.getpixel((32, 92)) < 30   # pano
    assert metallic.getpixel((92, 92)) < 30   # couro/pele
    assert roughness.getpixel((92, 32)) < 110  # metal liso (~0.25..0.38)
    assert roughness.getpixel((92, 92)) == 140  # couro/pele (~0.55)
    assert roughness.getpixel((32, 92)) > 180  # pano (~0.82)


def test_pbr_sem_halo_metalico_em_silhueta_sobre_cinza_neutro_128():
    """Regressao: input.png opaco sobre cinza (128,128,128) nao gera anel metalico de borda."""
    dl = _carregar_modulo("delight_halo_test", DELIGHT_PATH)
    img = Image.new("RGBA", (192, 192), (128, 128, 128, 255))
    d = ImageDraw.Draw(img)
    # Silhueta opaca com roupa branca uniforme, calca escura e fivela dourada
    d.rectangle((64, 36, 128, 96), fill=(215, 215, 218, 255))
    d.rectangle((68, 96, 124, 168), fill=(40, 45, 58, 255))
    d.rectangle((86, 92, 106, 102), fill=(215, 170, 58, 255))

    metallic, _roughness = dl.estimar_mapas_pbr(img)
    # Todo pixel de fundo (fora da caixa [64..128, 36..168]) deve ter metallic == 0
    for y in range(192):
        for x in range(192):
            if not (64 <= x <= 128 and 36 <= y <= 168):
                assert metallic.getpixel((x, y)) == 0, f"halo metalico em ({x}, {y})"
    # Borda do tecido branco uniforme contra o fundo neutro tambem fica 0
    assert metallic.getpixel((65, 50)) == 0
    assert metallic.getpixel((96, 97)) > 180  # fivela dourada continua metalica


def test_pbr_cabelo_escuro_com_brilho_nao_vira_metal_prata():
    """Regressao: mechas pretas com reflexos claros (L baixo ao redor) permanecem foscas."""
    dl = _carregar_modulo("delight_hair_test", DELIGHT_PATH)
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((24, 16, 104, 112), fill=(26, 28, 32, 255))
    for offset in range(24, 104, 10):
        d.line((30, offset, 98, offset), fill=(190, 194, 200, 255), width=2)

    metallic, roughness = dl.estimar_mapas_pbr(img)
    for y in range(20, 108):
        for x in range(30, 98):
            assert metallic.getpixel((x, y)) < 20
            assert roughness.getpixel((x, y)) > 180
