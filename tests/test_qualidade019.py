"""Contrato do diagnóstico e da entrega privada."""

import pytest


def test_pesos_separam_controle_e_ausencia():
    from tools.auditar_rig import influencias

    joints = ["Root", "Hand.L", "Eye.L"]
    rows = influencias(joints, {1: 0, 2: 0}, [[(1, 0.01)], [(1, 1.0)]])
    assert rows["Hand.L"]["positivos"] == 2
    assert rows["Hand.L"]["relevantes"] == 1
    assert rows["Root"]["subarvore"] == 1
    assert rows["Eye.L"]["subarvore"] == 0


@pytest.mark.parametrize("lado", ["L", "R"])
def test_ponte_parcial_nao_congela_dedo_livre(lado):
    from blender.dedos_contato import familias_unidas

    nomes = [f"{n}.{lado}" for n in ["Ring2", "Little2", "Index3", "Index2"]]
    assert familias_unidas(nomes, [(0, 1), (2, 3)]) == {"Ring", "Little"}
    assert familias_unidas(nomes, [(0, 1), (1, 2)]) == {"Ring", "Little", "Index"}
    assert not familias_unidas(nomes, [(2, 3)])


@pytest.mark.parametrize("a,b", [("LeftUpperLeg", "LeftLowerLeg"), ("UpperLeg.R", "LowerLeg.R")])
def test_pico_na_coxa_sem_misturar_lados(a,b):
    from blender.dedos_contato import regularizar_joelhos

    ws = {0:[(a,1.)], 1:[(a,.55),(b,.45)], 2:[("Head",1.)]}
    regularizar_joelhos(ws, [[(1,.01)], [(0,.01),(2,.01)], [(1,.01)]], 1.8)
    assert ws[2] == [("Head",1.)]
    assert .0 < dict(ws[0])[b] < dict(ws[1])[b] < .45
    for row in ws.values():
        assert sum(w for _, w in row) == pytest.approx(1.)
        assert len(row) <= 3


def test_emissivo_sem_numpy(monkeypatch):
    from blender import kitbash_weld_helper as mod

    monkeypatch.setattr(mod, "np", None)
    assert mod.aplicar_emissivo_gema_opcional([]) is None


def test_chunked_propaga_sem_gpu(monkeypatch, tmp_path):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    import os
    import sys

    perfil = os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL")
    caminhos = sys.path.copy()
    from tools import trellis2_chunked_1024 as mod

    assert os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL") == perfil
    assert sys.path == caminhos

    def simular(cmd, **kwargs):
        stage = cmd[cmd.index("--stage")+1]
        assert cmd[cmd.index("--quant")+1] == "BF16"
        assert cmd[cmd.index("--texture-size")+1] == "1024"
        pasta = Path(cmd[cmd.index("--run-dir")+1])
        (pasta / f"{stage}_result.json").write_text(json.dumps({"ok":True, "texture_size":1024}))
        (pasta / "modelo.glb").write_bytes(b"mock")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(mod.subprocess, "run", simular)
    outro = tmp_path / "modelo_4096.glb"
    outro.write_bytes(b"preexistente")
    res = mod.executar_chunked_1024(tmp_path/"f.png", tmp_path/"f.glb", models_dir=tmp_path,
                                    repo_dir=tmp_path, quant="BF16", texture_size=1024, run_dir=tmp_path)
    assert outro.read_bytes() == b"preexistente"
    assert res["texture_size"] == 1024


def test_regioes_por_osso():
    from tools.auditar_superficie import regiao

    assert {regiao(n) for n in ("Thumb1.R","Hand.L","LeftHand")} == {"maos"}
    assert regiao("UpperArm.R") == "membros"
    assert regiao("Chest") == "torso"
    assert regiao("Head") == "cabeca"


def test_uv_mao_sem_confundir_antebraco():
    from blender.uv_anatomia import categoria

    for nome in ("LeftHand", "Hand.R", "Thumb1.L", "Ring3.R"):
        assert categoria(nome) == "hands"
    assert categoria("LeftLowerArm") == "limbs"
    assert categoria("Shoulder.L") == "torso"


def test_telemetria_nao_altera_argumentos_de_bake(monkeypatch):
    import sys
    from types import SimpleNamespace

    from blender import bake_pbr_config as cfg

    if sys.platform != "linux":
        pytest.skip("ru_maxrss em KiB requer Linux")
    vistos = []
    monkeypatch.setattr(cfg, "_assar_com_fallback", lambda cena, **kw: vistos.append(kw))
    monkeypatch.setattr(cfg, "_tempos_por_mapa", [])
    monkeypatch.setenv("FORGE3D_BAKE_TELEMETRIA", "1")
    cfg._executar_bake_seguro(SimpleNamespace(cycles=SimpleNamespace(device="CPU")), mapa="cor", type="EMIT")
    assert vistos == [{"type":"EMIT"}]
    assert cfg._tempos_por_mapa[0]["mapa"] == "cor"
    assert cfg._tempos_por_mapa[0]["pico_acumulado_kib"] > 0


def test_padding_entre_ilhas_independentes():
    from tools.auditar_superficie import distancia_ilhas

    faces = [((0.,0.),(.5,0.),(.5,.8)), ((.55,.1),(.55,.2),(.6,.1))]
    assert distancia_ilhas(faces,100) == pytest.approx(5.)
    assert distancia_ilhas(faces[:1],100) is None


def test_transformacao_uv_em_tecido():
    from tools.auditar_superficie import amostra_uv

    assert amostra_uv(.3, .7, {}) == (.3, .7)
    assert amostra_uv(.4, .6, {"offset": [0, -2.8], "scale": [3.8, 3.8]}) == pytest.approx((.52, .48))
