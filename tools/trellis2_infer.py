#!/usr/bin/env python3
"""Inferencia image-to-3D local com TRELLIS.2-4B em subprocesso isolado (MIT, I9, D29)."""

from __future__ import annotations

import argparse
import gc
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

# Salvaguardas obrigatorias antes de importar torch/cv2 em GPU 6 GB
_ALLOC_CONF_PADRAO = "expandable_segments:True,max_split_size_mb:512"
os.environ.setdefault("PYTORCH_ALLOC_CONF", _ALLOC_CONF_PADRAO)
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", _ALLOC_CONF_PADRAO)
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
os.environ.setdefault("ATTN_BACKEND", "flash_attn")

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import trellis2_optim as _optim  # noqa: E402
import trellis2_sdnq as _sdnq  # noqa: E402

_LOAD_TRIM_METODOS = (
    "load_image_cond_model",
    "load_sparse_structure_model",
    "load_shape_slat_flow_model_512",
    "load_shape_slat_flow_model_1024",
    "load_tex_slat_flow_model_512",
    "load_tex_slat_flow_model_1024",
)



if __package__:
    from .trellis2_cli import (  # noqa: F401
        _dir_padrao_trellis2,
        _default_models_dir,
        _default_repo_dir,
        _salvar_json,
        _construir_parser,
        _tem_alfa_transparente,
        _validar_parametros,
    )
    from .trellis2_multiview import (  # noqa: F401
        _instalar_shims_comfy,
        _aplicar_patch_ggml,
        _eixos_multiview_coords,
        _calcular_pesos_multiview_sparse,
        _calcular_pesos_multiview_dense,
        _aplicar_patch_multiview_eixo,
    )
    from .trellis2_export import (  # noqa: F401
        _copiar_se_diferente,
        _contar_faces_glb,
        _chamar_com_sigalrm,
        _dilatar_inpaint_torch,
        _dilatar_inpaint_cpu_fallback,
        _dilatar_inpaint_seguro,
        _executar_to_glb_seguro,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from trellis2_cli import (  # noqa: F401
        _dir_padrao_trellis2,
        _default_models_dir,
        _default_repo_dir,
        _salvar_json,
        _construir_parser,
        _tem_alfa_transparente,
        _validar_parametros,
    )
    from trellis2_multiview import (  # noqa: F401
        _instalar_shims_comfy,
        _aplicar_patch_ggml,
        _eixos_multiview_coords,
        _calcular_pesos_multiview_sparse,
        _calcular_pesos_multiview_dense,
        _aplicar_patch_multiview_eixo,
    )
    from trellis2_export import (  # noqa: F401
        _copiar_se_diferente,
        _contar_faces_glb,
        _chamar_com_sigalrm,
        _dilatar_inpaint_torch,
        _dilatar_inpaint_cpu_fallback,
        _dilatar_inpaint_seguro,
        _executar_to_glb_seguro,
    )

def _instalar_hooks_load_trim(
    pipe: Any, torch_mod: Any
) -> dict[str, tuple[tuple[bool, str, Any], Any]]:
    """Envolve ``pipe.load_*`` sem ciclos para executar ``gc.collect()`` + ``empty_cache()`` apos cada carga."""
    hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
    pipe_ref = _optim._fazer_ref(pipe)
    for nome in _LOAD_TRIM_METODOS:
        orig = getattr(pipe, nome, None)
        if not callable(orig) or getattr(orig, "_forge3d_load_trim", False):
            continue
        orig_spec = _optim._capturar_attr_original(pipe, nome)
        _, modo, alvo = orig_spec

        def _make_load(m_modo: str, m_alvo: Any, l_nome: str = nome) -> Any:
            def _wrapped_load(*args: Any, **kwargs: Any) -> Any:
                p = pipe_ref()
                if p is None:
                    raise ReferenceError(f"pipeline ja coletado durante {l_nome}")
                try:
                    return _optim._invocar_attr_capturado(p, m_modo, m_alvo, args, kwargs)
                finally:
                    gc.collect()
                    cuda = getattr(torch_mod, "cuda", None) if torch_mod is not None else None
                    empty_fn = getattr(cuda, "empty_cache", None) if cuda is not None else None
                    if cuda is not None and callable(getattr(cuda, "is_available", None)) and cuda.is_available() and callable(empty_fn):
                        empty_fn()

            _wrapped_load._forge3d_load_trim = True  # type: ignore[attr-defined]
            return _wrapped_load

        wrapper = _make_load(modo, alvo)
        try:
            setattr(pipe, nome, wrapper)
            hooks[nome] = (orig_spec, wrapper)
        except (AttributeError, TypeError) as exc:
            sys.stderr.write(f"[trellis2_infer] aviso hook load_trim {nome}: {exc}\n")
    return hooks


def _abrir_imagem_back(args: argparse.Namespace) -> Any:
    raw = str(getattr(args, "imagem_back", "") or "").strip()
    if not raw:
        return None
    back_path = Path(raw).expanduser()
    if not back_path.is_file():
        return None
    from PIL import Image

    with Image.open(back_path) as im:
        im.load()
        return im.convert("RGBA")


def _garantir_rgba_sem_rembg(pipe: Any, img: Any) -> Any:
    """Garante RGBA com alfa util antes de ``preprocess_image`` quando ``pipe.rembg_model is None``."""
    if img is None:
        return img
    precisa = img.mode != "RGBA" and getattr(pipe, "rembg_model", None) is None
    if not precisa and hasattr(pipe, "rembg_model") and pipe.rembg_model is None:
        precisa = not _tem_alfa_transparente(img)
    if not precisa:
        return img
    from cutout_clean import recorte_estudio_emergencia_pil

    sys.stderr.write("[trellis2_infer] aviso imagem sem alfa com pipe.rembg_model=None; aplicando recorte_estudio_emergencia_pil\n")
    return recorte_estudio_emergencia_pil(img)


def _executar_pipe_inferencia(
    pipe: Any,
    img_front: Any,
    args: argparse.Namespace,
    img_back: Any = None,
    *,
    ss_steps: int | None = None,
    shape_steps: int | None = None,
    tex_steps: int | None = None,
) -> Any:
    """Executa ``pipe.run_multiview(front, back)`` quando ``img_back`` esta presente, ou ``pipe.run``."""
    base_steps = int(getattr(args, "steps", 25) or 25)
    ss_raw = ss_steps if ss_steps is not None else getattr(args, "ss_steps", None)
    sh_raw = shape_steps if shape_steps is not None else getattr(args, "shape_steps", None)
    tx_raw = tex_steps if tex_steps is not None else getattr(args, "tex_steps", None)
    ss_s = int(ss_raw if ss_raw is not None else base_steps)
    sh_s = int(sh_raw if sh_raw is not None else base_steps)
    tx_s = int(tx_raw if tx_raw is not None else base_steps)
    img_front = _garantir_rgba_sem_rembg(pipe, img_front)
    if img_back is not None:
        img_back = _garantir_rgba_sem_rembg(pipe, img_back)
        img_f = pipe.preprocess_image(img_front)
        img_b = pipe.preprocess_image(img_back)
        return pipe.run_multiview(
            front=img_f,
            back=img_b,
            seed=args.seed,
            pipeline_type=args.pipeline_type,
            sparse_structure_sampler_params={"steps": ss_s},
            shape_slat_sampler_params={"steps": sh_s, "guidance_strength": args.shape_guidance},
            tex_slat_sampler_params={"steps": tx_s, "guidance_strength": args.tex_guidance},
            max_num_tokens=args.max_tokens,
            sparse_structure_resolution=32,
            use_tiled=True,
            generate_texture_slat=True,
            front_axis=getattr(args, "front_axis", "z") or "z",
            blend_temperature=float(getattr(args, "blend_temperature", 2.0)),
        )
    return pipe.run(
        image=img_front,
        seed=args.seed,
        preprocess_image=True,
        pipeline_type=args.pipeline_type,
        sparse_structure_sampler_params={"steps": ss_s},
        shape_slat_sampler_params={"steps": sh_s, "guidance_strength": args.shape_guidance},
        tex_slat_sampler_params={"steps": tx_s, "guidance_strength": args.tex_guidance},
        max_num_tokens=args.max_tokens,
        sparse_structure_resolution=32,
        use_tiled=True,
        generate_texture_slat=True,
    )


def _executar_inferencia(
    args: argparse.Namespace,
    imagem_path: Path,
    img_pil: Any,
    models_dir: Path,
    repo_dir: Path,
    saida_dir: Path,
    resultado: dict[str, Any],
) -> None:
    from trellis_runtime import validar
    validar(repo_dir)
    if args.pipeline_type == "1024_cascade_chunked":
        import trellis2_chunked_1024 as _chunked

        saida_dir.mkdir(parents=True, exist_ok=True)
        _copiar_se_diferente(imagem_path, saida_dir / "input.png")
        if _tem_alfa_transparente(img_pil):
            _copiar_se_diferente(imagem_path, saida_dir / "input_rgba.png")
        destino_glb = saida_dir / "modelo.glb"
        res_c = _chunked.executar_chunked_1024(
            imagem_path,
            destino_glb,
            models_dir=models_dir,
            repo_dir=repo_dir,
            run_dir=saida_dir / "_chunked_1024_work",
            seed=int(args.seed),
            max_tokens=int(min(args.max_tokens, 20000)),
            decimation_target=int(args.decimation_target),
            quant=args.quant, texture_size=int(args.texture_size),
            keep_intermediates=False,
        )
        resultado.update(
            {
                "ok": True,
                "arquivo": "modelo.glb",
                "glb": str(destino_glb),
                "glb_bytes": int(res_c.get("glb_bytes") or destino_glb.stat().st_size),
                "faces": int(res_c.get("faces") or 0),
                "texture_size": int(res_c.get("texture_size") or args.texture_size),
                "multiview_back": False,
                "vram_pico_mb": float(res_c.get("peak_vram_mib") or 0.0),
                "tempos_s": {"total": float(res_c.get("total_wall_s") or 0.0)},
                "chunked_1024": res_c,
            }
        )
        return

    import torch

    resultado["torch"] = torch.__version__
    resultado["cuda_disponivel"] = bool(torch.cuda.is_available())
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA indisponivel na venv de TRELLIS.2")
    reset_stats = getattr(torch.cuda, "reset_peak_memory_stats", None)
    if callable(reset_stats):
        reset_stats()

    import cumesh
    import o_voxel

    _instalar_shims_comfy(models_dir, repo_dir)
    from trellis2_gguf.pipelines import Trellis2ImageTo3DPipeline, samplers as t2_samplers
    from trellis2_gguf.utils import gguf_utils

    _aplicar_patch_ggml(gguf_utils, torch)
    mv_patch_ok = _aplicar_patch_multiview_eixo(t2_samplers, torch)
    attn_meta = _optim.aplicar_attn_backend(os.environ.get("ATTN_BACKEND", "flash_attn"))
    flex_algo = _optim.aplicar_flex_gemm_algo(args.pipeline_type)
    ss_steps = int(args.ss_steps or os.environ.get("FORGE3D_TRELLIS2_SS_STEPS") or args.steps)
    shape_steps = int(args.shape_steps or os.environ.get("FORGE3D_TRELLIS2_SHAPE_STEPS") or args.steps)
    tex_steps = int(args.tex_steps or os.environ.get("FORGE3D_TRELLIS2_TEX_STEPS") or args.steps)
    sc_mode = (args.step_cache or os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE") or "none").strip().lower()
    sc_thresh = float(args.step_cache_thresh or os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_THRESH") or "0.12")
    comp_mode = (args.compile or os.environ.get("FORGE3D_TRELLIS2_COMPILE") or "0").strip().lower()
    sdnq_mode = _sdnq.resolver_modo_sdnq(os.environ.get("FORGE3D_TRELLIS2_SDNQ"))
    sdnq_dir = _sdnq.resolver_sdnq_dir(models_dir)
    usar_sdnq_hybrid = (
        args.quant == "BF16"
        and args.pipeline_type == "512"
        and (sdnq_mode == "hybrid" or (sdnq_mode == "auto" and _sdnq.sdnq_ckpts_prontos(sdnq_dir)))
    )
    if usar_sdnq_hybrid and comp_mode not in ("0", "off", "false"):
        sys.stderr.write(f"[trellis2_infer] info SDNQ hybrid ativo; forcando compile='0' (era {comp_mode!r})\n")
        comp_mode = "0"
    loader_meta = _sdnq.instalar_single_load_fixed(
        torch, models_dir, sdnq_hybrid=usar_sdnq_hybrid, sdnq_dir=sdnq_dir
    )
    defer_ss_ok = _optim.instalar_defer_ss_load(Trellis2ImageTo3DPipeline)
    cu_cache_meta = _optim.instalar_cu_seqlens_cache()

    saida_dir.mkdir(parents=True, exist_ok=True)
    _copiar_se_diferente(imagem_path, saida_dir / "input.png")
    if _tem_alfa_transparente(img_pil):
        _copiar_se_diferente(imagem_path, saida_dir / "input_rgba.png")

    pipe = None
    profiler = None
    step_ctrl = None
    mesh_out = None
    glb_obj = None
    img_back = None
    load_trim_hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
    try:
        img_back = _abrir_imagem_back(args)
        t0 = time.monotonic()
        is_bf16 = args.quant == "BF16"
        pipe = Trellis2ImageTo3DPipeline.from_pretrained(
            str(models_dir / "Trellis2"),
            keep_models_loaded=False,
            enable_gguf=not is_bf16,
            gguf_quant="Q8_0" if is_bf16 else args.quant,
            precision=None,
        )
        pipe.low_vram = True
        pipe.cuda()
        pipe.use_tiled_decoder_for_texture = bool(args.tiled_tex)
        profiler = _optim.instalar_profiler_estagios(pipe)
        compile_meta = _optim.aplicar_torch_compile(pipe, comp_mode, torch)
        step_ctrl = _optim.instalar_step_cache(pipe, mode=sc_mode, thresh=sc_thresh, torch_mod=torch)
        step_ctrl.reset({"ss": ss_steps, "shape_slat": shape_steps, "tex_slat": tex_steps})
        load_trim_hooks = _instalar_hooks_load_trim(pipe, torch)
        t_carga = time.monotonic()

        meshes = _executar_pipe_inferencia(
            pipe, img_pil, args, img_back=img_back,
            ss_steps=ss_steps, shape_steps=shape_steps, tex_steps=tex_steps,
        )
        t_inf = time.monotonic()
        mesh_out = meshes[0]

        pipe.move_all_to_cpu()
        gc.collect()
        if callable(getattr(torch.cuda, "empty_cache", None)):
            torch.cuda.empty_cache()

        glb_obj, to_glb_meta = _executar_to_glb_seguro(
            o_voxel,
            cumesh,
            mesh_out,
            decimation_target=args.decimation_target,
            texture_size=args.texture_size,
            remesh=not args.no_remesh,
            remesh_project=args.remesh_project,
            timeout_s=args.to_glb_timeout_s,
        )
        destino_glb = saida_dir / "modelo.glb"
        glb_obj.export(str(destino_glb))
        t_glb = time.monotonic()

        mv_meta: dict[str, Any] = (
            {
                "multiview_back": True,
                "multiview_eixo_patch": mv_patch_ok,
                "front_axis": getattr(args, "front_axis", "z") or "z",
                "vistas_usadas": ["front", "back"],
            }
            if img_back is not None
            else {"multiview_back": False}
        )
        resultado.update(
            {
                "ok": True,
                "arquivo": "modelo.glb",
                "glb": str(destino_glb),
                "glb_bytes": int(destino_glb.stat().st_size),
                "faces": _contar_faces_glb(glb_obj),
                "to_glb_meta": to_glb_meta,
                **mv_meta,
                "steps_estagios": {"ss": ss_steps, "shape_slat": shape_steps, "tex_slat": tex_steps},
                "tempos_estagios_s": profiler.resumo(),
                "step_cache_meta": step_ctrl.stats(),
                "keep_models_loaded": False,
                "pin_memory": False,
                "compile_meta": compile_meta,
                "attn_backend": attn_meta,
                "go_stack": {
                    "single_load_fixed": loader_meta,
                    "sdnq_mode": sdnq_mode,
                    "sdnq_hybrid": bool(loader_meta.get("sdnq_hybrid_ativo", False)),
                    "defer_ss_load": bool(defer_ss_ok),
                    "cu_seqlens_cache": {
                        "ativo": bool(cu_cache_meta.get("ativo", False)),
                        "hits": int(cu_cache_meta.get("hits", 0)),
                        "misses": int(cu_cache_meta.get("misses", 0)),
                        "entries": len(cu_cache_meta.get("cache", {})),
                    },
                    "flex_gemm_algo": flex_algo,
                    "to_glb_perfil": os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "standard").strip().lower() or "standard",
                },
                "vram_pico_mb": round(
                    (torch.cuda.max_memory_allocated() if callable(getattr(torch.cuda, "max_memory_allocated", None)) else 0.0)
                    / (1024**2),
                    1,
                ),
                "vram_reservada_mb": round(
                    (torch.cuda.max_memory_reserved() if callable(getattr(torch.cuda, "max_memory_reserved", None)) else 0.0)
                    / (1024**2),
                    1,
                ),
                "tempos_s": {
                    "carga": round(t_carga - t0, 3),
                    "inferencia": round(t_inf - t_carga, 3),
                    "to_glb": round(t_glb - t_inf, 3),
                    "total": round(t_glb - t0, 3),
                },
            }
        )
    finally:
        if pipe is not None:
            for nome_h, (orig_spec, wrapper) in list(load_trim_hooks.items()):
                _optim._restaurar_attr_capturado(pipe, nome_h, orig_spec, wrapper)
            if step_ctrl is not None and callable(getattr(step_ctrl, "desinstalar", None)):
                step_ctrl.desinstalar()
            _optim.desinstalar_otimizacoes_pipe(pipe, grupo="compile")
            if profiler is not None and callable(getattr(profiler, "desinstalar", None)):
                profiler.desinstalar()
            pipe.move_all_to_cpu()
        del mesh_out, glb_obj, pipe, img_back
        gc.collect()
        if torch.cuda.is_available() and callable(getattr(torch.cuda, "empty_cache", None)):
            torch.cuda.empty_cache()


def main(argv: list[str] | None = None) -> int:
    args = _construir_parser().parse_args(argv)
    saida_dir, resultado_path = Path(args.saida_dir).expanduser(), Path(args.resultado).expanduser()
    resultado: dict[str, Any] = {
        "ok": False, "provedor": "trellis2_local", "modelo": args.modelo, "seed": args.seed,
        "quant": args.quant, "pipeline_type": args.pipeline_type, "steps": args.steps,
        "shape_guidance": args.shape_guidance, "tex_guidance": args.tex_guidance,
        "decimation_target": args.decimation_target, "texture_size": args.texture_size, "remesh_project": args.remesh_project,
    }
    try:
        imagem_path, models_dir, repo_dir, img_pil = _validar_parametros(args)
        _executar_inferencia(args, imagem_path, img_pil, models_dir, repo_dir, saida_dir, resultado)
        return 0
    except (ValueError, FileNotFoundError, OSError) as exc:
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_infer] erro de validacao: {msg}\n")
        return 2
    except Exception as exc:  # noqa: BLE001 - erro vira arquivo JSON e stderr, nunca stdout
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_infer] falha na inferencia: {msg}\n")
        return 1
    finally:
        _salvar_json(resultado_path, resultado)


if __name__ == "__main__":
    raise SystemExit(main())
