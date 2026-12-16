"""Regressões reproduzidas durante o fechamento privado."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from forge3d import post
from forge3d.canonical import chave_cache


def test_script_de_pos_explicito_na_chave(tmp_path, monkeypatch):
    script = tmp_path/"post.py"
    monkeypatch.setenv("FORGE3D_BLENDER_SCRIPT", str(script))
    script.write_text("a")
    a = chave_cache({}, "0.9.19", {"import": "x"}, {})
    script.write_text("b")
    b = chave_cache({}, "0.9.19", {"import": "x"}, {})
    monkeypatch.delenv("FORGE3D_BLENDER_SCRIPT")
    c = chave_cache({}, "0.9.19", {"import": "x"}, {})
    assert len({a, b, c}) == 3


def test_texto_metrico_sem_alternativa_ausente():
    from tools.pacote_privado import instrucoes

    assert "R15" not in instrucoes(False)
    assert "R15" in instrucoes(True)
    assert "0.28" in instrucoes(True)


def test_hash_externo_na_extracao(tmp_path):
    from tools.pacote_privado import extrair

    f = tmp_path/"teste.zip"
    f.write_bytes(b"controle")
    h = hashlib.sha256(f.read_bytes()).hexdigest()
    f.write_bytes(b"adulterado")
    with pytest.raises(ValueError, match="ZIP divergente"):
        extrair(f, tmp_path/"saida", h)


@pytest.mark.blender
def test_amostra_uv_e_falanges(tmp_path):
    s = tmp_path/"teste.py"
    j = tmp_path/"job.json"
    s.write_text("""
import sys,json,numpy as np
from pathlib import Path
cfg=json.loads(Path(sys.argv[-1]).read_text())
sys.path.insert(0,cfg['blender'])
from amostragem_uv import bilinear, _faixa
from bake_pbr_semantico import _VG_HANDS
rng=np.random.default_rng(341)
for c in [1,4]:
    for dtype in [np.float32,np.float64]:
        a=rng.random((64,64,c),dtype=dtype)
        u,v=rng.uniform(-.1,1.1,(2,518,523)).astype(dtype)
        assert np.array_equal(bilinear(a,u,v),_faixa(np,a,u,v))
Path(cfg['out']).write_text(json.dumps(sorted(_VG_HANDS)))
""")
    out = tmp_path/"dados.json"
    j.write_text(json.dumps(dict(blender=str(Path("blender").resolve()), out=str(out))))
    subprocess.run([post.binario(), "-b", "--factory-startup", "-t", "2", "--python-exit-code", "1",
                    "-P", str(s), "--", str(j)], check=True)
    grupos = json.loads(out.read_text())
    assert "RightHand" in grupos and "LowerArm.L" not in grupos
    assert all(f"{n}{i}.{s}" in grupos for n in ["Thumb", "Index", "Middle", "Ring", "Little"]
               for s in "LR" for i in "123")
