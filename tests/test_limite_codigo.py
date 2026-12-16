from tools.check_linhas import excessos


def test_codigo_recursivo_inclui_novos_e_ultima_linha(tmp_path):
    sub = tmp_path / "novo" / "interno"
    sub.mkdir(parents=True)
    for ext in ("py", "gd", "js", "lua", "sh", "html", "css"):
        (sub / f"ok.{ext}").write_text("#\n\n" * 250)
        (sub / f"longo.{ext}").write_text("#\n\n" * 250 + "#")
    (sub / "dados.json").write_text("\n" * 600)
    assert excessos(tmp_path) == {
        f"novo/interno/longo.{ext}": 501 for ext in ("py", "gd", "js", "lua", "sh", "html", "css")
    }
