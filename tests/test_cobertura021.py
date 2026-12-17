"""O grupo repetido em Godot 4.3 é obrigatório e não aumenta o denominador."""
import json

from tools.cobertura_ci import GRUPOS, comparar


def test_matriz_obrigatoria(tmp_path):
    def gravar(grupo, dados):
        (tmp_path / f"{grupo}.json").write_text(json.dumps(dados))

    gravar("coleta", list(GRUPOS))
    for grupo in GRUPOS:
        gravar(grupo, {grupo: ["passed"] * 3})
    gravar("blender43", {"blender": ["passed"] * 3})
    assert comparar(tmp_path) == 0
    for grupo in (*GRUPOS, "blender43", "coleta"):
        f = tmp_path / f"{grupo}.json"
        dados = f.read_bytes()
        f.unlink()
        assert comparar(tmp_path) != 0
        f.write_bytes(dados)
    gravar("blender43", {"blender": ["passed", "skipped", "passed"]})
    assert comparar(tmp_path) != 0
    gravar("blender43", {"substituto": ["passed"] * 3})
    assert comparar(tmp_path) != 0
    gravar("blender43", {})
    gravar("blender", {})
    gravar("portoes", {k: ["passed"] * 3 for k in ("portoes", "blender")})
    assert comparar(tmp_path) != 0
