"""V0916 vistas. """

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from forge3d.providers import concept_views_origem, mesh, mesh_diag, mesh_i23d, mesh_trellis
from tests.test_seguranca_e_qc import _glb_bytes
from tests.test_v0916_wave_b import (
    _fake_cli_shim,
    _fake_worker_captura,
    _png_rgba,
    _trellis2_fake,
)
from tests.test_v0916_wave_b import (
    _isolar_ambiente as _isolar_ambiente,
)

# ------------------------------------------------------------------ 2. mesh_trellis multiview_back & imagem_back


def test_multiview_back_trellis2_and_cache_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert mesh_trellis.multiview_back_trellis2() == "auto"
    assert mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "off"}) == "off"
    assert mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "on"}) == "on"

    for raw, exp in (
        ("off", "off"), ("0", "off"), ("false", "off"), ("nao", "off"), ("OFF", "off"),
        ("on", "on"), ("1", "on"), ("true", "on"), ("sim", "on"), ("ON", "on"),
        ("auto", "auto"), ("AUTO", "auto"),
    ):
        monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raw)
        assert mesh_trellis.multiview_back_trellis2() == exp

    with pytest.raises(ValueError):
        mesh_trellis.multiview_back_trellis2({"FORGE3D_TRELLIS2_MULTIVIEW_BACK": "invalido"})

    monkeypatch.delenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raising=False)
    tag_unset = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "auto")
    tag_auto = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    tag_off = mesh_trellis.cache_tag_trellis2()
    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "on")
    tag_on = mesh_trellis.cache_tag_trellis2()

    assert tag_auto == tag_unset
    assert tag_off != tag_auto
    assert tag_on != tag_off


def test_executar_i23d_trellis2_local_propagates_and_omits_imagem_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tinfo = _trellis2_fake(tmp_path / "t2")
    shim = _fake_cli_shim(tmp_path / "shim.py")
    wk = _fake_worker_captura(tmp_path / "wk.py")
    monkeypatch.setenv("FORGE3D_MODELO_MESH", "trellis2")
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR", str(tinfo["venv_py"].parents[2]))
    monkeypatch.setenv("FORGE3D_TRELLIS2_SCRIPT", str(shim))
    monkeypatch.setenv("FORGE3D_TRELLIS2_WORKER_SCRIPT", str(wk))
    monkeypatch.setattr(mesh_trellis, "dir_venv_trellis2", lambda: tinfo["venv_py"].parents[1])
    monkeypatch.setattr(mesh_trellis, "dir_repo_trellis2", lambda: tinfo["repo"])
    monkeypatch.setattr(mesh_trellis, "dir_models_trellis2", lambda: tinfo["models"])
    monkeypatch.setattr(mesh_diag, "_device", lambda: "cuda")

    front_png = _png_rgba(tmp_path / "front.png", (220, 60, 60, 255))
    back_png = _png_rgba(tmp_path / "back.png", (60, 120, 220, 255))
    item = {"id": "hero.mv.01", "tipo": "personagem_humanoide", "qualidade": "standard", "seed": 1}

    # Worker mode: imagem_back propagated when auto/on, omitted when None or off
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "1")
    res_wk_mv = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_mv", front_png, dict(os.environ), imagem_back=back_png
    )
    assert res_wk_mv["req"].get("imagem_back") and Path(res_wk_mv["req"]["imagem_back"]).is_file()

    res_wk_none = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_none", front_png, dict(os.environ), imagem_back=None
    )
    assert not res_wk_none["req"].get("imagem_back")

    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    res_wk_off = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "wk_off", front_png, dict(os.environ), imagem_back=back_png
    )
    assert not res_wk_off["req"].get("imagem_back")

    # Single-shot CLI mode
    monkeypatch.delenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", raising=False)
    monkeypatch.setenv("FORGE3D_TRELLIS2_WARM_WORKER", "0")
    res_cli_mv = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_mv", front_png, dict(os.environ), imagem_back=back_png
    )
    assert "--imagem-back" in res_cli_mv["argv"]
    ib_cli = res_cli_mv["argv"][res_cli_mv["argv"].index("--imagem-back") + 1]
    assert Path(ib_cli).is_file()

    res_cli_none = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_none", front_png, dict(os.environ), imagem_back=None
    )
    assert "--imagem-back" not in res_cli_none["argv"]

    monkeypatch.setenv("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "off")
    res_cli_off = mesh_trellis.executar_i23d_trellis2_local(
        item, tmp_path / "cli_off", front_png, dict(os.environ), imagem_back=back_png
    )
    assert "--imagem-back" not in res_cli_off["argv"]


# ------------------------------------------------------------------ 3. mesh & mesh_i23d auto humanoid vista_back


def test_mesh_resolver_entrada_auto_humanoid_vista_back_and_opt_outs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    front_png = _png_rgba(tmp_path / "hero_front.png")
    back_png = _png_rgba(tmp_path / "hero_back.png", (40, 80, 200, 255))
    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")

    calls: list[dict[str, Any]] = []

    def _spy_back(item, png_f, meta_c, destino, env):
        calls.append({"id": item["id"], "front": png_f, "meta": meta_c, "destino": destino})
        return {"vistas": {"front": str(png_f), "back": str(back_png)}}

    monkeypatch.setattr(concept_views_origem, "anexar_vista_back_trellis", _spy_back)
    prov = mesh.I23DProvider()

    # 1. Humanoid with frontal origem, vistas omitted, no 3/4 tag -> auto attaches vista_back
    it_auto = {"id": "hero.auto.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png)}
    img_out, meta_out = prov._resolver_entrada(it_auto, tmp_path / "d_auto", dict(os.environ))
    assert img_out == front_png
    assert len(calls) == 1
    assert isinstance(meta_out, dict) and (meta_out.get("vistas") or {}).get("back") == str(back_png)

    # 2. Explicit vistas=1 on humanoid -> opt-out (does NOT call anexar_vista_back_trellis)
    calls.clear()
    it_v1 = {"id": "hero.v1.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png), "vistas": 1}
    _, meta_v1 = prov._resolver_entrada(it_v1, tmp_path / "d_v1", dict(os.environ))
    assert calls == [] and meta_v1 is None

    # 3. 3/4 tag on humanoid -> does NOT call anexar_vista_back_trellis
    calls.clear()
    it_34 = {"id": "hero.34.01", "tipo": "personagem_humanoide", "rota": "i23d", "origem": str(front_png), "tags": ["3/4"]}
    _, meta_34 = prov._resolver_entrada(it_34, tmp_path / "d_34", dict(os.environ))
    assert calls == [] and meta_34 is None

    # 4. Non-humanoid creature -> does NOT call anexar_vista_back_trellis
    calls.clear()
    it_cri = {"id": "cri.01", "tipo": "criatura", "rota": "i23d", "origem": str(front_png)}
    _, meta_cri = prov._resolver_entrada(it_cri, tmp_path / "d_cri", dict(os.environ))
    assert calls == [] and meta_cri is None


def test_mesh_i23d_step_preserves_humanoid_back_and_passes_imagem_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v_f = _png_rgba(tmp_path / "f.png")
    v_b = _png_rgba(tmp_path / "b.png", (40, 80, 200, 255))
    v_l = _png_rgba(tmp_path / "l.png", (60, 180, 80, 255))
    v_r = _png_rgba(tmp_path / "r.png", (180, 180, 60, 255))
    cmeta = {"vistas": {"front": str(v_f), "back": str(v_b), "left": str(v_l), "right": str(v_r)}}

    monkeypatch.setattr(mesh, "modelo_escolhido", lambda: "trellis")
    monkeypatch.setattr(mesh_diag, "modelo_escolhido", lambda: "trellis")
    seen_kwargs: list[dict[str, Any]] = []

    def _fake_tr(_it, dest: Path, _im: Path, _env: dict[str, str], **kw: Any):
        seen_kwargs.append(kw)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "modelo.glb").write_bytes(_glb_bytes())
        return {"ok": True, "provedor": "trellis2_local"}

    monkeypatch.setattr(mesh_trellis, "executar_i23d_trellis2_local", _fake_tr)
    noop_pg = lambda _i, im, _d, _e: (im, {"ignorado": True})  # noqa: E731
    noop_dl = lambda *_a: {  # noqa: E731
        "report": {"ativo": False}, "albedo": "", "metallic_hint": "", "roughness_hint": "", "arquivos": []
    }

    # A: Humanoid with vistas omitted and concept_meta.vistas.back -> preserves back & passes imagem_back
    d_hum = tmp_path / "out_hum_auto"
    mesh_i23d.executar_i23d_step(
        {"id": "h.auto.01", "tipo": "personagem_humanoide", "rota": "i23d"},
        d_hum, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_hum = json.loads((d_hum / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" in vo_hum and "left" not in vo_hum and "right" not in vo_hum
    assert seen_kwargs[-1].get("imagem_back") is not None
    assert Path(seen_kwargs[-1]["imagem_back"]).is_file()

    # B: Humanoid with explicit vistas=1 -> does NOT preserve back & does NOT pass imagem_back
    d_v1 = tmp_path / "out_hum_v1"
    mesh_i23d.executar_i23d_step(
        {"id": "h.v1.01", "tipo": "personagem_humanoide", "rota": "i23d", "vistas": 1},
        d_v1, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_v1 = json.loads((d_v1 / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" not in vo_v1
    assert seen_kwargs[-1].get("imagem_back") is None

    # C: Creature without explicit vistas_ortograficas.back -> does NOT preserve back & does NOT pass imagem_back
    d_cri = tmp_path / "out_cri"
    mesh_i23d.executar_i23d_step(
        {"id": "c.01", "tipo": "criatura", "rota": "i23d"},
        d_cri, v_f, cmeta, {}, 0.0, noop_pg, noop_dl,
    )
    vo_cri = json.loads((d_cri / "modelo.json").read_text(encoding="utf-8")).get("vistas_ortograficas") or {}
    assert "back" not in vo_cri
    assert seen_kwargs[-1].get("imagem_back") is None
