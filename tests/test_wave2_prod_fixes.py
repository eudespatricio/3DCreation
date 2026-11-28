"""Testes comportamentais independentes (Wave 2 Red-phase) para fixes de producao."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from forge3d import pipeline_item, publish, qc, qc_volumetria
from forge3d.errors import ForgeError
from tests.test_seguranca_e_qc import _glb_bytes

RAIZ = Path(__file__).resolve().parents[1]


def _carregar_modulo_tools(nome_arquivo: str) -> Any:
    caminho = RAIZ / "tools" / nome_arquivo
    spec = importlib.util.spec_from_file_location(f"_tools_w2_{caminho.stem}", caminho)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _subdivided_box(
    x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, *, nx: int = 1, ny: int = 1, offset: int = 0
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Caixa fechada manifold com faces Z+ e Z- subdivididas em grade nx x ny."""
    verts: list[tuple[float, float, float]] = []
    for z in (z0, z1):
        for iy in range(ny + 1):
            y = y0 + (y1 - y0) * iy / ny
            for ix in range(nx + 1):
                verts.append((x0 + (x1 - x0) * ix / nx, y, z))
    stride = nx + 1
    top_off = (nx + 1) * (ny + 1)
    tris: list[tuple[int, int, int]] = []
    for iy in range(ny):
        for ix in range(nx):
            b00 = offset + iy * stride + ix
            b10, b01, b11 = b00 + 1, b00 + stride, b00 + stride + 1
            t00, t10, t01, t11 = b00 + top_off, b10 + top_off, b01 + top_off, b11 + top_off
            tris.extend(((b00, b01, b11), (b00, b11, b10), (t00, t11, t01), (t00, t10, t11)))
    ring = (
        [offset + ix for ix in range(nx)]
        + [offset + iy * stride + nx for iy in range(ny)]
        + [offset + ny * stride + ix for ix in range(nx, 0, -1)]
        + [offset + iy * stride for iy in range(ny, 0, -1)]
    )
    for k, bi in enumerate(ring):
        bj = ring[(k + 1) % len(ring)]
        ti, tj = bi + top_off, bj + top_off
        tris.extend(((bi, bj, tj), (bi, tj, ti)))
    return verts, tris


def _malha_asas_planas_com_corpo() -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Asas finas planas (z=-0.03..0.03) + corpo solido (z=0.04..0.57), watertight e >48 tris."""
    v_w, t_w = _subdivided_box(-1.0, 1.0, 0.0, 2.0, -0.03, 0.03, nx=4, ny=4, offset=0)
    v_b, t_b = _subdivided_box(-0.06, 0.06, 0.4, 1.6, 0.04, 0.57, nx=2, ny=2, offset=len(v_w))
    return v_w + v_b, t_w + t_b


def _casca_oca_curva_aberta() -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Casca unica curva sem costas (front_cov alta, back_cov baixa, z_fill_ratio < 0.16)."""
    nx, ny = 8, 8
    verts: list[tuple[float, float, float]] = []
    stride = nx + 1
    for iy in range(ny + 1):
        v = -1.0 + 2.0 * iy / ny
        for ix in range(nx + 1):
            u = -1.0 + 2.0 * ix / nx
            z = -0.25 + 0.35 * min(1.0, 0.5 * (u * u + v * v))
            verts.append((u, 1.0 + v, z))
    tris: list[tuple[int, int, int]] = []
    for iy in range(ny):
        for ix in range(nx):
            i00 = iy * stride + ix
            i10, i01, i11 = i00 + 1, i00 + stride, i00 + stride + 1
            tris.extend(((i00, i01, i11), (i00, i11, i10)))
    return verts, tris


def test_medir_bordas_glb_contagem_e_objetos_sem_faces() -> None:
    optim = _carregar_modulo_tools("trellis2_optim.py")
    tet_faces = [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)]
    open_faces = [(0, 1, 2), (0, 2, 3)]

    assert optim.medir_bordas_glb(SimpleNamespace(faces=tet_faces)) == (0, 6)
    assert optim.medir_bordas_glb(SimpleNamespace(faces=open_faces)) == (4, 5)
    scene = SimpleNamespace(
        geometry={"closed": SimpleNamespace(faces=tet_faces), "open": SimpleNamespace(faces=open_faces)}
    )
    assert optim.medir_bordas_glb(scene) == (4, 11)
    assert optim.medir_bordas_glb(SimpleNamespace()) == (0, 0)
    assert optim.medir_bordas_glb(SimpleNamespace(faces=[])) == (0, 0)
    assert optim.medir_bordas_glb(None) == (0, 0)


def test_executar_to_glb_seguro_fill_holes_e_fallback_remove_inner_faces(
    capsys: pytest.CaptureFixture[str],
) -> None:
    t2_mod = _carregar_modulo_tools("trellis2_infer.py")
    fill_calls: list[dict[str, Any]] = []
    rnb_flags: list[Any] = []

    def fake_rnb(grid: Any, band: float = 1.0, remove_inner_faces: bool = False) -> str:
        rnb_flags.append(remove_inner_faces)
        return f"dc:{grid}:{remove_inner_faces}"

    class FakeCuMesh:
        def fill_holes(self, **kwargs: Any) -> None:
            fill_calls.append(dict(kwargs))

        def uv_unwrap(self, *_a: Any, **_kw: Any) -> str:
            return "uv_ok"

    orig_uv = FakeCuMesh.uv_unwrap
    cumesh_mod = SimpleNamespace(remeshing=SimpleNamespace(remesh_narrow_band_dc=fake_rnb), CuMesh=FakeCuMesh)
    mesh_out = SimpleNamespace(vertices=[1], faces=[1], attrs="a", coords="c", layout={}, voxel_size=0.01)

    closed_glb = SimpleNamespace(faces=[(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)], tag="closed")
    open_glb = SimpleNamespace(faces=[(0, 1, 2), (0, 2, 3)], tag="open")
    calls = 0

    def to_glb_perfurado(**_kw: Any) -> Any:
        nonlocal calls
        calls += 1
        cumesh_mod.remeshing.remesh_narrow_band_dc("g", 1.0)
        cumesh_mod.CuMesh().uv_unwrap()
        return open_glb if calls == 1 else closed_glb

    glb, meta = t2_mod._executar_to_glb_seguro(
        SimpleNamespace(postprocess=SimpleNamespace(to_glb=to_glb_perfurado)),
        cumesh_mod,
        mesh_out,
        decimation_target=12000,
        texture_size=1024,
        remesh=True,
        remesh_project=0.9,
        timeout_s=5.0,
    )
    err = capsys.readouterr().err
    assert glb is closed_glb and calls == 2
    assert rnb_flags == [True, False]
    assert fill_calls and fill_calls[0].get("max_hole_perimeter") == pytest.approx(0.25)
    assert "remove_inner_faces" in err
    assert meta["bordas_abertas"] == 0
    assert meta["arestas_totais"] == 6
    assert meta["frac_bordas_abertas"] == 0.0
    assert meta["bordas_abertas_com_remove_inner_faces"] == 4
    assert meta["remove_inner_faces_fallback"] is True
    assert meta["remove_inner_faces_aplicado"] is False
    assert cumesh_mod.remeshing.remesh_narrow_band_dc is fake_rnb
    assert FakeCuMesh.uv_unwrap is orig_uv

    # Limiar absoluto > 500 bordas mesmo com fracao <= 0.05 dispara fallback
    many_open_faces = [(i * 3, i * 3 + 1, i * 3 + 2) for i in range(167)]  # 501 open edges / 501 edges
    big_closed = [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)]
    calls_big = 0

    def to_glb_501(**_kw: Any) -> Any:
        nonlocal calls_big
        calls_big += 1
        cumesh_mod.remeshing.remesh_narrow_band_dc("g", 1.0)
        return SimpleNamespace(faces=many_open_faces) if calls_big == 1 else SimpleNamespace(faces=big_closed)

    glb_501, meta_501 = t2_mod._executar_to_glb_seguro(
        SimpleNamespace(postprocess=SimpleNamespace(to_glb=to_glb_501)),
        cumesh_mod,
        mesh_out,
        decimation_target=12000,
        texture_size=1024,
        remesh=True,
        remesh_project=0.9,
        timeout_s=5.0,
    )
    assert calls_big == 2 and glb_501.faces == big_closed and meta_501["remove_inner_faces_fallback"] is True

    # Sem .faces (dummy) ou 0 bordas abertas: sem segunda chamada
    calls_dummy = 0

    def to_glb_dummy(**_kw: Any) -> Any:
        nonlocal calls_dummy
        calls_dummy += 1
        cumesh_mod.remeshing.remesh_narrow_band_dc("g", 1.0)
        return SimpleNamespace(tag="dummy_no_faces")

    glb_d, meta_d = t2_mod._executar_to_glb_seguro(
        SimpleNamespace(postprocess=SimpleNamespace(to_glb=to_glb_dummy)),
        cumesh_mod,
        mesh_out,
        decimation_target=12000,
        texture_size=1024,
        remesh=True,
        remesh_project=0.9,
        timeout_s=5.0,
    )
    assert calls_dummy == 1 and glb_d.tag == "dummy_no_faces"
    assert meta_d["bordas_abertas"] == 0 and meta_d["remove_inner_faces_fallback"] is False


def test_qc_volumetria_aceita_asas_planas_solidas_mas_reprova_casca_oca() -> None:
    item = {"id": "dino.pteranodon.01", "tipo": "criatura", "rota": "i23d", "altura_metros": 1.2}
    v_wing, t_wing = _malha_asas_planas_com_corpo()
    uvs_w = [(0.1 + 0.8 * (i % 5) / 4.0, 0.1 + 0.8 * ((i // 5) % 5) / 4.0) for i in range(len(v_wing))]
    gltf_w, bin_w = qc.ler_glb_bin(_glb_bytes(verts=v_wing, tris=t_wing, uvs=uvs_w))
    res_wing = qc_volumetria.avaliar_volumetria_glb(gltf_w, bin_w, item, {})

    assert res_wing["aplicavel"] is True
    assert res_wing["z_fill_ratio"] < 0.16
    assert res_wing["aabb_fill"] < 0.14
    assert res_wing["shell_solidity"] >= 0.50
    assert res_wing["front_cov"] >= 0.90 and res_wing["back_cov"] >= 0.90
    assert res_wing["depth_ratio_z"] >= 0.12
    assert res_wing["aprovado"] is True, res_wing
    assert "cavidade_profunda_z" not in res_wing["motivos"]

    v_hol, t_hol = _casca_oca_curva_aberta()
    uvs_h = [(0.1 + 0.8 * (i % 5) / 4.0, 0.1 + 0.8 * ((i // 5) % 5) / 4.0) for i in range(len(v_hol))]
    gltf_h, bin_h = qc.ler_glb_bin(_glb_bytes(verts=v_hol, tris=t_hol, uvs=uvs_h))
    res_hol = qc_volumetria.avaliar_volumetria_glb(gltf_h, bin_h, item, {})
    assert res_hol["aplicavel"] is True and res_hol["aprovado"] is False
    assert "cavidade_profunda_z" in res_hol["motivos"] or len(res_hol["motivos"]) > 0


def test_falha_recuperavel_pos_cpu_regras_de_elegibilidade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bruto_dir = tmp_path / "bruto"
    bruto_dir.mkdir()
    monkeypatch.delenv("FORGE3D_CPU_RETRY", raising=False)

    rel_g3 = {"aprovado": False, "gates": [{"id": "G3", "status": "falhou"}]}
    assert pipeline_item._falha_recuperavel_pos_cpu(rel_g3, bruto_dir) == (False, [])

    (bruto_dir / "modelo.glb").write_bytes(_glb_bytes())
    assert pipeline_item._falha_recuperavel_pos_cpu(rel_g3, bruto_dir) == (True, ["G3"])

    monkeypatch.setenv("FORGE3D_CPU_RETRY", "0")
    assert pipeline_item._falha_recuperavel_pos_cpu(rel_g3, bruto_dir) == (False, [])
    monkeypatch.delenv("FORGE3D_CPU_RETRY", raising=False)

    rel_g15_vol = {
        "aprovado": False,
        "gates": [{"id": "G1", "status": "falhou"}, {"id": "G15", "status": "falhou", "motivo": "volumetria_g15b_reprovada"}],
    }
    assert pipeline_item._falha_recuperavel_pos_cpu(rel_g15_vol, bruto_dir) == (True, ["G1", "G15"])

    for gate_nr in (
        {"id": "G2", "status": "falhou"},
        {"id": "G6", "status": "falhou"},
        {"id": "G7", "status": "falhou"},
        {"id": "G16", "status": "falhou"},
        {"id": "G15", "status": "falhou", "motivo": "baixa_fidelidade_concept_3d"},
    ):
        assert pipeline_item._falha_recuperavel_pos_cpu({"aprovado": False, "gates": [gate_nr]}, bruto_dir) == (False, [])

    # Bruto oco (aabb_fill < 0.06) nao e elegivel
    v_oco, t_oco = _casca_oca_curva_aberta()
    uvs_o = [(0.1, 0.1)] * len(v_oco)
    (bruto_dir / "modelo.glb").write_bytes(_glb_bytes(verts=v_oco, tris=t_oco, uvs=uvs_o))
    assert pipeline_item._falha_recuperavel_pos_cpu(rel_g3, bruto_dir) == (False, [])


def test_processar_bruto_cpu_retry_recupera_e_nao_reexecuta_em_nao_recuperavel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge3d import qc as qc_mod

    bruto_dir = tmp_path / "bruto"
    final_dir = tmp_path / "final"
    bruto_dir.mkdir()
    final_dir.mkdir()
    (bruto_dir / "modelo.glb").write_bytes(_glb_bytes())

    item = {"id": "prop.bau.01", "tipo": "prop_estatico", "rota": "i23d", "retopologia": "quadriflow"}
    tarefa = {"chave": "k_bau"}
    prep = {
        "provider": SimpleNamespace(nome="trellis2", versao="1", determinism="D1"),
        "bruto": SimpleNamespace(dir=bruto_dir),
        "licenca": {"uso_comercial": True},
    }
    perfil = {"nome": "roblox-aa-80"}
    pos_calls: list[tuple[dict, dict | None]] = []
    qc_items: list[dict] = []
    saved_cache: list[Any] = []

    def fake_pos(it: dict, _perf: dict, _bruto: Any, _run_id: str, env_extra: dict[str, str] | None = None) -> dict:
        pos_calls.append((dict(it), dict(env_extra) if env_extra else None))
        return {"dir_final": str(final_dir), "arquivos": [], "medidas": {}}

    qc_seq = [
        {"aprovado": False, "medidas": {"triangulos": 100}, "gates": [{"id": "G1", "status": "falhou"}, {"id": "G3", "status": "falhou"}]},
        {"aprovado": True, "medidas": {"triangulos": 100}, "gates": [{"id": "G1", "status": "ok"}]},
    ]

    def fake_qc(it: dict, _perf: dict, _dir: Path, _res: dict) -> dict:
        qc_items.append(dict(it))
        return qc_seq.pop(0)

    monkeypatch.setattr(qc_mod, "verificar", fake_qc)
    monkeypatch.setattr(publish, "salvar_cache", lambda *a, **kw: saved_cache.append((a, kw)))
    monkeypatch.setattr(pipeline_item, "perfil_resolvido", lambda p: p)

    res, _rel, _prov, _lic = pipeline_item._processar_bruto(
        item, tarefa, prep, perfil=perfil, run_id="r1", pos_fn=fake_pos, env_extra_post=None
    )
    assert len(pos_calls) == 2
    retry_item, retry_env = pos_calls[1]
    assert retry_item["retopologia"] == "padrao"
    assert (retry_item.get("suavizacao_normais") or {}).get("modo") == "hard_surface"
    assert retry_env is not None
    assert retry_env.get("FORGE3D_POST_RETRY") == "1"
    assert retry_env.get("FORGE3D_UV_FALLBACK_STRICT") == "1"
    assert qc_items[1]["retopologia"] == "quadriflow"
    assert res.get("cpu_retry_recuperado") is True
    assert len(saved_cache) == 1

    # Nao tenta retry quando G15 baixa_fidelidade_concept_3d ou G16 falha
    for fatal_gate in ({"id": "G15", "status": "falhou", "motivo": "baixa_fidelidade_concept_3d"}, {"id": "G16", "status": "falhou"}):
        pos_calls.clear()
        monkeypatch.setattr(
            qc_mod, "verificar", lambda *_a, _fg=fatal_gate: {"aprovado": False, "medidas": {"triangulos": 10}, "gates": [_fg]}
        )
        with pytest.raises(ForgeError):
            pipeline_item._processar_bruto(
                item, tarefa, prep, perfil=perfil, run_id="r2", pos_fn=fake_pos, env_extra_post=None
            )
        assert len(pos_calls) == 1
