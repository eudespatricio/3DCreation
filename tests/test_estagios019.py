"""Contrato de parâmetros efetivamente lidos pelos subprocessos, sem carregar CUDA."""

import json
from pathlib import Path

import pytest

from tools import trellis2_chunked_1024 as chunk


@pytest.mark.parametrize("stage", ("stage1", "stage2", "stage3", "stage4"))
def test_worker_recebe_opcoes_sem_reinterpretar(tmp_path, monkeypatch, stage):
    monkeypatch.setattr("trellis_runtime.validar", lambda repo: None)
    visto = []

    def etapa(*args):
        visto.extend(args)
        return {"ok": True, "stage": stage}

    monkeypatch.setattr(chunk, "_run_"+stage, etapa)
    raiz = str(tmp_path)
    assert chunk.main(["--stage",stage,"--imagem","a.png","--models-dir",raiz,
                       "--repo-dir",raiz,"--run-dir",raiz,"--quant","BF16","--texture-size","1536",
                       "--seed","319","--max-tokens","14000","--decimation-target","89400"]) == 0
    p = json.loads((tmp_path/f"{stage}_result.json").read_text())["parametros"]
    assert p["quant_recebida"] == "BF16" and p["texture_size_recebido"] == 1536
    assert p["carrega_pipeline"] == (stage != "stage4")
    if stage == "stage4":
        assert visto == [tmp_path, 89400, 1536]
    elif stage == "stage1":
        assert visto == [Path("a.png"),tmp_path,tmp_path,tmp_path,14000,319,"BF16"]
        assert p["steps"] == [12,25,25] and p["seed"] == 319
    else:
        assert visto == [tmp_path,tmp_path,tmp_path,"BF16"]
