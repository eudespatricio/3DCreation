"""Trellis2 cli."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
from typing import Any
import trellis2_sdnq as _sdnq


def _dir_padrao_trellis2() -> Path:
    env = os.environ.get("FORGE3D_TRELLIS2_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "forge3d" / "trellis2"


def _default_models_dir() -> str:
    env = os.environ.get("FORGE3D_TRELLIS2_MODELS", "").strip()
    return env or str(_dir_padrao_trellis2() / "models")


def _default_repo_dir() -> str:
    env = os.environ.get("FORGE3D_TRELLIS2_REPO", "").strip()
    return env or str(_dir_padrao_trellis2() / "repo")


def _salvar_json(caminho: Path, dados: dict[str, Any]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8") as fh:
        json.dump(dados, fh, sort_keys=True, indent=1)
        fh.write("\n")


def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Forge3D i23d local (TRELLIS.2-4B MIT) — canal JSON")
    p.add_argument("--imagem", required=True, help="Caminho da imagem de entrada")
    p.add_argument("--saida-dir", required=True, help="Diretorio de saida (modelo.glb)")
    p.add_argument("--resultado", required=True, help="Arquivo JSON de resultado")
    p.add_argument("--models-dir", default=_default_models_dir(), help="Diretorio raiz dos pesos TRELLIS.2")
    p.add_argument("--repo-dir", default=_default_repo_dir(), help="Diretorio do pacote trellis2_gguf")
    p.add_argument("--modelo", default="microsoft/TRELLIS.2-4B", help="Identificador MIT do modelo")
    p.add_argument("--seed", type=int, default=1, help="Seed deterministica")
    p.add_argument("--quant", choices=("BF16", "Q8_0", "Q4_K_M"), default="BF16", help="Precisao dos DiTs")
    p.add_argument("--pipeline-type", choices=("512", "1024_cascade", "1024_cascade_chunked"), default="512", help="Modo de resolucao")
    p.add_argument("--steps", type=int, default=25, help="Passos do sampler")
    p.add_argument("--shape-guidance", type=float, default=7.5, help="CFG da geometria")
    p.add_argument("--tex-guidance", type=float, default=3.0, help="CFG da textura")
    p.add_argument("--max-tokens", type=int, default=49152, help="Teto de tokens esparsos")
    p.add_argument("--texture-size", type=int, default=2048, help="Resolucao da textura o_voxel")
    p.add_argument("--decimation-target", type=int, default=80000, help="Alvo de faces do o_voxel.to_glb")
    p.add_argument("--remesh-project", type=float, default=0.9, help="Proporcao de projecao do remesh [0, 1]")
    p.add_argument(
        "--to-glb-timeout-s", type=float, default=float(os.environ.get("FORGE3D_TRELLIS2_TO_GLB_TIMEOUT_S", "240") or "240"),
        help="Timeout em segundos para o_voxel.postprocess.to_glb (<=0 desativa)",
    )
    p.add_argument("--no-remesh", action="store_true", help="Desativa remesh no o_voxel.to_glb")
    p.add_argument("--tiled-tex", action="store_true", help="Ativa decoder de textura em tiles")
    p.add_argument("--ss-steps", type=int, default=None)
    p.add_argument("--shape-steps", type=int, default=None)
    p.add_argument("--tex-steps", type=int, default=None)
    p.add_argument("--step-cache", default=None)
    p.add_argument("--step-cache-thresh", type=float, default=None)
    p.add_argument("--compile", default=None)
    p.add_argument("--imagem-back", default="", help="Vista traseira opcional para run_multiview")
    p.add_argument("--front-axis", choices=("z", "x", "y", "-z", "-x", "-y"), default="z", help="Eixo frontal no blending multiview (z/x)")
    p.add_argument("--blend-temperature", type=float, default=2.0, help="Temperatura softmax do blending multiview")
    return p


def _tem_alfa_transparente(imagem_pil: Any) -> bool:
    tem_alfa = imagem_pil.mode in ("RGBA", "LA", "PA") or "transparency" in imagem_pil.info
    if not tem_alfa:
        return False
    alfa = imagem_pil.convert("RGBA").getchannel("A")
    hist = alfa.histogram()
    total = sum(hist) or 1
    return (sum(hist[:250]) / total) >= 0.01


def _validar_parametros(args: argparse.Namespace) -> tuple[Path, Path, Path, Any]:
    from PIL import Image

    imagem_path = Path(args.imagem).expanduser()
    if not imagem_path.is_file():
        raise FileNotFoundError(f"imagem de entrada inexistente: {imagem_path}")
    with Image.open(imagem_path) as im:
        im.load()
        img_copia = im.copy()

    if args.seed < 0:
        raise ValueError(f"--seed deve ser >= 0: {args.seed}")
    if not (1 <= args.steps <= 200):
        raise ValueError(f"--steps fora do intervalo [1, 200]: {args.steps}")
    if args.shape_guidance <= 0.0:
        raise ValueError(f"--shape-guidance deve ser > 0: {args.shape_guidance}")
    if args.tex_guidance < 0.0:
        raise ValueError(f"--tex-guidance deve ser >= 0: {args.tex_guidance}")
    if args.max_tokens < 1024:
        raise ValueError(f"--max-tokens deve ser >= 1024: {args.max_tokens}")
    if not (256 <= args.texture_size <= 4096):
        raise ValueError(f"--texture-size fora do intervalo [256, 4096]: {args.texture_size}")
    if not (8000 <= args.decimation_target <= 300000):
        raise ValueError(f"--decimation-target fora do intervalo [8000, 300000]: {args.decimation_target}")
    if not (0.0 <= args.remesh_project <= 1.0):
        raise ValueError(f"--remesh-project fora do intervalo [0.0, 1.0]: {args.remesh_project}")
    if not math.isfinite(args.to_glb_timeout_s) or args.to_glb_timeout_s < 0.0:
        raise ValueError(f"--to-glb-timeout-s deve ser >= 0: {args.to_glb_timeout_s}")
    bt = float(getattr(args, "blend_temperature", 2.0))
    if not math.isfinite(bt) or bt <= 0.0:
        raise ValueError(f"--blend-temperature deve ser > 0: {bt}")
    _sdnq.resolver_modo_sdnq(os.environ.get("FORGE3D_TRELLIS2_SDNQ"))

    models_dir = Path(args.models_dir).expanduser().resolve()
    repo_dir = Path(args.repo_dir).expanduser().resolve()
    if not (models_dir / "Trellis2").is_dir():
        raise FileNotFoundError(f"diretorio de modelos Trellis2 ausente em {models_dir / 'Trellis2'}")
    if not (repo_dir / "trellis2_gguf").is_dir():
        raise FileNotFoundError(f"pacote trellis2_gguf ausente em {repo_dir}")
    return imagem_path, models_dir, repo_dir, img_copia
