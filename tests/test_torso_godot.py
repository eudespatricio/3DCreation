"""Torso godot. """

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from forge3d import sync_godot, sync_godot_sidecars, upload_glb
from tests.test_torso_decimate_front_feather_sss import (
    _POST_IMPORT_GD,
    _POST_IMPORT_MATERIALS_GD,
    _exigir_godot,
    _ler_params_import,
    _rodar_godot,
)
from tests.test_torso_decimate_front_feather_sss import (
    _isolar_forge3d as _isolar_forge3d,
)

# =====================================================================
# Target 4: Godot & Roblox wiring
# =====================================================================


@pytest.mark.parametrize("nome_arq", ["lyra_sss.png", "sss.png"])
def test_sync_godot_sidecars_sss_linear_sem_normal_map(tmp_path: Path, nome_arq: str) -> None:
    png_path = tmp_path / nome_arq
    Image.new("L", (8, 8), 128).save(png_path, format="PNG")
    sidecars = sync_godot_sidecars.aplicar_sidecars_godot(png_path, "test-sss")
    imp = Path(f"{png_path}.import")
    assert sidecars == [imp.resolve(strict=False)] and imp.is_file()

    params = _ler_params_import(imp)
    assert params["process/hdr_as_srgb"] == "false"
    assert params["compress/normal_map"] == "0"
    assert params["compress/mode"] == "2"

    # Existing stale .import gets corrected
    imp.write_text(
        '[remap]\n\nimporter="texture"\ntype="CompressedTexture2D"\n\n[params]\n\nprocess/hdr_as_srgb=true\ncompress/normal_map=1\n',
        encoding="utf-8",
    )
    sync_godot_sidecars.aplicar_sidecars_godot(png_path, "test-sss-fix")
    params_fix = _ler_params_import(imp)
    assert params_fix["process/hdr_as_srgb"] == "false"
    assert params_fix["compress/normal_map"] == "0"

    # Contrast with normal and baseColor
    norm_path = tmp_path / "lyra_normal.png"
    bc_path = tmp_path / "lyra_baseColor.png"
    Image.new("RGB", (8, 8), (128, 128, 255)).save(norm_path, format="PNG")
    Image.new("RGB", (8, 8), (180, 140, 120)).save(bc_path, format="PNG")
    sync_godot_sidecars.aplicar_sidecars_godot(norm_path, "test-nm")
    sync_godot_sidecars.aplicar_sidecars_godot(bc_path, "test-bc")
    assert _ler_params_import(Path(f"{norm_path}.import"))["compress/normal_map"] == "1"
    bc_params = _ler_params_import(Path(f"{bc_path}.import"))
    assert bc_params["compress/normal_map"] == "0"
    assert "process/hdr_as_srgb" not in bc_params


def test_sync_godot_index_registra_sss_sem_sobrescrever_basecolor(tmp_path: Path) -> None:
    destino_gd = tmp_path / "Forge3DAssets.gd"
    recs = [
        {
            "asset_id": "lyra.sss.antes",
            "perfil": "godot4-aa",
            "files": [
                {"caminho": "lyra.glb", "papel": "mesh"},
                {"caminho": "lyra_sss.png", "papel": "textura"},
                {"caminho": "lyra_emissive.png", "papel": "textura"},
                {"caminho": "lyra_baseColor.png", "papel": "textura"},
                {"caminho": "lyra_normal.png", "papel": "normal"},
                {"caminho": "lyra_orm.png", "papel": "orm"},
            ],
        },
        {
            "asset_id": "lyra.sss.depois",
            "perfil": "godot4-aa",
            "files": [
                {"caminho": "hero.glb", "papel": "mesh"},
                {"caminho": "baseColor.png", "papel": "textura"},
                {"caminho": "sss.png", "papel": "textura"},
            ],
        },
    ]
    res = sync_godot.gerar_assets_gd(recs, destino_gd, res_prefix="res://assets")
    assert res["ok"] is True and res["total"] == 2

    tex_antes = res["assets"]["lyra.sss.antes"]["textures"]
    assert tex_antes["sss"] == "res://assets/lyra_sss.png"
    assert tex_antes["emissive"] == "res://assets/lyra_emissive.png"
    assert tex_antes["baseColor"] == "res://assets/lyra_baseColor.png"
    assert tex_antes["normal"] == "res://assets/lyra_normal.png"
    assert tex_antes["orm"] == "res://assets/lyra_orm.png"

    tex_depois = res["assets"]["lyra.sss.depois"]["textures"]
    assert tex_depois["sss"] == "res://assets/sss.png"
    assert tex_depois["baseColor"] == "res://assets/baseColor.png"

    gd_text = destino_gd.read_text(encoding="utf-8")
    assert '"sss": "res://assets/lyra_sss.png"' in gd_text
    assert '"baseColor": "res://assets/lyra_baseColor.png"' in gd_text


def test_upload_glb_inferir_papel_textura_roblox_ignora_sss() -> None:
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("nested/dir/lyra_sss.png", "textura") is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", None) is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_sss.png", "sss") is None
    assert upload_glb.inferir_papel_textura_roblox("lyra_baseColor.png", "textura") == "ColorMap"
    assert upload_glb.inferir_papel_textura_roblox("lyra_orm.png", "orm") == "OrmPacked"


def _construir_glb_2_superficies(caminho: Path) -> None:
    verts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    norms = [(0.0, 0.0, 1.0)] * 3
    uvs = [(0.1, 0.1), (0.9, 0.1), (0.1, 0.9)]
    tris = [(0, 1, 2)]
    dados = bytearray()
    views: list[dict[str, Any]] = []

    def add_view(blob: bytes, target: int) -> int:
        dados.extend(b"\x00" * ((-len(dados)) % 4))
        off = len(dados)
        dados.extend(blob)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob), "target": target})
        return len(views) - 1

    accs = [
        {"bufferView": add_view(b"".join(struct.pack("<3f", *p) for p in verts), 34962), "componentType": 5126, "count": 3, "type": "VEC3", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 0.0]},
        {"bufferView": add_view(b"".join(struct.pack("<3f", *n) for n in norms), 34962), "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": add_view(b"".join(struct.pack("<2f", *u) for u in uvs), 34962), "componentType": 5126, "count": 3, "type": "VEC2"},
        {"bufferView": add_view(b"".join(struct.pack("<3H", *t) for t in tris), 34963), "componentType": 5123, "count": 3, "type": "SCALAR"},
    ]
    gltf: dict[str, Any] = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "LyraBody", "mesh": 0}],
        "meshes": [{
            "name": "LyraMesh",
            "primitives": [
                {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0},
                {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 1},
            ],
        }],
        "materials": [
            {"name": "SkinMat", "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.6, 0.5, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.5}},
            {"name": "ArmorMat", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.75, 1.0], "metallicFactor": 0.9, "roughnessFactor": 0.25}},
        ],
        "accessors": accs,
        "bufferViews": views,
        "buffers": [{"byteLength": len(dados)}],
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((-len(jb)) % 4)
    bb = bytes(dados) + b"\x00" * ((-len(dados)) % 4)
    raw = struct.pack("<3I", 0x46546C67, 2, 28 + len(jb) + len(bb)) + struct.pack("<2I", len(jb), 0x4E4F534A) + jb + struct.pack("<2I", len(bb), 0x004E4942) + bb
    caminho.write_bytes(raw)


def test_godot_headless_post_import_sss_e_compatibilidade(tmp_path: Path) -> None:
    godot = _exigir_godot()
    asset_dir = tmp_path / "asset"
    fallback_dir = tmp_path / "fallback"
    asset_dir.mkdir()
    fallback_dir.mkdir()

    glb_path = asset_dir / "lyra.glb"
    _construir_glb_2_superficies(glb_path)
    bc_path = asset_dir / "lyra_baseColor.png"
    nm_path = asset_dir / "lyra_normal.png"
    orm_path = asset_dir / "lyra_orm.png"
    em_path = asset_dir / "lyra_emissive.png"
    sss_path = asset_dir / "lyra_sss.png"
    Image.new("RGBA", (16, 16), (200, 150, 120, 255)).save(bc_path, format="PNG")
    Image.new("RGB", (16, 16), (128, 128, 255)).save(nm_path, format="PNG")
    Image.new("RGB", (16, 16), (220, 130, 0)).save(orm_path, format="PNG")
    Image.new("RGB", (16, 16), (40, 180, 220)).save(em_path, format="PNG")
    Image.new("RGB", (16, 16), (180, 180, 180)).save(sss_path, format="PNG")

    fb_glb = fallback_dir / "hero.glb"
    fb_sss = fallback_dir / "sss.png"
    fb_glb.write_bytes(b"")
    Image.new("RGB", (16, 16), (150, 150, 150)).save(fb_sss, format="PNG")

    # Manifest written next to GLB with _sss.png and _emissive.png BEFORE _baseColor.png under papel="textura"
    manifesto = {
        "schema": "forge3d/manifest@7",
        "asset_id": "lyra",
        "tipo": "personagem_humanoide",
        "rota": "mesh",
        "perfil": "godot4-aa",
        "files": [
            {"caminho": "lyra.glb", "papel": "mesh"},
            {"caminho": "lyra_sss.png", "papel": "textura"},
            {"caminho": "lyra_emissive.png", "papel": "textura"},
            {"caminho": "lyra_baseColor.png", "papel": "textura"},
            {"caminho": "lyra_normal.png", "papel": "normal"},
            {"caminho": "lyra_orm.png", "papel": "orm"},
        ],
    }
    (asset_dir / "lyra.manifest.json").write_text(json.dumps(manifesto), encoding="utf-8")

    check_gd = tmp_path / "check_sss.gd"
    check_gd.write_text(
        f"""extends SceneTree
const PostImport := preload({str(_POST_IMPORT_GD)!r})
const Materials := preload({str(_POST_IMPORT_MATERIALS_GD)!r})

func _fail(msg: String, n: Node = null) -> void:
\tprinterr("SSS_GD_FAIL: " + msg)
\tif n != null:
\t\tn.free()
\tquit(1)

func _mk_tex(col: Color) -> Texture2D:
\tvar img := Image.create(8, 8, false, Image.FORMAT_RGBA8)
\timg.fill(col)
\treturn ImageTexture.create_from_image(img)

func _initialize() -> void:
\tvar orm_tex := _mk_tex(Color(0.9, 0.5, 0.0, 1.0))
\tvar nm_tex := _mk_tex(Color(0.5, 0.5, 1.0, 1.0))
\tvar bc_tex := _mk_tex(Color(0.8, 0.6, 0.5, 1.0))
\tvar em_tex := _mk_tex(Color(0.1, 0.7, 0.9, 1.0))
\tvar sss_tex := _mk_tex(Color(0.75, 0.75, 0.75, 1.0))

\t# 1. 5-arg legacy call preserves SSS disabled
\tvar m5 := PostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false)
\tif not (m5 is ORMMaterial3D): _fail("5-arg nao virou ORMMaterial3D"); return
\tif (m5 as BaseMaterial3D).subsurf_scatter_enabled: _fail("5-arg habilitou SSS indevidamente"); return

\t# 2. 6-arg call enables emission and preserves SSS disabled
\tvar m6 := PostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false, em_tex)
\tvar bm6 := m6 as BaseMaterial3D
\tif not bm6.emission_enabled or bm6.emission_texture != em_tex: _fail("6-arg emission falhou"); return
\tif bm6.subsurf_scatter_enabled: _fail("6-arg habilitou SSS indevidamente"); return

\t# 3. 7-arg call with sss_tex (both ORMMaterial3D and StandardMaterial3D)
\tfor caso in [
\t\tPostImport._processar_material(StandardMaterial3D.new(), orm_tex, nm_tex, bc_tex, false, null, sss_tex),
\t\tPostImport._processar_material(StandardMaterial3D.new(), null, nm_tex, bc_tex, false, null, sss_tex),
\t]:
\t\tvar bm := caso as BaseMaterial3D
\t\tif not bm.subsurf_scatter_enabled or not bm.subsurf_scatter_skin_mode: _fail("7-arg SSS/skin_mode false"); return
\t\tif bm.subsurf_scatter_texture != sss_tex: _fail("7-arg subsurf_scatter_texture errado"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_strength, 0.35): _fail("7-arg strength != 0.35"); return
\t\tif not bm.subsurf_scatter_transmittance_enabled: _fail("7-arg transmittance_enabled false"); return
\t\tif bm.subsurf_scatter_transmittance_texture != sss_tex: _fail("7-arg transmittance_texture errado"); return
\t\tif not bm.subsurf_scatter_transmittance_color.is_equal_approx(Color(0.85, 0.32, 0.18, 1.0)): _fail("7-arg transmittance_color errado"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_transmittance_depth, 0.15): _fail("7-arg transmittance_depth != 0.15"); return
\t\tif not is_equal_approx(bm.subsurf_scatter_transmittance_boost, 0.25): _fail("7-arg transmittance_boost != 0.25"); return

\t# 4. _caminho_textura_irma ignores _sss.png/_emissive.png while _caminho_textura_sss resolves it
\tvar glb := {str(glb_path)!r}
\tvar man_tex := {{
\t\t"asset_id": "lyra",
\t\t"files": [
\t\t\t{{"caminho": "lyra_sss.png", "papel": "textura"}},
\t\t\t{{"caminho": "lyra_emissive.png", "papel": "textura"}},
\t\t\t{{"caminho": "lyra_baseColor.png", "papel": "textura"}},
\t\t],
\t}}
\tvar resolved_bc := Materials._caminho_textura_irma(glb, man_tex, "textura", "_baseColor.png")
\tif resolved_bc != {str(bc_path)!r}: _fail("irma retornou " + resolved_bc); return
\tvar resolved_sss := PostImport._caminho_textura_sss(glb, man_tex)
\tif resolved_sss != {str(sss_path)!r}: _fail("sss (papel=textura) retornou " + resolved_sss); return

\tvar man_only_sss := {{"asset_id": "lyra", "files": [{{"caminho": "lyra_sss.png", "papel": "textura"}}]}}
\tvar resolved_bc_fb := Materials._caminho_textura_irma(glb, man_only_sss, "textura", "_baseColor.png")
\tif resolved_bc_fb != {str(bc_path)!r}: _fail("irma fallback retornou " + resolved_bc_fb); return

\tvar man_papel_sss := {{"asset_id": "lyra", "files": [{{"caminho": "lyra_sss.png", "papel": "sss"}}]}}
\tif PostImport._caminho_textura_sss(glb, man_papel_sss) != {str(sss_path)!r}: _fail("sss (papel=sss) falhou"); return
\tif PostImport._caminho_textura_sss({str(fb_glb)!r}, {{}}) != {str(fb_sss)!r}: _fail("sss fallback sss.png falhou"); return

\t# 5. End-to-end GLB scene import wiring via PostImport.aplicar
\tvar doc := GLTFDocument.new()
\tvar st := GLTFState.new()
\tif doc.append_from_file(glb, st) != OK: _fail("append_from_file falhou"); return
\tvar cena := doc.generate_scene(st)
\tPostImport.aplicar(cena, glb)
\tvar mis := cena.find_children("*", "MeshInstance3D", true, false)
\tif mis.size() != 1: _fail("esperado 1 MeshInstance3D", cena); return
\tvar mesh := (mis[0] as MeshInstance3D).mesh
\tvar m_skin := mesh.surface_get_material(0) as BaseMaterial3D
\tvar m_armor := mesh.surface_get_material(1) as BaseMaterial3D
\tif m_skin == null or not m_skin.subsurf_scatter_enabled or m_skin.subsurf_scatter_texture == null:
\t\t_fail("superficie 0 sem SSS apos PostImport.aplicar", cena); return
\tif m_armor == null or m_armor.subsurf_scatter_enabled:
\t\t_fail("superficie metalica 1 recebeu SSS indevidamente", cena); return
\tcena.free()
\tprint("GODOT_SSS_WIRING_OK")
\tquit(0)
""",
        encoding="utf-8",
    )
    proc = _rodar_godot(godot, ["--script", str(check_gd)], tmp_path)
    assert proc.returncode == 0 and "GODOT_SSS_WIRING_OK" in proc.stdout, f"STDOUT={proc.stdout}\nSTDERR={proc.stderr}"
