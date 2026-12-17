#!/usr/bin/env python3
"""Retexturizacao PBR local de malha existente com TRELLIS.2-4B P1-8b (res=512, MIT, I9)."""

from __future__ import annotations

import argparse
import gc
import math
import os
import resource
import sys
import time
import traceback
from pathlib import Path
from typing import Any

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

SHAPE_ENC_FILENAME = "shape_enc_next_dc_f16c32_fp16.safetensors"


def _rss_peak_mb() -> float:
    status = Path("/proc/self/status")
    if status.is_file():
        try:
            for linha in status.read_text(encoding="utf-8").splitlines():
                if linha.startswith("VmHWM:"):
                    return round(int(linha.split()[1]) / 1024.0, 1)
        except (OSError, ValueError, IndexError) as exc:
            sys.stderr.write(f"[trellis2_retexture] aviso leitura VmHWM: {exc}\n")
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def _localizar_shape_encoder(models_dir: Path) -> Path:
    raiz = Path(models_dir).expanduser()
    for cand in (
        raiz / "Trellis2" / "encoders" / SHAPE_ENC_FILENAME,
        raiz / "Trellis2" / SHAPE_ENC_FILENAME,
        raiz / "encoders" / SHAPE_ENC_FILENAME,
        raiz / SHAPE_ENC_FILENAME,
    ):
        if cand.is_file():
            return cand
    raise FileNotFoundError(
        f"checkpoint obrigatorio {SHAPE_ENC_FILENAME} ausente em {raiz / 'Trellis2' / 'encoders'} "
        "(necessario para encode_shape_slat na retexturizacao P1-8b)"
    )


def _carregar_malha_e_ucx(glb_in: Path) -> tuple[Any, list[tuple[str, Any]]]:
    import trimesh

    loaded = trimesh.load(str(glb_in), process=False)
    if isinstance(loaded, trimesh.Trimesh):
        return loaded.copy(), []
    if not isinstance(loaded, trimesh.Scene):
        raise TypeError(f"objeto de malha nao suportado em {glb_in}: {type(loaded).__name__}")

    ucx_nodes: list[tuple[str, Any]] = []
    vis_meshes: list[Any] = []
    nodes_geom = list(getattr(getattr(loaded, "graph", None), "nodes_geometry", ()))
    if nodes_geom:
        for node_name in nodes_geom:
            mat, geom_name = loaded.graph[node_name]
            geom = loaded.geometry.get(geom_name)
            if not isinstance(geom, trimesh.Trimesh) or len(geom.faces) == 0:
                continue
            g_copy = geom.copy()
            if mat is not None:
                g_copy.apply_transform(mat)
            if str(node_name).startswith("UCX_") or str(geom_name).startswith("UCX_"):
                ucx_nodes.append((str(node_name) if str(node_name).startswith("UCX_") else str(geom_name), g_copy))
            else:
                vis_meshes.append(g_copy)
    else:
        for geom_name, geom in loaded.geometry.items():
            if not isinstance(geom, trimesh.Trimesh) or len(geom.faces) == 0:
                continue
            (ucx_nodes if str(geom_name).startswith("UCX_") else vis_meshes).append(
                (str(geom_name), geom.copy()) if str(geom_name).startswith("UCX_") else geom.copy()  # type: ignore[arg-type]
            )
    if not vis_meshes:
        raise ValueError(f"nenhuma malha visivel nao-UCX encontrada em {glb_in}")
    return (vis_meshes[0] if len(vis_meshes) == 1 else trimesh.util.concatenate(vis_meshes)), ucx_nodes


def _rotacionar_malha_y(mesh: Any, yaw_deg: float) -> Any:
    import numpy as np

    out = mesh.copy()
    if abs(float(yaw_deg)) > 1e-6:
        rad = math.radians(float(yaw_deg))
        c, s = math.cos(rad), math.sin(rad)
        rot = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)
        out.vertices = np.asarray(out.vertices, dtype=np.float64) @ rot.T
    return out


def _conferir_uv(mesh: Any, orig_uv: Any) -> float:
    import numpy as np
    if orig_uv is None:
        return 0.0
    uv = getattr(mesh.visual, "uv", None)
    if uv is None or uv.shape != orig_uv.shape or not uv.size:
        raise RuntimeError("UV perdida")
    delta = float(np.max(np.abs(np.asarray(uv) - orig_uv)))
    if not math.isfinite(delta) or delta > 1e-6:
        raise RuntimeError("UV divergente")
    return delta


def _exportar_com_ucx(out_mesh: Any, ucx_nodes: list[tuple[str, Any]], glb_out: Path) -> None:
    import trimesh

    glb_out.parent.mkdir(parents=True, exist_ok=True)
    if not ucx_nodes:
        out_mesh.export(str(glb_out))
        return
    cena = trimesh.Scene()
    cena.add_geometry(out_mesh, node_name="Mesh", geom_name="Mesh")
    for idx, (nome_u, g_ucx) in enumerate(ucx_nodes):
        chave = nome_u if nome_u not in cena.geometry else f"{nome_u}_{idx}"
        cena.add_geometry(g_ucx, node_name=chave, geom_name=chave)
    cena.export(str(glb_out))


def retexturizar_malha_trellis2(
    glb_in: Path | str,
    imagem: Path | str,
    glb_out: Path | str,
    *,
    resultado: Path | str | None = None,
    models_dir: Path | str | None = None,
    repo_dir: Path | str | None = None,
    resolution: int = 512,
    texture_size: int = 1024,
    steps: int = 25,
    tex_guidance: float = 3.0,
    seed: int = 42,
    input_yaw_deg: float = 180.0,
    permitir_1024: bool = False,
    dilate_iters: int = 8,
) -> dict[str, Any]:
    """Retexturiza ``glb_in`` preservando topologia, UV existente e colisores ``UCX_*``."""
    res_int = int(resolution)
    if res_int not in (512, 1024):
        raise ValueError(f"resolution invalida: {res_int} (aceitos: 512, 1024)")
    if res_int > 512 and not bool(permitir_1024):
        raise ValueError(
            f"resolution={res_int} bloqueada por padrao em GPU 6 GB (CUDA OOM medido em sample_tex_slat_1024); "
            "use resolution=512 ou passe permitir_1024=True / --permitir-1024 em GPU >= 12 GB"
        )

    m_root = Path(models_dir or _infer._default_models_dir()).expanduser().resolve()
    r_root = Path(repo_dir or _infer._default_repo_dir()).expanduser().resolve()
    _localizar_shape_encoder(m_root)

    glb_in_p, img_p, glb_out_p = Path(glb_in).expanduser(), Path(imagem).expanduser(), Path(glb_out).expanduser()
    if not glb_in_p.is_file():
        raise FileNotFoundError(f"GLB de entrada inexistente: {glb_in_p}")
    if not img_p.is_file():
        raise FileNotFoundError(f"imagem de referencia inexistente: {img_p}")
    if not (1 <= int(steps) <= 200):
        raise ValueError(f"steps fora de [1, 200]: {steps}")
    if not (256 <= int(texture_size) <= 4096):
        raise ValueError(f"texture_size fora de [256, 4096]: {texture_size}")
    if not math.isfinite(float(tex_guidance)) or float(tex_guidance) < 0.0:
        raise ValueError(f"tex_guidance deve ser >= 0: {tex_guidance}")
    if int(seed) < 0:
        raise ValueError(f"seed deve ser >= 0: {seed}")
    if not (r_root / "trellis2_gguf").is_dir():
        raise FileNotFoundError(f"pacote trellis2_gguf ausente em {r_root}")

    from trellis_runtime import validar
    validar(r_root)
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA indisponivel na venv de TRELLIS.2 para retexture")

    _infer._instalar_shims_comfy(m_root, r_root)
    from trellis2_gguf.pipelines import Trellis2ImageTo3DPipeline, samplers as t2_samplers
    from trellis2_gguf.pipelines.trellis2_image_to_3d import seed_all
    from trellis2_gguf.utils import gguf_utils

    _infer._aplicar_patch_ggml(gguf_utils, torch)
    _infer._aplicar_patch_multiview_eixo(t2_samplers, torch)
    _optim.aplicar_attn_backend(os.environ.get("ATTN_BACKEND", "flash_attn"))
    _optim.aplicar_flex_gemm_algo("1024_cascade" if res_int == 1024 else "512")
    sdnq_env = _sdnq.resolver_modo_sdnq(os.environ.get("FORGE3D_TRELLIS2_SDNQ", "off"))
    _sdnq.instalar_single_load_fixed(torch, m_root, sdnq_hybrid=(sdnq_env == "hybrid" and res_int == 512))
    _optim.instalar_cu_seqlens_cache()

    orig_mesh, ucx_nodes = _carregar_malha_e_ucx(glb_in_p)
    orig_verts = np.asarray(orig_mesh.vertices, dtype=np.float64).copy()
    orig_faces = np.asarray(orig_mesh.faces, dtype=np.int64).copy()
    orig_uv = np.asarray(orig_mesh.visual.uv, dtype=np.float64).copy() if getattr(orig_mesh.visual, "uv", None) is not None else None
    rot_mesh = _rotacionar_malha_y(orig_mesh.copy(), float(input_yaw_deg))
    with Image.open(img_p) as im_fh:
        im_fh.load()
        img_raw = im_fh.copy()

    torch.cuda.reset_peak_memory_stats()
    t_wall0 = time.monotonic()
    timings: dict[str, float] = {}
    pipe = None
    orig_inpaint = getattr(cv2, "inpaint", None)
    try:
        t0 = time.monotonic()
        pipe = Trellis2ImageTo3DPipeline.from_pretrained(
            str(m_root / "Trellis2"), keep_models_loaded=False, enable_gguf=False, precision=None
        )
        pipe.low_vram = True
        pipe.use_tiled_decoder_for_texture = False
        pipe.cuda()
        timings["from_pretrained_s"] = round(time.monotonic() - t0, 3)

        t0 = time.monotonic()
        mesh_preproc = pipe.preprocess_mesh(rot_mesh.copy())
        img_prep = pipe.preprocess_image(_infer._garantir_rgba_sem_rembg(pipe, img_raw))
        seed_all(int(seed))
        timings["preprocess_s"] = round(time.monotonic() - t0, 3)

        t0 = time.monotonic()
        pipe.load_image_cond_model()
        cond = pipe.get_cond([img_prep], res_int, max_views=4)
        pipe.unload_image_cond_model()
        timings["cond_s"] = round(time.monotonic() - t0, 3)

        t0 = time.monotonic()
        shape_slat = pipe.encode_shape_slat(mesh_preproc, resolution=res_int, use_tiled_encoder=False)
        timings["encode_shape_s"] = round(time.monotonic() - t0, 3)

        t0 = time.monotonic()
        sampler_params = {
            "steps": int(steps), "guidance_strength": float(tex_guidance),
            "guidance_rescale": 0.0, "guidance_interval": [0.6, 0.9], "rescale_t": 3.0,
        }
        if res_int == 512:
            pipe.unload_tex_slat_flow_model_1024()
            pipe.load_tex_slat_flow_model_512()
            tex_model = pipe.models["tex_slat_flow_model_512"]
        else:
            pipe.unload_tex_slat_flow_model_512()
            pipe.load_tex_slat_flow_model_1024()
            tex_model = pipe.models["tex_slat_flow_model_1024"]
        tex_slat = pipe.sample_tex_slat(cond, tex_model, shape_slat, sampler_params, sampler=None)
        (pipe.unload_tex_slat_flow_model_512 if res_int == 512 else pipe.unload_tex_slat_flow_model_1024)()
        # Preserva _spatial_cache para SparseChannel2Spatial ao desembrulhar GGMLTensor eventual
        if type(tex_slat.feats) is not torch.Tensor:
            plain = torch.empty(tex_slat.feats.shape, dtype=tex_slat.feats.dtype, device=tex_slat.feats.device).copy_(tex_slat.feats)
            tex_slat = tex_slat.replace(feats=plain)
        del shape_slat, cond
        gc.collect()
        torch.cuda.empty_cache()
        timings["sample_tex_s"] = round(time.monotonic() - t0, 3)

        t0 = time.monotonic()
        pbr_voxel = pipe.decode_tex_slat(tex_slat)
        del tex_slat
        gc.collect()
        torch.cuda.empty_cache()
        timings["decode_tex_s"] = round(time.monotonic() - t0, 3)

        if callable(orig_inpaint):
            cv2.inpaint = lambda src, mask, rad, fl=0: _infer._dilatar_inpaint_seguro(
                src, mask, float(rad), int(fl), dilate_iters=int(dilate_iters)
            )
        t0 = time.monotonic()
        out_mesh, _bc_img, _mr_img = pipe.postprocess_mesh(
            mesh_preproc.copy(), pbr_voxel, resolution=res_int, texture_size=int(texture_size),
            texture_alpha_mode="OPAQUE", double_side_material=True,
            bake_on_vertices=False, use_custom_normals=False, uv_unwrap_method="Xatlas",
        )
        timings["postprocess_s"] = round(time.monotonic() - t0, 3)
    finally:
        if callable(orig_inpaint):
            cv2.inpaint = orig_inpaint
        if pipe is not None:
            pipe.move_all_to_cpu()
        del pipe
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    if len(out_mesh.vertices) != len(orig_verts) or not np.array_equal(out_mesh.faces, orig_faces):
        raise RuntimeError(
            f"topologia alterada no postprocess_mesh: ({len(out_mesh.vertices)}, {len(out_mesh.faces)}) "
            f"!= ({len(orig_verts)}, {len(orig_faces)})"
        )
    uv_max_diff = _conferir_uv(out_mesh, orig_uv)
    out_mesh.vertices = orig_verts.copy()
    import tempfile
    glb_out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=glb_out_p.parent) as tmp:
        arquivo = Path(tmp) / "teste.glb"
        _exportar_com_ucx(out_mesh, ucx_nodes, arquivo)
        reaberta, _ = _carregar_malha_e_ucx(arquivo)
        uv_max_diff = max(uv_max_diff, _conferir_uv(reaberta, orig_uv))
        if not np.array_equal(reaberta.faces, orig_faces) or not np.allclose(reaberta.vertices, orig_verts, atol=1e-6, rtol=0):
            raise RuntimeError("topologia divergente no GLB")
        arquivo.replace(glb_out_p)

    doc_res: dict[str, Any] = {
        "ok": True, "glb_in": str(glb_in_p), "glb_out": str(glb_out_p),
        "resolution": res_int, "texture_size": int(texture_size), "steps": int(steps),
        "tex_guidance": float(tex_guidance), "seed": int(seed), "input_yaw_deg": float(input_yaw_deg),
        "uv_preserved_max_diff": round(uv_max_diff, 8), "ucx_preservados": len(ucx_nodes),
        "vram_peak_mb": round(torch.cuda.max_memory_allocated() / (1024**2), 1),
        "rss_peak_mb": _rss_peak_mb(), "wall_s": round(time.monotonic() - t_wall0, 3), "timings_s": timings,
    }
    if resultado is not None:
        _infer._salvar_json(Path(resultado).expanduser(), doc_res)
    return doc_res


def _construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Forge3D TRELLIS.2 P1-8b retexture local — canal JSON (I9)")
    ap.add_argument("--glb-in", required=True, help="GLB de entrada com geometria/UV existentes")
    ap.add_argument("--imagem", required=True, help="Imagem de referencia PBR")
    ap.add_argument("--glb-out", required=True, help="GLB retexturizado de saida")
    ap.add_argument("--resultado", default="", help="Arquivo JSON de resultado")
    ap.add_argument("--models-dir", default=_infer._default_models_dir(), help="Diretorio raiz dos modelos")
    ap.add_argument("--repo-dir", default=_infer._default_repo_dir(), help="Diretorio do pacote trellis2_gguf")
    ap.add_argument("--resolution", type=int, default=512, help="Resolucao SLat (512 padrao seguro 6 GB)")
    ap.add_argument("--texture-size", type=int, default=1024, help="Resolucao da textura PBR gerada")
    ap.add_argument("--steps", type=int, default=25, help="Passos do sampler de textura")
    ap.add_argument("--tex-guidance", type=float, default=3.0, help="CFG de textura")
    ap.add_argument("--seed", type=int, default=42, help="Seed deterministica")
    ap.add_argument("--input-yaw-deg", type=float, default=180.0, help="Rotacao Y de entrada para alinhar frente")
    ap.add_argument("--permitir-1024", action="store_true", help="Libera resolution=1024 em GPU >= 12 GB")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _construir_parser().parse_args(argv)
    res_path = Path(args.resultado).expanduser() if str(args.resultado).strip() else None
    falha_doc: dict[str, Any] = {
        "ok": False, "glb_in": args.glb_in, "glb_out": args.glb_out,
        "resolution": args.resolution, "texture_size": args.texture_size,
    }
    try:
        retexturizar_malha_trellis2(
            args.glb_in, args.imagem, args.glb_out, resultado=res_path,
            models_dir=args.models_dir, repo_dir=args.repo_dir,
            resolution=args.resolution, texture_size=args.texture_size,
            steps=args.steps, tex_guidance=args.tex_guidance,
            seed=args.seed, input_yaw_deg=args.input_yaw_deg, permitir_1024=args.permitir_1024,
        )
        return 0
    except (ValueError, FileNotFoundError, OSError) as exc:
        msg = f"{type(exc).__name__}: {exc}"
        falha_doc.update({"erro": msg, "traceback": traceback.format_exc(limit=10)})
        if res_path is not None:
            _infer._salvar_json(res_path, falha_doc)
        sys.stderr.write(f"[trellis2_retexture] erro de validacao: {msg}\n")
        return 2
    except Exception as exc:  # noqa: BLE001 - canal I9: erro em JSON e stderr, nunca stdout
        msg = f"{type(exc).__name__}: {exc}"
        falha_doc.update({"erro": msg, "traceback": traceback.format_exc(limit=10)})
        if res_path is not None:
            _infer._salvar_json(res_path, falha_doc)
        sys.stderr.write(f"[trellis2_retexture] falha na retexturizacao: {msg}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
