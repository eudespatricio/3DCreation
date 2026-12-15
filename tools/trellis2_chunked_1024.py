#!/usr/bin/env python3
"""Pipeline TRELLIS.2-4B 1024_cascade em 4 estagios isolados + bake chunked para GPU 6 GB (I9)."""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

_ALLOC_CONF = "expandable_segments:True,max_split_size_mb:512"
for _k, _v in (("PYTORCH_ALLOC_CONF", _ALLOC_CONF), ("PYTORCH_CUDA_ALLOC_CONF", _ALLOC_CONF), ("OPENCV_IO_ENABLE_OPENEXR", "1"), ("ATTN_BACKEND", "flash_attn"), ("FORGE3D_TRELLIS2_SDNQ", "off"), ("FORGE3D_TRELLIS2_KEEP_LOADED", "0"), ("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "p5b")):
    os.environ.setdefault(_k, _v)

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

_CHUNK_TEXELS = 250_000


def _free_cuda(torch_mod) -> None:
    gc.collect()
    torch_mod.cuda.empty_cache()


def _setup_pipeline(models_dir: Path, repo_dir: Path, quant: str = "Q8_0"):
    import torch
    import trellis2_infer as t2i
    import trellis2_optim as _optim
    import trellis2_sdnq as _sdnq

    t2i._instalar_shims_comfy(models_dir, repo_dir)
    from trellis2_gguf.pipelines import Trellis2ImageTo3DPipeline, samplers as t2_samplers
    from trellis2_gguf.utils import gguf_utils

    t2i._aplicar_patch_ggml(gguf_utils, torch)
    t2i._aplicar_patch_multiview_eixo(t2_samplers, torch)
    _optim.aplicar_attn_backend(os.environ.get("ATTN_BACKEND", "flash_attn"))
    _optim.aplicar_flex_gemm_algo("1024_cascade")
    _sdnq.instalar_single_load_fixed(torch, models_dir, sdnq_hybrid=False, sdnq_dir=_sdnq.resolver_sdnq_dir(models_dir))
    _optim.instalar_defer_ss_load(Trellis2ImageTo3DPipeline)
    _optim.instalar_cu_seqlens_cache()
    q_up = str(quant).strip().upper()
    pipe = Trellis2ImageTo3DPipeline.from_pretrained(str(models_dir / "Trellis2"), keep_models_loaded=False, enable_gguf=(q_up != "BF16"), gguf_quant="Q8_0" if q_up == "BF16" else q_up, precision=None)
    pipe.low_vram, pipe.use_tiled_decoder_for_texture = True, False
    pipe.cuda()
    return pipe, torch


def _strip_sparse(st) -> dict[str, Any]:
    import torch

    return {
        "feats": torch.empty(st.feats.shape, dtype=st.feats.dtype, device="cpu").copy_(st.feats.cpu()),
        "coords": torch.empty(st.coords.shape, dtype=st.coords.dtype, device="cpu").copy_(st.coords.cpu()),
        "shape": tuple(st.shape) if hasattr(st, "shape") else None,
        "spatial_shape": tuple(st.spatial_shape) if hasattr(st, "spatial_shape") else None,
    }


def _rebuild_sparse(d: dict[str, Any], device: str = "cuda"):
    import torch
    from trellis2_gguf.modules.sparse import SparseTensor

    st = SparseTensor(feats=d["feats"].to(device), coords=d["coords"].to(device))
    if d.get("spatial_shape") is not None and hasattr(st, "spatial_shape"):
        try:
            st._spatial_shape = torch.Size(d["spatial_shape"])
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"[trellis2_chunked_1024] aviso spatial_shape: {exc}\n")
    return st


def _run_stage1(img_path: Path, run_dir: Path, models_dir: Path, repo_dir: Path, max_tokens: int, seed: int, quant: str) -> dict[str, Any]:
    from PIL import Image
    import torch

    torch.cuda.reset_peak_memory_stats()
    t0 = time.monotonic()
    pipe, _ = _setup_pipeline(models_dir, repo_dir, quant=quant)
    from trellis2_gguf.pipelines.trellis2_image_to_3d import seed_all

    with Image.open(img_path) as im:
        im.load()
        images = [pipe.preprocess_image(im.convert("RGBA"))]
    seed_all(int(seed))

    pipe.load_image_cond_model()
    cond_512, cond_1024 = pipe.get_cond(images, 512, max_views=1), pipe.get_cond(images, 1024, max_views=1)
    pipe.unload_image_cond_model()
    _free_cuda(torch)

    pipe.load_sparse_structure_model()
    coords = pipe.sample_sparse_structure(cond_512, 32, 1, {"steps": 12})
    pipe.unload_sparse_structure_model()
    _free_cuda(torch)

    pipe.load_shape_slat_flow_model_512()
    pipe.load_shape_slat_flow_model_1024()
    shape_slat, res = pipe.sample_shape_slat_cascade(
        cond_512, cond_1024, pipe.models["shape_slat_flow_model_512"], pipe.models["shape_slat_flow_model_1024"],
        512, 1024, coords, {"steps": 25, "guidance_strength": 7.5}, max_num_tokens=int(max_tokens),
    )
    pipe.unload_shape_slat_flow_model_512()
    pipe.unload_shape_slat_flow_model_1024()
    del cond_512
    _free_cuda(torch)

    n_tokens = int(shape_slat.coords.shape[0])
    pipe.load_tex_slat_flow_model_1024()
    tex_slat = pipe.sample_tex_slat(cond_1024, pipe.models["tex_slat_flow_model_1024"], shape_slat, {"steps": 25, "guidance_strength": 3.0})
    pipe.unload_tex_slat_flow_model_1024()
    del cond_1024
    _free_cuda(torch)

    torch.save({"shape_slat": _strip_sparse(shape_slat), "tex_slat": _strip_sparse(tex_slat), "res": int(res), "n_tokens": n_tokens, "pbr_attr_layout": pipe.pbr_attr_layout}, run_dir / "slats.pt")
    return {"ok": True, "stage": "stage1", "n_tokens": n_tokens, "res": int(res), "wall_s": round(time.monotonic() - t0, 3), "peak_vram_mib": round(torch.cuda.max_memory_allocated() / (1024**2), 1)}


def _run_stage2(run_dir: Path, models_dir: Path, repo_dir: Path, quant: str) -> dict[str, Any]:
    import torch

    torch.cuda.reset_peak_memory_stats()
    t0 = time.monotonic()
    data = torch.load(run_dir / "slats.pt", map_location="cpu", weights_only=False)
    n_tokens, res = int(data["n_tokens"]), int(data["res"])
    pipe, _ = _setup_pipeline(models_dir, repo_dir, quant=quant)
    meshes, subs = pipe.decode_shape_slat(_rebuild_sparse(data["shape_slat"]), res, use_tiled=True)
    m0, subs_cpu = meshes[0], ([_strip_sparse(s) for s in subs] if subs is not None else [])
    torch.save({"vertices": m0.vertices.detach().cpu(), "faces": m0.faces.detach().cpu(), "subs": subs_cpu, "res": res, "n_tokens": n_tokens, "pbr_attr_layout": data["pbr_attr_layout"]}, run_dir / "decoded_shape.pt")
    return {"ok": True, "stage": "stage2", "n_tokens": n_tokens, "res": res, "raw_faces": int(m0.faces.shape[0]), "wall_s": round(time.monotonic() - t0, 3), "peak_vram_mib": round(torch.cuda.max_memory_allocated() / (1024**2), 1)}


def _run_stage3(run_dir: Path, models_dir: Path, repo_dir: Path, quant: str) -> dict[str, Any]:
    import torch

    torch.cuda.reset_peak_memory_stats()
    t0 = time.monotonic()
    slats = torch.load(run_dir / "slats.pt", map_location="cpu", weights_only=False)
    shp = torch.load(run_dir / "decoded_shape.pt", map_location="cpu", weights_only=False)
    n_tokens, res = int(slats["n_tokens"]), int(slats["res"])
    pipe, _ = _setup_pipeline(models_dir, repo_dir, quant=quant)
    v = pipe.decode_tex_slat(_rebuild_sparse(slats["tex_slat"]), [_rebuild_sparse(s) for s in shp["subs"]])[0]
    torch.save({"coords": v.coords[:, 1:].detach().cpu(), "feats": v.feats.detach().cpu(), "voxel_size": 1.0 / float(res), "res": res, "n_tokens": n_tokens, "pbr_attr_layout": slats["pbr_attr_layout"]}, run_dir / "tex_attrs.pt")
    return {"ok": True, "stage": "stage3", "n_tokens": n_tokens, "res": res, "tex_voxels_count": int(v.coords.shape[0]), "wall_s": round(time.monotonic() - t0, 3), "peak_vram_mib": round(torch.cuda.max_memory_allocated() / (1024**2), 1)}


def _bake_chunked_texture(
    out_v_cpu, out_f_cpu, out_uv_cpu, out_n_cpu, orig_v_cpu, orig_f_cpu,
    tex_coords_cpu, tex_feats_cpu, grid_size_list, aabb_cpu, voxel_size: float,
    attr_layout: dict, texture_size: int, remesh_applied: bool, dest_glb: Path,
) -> dict[str, Any]:
    import cv2
    import cumesh
    import numpy as np
    import nvdiffrast.torch as dr
    from PIL import Image
    import torch
    import trimesh
    from flex_gemm.ops.grid_sample import grid_sample_3d
    import trellis2_infer as t2i

    torch.cuda.reset_peak_memory_stats()
    t0 = time.monotonic()
    ov_g, of_g, ouv_g = out_v_cpu.cuda(), out_f_cpu.cuda(), out_uv_cpu.cuda()
    ctx = dr.RasterizeCudaContext()
    uvs_r = torch.cat([ouv_g * 2 - 1, torch.zeros_like(ouv_g[:, :1]), torch.ones_like(ouv_g[:, :1])], dim=-1).unsqueeze(0)
    rast = torch.zeros((1, texture_size, texture_size, 4), device="cuda", dtype=torch.float32)
    for i in range(0, of_g.shape[0], 100_000):
        rc, _ = dr.rasterize(ctx, uvs_r, of_g[i : i + 100_000], resolution=[texture_size, texture_size])
        rc[..., 3:4] += i
        rast = torch.where(rc[..., 3:4] > i, rc, rast)
    mask = rast[0, ..., 3] > 0
    valid_pos_cpu, mask_cpu = dr.interpolate(ov_g.unsqueeze(0), rast, of_g)[0][0][mask].detach().cpu(), mask.cpu().numpy()
    del ctx, uvs_r, rast, mask, ov_g, of_g, ouv_g
    _free_cuda(torch)

    n_valid = int(valid_pos_cpu.shape[0])
    v_g, f_g = orig_v_cpu.cuda(), orig_f_cpu.cuda()
    bvh, snapped_cpu = cumesh.cuBVH(v_g, f_g), torch.empty_like(valid_pos_cpu)
    for i in range(0, n_valid, _CHUNK_TEXELS):
        vp = valid_pos_cpu[i : i + _CHUNK_TEXELS].cuda()
        _, fid, uvw = bvh.unsigned_distance(vp, return_uvw=True)
        snapped_cpu[i : i + _CHUNK_TEXELS] = (v_g[f_g[fid.long()]] * uvw.unsqueeze(-1)).sum(dim=1).cpu()
        del vp, fid, uvw
    del bvh, v_g, f_g, valid_pos_cpu
    _free_cuda(torch)

    tc_g, tf_g, aabb0_g = tex_coords_cpu.cuda(), tex_feats_cpu.cuda(), aabb_cpu[0].cuda()
    b_coords = torch.cat([torch.zeros_like(tc_g[:, :1]), tc_g], dim=-1)
    vol_shape, n_ch = torch.Size([1, tf_g.shape[1], *grid_size_list]), int(tf_g.shape[1])
    flat_cpu = np.empty((n_valid, n_ch), dtype=np.float32)
    for i in range(0, n_valid, _CHUNK_TEXELS):
        sp = snapped_cpu[i : i + _CHUNK_TEXELS].cuda()
        grid = ((sp - aabb0_g) / voxel_size).reshape(1, -1, 3)
        flat_cpu[i : i + _CHUNK_TEXELS] = grid_sample_3d(tf_g, b_coords, shape=vol_shape, grid=grid, mode="trilinear").reshape(-1, n_ch).detach().cpu().numpy()
        del sp, grid
    del tc_g, tf_g, b_coords, aabb0_g, snapped_cpu
    _free_cuda(torch)

    attrs = np.zeros((texture_size, texture_size, n_ch), dtype=np.float32)
    attrs[mask_cpu] = flat_cpu
    del flat_cpu
    bc, met, rgh, alp = (np.clip(attrs[..., attr_layout[k]] * 255.0, 0, 255).astype(np.uint8) for k in ("base_color", "metallic", "roughness", "alpha"))
    del attrs
    m_inv = (~mask_cpu).astype(np.uint8)
    bc = t2i._dilatar_inpaint_seguro(bc, m_inv, 3.0, cv2.INPAINT_TELEA, dilate_iters=8)
    met, rgh, alp = (t2i._dilatar_inpaint_seguro(ch.squeeze(-1), m_inv, 1.0, cv2.INPAINT_TELEA, dilate_iters=8)[..., None] for ch in (met, rgh, alp))
    mat = trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.fromarray(np.concatenate([bc, alp], axis=-1)), baseColorFactor=np.array([255, 255, 255, 255], dtype=np.uint8),
        metallicRoughnessTexture=Image.fromarray(np.concatenate([np.zeros_like(met), rgh, met], axis=-1)),
        metallicFactor=1.0, roughnessFactor=1.0, alphaMode="OPAQUE", doubleSided=not remesh_applied,
    )
    v_np, f_np, uv_np, n_np = out_v_cpu.numpy().copy(), out_f_cpu.numpy().copy(), out_uv_cpu.numpy().copy(), out_n_cpu.numpy().copy()
    v_np[:, 1], v_np[:, 2], n_np[:, 1], n_np[:, 2], uv_np[:, 1] = v_np[:, 2].copy(), -v_np[:, 1].copy(), n_np[:, 2].copy(), -n_np[:, 1].copy(), 1.0 - uv_np[:, 1]
    trimesh.Trimesh(vertices=v_np, faces=f_np, vertex_normals=n_np, process=False, visual=trimesh.visual.TextureVisuals(uv=uv_np, material=mat)).export(str(dest_glb))
    return {"texture_size": int(texture_size), "glb": str(dest_glb), "glb_bytes": int(dest_glb.stat().st_size), "faces": int(f_np.shape[0]), "valid_texels": n_valid, "bake_wall_s": round(time.monotonic() - t0, 3), "bake_peak_vram_mib": round(torch.cuda.max_memory_allocated() / (1024**2), 1)}


def _run_stage4(run_dir: Path, decimation_target: int = 160_000) -> dict[str, Any]:
    import cumesh
    import numpy as np
    import torch
    import trimesh as _tm

    torch.cuda.reset_peak_memory_stats()
    t0 = time.monotonic()
    shp = torch.load(run_dir / "decoded_shape.pt", map_location="cpu", weights_only=False)
    tex = torch.load(run_dir / "tex_attrs.pt", map_location="cpu", weights_only=False)
    aabb_cpu, voxel_size = torch.tensor([[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]], dtype=torch.float32), float(tex["voxel_size"])
    grid_size = ((aabb_cpu[1] - aabb_cpu[0]) / voxel_size).round().int().tolist()

    mesh = cumesh.CuMesh()
    mesh.init(shp["vertices"].cuda(), shp["faces"].cuda())
    mesh.fill_holes(max_hole_perimeter=3e-2)
    vertices, faces = mesh.read()
    del mesh
    _free_cuda(torch)
    orig_v_cpu, orig_f_cpu = vertices.detach().cpu(), faces.detach().cpu()
    bvh, center, scale, resolution = cumesh.cuBVH(vertices, faces), aabb_cpu.cuda().mean(dim=0), (aabb_cpu[1] - aabb_cpu[0]).max().item(), max(grid_size)

    def _remesh_unwrap(verts_g, faces_g, bvh_g, use_rem_inner: bool):
        m = cumesh.CuMesh()
        kw = {"center": center, "scale": (resolution + 3.0) / resolution * scale, "resolution": resolution, "band": 1.0, "project_back": 0.9, "verbose": False, "bvh": bvh_g}
        try:
            m.init(*cumesh.remeshing.remesh_narrow_band_dc(verts_g, faces_g, **kw, remove_inner_faces=use_rem_inner))
        except TypeError:
            m.init(*cumesh.remeshing.remesh_narrow_band_dc(verts_g, faces_g, **kw))
        m.simplify(int(decimation_target), verbose=False)
        for nm, a_m, kw_m in (("remove_duplicate_faces", (), {}), ("remove_degenerate_faces", (), {}), ("repair_non_manifold_edges", (), {}), ("remove_small_connected_components", (1e-5,), {}), ("fill_holes", (), {"max_hole_perimeter": 0.25}), ("unify_face_orientations", (), {})):
            if hasattr(m, nm):
                try:
                    getattr(m, nm)(*a_m, **kw_m)
                except (RuntimeError, ValueError, TypeError) as exc:
                    sys.stderr.write(f"[trellis2_chunked_1024] aviso cumesh.{nm}: {exc}\n")
        ov, of, ouv, ovm = m.uv_unwrap(compute_charts_kwargs={"threshold_cone_half_angle_rad": float(np.radians(90.0)), "refine_iterations": 0, "global_iterations": 1, "smooth_strength": 1}, return_vmaps=True, verbose=False)
        m.compute_vertex_normals()
        on = m.read_vertex_normals()[ovm]
        tm_m = _tm.Trimesh(vertices=ov.detach().cpu().numpy(), faces=of.detach().cpu().numpy(), process=False)
        tm_m.merge_vertices(merge_tex=True, merge_norm=True)
        _, ec = np.unique(tm_m.edges_sorted, axis=0, return_counts=True)
        out = (ov.detach().cpu(), of.detach().cpu(), ouv.detach().cpu(), on.detach().cpu(), int((ec == 1).sum()), int(len(ec)))
        del m, ov, of, ouv, ovm, on
        _free_cuda(torch)
        return out

    out_v, out_f, out_uv, out_n, bo, tot = _remesh_unwrap(vertices, faces, bvh, True)
    if tot > 0 and (bo / float(tot) > 0.05 or bo > max(500, int(decimation_target * 0.015))):
        cand = _remesh_unwrap(vertices, faces, bvh, False)
        if cand[4] < bo:
            out_v, out_f, out_uv, out_n, bo, tot = cand
    del bvh, vertices, faces
    _free_cuda(torch)
    remesh_peak = round(torch.cuda.max_memory_allocated() / (1024**2), 1)

    res_2k = _bake_chunked_texture(out_v, out_f, out_uv, out_n, orig_v_cpu, orig_f_cpu, tex["coords"], tex["feats"], grid_size, aabb_cpu, voxel_size, tex["pbr_attr_layout"], 2048, True, run_dir / "modelo_2048.glb")
    best_glb = run_dir / "modelo.glb"
    shutil.copyfile(run_dir / "modelo_2048.glb", best_glb)
    res_4k: dict[str, Any] | None = None
    if res_2k["bake_peak_vram_mib"] < 3276.8:
        try:
            res_4k = _bake_chunked_texture(out_v, out_f, out_uv, out_n, orig_v_cpu, orig_f_cpu, tex["coords"], tex["feats"], grid_size, aabb_cpu, voxel_size, tex["pbr_attr_layout"], 4096, True, run_dir / "modelo_4096.glb")
            shutil.copyfile(run_dir / "modelo_4096.glb", best_glb)
        except (RuntimeError, ValueError, OSError) as exc:
            sys.stderr.write(f"[trellis2_chunked_1024] aviso bake 4096 falhou ({exc}); mantendo 2048\n")
            res_4k = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": True, "stage": "stage4", "n_tokens": int(tex["n_tokens"]), "res": int(tex["res"]),
        "faces": int(out_f.shape[0]), "glb": str(best_glb), "glb_bytes": int(best_glb.stat().st_size),
        "texture_size": 4096 if (res_4k and res_4k.get("glb")) else 2048, "bake_2048": res_2k, "bake_4096": res_4k,
        "wall_s": round(time.monotonic() - t0, 3), "peak_vram_mib": max(remesh_peak, res_2k["bake_peak_vram_mib"], float((res_4k or {}).get("bake_peak_vram_mib") or 0.0)),
    }


def executar_chunked_1024(
    imagem_path: Path | str, out_glb: Path | str, *, models_dir: Path | str, repo_dir: Path | str,
    run_dir: Path | str | None = None, seed: int = 42, max_tokens: int = 20000,
    decimation_target: int = 160000, keep_intermediates: bool = False,
) -> dict[str, Any]:
    """Executa pipeline 1024_cascade em 4 subprocessos isolados e grava ``out_glb``."""
    img_p, glb_p = Path(imagem_path).expanduser().resolve(), Path(out_glb).expanduser().resolve()
    mod_p, rep_p = Path(models_dir).expanduser().resolve(), Path(repo_dir).expanduser().resolve()
    glb_p.parent.mkdir(parents=True, exist_ok=True)
    quant = os.environ.get("FORGE3D_TRELLIS2_QUANT", "Q8_0").strip().upper() or "Q8_0"
    tmp_ctx = tempfile.TemporaryDirectory(prefix="f3d_t2_c1024_") if run_dir is None else None
    work_dir = Path(tmp_ctx.name) if tmp_ctx is not None else Path(run_dir).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"ok": False, "stages": {}}
    t_all = time.monotonic()
    try:
        for st in ("stage1", "stage2", "stage3", "stage4"):
            cmd = [sys.executable, str(Path(__file__).resolve()), "--stage", st, "--imagem", str(img_p), "--run-dir", str(work_dir), "--models-dir", str(mod_p), "--repo-dir", str(rep_p), "--seed", str(int(seed)), "--max-tokens", str(int(max_tokens)), "--decimation-target", str(int(decimation_target)), "--quant", quant]
            proc = subprocess.run(cmd, capture_output=False)
            st_json = work_dir / f"{st}_result.json"
            summary["stages"][st] = json.loads(st_json.read_text(encoding="utf-8")) if st_json.is_file() else {"ok": False, "exit_code": proc.returncode}
            if proc.returncode != 0 or not summary["stages"][st].get("ok"):
                summary.update({"failed_stage": st, "exit_code": proc.returncode, "total_wall_s": round(time.monotonic() - t_all, 3)})
                raise RuntimeError(f"trellis2_chunked_1024 falhou em {st}: {summary['stages'][st].get('error', f'exit {proc.returncode}')}")
        src_glb = work_dir / "modelo.glb"
        if not src_glb.is_file():
            raise RuntimeError(f"stage4 nao produziu {src_glb}")
        if src_glb.resolve() != glb_p:
            shutil.copyfile(src_glb, glb_p)
        st4 = summary["stages"]["stage4"]
        summary.update({
            "ok": True, "exit_code": 0, "glb": str(glb_p), "glb_bytes": int(glb_p.stat().st_size),
            "faces": int(st4.get("faces") or 0), "texture_size": int(st4.get("texture_size") or 2048),
            "n_tokens": int(st4.get("n_tokens") or 0), "total_wall_s": round(time.monotonic() - t_all, 3),
            "peak_vram_mib": max(float(s.get("peak_vram_mib") or 0.0) for s in summary["stages"].values()),
        })
        if not keep_intermediates and tmp_ctx is None:
            for nm in ("slats.pt", "decoded_shape.pt", "tex_attrs.pt", "modelo_2048.glb", "modelo_4096.glb"):
                (work_dir / nm).unlink(missing_ok=True)
        return summary
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="TRELLIS.2-4B 1024_cascade chunked subprocess worker")
    for fl, kw in (
        ("--stage", {"choices": ("orchestrate", "stage1", "stage2", "stage3", "stage4"), "default": "orchestrate"}),
        ("--imagem", {"required": True}), ("--out-glb", {"default": ""}), ("--run-dir", {"required": True}),
        ("--models-dir", {"required": True}), ("--repo-dir", {"required": True}), ("--quant", {"default": "Q8_0"}),
        ("--max-tokens", {"type": int, "default": 20000}), ("--seed", {"type": int, "default": 42}),
        ("--decimation-target", {"type": int, "default": 160000}), ("--keep-intermediates", {"action": "store_true"}),
    ):
        ap.add_argument(fl, **kw)
    args = ap.parse_args(argv)
    run_dir, mod_d, rep_d = Path(args.run_dir), Path(args.models_dir), Path(args.repo_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    if args.stage == "orchestrate":
        res = executar_chunked_1024(args.imagem, Path(args.out_glb) if args.out_glb else (run_dir / "modelo.glb"), models_dir=mod_d, repo_dir=rep_d, run_dir=run_dir, seed=args.seed, max_tokens=args.max_tokens, decimation_target=args.decimation_target, keep_intermediates=args.keep_intermediates)
        (run_dir / "result.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        return 0
    try:
        dispatch = {"stage1": lambda: _run_stage1(Path(args.imagem), run_dir, mod_d, rep_d, args.max_tokens, args.seed, args.quant), "stage2": lambda: _run_stage2(run_dir, mod_d, rep_d, args.quant), "stage3": lambda: _run_stage3(run_dir, mod_d, rep_d, args.quant), "stage4": lambda: _run_stage4(run_dir, args.decimation_target)}
        (run_dir / f"{args.stage}_result.json").write_text(json.dumps(dispatch[args.stage](), indent=2) + "\n", encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001 - worker registra erro em JSON + stderr
        res_err = {"ok": False, "stage": args.stage, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=12)}
        (run_dir / f"{args.stage}_result.json").write_text(json.dumps(res_err, indent=2) + "\n", encoding="utf-8")
        sys.stderr.write(f"[trellis2_chunked_1024 {args.stage}] FAILED: {res_err['error']}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
