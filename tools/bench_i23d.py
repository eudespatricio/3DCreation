"""Benchmark harness standalone de image-to-3D (Setup Onda 2).

Mede tempo por fase, pico de VRAM (``nvidia-smi`` + ``torch.cuda``), pico RSS de host,
contagem de triangulos, G1 nao-manifold, nitidez Laplaciana da ``baseColor`` e
cobertura de silhueta em 4 vistas ortograficas.

Uso:
    python tools/bench_i23d.py --imagem conceito.png --saida-dir /tmp/bench --modo baseline --json
    python tools/bench_i23d.py --modo triposg_probe --json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any




if __package__:
    from .bench_metricas import (  # noqa: F401
        RAIZ,
        _carregar_lod_qualidade,
        VramMonitor,
        laplacian_sharpness,
        extrair_basecolor_glb,
        silhouette_4view,
        medir_glb,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from bench_metricas import (  # noqa: F401
        RAIZ,
        _carregar_lod_qualidade,
        VramMonitor,
        laplacian_sharpness,
        extrair_basecolor_glb,
        silhouette_4view,
        medir_glb,
    )

if str(RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(RAIZ / "src"))


try:  # noqa: SIM105 - opcional em .venv leve sem numpy/cv2
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]

    _TEM_CV2 = True
except ImportError:
    cv2 = None
    np = None
    _TEM_CV2 = False


def _python_venv_i23d() -> Path:
    env = os.environ.get("FORGE3D_VENV_I23D")
    if env:
        return Path(env).expanduser().resolve() / "bin" / "python"
    padrao = Path.home() / ".cache" / "forge3d" / "venv-i23d" / "bin" / "python"
    return padrao if padrao.is_file() else Path(sys.executable)


def _vendor_triposr() -> Path:
    env = os.environ.get("FORGE3D_TRIPOSR")
    if env:
        return Path(env).expanduser().resolve()
    return Path.home() / ".cache" / "forge3d" / "vendor" / "TripoSR"


def probe_triposg() -> dict[str, Any]:
    """Sonda viabilidade de TripoSG (deps, VRAM livre, RAM de host e disco) sem falhar."""
    deps = ("torch", "diffusers", "huggingface_hub", "trimesh", "pymcubes", "diso")
    instalados: dict[str, bool] = {}
    for mod in deps:
        instalados[mod] = importlib.util.find_spec(mod) is not None

    # Sonda tambem na venv-i23d caso exista.
    py_i23d = _python_venv_i23d()
    instalados_i23d: dict[str, bool] = {}
    if py_i23d.is_file() and str(py_i23d) != sys.executable:
        codigo = (
            "import importlib.util, json; "
            f"mods = {list(deps)!r}; "
            "print(json.dumps({m: importlib.util.find_spec(m) is not None for m in mods}))"
        )
        try:
            proc = subprocess.run(
                [str(py_i23d), "-c", codigo], capture_output=True, text=True, timeout=20, check=False
            )
            if proc.returncode == 0 and proc.stdout.strip():
                instalados_i23d = json.loads(proc.stdout.strip().splitlines()[-1])
        except (OSError, ValueError, subprocess.SubprocessError):
            instalados_i23d = {}

    ram_total_mb: int | None = None
    ram_disp_mb: int | None = None
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for ln in meminfo.read_text(encoding="utf-8").splitlines():
            if ln.startswith("MemTotal:"):
                ram_total_mb = int(ln.split()[1]) // 1024
            elif ln.startswith("MemAvailable:"):
                ram_disp_mb = int(ln.split()[1]) // 1024

    vram_total_mb: int | None = None
    vram_livre_mb: int | None = None
    exe_smi = shutil.which("nvidia-smi")
    if exe_smi:
        try:
            proc = subprocess.run(
                [exe_smi, "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                t_s, f_s = proc.stdout.strip().splitlines()[0].split(",")
                vram_total_mb = int(t_s.strip())
                vram_livre_mb = int(f_s.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    uso_disco = shutil.disk_usage(Path.home())
    cache_hf = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    pesos_presentes = (cache_hf / "models--VAST-AI--TripoSG").is_dir()

    vram_ok = vram_total_mb is not None and vram_total_mb >= 7500
    ram_ok = ram_disp_mb is not None and ram_disp_mb >= 10000
    deps_ok = all(instalados_i23d.get(d, instalados.get(d, False)) for d in deps)
    return {
        "ok": True,
        "modo": "triposg_probe",
        "viavel_local": bool(vram_ok and ram_ok and deps_ok and pesos_presentes),
        "dependencias_atual": instalados,
        "dependencias_venv_i23d": instalados_i23d,
        "pesos_cache_hf": pesos_presentes,
        "vram_total_mb": vram_total_mb,
        "vram_livre_mb": vram_livre_mb,
        "ram_total_mb": ram_total_mb,
        "ram_disponivel_mb": ram_disp_mb,
        "disco_livre_gb": round(uso_disco.free / (1024**3), 2),
        "requisitos_estimados": {"vram_min_mb": 8000, "ram_min_mb": 12000, "disco_gb": 8.0},
    }


def _rodar_hf_trellis(imagem: Path, saida_dir: Path) -> dict[str, Any]:
    token_path = Path.home() / ".cache" / "huggingface" / "token"
    token = token_path.read_text(encoding="utf-8").strip() if token_path.is_file() else None
    try:
        from gradio_client import Client, handle_file  # type: ignore[import-not-found]
    except ImportError as exc:
        return {
            "ok": False,
            "modo": "hf_trellis",
            "erro": f"gradio_client ausente no ambiente: {exc}",
        }

    t0 = time.monotonic()
    ultimo_erro = ""
    for space in ("microsoft/TRELLIS", "microsoft/TRELLIS.2"):
        try:
            client = Client(space, hf_token=token) if token else Client(space)
            saida = client.predict(handle_file(str(imagem)))
            return {
                "ok": True,
                "modo": "hf_trellis",
                "space": space,
                "saida_bruta": str(saida),
                "phases_s": {"hf_trellis": round(time.monotonic() - t0, 3)},
                "total_s": round(time.monotonic() - t0, 3),
            }
        except Exception as exc:  # noqa: BLE001 - Space remoto pode oscilar ou exigir fila
            ultimo_erro = f"{space}: {type(exc).__name__}: {exc}"
    return {
        "ok": False,
        "modo": "hf_trellis",
        "erro": ultimo_erro,
        "phases_s": {"hf_trellis": round(time.monotonic() - t0, 3)},
    }


def _rodar_local_i23d(
    imagem: Path,
    saida_dir: Path,
    *,
    modo: str,
    resolucao_silhueta: int,
    sem_blender: bool,
) -> dict[str, Any]:
    saida_dir.mkdir(parents=True, exist_ok=True)
    phases_s: dict[str, float] = {}
    py = _python_venv_i23d()
    env = dict(os.environ)
    vendor = _vendor_triposr()
    if vendor.is_dir():
        env["PYTHONPATH"] = str(vendor) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )

    imagem_entrada = imagem
    pose_info: dict[str, Any] | None = None
    if modo == "hq" and (RAIZ / "tools" / "pose_guard.py").is_file():
        t_pg = time.monotonic()
        pg_json = saida_dir / "pose_guard.json"
        subprocess.run(
            [
                str(py),
                str(RAIZ / "tools" / "pose_guard.py"),
                "--imagem",
                str(imagem),
                "--resultado",
                str(pg_json),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
            check=False,
        )
        phases_s["pose_guard"] = round(time.monotonic() - t_pg, 3)
        if pg_json.is_file():
            pose_info = json.loads(pg_json.read_text(encoding="utf-8"))

    t_i23d = time.monotonic()
    i23d_dir = saida_dir / "bruto"
    i23d_dir.mkdir(parents=True, exist_ok=True)
    i23d_json = i23d_dir / "i23d_resultado.json"
    rembg_modelo = "u2net" if modo == "baseline" else "birefnet-general"
    cmd_i23d = [
        str(py),
        str(RAIZ / "tools" / "i23d_infer.py"),
        "--imagem",
        str(imagem_entrada),
        "--saida-dir",
        str(i23d_dir),
        "--resultado",
        str(i23d_json),
        "--remover-fundo",
        "--rembg-modelo",
        rembg_modelo,
    ]
    proc = subprocess.run(cmd_i23d, capture_output=True, text=True, env=env, timeout=600, check=False)
    phases_s["i23d"] = round(time.monotonic() - t_i23d, 3)

    if proc.returncode != 0 or not i23d_json.is_file():
        return {
            "ok": False,
            "modo": modo,
            "phases_s": phases_s,
            "erro": (proc.stderr or proc.stdout or f"exit {proc.returncode}")[-1500:],
        }

    i23d_res = json.loads(i23d_json.read_text(encoding="utf-8"))
    if not i23d_res.get("ok"):
        return {"ok": False, "modo": modo, "phases_s": phases_s, "erro": i23d_res.get("erro")}

    input_png = i23d_dir / "input.png"
    delight_info: dict[str, Any] | None = None
    origem_textura = "input.png"
    metallic_hint = ""
    roughness_hint = ""
    if modo == "hq" and input_png.is_file() and (RAIZ / "tools" / "delight.py").is_file():
        t_dl = time.monotonic()
        dl_json = i23d_dir / "delight_resultado.json"
        subprocess.run(
            [
                str(py),
                str(RAIZ / "tools" / "delight.py"),
                "--imagem",
                str(input_png),
                "--saida-albedo",
                str(i23d_dir / "input_delit.png"),
                "--saida-metallic",
                str(i23d_dir / "metallic_hint.png"),
                "--saida-roughness",
                str(i23d_dir / "roughness_hint.png"),
                "--resultado",
                str(dl_json),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
            check=False,
        )
        phases_s["delight"] = round(time.monotonic() - t_dl, 3)
        if dl_json.is_file():
            delight_info = json.loads(dl_json.read_text(encoding="utf-8"))
            if (i23d_dir / "input_delit.png").is_file():
                origem_textura = "input_delit.png"
            if (i23d_dir / "metallic_hint.png").is_file():
                metallic_hint = "metallic_hint.png"
            if (i23d_dir / "roughness_hint.png").is_file():
                roughness_hint = "roughness_hint.png"

    glb_final = i23d_dir / "modelo.glb"
    blender_exe = None if sem_blender else shutil.which("blender")
    if blender_exe and (RAIZ / "blender" / "postprocess.py").is_file():
        t_bl = time.monotonic()
        modelo_meta: dict[str, Any] = {
            "schema": "forge3d/bruto-arquivo@1",
            "arquivo": "modelo.glb",
            "canonicalizar": True,
            "textura_px": 1024,
            "pivos": {},
        }
        if origem_textura and (i23d_dir / origem_textura).is_file():
            modelo_meta["origem_textura"] = origem_textura
        if metallic_hint:
            modelo_meta["metallic_hint"] = metallic_hint
        if roughness_hint:
            modelo_meta["roughness_hint"] = roughness_hint
        (i23d_dir / "modelo.json").write_text(
            json.dumps(modelo_meta, sort_keys=True, indent=1) + "\n", encoding="utf-8"
        )
        post_dir = saida_dir / "final"
        post_dir.mkdir(parents=True, exist_ok=True)
        job_json = saida_dir / "job.json"
        post_res = post_dir / "resultado.json"
        job_json.write_text(
            json.dumps(
                {
                    "bruto_dir": str(i23d_dir),
                    "bruto_arquivo": "modelo.json",
                    "saida_dir": str(post_dir),
                    "saida_resultado": str(post_res),
                    "perfil": {"perfil": "godot4", "unidades": {"escala_saida": 1.0}, "colisao": {"max_partes": 4}},
                    "item": {
                        "id": "bench.asset.01",
                        "tipo": "prop_estatico",
                        "altura_metros": 1.0,
                        "pivot": "base",
                        "limite_triangulos": 12000 if modo == "hq" else 6000,
                        "colisao": "none",
                        "lod": [100],
                    },
                    "nome_base": "bench.asset.01",
                    "nome_arquivo": "bench.asset.01.glb",
                    "clipes": [],
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        bp = subprocess.run(
            [
                blender_exe,
                "--background",
                "--factory-startup",
                "--python",
                str(RAIZ / "blender" / "postprocess.py"),
                "--",
                str(job_json),
            ],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        phases_s["blender_postprocess"] = round(time.monotonic() - t_bl, 3)
        candidato = post_dir / "bench.asset.01.glb"
        if bp.returncode == 0 and candidato.is_file():
            glb_final = candidato

    metricas_glb = medir_glb(glb_final, resolucao=resolucao_silhueta)
    return {
        "ok": True,
        "modo": modo,
        "phases_s": phases_s,
        "total_s": round(sum(phases_s.values()), 3),
        "vram_torch_max_allocated_mb": i23d_res.get("vram_pico_mb"),
        "vram_torch_reserved_mb": i23d_res.get("vram_reservada_mb"),
        "rembg_modelo": i23d_res.get("rembg_modelo"),
        "rembg_fallback": i23d_res.get("rembg_fallback"),
        "pose_guard": pose_info,
        "delight": delight_info,
        **metricas_glb,
    }


def _args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Benchmark standalone image-to-3D (Forge3D)")
    p.add_argument("--imagem", default="", help="imagem de entrada PNG/JPG")
    p.add_argument("--saida-dir", default="/tmp/forge3d_bench_i23d")
    p.add_argument(
        "--modo",
        default="baseline",
        choices=["baseline", "hq", "hf_trellis", "triposg_probe"],
    )
    p.add_argument("--resolucao-silhueta", type=int, default=256)
    p.add_argument("--sem-blender", action="store_true")
    p.add_argument("--json", action="store_true", help="imprime resultado JSON no stdout")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(argv)
    saida_dir = Path(args.saida_dir).expanduser().resolve()

    if args.modo == "triposg_probe":
        relatorio = probe_triposg()
    else:
        if not args.imagem:
            raise SystemExit(f"erro: --imagem e obrigatorio no modo {args.modo}")
        imagem = Path(args.imagem).expanduser().resolve()
        if not imagem.is_file():
            raise SystemExit(f"erro: imagem nao encontrada: {imagem}")

        t0 = time.monotonic()
        with VramMonitor() as mon:
            if args.modo == "hf_trellis":
                relatorio = _rodar_hf_trellis(imagem, saida_dir)
            else:
                relatorio = _rodar_local_i23d(
                    imagem,
                    saida_dir,
                    modo=args.modo,
                    resolucao_silhueta=args.resolucao_silhueta,
                    sem_blender=args.sem_blender,
                )
        relatorio.update(mon.resumo())
        relatorio["wall_total_s"] = round(time.monotonic() - t0, 3)

    rss_children_mb = round(
        resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0, 2
    )
    rss_self_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
    relatorio["host_peak_rss_children_mb"] = rss_children_mb
    relatorio["host_peak_rss_self_mb"] = rss_self_mb

    if args.modo != "triposg_probe":
        saida_dir.mkdir(parents=True, exist_ok=True)
        (saida_dir / "bench_resultado.json").write_text(
            json.dumps(relatorio, sort_keys=True, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    if args.json:
        print(json.dumps(relatorio, sort_keys=True, indent=1, ensure_ascii=False))
    else:
        print(
            f"modo={relatorio.get('modo')} ok={relatorio.get('ok')} "
            f"total_s={relatorio.get('total_s', relatorio.get('wall_total_s'))} "
            f"tris={relatorio.get('triangulos')} g1={relatorio.get('g1_nao_manifold')} "
            f"rss_mb={rss_children_mb}"
        )
    return 0 if relatorio.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
