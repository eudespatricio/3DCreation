"""Provider offline de captura de movimento (video -> ``forge3d/motion_clip@1``, D26/I6/I7).

Invariante I1/D33: ``capturar_video`` e estritamente offline (invocado via ``forge3d capture-anim``).
``pipeline.py`` e ``pipeline_item.py`` (``forge3d run``) NUNCA invocam este modulo.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .. import config, locks, motion_clip, paths
from ..errors import ForgeError, erro_ambiente, erro_licenca, erro_provider_run, erro_spec

__all__ = [
    "EXTRATORES_SUPORTADOS",
    "capturar_video",
    "modelo_landmarker",
    "preflight",
    "validar_extrator_permitido",
    "venv_python",
]

EXTRATORES_SUPORTADOS: tuple[str, ...] = ("mediapipe",)
_DEVICES_VALIDOS: frozenset[str] = frozenset({"auto", "cpu", "gpu"})
_TERMOS_FALHA_GPU: tuple[str, ...] = (
    "gpu",
    "egl",
    "delegate",
    "opengl",
    "cuda",
    "vulkan",
    "kgpuservice",
    "llvmpipe",
)


def _extrator_bloqueado(extrator: str) -> str | None:
    low = extrator.strip().lower()
    if not low:
        return None
    for b in motion_clip.EXTRATORES_BLOQUEADOS:
        if b == low or re.search(rf"(?<![a-z0-9]){re.escape(b)}(?![a-z0-9])", low):
            return b
    return None


def venv_python() -> Path | None:
    """Resolve o interpretador Python da venv isolada de MoCap (``FORGE3D_VENV_MOCAP`` ou ``~/.venvs/mocap``)."""
    env = os.environ.get("FORGE3D_VENV_MOCAP")
    base = Path(env).expanduser() if env else (Path.home() / ".venvs" / "mocap")
    candidatos = [base] if base.is_file() else [base / "bin" / "python", base / "bin" / "python3"]
    for cand in candidatos:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def modelo_landmarker() -> Path:
    """Resolve o arquivo ``pose_landmarker_full.task`` (``FORGE3D_CACHE_MOCAP`` ou ``~/.cache/forge3d/mocap``)."""
    env = os.environ.get("FORGE3D_CACHE_MOCAP")
    if env:
        p = Path(env).expanduser()
        return p if p.suffix.lower() == ".task" else (p / "pose_landmarker_full.task")
    return Path.home() / ".cache" / "forge3d" / "mocap" / "pose_landmarker_full.task"


def _script_infer() -> Path | None:
    for base in (paths.raiz_dados(), Path(__file__).resolve().parents[1] / "data"):
        cand = base / "tools" / "mocap_extract_infer.py"
        if cand.is_file():
            return cand
    return None


def validar_extrator_permitido(extrator: str) -> str:
    """Enforce I7/D18: recusa extratores nao comerciais com ``FORGE-E-LICENCA`` (exit 5)."""
    from . import licenca_de

    raw = str(extrator or "").strip()
    low = raw.lower()
    if not low:
        raise erro_spec("extrator de MoCap vazio; informe --extrator mediapipe")
    bloqueado = _extrator_bloqueado(low)
    if bloqueado is not None:
        raise erro_licenca(
            f"extrator de MoCap bloqueado por I7/D18 (licenca nao comercial): '{raw}'",
            extrator=raw,
            bloqueado=bloqueado,
            regra="I7",
        )
    if low not in EXTRATORES_SUPORTADOS:
        raise erro_spec(
            f"extrator de MoCap desconhecido: '{raw}'. Suportados: {', '.join(EXTRATORES_SUPORTADOS)}",
            extrator=raw,
            suportados=list(EXTRATORES_SUPORTADOS),
        )
    lic = licenca_de("mediapipe_pose")
    if lic.get("uso_comercial") is not True:
        raise erro_licenca("licenca de mediapipe_pose nao autorizada para uso comercial (I7)", regra="I7")
    return low


def preflight(extrator: str = "mediapipe") -> tuple[bool, str]:
    """Diagnostica disponibilidade da venv e do modelo MediaPipe (sem derrubar o ``doctor``)."""
    try:
        validar_extrator_permitido(extrator)
    except ForgeError as exc:
        return False, f"bloqueado ({exc.codigo}): {exc.mensagem}"

    py = venv_python()
    if py is None:
        return False, "venv mocap ausente (~/.venvs/mocap); rode bash tools/setup_mocap_venv.sh"
    modelo = modelo_landmarker()
    if not modelo.is_file() or modelo.stat().st_size == 0:
        return False, f"modelo ausente/invalido ({modelo}); rode bash tools/setup_mocap_venv.sh"
    script = _script_infer()
    if script is None:
        return False, "tools/mocap_extract_infer.py ausente no repo/pacote"
    return True, f"mediapipe pronto ({py.parent.parent}, {modelo.name})"


def _erro_indica_falha_gpu(texto: str) -> bool:
    low = texto.lower()
    return any(termo in low for termo in _TERMOS_FALHA_GPU)


def _executar_subprocesso(
    py: Path,
    script: Path,
    job_base: dict[str, Any],
    dev_exec: str,
    td_p: Path,
    timeout_s: int = 600,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any], Path]:
    out_tmp = td_p / f"clip_{dev_exec}.motion.json"
    res_json = td_p / f"resultado_{dev_exec}.json"
    job_json = td_p / f"job_{dev_exec}.json"
    payload = {
        **job_base,
        "out": str(out_tmp),
        "resultado": str(res_json),
        "device": dev_exec,
    }
    job_json.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    try:
        proc = subprocess.run(
            [str(py), str(script), "--job", str(job_json)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise erro_provider_run(f"capture-anim: timeout de {timeout_s}s no extrator MediaPipe") from exc
    except OSError as exc:
        raise erro_ambiente(f"capture-anim: falha ao iniciar {py}: {exc}") from exc

    res: dict[str, Any] = {}
    if res_json.is_file():
        try:
            lido = json.loads(res_json.read_text(encoding="utf-8"))
            if isinstance(lido, dict):
                res = lido
        except (OSError, ValueError):
            res = {}
    return proc, res, out_tmp


def capturar_video(
    video: str | Path,
    saida: str | Path,
    *,
    extrator: str = "mediapipe",
    nome: str | None = None,
    fps: float | None = None,
    faixa_s: tuple[float, float] | list[float] | Sequence[float] | None = None,
    in_place: bool = True,
    loop: bool = False,
    suavizar: bool = True,
    device: str = "auto",
    run_id: str | None = None,
    esperar_gpu_lock: bool = False,
) -> dict[str, Any]:
    """Extrai ``forge3d/motion_clip@1`` de um video em subprocesso isolado (``~/.venvs/mocap``)."""
    validar_extrator_permitido(extrator)

    dev = str(device or "auto").strip().lower()
    if dev not in _DEVICES_VALIDOS:
        raise erro_spec(f"device invalido: {device!r} (esperado: auto, cpu ou gpu)", device=device)

    vid_raw = Path(str(video)).expanduser()
    out_raw = Path(str(saida)).expanduser()
    config.validar_caminho(vid_raw, campo="video")
    config.validar_caminho(out_raw, campo="saida")
    vid_p = config.normalizar(vid_raw)
    out_p = config.normalizar(out_raw)
    config.validar_caminho(vid_p, campo="video")
    config.validar_caminho(out_p, campo="saida")
    if not vid_p.is_file():
        raise erro_spec(f"video de entrada nao encontrado: {vid_p}", video=str(vid_p))

    fps_val: float | None = None
    if fps is not None:
        fps_val = float(fps)
        if not math.isfinite(fps_val) or fps_val <= 0.0:
            raise erro_spec(f"fps invalido: {fps!r} (deve ser > 0)", fps=fps)

    faixa_norm: list[float] | None = None
    if faixa_s is not None:
        if len(faixa_s) != 2:
            raise erro_spec("faixa_s exige exatamente 2 numeros [inicio_s, fim_s]")
        ini, fim = float(faixa_s[0]), float(faixa_s[1])
        if not (math.isfinite(ini) and math.isfinite(fim)) or ini < 0.0 or fim <= ini:
            raise erro_spec(f"faixa_s invalida: [{ini}, {fim}] (exige 0 <= inicio < fim)")
        faixa_norm = [ini, fim]

    py = venv_python()
    if py is None:
        raise erro_ambiente(
            "venv mocap ausente (~/.venvs/mocap); rode bash tools/setup_mocap_venv.sh",
            extrator=extrator,
        )
    modelo = modelo_landmarker()
    if not modelo.is_file() or modelo.stat().st_size == 0:
        raise erro_ambiente(
            f"modelo MediaPipe ausente/invalido em {modelo}; rode bash tools/setup_mocap_venv.sh",
            modelo=str(modelo),
        )
    script = _script_infer()
    if script is None:
        raise erro_ambiente("tools/mocap_extract_infer.py nao encontrado")

    job_base: dict[str, Any] = {
        "video": str(vid_p),
        "model": str(modelo),
        "nome": (str(nome).strip() if nome and str(nome).strip() else vid_p.stem),
        "fps": fps_val,
        "faixa_s": faixa_norm,
        "in_place": bool(in_place),
        "loop": bool(loop),
        "suavizar": bool(suavizar),
    }

    with tempfile.TemporaryDirectory(prefix="forge3d-mocap-") as td:
        td_p = Path(td)
        fallback_cpu = False
        if dev == "gpu":
            rid = run_id or f"mocap-{os.getpid()}"
            precisa_retry_cpu = False
            with locks.lock_gpu(rid, esperar=esperar_gpu_lock):
                proc, res, out_tmp = _executar_subprocesso(py, script, job_base, "gpu", td_p)
                falhou_gpu = proc.returncode != 0 or (bool(res) and not res.get("ok")) or not out_tmp.is_file()
                if falhou_gpu:
                    diag = f"{res.get('erro', '')}\n{proc.stderr or ''}\n{proc.stdout or ''}"
                    if _erro_indica_falha_gpu(diag):
                        precisa_retry_cpu = True
            if precisa_retry_cpu:
                fallback_cpu = True
                proc, res, out_tmp = _executar_subprocesso(py, script, job_base, "cpu", td_p)
        else:
            # I6: auto/cpu nunca retem gpu.lock
            proc, res, out_tmp = _executar_subprocesso(py, script, job_base, dev, td_p)

        if proc.returncode != 0 or (bool(res) and not res.get("ok")) or not out_tmp.is_file():
            err_msg = str(res.get("erro") or (proc.stderr or proc.stdout or "falha desconhecida").strip())
            raise erro_provider_run(
                f"extrator MediaPipe falhou (exit {proc.returncode}): {err_msg[-1500:]}",
                extrator=extrator,
                exit_code=proc.returncode,
            )

        try:
            clip = json.loads(out_tmp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise erro_provider_run(f"saida motion_clip ilegivel: {exc}") from exc

        motion_clip.validar_motion_clip(clip)
        prov = clip["proveniencia"]
        motion_clip.validar_licenca_animacao(prov["licenca"], extrator=prov.get("extrator"))
        motion_clip.salvar_motion_clip(clip, out_p)

    dev_usado = "cpu" if fallback_cpu else str(res.get("device_usado") or ("cpu" if dev != "gpu" else "gpu"))
    return {
        "ok": True,
        "saida": str(out_p),
        "bytes": out_p.stat().st_size,
        "extrator": str(clip["proveniencia"]["extrator"]),
        "device_usado": dev_usado,
        "fallback_cpu": bool(fallback_cpu or res.get("fallback_cpu", False)),
        "clip": clip,
        "nome": str(clip["nome"]),
        "fps": float(clip["fps"]),
        "frames": len(clip["frames"]),
        "duracao_s": float(clip["duracao_s"]),
        "in_place": bool(clip["in_place"]),
        "loop": bool(clip["loop"]),
        "confianca": clip["confianca"],
        "licenca": clip["proveniencia"]["licenca"],
    }
