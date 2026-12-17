#!/usr/bin/env python3
"""Worker residente TRELLIS.2-4B via protocolo JSON-lines stdin/stdout (MIT, I9)."""

from __future__ import annotations

import argparse
import ctypes
import gc
import json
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

import trellis2_infer as _infer  # noqa: E402
import trellis2_optim as _optim  # noqa: E402
import trellis2_sdnq as _sdnq  # noqa: E402


_UNLOAD_METODOS = (
    "unload_image_cond_model",
    "unload_sparse_structure_model",
    "unload_shape_slat_flow_model_512",
    "unload_shape_slat_flow_model_1024",
    "unload_tex_slat_flow_model_512",
    "unload_tex_slat_flow_model_1024",
    "unload_shape_slat_decoder",
    "unload_tex_slat_decoder",
)
_LIBC_TRIM_FUNC: Any = None
_LIBC_TRIM_TRIED: bool = False


class _WorkerEstado:
    """Mantem pipeline carregado em CPU RAM e metadados entre jobs."""

    def __init__(self) -> None:
        self.pipe: Any = None
        self.config: tuple[str, str, str, str, bool, bool, bool, str, str, str] | None = None
        self.profiler: Any = None
        self.step_cache: Any = None
        self.unload_hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
        self.load_trim_hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
        self.pin_meta: dict[str, Any] = {}
        self.compile_meta: dict[str, Any] = {}
        self.attn_meta: dict[str, Any] = {}
        self.loader_meta: dict[str, Any] = {}
        self.cu_cache_meta: dict[str, Any] = {}
        self.flex_gemm_algo: str = "masked_implicit_gemm_splitk"
        self.defer_ss_ok: bool = False
        self.mv_patch_ok: bool = False
        self.jobs: int = 0


def _emitir(proto_out: Any, dados: dict[str, Any]) -> None:
    proto_out.write(json.dumps(dados, sort_keys=True) + "\n")
    proto_out.flush()


def _trim_glibc() -> bool:
    """Devolve paginas livres de arenas glibc ao sistema via ``malloc_trim(0)``."""
    global _LIBC_TRIM_FUNC, _LIBC_TRIM_TRIED
    if not _LIBC_TRIM_TRIED:
        _LIBC_TRIM_TRIED = True
        try:
            libc = ctypes.CDLL("libc.so.6")
            trim_fn = getattr(libc, "malloc_trim", None)
            if callable(trim_fn):
                trim_fn.argtypes = [ctypes.c_size_t]
                trim_fn.restype = ctypes.c_int
                _LIBC_TRIM_FUNC = trim_fn
        except (OSError, AttributeError) as exc:
            sys.stderr.write(f"[trellis2_worker] aviso malloc_trim indisponivel: {exc}\n")
    if _LIBC_TRIM_FUNC is None:
        return False
    return bool(_LIBC_TRIM_FUNC(0))


def _liberar_memoria_host(torch_mod: Any = None) -> None:
    """Executa ``gc.collect()``, ``cuda.empty_cache()`` e ``malloc_trim(0)``."""
    gc.collect()
    tm = torch_mod if torch_mod is not None else sys.modules.get("torch")
    if tm is not None:
        cuda = getattr(tm, "cuda", None)
        empty_fn = getattr(cuda, "empty_cache", None) if cuda is not None else None
        if cuda is not None and callable(getattr(cuda, "is_available", None)) and cuda.is_available() and callable(empty_fn):
            empty_fn()
    _trim_glibc()


def _instalar_hooks_unload(pipe: Any, torch_mod: Any) -> dict[str, tuple[tuple[bool, str, Any], Any]]:
    """Envolve ``pipe.unload_*`` sem ciclos para liberar host RAM antes do proximo estagio."""
    hooks: dict[str, tuple[tuple[bool, str, Any], Any]] = {}
    pipe_ref = _optim._fazer_ref(pipe)
    for nome in _UNLOAD_METODOS:
        orig = getattr(pipe, nome, None)
        if not callable(orig) or getattr(orig, "_forge3d_unload_trim", False):
            continue
        orig_spec = _optim._capturar_attr_original(pipe, nome)
        _, modo, alvo = orig_spec

        def _make_unload(m_modo: str, m_alvo: Any) -> Any:
            def _wrapped_unload(*args: Any, **kwargs: Any) -> Any:
                p = pipe_ref()
                if p is None:
                    raise ReferenceError("pipeline ja coletado durante unload")
                try:
                    return _optim._invocar_attr_capturado(p, m_modo, m_alvo, args, kwargs)
                finally:
                    _liberar_memoria_host(torch_mod)

            _wrapped_unload._forge3d_unload_trim = True  # type: ignore[attr-defined]
            return _wrapped_unload

        wrapper = _make_unload(modo, alvo)
        try:
            setattr(pipe, nome, wrapper)
            hooks[nome] = (orig_spec, wrapper)
        except (AttributeError, TypeError) as exc:
            sys.stderr.write(f"[trellis2_worker] aviso hook unload {nome}: {exc}\n")
    return hooks


_instalar_hooks_load_trim = _infer._instalar_hooks_load_trim


def _descarregar_pipe(estado: _WorkerEstado) -> None:
    # Desinstala em ordem estritamente LIFO (inversa a _obter_pipe) para que nenhum wrapper bloqueie o anterior.
    if estado.pipe is not None:
        for nome, (orig_spec, wrapper) in list(estado.load_trim_hooks.items()):
            _optim._restaurar_attr_capturado(estado.pipe, nome, orig_spec, wrapper)
        for nome, (orig_spec, wrapper) in list(estado.unload_hooks.items()):
            _optim._restaurar_attr_capturado(estado.pipe, nome, orig_spec, wrapper)
        _optim.desinstalar_otimizacoes_pipe(estado.pipe, grupo="pin")
    if estado.step_cache is not None and callable(getattr(estado.step_cache, "desinstalar", None)):
        estado.step_cache.desinstalar()
    if estado.pipe is not None:
        _optim.desinstalar_otimizacoes_pipe(estado.pipe, grupo=None)
    if estado.profiler is not None and callable(getattr(estado.profiler, "desinstalar", None)):
        estado.profiler.desinstalar()
    if estado.pipe is not None:
        try:
            estado.pipe.move_all_to_cpu()
        except (RuntimeError, OSError, AttributeError) as exc:
            sys.stderr.write(f"[trellis2_worker] aviso move_all_to_cpu no unload: {exc}\n")
        estado.pipe = None
        estado.config = None
        estado.profiler = None
        estado.step_cache = None
        estado.unload_hooks = {}
        estado.load_trim_hooks = {}
        estado.pin_meta = {}
        estado.compile_meta = {}
        estado.attn_meta = {}
        estado.loader_meta = {}
        estado.cu_cache_meta = {}
    _liberar_memoria_host()


def _req_para_args(req: dict[str, Any]) -> argparse.Namespace:
    imagem, saida_dir, resultado = (str(req.get(k) or "").strip() for k in ("imagem", "saida_dir", "resultado"))
    if not imagem or not saida_dir or not resultado:
        raise ValueError("req deve conter 'imagem', 'saida_dir' e 'resultado'")
    quant = str(req.get("quant") or "BF16").strip().upper()
    if quant not in ("BF16", "Q8_0", "Q4_K_M"):
        raise ValueError(f"--quant invalido: {quant!r}")
    pipeline_type = str(req.get("pipeline_type") or "512").strip().lower()
    if pipeline_type not in ("512", "1024_cascade"):
        raise ValueError(f"--pipeline-type invalido: {pipeline_type!r}")
    to_glb_def = float(os.environ.get("FORGE3D_TRELLIS2_TO_GLB_TIMEOUT_S", "240") or "240")
    steps = int(req.get("steps") if req.get("steps") is not None else 25)
    return argparse.Namespace(
        imagem=imagem, saida_dir=saida_dir, resultado=resultado,
        models_dir=str(req.get("models_dir") or _infer._default_models_dir()),
        repo_dir=str(req.get("repo_dir") or _infer._default_repo_dir()),
        modelo=str(req.get("modelo") or "microsoft/TRELLIS.2-4B"),
        seed=int(req.get("seed") if req.get("seed") is not None else 1),
        quant=quant, pipeline_type=pipeline_type,
        steps=steps,
        ss_steps=int(req.get("ss_steps") if req.get("ss_steps") is not None else steps),
        shape_steps=int(req.get("shape_steps") if req.get("shape_steps") is not None else steps),
        tex_steps=int(req.get("tex_steps") if req.get("tex_steps") is not None else steps),
        step_cache=str(req.get("step_cache") or os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE", "none") or "none").strip().lower(),
        step_cache_thresh=float(req.get("step_cache_thresh") if req.get("step_cache_thresh") is not None else os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.12") or "0.12"),
        keep_loaded=str(req.get("keep_loaded") or os.environ.get("FORGE3D_TRELLIS2_KEEP_LOADED", "auto") or "auto").strip().lower(),
        pin_memory=str(req.get("pin_memory") or os.environ.get("FORGE3D_TRELLIS2_PIN_MEMORY", "auto") or "auto").strip().lower(),
        compile_mode=str(req.get("compile") or os.environ.get("FORGE3D_TRELLIS2_COMPILE", "0") or "0").strip().lower(),
        sdnq_mode=_sdnq.resolver_modo_sdnq(req.get("sdnq_mode") or os.environ.get("FORGE3D_TRELLIS2_SDNQ")),
        to_glb_perfil=str(req.get("to_glb_perfil") or os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "standard") or "standard").strip().lower(),
        attn_backend=str(req.get("attn_backend") or os.environ.get("ATTN_BACKEND", "flash_attn") or "flash_attn").strip(),
        shape_guidance=float(req.get("shape_guidance") if req.get("shape_guidance") is not None else 7.5),
        tex_guidance=float(req.get("tex_guidance") if req.get("tex_guidance") is not None else 3.0),
        max_tokens=int(req.get("max_tokens") if req.get("max_tokens") is not None else 49152),
        texture_size=int(req.get("texture_size") if req.get("texture_size") is not None else 2048),
        decimation_target=int(req.get("decimation_target") if req.get("decimation_target") is not None else 80000),
        remesh_project=float(req.get("remesh_project") if req.get("remesh_project") is not None else 0.9),
        to_glb_timeout_s=float(req.get("to_glb_timeout_s") if req.get("to_glb_timeout_s") is not None else to_glb_def),
        no_remesh=bool(req.get("no_remesh", False)), tiled_tex=bool(req.get("tiled_tex", False)),
        imagem_back=str(req.get("imagem_back") or "").strip(),
        front_axis=str(req.get("front_axis") or "z").strip() or "z",
        blend_temperature=float(req.get("blend_temperature") if req.get("blend_temperature") is not None else 2.0),
    )


def _obter_pipe(
    estado: _WorkerEstado, cfg: tuple[str, str, str, str, bool, bool, bool, str, str, str],
    models_dir: Path, repo_dir: Path, args: argparse.Namespace, torch_mod: Any,
) -> Any:
    if estado.pipe is not None and estado.config == cfg:
        if estado.step_cache is not None:
            estado.step_cache.mode = args.step_cache
            estado.step_cache.thresh = args.step_cache_thresh
        return estado.pipe
    if estado.pipe is not None:
        _descarregar_pipe(estado)

    _infer._instalar_shims_comfy(models_dir, repo_dir)
    from trellis2_gguf.pipelines import Trellis2ImageTo3DPipeline, samplers as t2_samplers
    from trellis2_gguf.utils import gguf_utils

    _infer._aplicar_patch_ggml(gguf_utils, torch_mod)
    estado.mv_patch_ok = _infer._aplicar_patch_multiview_eixo(t2_samplers, torch_mod)
    estado.attn_meta = _optim.aplicar_attn_backend(args.attn_backend)
    estado.flex_gemm_algo = _optim.aplicar_flex_gemm_algo(args.pipeline_type)
    is_bf16 = args.quant == "BF16"
    sdnq_dir = _sdnq.resolver_sdnq_dir(models_dir)
    usar_sdnq_hybrid = (
        is_bf16
        and args.pipeline_type == "512"
        and (args.sdnq_mode == "hybrid" or (args.sdnq_mode == "auto" and _sdnq.sdnq_ckpts_prontos(sdnq_dir)))
    )
    comp_eff = args.compile_mode
    if usar_sdnq_hybrid and comp_eff not in ("0", "off", "false"):
        sys.stderr.write(f"[trellis2_worker] info SDNQ hybrid ativo; forcando compile='0' (era {comp_eff!r})\n")
        comp_eff = "0"
    estado.loader_meta = _sdnq.instalar_single_load_fixed(
        torch_mod, models_dir, sdnq_hybrid=usar_sdnq_hybrid, sdnq_dir=sdnq_dir
    )
    estado.defer_ss_ok = _optim.instalar_defer_ss_load(Trellis2ImageTo3DPipeline)
    estado.cu_cache_meta = _optim.instalar_cu_seqlens_cache()
    keep_models = cfg[5]
    pin_mem = cfg[6]
    pipe = Trellis2ImageTo3DPipeline.from_pretrained(
        str(models_dir / "Trellis2"), keep_models_loaded=keep_models,
        enable_gguf=not is_bf16, gguf_quant="Q8_0" if is_bf16 else args.quant, precision=None,
    )
    pipe.low_vram = True
    pipe.use_tiled_decoder_for_texture = bool(args.tiled_tex)
    estado.profiler = _optim.instalar_profiler_estagios(pipe)
    estado.compile_meta = _optim.aplicar_torch_compile(pipe, comp_eff, torch_mod)
    estado.step_cache = _optim.instalar_step_cache(pipe, mode=args.step_cache, thresh=args.step_cache_thresh, torch_mod=torch_mod)
    estado.pin_meta = _optim.aplicar_pinned_offload(pipe, torch_mod) if pin_mem else {"ativo": False, "tensors_pinned": 0}
    estado.unload_hooks = _instalar_hooks_unload(pipe, torch_mod)
    estado.load_trim_hooks = _instalar_hooks_load_trim(pipe, torch_mod)
    estado.pipe, estado.config = pipe, cfg
    return pipe


def _executar_infer(estado: _WorkerEstado, req_path_str: str) -> dict[str, Any]:
    req_path = Path(req_path_str).expanduser()
    req = json.loads(req_path.read_text(encoding="utf-8"))
    if not isinstance(req, dict):
        raise ValueError(f"req JSON invalido em {req_path}")

    res_str = str(req.get("resultado") or "").strip()
    resultado_path = Path(res_str).expanduser() if res_str else None
    resultado: dict[str, Any] = {
        "ok": False, "provedor": "trellis2_local", "modelo": req.get("modelo", "microsoft/TRELLIS.2-4B"),
        "seed": req.get("seed", 1), "quant": req.get("quant", "BF16"), "pipeline_type": req.get("pipeline_type", "512"),
        "steps": req.get("steps", 25), "shape_guidance": req.get("shape_guidance", 7.5),
        "tex_guidance": req.get("tex_guidance", 3.0), "decimation_target": req.get("decimation_target", 80000),
        "texture_size": req.get("texture_size", 2048), "remesh_project": req.get("remesh_project", 0.9),
    }
    mesh_out = glb_obj = meshes = img_back = None
    try:
        args = _req_para_args(req)
        imagem_path, models_dir, repo_dir, img_pil = _infer._validar_parametros(args)
        img_back = _infer._abrir_imagem_back(args)
        saida_dir = Path(args.saida_dir).expanduser()

        from trellis_runtime import validar
        validar(repo_dir)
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

        saida_dir.mkdir(parents=True, exist_ok=True)
        _infer._copiar_se_diferente(imagem_path, saida_dir / "input.png")
        if _infer._tem_alfa_transparente(img_pil):
            _infer._copiar_se_diferente(imagem_path, saida_dir / "input_rgba.png")

        mem_mb = _optim.mem_disponivel_mb()
        keep_models = _optim.resolver_keep_loaded(args.keep_loaded, args.pipeline_type, args.quant, mem_mb)
        pin_mem = _optim.resolver_pin_memory(args.pin_memory, keep_models, args.pipeline_type, args.quant, mem_mb)
        cfg = (
            str(models_dir), str(repo_dir), args.quant, args.pipeline_type,
            bool(args.tiled_tex), keep_models, pin_mem, args.compile_mode, args.attn_backend, args.sdnq_mode,
        )
        t0 = time.monotonic()
        pipe = _obter_pipe(estado, cfg, models_dir, repo_dir, args, torch)
        estado.profiler.reset()
        estado.step_cache.reset({"ss": args.ss_steps, "shape_slat": args.shape_steps, "tex_slat": args.tex_steps})
        pipe.cuda()
        t_carga = time.monotonic()

        meshes = _infer._executar_pipe_inferencia(
            pipe,
            img_pil,
            args,
            img_back=img_back,
            ss_steps=args.ss_steps,
            shape_steps=args.shape_steps,
            tex_steps=args.tex_steps,
        )
        t_inf = time.monotonic()
        mesh_out = meshes[0]

        pipe.move_all_to_cpu()
        _liberar_memoria_host(torch)

        glb_obj, to_glb_meta = _infer._executar_to_glb_seguro(
            o_voxel, cumesh, mesh_out, decimation_target=args.decimation_target, texture_size=args.texture_size,
            remesh=not args.no_remesh, remesh_project=args.remesh_project, timeout_s=args.to_glb_timeout_s,
        )
        destino_glb = saida_dir / "modelo.glb"
        glb_obj.export(str(destino_glb))
        t_glb = time.monotonic()

        mv_meta: dict[str, Any] = (
            {
                "multiview_back": True,
                "multiview_eixo_patch": bool(estado.mv_patch_ok),
                "front_axis": args.front_axis,
                "vistas_usadas": ["front", "back"],
            }
            if img_back is not None
            else {"multiview_back": False}
        )
        resultado.update({
            "ok": True, "arquivo": "modelo.glb", "glb": str(destino_glb),
            "glb_bytes": int(destino_glb.stat().st_size), "faces": _infer._contar_faces_glb(glb_obj),
            "to_glb_meta": to_glb_meta,
            **mv_meta,
            "steps_estagios": {"ss": args.ss_steps, "shape_slat": args.shape_steps, "tex_slat": args.tex_steps},
            "tempos_estagios_s": estado.profiler.resumo(),
            "step_cache_meta": estado.step_cache.stats(),
            "keep_models_loaded": keep_models,
            "pin_memory": estado.pin_meta,
            "compile_meta": estado.compile_meta,
            "attn_backend": estado.attn_meta,
            "go_stack": {
                "single_load_fixed": estado.loader_meta,
                "sdnq_mode": args.sdnq_mode,
                "sdnq_hybrid": bool(estado.loader_meta.get("sdnq_hybrid_ativo", False)),
                "defer_ss_load": bool(estado.defer_ss_ok),
                "cu_seqlens_cache": {
                    "ativo": bool(estado.cu_cache_meta.get("ativo", False)),
                    "hits": int(estado.cu_cache_meta.get("hits", 0)),
                    "misses": int(estado.cu_cache_meta.get("misses", 0)),
                    "entries": len(estado.cu_cache_meta.get("cache", {})),
                },
                "flex_gemm_algo": estado.flex_gemm_algo,
                "to_glb_perfil": args.to_glb_perfil,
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
                "carga": round(t_carga - t0, 3), "inferencia": round(t_inf - t_carga, 3),
                "to_glb": round(t_glb - t_inf, 3), "total": round(t_glb - t0, 3),
            },
        })
    except (ValueError, FileNotFoundError, OSError) as exc:
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_worker] erro de validacao: {msg}\n")
    except Exception as exc:  # noqa: BLE001 - erro vira JSON em disco e stderr, nunca stdout
        msg = f"{type(exc).__name__}: {exc}"
        resultado.update({"ok": False, "erro": msg, "traceback": traceback.format_exc(limit=10)})
        sys.stderr.write(f"[trellis2_worker] falha na inferencia: {msg}\n")
    finally:
        if estado.pipe is not None:
            try:
                estado.pipe.move_all_to_cpu()
            except (RuntimeError, OSError, AttributeError) as exc:
                sys.stderr.write(f"[trellis2_worker] aviso move_all_to_cpu no finally: {exc}\n")
        if estado.step_cache is not None and callable(getattr(estado.step_cache, "reset", None)):
            estado.step_cache.reset()
        del mesh_out, glb_obj, meshes, img_back
        _liberar_memoria_host(sys.modules.get("torch"))
        if resultado_path is not None:
            _infer._salvar_json(resultado_path, resultado)

    estado.jobs += 1
    return {
        "ok": bool(resultado.get("ok")), "resultado": str(resultado_path) if resultado_path else "",
        "jobs": estado.jobs, "erro": resultado.get("erro"),
    }


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description="Forge3D worker residente TRELLIS.2-4B (JSON-lines stdin/stdout, I9)").parse_args(argv)
    proto_out = sys.stdout
    sys.stdout = sys.stderr
    estado = _WorkerEstado()
    try:
        for linha in sys.stdin:
            texto = linha.strip()
            if not texto:
                continue
            try:
                cmd_doc = json.loads(texto)
                if not isinstance(cmd_doc, dict):
                    raise ValueError(f"comando nao-objeto: {type(cmd_doc).__name__}")
                cmd = cmd_doc.get("cmd")
                if cmd == "ping":
                    _emitir(proto_out, {"ok": True, "pid": os.getpid(), "jobs": estado.jobs, "config": list(estado.config) if estado.config is not None else None})
                elif cmd == "shutdown":
                    _descarregar_pipe(estado)
                    _emitir(proto_out, {"ok": True, "bye": True})
                    return 0
                elif cmd == "infer":
                    _emitir(proto_out, _executar_infer(estado, str(cmd_doc.get("req_path") or "")))
                else:
                    sys.stderr.write(f"[trellis2_worker] comando desconhecido: {cmd!r}\n")
                    _emitir(proto_out, {"ok": False, "erro": f"comando desconhecido: {cmd!r}"})
            except Exception as exc:  # noqa: BLE001 - loop resiliente reporta erro em JSON e stderr
                msg = f"{type(exc).__name__}: {exc}"
                sys.stderr.write(f"[trellis2_worker] erro no loop de comandos: {msg}\n")
                _emitir(proto_out, {"ok": False, "erro": msg})
        return 0
    finally:
        _descarregar_pipe(estado)
        sys.stdout = proto_out


if __name__ == "__main__":
    raise SystemExit(main())
