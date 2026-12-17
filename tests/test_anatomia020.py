"""Regressões da opção de mãos livres e do ajuste de passada."""
import sys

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
    monkeypatch.setitem(sys.modules, "numpy", object())
    with contexto(job):
        assert estado()["modo"] == "livres"
        with contexto(pedido("luvas")):
            assert not estado()["modo"]
        assert estado()["modo"] == "livres"
    assert not estado()
    for chave, valor in (("altura_metros", .1), ("animacoes", [{}]), ("auto_rig", False), ("frente_origem", "")):
        assert not selecionar({"item": {**job["item"], chave: valor}}, "livres")[0]


@pytest.mark.parametrize("modo", ["livres", "solida", "apoio", "protegida", "modular", "premium"])
def test_sem_numpy_recusa_antes_da_adaptacao(monkeypatch, modo):
    monkeypatch.setitem(sys.modules, "numpy", None)
    monkeypatch.setenv("FORGE3D_ANATOMIA", modo)
    job = pedido("maos_livres", "corpo_solido") if modo != "protegida" else pedido("luva")
    job["item"].update(template_humanoide=True, esqueleto="godot-humanoid-aa@1", limite_triangulos=32000)
    assert selecionar(job, modo)[0] == modo
    with contexto(job):
        assert not estado()["modo"]
        assert "NumPy" in estado()["info"]["anatomia"]["motivo"]
    assert not estado()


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


def test_ombro_sem_trocar_a_mao(monkeypatch):
    assert selecionar(pedido("luvas"), "protegida")[0] == "protegida"
    assert selecionar(pedido("dedos_unidos"), "protegida")[0] == "protegida"
    assert not selecionar(pedido("maos_livres"), "protegida")[0]
    job = pedido("luvas")
    for chave, valor in (("altura_metros", 0.1), ("rota", "mesh"), ("frente_origem", None), ("auto_rig", False)):
        assert not selecionar({"item": {**job["item"], chave: valor}}, "protegida")[0]
    monkeypatch.setenv("FORGE3D_ANATOMIA", "protegida")
    revisao = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "apoio")
    assert revisao != revisao_pos()


def test_fonte_distinta_no_cache(monkeypatch):
    monkeypatch.delenv("FORGE3D_CENA_EDITAVEL", raising=False)
    antes = revisao_pos()
    monkeypatch.setenv("FORGE3D_CENA_EDITAVEL", "1")
    assert revisao_pos() != antes


def test_template_opt_in_e_revisao(monkeypatch):
    from forge3d.providers.mesh import MeshProvider

    j = pedido()
    assert not selecionar(j, "modular")[0]
    j["item"]["template_humanoide"] = True
    assert selecionar(j, "modular")[0] == "modular"
    monkeypatch.delenv("FORGE3D_ANATOMIA", raising=False)
    provider = MeshProvider()
    a = provider.versao
    r = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "modular")
    assert a != provider.versao and r != revisao_pos()


@pytest.mark.blender
def test_cena_portatil_do_produtor(tmp_path):
    import json
    import subprocess
    from pathlib import Path

    from forge3d.post import binario

    job = tmp_path / "pedido.json"
    script = tmp_path / "editar.py"
    job.write_text(json.dumps({"lib": str(Path(__file__).resolve().parents[1] / "blender")}))
    script.write_text("""
import sys, json, bpy
from pathlib import Path
job = Path(sys.argv[-1])
sys.path.insert(0, json.loads(job.read_text())["lib"])
from cena_editavel import guardar
dest = job.parent
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.object.armature_add()
rig = bpy.context.object
rig.keyframe_insert("location", frame=1)
rig.location.x = .1
rig.keyframe_insert("location", frame=5)
rig.animation_data.action.name = "idle"
bpy.ops.mesh.primitive_cube_add()
body = bpy.context.object
body.modifiers.new("Skin", "ARMATURE").object = rig
mat = bpy.data.materials.new("Tecido")
mat.use_nodes = True
body.data.materials.append(mat)
img = bpy.data.images.new("Teste", width=8, height=8)
img.filepath_raw = str(dest/"mapa.png")
img.file_format = "PNG"
img.save()
mat.node_tree.nodes.new("ShaderNodeTexImage").image = bpy.data.images.load(img.filepath_raw)
guardar(body, rig, dest, [{"nome":"idle"}])
try:
    guardar(body, rig, dest, [{"nome":"idle"}])
    raise AssertionError("sobrescreveu a fonte")
except ValueError:
    pass
bpy.ops.wm.open_mainfile(filepath=str(dest/"producao.blend"),load_ui=False,use_scripts=False)
job.with_suffix(".res").write_text(json.dumps({
    "mapas":[i.filepath for i in bpy.data.images if i.packed_file],
    "acoes":[a.name for a in bpy.data.actions if a.slots and a.layers],
    "objetos":len(bpy.context.scene.objects)
}))
""")
    subprocess.run(
        [binario(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--", str(job)],
        check=True, timeout=60,
    )
    assert tmp_path.name.encode() not in (tmp_path / "producao.blend").read_bytes()
    assert json.loads(job.with_suffix(".res").read_text()) == {"mapas": ["//mapa.png"], "acoes": ["idle"], "objetos": 2}


def test_premium_exige_coluna_e_orcamento(monkeypatch):
    j = pedido("maos_livres")
    j["item"]["limite_triangulos"] = 32000
    assert not selecionar(j, "premium")[0]
    j["item"]["esqueleto"] = "godot-humanoid-aa@1"
    assert selecionar(j, "premium")[0] == "premium"
    j["item"]["limite_triangulos"] = 16000
    assert not selecionar(j, "premium")[0]
    monkeypatch.setenv("FORGE3D_ANATOMIA", "premium")
    a = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "livres")
    assert a != revisao_pos()


def test_escopo_solido(monkeypatch):
    monkeypatch.delenv("FORGE3D_ANATOMIA", raising=False)
    a = revisao_pos()
    monkeypatch.setenv("FORGE3D_ANATOMIA", "solida")
    assert revisao_pos() != a and "+ombro2" in revisao_pos()
    assert not selecionar(pedido(), "solida")[0]
    assert not selecionar(pedido("corpo_solido", "luvas"), "solida")[0]
    job = pedido("corpo_solido")
    assert selecionar(job, "solida")[0] == "solida"
    job["item"]["parte"] = "capa"
    assert not selecionar(job, "solida")[0]


@pytest.mark.blender
def test_preencher_exterior(tmp_path):
    import json
    import subprocess
    from pathlib import Path

    from forge3d.post import binario

    job = tmp_path / "job.json"
    script = tmp_path / "volume.py"
    job.write_text(json.dumps({"lib": str(Path(__file__).resolve().parents[1] / "blender")}))
    script.write_text("""
from pathlib import Path
import json,sys,numpy as np
p = Path(sys.argv[-1])
sys.path.insert(0,json.loads(p.read_text())["lib"])
from corpo_solido import preencher, fechar, extrair, raster
m = np.zeros((33,34,35),bool)
m[6:26,7:27,8:28] = True
casca = m.copy()
casca[7:25,8:26,9:27] = False
assert np.array_equal(preencher(casca),m)
casca[6,12,12] = False
assert not preencher(casca)[10,10,10]
r = fechar(casca, 1)
v,f = extrair(r)
assert np.array_equal(r,m) and len(f)==6*400
assert len(v)-len(f)==2
assert np.all(np.isclose(np.ptp(v,axis=0),20))
assert np.all(np.linalg.norm(np.diff(v[f],axis=1),axis=2)==1)
t = v[f][:,[0,1,2]]
assert raster(t, m.shape).any()
p.with_suffix(".res").write_text(json.dumps({"ok":True}))
""")
    subprocess.run(
        [binario(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--", str(job)],
        check=True, timeout=60, capture_output=True,
    )
    assert json.loads(job.with_suffix(".res").read_text())["ok"]


def test_flexao_detalhada_so_nas_falanges():
    from blender.dedos_contato import flexao_maos_livres

    nomes = ["Index1.L", "Index2.L", "Index3.L", "Hand.L"]
    original = [{"nome": "cast", "chaves": [{"poses": [{"osso": k, "graus": 100} for k in nomes]}]}]

    def angulos(cs):
        return [r["graus"] for r in cs[0]["chaves"][0]["poses"]]

    assert angulos(flexao_maos_livres(original, detalhado=True)) == pytest.approx([64, 70, 48, 100])
    assert angulos(flexao_maos_livres(original)) == pytest.approx([85, 72, 48, 100])
    assert angulos(original) == [100]*4


def test_apoio_so_depois_do_reparo_solido(monkeypatch):
    from blender.anatomia_pos import usa_apoio

    monkeypatch.setitem(sys.modules, "numpy", object())
    monkeypatch.setenv("FORGE3D_ANATOMIA", "solida")
    assert "+ombro2+apoio1" in revisao_pos()
    corpo, outro = object(), object()
    with contexto(pedido("corpo_solido")):
        assert not usa_apoio(corpo)
        estado()["solido"] = corpo
        assert usa_apoio(corpo)
        assert not usa_apoio(outro)
    assert not usa_apoio(corpo)
    monkeypatch.setenv("FORGE3D_ANATOMIA", "apoio")
    with contexto(pedido()):
        assert usa_apoio(outro)


def test_g16_descontinuidade_escapular_em_aresta_curta():
    from blender.anatomia_pos import regularizar_bracos_aa

    pesos = {
        0:[("LowerArm.L",0.542),("UpperArm.L",0.416),("Shoulder.L",0.042)],
        1:[("UpperArm.L",0.350),("LowerArm.L",0.332),("Shoulder.L",0.318)],
        2:[("Hand.L",0.1),("LowerArm.L",0.9)],
        3:[("UpperArm.R",1.0)],
        4:[("Chest",1.0)],
    }
    orig = pesos.copy()
    adj = {i:[(j,.00854) for j in pesos if i!=j] for i in pesos}
    regularizar_bracos_aa(pesos,adj,1.88)
    assert abs(dict(pesos[1])["Shoulder.L"]-dict(pesos[0])["Shoulder.L"]) < .1
    assert all(orig[i]==pesos[i] for i in (3,4))
    assert dict(pesos[2])["Hand.L"] == 0.1
    assert all(len(ws) <= 4 for ws in pesos.values())
    assert all(abs(sum(w for _,w in ws)-1)<1e-6 for ws in pesos.values())
