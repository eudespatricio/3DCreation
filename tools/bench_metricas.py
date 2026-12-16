"""Bench metricas."""

from __future__ import annotations

import importlib
import base64
import importlib.util
import io
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any
from PIL import Image
from forge3d import qc
try:  # noqa: SIM105 - opcional em .venv leve sem numpy/cv2
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]

    _TEM_CV2 = True
except ImportError:
    cv2 = None
    np = None
    _TEM_CV2 = False



RAIZ = Path(__file__).resolve().parents[1]


def _carregar_lod_qualidade():
    caminho = RAIZ / "tools" / "lod_qualidade.py"
    spec = importlib.util.spec_from_file_location("forge3d_lod_qualidade", caminho)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"nao foi possivel carregar {caminho}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class VramMonitor:
    """Thread daemon de polling em ``nvidia-smi`` para medir pico real de VRAM."""

    def __init__(self, intervalo_s: float = 0.15) -> None:
        self.intervalo_s = intervalo_s
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self.amostras_mb: list[int] = []
        self.base_mb: int | None = None

    @staticmethod
    def _ler_nvidia_smi() -> int | None:
        exe = shutil.which("nvidia-smi")
        if not exe:
            return None
        try:
            proc = subprocess.run(
                [exe, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            linha = next((ln.strip() for ln in proc.stdout.splitlines() if ln.strip()), "")
            return int(linha) if linha else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def __enter__(self) -> VramMonitor:
        self.base_mb = self._ler_nvidia_smi()
        if self.base_mb is not None:
            self.amostras_mb.append(self.base_mb)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        while not self._parar.wait(self.intervalo_s):
            val = self._ler_nvidia_smi()
            if val is not None:
                self.amostras_mb.append(val)

    def __exit__(self, *_args: object) -> None:
        self._parar.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def resumo(self) -> dict[str, int | None]:
        if not self.amostras_mb:
            return {"vram_base_mb": None, "vram_pico_nvml_mb": None, "vram_delta_nvml_mb": None}
        pico = max(self.amostras_mb)
        delta = pico - self.base_mb if self.base_mb is not None else None
        return {
            "vram_base_mb": self.base_mb,
            "vram_pico_nvml_mb": pico,
            "vram_delta_nvml_mb": delta,
        }


def laplacian_sharpness(imagem_ou_caminho: Image.Image | str | Path) -> float:
    """Variancia do Laplaciano (3x3) da luminancia — quanto maior, mais nitida a textura."""
    if isinstance(imagem_ou_caminho, (str, Path)):
        with Image.open(imagem_ou_caminho) as img:
            gray = img.convert("L")
    else:
        gray = imagem_ou_caminho.convert("L")

    if _TEM_CV2:
        arr = np.array(gray, dtype=np.uint8)
        return round(float(cv2.Laplacian(arr, cv2.CV_64F).var()), 4)

    w, h = gray.size
    if w < 3 or h < 3:
        return 0.0
    px = gray.tobytes()
    soma = 0.0
    soma2 = 0.0
    n = 0
    for y in range(1, h - 1):
        row = y * w
        up = (y - 1) * w
        dn = (y + 1) * w
        for x in range(1, w - 1):
            val = (
                px[up + x]
                + px[dn + x]
                + px[row + x - 1]
                + px[row + x + 1]
                - 4 * px[row + x]
            )
            soma += val
            soma2 += val * val
            n += 1
    if n == 0:
        return 0.0
    media = soma / n
    return round(max(0.0, (soma2 / n) - media * media), 4)


def extrair_basecolor_glb(glb_caminho: str | Path) -> Image.Image | None:
    """Extrai a primeira textura ``baseColor`` embutida (ou URI relativa) do GLB."""
    caminho = Path(glb_caminho)
    gltf, binario = qc.ler_glb_bin(caminho)
    imagens = gltf.get("images") or []
    texturas = gltf.get("textures") or []
    materiais = gltf.get("materials") or []

    img_idx: int | None = None
    for mat in materiais:
        pbr = mat.get("pbrMetallicRoughness") or {}
        bc = pbr.get("baseColorTexture") or {}
        if "index" in bc:
            tex_idx = int(bc["index"])
            if 0 <= tex_idx < len(texturas) and "source" in texturas[tex_idx]:
                img_idx = int(texturas[tex_idx]["source"])
                break
    if img_idx is None and imagens:
        img_idx = 0
    if img_idx is None or not (0 <= img_idx < len(imagens)):
        return None

    img_def = imagens[img_idx]
    if "bufferView" in img_def:
        bv = gltf["bufferViews"][int(img_def["bufferView"])]
        off = int(bv.get("byteOffset", 0))
        length = int(bv["byteLength"])
        return Image.open(io.BytesIO(binario[off : off + length])).convert("RGBA")

    uri = str(img_def.get("uri") or "")
    if uri.startswith("data:"):
        _, b64 = uri.split(",", 1)
        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")
    if uri:
        arq = caminho.parent / uri
        if arq.is_file():
            return Image.open(arq).convert("RGBA")
    return None


def silhouette_4view(glb_caminho: str | Path, resolucao: int = 256) -> dict[str, Any]:
    """Cobertura ortografica em 4 vistas reutilizando ``lod_qualidade._mascara``."""
    lq = _carregar_lod_qualidade()
    gltf, binario = qc.ler_glb_bin(Path(glb_caminho))
    posicoes, triangulos = qc.malha(gltf, binario)
    if not posicoes or not triangulos:
        vistas_vazias = {"frente": 0.0, "lado": 0.0, "topo": 0.0, "tres_quartos": 0.0}
        return {
            "vistas": vistas_vazias,
            "media": 0.0,
            "min": 0.0,
            "max": 0.0,
            "resolucao": resolucao,
        }

    caixa = lq._bbox(posicoes)
    pos_topo = [(p[0], p[2], p[1]) for p in posicoes]
    c = 0.7071067811865476
    pos_34 = [(c * p[0] + c * p[2], p[1], -c * p[0] + c * p[2]) for p in posicoes]

    mascaras = {
        "frente": lq._mascara(posicoes, triangulos, "frente", caixa, resolucao),
        "lado": lq._mascara(posicoes, triangulos, "lado", caixa, resolucao),
        "topo": lq._mascara(pos_topo, triangulos, "frente", lq._bbox(pos_topo), resolucao),
        "tres_quartos": lq._mascara(pos_34, triangulos, "frente", lq._bbox(pos_34), resolucao),
    }

    total = max(resolucao * resolucao, 1)
    vistas: dict[str, float] = {}
    for nome, mask in mascaras.items():
        cobertos = sum(1 for v in mask.tobytes() if v > 0)
        vistas[nome] = round(cobertos / total, 4)

    vals = list(vistas.values())
    return {
        "vistas": vistas,
        "media": round(sum(vals) / len(vals), 4),
        "min": min(vals),
        "max": max(vals),
        "resolucao": resolucao,
    }


def medir_glb(glb_caminho: str | Path, resolucao: int = 256) -> dict[str, Any]:
    """Mede geometria, G1, nitidez da textura baseColor e silhueta 4 vistas de um GLB."""
    caminho = Path(glb_caminho)
    gltf, binario = qc.ler_glb_bin(caminho)
    topo = qc.topologia(gltf, binario)
    basecolor = extrair_basecolor_glb(caminho)
    nitidez = laplacian_sharpness(basecolor) if basecolor is not None else None
    silhueta = silhouette_4view(caminho, resolucao=resolucao)
    return {
        "glb": str(caminho),
        "glb_bytes": caminho.stat().st_size,
        "triangulos": topo["triangulos"],
        "vertices": topo["vertices"],
        "g1_nao_manifold": topo["nao_manifold"],
        "g1_degeneradas": topo["degeneradas"],
        "basecolor_laplacian_var": nitidez,
        "silhouette_4view": silhueta,
    }
