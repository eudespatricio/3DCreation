"""Falhas de atualização, concorrência e orçamento incremental do destino."""

import hashlib
import json
import multiprocessing
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

from forge3d import pipeline, pipeline_report, publish
from tests.test_atomico import _criar_dados_teste


def _snapshot(d):
    return {p.name: p.read_bytes() for p in d.iterdir() if p.is_file()}


def _atualizar(tmp_path):
    s, d, m, _ = _criar_dados_teste(tmp_path)
    publish.publicar(s, d, m, "antes")
    for arq in m["files"]:
        p = s / arq["caminho"]
        p.write_bytes(p.read_bytes()[::-1])
        arq["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return s, d, m


@pytest.mark.parametrize("fase", ["copia", "rename", "manifesto"])
def test_falha_atualizacao(tmp_path, monkeypatch, fase):
    s, d, m = _atualizar(tmp_path)
    antes = _snapshot(d)
    alvo, nome = (shutil, "copyfileobj") if fase == "copia" else (os, "replace")
    original = getattr(alvo, nome)
    n = 0

    def falhar(a, b):
        nonlocal n
        if fase == "copia" or Path(b).parent == d:
            n += 1
            if n == (3 if fase == "manifesto" else 2):
                raise OSError("simulado")
        return original(a, b)

    monkeypatch.setattr(alvo, nome, falhar)
    with pytest.raises(OSError, match="simulado"):
        publish.publicar(s, d, m, "depois")
    assert _snapshot(d) == antes


def _interromper(s, d, m):
    original = os.replace

    def interromper(a, b):
        original(a, b)
        if Path(b) == d / "mesh.glb":
            os._exit(77)

    os.replace = interromper
    publish.publicar(s, d, m, "corte")


def test_interrupcao(tmp_path):
    s, d, m = _atualizar(tmp_path)
    antes = _snapshot(d)
    p = multiprocessing.get_context("spawn").Process(target=_interromper, args=(s, d, m))
    p.start()
    p.join(20)
    assert p.exitcode == 77
    publish.verificar(d, only="hash")
    assert _snapshot(d) == antes


@pytest.mark.parametrize("nome", ["plano.json", "relatorio.json"])
def test_json_atomico(tmp_path, monkeypatch, nome):
    p = tmp_path / nome
    pipeline_report._escrever_json(p, {"n": 1})

    def parar(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", parar)
    with pytest.raises(KeyboardInterrupt):
        pipeline_report._escrever_json(p, {"n": 2})
    assert json.loads(p.read_text()) == {"n": 1}


@pytest.fixture
def cena(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path))
    destino = tmp_path / "saida" / "teste"

    def rodar(id_, qtd, **kwargs):
        doc = yaml.safe_load(Path("examples/lote_01.yaml").read_text())
        doc.update(schema="forge3d/spec@7", destino_exportacao=str(destino),
                   orcamento_cena={"triangulos_max": 10000},
                   lote=[dict(doc["lote"][1], id=f"prop.potion.{id_}", quantidade_cena=qtd)])
        path = tmp_path / f"{id_}.yaml"
        path.write_text(yaml.safe_dump(doc))
        return pipeline.executar(path, **kwargs)

    return destino, rodar


@pytest.mark.blender
def test_incremental(cena):
    d, run = cena
    assert run("aa", 1)[1] == run("bb", 187)[1] == 0
    antes = _snapshot(d)
    rel, rc = run("cc", 187)
    assert rc == 3 and rel["erro"]["codigo"] == "FORGE-E-QC-SCENE"
    assert rel["orcamento_cena"]["medido"]["triangulos_cena"] == 18000
    assert antes == _snapshot(d)
    assert publish.verificar(d)["orcamento_cena"]["medido"]["triangulos_cena"] == 9024
    assert run("cc", 187, publicar_arquivos=False)[1] == 3
    assert antes == _snapshot(d)
    rel, rc = run("bb", 187)
    assert rc == 0 and rel["resumo"]["cache_hits"] == 1
    assert rel["orcamento_cena"] == publish.verificar(d)["orcamento_cena"]
    assert run("bb", 3)[1] == 0
    assert run("cc", 187, clean_dest=True)[1] == 0
    assert publish.verificar(d)["total"] == 1


@pytest.mark.blender
def test_concorrencia(cena):
    d, run = cena
    assert run("aa", 1)[1] == 0
    with ThreadPoolExecutor(2) as pool:
        codigos = list(pool.map(lambda i: run(i, 187)[1], ["bb", "cc"]))
    assert sorted(codigos) == [0, 3]
    assert publish.verificar(d)["ok"]
