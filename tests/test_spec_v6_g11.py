"""Testes do contrato spec@6 / manifest@6, perfis AA, alpha_cards, G9 ultra e Gate G11."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

import forge3d
from forge3d import canonical, profiles, spec
from forge3d.errors import ForgeError

RAIZ = Path(__file__).resolve().parents[1]


def _glb_minimo(
    verts: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    *,
    normals: list[tuple[float, float, float]] | None = None,
    uvs: list[tuple[float, float]] | None = None,
    skins: list[dict] | None = None,
    nodes_extra: list[dict] | None = None,
    mats: list[dict] | None = None,
) -> bytes:
    """Constroi um GLB valido em memoria com malha arbitraria (ex: card aberto ou aresta-T)."""
    pos_bytes = b"".join(struct.pack("<3f", *v) for v in verts)
    uv_list = uvs or [(0.0, 0.0) if i % 3 == 0 else (1.0, 0.0) if i % 3 == 1 else (0.5, 1.0) for i in range(len(verts))]
    uv_bytes = b"".join(struct.pack("<2f", *uv) for uv in uv_list)
    norm_list = normals or [(0.0, 0.0, 1.0)] * len(verts)
    norm_bytes = b"".join(struct.pack("<3f", *n) for n in norm_list)
    idx_bytes = b"".join(struct.pack("<3H", *t) for t in tris)

    buf = bytearray()
    bvs = []
    accs = []

    def _add(raw: bytes, target: int) -> int:
        while len(buf) % 4 != 0:
            buf.append(0)
        off = len(buf)
        buf.extend(raw)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw), "target": target})
        return len(bvs) - 1

    bv_pos = _add(pos_bytes, 34962)
    bv_norm = _add(norm_bytes, 34962)
    bv_uv = _add(uv_bytes, 34962)
    bv_idx = _add(idx_bytes, 34963)
    while len(buf) % 4 != 0:
        buf.append(0)

    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    accs.append(
        {
            "bufferView": bv_pos,
            "componentType": 5126,
            "count": len(verts),
            "type": "VEC3",
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        }
    )
    accs.append({"bufferView": bv_norm, "componentType": 5126, "count": len(verts), "type": "VEC3"})
    accs.append({"bufferView": bv_uv, "componentType": 5126, "count": len(verts), "type": "VEC2"})
    accs.append(
        {"bufferView": bv_idx, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"}
    )

    nodes = [{"name": "mesh_node", "mesh": 0}]
    if nodes_extra:
        nodes.extend(nodes_extra)

    gltf: dict = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                        "indices": 3,
                        "material": 0,
                    }
                ]
            }
        ],
        "materials": mats
        or [
            {
                "name": "mat0",
                "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1.0]},
            }
        ],
        "accessors": accs,
        "bufferViews": bvs,
        "buffers": [{"byteLength": len(buf)}],
    }
    if skins:
        gltf["skins"] = skins

    json_b = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_b) % 4 != 0:
        json_b += b" "

    total = 12 + 8 + len(json_b) + 8 + len(buf)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(json_b), 0x4E4F534A)
        + json_b
        + struct.pack("<II", len(buf), 0x004E4942)
        + bytes(buf)
    )


def _cubo_fechado_glb(altura: float = 1.0) -> bytes:
    """Cubo unitario fechado centrado em XZ com base em Y=0."""
    hx, hz = 0.25, 0.25
    verts = [
        (-hx, 0.0, -hz), (hx, 0.0, -hz), (hx, altura, -hz), (-hx, altura, -hz),
        (-hx, 0.0, hz), (hx, 0.0, hz), (hx, altura, hz), (-hx, altura, hz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    return _glb_minimo(verts, tris)


def test_versao_0_9_5_e_consistente():
    assert forge3d.__version__ == "0.9.20"
    pyproject = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "0.9.20"' in pyproject


def test_perfis_aa_e_56_ossos_exatos():
    g4 = profiles.carregar("godot4")
    g4aa = profiles.carregar("godot4-aa")
    r15 = profiles.carregar("roblox-r15")
    raa = profiles.carregar("roblox-aa-80")

    assert g4["versao"] == 2
    assert g4["material"]["textura_max"] == 4096
    assert g4["material"]["filtro"] == "linear_mipmap_anisotropic"
    assert g4["validacao"]["bytes_max_kb"] == 25600
    assert "godot-humanoid-aa@1" in g4["rig"]["mapas"]
    assert "godot-humanoid-aa@1" in g4["rig"]["retarget"]

    assert g4aa["rig"]["esqueleto_padrao"] == "godot-humanoid-aa@1"
    assert g4aa["rig"]["max_ossos"] == 64
    ossos_56 = g4aa["rig"]["mapas"]["godot-humanoid-aa@1"]
    assert len(ossos_56) == 56
    assert len(set(ossos_56)) == 56
    for req in ("Jaw", "Eye.L", "Eye.R", "Cape", "Thumb1.L", "Little3.R", "Toe.R"):
        assert req in ossos_56

    assert r15["versao"] == 3
    assert r15["validacao"]["bytes_max_kb"] == 16384
    assert r15["validacao"]["triangulos_por_parte_max"] == 16000
    assert r15["validacao"]["triangulos_por_parte_max_ultra"] == 18000

    assert raa["rig"]["max_ossos"] == 64
    assert len(raa["rig"]["mapas"]["quadruped@1"]) == 23
    assert len(raa["rig"]["mapas"]["winged_mount@1"]) == 31
    assert raa["rig"]["mapas"]["quadruped@1"] == g4["rig"]["mapas"]["quadruped@1"]
    assert raa["rig"]["mapas"]["winged_mount@1"] == g4["rig"]["mapas"]["winged_mount@1"]
    assert "WingArm.L" in raa["rig"]["mapas"]["winged_mount@1"]


def test_limite_tri_qualidade_e_orcamento_cena_perfil():
    raa = profiles.carregar("roblox-aa-80")
    assert profiles.limite_tri_qualidade(raa, "prop_estatico", "standard") == 5000
    assert profiles.limite_tri_qualidade(raa, "prop_estatico", "hero") == 10000
    assert profiles.limite_tri_qualidade(raa, "prop_estatico", "ultra") == 16000
    assert profiles.limite_tri_qualidade(raa, "modulo_cenario", "ultra") == 16000
    assert profiles.limite_tri_hero(raa, "personagem_humanoide") == 14000

    orc = profiles.orcamento_cena_perfil(raa, {"orcamento_cena": {"triangulos_max": 350000}})
    assert orc["triangulos_cena_max"] == 350000
    assert orc["draw_calls_cena_max"] == 400
    assert orc["vram_texturas_mb_max"] == 200.0


def test_spec_v6_aceita_campos_novos_e_entra_no_cache():
    for campo in ("detalhe_alto", "pbr_zonas", "render_fidelity_roblox", "alpha_cards", "smart_fit", "referencia_estilo"):
        assert campo in spec.CAMPOS_CANONICOS_ITEM

    doc_base = {
        "schema": "forge3d/spec@6",
        "projeto": "citadel_test",
        "perfil": "godot4-aa",
        "destino_exportacao": "~/.local/state/forge3d/saida/spec6",
        "orcamento_cena": {"triangulos_max": 400000, "draw_calls_max": 400, "vram_mb_max": 200},
        "roblox_render": {
            "lighting_technology": "Future",
            "render_fidelity_padrao": "Precise",
            "surface_appearance": True,
            "strip_embedded_textures_glb": True,
        },
        "lote": [
            {
                "id": "hero.knight.01",
                "tipo": "personagem_humanoide",
                "rota": "blocky",
                "altura_metros": 1.85,
                "auto_rig": True,
                "esqueleto": "godot-humanoid-aa@1",
                "qualidade": "ultra",
                "alpha_cards": True,
                "quantidade_cena": 2,
                "render_fidelity_roblox": "Precise",
                "detalhe_alto": {
                    "ativo": True,
                    "subdiv_niveis": 2,
                    "chanfro_bevel_m": 0.008,
                    "crease_angulo_graus": 38.0,
                    "ao_cavidade_forca": 0.35,
                },
                "pbr_zonas": [
                    {"nome": "armadura", "cor_hex": "#707880", "preset": "aco_forjado"}
                ],
                "smart_fit": {"folga_m": 0.0015},
            }
        ],
    }
    prep, perfil, _avisos = spec.preparar(doc_base)
    it = prep["lote"][0]
    assert it["limite_triangulos"] == 28000
    assert it["esqueleto"] == "godot-humanoid-aa@1"

    k1 = canonical.chave_cache(spec.resolver_item(it), "0.9.0", {"blocky": "0.1"}, perfil)
    it_mod = dict(it)
    it_mod["alpha_cards"] = False
    k2 = canonical.chave_cache(spec.resolver_item(it_mod), "0.9.0", {"blocky": "0.1"}, perfil)
    assert k1 != k2

    with pytest.raises(ForgeError):
        spec.preparar({**doc_base, "orcamento_cena": {"triangulos_max": 100}})


def test_spec_v6_b23_referencia_estilo(tmp_path):
    ref_png = tmp_path / "style_sheet.png"
    ref_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)

    def _doc(provider: str, ref: str) -> dict:
        return {
            "schema": "forge3d/spec@6",
            "projeto": "teste_ref_estilo",
            "perfil": "godot4-aa",
            "destino_exportacao": "~/.local/state/forge3d/saida/spec6",
            "lote": [
                {
                    "id": "espada.ref.01",
                    "tipo": "prop_estatico",
                    "rota": "mesh",
                    "prompt": "espada de cristal arcano",
                    "altura_metros": 0.9,
                    "seed": 7,
                    "provider_conceito": provider,
                    "referencia_estilo": ref,
                }
            ],
        }

    prep, _perfil, _avisos = spec.preparar(_doc("gemini", str(ref_png)))
    assert prep["lote"][0]["referencia_estilo"] == str(ref_png)
    assert "referencia_estilo_hash" in spec.resolver_item(prep["lote"][0])

    # B23: provider sd15/higgsfield nao suporta referencia de estilo
    for provider_ruim in ("sd15", "higgsfield"):
        with pytest.raises(ForgeError) as exc:
            spec.preparar(_doc(provider_ruim, str(ref_png)))
        assert any(e.get("regra") == "B23" for e in exc.value.detalhes["erros"])

    # B23: arquivo inexistente
    with pytest.raises(ForgeError) as exc2:
        spec.preparar(_doc("gemini", str(tmp_path / "nao_existe.png")))
    assert any(e.get("regra") == "B23" for e in exc2.value.detalhes["erros"])

    # B23: rota fora de mesh
    doc_blocky = _doc("gemini", str(ref_png))
    doc_blocky["lote"][0]["rota"] = "blocky"
    with pytest.raises(ForgeError) as exc3:
        spec.preparar(doc_blocky)
    assert any(e.get("regra") == "B23" for e in exc3.value.detalhes["erros"])

    # B23 (D-01): origem + referencia_estilo sao mutuamente exclusivos
    # (origem e input do i23d; referencia ancora o concept, que nao roda com origem)
    origem_png = tmp_path / "entrada.png"
    origem_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
    doc_origem = _doc("gemini", str(ref_png))
    doc_origem["lote"][0]["origem"] = str(origem_png)
    with pytest.raises(ForgeError) as exc4:
        spec.preparar(doc_origem)
    assert any(e.get("regra") == "B23" for e in exc4.value.detalhes["erros"])


def test_spec_v6_b24_esqueleto_x_tipo_incompativel():
    def _doc(tipo: str, esqueleto: str) -> dict:
        return {
            "schema": "forge3d/spec@6",
            "projeto": "teste_b24",
            "perfil": "godot4-aa",
            "destino_exportacao": "~/.local/state/forge3d/saida/b24",
            "lote": [
                {
                    "id": "criatura.b24.01",
                    "tipo": tipo,
                    "rota": "mesh",
                    "prompt": "criatura de teste",
                    "altura_metros": 1.5,
                    "seed": 7,
                    "auto_rig": True,
                    "esqueleto": esqueleto,
                }
            ],
        }

    # humanoide em criatura alada/quadrupede/montaria -> B24
    for tipo_ruim in ("criatura_alada", "criatura_quadrupede", "montaria"):
        with pytest.raises(ForgeError) as exc:
            spec.preparar(_doc(tipo_ruim, "godot-humanoid@1"))
        assert any(e.get("regra") == "B24" for e in exc.value.detalhes["erros"])

    # criatura em personagem_humanoide -> B24
    with pytest.raises(ForgeError) as exc2:
        spec.preparar(_doc("personagem_humanoide", "quadruped@1"))
    assert any(e.get("regra") == "B24" for e in exc2.value.detalhes["erros"])

    # D-02: "criatura" generico + esqueleto humanoide explicito e valido (mob bipede)
    prep, _perfil, _avisos = spec.preparar(_doc("criatura", "godot-humanoid-aa@1"))
    assert prep["lote"][0]["esqueleto"] == "godot-humanoid-aa@1"
