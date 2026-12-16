"""Cloud concept preflight. """

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from forge3d.errors import ForgeError
from forge3d.providers import cloud_ai, concept
from tests.test_cloud_connectors import (
    RAIZ,
    _png_bytes_rgba,
)


def test_spec_v6_subrotas_vistas_plan_budget_e_post_forward(tmp_path):
    from forge3d import plan_budget, post, profiles, spec

    ref_png = tmp_path / "ref.png"
    ref_png.write_bytes(_png_bytes_rgba((10, 20, 30, 255)))
    doc = {
        "schema": "forge3d/spec@6",
        "projeto": "m4_subrotas",
        "perfil": "godot4",
        "destino_exportacao": "~/.local/state/forge3d/saida/m4_sub",
        "lote": [
            {
                "id": "sub.i23d.01",
                "tipo": "prop_equipavel",
                "parte": "elmo",
                "rota": "i23d",
                "origem": str(ref_png),
                "prompt": "winged paladin helm",
                "seed": 11,
                "altura_metros": 0.35,
                "pivot": "base",
            },
            {
                "id": "sub.tmpl.01",
                "tipo": "personagem_humanoide",
                "rota": "template",
                "prompt": "paladin knight",
                "seed": 12,
                "altura_metros": 1.8,
                "pivot": "base",
                "vistas": 4,
                "referencia_estilo": str(ref_png),
            },
            {
                "id": "sub.proc.01",
                "tipo": "criatura_quadrupede",
                "rota": "procedural",
                "prompt": "stone hound",
                "seed": 13,
                "altura_metros": 1.2,
                "pivot": "base",
            },
            {
                "id": "sub.ext2d.01",
                "tipo": "prop_equipavel",
                "parte": "arma",
                "rota": "extrude_2d",
                "origem": str(ref_png),
                "prompt": "runed sword",
                "seed": 14,
                "altura_metros": 1.0,
                "pivot": "empunhadura",
            },
        ],
    }
    prep, perfil, _avisos = spec.preparar(doc)
    assert [it["rota"] for it in prep["lote"]] == ["i23d", "template", "procedural", "extrude_2d"]
    res_tmpl = spec.resolver_item(prep["lote"][1])
    assert res_tmpl["vistas"] == 4
    res_i23d = spec.resolver_item(prep["lote"][0])
    assert "origem_hash" in res_i23d

    orc = plan_budget.estimar_orcamento_cena(prep, perfil)
    fontes = {it["id"]: it["fonte"] for it in orc["estimativa"]["itens"]}
    assert fontes["sub.i23d.01"] == "i23d_heuristica"
    assert fontes["sub.tmpl.01"] == "template_humanoide"
    assert fontes["sub.proc.01"].startswith("procedural_")
    assert fontes["sub.ext2d.01"] == "extrude_2d"

    job_prep = post._preparar_job(
        {
            "saida_dir": str(tmp_path),
            "item": {"id": "sub.tmpl.01", "vistas": 4, "vistas_ortograficas": {"front": "a.png"}},
        }
    )
    assert job_prep["vistas"] == 4
    assert job_prep["vistas_ortograficas"] == {"front": "a.png"}
    assert post.PIPELINE_VERSION == "0.9.20"
    assert profiles.carregar("godot4")["perfil"] == "godot4"


def _desenhar_turntable_sintetico(
    caminho: Path,
    *,
    cor_testa: tuple[int, int, int, int] = (220, 175, 145, 255),
    cor_bochecha: tuple[int, int, int, int] = (220, 175, 145, 255),
    cor_perna_esq: tuple[int, int, int, int] = (60, 95, 165, 255),
    cor_perna_dir: tuple[int, int, int, int] = (60, 95, 165, 255),
) -> Path:
    from PIL import ImageDraw

    qw, qh = 160, 200
    bg = (110, 114, 120, 255)
    sheet = Image.new("RGBA", (qw * 2, qh * 2), bg)
    draw = ImageDraw.Draw(sheet)

    def _desenhar_humanoide(ox: int, oy: int, frontal_ou_costas: bool) -> None:
        # Cabeca (y: 20..52, cx: 80 -> w_box ~ 44..116)
        draw.rectangle((ox + 68, oy + 20, ox + 92, oy + 35), fill=cor_testa)
        draw.rectangle((ox + 66, oy + 36, ox + 94, oy + 52), fill=cor_bochecha)
        # Torso + bracos (y: 53..115)
        draw.rectangle((ox + 54, oy + 53, ox + 106, oy + 115), fill=(95, 115, 140, 255))
        # Pernas (y: 116..180)
        if frontal_ou_costas:
            draw.rectangle((ox + 60, oy + 116, ox + 75, oy + 180), fill=cor_perna_esq)
            draw.rectangle((ox + 85, oy + 116, ox + 100, oy + 180), fill=cor_perna_dir)
        else:
            draw.rectangle((ox + 70, oy + 116, ox + 90, oy + 180), fill=cor_perna_esq)

    _desenhar_humanoide(0, 0, True)         # TL: front
    _desenhar_humanoide(qw, 0, False)       # TR: right
    _desenhar_humanoide(0, qh, True)        # BL: back
    _desenhar_humanoide(qw, qh, False)      # BR: 3/4
    sheet.save(caminho, format="PNG")
    return caminho


def test_visual_qa_critic_aprova_limpo_e_reprova_defeitos(tmp_path):
    import importlib.util

    spec_vqa = importlib.util.spec_from_file_location(
        "visual_qa_critic_mod", RAIZ / "tools" / "visual_qa_critic.py"
    )
    assert spec_vqa and spec_vqa.loader
    vqa = importlib.util.module_from_spec(spec_vqa)
    spec_vqa.loader.exec_module(vqa)

    limpo_png = _desenhar_turntable_sintetico(tmp_path / "limpo.png")
    res_ok = vqa.avaliar_turntable_png(limpo_png)
    assert res_ok["aprovado"] is True
    assert res_ok["layout"] == "turntable"
    assert res_ok["defeitos"] == []
    assert vqa.main([str(limpo_png), "--json"]) == 0

    testa_preta_png = _desenhar_turntable_sintetico(
        tmp_path / "testa_preta.png",
        cor_testa=(8, 8, 10, 255),
    )
    res_testa = vqa.avaliar_turntable_png(testa_preta_png)
    assert res_testa["aprovado"] is False
    assert any("forehead_smear" in d for d in res_testa["defeitos"])
    assert vqa.main([str(testa_preta_png)]) == 1

    perna_assim_png = _desenhar_turntable_sintetico(
        tmp_path / "perna_assim.png",
        cor_perna_esq=(210, 35, 35, 255),
        cor_perna_dir=(30, 55, 190, 255),
    )
    res_perna = vqa.avaliar_turntable_png(perna_assim_png)
    assert res_perna["aprovado"] is False
    assert any("leg_asymmetry" in d for d in res_perna["defeitos"])
    assert vqa.main([str(perna_assim_png)]) == 1

    # Regressao V1 + V2: detecta intrusao escura nas botas e perda de textura na faixa inferior da tunica
    v1_v2_png = tmp_path / "defeitos_v1_v2.png"
    with Image.open(limpo_png) as base_sh:
        sh_v12 = base_sh.copy()
    px_sh = sh_v12.load()
    assert px_sh is not None
    # No quadrante frontal (0..160, 0..200), bbox y=20..180 (fh=161):
    # - Texturiza tunica superior (y=55..73) com padrao espinha de peixe e mantem tunica inferior (y=78..96) lisa
    for y_t in range(53, 110):
        for x_t in range(54, 106):
            if y_t < 75:
                delta_t = 14 if ((x_t + y_t) % 2 == 0) else -14
                px_sh[x_t, y_t] = (45 + delta_t, 70 + delta_t, 105 + delta_t, 255)
            else:
                px_sh[x_t, y_t] = (45, 70, 105, 255)
    # - Calca escura (y=114..134) + botas de couro quente (y=140..172) com espinho escuro (V1)
    for y_l in range(114, 136):
        for x_l in list(range(60, 76)) + list(range(85, 101)):
            px_sh[x_l, y_l] = (32, 30, 30, 255)
    for y_b in range(140, 173):
        for x_b in list(range(60, 76)) + list(range(85, 101)):
            px_sh[x_b, y_b] = (112, 64, 38, 255)
    for y_sp in range(142, 152):
        for x_sp in (66, 67, 68, 91, 92, 93):
            px_sh[x_sp, y_sp] = (28, 26, 26, 255)
    sh_v12.save(v1_v2_png, format="PNG")
    res_v12 = vqa.avaliar_turntable_png(v1_v2_png)
    assert res_v12["aprovado"] is False
    assert any("boot_interpenetration" in d for d in res_v12["defeitos"]), res_v12
    assert any("tunic_texture_step" in d for d in res_v12["defeitos"]), res_v12


def test_spec_v6_origem_espacos_em_branco_rejeitada(tmp_path):
    from forge3d import profiles, spec, spec_regras

    for rota in ("i23d", "extrude_2d", "template", "import"):
        doc = {
            "schema": "forge3d/spec@6",
            "projeto": "p_ws",
            "perfil": "godot4",
            "destino_exportacao": str(tmp_path / "out"),
            "lote": [
                {
                    "id": f"a.{rota}",
                    "tipo": "prop_estatico",
                    "rota": rota,
                    "altura_metros": 1.0,
                    "origem": "   ",
                }
            ],
        }
        with pytest.raises(ForgeError) as exc:
            spec.preparar(doc)
        assert exc.value.codigo == "FORGE-E-SPEC"

        perfil = profiles.carregar("godot4")
        with pytest.raises(ForgeError) as exc_reg:
            spec_regras.regras_negocio(doc, perfil)
        assert exc_reg.value.codigo == "FORGE-E-SPEC"


def test_concept_preflight_1arg_monkeypatch_e_vistas4_imagen(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "test_key_preflight")
    monkeypatch.setenv("FORGE3D_GEMINI_MODELO", "imagen-3.0-generate-002")
    ok_v4, razao_v4 = concept.ConceptProvider().preflight(
        {"id": "v4.img", "prompt": "knight", "provider_conceito": "gemini", "vistas": 4}
    )
    assert ok_v4 is False
    assert "gemini-*" in razao_v4

    monkeypatch.setattr(concept, "preflight", lambda item: (True, f"ok:{item}"))
    assert concept.ConceptProvider().preflight() == (True, "ok:None")

    def fake_run(comando, **_kwargs):
        saida = Path(comando[comando.index("--saida") + 1])
        res_path = Path(comando[comando.index("--resultado") + 1])
        Image.new("RGB", (32, 32), (100, 120, 140)).save(saida)
        res_path.write_text(json.dumps({"ok": True, "modelo": "sd15", "seed": 1}), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(concept.subprocess, "run", fake_run)
    res = concept.ConceptProvider().gerar(
        {"id": "c.sd15", "prompt": "knight", "provider_conceito": "sd15"},
        tmp_path / "sd15_1arg",
    )
    assert res["png"].is_file()


def test_concept_negativo_map_invalido_sem_id_seed_nulo_e_mime_magic(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE3D_CONCEPT_NEGATIVO_MAP", "{bad_json")
    with pytest.raises(ValueError, match="FORGE3D_CONCEPT_NEGATIVO_MAP"):
        concept.negativo_efetivo({"prompt": "knight"})

    monkeypatch.setenv("FORGE3D_CONCEPT_NEGATIVO_MAP", "[1, 2, 3]")
    with pytest.raises(ValueError, match="objeto JSON"):
        concept.negativo_efetivo({"prompt": "knight"})

    monkeypatch.delenv("FORGE3D_CONCEPT_NEGATIVO_MAP", raising=False)
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "AIza_TEST_SEED_MIME")
    monkeypatch.delenv("FORGE3D_GEMINI_MODELO", raising=False)

    with pytest.raises(ForgeError) as exc_seed:
        concept.ConceptProvider().gerar(
            {"prompt": "knight", "provider_conceito": "gemini", "seed": None},
            tmp_path / "seed_none",
        )
    assert exc_seed.value.codigo == "FORGE-E-PROVIDER-RUN"

    b64_out = base64.b64encode(_png_bytes_rgba((50, 100, 150, 255))).decode("ascii")
    mimes: list[str] = []

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {"steps": [{"type": "model_output", "content": [{"type": "image", "data": b64_out}]}]}
            ).encode("utf-8")

    def fake_urlopen(req, timeout=120):
        body = json.loads(req.data.decode("utf-8"))
        mimes.append(body["input"][1]["mime_type"])
        return _FakeResp()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen)
    jpg_ref = tmp_path / "ref.jpg"
    buf_jpg = io.BytesIO()
    Image.new("RGB", (16, 16), (20, 30, 40)).save(buf_jpg, format="JPEG")
    jpg_ref.write_bytes(buf_jpg.getvalue())
    cloud_ai.gerar_conceito_gemini("knight", "", 1, tmp_path / "o1.png", referencia_png=jpg_ref)

    webp_ref = tmp_path / "ref.webp"
    webp_ref.write_bytes(b"RIFF\x10\x00\x00\x00WEBPVP8 ")
    cloud_ai.gerar_conceito_gemini("knight", "", 2, tmp_path / "o2.png", referencia_png=webp_ref)
    assert mimes == ["image/jpeg", "image/webp"]


def test_plan_budget_rig_modo_none_e_template_nao_organico(tmp_path):
    from forge3d import plan_budget, profiles, spec

    doc = {
        "schema": "forge3d/spec@6",
        "projeto": "p_rig_none",
        "perfil": "godot4-aa",
        "destino_exportacao": str(tmp_path / "out"),
        "orcamento_cena": {"triangulos_max": 400000, "draw_calls_max": 50, "vram_mb_max": 200},
        "lote": [
            {
                "id": "prop.crate.01",
                "tipo": "prop_estatico",
                "rota": "blocky",
                "altura_metros": 1.0,
                "quantidade_cena": 100,
                "rig": {"modo": "none"},
            }
        ],
    }
    s, p, _ = spec.preparar(doc)
    orc = plan_budget.estimar_orcamento_cena(s, p)
    assert orc["estimativa"]["itens"][0]["skinned"] is False
    assert orc["estimativa"]["draw_calls_estimados"] == 1
    assert orc["estimativa"]["status"] == "ok"

    perfil = profiles.carregar("godot4-aa")
    est_prop = plan_budget._estimar_item_calibrado(
        {"id": "t.prop", "tipo": "prop_estatico", "rota": "template", "limite_triangulos": 1000},
        {"schema": "forge3d/spec@6"},
        perfil,
    )
    assert est_prop["skinned"] is False
    est_hum_none = plan_budget._estimar_item_calibrado(
        {
            "id": "t.hum",
            "tipo": "personagem_humanoide",
            "rota": "template",
            "limite_triangulos": 1000,
            "rig": {"modo": "none"},
        },
        {"schema": "forge3d/spec@6"},
        perfil,
    )
    assert est_hum_none["skinned"] is False


def test_sd15_seed_nulo_preflight_item_b23_whitespace_e_qa_mime(monkeypatch, tmp_path):
    from forge3d import profiles, spec_regras

    # 1) ConceptProvider.gerar com sd15 passa item ao preflight (nao cai no Gemini mesmo com chave ativa)
    monkeypatch.setenv("FORGE3D_GEMINI_API_KEY", "AIza_SHOULD_NOT_BYPASS_SD15_PREFLIGHT")
    monkeypatch.setenv("FORGE3D_VENV_CONCEPT", str(tmp_path / "venv_inexistente"))
    with pytest.raises(ForgeError) as exc_pf:
        concept.ConceptProvider().gerar(
            {"id": "c.sd15.pf", "prompt": "knight", "provider_conceito": "sd15"},
            tmp_path / "sd15_pf",
        )
    assert exc_pf.value.codigo == "FORGE-E-PROVIDER-RUN"
    assert "venv" in str(exc_pf.value).lower()

    # 2) {"seed": None} em sd15 levanta ForgeError FORGE-E-PROVIDER-RUN (simetrico a gemini/higgsfield)
    monkeypatch.setattr(concept, "preflight", lambda item=None: (True, "ok"))
    with pytest.raises(ForgeError) as exc_seed_sd15:
        concept.ConceptProvider().gerar(
            {"id": "c.sd15.seed", "prompt": "knight", "provider_conceito": "sd15", "seed": None},
            tmp_path / "sd15_seed_none",
        )
    assert exc_seed_sd15.value.codigo == "FORGE-E-PROVIDER-RUN"

    # 3) B23 direta em regras_negocio com origem whitespace + referencia_estilo valida nao gera falso B23
    ref_png = tmp_path / "ref_b23.png"
    ref_png.write_bytes(_png_bytes_rgba((40, 80, 120, 255)))
    perfil = profiles.carregar("godot4")
    spec_regras.regras_negocio(
        {
            "lote": [
                {
                    "id": "mesh.b23.ws",
                    "tipo": "prop_estatico",
                    "rota": "mesh",
                    "seed": 7,
                    "origem": "   ",
                    "referencia_estilo": str(ref_png),
                }
            ]
        },
        perfil,
    )

    # 4) avaliar_qualidade_visual_gemini usa _inferir_mime_imagem para JPEG
    jpg_qa = tmp_path / "render.jpg"
    buf_qa = io.BytesIO()
    Image.new("RGB", (16, 16), (90, 90, 90)).save(buf_qa, format="JPEG")
    jpg_qa.write_bytes(buf_qa.getvalue())
    mimes_qa: list[str] = []

    class _FakeRespQA:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {"outputs": [{"text": '{"aprovado": true, "nota": 9.0, "defeitos": []}'}]}
            ).encode("utf-8")

    def fake_urlopen_qa(req, timeout=120):
        body = json.loads(req.data.decode("utf-8"))
        mimes_qa.append(body["input"][1]["mime_type"])
        return _FakeRespQA()

    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", fake_urlopen_qa)
    res_qa = cloud_ai.avaliar_qualidade_visual_gemini(jpg_qa)
    assert res_qa["aprovado"] is True
    assert mimes_qa == ["image/jpeg"]
