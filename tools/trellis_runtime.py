"""Validação do adaptador e observação optativa dos processos técnicos."""
import atexit
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

PROIBIDOS = ("nvdiffrast", "_nvdiffrast_c", "nvdiffrec", "nvdiffrec_render")


def _hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def observar():
    pasta = os.environ.get("FORGE3D_TRACE_DIR")
    if not pasta:
        return
    destino = Path(pasta)
    if not destino.is_absolute() or not destino.is_dir():
        raise ValueError("diretorio de rastreio invalido")
    eventos = set()

    def hook(event, args):
        if event == "import":
            eventos.add(("import", str(args[0])))
        elif event in ("subprocess.Popen", "ctypes.dlopen"):
            eventos.add((event, Path(str(args[0])).name))
        elif event == "open" and str(args[0]).endswith((".gguf", ".safetensors", ".onnx", ".task")):
            eventos.add(("peso", Path(str(args[0])).name))

    sys.addaudithook(hook)

    @atexit.register
    def concluir():
        libs = {Path(linha.split()[-1]).name for linha in Path("/proc/self/maps").read_text().splitlines() if ".so" in linha}
        dados = dict(pid=os.getpid(), pai=os.getppid(), modulos=sorted(sys.modules),
                     eventos=sorted(eventos), nativos=sorted(libs))
        raster = sys.modules.get("raster_uv")
        if raster and raster.__file__:
            origem = Path(raster.__file__).resolve()
            dados["raster"] = {"sha256": _hash(origem), "arquivo": origem.name,
                               "venv": origem.is_relative_to(Path(sys.prefix).resolve()),
                               "adjacente": origem.parent == Path(__file__).resolve().parent}
        (destino / f"trace-{os.getpid()}.json").write_text(json.dumps(dados))


def validar(repo):
    observar()
    for nome in PROIBIDOS:
        if nome in sys.modules or importlib.util.find_spec(nome) is not None:
            raise RuntimeError("venv com backend restrito, reconstrua com preparar_trellis_cpu")
    esperado = _hash(Path(__file__).with_name("raster_uv.py"))
    import raster_uv
    real = Path(raster_uv.__file__).resolve()
    instalado = Path(sys.prefix)/"lib/python3.12/site-packages/raster_uv.py"
    if (real not in (Path(__file__).resolve().with_name("raster_uv.py"), instalado)
            or _hash(real) != esperado or not instalado.is_file() or _hash(instalado) != esperado):
        raise RuntimeError("rasterizador divergente")
    spec = importlib.util.find_spec("o_voxel")
    if not spec or not spec.origin:
        raise RuntimeError("backend o_voxel ausente")
    base = Path(repo).resolve()
    pins = json.loads(Path(__file__).with_name("trellis_patch.lock.json").read_text())
    for rel, digest in pins.items():
        p = Path(spec.origin).parent / rel if rel == "postprocess.py" else base / rel
        if _hash(p) != digest:
            raise RuntimeError("adaptador de UV divergente")
