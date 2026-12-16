""" shim imagens."""

from __future__ import annotations

import base64
import io
import json
import stat
import sys
from pathlib import Path
from typing import Any
from PIL import Image, ImageDraw


def setup_offline_i23d_shim(base_dir: Path) -> dict[str, str]:
    """Create a zero-GPU, zero-network offline i23d boundary shim for `MeshProvider`."""
    venv_bin, vendor, modelos = base_dir / "venv_i23d" / "bin", base_dir / "vendor_triposr", base_dir / "modelos"
    (modelos / "TripoSR").mkdir(parents=True, exist_ok=True)
    venv_bin.mkdir(parents=True, exist_ok=True)
    (vendor / "torch").mkdir(parents=True, exist_ok=True)
    (vendor / "tsr").mkdir(parents=True, exist_ok=True)
    py_shim = venv_bin / "python"
    py_shim.write_text(f"#!/bin/sh\nexec {sys.executable!r} \"$@\"\n", encoding="utf-8")
    py_shim.chmod(py_shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (vendor / "torch" / "__init__.py").write_text(
        "__version__ = '2.5.0+e2e'\nclass cuda:\n    @staticmethod\n    def is_available(): return False\n", encoding="utf-8"
    )
    (vendor / "tsr" / "__init__.py").write_text("__version__ = '0.1.0+e2e'\n", encoding="utf-8")
    repo_root = str(Path(__file__).resolve().parents[2])
    i23d_script = base_dir / "i23d_stub.py"
    i23d_script.write_text(
        f"import argparse, json, shutil, sys\nfrom pathlib import Path\nsys.path.insert(0, {repo_root!r})\n"
        "from tests.e2e._helpers_scenarios import write_dense_humanoid_glb\n"
        "p = argparse.ArgumentParser()\np.add_argument('--imagem', required=True)\np.add_argument('--saida-dir', required=True)\np.add_argument('--resultado', required=True)\n"
        "args, _ = p.parse_known_args()\nout = Path(args.saida_dir)\nout.mkdir(parents=True, exist_ok=True)\n"
        "write_dense_humanoid_glb(out / 'modelo.glb', height=1.8)\n"
        "if Path(args.imagem).is_file(): shutil.copyfile(args.imagem, out / 'input.png')\n"
        "Path(args.resultado).write_text(json.dumps({'ok': True, 'arquivo': 'modelo.glb', 'faces': 180}), encoding='utf-8')\n",
        encoding="utf-8",
    )
    return {
        "FORGE3D_VENV_I23D": str(base_dir / "venv_i23d"), "FORGE3D_TRIPOSR": str(vendor),
        "FORGE3D_MODELOS": str(modelos), "FORGE3D_I23D_SCRIPT": str(i23d_script),
        "FORGE3D_I23D_DEVICE": "cpu", "FORGE3D_POSE_GUARD": "off", "CUDA_VISIBLE_DEVICES": "",
    }


def build_humanoid_silhouette_png_bytes(size: int = 128, fg_rgba: tuple[int, int, int, int] = (200, 120, 70, 255)) -> bytes:
    """Create a high-contrast upright humanoid silhouette PNG on a clean transparent background."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw, cx = ImageDraw.Draw(img), size // 2
    s = size / 128.0
    for x0, y0, x1, y1 in (
        (cx - 8 * s, 12 * s, cx + 8 * s, 30 * s),    # Head
        (cx - 12 * s, 31 * s, cx + 12 * s, 56 * s),  # UpperTorso
        (cx - 10 * s, 57 * s, cx + 10 * s, 70 * s),  # LowerTorso
        (cx - 24 * s, 32 * s, cx - 14 * s, 74 * s),  # LeftArm
        (cx + 14 * s, 32 * s, cx + 24 * s, 74 * s),  # RightArm
        (cx - 10 * s, 71 * s, cx - 2 * s, 116 * s),  # LeftLeg
        (cx + 2 * s, 71 * s, cx + 10 * s, 116 * s),  # RightLeg
    ):
        draw.rectangle([int(x0), int(y0), int(x1), int(y1)], fill=fg_rgba)
    r, g, b, a = fg_rgba
    for ty in range(int(31 * s), int(70 * s)):
        for tx in range(int(cx - 10 * s), int(cx + 10 * s)):
            sh = (tx % 4) * 8
            img.putpixel((tx, ty), (min(255, r + sh), min(255, g + sh), min(255, b + sh), a))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def register_gemini_4view_mock(mock_http_server, *, color_rgba: tuple[int, int, int, int] = (200, 120, 70, 255)) -> list[dict[str, Any]]:
    """Register POST /v1beta/interactions returning humanoid silhouette PNG data and recording payloads."""
    captured: list[dict[str, Any]] = []
    b64_png = base64.b64encode(build_humanoid_silhouette_png_bytes(128, color_rgba)).decode("ascii")

    def _handler(raw_body: bytes, _headers: Any) -> dict[str, Any]:
        captured.append(json.loads(raw_body.decode("utf-8")))
        return {"steps": [{"type": "model_output", "content": [{"type": "image", "data": b64_png, "mime_type": "image/png"}]}]}

    mock_http_server.add_route("POST", "/v1beta/interactions", _handler, status=200)
    return captured
