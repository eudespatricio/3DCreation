import hashlib
import zipfile

import pytest


def test_licenca_indeterminada():
    from tools.pacote_privado import licenca

    for item in ({}, {"modelo":"?", "uso_comercial":False}, {"uso_comercial":True}):
        with pytest.raises(ValueError):
            licenca(item)


@pytest.mark.parametrize("erro", ["alterado", "faltando", "externo", "extra"])
def test_extracao_recusa(erro, tmp_path):
    from tools.pacote_privado import extrair

    path = tmp_path/"test.zip"
    nome = "../a" if erro == "externo" else "a"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("SHA256SUMS", hashlib.sha256(b"x").hexdigest()+"  "+nome+"\n")
        if erro != "faltando":
            z.writestr(nome, b"X" if erro == "alterado" else b"x")
        if erro == "extra":
            z.writestr("outro", b"x")
    with pytest.raises(ValueError):
        extrair(path, tmp_path/"abrir", hashlib.sha256(path.read_bytes()).hexdigest())
    assert not (tmp_path/"abrir").exists()


def test_arquivo_externo():
    from tools.pacote_privado import conferir_json

    for info in ({"images":[{"uri":"file:///tmp/a"}]}, {"extras":{"prompt":"algo"}}, {"name":"D:\\dados"}):
        with pytest.raises(ValueError):
            conferir_json(info)


def test_compatibilidade_vinculada_ao_binario():
    from tools.pacote_privado import compatibilidade

    ficha = {"Metros": {"sha256":"a"*64}}
    prova = {"Metros": {"sha256":"a"*64, "blender":"5.2.5 LTS", "godot":"4.7.2"}}
    assert "4.7.2" in compatibilidade(ficha, prova)
    prova["Metros"]["sha256"] = "b"*64
    with pytest.raises(ValueError):
        compatibilidade(ficha, prova)
    prova["Metros"].update(sha256="a"*64, blender="/tmp")
    with pytest.raises(ValueError):
        compatibilidade(ficha, prova)


def test_recusa_notice_indefinido():
    from tools.pacote_privado import licenca

    for notice in (" ", "?", "pendente", "unknown"):
        with pytest.raises(ValueError):
            licenca(dict(uso_comercial=True, modelo="asset de autoria propria", notice=notice))
