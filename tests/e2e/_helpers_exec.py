""" helpers exec."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from tests.e2e.conftest import RAIZ, find_blender


def run_tool(
    script_rel: str,
    args: Sequence[str],
    *,
    env_overrides: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    """Execute a CLI script under `tools/` via subprocess."""
    env = dict(os.environ)
    if env_overrides:
        env.update({str(k): str(v) for k, v in env_overrides.items()})
    return subprocess.run(
        [sys.executable, str(RAIZ / script_rel), *[str(a) for a in args]],
        cwd=str(cwd or RAIZ), env=env, capture_output=True, text=True, timeout=timeout,
    )


def run_blender_expr(
    code: str, *, env_overrides: Mapping[str, str] | None = None, timeout: int = 180
) -> subprocess.CompletedProcess[str]:
    """Run an isolated Blender 5.2.x background expression subprocess."""
    blender_bin = find_blender()
    assert blender_bin is not None, "Blender 5.2.x binary unavailable in environment"
    env = dict(os.environ)
    env["FORGE3D_CYCLES_DEVICE"] = "CPU"
    if env_overrides:
        env.update({str(k): str(v) for k, v in env_overrides.items()})
    return subprocess.run(
        [blender_bin, "--background", "--factory-startup", "--python-expr", code],
        cwd=str(RAIZ), env=env, capture_output=True, text=True, timeout=timeout,
    )
