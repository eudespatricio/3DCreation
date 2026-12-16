"""Diagnósticos locais opcionais. Capacidades físicas e virtuais são independentes."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import paths, pipeline_overlap

# Consulta somente o registro da distribuição em uso. Não infere a unidade do perfil.
_CONSULTAR_VOLUME = r"""
$ErrorActionPreference = 'Stop'
$reg = Get-ChildItem HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss |
    Get-ItemProperty | Where-Object DistributionName -eq $env:FORGE_DISTRO
if (@($reg).Count -ne 1) { exit 1 }
$name = if ($reg.VhdFileName) { $reg.VhdFileName } else { 'ext4.vhdx' }
$vhd = Get-Item -LiteralPath (Join-Path $reg.BasePath $name)
$drive = Get-PSDrive -Name $vhd.PSDrive.Name
@{volume=$drive.Name; livre_bytes=$drive.Free; vhdx_bytes=$vhd.Length} | ConvertTo-Json -Compress
"""


def volume_wsl() -> dict:
    distro = os.getenv("WSL_DISTRO_NAME")
    exe = shutil.which("powershell.exe")
    if not distro or not exe:
        return {"disponivel": False, "motivo": "sem WSL ou interoperabilidade"}
    try:
        proc = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive", "-Command", _CONSULTAR_VOLUME],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=6, check=True,
            env={**os.environ, "FORGE_DISTRO": distro, "WSLENV": "FORGE_DISTRO"},
        )
        dados = json.loads(proc.stdout)
        return {"disponivel": True, "volume": dados["volume"], "livre_bytes": int(dados["livre_bytes"]),
                "vhdx_bytes": int(dados["vhdx_bytes"])}
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return {"disponivel": False, "motivo": "volume do VHDX nao confirmado"}


def resumo(gpu: str) -> dict:
    ram, livre = pipeline_overlap._ler_ram_host_mb()
    swap = {}
    try:
        for linha in Path("/proc/meminfo").read_text().splitlines():
            if linha.startswith(("SwapTotal:", "SwapFree:")):
                swap[linha.split(":")[0]] = int(linha.split()[1]) // 1024
    except (OSError, IndexError, ValueError):
        swap = {}
    vram = re.findall(r"(\d+)\s*MiB", gpu.split("\n")[0])
    tarefas = [{"rota": "mesh", "estado_previsto": "pronta"}] * 2
    return {
        "ram_total_mib": ram, "ram_disponivel_mib": livre,
        "swap_total_mib": swap.get("SwapTotal"), "swap_livre_mib": swap.get("SwapFree"),
        "vram_total_mib": int(vram[0]) if len(vram) == 2 else None,
        "vram_livre_mib": int(vram[1]) if len(vram) == 2 else None,
        "overlap": {
            "automatico": pipeline_overlap.ram_suficiente(ram, livre),
            "efetivo_duas_mesh": pipeline_overlap.overlap_ativo(tarefas),
            "min_total_mib": pipeline_overlap._MIN_RAM_TOTAL_OVERLAP_MB,
            "min_disponivel_mib": pipeline_overlap._MIN_RAM_DISP_OVERLAP_MB,
        },
        "estado_livre_bytes": shutil.disk_usage(paths.raiz_estado()).free,
        "volume_vhdx": volume_wsl(),
    }
