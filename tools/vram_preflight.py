#!/usr/bin/env python3
"""CLI deterministica de preflight de VRAM para pesos locais ou HuggingFace."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from forge3d.vram_preflight import estimar_vram_caminho, estimar_vram_hf_repo  # noqa: E402


def _criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Estima VRAM necessaria para pesos .safetensors/.gguf antes de carregar/baixar."
    )
    origem = parser.add_mutually_exclusive_group(required=True)
    origem.add_argument("--path", help="Arquivo ou diretorio local contendo .safetensors/.gguf")
    origem.add_argument("--hf-repo", help="Repositorio HuggingFace (ex.: org/modelo)")
    parser.add_argument("--filter", dest="filtro", default=None, help="Filtro de nome para --hf-repo")
    parser.add_argument("--vram-mb", type=float, default=None, help="VRAM disponivel em MiB")
    parser.add_argument("--overhead", type=float, default=1.25, help="Fator multiplicador de overhead")
    parser.add_argument("--activations-mb", type=float, default=768.0, help="Reserva de ativacoes em MiB")
    parser.add_argument("--json", action="store_true", help="Imprime relatorio JSON completo")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _criar_parser()
    args = parser.parse_args(argv)
    if args.vram_mb is not None and args.vram_mb <= 0:
        print("erro: --vram-mb deve ser positivo", file=sys.stderr)
        return 2

    try:
        if args.path is not None:
            rel = estimar_vram_caminho(
                Path(args.path),
                vram_disponivel_mb=args.vram_mb,
                fator_overhead=args.overhead,
                ativacoes_mb=args.activations_mb,
            )
        else:
            rel = estimar_vram_hf_repo(
                args.hf_repo,
                vram_disponivel_mb=args.vram_mb,
                filtro_arquivo=args.filtro,
                fator_overhead=args.overhead,
                ativacoes_mb=args.activations_mb,
            )
    except (ValueError, OSError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rel, ensure_ascii=False))
    else:
        status = "CABE" if rel["cabe"] else "INSUFICIENTE"
        print(
            f"[{status}] {rel['alvo']}: weights={rel['weights_mb']} MiB, "
            f"est={rel['estimativa_vram_mb']} MiB, disp={rel['vram_disponivel_mb']} MiB "
            f"(folga={rel['folga_mb']} MiB)"
        )
    return 0 if rel["cabe"] else 6


if __name__ == "__main__":
    sys.exit(main())
