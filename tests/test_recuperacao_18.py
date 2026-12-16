"""Visibilidade da troca, replay de ledger e rejeição de relatórios parciais."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from forge3d import index, paths, publish, sync
from forge3d.canonical import sha256_arquivo
from forge3d.errors import ForgeError
from forge3d.ui import catalog
from tests.test_integridade_18 import _atualizar
from tests.test_sync import _publicar_valido


def test_janela_externa_e_leitores_coordenados(tmp_path, monkeypatch):
    destino = _publicar_valido(tmp_path)
    staging = tmp_path / "staging"
    arquivo = next(destino.glob("*.manifest.json"))
    man = json.loads(arquivo.read_text())
    glb = man["files"][0]
    dado = staging / glb["caminho"]
    dado.write_bytes(dado.read_bytes().replace(b"prop.sync.01", b"prop.sync.02", 1))
    assert sha256_arquivo(dado) != glb["sha256"]
    glb["sha256"] = sha256_arquivo(dado)
    janela, liberar = Event(), Event()
    original = os.replace

    def esperar(a, b):
        original(a, b)
        if Path(b) == destino / dado.name:
            janela.set()
            assert liberar.wait(15)

    monkeypatch.setattr(os, "replace", esperar)
    saida = tmp_path / "copia"
    with ThreadPoolExecutor(3) as pool:
        troca = pool.submit(publish.publicar, staging, destino, man, "troca")
        try:
            assert janela.wait(10)
            # Consumidor alheio ao protocolo, na janela entre os dois renames.
            anterior = json.loads(arquivo.read_text())["files"][0]["sha256"]
            assert anterior != sha256_arquivo(destino / dado.name)
            verificar = pool.submit(publish.verificar, destino, only="hash")
            copiar = pool.submit(sync.executar, destino, saida)
            assert not verificar.done() and not copiar.done()
        finally:
            liberar.set()
        troca.result()
        assert verificar.result()["ok"]
        assert copiar.result()["ok"]
        assert sha256_arquivo(saida / dado.name) == glb["sha256"]


@pytest.mark.parametrize("apos_gravar", [False, True])
def test_retomada_do_commit_sem_duplicar_evento(tmp_path, monkeypatch, apos_gravar):
    s, d, m = _atualizar(tmp_path)
    m["geometry"]["triangulos"] = 130
    salvar = index.registrar_ledger

    def interromper(evento):
        if apos_gravar:
            salvar(evento)
        raise OSError("corte no ledger")

    with monkeypatch.context() as patch:
        patch.setattr(index, "registrar_ledger", interromper)
        with pytest.raises(OSError, match="corte no ledger"):
            publish.publicar(s, d, m, "depois")
    for _ in range(2):
        publish.verificar(d, only="hash")
    assert index.consultar()[0]["triangulos"] == 130
    assert (d / "mesh.glb").read_bytes() == (s / "mesh.glb").read_bytes()
    registros = paths.arquivo_ledger().read_text().splitlines()
    assert [json.loads(r)["run_id"] for r in registros] == ["antes", "depois"]


def test_hash_do_staging_antes_da_ativacao(tmp_path):
    s, d, m = _atualizar(tmp_path)
    antes = index.consultar()
    m["files"][-1]["sha256"] = "0" * 64
    with pytest.raises(ForgeError, match="hash"):
        publish.publicar(s, d, m, "depois")
    assert index.consultar() == antes
    assert (d / "mesh.glb").read_bytes() != (s / "mesh.glb").read_bytes()


@pytest.mark.parametrize("incompleto", ["", "{", "{}", '{"run_id":"exemplo"}'])
def test_ui_recusa_documentos_incompletos(incompleto):
    pasta = paths.dir_runs() / "exemplo"
    pasta.mkdir(parents=True)
    for nome in ("plano.json", "relatorio.json"):
        (pasta / nome).write_text(incompleto)
    item = catalog.listar_runs()["runs"][0]
    assert not item["tem_plano"] and not item["tem_relatorio"]
    with pytest.raises(ForgeError):
        catalog.obter_run("exemplo")


def test_ledger_interrompido_no_meio_de_um_caractere(tmp_path, monkeypatch):
    s, d, m = _atualizar(tmp_path)
    ledger = paths.arquivo_ledger()
    antes = ledger.read_bytes()

    class Corte:
        def __init__(self, arquivo):
            self.arquivo = arquivo

        def __getattr__(self, nome):
            return getattr(self.arquivo, nome)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.arquivo.close()

        def __iter__(self):
            return iter(self.arquivo)

        def write(self, dado):
            raw = dado if isinstance(dado, bytes) else dado.encode()
            self.arquivo.flush()
            os.write(self.arquivo.fileno(), raw[:raw.index("ç".encode()) + 1])
            raise OSError("interrupcao parcial")

    def abrir(arquivo, *args, **kwargs):
        fh = open(arquivo, *args, **kwargs)
        return Corte(fh) if arquivo == ledger else fh

    with monkeypatch.context() as patch:
        patch.setattr(index, "open", abrir, raising=False)
        with pytest.raises(OSError, match="interrupcao parcial"):
            publish.publicar(s, d, m, "mudança")
    assert ledger.read_bytes().startswith(antes)
    # Um evento de outro lote pode chegar antes da recuperação do destino.
    index.registrar_ledger({"evento": "run", "run_id": "outra"})
    publish.verificar(d, only="hash")
    assert ledger.read_bytes().startswith(antes)
    assert [json.loads(r)["run_id"] for r in ledger.read_text().splitlines()] == [
        "antes", "mudança", "outra"
    ]


def test_ledger_compara_campo_de_transacao():
    index.registrar_ledger({"run_id": "igual"})
    index.registrar_ledger({"transacao": "igual", "run_id": "seguinte"})
    assert len(paths.arquivo_ledger().read_text().splitlines()) == 2
