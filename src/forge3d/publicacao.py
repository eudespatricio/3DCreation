"""Troca recuperável de um lote em caminhos fixos.

Um único lock cobre a leitura da cena, a preparação e a ativação. O commit SQLite
decide qual versão recuperar. Um leitor externo sem o lock pode ver versões mistas.
"""

import json
import os
import shutil
import tempfile
from contextlib import closing, contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from . import index, locks, paths
from .canonical import sha256_arquivo
from .errors import erro_manifesto

_em_uso: ContextVar[Path | None] = ContextVar("destino", default=None)
_lote: ContextVar[list | None] = ContextVar("lote", default=None)


def _sincronizar(pasta: Path) -> None:
    fd = os.open(pasta, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _recuperar(destino: Path) -> None:
    from .publish import _caminho_seguro

    if not paths.arquivo_indice().is_file():
        return
    with closing(index._conexao()) as con:
        linha = con.execute(
            "SELECT plano, confirmado FROM publicacao WHERE destino=?", (str(destino),)
        ).fetchone()
        if not linha:
            return
        plano = json.loads(linha[0])
        area = _caminho_seguro(destino, plano["area"])
        if area != destino / plano["area"] or not area.name.startswith(".forge-") or not area.is_dir():
            raise erro_manifesto("area de recuperacao invalida")
        if linha[1]:
            index.registrar_ledger(plano["evento"])
        else:
            for i, (nome, existia) in enumerate(plano["anteriores"]):
                alvo = _caminho_seguro(destino, nome)
                if existia:
                    backup = area / f"backup-{i}"
                    if alvo.exists() and alvo.samefile(backup):
                        continue
                    # Manter o backup inclusive se o recuperador também for interrompido.
                    tmp = area / "repor"
                    tmp.unlink(missing_ok=True)
                    os.link(backup, tmp)
                    os.replace(tmp, alvo)
                else:
                    alvo.unlink(missing_ok=True)
                _sincronizar(alvo.parent)
        with con:
            con.execute("DELETE FROM publicacao WHERE destino=?", (str(destino),))
        shutil.rmtree(area)


@contextmanager
def coordenar(destino: Path, run_id: str):
    raiz = destino.resolve()
    if _em_uso.get() == raiz:
        yield
        return
    with locks.lock_destino(raiz, run_id):
        token = _em_uso.set(raiz)
        try:
            _recuperar(raiz)
            yield
        finally:
            _em_uso.reset(token)


def leitor(func):
    """Inclui toda a cópia de sync na mesma seção crítica de verify."""
    @wraps(func)
    def protegido(*args, **kwargs):
        origem = args[0] if args else kwargs.get("origem_raw", kwargs.get("destino"))
        with coordenar(Path(origem).expanduser(), func.__name__):
            return func(*args, **kwargs)
    return protegido


def _preparar(area: Path, destino: Path, entradas: list) -> dict[Path, Path]:
    from .publish import _caminho_seguro

    arquivos: dict[Path, Path] = {}
    manifestos: dict[Path, Path] = {}
    for origem, man in entradas:
        from .licencas import comprovantes, finalidade
        from .errors import erro_licenca
        if man["licenca"]["uso_comercial"] is not True:
            raise erro_licenca("licença recusada")
        if not man["qc"]["aprovado"]:
            raise erro_manifesto("publicacao sem QC ou licenca")
        for arq in man["files"]:
            nome = arq["caminho"]
            alvo = _caminho_seguro(destino, nome)
            fonte = _caminho_seguro(origem, nome)
            if not fonte.is_file():
                raise erro_manifesto(f"arquivo ausente no staging: {nome}", arquivo=nome)
            if alvo in arquivos or alvo.name.endswith(".manifest.json"):
                raise erro_manifesto(f"conflito de arquivo: {nome}")
            tmp = area / f"dado-{len(arquivos)}"
            with fonte.open("rb") as entrada, tmp.open("xb") as saida:
                shutil.copyfileobj(entrada, saida)
                saida.flush()
                os.fsync(saida.fileno())
            if (tmp.stat().st_size != arq["bytes"] or
                    sha256_arquivo(tmp).removeprefix("sha256:") != arq["sha256"].removeprefix("sha256:")):
                raise erro_manifesto(f"hash ou tamanho divergente no staging: {nome}")
            arquivos[alvo] = tmp
        alvo = _caminho_seguro(destino, f"{man['asset_id']}.manifest.json")
        tmp = area / f"manifesto-{len(manifestos)}"
        with tmp.open("x", encoding="utf-8") as saida:
            json.dump(man, saida, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False)
            saida.write("\n")
            saida.flush()
            os.fsync(saida.fileno())
        if alvo in manifestos:
            raise erro_manifesto(f"manifesto duplicado: {alvo.name}")
        manifestos[alvo] = tmp
        if finalidade() != "avaliacao":
            for nome, conteudo in comprovantes(man, finalidade()).items():
                dst = _caminho_seguro(destino, nome)
                recibo = area / f"extra-{len(arquivos)}"
                with recibo.open("xb") as out:
                    out.write(conteudo)
                    out.flush()
                    os.fsync(out.fileno())
                arquivos[dst] = recibo
    return arquivos | manifestos


def _retiradas(destino, novos, limpar):
    from .publish import _caminho_seguro

    obsoletos, mantidos, ids = set(), set(), []
    for p in destino.glob("*.manifest.json"):
        if p.name.startswith("."):
            continue
        man = json.loads(p.read_text())
        antigos = {_caminho_seguro(destino, f["caminho"]) for f in man["files"]}
        if p in novos or limpar:
            obsoletos.update(antigos)
            for ext in (".receipt.json", ".NOTICE"):
                extra = _caminho_seguro(destino, man["asset_id"] + ext)
                if extra.is_file() and any(" | Forge3D/1 "+u+" " in man.get("licenca",{}).get("notice","")
                                           for u in ("game-ready","premium","jogo")):
                    obsoletos.add(extra)
            if p not in novos:
                obsoletos.add(p)
                ids.append(man["asset_id"])
        else:
            mantidos.update(antigos)
    if mantidos.intersection(novos):
        raise erro_manifesto("arquivo compartilhado com manifesto mantido")
    if limpar:
        extensoes = {".glb", ".gltf", ".bin", ".png", ".jpg", ".jpeg", ".webp"}
        obsoletos.update(
            p for p in destino.iterdir() if p.is_file() and not p.is_symlink()
            and not p.name.startswith(".") and p.suffix.lower() in extensoes
        )
    return sorted(p for p in obsoletos.difference(novos, mantidos) if p.is_file()), ids


def _ativar(destino: Path, entradas: list, run_id: str, limpar: bool) -> list[str]:
    destino.mkdir(parents=True, exist_ok=True)
    area = Path(tempfile.mkdtemp(prefix=".forge-", dir=destino))
    try:
        novos = _preparar(area, destino, entradas)
        retirar, ids = _retiradas(destino, novos, limpar)
        anteriores = []
        for i, alvo in enumerate([*novos, *retirar]):
            alvo.parent.mkdir(parents=True, exist_ok=True)
            anteriores.append((str(alvo.relative_to(destino)), alvo.exists()))
            if alvo.exists():
                os.link(alvo, area / f"backup-{i}")
        _sincronizar(area)
        _sincronizar(destino)
        evento = {"evento": "publish", "run_id": run_id, "transacao": area.name,
                  "destino": str(destino), "assets": [m["asset_id"] for _, m in entradas],
                  "removidos": ids}
        plano = json.dumps(dict(area=area.name, anteriores=anteriores, evento=evento))
    except BaseException:
        shutil.rmtree(area)
        raise

    with closing(index._conexao()) as con:
        with con:
            con.execute("INSERT INTO publicacao(destino, plano) VALUES (?, ?)", (str(destino), plano))
        try:
            with con:
                for _, man in entradas:
                    index.gravar_asset(con, man, destino)
                for iid in ids:
                    con.execute("DELETE FROM assets WHERE destino=? AND asset_id=?", (str(destino), iid))
                from .licencas import finalidade, comprovantes, ambiente
                if finalidade() != "avaliacao":
                    ambiente()
                    for _, man in entradas:
                        comprovantes(man, finalidade())
                for alvo, tmp in novos.items():
                    os.replace(tmp, alvo)
                for alvo in retirar:
                    alvo.unlink()
                for pasta in {p.parent for p in [*novos, *retirar]}:
                    _sincronizar(pasta)
                con.execute("UPDATE publicacao SET confirmado=1 WHERE destino=?", (str(destino),))
        finally:
            _recuperar(destino)
    return [str(p.relative_to(destino)) for p in retirar]


@contextmanager
def lote(destino: Path, run_id: str, limpar: bool):
    entradas: list = []
    retirados: list = []
    with coordenar(destino, run_id):
        token = _lote.set(entradas)
        try:
            yield retirados
            if entradas:
                retirados.extend(_ativar(destino.resolve(), entradas, run_id, limpar))
        finally:
            _lote.reset(token)


def publicar(origem: Path, destino: Path, manifesto: dict, run_id: str) -> list[dict]:
    entradas = _lote.get()
    if entradas is None:
        with coordenar(destino, run_id):
            _ativar(destino.resolve(), [(origem, manifesto)], run_id, False)
    else:
        if _em_uso.get() != destino.resolve():
            raise erro_manifesto("destino diferente dentro da transacao")
        entradas.append((origem, manifesto))
    return [
        {"id": manifesto["asset_id"], "caminho": a["caminho"], "sha256": a["sha256"]}
        for a in manifesto["files"]
    ]
