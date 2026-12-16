"""Teto global de código próprio, inclusive arquivos novos ainda sem commit."""
from pathlib import Path
import subprocess

CODIGO = set("""
.py .pyi .gd .gdshader .lua .luau .sh .bash .ps1 .cmd .bat .js .mjs .cjs .jsx .ts .tsx
.html .css .scss .vue .rs .c .h .cpp .hpp .cs .cu .go .java .rb .php .swift .kt .sql
""".split())


def arquivos(raiz: Path):
    if (raiz / ".git").exists():
        saida = subprocess.check_output(
            ["git", "ls-files", "-co", "-z", "--exclude-standard"], cwd=raiz
        )
        yield from (raiz / s for s in saida.decode().split("\0") if s)
    else:
        yield from raiz.rglob("*")


def excessos(raiz: Path) -> dict[str, int]:
    resultado = {}
    for p in arquivos(raiz):
        if p.is_symlink() or not p.is_file():
            continue
        caminho = p.relative_to(raiz).as_posix()
        if p.suffix.lower() not in CODIGO and p.name not in {"Makefile", "Dockerfile"}:
            if not caminho.startswith(".github/workflows/"):
                with p.open("rb") as f:
                    if f.read(2) != b"#!":
                        continue
        n = len(p.read_text(encoding="utf-8").splitlines())
        if n > 500:
            resultado[caminho] = n
    return dict(sorted(resultado.items()))


if __name__ == "__main__":
    erros = excessos(Path(__file__).resolve().parents[1])
    for nome, linhas in erros.items():
        print(f"{nome}\t{linhas}")
    print(f"Arquivos acima de 500 linhas: {len(erros)}")
    raise SystemExit(bool(erros))
