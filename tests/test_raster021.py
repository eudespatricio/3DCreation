"""O oráculo calcula coordenadas por solução linear, sem compartilhar o kernel."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.raster
def test_raster_cpu():
    python = os.environ["FORGE3D_VENV_TRELLIS2"] + "/bin/python"
    subprocess.run([python, "-I", str(Path(__file__).with_name("oraculo_uv.py"))], check=True)


def test_backend_ausente():
    p = subprocess.run([sys.executable, "-IS", "-c",
                         "import sys; sys.path.insert(0,'tools'); import raster_uv"],
                        text=True, capture_output=True)
    assert p.returncode and "backend UV" in p.stderr
