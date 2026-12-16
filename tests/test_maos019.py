"""Controles sintéticos do fallback, do anel de solda e da suavização localizada."""

import pytest

from blender.dedos_contato import anel_unico, familias_unidas, suavizar_cintura_escapular


@pytest.mark.parametrize(
    ("forma", "pontes", "unidas"),
    [
        ("aberta", [], set()),
        ("parcial", [(1, 2)], {"Index", "Middle"}),
        ("luva", [(1, 2), (2, 3), (3, 4)], {"Index", "Middle", "Ring", "Little"}),
        ("punho", [(0, 1), (1, 2), (2, 3), (3, 4)], {"Thumb", "Index", "Middle", "Ring", "Little"}),
        ("pata", [], set()),
    ],
)
def test_topologia_distal(forma, pontes, unidas):
    # Grafos de falanges dominantes após a filtragem topológica do autorig.
    nomes = ["Thumb", "Index", "Middle", "Ring", "Little"] if forma != "pata" else []
    for lado in "LR":
        nos = [f"{n}{j}.{lado}" for n in nomes for j in range(1, 4)]
        linhas = [(3 * i + j, 3 * i + j + 1) for i in range(len(nomes)) for j in range(2)]
        linhas += [(3 * i + 2, 3 * j + 2) for i, j in pontes]
        assert familias_unidas(nos, linhas) == unidas


def test_contorno_pulso_unico():
    anel = [(i, (i + 1) % 9) for i in range(9)]
    assert anel_unico(anel)
    assert not anel_unico(anel[:-1])
    assert not anel_unico(anel + [(0, 2)])
    assert not anel_unico(anel + [(0, 1)])
    assert not anel_unico(anel + [(a + 9, b + 9) for a, b in anel])


def test_degrau_local_nao_transfere_para_outra_cadeia():
    pesos = {
        0: [("UpperArm.R", 0.61), ("Shoulder.R", 0.25), ("Chest", 0.14)],
        1: [("UpperArm.R", 0.79), ("Shoulder.R", 0.17), ("Chest", 0.04)],
        2: [("UpperArm.L", 1.0)],
        3: [("Hand.R", 1.0)],
        4: [("Head", 1.0)],
    }
    adj = {i: [(j, 0.012) for j in pesos if j != i] for i in pesos}
    original = pesos.copy()
    suavizar_cintura_escapular(pesos, adj, 1.88)
    assert 0.61 < pesos[0][0][1] < pesos[1][0][1] < 0.79
    assert all(pesos[i] == original[i] for i in (2, 3, 4))
    assert all(sum(x for _, x in w) == pytest.approx(1.0) and len(w) <= 3 for w in pesos.values())


def test_flexao_nao_congela_nem_muda_fonte():
    from blender.dedos_contato import flexao_maos_livres

    def clip(nome):
        return {
            "nome": nome,
            "chaves": [
                {
                    "poses": [
                        {"osso": "Index1.L", "graus": 14.0},
                        {"osso": "Index1.R", "graus": 52.0},
                        {"osso": "Index3.L", "graus": 32.0},
                        {"osso": "Hand.R", "graus": 20.0},
                    ]
                }
            ],
        }

    fonte = [clip("idle"), clip("cast")]
    a, b = flexao_maos_livres(fonte)
    assert fonte == [clip("idle"), clip("cast")]
    x, y, z, w = (p["graus"] for p in a["chaves"][0]["poses"])
    assert 0 < x == y < 14
    assert 0 < z < 32 and w == 20
    assert 14 < b["chaves"][0]["poses"][1]["graus"] < 52


def test_sola_em_vez_do_osso_preserva_fase_aerea():
    from blender.apoio_malha import compensacoes

    pisos = [-0.011, 0.01, 0.061, 0.02, -0.011]
    for nome in ("walk", "idle", "cast", "block", "death", "attack", "slash_combo"):
        assert compensacoes(nome, pisos, 1.88) == [-x for x in pisos]
    mudanca = compensacoes("run", pisos, 1.88)
    final = [a + b for a, b in zip(mudanca, pisos, strict=True)]
    assert final[0] == final[-1] == 0 and min(final) >= 0 and max(final) > 0.02
    for invalido in ([], [float("nan")], [1.5]):
        with pytest.raises(ValueError):
            compensacoes("idle", invalido, 1.88)
    with pytest.raises(ValueError):
        compensacoes("jump", pisos, 1.88)


@pytest.mark.blender
def test_pinca_uv_corrigida_sem_tocar_vizinhos(tmp_path):
    from forge3d import post
    import json
    import subprocess
    from pathlib import Path

    s = tmp_path / "isolar.py"
    s.write_text("""
import bpy,sys,json
from pathlib import Path
j=json.load(open(sys.argv[-1]))
sys.path.insert(0,j['dir'])
from postprocess_uv_regioes import _corrigir_pincas_triangulares
from postprocess_uv_boost import _area_tri_2d
mesh=bpy.data.meshes.new("UV")
p=[(x+u,v,0) for x in range(4) for u,v in [(0.,0.),(1.,0.),(0.,1.)]]
mesh.from_pydata(p,[],[[3*i,3*i+1,3*i+2] for i in range(4)])
mesh.update()
lay=mesh.uv_layers.new(name="UV")
for i in range(4):
    for j0,v in enumerate([(0,0),(.2,0),(0,.2 if i<3 else .000002)]):
        lay.data[3*i+j0].uv=v
def areas():
    return [_area_tri_2d(*(lay.data[i].uv for i in f.loop_indices)) for f in mesh.polygons]
antes=areas()
n=_corrigir_pincas_triangulares(mesh,lay.name)
Path(j['out']).write_text(json.dumps([n,antes,areas()]))
""")
    out = tmp_path / "dados.json"
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"dir": str(Path("blender").resolve()), "out": str(out)}))
    subprocess.run(
        [post.binario(), "-b", "--factory-startup", "-t", "2", "--python-exit-code", "1", "-P", str(s), "--", str(job)],
        check=True,
    )
    n, antes, depois = json.loads(out.read_text())
    assert n == 1 and antes[:3] == depois[:3]
    assert depois[-1] == pytest.approx(antes[0])
