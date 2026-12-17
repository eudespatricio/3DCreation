"""Confere a árvore reconstruída, inclusive arquivos sem RECORD e bibliotecas ELF."""
import argparse
import base64
import hashlib
import importlib.metadata as md
import json
from pathlib import Path

from preparar_trellis_cpu import BAN, MIT, hash_bytes, payload

# Entradas de RECORD antes de aplicar os patches da revisão GGUF fixada.
ADAPTADOS = {
    "o_voxel/convert/flexible_dual_grid.py": ("ESvUdNWA8nmsGWEp95id9v2vp-1-CMNQ8rOGVT5z4X0",
                                              "801eb5edda6486dfd4fec1baec7ae182b8343025101e06a24cbaad0cb0062d53"),
    "cumesh/remeshing.py": ("F66AiqfQ7X2VvXAWpshrMNmxsrxUUagui-40jM-IUW0",
                            "d485519477382fa5bd152240e8c09b05c26958e330d152a7d18f281d34754cb8"),
    "o_voxel/postprocess.py": ("71Ghug8nSP-0wmW0fTgs7pVvI8alLQ81h-bYvsy35Uo",
                               "044320b05db6f0b117e6556657b7cfb2723815f08fae3b58e8bad67ad10bcedb"),
}


def conferir_arquivo(p):
    if p.is_symlink() or not p.is_file() or BAN.search(p.name):
        raise ValueError("arquivo não permitido")
    h = hashlib.sha256()
    mencao = False
    cauda = b""
    with p.open("rb") as f:
        while bloco := f.read(2**20):
            h.update(bloco)
            if b"nvdiff" in (cauda + bloco).lower() and BAN.search((cauda + bloco).decode("latin1")):
                mencao = True
            cauda = bloco[-40:]
    # A descrição 1.7 diz que removeu o wrapper antigo. Exceção limitada ao texto revisado.
    if mencao and not (p.parent.name == "utils3d-1.7.dist-info" and p.name == "METADATA" and
                       h.hexdigest() == "85a5631ce6add5c2ce6b6eac5dedcc1862f4824fa58656f8948fde1b23391032"):
        raise ValueError("referência restrita em " + p.name)
    return h.digest()


def conferir(raiz):
    site = raiz/"venv/lib/python3.12/site-packages"
    repo = raiz/"repo"
    lock = json.loads(Path(__file__).with_name("trellis_cpu.lock.json").read_bytes())
    adaptador = json.loads(Path(__file__).with_name("trellis_patch.lock.json").read_bytes())
    arquivos = {}
    pacotes = {}
    for d in md.distributions(path=[str(site)]):
        if d.name in pacotes or BAN.search(d.name) or any(BAN.search(dep) for dep in d.requires or []):
            raise ValueError("pacote inesperado")
        tabela = payload(d)
        if not tabela:
            raise ValueError("RECORD vazio")
        for rel, pin in tabela.items():
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ValueError("fora da venv")
            if rel not in arquivos:
                arquivos[rel] = conferir_arquivo(site/rel)
            if base64.urlsafe_b64encode(arquivos[rel]).decode().rstrip("=") != pin:
                raise ValueError("RECORD divergente em "+rel)
            if rel in ADAPTADOS:
                tabela[rel], esperado = ADAPTADOS[rel]
                if arquivos[rel].hex() != esperado:
                    raise ValueError("adaptação divergente")
        pacotes[d.name] = [d.version, hash_bytes(json.dumps(tabela, sort_keys=True).encode())]
    if not lock or lock != pacotes:
        raise ValueError("árvore incompatível com o lock")
    for rel in ("raster_uv.py","o_voxel/LICENSE"):
        arquivos[rel] = conferir_arquivo(site/rel)
    if (arquivos["o_voxel/LICENSE"].hex() != MIT or
            arquivos["raster_uv.py"].hex() != hash_bytes(Path(__file__).with_name("raster_uv.py").read_bytes())):
        raise ValueError("licença ou raster divergente")
    for p in site.rglob("*"):
        if p.is_symlink() or (p.is_file() and str(p.relative_to(site)) not in arquivos
                and not (p.name=="RECORD" and p.parent.name.endswith(".dist-info"))
                and not (p.suffix==".pyc" and p.parent.name=="__pycache__")):
            raise ValueError("extra na venv: "+p.name)
    adaptador.pop("postprocess.py")
    adaptador["LICENSE"] = MIT
    real = {str(p.relative_to(repo)):conferir_arquivo(p).hex() for p in repo.rglob("*")
            if p.is_file() and not (p.suffix==".pyc" and p.parent.name=="__pycache__")}
    if real != adaptador:
        raise ValueError("checkout extra ou incompleto")
    return {"pacotes":len(pacotes), "arquivos":len(arquivos), "adaptador":len(real),
            "nativos":sum(".so" in rel for rel in arquivos), "raster":arquivos["raster_uv.py"].hex()}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("raiz",type=Path)
    print(json.dumps(conferir(args.parse_args().raiz),sort_keys=True))
