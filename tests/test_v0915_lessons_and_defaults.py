"""Testes comportamentais Red-phase (unidade/contrato, sem Blender/GPU) para Forge3D v0.9.15."""

from __future__ import annotations

import importlib.util
import inspect
import json
import math
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import pytest
from PIL import Image, ImageDraw

from forge3d import (
    config, pipeline, pipeline_item, post, profiles, publish, qc, qc_gates,
    qc_geom, qc_orientacao, qc_volumetria, spec, upload,
)
from forge3d.cli import comandos, parsers
from forge3d.errors import ForgeError
from forge3d.providers import mesh, mesh_i23d, mesh_trellis, mesh_trellis_worker
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]


def _carregar_pose_guard() -> Any:
    sp = importlib.util.spec_from_file_location("_pg_v0915_test", RAIZ / "tools" / "pose_guard.py")
    assert sp is not None and sp.loader is not None
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    return mod


def _torus_fechado(nu: int = 12, nv: int = 8) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    verts = [
        ((1.0 + 0.35 * math.cos(2 * math.pi * j / nv)) * math.cos(2 * math.pi * i / nu),
         0.5 + 0.35 * math.sin(2 * math.pi * j / nv),
         (1.0 + 0.35 * math.cos(2 * math.pi * j / nv)) * math.sin(2 * math.pi * i / nu))
        for i in range(nu) for j in range(nv)
    ]
    tris = [
        tri for i in range(nu) for j in range(nv)
        for a, b, c, d in [(i * nv + j, ((i + 1) % nu) * nv + j, ((i + 1) % nu) * nv + ((j + 1) % nv), i * nv + ((j + 1) % nv))]
        for tri in ((a, b, c), (a, c, d))
    ]
    return verts, tris


def _grade_extrudada(
    nx: int, ny: int, furos: set[tuple[int, int]], *, paredes_furos: bool = True
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vmap: dict[tuple[int, int, int], int] = {}
    verts: list[tuple[float, float, float]] = []

    def vid(ix: int, iy: int, iz: int) -> int:
        k = (ix, iy, iz)
        if k not in vmap:
            vmap[k] = len(verts)
            verts.append(((ix / nx) - 0.5, iy / ny, -0.5 if iz == 0 else 0.5))
        return vmap[k]

    def solid(ix: int, iy: int) -> bool:
        return 0 <= ix < nx and 0 <= iy < ny and (ix, iy) not in furos

    tris: list[tuple[int, int, int]] = []
    dirs = (((0, 0), (1, 0), 0, -1), ((1, 0), (1, 1), 1, 0), ((1, 1), (0, 1), 0, 1), ((0, 1), (0, 0), -1, 0))
    for ix in range(nx):
        for iy in range(ny):
            if not solid(ix, iy):
                continue
            b00, b10, b11, b01 = vid(ix, iy, 0), vid(ix + 1, iy, 0), vid(ix + 1, iy + 1, 0), vid(ix, iy + 1, 0)
            t00, t10, t11, t01 = vid(ix, iy, 1), vid(ix + 1, iy, 1), vid(ix + 1, iy + 1, 1), vid(ix, iy + 1, 1)
            tris.extend(((b00, b01, b11), (b00, b11, b10), (t00, t11, t01), (t00, t10, t11)))
            for (dx0, dy0), (dx1, dy1), nx_d, ny_d in dirs:
                if not (0 <= ix + nx_d < nx and 0 <= iy + ny_d < ny) or (paredes_furos and not solid(ix + nx_d, iy + ny_d)):
                    wb0, wb1, wt0, wt1 = vid(ix + dx0, iy + dy0, 0), vid(ix + dx1, iy + dy1, 0), vid(ix + dx0, iy + dy0, 1), vid(ix + dx1, iy + dy1, 1)
                    tris.extend(((wb0, wb1, wt1), (wb0, wt1, wt0)))
    return verts, tris


def _com_4_ilhas(nx: int, ny: int) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vb, tb = _grade_extrudada(nx, ny, set())
    v_all, t_all = list(vb), list(tb)
    for k in range(4):
        cx, cy, cz, s, off = 2.0 + k * 0.4, 0.5, 0.0, 0.06, len(v_all)
        v_all.extend([(cx, cy, cz + s), (cx + s, cy, cz - s), (cx - s, cy + s, cz - s), (cx - s, cy - s, cz - s)])
        t_all.extend([(off, off + 1, off + 2), (off, off + 2, off + 3), (off, off + 3, off + 1), (off + 1, off + 3, off + 2)])
    return v_all, t_all


def _png(path: Path, cor: tuple[int, int, int, int] = (80, 120, 200, 255)) -> Path:
    Image.new("RGBA", (32, 32), cor).save(path)
    return path


def _validar_manifesto_v7(item: dict, perfil_nome: str, perfil: dict, res: dict, rel_qc: dict) -> dict:
    man = publish.montar_manifesto(
        item=item, spec_doc={"projeto": "demo", "_arquivo": "lote.yaml"}, spec_hash="sha256:" + "0" * 64,
        perfil_nome=perfil_nome, perfil=perfil, provider={"nome": "trellis2", "versao": "1.0", "determinism": "D2"},
        resultado=res, relatorio_qc=rel_qc, licenca={"modelo": "CC0", "uso_comercial": True, "notice": "CC0"}, run_id="run_v0915_01",
    )
    jsonschema.validate(man, json.loads((RAIZ / "schemas" / "manifest.v8.schema.json").read_text(encoding="utf-8")))
    return man


# ------------------------------------------------------------------ P0-1: Topologia + G2b

def test_p0_1_topologia_keys_cube_open_torus_genus_and_islands() -> None:
    vc, tc = _grade_extrudada(1, 1, set())
    t_cubo = qc_geom.topologia(vc, tc)
    assert (t_cubo["island_count"], t_cubo["small_island_ratio"], t_cubo["boundary_loops"], t_cubo["genus"]) == (1, 0.0, 0, 0)
    assert (qc_geom.topologia(vc, tc[:-1])["bordas_abertas"], qc_geom.topologia(vc, tc[:-1])["boundary_loops"]) == (3, 1)
    assert (qc_geom.topologia(vc, tc[:-2])["bordas_abertas"], qc_geom.topologia(vc, tc[:-2])["boundary_loops"]) == (4, 1)

    t_tor = qc_geom.topologia(*_torus_fechado())
    assert t_tor["island_count"] == 1 and t_tor["boundary_loops"] == 0 and t_tor["genus"] == 1

    vm, tm = _grade_extrudada(15, 3, {(2 * k + 1, 1) for k in range(7)})
    t_multi = qc_geom.topologia(vm, tm)
    assert t_multi["island_count"] == 1 and t_multi["boundary_loops"] == 0 and t_multi["genus"] > 6

    t_frag = qc_geom.topologia(*_com_4_ilhas(4, 4))
    assert t_frag["island_count"] == 5 and t_frag["small_island_ratio"] > 0.03


def test_p0_1_avaliar_g2b_topologia_rules_and_exemptions() -> None:
    topo_ok = {"bordas_abertas": 0, "boundary_loops": 0, "island_count": 1, "small_island_ratio": 0.0, "genus": 0, "triangulos": 500}
    item_cri = {"id": "cri.lobo.01", "tipo": "criatura", "rota": "i23d"}
    r_ok = qc_gates.avaliar_g2b_topologia(topo_ok, item_cri)
    assert set(r_ok) >= {"aplicavel", "aprovado", "motivos", "bordas_abertas", "boundary_loops", "island_count", "small_island_ratio", "genus"}
    assert r_ok["aplicavel"] is True and r_ok["aprovado"] is True and r_ok["motivos"] == []

    r_b = qc_gates.avaliar_g2b_topologia({**topo_ok, "bordas_abertas": 3, "boundary_loops": 1}, item_cri)
    assert r_b["aprovado"] is False and "g2b_bordas_abertas" in r_b["motivos"]
    for tipo_c in ("criatura", "criatura_quadrupede", "criatura_alada", "montaria"):
        r_i = qc_gates.avaliar_g2b_topologia({**topo_ok, "island_count": 4, "small_island_ratio": 0.05}, {"tipo": tipo_c, "rota": "mesh"})
        assert r_i["aprovado"] is False and "g2b_ilhas_fragmentadas" in r_i["motivos"]
    r_g = qc_gates.avaliar_g2b_topologia({**topo_ok, "genus": 7}, {"tipo": "personagem_humanoide", "rota": "mesh"})
    assert r_g["aprovado"] is False and "g2b_genero_anomalo" in r_g["motivos"]

    topo_bad = {**topo_ok, "bordas_abertas": 4, "boundary_loops": 1, "island_count": 5, "small_island_ratio": 0.10, "genus": 8}
    assert qc_gates.avaliar_g2b_topologia(topo_bad, {**item_cri, "permitir_vazado": True})["aprovado"] is True
    for tag in ("vazado", "portal", "arco"):
        assert qc_gates.avaliar_g2b_topologia(topo_bad, {**item_cri, "tags": [tag]})["aprovado"] is True
    assert qc_gates.avaliar_g2b_topologia(topo_bad, item_cri, permite_alpha_cards=True)["aprovado"] is True
    assert qc_gates.avaliar_g2b_topologia(topo_bad, {**item_cri, "rota": "blocky"})["aprovado"] is True
    assert qc_gates.avaliar_g2b_topologia({**topo_bad, "triangulos": 150}, item_cri)["aprovado"] is True


def test_p0_1_g1_embeds_g2b_and_validates_manifest_v7(tmp_path: Path) -> None:
    v_all, t_all = _com_4_ilhas(7, 7)
    glb = _glb_bytes(verts=v_all, tris=t_all, uvs=[(0.2, 0.2)] * len(v_all))
    (tmp_path / "cri.glb").write_bytes(glb)
    perfil = profiles.carregar("godot4-aa")
    item = {"id": "cri.slime.01", "tipo": "criatura", "rota": "i23d", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 1000, "auto_rig": False, "colisao": "none", "seed": 7}
    res = {
        "medidas": {"nao_manifold": 0, "degeneradas": 0, "partes_colisao": 0},
        "arquivos": [{"caminho": "cri.glb", "papel": "mesh", "nivel": 0, "triangulos": len(t_all), "sha256": "sha256:" + "a" * 64, "bytes": len(glb)}],
        "licenca": {"modelo": "CC0", "uso_comercial": True},
        "orientacao_export": {"frente_gltf": "-Z", "cima_gltf": "+Y", "direita_gltf": "+X", "det_matriz": 1},
    }
    rel = qc.verificar(item, perfil, tmp_path, res, escala_saida=1.0, exigir_orientacao=False)
    g1 = next(g for g in rel["gates"] if g["id"] == "G1")
    assert g1["id"] == "G1" and g1["status"] == "falhou"
    assert g1["medido"]["g2b_topologia"]["aprovado"] is False
    assert "g2b_ilhas_fragmentadas" in g1["medido"]["g2b_topologia"]["motivos"]
    gltf, binario = qc.ler_glb_bin(tmp_path / "cri.glb")
    if "item" in inspect.signature(qc_gates._avaliar_g1).parameters:
        g1_d = qc_gates._avaliar_g1(gltf, binario, res["medidas"], perfil["validacao"], False, False, {"facetada": False, "fracao_facetada": 0.0}, item=item)
        assert g1_d["status"] == "falhou" and "g2b_topologia" in g1_d["medido"]
    _validar_manifesto_v7(item, "godot4-aa", perfil, res, rel)


# ------------------------------------------------------------------ P0-2: Silhouette holes & retry

def test_p0_2_detectar_buracos_silhueta_2d() -> None:
    w = h = 64
    m_solida = [12 <= x < 52 and 12 <= y < 52 for y in range(h) for x in range(w)]
    r_ok = qc_volumetria.detectar_buracos_silhueta_2d(m_solida, w, h)
    assert r_ok["hole_px"] == 0 and r_ok["interior_hole_area_ratio"] == 0.0 and r_ok["interior_hole_count"] == 0
    m_pernas = [m_solida[i] and not (28 <= (i % w) < 36 and 36 <= (i // w) < 52) for i in range(w * h)]
    r_per = qc_volumetria.detectar_buracos_silhueta_2d(m_pernas, w, h)
    assert r_per["hole_px"] == 0 and r_per["interior_hole_count"] == 0
    m_5 = [m_solida[i] and not any(hx <= (i % w) < hx + 3 and hy <= (i // w) < hy + 3 for hx, hy in ((18, 18), (28, 18), (38, 18), (22, 32), (36, 32))) for i in range(w * h)]
    assert qc_volumetria.detectar_buracos_silhueta_2d(m_5, w, h, min_area_px=3)["interior_hole_count"] == 5
    m_big = [m_solida[i] and not (24 <= (i % w) < 40 and 24 <= (i // w) < 40) for i in range(w * h)]
    assert qc_volumetria.detectar_buracos_silhueta_2d(m_big, w, h)["interior_hole_area_ratio"] > 0.015


def test_p0_2_avaliar_buracos_silhueta_glb_and_volumetria_integration() -> None:
    pos, tris = _grade_extrudada(16, 16, {(2, 3), (6, 3), (10, 3), (4, 11), (10, 11)}, paredes_furos=False)
    item = {"id": "prop.painel.01", "tipo": "prop_estatico", "rota": "i23d", "altura_metros": 1.0}
    res = qc_volumetria.avaliar_buracos_silhueta_glb(pos, tris, item, tamanho=96)
    assert set(res) >= {"aplicavel", "aprovado", "motivos", "max_interior_hole_area_ratio", "max_interior_hole_count", "buracos_por_vista"}
    assert len(res["buracos_por_vista"]) == 5
    assert res["aplicavel"] is True and res["aprovado"] is False and "silhueta_buracos_internos" in res["motivos"]
    assert res["max_interior_hole_area_ratio"] > 0.015 or res["max_interior_hole_count"] > 4
    for extra in ({"permitir_vazado": True}, {"tags": ["vazado"]}, {"tags": ["portal"]}, {"tags": ["arco"]}, {"tags": ["anel"]}, {"alpha_cards": True}):
        r_ex = qc_volumetria.avaliar_buracos_silhueta_glb(pos, tris, {**item, **extra}, tamanho=96)
        assert r_ex["aplicavel"] is False and r_ex["aprovado"] is True
    gltf, bin_b = qc.ler_glb_bin(_glb_bytes(verts=pos, tris=tris, uvs=[(0.2, 0.2)] * len(pos)))
    vol = qc_volumetria.avaliar_volumetria_glb(gltf, bin_b, item, {})
    assert vol["aprovado"] is False and "silhueta_buracos_internos" in vol["motivos"]


def test_p0_2_cpu_retry_env_and_schemas_permitir_vazado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    img = _png(tmp_path / "ref.png", (120, 80, 40, 255))
    doc = {
        "schema": "forge3d/spec@6", "projeto": "demo", "perfil": "roblox-aa-80", "destino_exportacao": str(tmp_path / "dest"),
        "lote": [{"id": "cenario.portal.01", "tipo": "modulo_cenario", "rota": "i23d", "origem": str(img), "altura_metros": 2.0, "permitir_vazado": True}],
    }
    prep_doc, _p, _av = spec.preparar(doc)
    assert prep_doc["lote"][0]["permitir_vazado"] is True
    schema_v7 = json.loads((RAIZ / "schemas" / "manifest.v7.schema.json").read_text(encoding="utf-8"))
    assert schema_v7["properties"]["permitir_vazado"]["type"] == "boolean"

    bruto_dir, final_dir = tmp_path / "bruto", tmp_path / "final"
    bruto_dir.mkdir()
    final_dir.mkdir()
    (bruto_dir / "modelo.glb").write_bytes(_glb_bytes())
    prep = {"provider": SimpleNamespace(nome="trellis2", versao="1", determinism="D1"), "bruto": SimpleNamespace(dir=bruto_dir), "licenca": {"uso_comercial": True}}
    item_rt = {"id": "prop.vaso.01", "tipo": "prop_estatico", "rota": "i23d", "retopologia": "quadriflow"}
    envs_vistos: list[dict[str, str] | None] = []

    def fake_pos(_it: dict, _perf: dict, _br: Any, _rid: str, env_extra: dict[str, str] | None = None) -> dict:
        envs_vistos.append(dict(env_extra) if env_extra else None)
        return {"dir_final": str(final_dir), "arquivos": [], "medidas": {}}

    monkeypatch.setattr(pipeline_item, "perfil_resolvido", lambda p: p)
    monkeypatch.setattr(publish, "salvar_cache", lambda *a, **kw: None)
    for g_f in ({"id": "G1", "status": "falhou"}, {"id": "G15", "status": "falhou", "motivo": "volumetria_g15b_reprovada"}, {"id": "G15", "status": "falhou", "motivo": "silhueta_buracos_internos"}):
        envs_vistos.clear()
        seq = [{"aprovado": False, "medidas": {"triangulos": 100}, "gates": [g_f]}, {"aprovado": True, "medidas": {"triangulos": 100}, "gates": [{"id": "G1", "status": "ok"}]}]
        monkeypatch.setattr(qc, "verificar", lambda *_a, _s=seq: _s.pop(0))
        pipeline_item._processar_bruto(item_rt, {"chave": "k1"}, prep, perfil={"nome": "roblox-aa-80"}, run_id="r_p02", pos_fn=fake_pos, env_extra_post=None)
        assert len(envs_vistos) == 2 and envs_vistos[1] is not None
        assert all(envs_vistos[1].get(k) == "1" for k in ("FORGE3D_POST_RETRY", "FORGE3D_SKIP_ESPUMA_INTERNA", "FORGE3D_RETRY_VOXEL_SOLIDIFY"))


# ------------------------------------------------------------------ P0-3: Fast studio quality + micro holes

def test_p0_3_avaliar_qualidade_fast_studio_and_preencher_micro_buracos() -> None:
    pg, bg = _carregar_pose_guard(), (245.0, 245.0, 245.0)
    clean = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(clean).rectangle((20, 12, 44, 52), fill=(60, 90, 150, 255))
    r_c = pg._avaliar_qualidade_fast_studio(clean, bg)
    assert r_c["ok"] is True and r_c["motivo"] is None and r_c["bottom_shadow_detected"] is False

    fringe = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d_f = ImageDraw.Draw(fringe)
    d_f.rectangle((16, 12, 48, 52), fill=(242, 242, 242, 255))
    d_f.rectangle((20, 16, 44, 48), fill=(50, 70, 130, 255))
    r_fr = pg._avaliar_qualidade_fast_studio(fringe, bg)
    assert r_fr["ok"] is False and r_fr["border_bright_frac"] > 0.025

    shadow = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    d_s = ImageDraw.Draw(shadow)
    for rect in ((36, 14, 60, 56), (38, 56, 43, 86), (53, 56, 58, 86)):
        d_s.rectangle(rect, fill=(60, 80, 120, 255))
    d_s.ellipse((14, 86, 82, 95), fill=(195, 195, 195, 255))
    r_sh = pg._avaliar_qualidade_fast_studio(shadow, bg)
    assert r_sh["ok"] is False and r_sh["bottom_shadow_detected"] is True

    orig = Image.new("RGBA", (80, 80), (240, 240, 240, 255))
    ImageDraw.Draw(orig).rectangle((10, 10, 70, 70), fill=(90, 50, 40, 255))
    rec = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
    d_r = ImageDraw.Draw(rec)
    d_r.rectangle((10, 10, 70, 70), fill=(90, 50, 40, 255))
    d_r.rectangle((20, 20, 22, 22), fill=(0, 0, 0, 0))
    d_r.rectangle((40, 40, 52, 52), fill=(0, 0, 0, 0))
    filled, cnt = pg._preencher_micro_buracos_internos(rec, orig, max_hole_frac=0.02)
    assert cnt >= 1 and filled.getpixel((21, 21)) == (90, 50, 40, 255) and filled.getpixel((46, 46))[3] == 0 and filled.getpixel((0, 0))[3] == 0


def test_p0_3_decompor_silhueta_arma_fast_studio_fallback_rembg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pg = _carregar_pose_guard()
    src, out = tmp_path / "studio_halo.png", tmp_path / "studio_cut.png"
    img = Image.new("RGBA", (96, 96), (245, 245, 245, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((26, 14, 70, 72), fill=(235, 235, 235, 255))
    d.rectangle((32, 20, 64, 68), fill=(50, 70, 140, 255))
    d.ellipse((14, 78, 82, 92), fill=(185, 185, 185, 255))
    img.save(src)
    rembg_out = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    ImageDraw.Draw(rembg_out).rectangle((32, 20, 64, 68), fill=(50, 70, 140, 255))
    monkeypatch.setenv("FORGE3D_CUTOUT_FAST_STUDIO", "1")
    monkeypatch.setenv("FORGE3D_REMBG_MODELO", "u2net")
    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=lambda *_a, **_kw: "s", remove=lambda *_a, **_kw: rembg_out))
    info = pg.decompor_silhueta_arma(str(src), str(out))
    assert info["ok"] is True and info["metodo"] == "rembg:u2net" and info.get("fast_studio_fallback_rembg") is True


# ------------------------------------------------------------------ P1-4, P1-5, Acceleration defaults

def test_p1_4_step_cache_trellis2_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FORGE3D_TRELLIS2_STEP_CACHE", raising=False)
    monkeypatch.delenv("FORGE3D_TRELLIS2_STEP_CACHE_FORCE", raising=False)
    assert mesh_trellis.step_cache_trellis2(None) == "none"
    casos_none = (
        [{"qualidade": q, "tipo": "prop_estatico"} for q in ("standard", "hero", "ultra")]
        + [{"qualidade": "draft", "tipo": "prop_estatico", "suavizacao_normais": {"modo": "organico"}}]
        + [{"qualidade": "draft", "tipo": t} for t in ("criatura", "criatura_quadrupede", "criatura_alada", "personagem_humanoide", "montaria")]
        + [{"qualidade": "draft", "tipo": "prop_estatico", "tags": [tg]} for tg in ("dino", "pet", "criatura", "pluma")]
    )
    for it in casos_none:
        assert mesh_trellis.step_cache_trellis2(it) == "none", it
    assert mesh_trellis.step_cache_trellis2({"qualidade": "draft", "tipo": "prop_estatico"}) == "magcache"

    monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE", "magcache")
    assert mesh_trellis.step_cache_trellis2(None) == "magcache"
    for item_b in ({"qualidade": "ultra", "tipo": "prop_estatico"}, {"qualidade": "standard", "tipo": "criatura"}, {"qualidade": "standard", "tipo": "prop_estatico", "tags": ["dino"]}, {"qualidade": "standard", "tipo": "prop_estatico", "tags": ["pet"]}, {"qualidade": "standard", "tipo": "prop_estatico", "tags": ["pluma"]}):
        assert mesh_trellis.step_cache_trellis2(item_b) == "none", item_b
    monkeypatch.setenv("FORGE3D_TRELLIS2_STEP_CACHE_FORCE", "1")
    assert mesh_trellis.step_cache_trellis2({"qualidade": "ultra", "tipo": "criatura", "tags": ["dino"]}) == "magcache"


def test_p1_5_profiles_post_and_mesh_i23d_vistas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for nome_p in ("roblox-aa-80", "godot4-aa"):
        prof = profiles.carregar(nome_p)
        assert prof.get("i23d") == {"vistas_padrao": 1, "vistas_ortograficas_padrao": {}}, nome_p
        job_p = post._preparar_job({"item": {"id": "a.b.01", "rota": "i23d", "tipo": "criatura"}, "perfil": prof})
        assert job_p.get("vistas") == 1 and job_p.get("vistas_ortograficas") == {}
        job_exp = post._preparar_job({"item": {"id": "a.b.02", "rota": "i23d", "vistas": 4, "vistas_ortograficas": {"front": "a.png", "back": "b.png"}}, "perfil": prof})
        assert job_exp.get("vistas") == 4 and "back" in (job_exp.get("vistas_ortograficas") or {})

    v_f, v_b, v_l, v_r = (_png(tmp_path / n) for n in ("f.png", "b.png", "l.png", "r.png"))
    cmeta = {"vistas": {"front": str(v_f), "back": str(v_b), "left": str(v_l), "right": str(v_r)}}
    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", lambda _i, d, _im, _e, **_k: (d.mkdir(parents=True, exist_ok=True), (d / "modelo.glb").write_bytes(_glb_bytes()), {"ok": True, "provedor": "trellis2_local"})[2])
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {"report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []}  # noqa: E731

    for idx, it in enumerate(({"id": "c.01", "tipo": "criatura", "rota": "i23d", "vistas": 1, "tags": ["3/4"]}, {"id": "c.02", "tipo": "criatura", "rota": "i23d"})):
        d_c = tmp_path / f"out_cri_{idx}"
        mesh_i23d.executar_i23d_step(it, d_c, v_f, cmeta, {}, 0.0, noop_pg, noop_dl)
        vo = json.loads((d_c / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
        assert "back" not in vo and "left" not in vo and "right" not in vo

    d_hum = tmp_path / "out_hum"
    mesh_i23d.executar_i23d_step({"id": "h.01", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 4}, d_hum, v_f, cmeta, {}, 0.0, noop_pg, noop_dl)
    assert "back" in (json.loads((d_hum / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {})


def test_acceleration_defaults_warm_worker_pin_memory_cli_and_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for v in ("FORGE3D_TRELLIS2_WARM_WORKER", "FORGE3D_TRELLIS2_PIN_MEMORY"):
        monkeypatch.delenv(v, raising=False)
    assert mesh_trellis.warm_worker_ativo() is True and mesh_trellis.pin_memory_trellis2() == "auto"
    for off in ("0", "false", "off", "nao"):
        monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", off)
        assert mesh_trellis.warm_worker_ativo() is False
    monkeypatch.delenv("FORGE3D_TRELLIS2_WARM_WORKER", raising=False)

    p = parsers.construir_parser()
    assert p.parse_args(["run", "l.yaml"]).warm_worker is None
    assert p.parse_args(["run", "l.yaml", "--warm-worker"]).warm_worker is True
    assert p.parse_args(["run", "l.yaml", "--no-warm-worker"]).warm_worker is False

    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg.yaml"))
    dest = tmp_path / "pub"
    config.adicionar(dest)
    lote = tmp_path / "lote.yaml"
    lote.write_text(json.dumps({"schema": "forge3d/spec@6", "projeto": "acc", "perfil": "godot4", "destino_exportacao": str(dest), "lote": [{"id": "p.b.01", "tipo": "prop_estatico", "rota": "blocky", "altura_metros": 1.0, "prompt": "cubo de teste"}]}), encoding="utf-8")
    monkeypatch.setattr("forge3d.doctor.post.versao", lambda: (5, 2, 5))
    vistos, encerrados = [], []
    monkeypatch.setattr(pipeline, "_executar_serial", lambda *_a, **_kw: (vistos.append(mesh_trellis.warm_worker_ativo()), ([], []))[1])
    monkeypatch.setattr(mesh_trellis_worker, "encerrar_worker_trellis2", lambda: encerrados.append(True))
    pipeline.executar(lote, warm_worker=None)
    pipeline.executar(lote, warm_worker=False)
    assert vistos == [True, False] and len(encerrados) == 2


# ------------------------------------------------------------------ P1-6: Orientation & Upload wait_approved

def test_p1_6_eixos_orientacao_motores_and_manifest_v7(tmp_path: Path) -> None:
    esperado = {"forward_axis_blender": "+Y", "forward_axis_gltf": "-Z", "forward_axis_godot": "-Z", "forward_axis_roblox": "+Z", "yaw_offset_godot_deg": 0, "yaw_offset_roblox_deg": 180}
    assert qc_orientacao.eixos_orientacao_motores() == esperado
    glb = _glb_bytes()
    (tmp_path / "m.glb").write_bytes(glb)
    gltf, binario = qc.ler_glb_bin(tmp_path / "m.glb")
    info = qc.analisar(gltf, binario)
    for perfil_nome in ("roblox-aa-80", "godot4-aa"):
        perfil = profiles.carregar(perfil_nome)
        item = {"id": "prop.eixo.01", "tipo": "prop_estatico", "rota": "blocky", "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 500, "colisao": "none"}
        ok_ori, det = qc_orientacao._g2_orientacao(gltf, binario, item, perfil, info)
        assert ok_ori is True and all(det.get(k) == v for k, v in esperado.items()), det
        res = {
            "medidas": {"triangulos": 12, "vertices": 24, "bbox_m": [1.0, 1.0, 1.0], "materiais": 1, "animacoes": [], "partes_colisao": 0},
            "arquivos": [{"caminho": "m.glb", "papel": "mesh", "nivel": 0, "triangulos": 12, "sha256": "sha256:" + "b" * 64, "bytes": len(glb)}],
            "orientacao_export": {"frente_gltf": "-Z", "cima_gltf": "+Y", "direita_gltf": "+X", "det_matriz": 1},
        }
        man = _validar_manifesto_v7(item, perfil_nome, perfil, res, {"aprovado": True, "gates": [{"id": "G1", "status": "ok"}], "medidas": res["medidas"]})
        assert all(man["orientacao_export"].get(k) == v for k, v in esperado.items())


def test_p1_6_upload_wait_approved_and_cli_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = parsers.construir_parser()
    for cmd_n, fname in (("upload-model", "m.glb"), ("upload-image", "i.png"), ("upload-animation", "a.rbxmx")):
        assert p.parse_args([cmd_n, fname]).wait_approved is True
        a_no = p.parse_args([cmd_n, fname, "--no-wait-approved", "--cdn-wait", "5"])
        assert a_no.wait_approved is False and float(getattr(a_no, "cdn_wait", getattr(a_no, "cdn_wait_s", -1))) == pytest.approx(5.0)

    glb = tmp_path / "asset.glb"
    glb.write_bytes(_glb_bytes())
    estado = {"polls": 0, "gets": 0, "seq": ["Reviewing", "Approved"]}

    class _Srv(BaseHTTPRequestHandler):
        def _send(self, pl: dict) -> None:
            b = json.dumps(pl).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self) -> None:  # noqa: N802
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self._send({"path": "operations/op-w1"})

        def do_GET(self) -> None:  # noqa: N802
            if "/operations/" in self.path:
                return self._send({"done": True, "response": {"assetId": "777", "moderationResult": {"moderationState": "Reviewing"}}})
            estado["gets"] += 1
            st = estado["seq"][min(estado["polls"], len(estado["seq"]) - 1)]
            estado["polls"] += 1
            return self._send({"assetId": "777", "moderationResult": {"moderationState": st}})

        def log_message(self, *_a: Any) -> None:
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Srv)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
        monkeypatch.setenv("FORGE3D_ROBLOX_API_KEY", "k-test")
        monkeypatch.setenv("FORGE3D_ROBLOX_CREATOR_ID", "123")
        monkeypatch.setenv("FORGE3D_ROBLOX_API_URL", base)
        sleeps: list[float] = []
        monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(float(s)))

        rel_ok = upload.executar(glb, intervalo=0.01, max_espera=5.0)
        assert rel_ok["moderation"] == "Approved" and rel_ok["wait_approved"] is True and estado["gets"] == 2 and 20.0 in sleeps

        estado["polls"] = estado["gets"] = 0
        sleeps.clear()
        res_dir = upload.aguardar_aprovacao_asset(base, "777", "k-test", intervalo=0.01, max_espera=5.0, cdn_wait_s=20.0, estado_inicial="Reviewing")
        assert res_dir.get("moderation") == "Approved" and 20.0 in sleeps

        estado["polls"] = estado["gets"] = 0
        estado["seq"] = ["Rejected"]
        with pytest.raises(ForgeError) as exc_i:
            upload.executar(glb, intervalo=0.01, max_espera=5.0)
        assert exc_i.value.codigo == "FORGE-E-UPLOAD"
        assert comandos.despachar(["upload-model", str(glb), "--intervalo", "0.01"]) != 0
        ledger = tmp_path / "forge_home" / "ledger.jsonl"
        assert not ledger.exists() or "777" not in ledger.read_text(encoding="utf-8")

        estado["polls"] = estado["gets"] = 0
        sleeps.clear()
        rel_skip = upload.executar(glb, intervalo=0.01, max_espera=5.0, wait_approved=False)
        assert estado["gets"] == 0 and 20.0 not in sleeps and rel_skip["asset_id"] == "777"
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)
