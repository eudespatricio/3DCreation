"""Evidências sintéticas controladas sem direitos sobre terceiros."""
import pytest

from forge3d.licencas import avaliar, politica


@pytest.mark.parametrize("erro", ["proibido", "indireto", "sem_texto", "sem_origem", "hash", "desconhecido"])
def test_bloqueio_direitos(erro):
    p = politica()
    raiz = p["componentes"]["primitiva"]
    if erro == "proibido":
        raiz["depende"] = ["nvdiffrast"]
    elif erro == "indireto":
        p["componentes"]["core"]["depende"] = ["nvdiffrec-render"]
    elif erro == "sem_texto":
        raiz.pop("texto")
    elif erro == "sem_origem":
        raiz.pop("origem")
        raiz["tipo"] = "conversao"
    elif erro == "hash":
        raiz["sha256"] = "0" * 64
    else:
        raiz["depende"] = ["sem-revisao"]
    assert avaliar(p, "primitiva", "jogo")

def test_duas_licencas_e_integridade(tmp_path):
    from forge3d.inventario import pacotes
    dist = tmp_path/"sample-1.dist-info"
    dist.mkdir()
    (dist/"METADATA").write_text("Name: sample\nVersion: 1\n")
    nomes = ["sample-1.dist-info/a/LICENSE","sample-1.dist-info/b/LICENSE","sample.py"]
    (dist/"RECORD").write_text("".join(x+",,\n" for x in nomes))
    for k in nomes:
        p = tmp_path/k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(k)
    base = pacotes(tmp_path,True)[0]
    assert set(base["licencas"]) == set(nomes[:2])
    meta = pacotes(tmp_path)[0]
    assert meta["verificacao"] == "parcial" and base["verificacao"] == "payload"
    for k in nomes:
        p = tmp_path/k
        p.write_text("alterado")
        assert pacotes(tmp_path, True)[0]["sha256"] != base["sha256"]
        if k.endswith(".py"):
            assert pacotes(tmp_path)[0] == meta
        p.unlink()
        assert pacotes(tmp_path, True)[0]["faltam"]
        p.write_text(k)


def test_isolar_venvs(tmp_path, monkeypatch):
    from forge3d.inventario import inventario
    monkeypatch.setenv("HOME", str(tmp_path))
    for v, nome in [(".cache/forge3d/trellis2","nvdiffrec"),("limpo","regular")]:
        meta = tmp_path/v/"venv/lib/python3.12/site-packages"/(nome+"-1.dist-info")
        meta.mkdir(parents=True)
        (meta/"METADATA").write_text("Name: "+nome+"\nVersion: 1\n")
    def ativo():
        return inventario(tmp_path/"ausente",True)["ambientes"]["trellis"][0]["id"]
    monkeypatch.delenv("FORGE3D_VENV_TRELLIS2", raising=False)
    monkeypatch.delenv("FORGE3D_TRELLIS2_DIR", raising=False)
    assert ativo() == "nvdiffrec"
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR",str(tmp_path/"limpo"))
    assert ativo() == "regular"
    meta = tmp_path/"limpo/venv/lib/python3.12/site-packages/regular-1.dist-info"
    outro = tmp_path/".cache/forge3d/trellis2/venv/lib/python3.12/site-packages/nvdiffrec-1.dist-info"
    (outro/"METADATA").write_text("Name: regular\nVersion: 1\n")
    (meta/"METADATA").write_text("Name: nvdiffrec\nVersion: 1\n")
    assert ativo() == "nvdiffrec"
    monkeypatch.setenv("FORGE3D_VENV_TRELLIS2",str(tmp_path/".cache/forge3d/trellis2/venv"))
    assert ativo() == "regular"


def test_finalidades_e_cache(monkeypatch):
    from forge3d import licencas
    p = politica()
    assert not avaliar(p,"primitiva","game-ready")
    assert avaliar(p,"primitiva","premium")
    monkeypatch.setattr(licencas,"politica", lambda: p)
    a = licencas.revisao({"rota":"blocky"})
    monkeypatch.setenv("FORGE3D_FINALIDADE","jogo")
    b = licencas.revisao({"rota":"blocky"})
    p["componentes"]["primitiva"]["pendencias"] = ["atribuição"]
    assert len({a,b,licencas.revisao({"rota":"blocky"})}) == 3
    assert avaliar(p,"primitiva","jogo")


@pytest.mark.parametrize("flag", ["false", 1, False, None])
def test_g8_estrito(flag):
    from forge3d.qc_gates_ext import _avaliar_g8
    negado = {"licenca":{"uso_comercial":flag}}
    assert _avaliar_g8(negado)["status"] == "falhou"
    assert _avaliar_g8({"licenca":{"uso_comercial":True},"concept":negado})["status"] == "falhou"


def test_reimportacao_sem_historico(tmp_path,monkeypatch):
    from forge3d.licencas import validar_lote
    from forge3d.errors import ForgeError
    f = tmp_path/"previa.glb"
    f.write_bytes(b"glTF")
    monkeypatch.setenv("FORGE3D_FINALIDADE","jogo")
    for arquivo in (f,tmp_path/"original.glb"):
        if arquivo != f:
            f.rename(arquivo)
        with pytest.raises(ForgeError,match="LICENCA"):
            validar_lote({"lote":[{"id":"a","rota":"import","origem":str(arquivo),"licenca":"CC0"}]})


@pytest.mark.blender
def test_entrega_controlada(tmp_path,monkeypatch):
    from forge3d import pipeline,paths
    from forge3d.auditoria import empacotar,offline
    from forge3d.cli.main import main
    from forge3d.errors import ForgeError
    from pathlib import Path
    import yaml
    monkeypatch.setenv("FORGE3D_FINALIDADE","game-ready")
    orig = Path(__file__).parents[1]/"tests/fixtures/licenca_bloco.yaml"
    doc = yaml.safe_load(orig.read_text())
    dest = paths.dir_saida()/"prova"
    doc["destino_exportacao"] = str(dest)
    spec = tmp_path/"prova.yaml"
    spec.write_text(yaml.safe_dump(doc))
    assert main(["run", str(spec),"--no-cache"]) == 0
    assert main(["verify",str(dest)]) == 0
    from forge3d.auditoria import relatar_ativos
    monkeypatch.delenv("FORGE3D_FINALIDADE")
    ativo, = relatar_ativos(dest)
    assert ativo["usos"]["game-ready"]["estado"] == "verificado"
    assert ativo["usos"]["premium"]["estado"] == "bloqueado"
    for uso, codigo in (("game-ready",0), ("premium",5)):
        assert main(["audit-licenses","--destino",str(dest),"--finalidade",uso,"--json"]) == codigo
    rel = empacotar(dest,"game-ready")
    arq = paths.raiz_estado()/rel["pacote"]
    assert offline(arq,"game-ready")["asset"] == "prova.bloco.01"
    assert main(["audit-licenses","--zip",str(arq),"--finalidade","premium"]) == 5
    arq.write_bytes(arq.read_bytes()+b"x")
    assert main(["audit-licenses","--zip",str(arq),"--finalidade","game-ready"]) == 5
    arq.write_bytes(arq.read_bytes()[:50])
    assert main(["audit-licenses","--zip",str(arq),"--finalidade","game-ready"]) == 5
    monkeypatch.setenv("FORGE3D_FINALIDADE","game-ready")
    for ext in ("NOTICE","receipt.json"):
        arq = next(dest.glob("*."+ext))
        b = arq.read_bytes()
        arq.unlink()
        with pytest.raises(ForgeError,match="LICENCA"):
            pipeline.verificar(dest)
        arq.write_bytes(b)
    antes = {p.name:p.read_bytes() for p in dest.iterdir()}
    from forge3d import licencas
    nova = politica()
    nova["componentes"]["primitiva"]["pendencias"] = ["sem autorização"]
    with monkeypatch.context() as mp:
        mp.setattr(licencas,"politica",lambda:nova)
        assert main(["run",str(spec)]) == 5
        assert antes == {p.name:p.read_bytes() for p in dest.iterdir()}
    doc["lote"][0]["prompt"] = "outra fonte"
    spec.write_text(yaml.safe_dump(doc))
    for etapa in ("plan","run"):
        assert main([etapa,str(spec)]) == 5
        assert antes == {p.name:p.read_bytes() for p in dest.iterdir()}


def test_revisao_peso_e_backend(tmp_path, monkeypatch):
    from forge3d.licencas import revisao
    monkeypatch.setenv("FORGE3D_MODELO_MESH","trellis2")
    monkeypatch.setenv("FORGE3D_TRELLIS2_DIR",str(tmp_path))
    peso = tmp_path/"models"/"local.gguf"
    peso.parent.mkdir()
    peso.write_bytes(b"a")
    a = revisao({"rota":"i23d"})
    bloco = revisao({"rota":"blocky"})
    peso.write_bytes(b"b")
    b = revisao({"rota":"i23d"})
    monkeypatch.setenv("FORGE3D_TRELLIS2_QUANT","Q4_0")
    assert len({a,b,revisao({"rota":"i23d"})}) == 3
    assert bloco == revisao({"rota":"blocky"})


def test_sem_record_nao_atesta_payload(tmp_path):
    from forge3d.inventario import pacotes
    meta = tmp_path/"teste-1.dist-info"
    meta.mkdir()
    (meta/"METADATA").write_text("Name: teste\nVersion: 1\n")
    (tmp_path/"teste.py").write_text("pass")
    item, = pacotes(tmp_path, True)
    assert item["faltam"] and item["verificacao"] == "parcial"


def test_processo_observado(tmp_path):
    import json
    from forge3d.errors import ForgeError
    from forge3d.inventario import processos, sha
    f = tmp_path/"trace-1.json"
    r = tmp_path/"raster_uv.py"
    r.write_text("pass")
    with pytest.raises(ForgeError):
        processos(tmp_path,r)
    dado = dict(pid=1,pai=0,modulos=["raster_uv"],nativos=[],eventos=[["peso","privado"]],
                raster=dict(arquivo=r.name,sha256=sha(r),adjacente=True))
    f.write_text(json.dumps(dado))
    assert processos(tmp_path,r)[0]["raster"] is True
    assert "privado" not in json.dumps(processos(tmp_path,r))
    r.write_text("alterado")
    with pytest.raises(ForgeError):
        processos(tmp_path,r)
    r.write_text("pass")
    dado["nativos"].append("_nvdiffrast_c.so")
    f.write_text(json.dumps(dado))
    with pytest.raises(ForgeError):
        processos(tmp_path,r)
