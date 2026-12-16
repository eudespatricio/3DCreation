""" shim trellis cena."""

from __future__ import annotations

import stat
import sys
from pathlib import Path


def setup_offline_trellis2_shim(base_dir: Path, log_path: Path | None = None) -> dict[str, str]:
    """Create a zero-GPU, zero-network offline local TRELLIS.2 shim for `MeshProvider`."""
    t2_dir = base_dir / "trellis2"
    venv_bin, site_dir = t2_dir / "venv" / "bin", base_dir / "trellis2_site"
    venv_bin.mkdir(parents=True, exist_ok=True)
    site_dir.mkdir(parents=True, exist_ok=True)
    (t2_dir / "repo" / "trellis2_gguf").mkdir(parents=True, exist_ok=True)
    (t2_dir / "cuda128" / "lib").mkdir(parents=True, exist_ok=True)
    models = t2_dir / "models"
    for rel in (
        "Trellis2/pipeline.json",
        "Trellis2/decoders/Stage1/ss_dec_conv3d_16l8_fp16.safetensors",
        "Trellis2/decoders/Stage2/shape_dec_next_dc_f16c32_fp16.safetensors",
        "Trellis2/decoders/Stage2/tex_dec_next_dc_f16c32_fp16.safetensors",
        "Trellis2/refiner/ss_flow_img_dit_1_3B_64_bf16.safetensors",
        "Trellis2/shape/slat_flow_img2shape_dit_1_3B_512_bf16.safetensors",
        "Trellis2/texture/slat_flow_imgshape2tex_dit_1_3B_512_bf16.safetensors",
    ):
        p = models / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    (models / "facebook" / "dinov3-vitl16-pretrain-lvd1689m").mkdir(parents=True, exist_ok=True)

    (site_dir / "torch").mkdir(parents=True, exist_ok=True)
    (site_dir / "torch" / "__init__.py").write_text(
        "__version__ = '2.9.1+e2e'\nclass cuda:\n    @staticmethod\n    def is_available(): return True\n", encoding="utf-8"
    )
    for mod_name in ("o_voxel", "flex_gemm", "nvdiffrast", "cumesh"):
        (site_dir / f"{mod_name}.py").write_text("", encoding="utf-8")

    py_shim = venv_bin / "python"
    py_shim.write_text(
        "\n".join([
            "#!/bin/sh",
            f"PYTHONPATH={str(site_dir)!r}:\"${{PYTHONPATH:-}}\"",
            "export PYTHONPATH",
            f"exec {sys.executable!r} \"$@\"",
            "",
        ]),
        encoding="utf-8",
    )
    py_shim.chmod(py_shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    repo_root = str(Path(__file__).resolve().parents[2])
    infer_stub = base_dir / "trellis2_infer_stub.py"
    stub_lines = [
        "import argparse, json, shutil, sys",
        "from pathlib import Path",
        f"sys.path.insert(0, {repo_root!r})",
        "from tests.e2e._helpers_scenarios import write_dense_humanoid_glb",
        "p = argparse.ArgumentParser()",
        "for flag, dflt in (('--imagem', None), ('--saida-dir', None), ('--resultado', None), ('--modelo', 'microsoft/TRELLIS.2-4B'), ('--quant', 'BF16'), ('--pipeline-type', '512'), ('--steps', '25'), ('--decimation-target', '80000'), ('--texture-size', '2048')):",
        "    p.add_argument(flag, required=(dflt is None), default=dflt)",
        "args, _ = p.parse_known_args()",
        "out = Path(args.saida_dir)",
        "out.mkdir(parents=True, exist_ok=True)",
        "write_dense_humanoid_glb(out / 'modelo.glb', height=1.8)",
        "if Path(args.imagem).is_file() and Path(args.imagem).resolve() != (out / 'input.png').resolve():",
        "    shutil.copyfile(args.imagem, out / 'input.png')",
    ]
    if log_path is not None:
        stub_lines.append(
            f"Path({str(log_path)!r}).write_text(json.dumps({{'modelo': args.modelo, 'quant': args.quant, 'pipeline_type': args.pipeline_type, 'steps': args.steps, 'decimation_target': args.decimation_target, 'texture_size': args.texture_size}}), encoding='utf-8')"
        )
    stub_lines.append(
        "Path(args.resultado).write_text(json.dumps({'ok': True, 'provedor': 'trellis2_local', 'modelo': args.modelo, 'arquivo': 'modelo.glb', 'faces': 180}), encoding='utf-8')"
    )
    stub_lines.append("")
    infer_stub.write_text("\n".join(stub_lines), encoding="utf-8")
    return {
        "FORGE3D_MODELO_MESH": "trellis2",
        "FORGE3D_TRELLIS2_DIR": str(t2_dir),
        "FORGE3D_TRELLIS2_SCRIPT": str(infer_stub),
        "FORGE3D_I23D_DEVICE": "cuda:0",
        "FORGE3D_VRAM_MINIMA_MB": "0",
        "FORGE3D_POSE_GUARD": "off",
        "FORGE3D_DELIGHT": "0",
    }
