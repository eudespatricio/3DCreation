"""Concept text-to-image do Forge3D (roda DENTRO da venv de concept, nunca no nucleo).

Uso (o provider ``mesh`` monta esta linha quando o item nao tem ``origem``):

    <venv-concept>/bin/python tools/concept_infer.py \
        --prompt "..." --negative "..." --seed 20261110 \
        --saida staging/concept.png --resultado staging/concept.json \
        --modelo stable-diffusion-v1-5/stable-diffusion-v1-5

Canal: JSON em disco. Nada de parse de stdout (I9).

Modelo: Stable Diffusion 1.5 (CreativeML OpenRAIL-M), fp16, 512², ~2 GB de pesos.
Determinismo: D2 (seed fixa + versoes pinadas); nao e byte-identico entre drivers.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

_ALLOC_CONF_PADRAO = "expandable_segments:True,max_split_size_mb:512"
os.environ.setdefault("PYTORCH_ALLOC_CONF", _ALLOC_CONF_PADRAO)
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", _ALLOC_CONF_PADRAO)


def resolver_attention_slicing(
    modo: str, largura: int, altura: int, controlnet: str = ""
) -> bool:
    """Resolve ``attention_slicing``: em ``auto``, desativa em <=512x512 sem ControlNet para liberar SDPA."""
    norm = str(modo or "auto").strip().lower()
    if norm in ("on", "1", "true", "sim"):
        return True
    if norm in ("off", "0", "false", "nao"):
        return False
    if norm == "auto":
        return (int(largura) * int(altura) > 512 * 512) or bool(str(controlnet or "").strip())
    raise ValueError(f"--attention-slicing invalido: {modo!r} (use auto, on ou off)")


def _salvar(caminho: str, obj: dict) -> None:
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, sort_keys=True, indent=1)
        fh.write("\n")


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Forge3D concept (SD1.5) — canal JSON")
    p.add_argument("--prompt", required=True)
    p.add_argument("--negative", default="")
    p.add_argument("--seed", type=int, default=20261110)
    p.add_argument("--saida", required=True)
    p.add_argument("--resultado", required=True)
    p.add_argument("--modelo", default="stable-diffusion-v1-5/stable-diffusion-v1-5")
    p.add_argument("--largura", type=int, default=512)
    p.add_argument("--altura", type=int, default=512)
    p.add_argument("--passos", type=int, default=25)
    p.add_argument("--guidance", type=float, default=7.5)
    p.add_argument("--device", default="cuda")
    p.add_argument("--controlnet", default="")
    p.add_argument("--pose-imagem", default="")
    p.add_argument("--controlnet-scale", type=float, default=0.85)
    p.add_argument("--init-imagem", default="")
    p.add_argument("--strength", type=float, default=0.45)
    p.add_argument(
        "--attention-slicing",
        choices=("auto", "on", "off"),
        default=(os.environ.get("FORGE3D_CONCEPT_ATTENTION_SLICING", "auto").strip().lower() or "auto"),
    )
    return p.parse_args()


def _revisao_local(caminho: str) -> str:
    """Extrai o hash do snapshot HF do caminho local, quando existir."""
    if not caminho:
        return ""
    partes = Path(caminho).parts
    if "snapshots" in partes:
        i = partes.index("snapshots")
        if i + 1 < len(partes):
            return partes[i + 1]
    return Path(caminho).name


LIMITE_TOKENS_CLIP = 77


def truncar_prompt(
    tokenizer, texto: str, limite: int = LIMITE_TOKENS_CLIP
) -> tuple[str, int, int]:
    """Trunca o prompt no limite do CLIP: devolve (texto, tokens_antes, tokens_depois).

    O diffusers trunca em silencio; aqui o corte e explicito e volta no JSON (C11).
    """
    ids = list(tokenizer(texto, truncation=False, add_special_tokens=True)["input_ids"])
    antes = len(ids)
    if antes <= limite:
        return texto, antes, antes
    ids = ids[:limite]
    eos = getattr(tokenizer, "eos_token_id", None)
    if eos is not None:
        ids[-1] = eos
    novo = tokenizer.decode(ids, skip_special_tokens=True).strip()
    return novo, antes, len(ids)


def _carregar_com_fallback_fp16(loader, *args, avisos: list[str], label: str, **kwargs):
    try:
        return loader.from_pretrained(*args, variant="fp16", **kwargs)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        msg = f"{label}: fallback sem variant=fp16 ({type(exc).__name__}: {exc})"
        avisos.append(msg)
        print(f"[concept_infer] aviso {msg}", file=sys.stderr)
        return loader.from_pretrained(*args, **kwargs)


def main() -> int:
    args = _args()
    resultado: dict = {
        "ok": False,
        "modelo": args.modelo,
        "seed": args.seed,
        "prompt": args.prompt,
        "negative": args.negative,
        "largura": args.largura,
        "altura": args.altura,
        "passos": args.passos,
        "guidance": args.guidance,
    }
    if args.controlnet or args.pose_imagem:
        resultado["controlnet"] = args.controlnet
        resultado["pose_imagem"] = args.pose_imagem
        resultado["controlnet_scale"] = args.controlnet_scale
    if args.init_imagem:
        resultado["init_imagem"] = args.init_imagem
        resultado["strength"] = args.strength

    torch = None
    pipe = None
    controlnet = None
    try:
        import torch as _torch
        from diffusers import StableDiffusionPipeline

        torch = _torch
        if bool(args.controlnet) != bool(args.pose_imagem):
            raise ValueError("use --controlnet e --pose-imagem juntos")
        if args.init_imagem and not (0.0 < float(args.strength) <= 1.0):
            raise ValueError(f"--strength deve estar em (0.0, 1.0]: {args.strength}")

        if args.device.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError("CUDA indisponivel na venv de concept")
        dtype = torch.float16 if args.device.startswith("cuda") else torch.float32
        resultado["device"] = args.device
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
            torch.backends.cudnn.deterministic = True
            torch.backends.cudnn.benchmark = False
        torch.manual_seed(args.seed)

        pose_img = None
        if args.controlnet and args.pose_imagem:
            from PIL import Image

            pose_path = Path(args.pose_imagem)
            if not pose_path.is_file():
                raise FileNotFoundError(f"imagem de pose nao encontrada: {pose_path}")
            pose_img = Image.open(pose_path).convert("RGB")
            if pose_img.size != (args.largura, args.altura):
                pose_img = pose_img.resize(
                    (args.largura, args.altura), Image.Resampling.BILINEAR
                )

        init_img = None
        if args.init_imagem:
            from PIL import Image

            init_path = Path(args.init_imagem)
            if not init_path.is_file():
                raise FileNotFoundError(f"imagem inicial nao encontrada: {init_path}")
            raw_init = Image.open(init_path)
            if raw_init.mode in ("RGBA", "LA", "PA") or "transparency" in raw_init.info:
                fundo = Image.new("RGBA", raw_init.size, (128, 128, 128, 255))
                init_img = Image.alpha_composite(fundo, raw_init.convert("RGBA")).convert("RGB")
            else:
                init_img = raw_init.convert("RGB")
            if init_img.size != (args.largura, args.altura):
                init_img = init_img.resize(
                    (args.largura, args.altura), Image.Resampling.LANCZOS
                )

        avisos: list[str] = []
        t0 = time.monotonic()
        comuns = {
            "torch_dtype": dtype,
            "safety_checker": None,
            "requires_safety_checker": False,
        }
        if args.controlnet and init_img is not None:
            from diffusers import ControlNetModel, StableDiffusionControlNetImg2ImgPipeline

            modo = "controlnet_img2img"
            controlnet = _carregar_com_fallback_fp16(
                ControlNetModel, args.controlnet, avisos=avisos, label="controlnet", torch_dtype=dtype
            )
            pipe = _carregar_com_fallback_fp16(
                StableDiffusionControlNetImg2ImgPipeline,
                args.modelo,
                avisos=avisos,
                label="controlnet_img2img",
                controlnet=controlnet,
                **comuns,
            )
        elif args.controlnet:
            from diffusers import ControlNetModel, StableDiffusionControlNetPipeline

            modo = "controlnet_txt2img"
            controlnet = _carregar_com_fallback_fp16(
                ControlNetModel, args.controlnet, avisos=avisos, label="controlnet", torch_dtype=dtype
            )
            pipe = _carregar_com_fallback_fp16(
                StableDiffusionControlNetPipeline,
                args.modelo,
                avisos=avisos,
                label="controlnet_txt2img",
                controlnet=controlnet,
                **comuns,
            )
        elif init_img is not None:
            from diffusers import StableDiffusionImg2ImgPipeline

            modo = "img2img"
            pipe = _carregar_com_fallback_fp16(
                StableDiffusionImg2ImgPipeline, args.modelo, avisos=avisos, label="img2img", **comuns
            )
        else:
            modo = "txt2img"
            # no CPU os pesos fp16 sao carregados e convertidos para float32; evita baixar
            # uma segunda copia (~3,4 GB) so para o fallback
            pipe = _carregar_com_fallback_fp16(
                StableDiffusionPipeline, args.modelo, avisos=avisos, label="txt2img", **comuns
            )
        resultado["modo"] = modo

        pipe.set_progress_bar_config(disable=True)

        if args.device.startswith("cuda") and getattr(pipe, "vae", None) is not None:
            # Mantem VAE em float32 para evitar NaN / imagem preta sob fp16.
            pipe.vae.to(dtype=torch.float32)
            orig_decode = pipe.vae.decode
            orig_encode = getattr(pipe.vae, "encode", None)

            def _decode_fp32(z, *d_args, **d_kwargs):
                if hasattr(z, "to"):
                    z = z.to(dtype=torch.float32)
                return orig_decode(z, *d_args, **d_kwargs)

            pipe.vae.decode = _decode_fp32
            if orig_encode is not None:

                def _encode_fp32(x, *e_args, **e_kwargs):
                    alvo_dtype = getattr(x, "dtype", None)
                    if hasattr(x, "to"):
                        x = x.to(dtype=torch.float32)
                    out = orig_encode(x, *e_args, **e_kwargs)
                    if alvo_dtype is not None and hasattr(out, "latent_dist"):
                        ld = out.latent_dist
                        for attr in ("parameters", "mean", "std", "logvar", "var"):
                            val = getattr(ld, attr, None)
                            if hasattr(val, "to"):
                                setattr(ld, attr, val.to(dtype=alvo_dtype))
                    return out

                pipe.vae.encode = _encode_fp32

        usar_slicing = resolver_attention_slicing(
            args.attention_slicing, args.largura, args.altura, args.controlnet
        )
        resultado["attention_slicing"] = usar_slicing
        if usar_slicing and hasattr(pipe, "enable_attention_slicing"):
            pipe.enable_attention_slicing()
        if hasattr(pipe, "enable_vae_slicing"):
            pipe.enable_vae_slicing()

        use_offload = False
        if args.device.startswith("cuda") and hasattr(pipe, "enable_model_cpu_offload"):
            if args.controlnet:
                use_offload = True
            elif hasattr(torch.cuda, "mem_get_info"):
                try:
                    livre_bytes, _ = torch.cuda.mem_get_info()
                    use_offload = livre_bytes < 6500 * 1024 * 1024
                except (RuntimeError, OSError, AttributeError, TypeError, ValueError) as exc:
                    msg = f"cuda.mem_get_info indisponivel ({type(exc).__name__}: {exc}); cpu_offload desativado"
                    avisos.append(msg)
                    print(f"[concept_infer] aviso {msg}", file=sys.stderr)
                    use_offload = False
        if use_offload:
            try:
                pipe.enable_model_cpu_offload()
            except (ImportError, RuntimeError, ValueError, AttributeError) as exc:
                msg = f"enable_model_cpu_offload falhou ({type(exc).__name__}: {exc}); usando pipe.to({args.device})"
                avisos.append(msg)
                print(f"[concept_infer] aviso {msg}", file=sys.stderr)
                resultado["cpu_offload"] = False
                pipe.to(args.device)
        else:
            pipe.to(args.device)
        t_carregar = time.monotonic()

        prompt_efetivo, tokens_antes, tokens_depois = truncar_prompt(
            pipe.tokenizer, args.prompt
        )
        resultado["prompt"] = args.prompt
        resultado["prompt_efetivo"] = prompt_efetivo
        resultado["prompt_tokens"] = tokens_antes
        resultado["prompt_tokens_efetivo"] = tokens_depois
        resultado["prompt_truncado"] = tokens_antes > tokens_depois

        gerador = torch.Generator(device=args.device).manual_seed(args.seed)
        chamada_kwargs: dict = {
            "prompt": prompt_efetivo,
            "negative_prompt": args.negative or None,
            "num_inference_steps": args.passos,
            "guidance_scale": args.guidance,
            "generator": gerador,
        }
        if init_img is not None and pose_img is not None:
            chamada_kwargs["image"] = init_img
            chamada_kwargs["control_image"] = pose_img
            chamada_kwargs["strength"] = float(args.strength)
            chamada_kwargs["controlnet_conditioning_scale"] = args.controlnet_scale
            chamada_kwargs["width"] = args.largura
            chamada_kwargs["height"] = args.altura
        elif init_img is not None:
            chamada_kwargs["image"] = init_img
            chamada_kwargs["strength"] = float(args.strength)
        else:
            chamada_kwargs["width"] = args.largura
            chamada_kwargs["height"] = args.altura
            if pose_img is not None:
                chamada_kwargs["image"] = pose_img
                chamada_kwargs["controlnet_conditioning_scale"] = args.controlnet_scale
        imagem = pipe(**chamada_kwargs).images[0]
        t_gerar = time.monotonic()

        saida = Path(args.saida)
        saida.parent.mkdir(parents=True, exist_ok=True)
        imagem.save(saida)
        t_salvar = time.monotonic()

        resultado.update(
            {
                "ok": True,
                "png": str(saida),
                "png_bytes": saida.stat().st_size,
                "png_sha256": "sha256:"
                + hashlib.sha256(saida.read_bytes()).hexdigest(),
                "revisao": _revisao_local(
                    getattr(getattr(getattr(pipe, "unet", None), "config", None), "_name_or_path", "")
                ),
                "tempos_s": {
                    "carregar": round(t_carregar - t0, 3),
                    "gerar": round(t_gerar - t_carregar, 3),
                    "salvar": round(t_salvar - t_gerar, 3),
                    "total": round(t_salvar - t0, 3),
                },
            }
        )
        if avisos:
            resultado["avisos"] = avisos
        if torch.cuda.is_available():
            resultado["vram_pico_mb"] = round(
                torch.cuda.max_memory_allocated() / (1024**2), 1
            )
            resultado["vram_reservada_mb"] = round(
                torch.cuda.max_memory_reserved() / (1024**2), 1
            )
        return 0
    except Exception as exc:  # noqa: BLE001 - erro vira arquivo, nao stdout
        resultado.update(
            {
                "ok": False,
                "erro": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=10),
            }
        )
        return 1
    finally:
        if pipe is not None:
            del pipe
        if controlnet is not None:
            del controlnet
        gc.collect()
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
        _salvar(args.resultado, resultado)


if __name__ == "__main__":
    raise SystemExit(main())
