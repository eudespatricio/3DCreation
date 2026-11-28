#!/usr/bin/env python3
"""Wrapper JSON-em-disco (I9) para executar ``sd-cli`` (stable-diffusion.cpp / Z-Image-Turbo)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any


def _salvar(caminho: Path, obj: dict[str, Any]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(obj, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Forge3D concept sd.cpp / Z-Image-Turbo (canal JSON I9)")
    p.add_argument("--sd-cli", required=True)
    p.add_argument("--diffusion-model", required=True)
    p.add_argument("--vae", required=True)
    p.add_argument("--llm", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--negative", default="")
    p.add_argument("--seed", type=int, default=20261110)
    p.add_argument("--largura", type=int, default=512)
    p.add_argument("--altura", type=int, default=512)
    p.add_argument("--passos", type=int, default=8)
    p.add_argument("--cfg-scale", type=float, default=1.0)
    p.add_argument("--saida", required=True)
    p.add_argument("--resultado", required=True)
    p.add_argument("--no-offload-cpu", action="store_true")
    p.add_argument("--no-diffusion-fa", action="store_true")
    return p


def _validar(args: argparse.Namespace) -> tuple[Path, Path, Path, Path]:
    sd_cli = Path(args.sd_cli).expanduser()
    diff = Path(args.diffusion_model).expanduser()
    vae = Path(args.vae).expanduser()
    llm = Path(args.llm).expanduser()
    for rotulo, p in (("sd-cli", sd_cli), ("diffusion-model", diff), ("vae", vae), ("llm", llm)):
        if not p.is_file():
            raise FileNotFoundError(f"{rotulo} ausente em {p}")
    if args.largura < 64 or args.altura < 64:
        raise ValueError(f"resolucao invalida: {args.largura}x{args.altura}")
    if args.passos < 1:
        raise ValueError(f"--passos deve ser >= 1: {args.passos}")
    return sd_cli, diff, vae, llm


def main(argv: list[str] | None = None) -> int:
    args = _construir_parser().parse_args(argv)
    resultado_path = Path(args.resultado).expanduser()
    saida_png = Path(args.saida).expanduser()
    resultado: dict[str, Any] = {
        "ok": False,
        "seed": args.seed,
        "largura": args.largura,
        "altura": args.altura,
        "passos": args.passos,
        "cfg_scale": args.cfg_scale,
    }
    try:
        sd_cli, diff, vae, llm = _validar(args)
        saida_png.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(sd_cli),
            "--diffusion-model", str(diff),
            "--vae", str(vae),
            "--llm", str(llm),
            "--cfg-scale", str(args.cfg_scale),
            "--steps", str(args.passos),
            "-W", str(args.largura),
            "-H", str(args.altura),
            "-s", str(args.seed),
            "-p", args.prompt,
            "-o", str(saida_png),
        ]
        if args.negative:
            cmd.extend(["-n", args.negative])
        if not args.no_offload_cpu:
            cmd.append("--offload-to-cpu")
        if not args.no_diffusion_fa:
            cmd.append("--diffusion-fa")

        t0 = time.monotonic()
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=600)
        dt = round(time.monotonic() - t0, 3)
        if proc.returncode != 0 or not saida_png.is_file() or saida_png.stat().st_size == 0:
            raise RuntimeError(
                f"sd-cli falhou (exit {proc.returncode}): {(proc.stderr or proc.stdout or '')[-1500:]}"
            )
        resultado.update({
            "ok": True,
            "png": str(saida_png),
            "png_bytes": int(saida_png.stat().st_size),
            "tempos_s": {"total": dt},
        })
        return 0
    except (ValueError, FileNotFoundError, OSError) as exc:
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[concept_sdcpp_infer] erro de validacao: {msg}\n")
        return 2
    except Exception as exc:  # noqa: BLE001 - erro vira JSON em disco e stderr, nunca stdout
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[concept_sdcpp_infer] falha na inferencia: {msg}\n")
        return 1
    finally:
        _salvar(resultado_path, resultado)


if __name__ == "__main__":
    raise SystemExit(main())
