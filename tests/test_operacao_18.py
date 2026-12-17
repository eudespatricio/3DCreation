"""Isolamento de testes, preflight por rota e retenção."""

from forge3d import doctor, gc, paths, pipeline_overlap
from forge3d.qc_cena import verificar_g11_orcamento_cena


def test_isolamento_padrao(tmp_path):
    assert paths.raiz_config().is_relative_to(tmp_path)
    assert paths.raiz_estado().is_relative_to(tmp_path)


def test_diagnostico(monkeypatch):
    monkeypatch.setattr(doctor.post, 'versao', lambda: (5, 2, 5))
    monkeypatch.setattr(pipeline_overlap, "_ler_ram_host_mb", lambda: (17985, 13100))
    rel = doctor.checar()
    assert rel["recursos"]["overlap"]["automatico"] is False
    assert rel["recursos"]["ram_total_mib"] == 17985
    assert "motivo" in rel["rotas"]["mesh"]
    assert rel["rotas"]["blocky"]["pronto"]
    ag = rel["conectores_ia"]["antigravity"]
    assert "sessao" in ag and ag["servico_verificado"] is False
    if not ag["ok"]:
        resumo = next(c for c in rel["checks"] if c["nome"] == "conectores_ia")
        assert "antigravity: indisponivel nesta sessao" in resumo["detalhe"]
    assert rel["allowlist"]["total"] >= 1


def test_retencao_simulada():
    rel = gc.executar()
    assert set(rel["por_tipo"]) == {"staging", "runs", "cache"}
    assert all(v["bytes"] == 0 for v in rel["por_tipo"].values())


def test_custo_conservador():
    texturas = [{"id": str(n), "px": 1024, "canais": c, "sha256": "a"} for n, c in enumerate([1, 4])]
    rel = verificar_g11_orcamento_cena([{"id": "a", "texturas": texturas, "perfil": "godot4"}])
    med = rel["medido"]
    assert med["conteudos_distintos"] == 1 and med["texturas_unicas"] == 2
    assert med["vram_texturas_mb"] == 2.0
    assert med["vram_estimada_mib_por_engine"]["godot"] == 2.0


def test_limites_de_overlap():
    for total, livre, esperado in ((17999, 11000, False), (18000, 9999, False), (18000, 10000, True)):
        assert pipeline_overlap.ram_suficiente(total, livre) is esperado


def test_sem_windows(monkeypatch):
    from forge3d import recursos

    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    assert not recursos.volume_wsl()["disponivel"]


def test_estado_ativo_exclui_gc():
    import pytest

    from forge3d import locks
    from forge3d.errors import ForgeError

    with locks.uso_estado(), pytest.raises(ForgeError, match="em uso"):
        gc.executar(aplicar=True)


def test_materiais_resolucoes_e_engines():
    comum = {"mesh_key": "m", "quantidade_cena": 3, "primitivas": 2}
    t = {"id": "a", "px": 512, "canais": 1, "sha256": "mapa", "bytes": 20}
    itens = [
        dict(comum, id="a", perfil="godot4-aa", material_key="x", texturas=[t]),
        dict(comum, id="b", perfil="godot4-aa", material_key="x", texturas=[t]),
        dict(comum, id="c", perfil="roblox-aa-80", material_key="y",
             texturas=[dict(t, id="b", embutida=True), dict(t, id="c", px=2048, canais=4, sha256="outro")]),
    ]
    med = verificar_g11_orcamento_cena(itens)["medido"]
    assert med["vram_estimada_mib_por_engine"] == {"godot": 0.17, "roblox": 5.5}
    assert med["conteudos_distintos"] == med["arquivos_textura"] == 2
    assert med["bytes_imagens"] == 60
    assert med["embutidas_iguais_externas"] == 1
    assert med["draw_calls_estimados"] == 4


def test_allowlist_somente_leitura(rodar_cli, sandbox):
    codigo, rel = rodar_cli(["allowlist", "diagnostico", "--json"], esperar_json=True)
    assert codigo == 0 and rel["total"] == 1
    assert "raizes" not in rel
    assert not (sandbox["home"] / ".config/forge3d/allowlist.yaml").exists()


def test_estado_concorrente_sem_reutilizar_arquivo_do_processo():
    import os
    from concurrent.futures import ThreadPoolExecutor

    paths.garantir_dirs()
    outro = paths.raiz_estado() / f".escrita.{os.getpid()}"
    outro.write_bytes(b"teste em andamento")
    with ThreadPoolExecutor(4) as pool:
        resultados = list(pool.map(lambda _: doctor._checar_estado(), range(12)))
    assert all(item["ok"] for item in resultados)
    assert outro.read_bytes() == b"teste em andamento"
