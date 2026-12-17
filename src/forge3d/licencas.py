"""Decisão pelo grafo de evidências, separada da declaração do provider (G8)."""
from __future__ import annotations

import importlib.metadata as md
from functools import lru_cache
import json
import os
from pathlib import Path
import sys

from . import paths
from .errors import erro_licenca
from .inventario import resumo, sha, identificador

USOS = ("avaliacao", "jogo", "game-ready", "premium")
AVISO = "Forge3D Studio — Eudes Patricio"
POL = Path(__file__).with_name("politica.json")


def politica() -> dict:
    return json.loads(POL.read_text(encoding="utf-8"))


def finalidade() -> str:
    uso = os.getenv("FORGE3D_FINALIDADE", "avaliacao")
    if uso not in USOS:
        raise erro_licenca("finalidade desconhecida")
    return uso


def avaliar(p: dict, raiz: str, uso: str) -> list[str]:
    erros: list[str] = []
    vistos: set[str] = set()

    def visitar(nome: str, caminho: tuple[str, ...]) -> None:
        if nome in caminho:
            erros.append("ciclo: " + nome)
            return
        if nome in vistos:
            return
        vistos.add(nome)
        c = p["componentes"].get(nome, {})
        motivo = None
        if identificador(nome) in p["restritos"] and uso != "avaliacao":
            motivo = "restrito"
        elif not all(c.get(k) for k in ("origem","spdx","texto","sha256","licenca_sha256","versao","tipo")):
            motivo = "evidência incompleta"
        elif (resumo(c["texto"]) != c["licenca_sha256"] or resumo(c["origem"]) != c["sha256"]
              or c["spdx"] not in p["identificadores"]):
            motivo = "evidência divergente"
        elif c["tipo"] == "conversao" and not c.get("peso_fonte_sha256"):
            motivo = "conversão sem peso de origem"
        elif uso not in USOS or uso not in c["usos"] or c.get("pendencias") != [] or "depende" not in c:
            motivo = "finalidade ou obrigação pendente"
        if motivo:
            erros.append(" > ".join((*caminho, nome)) + ": " + motivo)
        for dep in c.get("depende", []):
            visitar(dep, (*caminho, nome))

    visitar(raiz, ())
    return erros


def ambiente() -> dict:
    """Confere payload e licenças instalados no núcleo. Falha se o RECORD não os cobre."""
    p = politica()
    site = Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    validar_ferramentas(p)
    return validar_nucleo(site, p)


def validar_nucleo(site: Path, p: dict) -> dict:
    from .inventario import pacotes
    dados = pacotes(site, True, set(p["nucleo"]))
    if sorted(x["id"] for x in dados) != sorted(p["nucleo"]):
        raise erro_licenca("núcleo incompleto ou duplicado")
    for x in dados:
        if x["verificacao"] != "payload" or not x["licencas"] or x["sha256"] != p["nucleo"][x["id"]]["sha256"]:
            raise erro_licenca("payload ou licença divergente", componente=x["id"])
    return {x["id"]: x["sha256"] for x in dados}


def receita(doc: dict) -> str:
    base = {k:v for k,v in doc.items() if k not in ("_arquivo", "destino_exportacao")}
    base["lote"] = [{k:v for k,v in i.items() if k != "_paleta" or v is not None} for i in doc.get("lote", [])]
    return resumo(base)


def validar_lote(doc: dict) -> None:
    uso = finalidade()
    if uso == "avaliacao":
        return
    p = politica()
    erros = avaliar(p, "primitiva", uso)
    if receita(doc) != p["receita"] or any(i["rota"] != "blocky" for i in doc["lote"]):
        erros.append("receita não revisada ou origem externa sem histórico")
    if any(os.getenv(k) for k in ("FORGE3D_ROOT","FORGE3D_BLENDER_SCRIPT","FORGE3D_ANATOMIA","FORGE3D_CENA_EDITAVEL")):
        erros.append("transformação alternativa não revisada")
    if erros:
        raise erro_licenca("produção bloqueada", itens=[{"id":i["id"],"motivos":erros} for i in doc["lote"]])
    ambiente()


def validar_ferramentas(p: dict) -> None:
    from .post import binario
    import shlex
    exe = Path(binario()).resolve()
    if exe.is_file() and exe.stat().st_size < 4096:
        # Launcher local só é aceito com a estrutura conhecida, sem outros comandos.
        linhas = exe.read_text().splitlines()
        if len(linhas) != 3 or not linhas[2].startswith("exec "):
            raise erro_licenca("launcher desconhecido")
        real = Path(shlex.split(linhas[2])[1])
        if linhas != ["#!/usr/bin/env bash", 'export LD_LIBRARY_PATH="' + str(real.parent) + '/lib:${LD_LIBRARY_PATH:-}"', 'exec ' + str(real) + ' "$@"']:
            raise erro_licenca("launcher fora da política")
        exe = real
    for nome, esperado in p["blender"].items():
        f = exe if nome == "binario" else exe.parent/nome
        if not f.is_file() or sha(f) != esperado:
            raise erro_licenca("binário ou licença do Blender divergente")
    for k, h in p["transformacao"].items():
        f = Path(__file__).parent/"providers"/k if k == "blocky.py" else paths.raiz_dados()/k
        if not f.is_file() or sha(f) != h:
            raise erro_licenca("transformação não revisada", componente=k)


@lru_cache(maxsize=2048)
def _hash_arquivo(p: Path, identidade: tuple) -> str:
    return sha(p)


def _conteudo(raiz: Path) -> str:
    arquivos = {}
    for p in sorted(raiz.rglob("*")) if raiz.is_dir() else [raiz]:
        if not p.is_file() or p.suffix == ".pyc" or ".git" in p.parts:
            continue
        st = p.stat()
        identidade = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        arquivos[str(p.relative_to(raiz))] = _hash_arquivo(p.resolve(), identidade)
    return resumo(arquivos)


def revisao(item: dict, uso: str | None = None) -> str:
    p = politica()
    dados = [resumo(p), uso or finalidade(), resumo(p["nucleo"])]
    rota = item.get("rota")
    if rota in ("mesh", "i23d", "concept"):
        from .providers import concept, mesh_diag
        modelo = mesh_diag.modelo_escolhido()
        dados.append(modelo)
        if modelo == "trellis":
            from .providers import mesh_trellis
            for raiz in (mesh_trellis.dir_models_trellis2(), mesh_trellis.dir_repo_trellis2(),
                         mesh_trellis.dir_venv_trellis2()/"lib/python3.12/site-packages/o_voxel"):
                dados.append(_conteudo(raiz))
        elif modelo == "triposr":
            peso = mesh_diag.pesos_triposr()
            if peso:
                dados.append(_conteudo(peso))
        if rota in ("mesh","concept"):
            backend = concept.resolver_provider_conceito(item)
            dados.append(backend)
            if backend == "sd15":
                dados.extend(_conteudo(x) for x in (concept._modelo_no_cache(),concept._controlnet_no_cache(),concept.script_inferencia()))
        from .providers import mesh_trellis as mt
        for f in (mt.script_trellis2_infer(), mt.script_trellis2_worker(),
                  paths.raiz_dados()/"tools/raster_uv.py", paths.raiz_dados()/"tools/trellis_patch.lock.json"):
            dados.append(sha(f) if f.is_file() else "-")
        dados.append(resumo({k:v for k,v in os.environ.items()
                            if k.startswith("FORGE3D_TRELLIS2_") or k in ("FORGE3D_MODELO_MESH","FORGE3D_VENV_TRELLIS2","FORGE3D_I23D_TRELLIS_MODEL","FORGE3D_MODELO_CONCEPT")}))
    return resumo(dados)


def fontes_ok(lic: dict, resultado: dict) -> bool:
    if not isinstance(lic, dict):
        return False
    conceito = resultado.get("concept")
    if isinstance(conceito, dict) and not isinstance(conceito.get("licenca"), dict):
        return False
    if conceito is not None and (not isinstance(conceito, dict) or (conceito.get("licenca") or {}).get("uso_comercial") is not True):
        return False
    return lic.get("uso_comercial") is True


def marcar(man: dict, doc: dict, item: dict) -> None:
    uso = finalidade()
    if uso != "avaliacao":
        validar_lote(doc)
        if resumo(man["files"]) != politica()["saida"]:
            raise erro_licenca("saída não corresponde ao exemplar auditado")
    man["origem_spec"]["arquivo"] = "lote"
    man["licenca"]["notice"] += f" | Forge3D/1 {uso} {receita(doc)} {revisao(item)}"


def comprovantes(man: dict, uso: str) -> dict[str,bytes]:
    p = politica()
    erros = avaliar(p, "primitiva", uso)
    if (uso == "avaliacao" or erros or man["licenca"]["uso_comercial"] is not True
            or man["rota"] != "blocky" or man["asset_id"] != p["id"] or man["perfil"] != "godot4"
            or man["providers"] != p["providers"] or man["qc"]["aprovado"] is not True
            or resumo(man["files"]) != p["saida"] or man["origem_spec"]["arquivo"] != "lote"
            or man["licenca"]["notice"] != p["aviso"] + f" | Forge3D/1 {uso} {p['receita']} {revisao(man, uso)}"):
        raise erro_licenca("sem evidência válida para " + uso, motivos=erros)
    aviso = (AVISO + "\n" + p["componentes"]["primitiva"]["texto"] + "\n" + uso + "\n").encode()
    import hashlib
    rec = {"schema":"forge3d/recibo@1", "finalidade":uso, "manifesto":resumo(man),
           "entradas":p["receita"], "transformacoes":man["providers"], "politica":resumo(p),
           "ambiente":p["nucleo"],"blender":p["blender"],"codigo":resumo(p["transformacao"]), "arquivos":man["files"], "NOTICE":hashlib.sha256(aviso).hexdigest()}
    return {p["id"]+".NOTICE":aviso, p["id"]+".receipt.json":json.dumps(rec,sort_keys=True).encode()}


def conferir(destino: Path, man: dict, uso: str) -> None:
    for nome, esperado in comprovantes(man, uso).items():
        f = destino/nome
        if f.is_symlink() or not f.is_file() or f.read_bytes() != esperado:
            raise erro_licenca("recibo ou NOTICE ausente ou adulterado")


def exigir_destino(destino: Path, man: dict) -> None:
    uso = finalidade()
    if uso == "avaliacao":
        for u in USOS[1:]:
            if " | Forge3D/1 " + u + " " in man.get("licenca", {}).get("notice",""):
                uso = u
    if uso != "avaliacao":
        conferir(destino, man, uso)
    elif (destino/(man["asset_id"]+".receipt.json")).is_file():
        raise erro_licenca("recibo sem finalidade correspondente")


def novas_dependencias(raiz: Path) -> list[str]:
    import tomllib
    doc = tomllib.loads((raiz/"pyproject.toml").read_text())
    p = politica()
    grupos = [doc["project"]["dependencies"], doc["project"].get("optional-dependencies"),doc["build-system"]["requires"]]
    erros = [] if grupos == p["declaracoes"] else ["declarações não analisadas"]
    import ast
    internos = {"forge3d","blender"} | {f.stem for k in ("src","tools","blender") for f in (raiz/k).rglob("*.py")}
    for k in ("src","tools","blender"):
        for f in (raiz/k).rglob("*.py"):
            for no in ast.walk(ast.parse(f.read_bytes())):
                nomes = []
                if isinstance(no,ast.Import):
                    nomes = [alias.name for alias in no.names]
                if isinstance(no,ast.ImportFrom) and not no.level and no.module:
                    nomes = [no.module]
                if isinstance(no,ast.Call) and isinstance(no.func, (ast.Name, ast.Attribute)):
                    nome = no.func.id if isinstance(no.func,ast.Name) else no.func.attr
                    if nome in ("import_module","__import__") and no.args and isinstance(no.args[0],ast.Constant):
                        nomes = [str(no.args[0].value)]
                for mod in nomes:
                    m = mod.split(".")[0]
                    if m in p["restritos"] or m and m not in internos | sys.stdlib_module_names and m not in p["imports"][k]:
                        erros.append(f.name+" > "+m)
    from packaging.requirements import Requirement
    site = Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    validar_nucleo(site, p)
    for nome in p["nucleo"]:
        for req in md.requires(nome) or ():
            r = Requirement(req)
            if (r.marker is None or r.marker.evaluate()) and identificador(r.name) not in p["nucleo"]:
                erros.append(nome + " > " + r.name)
    return erros
