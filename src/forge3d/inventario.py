"""Inventário passivo. Nunca importa uma distribuição encontrada nem segue seu direct_url."""
import ast
import csv
import hashlib
import importlib.metadata as md
import json
import re
import os
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit


def sha(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def resumo(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identificador(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def pacotes(site: Path, completo: bool = False, selecionar: set[str] | None = None) -> list[dict]:
    itens = []
    for dist in md.distributions(path=[str(site)]):
        meta = dist.metadata
        nome = identificador(meta["Name"])
        if selecionar and nome not in selecionar:
            continue
        arquivos = {}
        textos = {}
        registros = [Path(row[0]) for row in csv.reader((dist.read_text("RECORD") or "").splitlines()) if row]
        faltam = int(not registros)
        nativos = []
        for f in registros:
            if f.is_absolute():
                faltam += 1
                continue
            if ".." in f.parts or f.suffix == ".pyc":
                continue
            p = Path(str(dist.locate_file(f)))
            lic = f.name.lower().startswith(("license", "licence", "copying", "notice"))
            if not p.is_file() or not p.resolve().is_relative_to(site.resolve()):
                faltam += 1
                continue
            if ".so" in f.name:
                nativos.append(f.name)
            if f.name in ("RECORD","INSTALLER","REQUESTED","direct_url.json"):
                continue
            if completo or lic or f.name in ("METADATA", "RECORD", "WHEEL"):
                arquivos[str(f)] = sha(p)
                if lic:
                    textos[str(f)] = arquivos[str(f)]
        url = urlsplit(json.loads(dist.read_text("direct_url.json") or "{}").get("url", ""))
        fonte = url.hostname if url.scheme == "https" else None
        itens.append(dict(verificacao="payload" if completo and arquivos and not faltam else "parcial", id=nome, versao=dist.version, origem=fonte, escopo="instalado",
                          declaracao=(meta.get("License-Expression") or meta.get("License") or "").split("\n")[0][:96],
                          licencas=textos, sha256=resumo(arquivos), faltam=faltam,
                          modulos=sorted({f.parts[0].split(".")[0] for f in dist.files or ()
                                          if f.parts[0].split(".")[0].isidentifier() and f.suffix in (".py", ".so")}),
                          nativos=sorted(nativos), requer=sorted({identificador(r.group())
                          for req in dist.requires or [] if (r := re.match(r"[\w.-]+", req))})))
    return sorted(itens, key=lambda x: x["id"])


def fontes(raiz: Path) -> dict:
    chamadas = []
    componentes = []
    for p in ([raiz] if raiz.is_file() else sorted(raiz.rglob("*"))):
        if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if p.suffix.lower() not in (".py", ".gd", ".sh", ".so", ".whl", ".glb", ".blend", ".obj", ".bvh",
                                     ".png", ".jpg", ".exr", ".hdr", ".zip", ".json", ".onnx", ".task",
                                     ".pt", ".bin", ".safetensors", ".gguf", ".toml") and not p.name.startswith("LICENSE"):
            continue
        h = sha(p)
        componentes.append((p.suffix, h))
        if p.suffix == ".py":
            try:
                tree = ast.parse(p.read_bytes())
            except (SyntaxError, ValueError):
                chamadas.append((h, 0, "inconclusivo"))
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    chamadas.extend((h, node.lineno, x.name) for x in node.names)
                elif isinstance(node, ast.ImportFrom):
                    chamadas.append((h, node.lineno, node.module or "."))
                elif isinstance(node, ast.Call):
                    alvo = ast.unparse(node.func).split(".")[-1]
                    if alvo in ("__import__", "import_module", "Popen", "run", "CDLL", "load_library", "exec", "system"):
                        chamadas.append((h, node.lineno, alvo))
    return {"conteudo": componentes, "referencias_estaticas": chamadas}


def inventario(raiz: Path, completo: bool) -> dict:
    home = Path.home()
    cfg = raiz / "pyproject.toml"
    doc = tomllib.loads(cfg.read_text())["project"] if cfg.exists() else {}
    sites = {"core": Path(sys.prefix)}
    bases = {k: raiz / k for k in ("src", "tools", "addons", "blender")}
    if completo:
        from .providers import mesh_trellis as mt, mesh_diag, concept, mocap
        def env(chave, padrao):
            return Path(os.getenv(chave) or padrao).expanduser().resolve()
        sites.update(trellis=mt.dir_venv_trellis2(), concept=env("FORGE3D_VENV_CONCEPT",home / ".venvs/concept"),
                     captura=env("FORGE3D_VENV_MOCAP",home / ".venvs/mocap"), i23d=mesh_diag.dir_venv())
        bases.update(wrapper=mt.dir_repo_trellis2(), clones=mt.dir_trellis2()/"src", pesos=mt.dir_models_trellis2(),
                     plugins=env("XDG_CONFIG_HOME", home/".config")/"blender/5.2/extensions",
                     pose=mocap.modelo_landmarker(), conceito=concept._modelo_no_cache(), controle=concept._controlnet_no_cache(),
                     i23d_pesos=mesh_diag.dir_modelos(), remocao=env("U2NET_HOME",home / ".u2net"),
                     wheels=mt.dir_trellis2()/"wheels_sm86", exemplos=raiz / "examples", vendor=mesh_diag.dir_vendor(),
                     backend=mt.dir_venv_trellis2()/"lib/python3.12/site-packages/o_voxel")
        for k,script in {"infer":mt.script_trellis2_infer(),"worker":mt.script_trellis2_worker(), "concept":concept.script_inferencia(),"i23d":mesh_diag.script_inferencia(),
                         "raster":mt.dir_venv_trellis2()/"lib/python3.12/site-packages/raster_uv.py"}.items():
            if script.is_file():
                bases[k] = script
    return {"schema": "forge3d/sbom@1", "hash_integral": completo,
            "declarado": doc.get("dependencies"), "extras": doc.get("optional-dependencies"),
            "ambientes": {k: [d for site in v.glob("lib/python*/site-packages")
                              for d in pacotes(site, completo)] for k, v in sites.items()},
            "arquivos": {k: fontes(v) for k, v in bases.items() if v.exists()}}


def processos(pasta: Path, raster: Path) -> list[dict]:
    """Relata a observação, sem aceitar o arquivo como autorização ou prova de completude."""
    from .errors import erro_licenca
    saida = []
    for arquivo in sorted(pasta.rglob("trace-*.json")):
        if arquivo.is_symlink() or not arquivo.is_file():
            raise erro_licenca("rastro externo")
        dados = json.loads(arquivo.read_bytes())
        nomes = []
        for chave in ("modulos", "nativos"):
            nomes.extend(dados[chave])
        eventos = dados["eventos"]
        nomes.extend(valor for tipo, valor in eventos)
        if any("nvdiff" in nome.lower() for nome in nomes):
            raise erro_licenca("backend restrito observado em processo")
        uv = dados.get("raster")
        if uv is not None and (not isinstance(uv,dict) or uv.get("arquivo") != "raster_uv.py" or uv.get("sha256") != sha(raster)
                               or (uv.get("venv") is not True and uv.get("adjacente") is not True)):
            raise erro_licenca("origem ou hash do raster divergente")
        saida.append(dict(pid=int(dados["pid"]), pai=int(dados["pai"]), evidencia=sha(arquivo),
                          raster=uv is not None, modulos=len(dados["modulos"]), nativos=len(dados["nativos"]),
                          eventos={tipo:sum(t == tipo for t, _ in eventos) for tipo, _ in eventos}))
    if not saida:
        raise erro_licenca("sem rastros de execução")
    return saida
