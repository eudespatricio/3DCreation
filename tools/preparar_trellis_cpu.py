"""Reconstitui uma venv offline nova a partir de payloads RECORD verificados."""
import argparse
import base64
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import re
import subprocess
import sys

REV = "b3b9e951874c5fb5c936566c93b908299be08b2c"
MIT = "d9a1b1e30d633d5732ea18e3cba9538d293ebc53e1a9e4e96ab739e0c5c4f1cb"
POST = "ef51a1ba0f2748ffb4c265b47d382cee956f23c6a52d0f3587e6d8beccb7e54a"
BAN = re.compile("nvdiff(?:rast|rec)", re.I)


def hash_bytes(b):
    return hashlib.sha256(b).hexdigest()


def payload(dist):
    return {str(p): p.hash.value for p in dist.files
            if ".." not in p.parts and p.suffix != ".pyc"
            and p.name not in {"direct_url.json", "RECORD", "REQUESTED", "INSTALLER"}}


def identidade(d):
    dados = json.dumps(payload(d), sort_keys=True)
    return [d.version, hash_bytes(dados.encode())]


def gravar(p, b):
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file() and p.read_bytes() == b:
        return
    with p.open("xb") as f:
        f.write(b)
        if len(b) > 1048576:
            import os
            f.flush()
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def adaptar(b, voxel=False):
    s = b.decode().replace("import nvdiffrast.torch as dr","from raster_uv import tensores")
    if voxel:
        if hash_bytes(b) != POST:
            raise ValueError("o_voxel divergente")
        a = s.index("    # Setup differentiable")
        z = s.index("    valid_pos = pos[mask]",a)
        novo = "    mask, pos = tensores(out_uvs, out_vertices, out_faces, texture_size)\n"
    else:
        a = s.index("        ctx = dr.RasterizeCudaContext()")
        z = s.index("\n", s.index("pos = dr.interpolate(",a))
        novo = "        mask, pos = tensores(uvs_torch, vertices_torch, faces_torch, texture_size)\n"
    return (s[:a]+novo+s[z:]).encode()


def instalar(origem, destino):
    def git(*args):
        return subprocess.check_output(["git", "-C", origem/"repo", *args])
    if git("rev-parse", "HEAD").decode().strip() != REV:
        raise ValueError("revisão GGUF não suportada")
    texto = git("show", REV+":LICENSE")
    if hash_bytes(texto) != MIT:
        raise ValueError("licença divergente")
    lock = json.loads(Path(__file__).with_name("trellis_cpu.lock.json").read_text())
    site = Path("lib/python3.12/site-packages")
    deps = {d.name:d for d in md.distributions(path=[str(origem/"venv"/site)])}
    for nome, pin in lock.items():
        if BAN.search(nome) or identidade(deps[nome]) != pin:
            raise ValueError("payload divergente: "+nome)
    destino.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", destino/"venv"], check=True)
    alvo = destino/"venv"/site
    for nome in sorted(lock):
        d = deps[nome]
        if any(BAN.search(dep) for dep in d.requires or ()):
            raise ValueError("dependência restrita em "+nome)
        registros = []
        for rel, esperado in payload(d).items():
            p = Path(d.locate_file(rel))
            if not p.resolve().is_relative_to((origem/"venv"/site).resolve()) or BAN.search(rel):
                raise ValueError("caminho não aceito")
            b = p.read_bytes()
            if rel in ("cumesh/remeshing.py","o_voxel/convert/flexible_dual_grid.py"):
                if b != git("show",REV+":patch/"+p.name):
                    raise ValueError("patch divergente")
            elif base64.urlsafe_b64encode(hashlib.sha256(b).digest()).decode().rstrip("=") != esperado:
                raise ValueError("hash divergente: "+rel)
            if rel == "o_voxel/postprocess.py":
                b = adaptar(b, True)
            gravar(alvo/rel, b)
            if p.stat().st_mode & 0o100:
                (alvo/rel).chmod(0o700)
            digest = base64.urlsafe_b64encode(hashlib.sha256(b).digest()).decode().rstrip("=")
            registros.append((rel, "sha256="+digest, len(b)))
        import csv
        record = next(p for p in d.files if p.name == "RECORD" and ".dist-info" in str(p))
        with (alvo/str(record)).open("x") as f:
            csv.writer(f).writerows(registros+[(str(record),"","")])
    for rel in git("ls-tree","-r","--name-only",REV,"trellis2_gguf").decode().splitlines():
        if not rel.endswith(".py") or rel.split("/")[1] in ("renderers","datasets","trainers") or rel.endswith("/render_utils.py"):
            continue
        b = git("show",REV+":"+rel)
        if rel.endswith(("trellis2_image_to_3d.py","trellis2_texturing.py")):
            b = adaptar(b)
        b = b.replace(b"from . import renderers",b"").replace(b"# Clamp UVs strictly to [0, 1] to prevent nvdiffrast clipping outside viewport", b"# Clamp UVs")
        if BAN.search(b.decode()):
            raise ValueError(rel)
        gravar(destino/"repo"/rel,b)
    gravar(destino/"repo/model_manager.py",git("show",REV+":model_manager.py"))
    gravar(destino/"repo/LICENSE",texto)
    gravar(alvo/"o_voxel/LICENSE",texto)
    gravar(destino/"NOTICE", b"TRELLIS.2 / o_voxel / GGUF - Microsoft, MIT (repo/LICENSE). Forge3D CPU UV adaptations.\n")
    gravar(alvo/"raster_uv.py",Path(__file__).with_name("raster_uv.py").read_bytes())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ("origem","destino"):
        ap.add_argument(k,type=Path)
    a = ap.parse_args()
    instalar(a.origem,a.destino)
