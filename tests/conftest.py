"""Fixtures: sandbox hermetico por teste.

Cada teste roda com ``HOME`` falso, entao o estado do Forge3D, a allowlist e o destino do exemplo
ficam dentro do ``tmp_path``. Nada toca a maquina do operador e nada enxerga outro projeto.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _ambiente(home: Path) -> dict:
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["XDG_STATE_HOME"] = str(home / ".local" / "state")
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["FORGE3D_ROOT"] = str(RAIZ)
    env.pop("FORGE3D_HOME", None)
    env.pop("FORGE3D_CONFIG", None)
    env.pop("FORGE3D_JSON_OUT", None)
    env["PYTHONPATH"] = str(RAIZ / "src")
    return env


@pytest.fixture()
def sandbox(tmp_path: Path) -> dict:
    home = tmp_path / "home"
    home.mkdir()
    return {
        "home": home,
        "env": _ambiente(home),
        "state": home / ".local" / "state" / "forge3d",
        "tmp": tmp_path,
    }


def rodar(args: list[str], sandbox: dict, esperar_json: bool = False):
    """Executa a CLI num processo novo. Devolve ``(exit_code, stdout)``."""
    cmd = [sys.executable, "-m", "forge3d.cli.main", *args]
    proc = subprocess.run(
        cmd, cwd=str(RAIZ), env=sandbox["env"], capture_output=True, text=True, timeout=900
    )
    saida = proc.stdout
    if esperar_json:
        try:
            saida = json.loads(proc.stdout)
        except ValueError:
            diag = (
                f"stdout nao e JSON (exit {proc.returncode}):\n"
                f"STDOUT={proc.stdout}\nSTDERR={proc.stderr}"
            )
            print(diag, file=sys.stderr, flush=True)
            raise AssertionError(diag) from None
    return proc.returncode, saida


@pytest.fixture()
def rodar_cli(sandbox):
    def _rodar(args: list[str], esperar_json: bool = False):
        return rodar(args, sandbox, esperar_json)

    return _rodar


@pytest.fixture(scope="session", autouse=True)
def _limpar_heranca():
    """Limpar antes das fixtures de módulo que criam seus próprios sandboxes."""
    with pytest.MonkeyPatch.context() as mp:
        for chave in ("FORGE3D_CONFIG", "FORGE3D_HOME", "FORGE3D_JSON_OUT"):
            mp.delenv(chave, raising=False)
        yield


@pytest.fixture(autouse=True)
def _estado_isolado(tmp_path, monkeypatch, request):
    """Protege inclusive testes sem a fixture sandbox e subprocessos que herdam o ambiente."""
    xdg = tmp_path / "xdg_config"
    # Os assets MPFB2 são dados locais de entrada para os testes de Blender.
    ext = Path("blender/5.2/extensions")
    origem = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / ext
    if request.node.get_closest_marker("mpfb"):
        _expor_mpfb(origem, xdg / ext)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg_state"))


def _expor_mpfb(origem: Path, extensoes: Path) -> None:
    for mpfb in (origem / "user_default/mpfb", origem / ".user/user_default/mpfb"):
        if not mpfb.is_dir():
            continue
        alvo = extensoes / mpfb.relative_to(origem)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.symlink_to(mpfb, target_is_directory=True)
    # A preferência de ativação do addon só é lida pelo Blender no startup.
    pref = origem.parent / "config/userpref.blend"
    if extensoes.is_dir() and pref.is_file():
        destino = extensoes.parent / "config/userpref.blend"
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pref, destino)


_execucoes: dict[str, list[str]] = {}


def pytest_runtest_logreport(report):
    _execucoes.setdefault(report.nodeid, []).append(report.outcome)


def pytest_sessionfinish(session):
    import json
    if os.environ.get("FORGE3D_EXIGIR_EXECUCAO") == "1":
        incompletos = [item.nodeid for item in session.items if _execucoes.get(item.nodeid) != ["passed"] * 3]
        if incompletos:
            print("Execução incompleta", incompletos, file=sys.stderr)
            if not session.exitstatus:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
    rel = os.environ.get("FORGE3D_TEST_REPORT")
    if rel:
        dados = sorted(x.nodeid for x in session.items) if session.config.option.collectonly else _execucoes
        Path(rel).write_text(json.dumps(dados, sort_keys=True))
