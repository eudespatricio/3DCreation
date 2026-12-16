"""Regressões da opção de mãos livres e do ajuste de passada."""
import pytest

from blender.anatomia_pos import contexto, selecionar, estado
from forge3d.canonical import revisao_pos


def pedido(*tags):
    return dict(item=dict(tipo="personagem_humanoide", esqueleto="r15@1", auto_rig=True, tags=list(tags),
                          altura_metros=1.7, rota="import", frente_origem="-Y", origem_textura="vista.png"))


@pytest.mark.parametrize("tag", ["luvas", "dedos_unidos", "punho", "gloves", "grip"])
def test_negativos(tag):
    assert not selecionar(pedido("maos_livres", tag), "livres")[0]


def test_fallback_e_isolamento(monkeypatch):
    monkeypatch.setenv("FORGE3D_ANATOMIA", "livres")
    assert not selecionar(pedido(), "livres")[0]
    job = pedido("maos_livres")
    with contexto(job):
        assert estado()["modo"] == "livres"
        with contexto(pedido("luvas")):
            assert not estado()["modo"]
        assert estado()["modo"] == "livres"
    assert not estado()
    for chave, valor in (("altura_metros", .1), ("animacoes", [{}]), ("auto_rig", False), ("frente_origem", "")):
        assert not selecionar({"item": {**job["item"], chave: valor}}, "livres")[0]


def test_cache_de_recurso_opcional(tmp_path, monkeypatch):
    monkeypatch.delenv("FORGE3D_ANATOMIA", raising=False)
    a = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "apoio")
    b = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "livres")
    monkeypatch.setenv("FORGE3D_MPFB_DADOS", str(tmp_path))
    c = revisao_pos()
    p = tmp_path / "3dobjs/base.obj"
    p.parent.mkdir()
    p.write_text("a")
    d = revisao_pos()
    p.write_text("b")
    assert len({a, b, c, d, revisao_pos()}) == 5


@pytest.mark.blender
def test_apoio_ciclico(tmp_path):
    import json
    import subprocess
    from pathlib import Path

    from forge3d.post import binario

    job = tmp_path / "caso.json"
    script = tmp_path / "ciclo.py"
    job.write_text(json.dumps({"lib": str(Path(__file__).resolve().parents[1] / "blender")}))
    script.write_text("""
import sys,json
from pathlib import Path
import numpy as np
job = Path(sys.argv[-1])
sys.path.insert(0,json.loads(job.read_text())["lib"])
from locomocao import ajustar
passos = np.array([[.002, -.01], [-.002, -.03], [.001, -.011], [-.001, -.029]])
xy, passo = ajustar(4, list(enumerate(passos, 1)), 1.8)
assert ajustar(4, [], 1.8) is None
antes = passos + [0, passo]
job.with_suffix(".res").write_text(json.dumps({
    "loop": np.array_equal(xy[0],xy[-1]), "passo": passo,
    "razao": np.linalg.norm(antes + np.diff(xy, axis=0)) / np.linalg.norm(antes)
}))
""")
    subprocess.run(
        [binario(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--", str(job)],
        check=True, timeout=60, capture_output=True,
    )
    dados = json.loads(job.with_suffix(".res").read_text())
    assert dados["loop"] and dados["passo"] == pytest.approx(.02)
    assert dados["razao"] < 1
