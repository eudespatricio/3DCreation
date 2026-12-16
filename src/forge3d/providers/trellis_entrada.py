"""Trellis entrada."""

from __future__ import annotations

import importlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from .. import paths
from . import mesh_diag as _diag


def _carregar_cutout_clean(pg_script: Path | None = None) -> Any:
    """Carrega ``tools/cutout_clean.py`` sem acoplar ``src/`` ao layout do repositorio."""
    candidatos: list[Path] = []
    if pg_script is not None:
        candidatos.append(pg_script.parent / "cutout_clean.py")
    candidatos.extend([
        paths.raiz_dados() / "tools" / "cutout_clean.py",
        Path(__file__).resolve().parents[3] / "tools" / "cutout_clean.py",
    ])
    caminho = next((c for c in candidatos if c.is_file()), None)
    if caminho is None:
        raise FileNotFoundError(f"cutout_clean.py ausente ({candidatos[0]})")
    spec = importlib.util.spec_from_file_location("forge3d_cutout_clean", caminho)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"falha ao carregar {caminho}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _recorte_emergencia_pil_em_disco(
    imagem: Path,
    rgba_destino: Path,
    json_destino: Path,
    pg_script: Path,
    label: str,
    motivo: str,
) -> Path:
    """Fallback em processo zero-ONNX para garantir RGBA valido quando subprocesso de recorte falha."""
    from PIL import Image

    cc = _carregar_cutout_clean(pg_script)
    with Image.open(imagem) as im:
        recorte = cc.recorte_estudio_emergencia_pil(im.convert("RGBA"))
    rgba_destino.parent.mkdir(parents=True, exist_ok=True)
    recorte.save(rgba_destino, format="PNG")
    alfa_bytes = recorte.getchannel("A").tobytes()
    total = max(len(alfa_bytes), 1)
    opacos = sum(1 for a in alfa_bytes if a >= 160)
    json_destino.parent.mkdir(parents=True, exist_ok=True)
    json_destino.write_text(
        json.dumps(
            {
                "ok": True,
                "acao": "decompor",
                "imagem": str(rgba_destino),
                "origem": str(imagem),
                "largura": recorte.width,
                "altura": recorte.height,
                "area_fg": round(opacos / total, 4),
                "metodo": "emergencia_pil_pos_falha",
                "motivo_falha": motivo,
                "bbox_guard_ativado": False,
            },
            sort_keys=True,
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    sys.stderr.write(
        f"[mesh_trellis] aviso recorte 2D {label} falhou ({motivo}); "
        f"aplicado recorte_estudio_emergencia_pil -> {rgba_destino.name}\n"
    )
    return rgba_destino


def _rgba_tem_fg(caminho: Path) -> bool:
    from PIL import Image

    try:
        with Image.open(caminho) as im:
            alphas = im.convert("RGBA").getchannel("A").tobytes()
            return bool(alphas) and max(alphas) >= 24
    except (OSError, ValueError):
        return False


def _recortar_rgba_se_opaco(
    imagem: Path, rgba_destino: Path, json_destino: Path, env: dict[str, str], label: str,
) -> Path | None:
    if _diag.facade_attr("_alfa_util", _diag._alfa_util)(imagem)[0]:
        if imagem.resolve() != rgba_destino.resolve():
            shutil.copyfile(imagem, rgba_destino)
        return rgba_destino

    pg_script = _diag.facade_attr("script_pose_guard", _diag.script_pose_guard)()
    py_img = _diag.facade_attr("_python_imagem", _diag._python_imagem)()
    if not py_img.is_file():
        py_img = Path(sys.executable)
    motivo_falha = f"pose_guard.py ausente ({pg_script})"
    if pg_script.is_file():
        try:
            proc = _diag.subproc_run(
                [str(py_img), str(pg_script), "--acao", "decompor", "--imagem", str(imagem), "--saida-png", str(rgba_destino), "--resultado", str(json_destino)],
                capture_output=True, text=True, timeout=_diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S), env=env,
            )
            if proc.returncode == 0 and rgba_destino.is_file():
                if _rgba_tem_fg(rgba_destino):
                    return rgba_destino
                rgba_destino.unlink(missing_ok=True)
                sys.stderr.write(f"[mesh_trellis] aviso recorte 2D {label} zerou silhueta; mantendo imagem opaca\n")
                return None
            motivo_falha = f"exit {proc.returncode}"
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            motivo_falha = f"{type(exc).__name__}: {exc}"
    cand = _recorte_emergencia_pil_em_disco(imagem, rgba_destino, json_destino, pg_script, label, motivo_falha)
    if cand.is_file() and not _rgba_tem_fg(cand):
        cand.unlink(missing_ok=True)
        return None
    return cand


def _preparar_inputs_locais(imagem: Path, destino: Path, env: dict[str, str]) -> tuple[Path, Path | None]:
    input_png = destino / "input.png"
    if imagem.resolve() != input_png.resolve():
        shutil.copyfile(imagem, input_png)
    input_rgba = _recortar_rgba_se_opaco(
        imagem, destino / "input_rgba.png", destino / "cutout_front_resultado.json", env, "input"
    )
    return input_png, input_rgba


def _preparar_back_local(
    imagem_back: Path | None, destino: Path, env: dict[str, str], mvb_mode: str,
) -> Path | None:
    if imagem_back is None or mvb_mode == "off":
        return None
    back_path = Path(imagem_back).expanduser()
    if not back_path.is_file():
        return None
    back_rgba = _recortar_rgba_se_opaco(
        back_path, destino / "input_back_rgba.png", destino / "cutout_back_resultado.json", env, "back"
    )
    if back_rgba is not None and back_rgba.is_file():
        return back_rgba
    input_back = destino / "input_back.png"
    if back_path.resolve() != input_back.resolve():
        shutil.copyfile(back_path, input_back)
    return input_back
