"""Orquestracao em subprocesso isolado para TRELLIS.2-4B local (MIT, D18/D26/D29/I9)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import paths
from ..errors import ForgeError, erro_licenca, erro_provider_run
from . import concept_preflight as _preflight
from . import mesh_diag as _diag
from . import mesh_trellis_worker as _worker
from .mesh_templates import ler_json_obrigatorio


from .trellis_opcoes import (  # noqa: F401
    _QUANTS_VALIDAS,
    _PIPELINE_TYPES_VALIDOS,
    _STEP_CACHE_MODOS,
    _TIPOS_ORGANICOS_STEP_CACHE,
    _TAGS_SUB_ORGANICAS,
    _TAGS_EXATAS_ORGANICAS,
    _ATTN_BACKENDS_VALIDOS,
    _FLAG_AUTO_BOOL,
    _MULTIVIEW_BACK_MODOS,
    _COMPILE_MODOS,
    _SDNQ_MODOS,
    _TO_GLB_PERFIS,
    _TIPOS_PROP_SUAVE_TEX_CFG,
    _TIPOS_ORG_CHAR_TEX_CFG,
    _CUES_ORG_CHAR_TEX_CFG,
    _TAGS_EXATAS_CHAR_TEX_CFG,
    quant_trellis2,
    pipeline_type_trellis2,
    steps_trellis2,
    _passo_estagio_env,
    steps_por_estagio_trellis2,
    _eh_item_organico_ou_ultra,
    step_cache_trellis2,
    step_cache_thresh_trellis2,
    keep_loaded_trellis2,
    pin_memory_trellis2,
    multiview_back_trellis2,
    compile_trellis2,
    sdnq_trellis2,
    perfil_to_glb_trellis2,
    attn_backend_trellis2,
    shape_guidance_trellis2,
    tex_guidance_trellis2,
    remesh_project_trellis2,
    calcular_decimation_target,
    texture_size_trellis2,
)
from .trellis_cache import (  # noqa: F401
    _hash_arquivo_curto,
    _thresh_canonico_tag,
    cache_tag_trellis2,
)
from .trellis_entrada import (  # noqa: F401
    _carregar_cutout_clean,
    _recorte_emergencia_pil_em_disco,
    _rgba_tem_fg,
    _recortar_rgba_se_opaco,
    _preparar_inputs_locais,
    _preparar_back_local,
)

MODELO_TRELLIS_PADRAO = "microsoft/TRELLIS.2-4B"

MODELOS_TRELLIS_MIT: dict[str, str] = {
    "microsoft/TRELLIS.2-4B": "microsoft/TRELLIS.2-4B",
    "TRELLIS.2-4B": "microsoft/TRELLIS.2-4B",
    "microsoft/TRELLIS.2": "microsoft/TRELLIS.2-4B",
    "TRELLIS.2": "microsoft/TRELLIS.2-4B",
    "trellis2": "microsoft/TRELLIS.2-4B",
    "trellis": "microsoft/TRELLIS.2-4B",
    "JeffreyXiang/TRELLIS.2-4B": "JeffreyXiang/TRELLIS.2-4B",
    "TencentARC/Pixal3D": "TencentARC/Pixal3D",
    "Pixal3D": "TencentARC/Pixal3D",
    "microsoft/TRELLIS-image-large": "microsoft/TRELLIS-image-large",
    "JeffreyXiang/TRELLIS-image-large": "JeffreyXiang/TRELLIS-image-large",
    "TRELLIS-image-large": "microsoft/TRELLIS-image-large",
}

_MAPA_MIT_NORM: dict[str, str] = {k.lower(): v for k, v in MODELOS_TRELLIS_MIT.items()}
PYTORCH_ALLOC_CONF_PADRAO = "expandable_segments:True,max_split_size_mb:512"
_DIAGNOSTICO_TRELLIS2: dict[tuple[str, str, str], dict[str, Any]] = {}
_WARM_WORKER_LOCK = threading.RLock()
_WARM_WORKER_OVERRIDE: bool | None = None
_ORIG_SUBPROCESS_RUN = subprocess.run
encerrar_worker_trellis2 = _worker.encerrar_worker_trellis2


def _dir_t2(env_var: str, sub: str | None = None) -> Path:
    env = os.environ.get(env_var, "").strip()
    if env:
        return Path(env).expanduser().resolve()
    base = dir_trellis2() if sub else Path.home() / ".cache" / "forge3d" / "trellis2"
    return base / sub if sub else base


def dir_trellis2() -> Path:
    """Diretorio raiz da instalacao isolada do TRELLIS.2 local."""
    return _dir_t2("FORGE3D_TRELLIS2_DIR")


def dir_venv_trellis2() -> Path:
    return _dir_t2("FORGE3D_VENV_TRELLIS2", "venv")


def dir_repo_trellis2() -> Path:
    return _dir_t2("FORGE3D_TRELLIS2_REPO", "repo")


def dir_models_trellis2() -> Path:
    return _dir_t2("FORGE3D_TRELLIS2_MODELS", "models")


def _script_trellis2(env_var: str, nome: str) -> Path:
    env = os.environ.get(env_var, "").strip()
    if env:
        return Path(env).expanduser().resolve()
    em_dados = paths.raiz_dados() / "tools" / nome
    if em_dados.is_file() or "FORGE3D_ROOT" in os.environ:
        return em_dados
    cand = Path(__file__).resolve().parents[3] / "tools" / nome
    return cand if cand.is_file() else em_dados


def script_trellis2_infer() -> Path:
    return _script_trellis2("FORGE3D_TRELLIS2_SCRIPT", "trellis2_infer.py")


def script_trellis2_worker() -> Path:
    """Resolve o caminho de ``tools/trellis2_worker.py``."""
    return _script_trellis2("FORGE3D_TRELLIS2_WORKER_SCRIPT", "trellis2_worker.py")


@contextlib.contextmanager
def usar_warm_worker(ativo: bool) -> Iterator[None]:
    """Sobrepoe temporariamente ``warm_worker_ativo()`` no processo atual sob lock."""
    global _WARM_WORKER_OVERRIDE
    with _WARM_WORKER_LOCK:
        anterior = _WARM_WORKER_OVERRIDE
        _WARM_WORKER_OVERRIDE = bool(ativo)
    try:
        yield
    finally:
        with _WARM_WORKER_LOCK:
            _WARM_WORKER_OVERRIDE = anterior


def warm_worker_ativo() -> bool:
    """Indica se o modo warm worker persistente do TRELLIS.2 esta habilitado."""
    with _WARM_WORKER_LOCK:
        if _WARM_WORKER_OVERRIDE is not None:
            return bool(_WARM_WORKER_OVERRIDE)
    raw = os.environ.get("FORGE3D_TRELLIS2_WARM_WORKER", "").strip().lower()
    if raw in ("0", "false", "off", "nao"):
        return False
    return raw in ("", "auto", "1", "true", "sim", "on")


def validar_modelo_trellis_licenca(modelo: str | None = None) -> str:
    """Valida ``FORGE3D_I23D_TRELLIS_MODEL`` contra a allowlist comercial MIT (D18/I7)."""
    bruto = modelo if modelo is not None else os.environ.get("FORGE3D_I23D_TRELLIS_MODEL", MODELO_TRELLIS_PADRAO)
    chave = str(bruto or "").strip() or MODELO_TRELLIS_PADRAO
    canon = _MAPA_MIT_NORM.get(chave.lower())
    if canon is None:
        raise erro_licenca(
            f"FORGE3D_I23D_TRELLIS_MODEL={chave!r} fora da allowlist comercial MIT (D18). Aceitos: {', '.join(sorted(MODELOS_TRELLIS_MIT))}",
            modelo=chave,
        )
    return canon


def pesos_trellis2_ok(
    models_dir: Path | None = None,
    quant: str | None = None,
    pipe_type: str | None = None,
) -> tuple[bool, str]:
    """Valida presenca dos checkpoints locais do TRELLIS.2 para ``quant`` e ``pipe_type``."""
    try:
        q = (quant if quant is not None else quant_trellis2()).strip().upper()
        if q not in _QUANTS_VALIDAS:
            raise ValueError(f"quant invalido: {q!r}")
        pt = (pipe_type if pipe_type is not None else pipeline_type_trellis2()).strip().lower()
        if pt not in _PIPELINE_TYPES_VALIDOS:
            raise ValueError(f"pipeline_type invalido: {pt!r}")
    except ValueError as exc:
        return False, str(exc)

    raiz = (models_dir or dir_models_trellis2()).expanduser().resolve()
    ext = ".safetensors" if q == "BF16" else f"_{q}.gguf"
    obrigatorios = [
        raiz / "Trellis2" / "pipeline.json",
        raiz / "Trellis2" / "decoders" / "Stage1" / "ss_dec_conv3d_16l8_fp16.safetensors",
        raiz / "Trellis2" / "decoders" / "Stage2" / "shape_dec_next_dc_f16c32_fp16.safetensors",
        raiz / "Trellis2" / "decoders" / "Stage2" / "tex_dec_next_dc_f16c32_fp16.safetensors",
        raiz / "Trellis2" / "refiner" / f"ss_flow_img_dit_1_3B_64_bf16{ext}",
        raiz / "Trellis2" / "shape" / f"slat_flow_img2shape_dit_1_3B_512_bf16{ext}",
        raiz / "Trellis2" / "texture" / f"slat_flow_imgshape2tex_dit_1_3B_512_bf16{ext}",
    ]
    if pt in ("1024_cascade", "1024_cascade_chunked"):
        obrigatorios.extend([
            raiz / "Trellis2" / "shape" / f"slat_flow_img2shape_dit_1_3B_1024_bf16{ext}",
            raiz / "Trellis2" / "texture" / f"slat_flow_imgshape2tex_dit_1_3B_1024_bf16{ext}",
        ])
    faltando = [str(p) for p in obrigatorios if not p.is_file()]
    dinov3_cands = (
        raiz / "facebook" / "dinov3-vitl16-pretrain-lvd1689m",
        raiz / "Trellis2" / "dinov3" / "facebook" / "dinov3-vitl16-pretrain-lvd1689m",
        raiz / "Aero-Ex" / "Dinov3" / "facebook" / "dinov3-vitl16-pretrain-lvd1689m",
    )
    if not any(d.is_dir() for d in dinov3_cands):
        faltando.append(str(dinov3_cands[0]))
    if faltando:
        return False, f"pesos TRELLIS.2 ({q}/{pt}) ausentes: {faltando[0]}"
    return True, f"ok ({q}/{pt})"


def trellis2_local_instalado() -> bool:
    """Verifica sem subprocesso se a instalacao local TRELLIS.2 esta completa no disco."""
    venv_py = dir_venv_trellis2() / "bin" / "python"
    repo_pkg = dir_repo_trellis2() / "trellis2_gguf"
    script = script_trellis2_infer()
    if not (venv_py.is_file() and repo_pkg.is_dir() and script.is_file()):
        return False
    return pesos_trellis2_ok()[0]


def env_subprocesso_trellis2(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Monta ambiente do subprocesso propagando ``cuda128/lib`` via ``LD_LIBRARY_PATH``."""
    env = dict(os.environ if base_env is None else base_env)
    cuda_lib = dir_trellis2() / "cuda128" / "lib"
    if cuda_lib.is_dir():
        cuda_str = str(cuda_lib)
        prev = env.get("LD_LIBRARY_PATH", "").strip()
        partes = [p for p in prev.split(os.pathsep) if p] if prev else []
        if cuda_str not in partes:
            env["LD_LIBRARY_PATH"] = os.pathsep.join([cuda_str, *partes]) if partes else cuda_str
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("PYTORCH_ALLOC_CONF", PYTORCH_ALLOC_CONF_PADRAO)
    env.setdefault("PYTORCH_CUDA_ALLOC_CONF", PYTORCH_ALLOC_CONF_PADRAO)
    env.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
    env.setdefault("ATTN_BACKEND", "flash_attn")
    return env


def diagnostico_trellis2() -> dict[str, Any]:
    """Sonda kernels CUDA e torch da venv TRELLIS.2 via subprocesso (I9/D26)."""
    venv = dir_venv_trellis2()
    repo = dir_repo_trellis2()
    script = script_trellis2_infer()
    chave = (str(venv), str(repo), str(script))
    if chave in _DIAGNOSTICO_TRELLIS2:
        return _DIAGNOSTICO_TRELLIS2[chave]

    python = venv / "bin" / "python"
    if not python.is_file():
        res: dict[str, Any] = {"ok": False, "razao": f"P3: venv TRELLIS.2 ausente em {venv}"}
    elif not (repo / "trellis2_gguf").is_dir():
        res = {"ok": False, "razao": f"P3: pacote trellis2_gguf ausente em {repo}"}
    elif not script.is_file():
        res = {"ok": False, "razao": f"P3: script TRELLIS.2 ausente em {script}"}
    else:
        codigo = "import json, importlib.util as iu; any(iu.find_spec(n) for n in ('nvdiffrast','_nvdiffrast_c','nvdiffrec_render','nvdiffrec')) and exit('backend restrito'); import torch, raster_uv, o_voxel, flex_gemm, cumesh; print(json.dumps({'torch': torch.__version__, 'cuda': bool(torch.cuda.is_available())}))"
        try:
            proc = _diag.subproc_run([str(python), "-c", codigo], capture_output=True, text=True, timeout=180, env=env_subprocesso_trellis2())
            linha = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.strip().startswith("{")), "")
            info = json.loads(linha) if linha else {}
            if proc.returncode != 0 or not info:
                det = (proc.stderr or proc.stdout or "").strip().splitlines()
                res = {"ok": False, "razao": "P3: falha ao importar TRELLIS.2 na venv: " + (det[-1] if det else f"exit {proc.returncode}")}
            elif not info.get("cuda"):
                res = {"ok": False, "razao": "P3: venv TRELLIS.2 sem CUDA disponivel"}
            else:
                res = {"ok": True, "torch": info.get("torch"), "cuda": True}
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            res = {"ok": False, "razao": f"P3: falha ao diagnosticar venv TRELLIS.2: {exc}"}

    _DIAGNOSTICO_TRELLIS2[chave] = res
    return res


def preflight_trellis2() -> tuple[bool, str]:
    """Preflight completo para TRELLIS.2 local: licenca, params, GPU/CUDA, pesos e VRAM."""
    try:
        validar_modelo_trellis_licenca()
        quant, pipe_type = quant_trellis2(), pipeline_type_trellis2()
        steps_por_estagio_trellis2()
        step_cache_trellis2()
        step_cache_thresh_trellis2()
        keep_loaded_trellis2()
        pin_memory_trellis2()
        multiview_back_trellis2()
        compile_trellis2()
        sdnq_trellis2()
        perfil_to_glb_trellis2()
        attn_backend_trellis2()
        shape_guidance_trellis2()
        tex_guidance_trellis2()
        remesh_project_trellis2()
        calcular_decimation_target({})
        texture_size_trellis2()
        if warm_worker_ativo():
            _worker.max_jobs_worker()
    except ForgeError as exc:
        return False, exc.mensagem
    except ValueError as exc:
        return False, f"P3: {exc}"

    if _diag.facade_attr("_device", _diag._device)().startswith("cpu"):
        return False, "P3: TRELLIS.2 local requer GPU CUDA (CPU nao suportado)"
    diag = diagnostico_trellis2()
    if not diag.get("ok"):
        return False, str(diag.get("razao") or "P3: diagnostico TRELLIS.2 falhou")
    ok_pesos, razao_pesos = pesos_trellis2_ok(quant=quant, pipe_type=pipe_type)
    if not ok_pesos:
        return False, f"P3: {razao_pesos}"
    livre, vram_min = _diag.facade_attr("_vram_livre_mb", _diag._vram_livre_mb)(), _diag.facade_attr("_vram_minima_mb", _diag._vram_minima_mb)()
    if livre is not None and livre < vram_min:
        return False, f"P3: VRAM livre {livre} MiB < {vram_min} MiB exigidos"
    return True, f"pronto (TRELLIS.2 local {quant}/{pipe_type}, torch {diag.get('torch', '?')}, venv {dir_venv_trellis2().name})"


def executar_i23d_trellis2_local(
    item: dict[str, Any],
    destino: Path,
    imagem: Path,
    env: dict[str, str],
    gpu_lock_factory: Callable[[], Any] | None = None,
    imagem_back: Path | None = None,
) -> dict[str, Any]:
    """Executa TRELLIS.2-4B local em subprocesso isolado via ``tools/trellis2_infer.py`` (I9)."""
    from . import LICENCAS

    modelo_canon = validar_modelo_trellis_licenca()
    if _diag.facade_attr("_device", _diag._device)().startswith("cpu"):
        raise erro_provider_run("TRELLIS.2 local requer GPU CUDA (CPU nao suportado)", id=item.get("id"), modelo="trellis")

    venv_py, repo_dir, models_dir, script = dir_venv_trellis2() / "bin" / "python", dir_repo_trellis2(), dir_models_trellis2(), script_trellis2_infer()
    if not venv_py.is_file():
        raise erro_provider_run(f"venv TRELLIS.2 ausente em {dir_venv_trellis2()}", id=item.get("id"), modelo="trellis")
    if not (repo_dir / "trellis2_gguf").is_dir():
        raise erro_provider_run(f"pacote trellis2_gguf ausente em {repo_dir}", id=item.get("id"), modelo="trellis")
    if not script.is_file():
        raise erro_provider_run(f"script trellis2_infer.py ausente em {script}", id=item.get("id"), modelo="trellis")

    try:
        quant, pipe_type, steps = quant_trellis2(), pipeline_type_trellis2(), steps_trellis2(item)
        ss_steps, shape_steps, tex_steps = steps_por_estagio_trellis2(item)
        step_cache, step_cache_thresh = step_cache_trellis2(item), step_cache_thresh_trellis2()
        keep_loaded, pin_memory = keep_loaded_trellis2(), pin_memory_trellis2()
        mvb_mode = multiview_back_trellis2(env)
        compile_mode, attn_backend = compile_trellis2(), attn_backend_trellis2()
        sdnq_mode, to_glb_perfil = sdnq_trellis2(env), perfil_to_glb_trellis2(env)
        shape_cfg, tex_cfg, remesh_proj = shape_guidance_trellis2(), tex_guidance_trellis2(item), remesh_project_trellis2()
        decimation_target = calcular_decimation_target(item, env)
        seed = int(item["seed"]) if item.get("seed") is not None else 1
        tex_size = texture_size_trellis2(item, env)
        timeout_s = max(1, int(os.environ.get("FORGE3D_I23D_TIMEOUT", "1200")))
        env_script = (env.get("FORGE3D_TRELLIS2_SCRIPT") or os.environ.get("FORGE3D_TRELLIS2_SCRIPT") or "").strip()
        env_worker = (env.get("FORGE3D_TRELLIS2_WORKER_SCRIPT") or os.environ.get("FORGE3D_TRELLIS2_WORKER_SCRIPT") or "").strip()
        raw_warm = (
            env.get("FORGE3D_TRELLIS2_WARM_WORKER")
            if "FORGE3D_TRELLIS2_WARM_WORKER" in env
            else os.environ.get("FORGE3D_TRELLIS2_WARM_WORKER")
        )
        env_warm = str(raw_warm or "").strip().lower()
        subproc_stub = getattr(_diag.facade_attr("subprocess", subprocess), "run", None) is not _ORIG_SUBPROCESS_RUN
        warm_forcado = env_warm in ("1", "true", "sim", "on")
        usar_worker_exec = (
            pipe_type != "1024_cascade_chunked"
            and warm_worker_ativo()
            and not ((subproc_stub or (env_script and not env_worker)) and not warm_forcado)
        )
        if usar_worker_exec:
            _worker.max_jobs_worker()
    except (TypeError, ValueError) as exc:
        raise erro_provider_run(f"parametro invalido para TRELLIS.2 local: {exc}", id=item.get("id"), modelo="trellis") from exc

    ok_pesos, msg_pesos = pesos_trellis2_ok(models_dir=models_dir, quant=quant, pipe_type=pipe_type)
    if not ok_pesos:
        raise erro_provider_run(msg_pesos, id=item.get("id"), modelo="trellis")

    destino.mkdir(parents=True, exist_ok=True)
    input_png, input_rgba = _preparar_inputs_locais(imagem, destino, env)
    front_src = input_rgba if (input_rgba and input_rgba.is_file()) else input_png
    front_src, preflight_2d = _preflight.validar_e_preparar_concept_2d(front_src, destino, item=item, env=env)
    if not preflight_2d.get("ok", True):
        erros_pf = ", ".join(str(e) for e in (preflight_2d.get("erros") or ())) or "invalido"
        raise erro_provider_run(f"preflight 2D reprovou concept ({erros_pf})", id=item.get("id"), modelo="trellis", preflight_2d=preflight_2d)
    if preflight_2d.get("auto_padded") and input_rgba is not None and front_src.is_file() and front_src.resolve() != input_rgba.resolve():
        shutil.copyfile(front_src, input_rgba)
    back_src = _preparar_back_local(imagem_back, destino, env, mvb_mode)

    resultado_path = destino / "i23d_resultado.json"
    if resultado_path.exists():
        resultado_path.unlink()

    cli_req: dict[str, Any] = {
        "imagem": str(front_src), "saida_dir": str(destino), "resultado": str(resultado_path),
        "models_dir": str(models_dir), "repo_dir": str(repo_dir), "modelo": modelo_canon,
        "seed": seed, "quant": quant, "pipeline_type": pipe_type, "steps": steps,
        "shape_guidance": shape_cfg, "tex_guidance": tex_cfg, "texture_size": tex_size,
        "decimation_target": decimation_target, "remesh_project": remesh_proj,
    }
    if back_src is not None:
        cli_req["imagem_back"] = str(back_src)
        fa_mv = str(env.get("FORGE3D_TRELLIS2_FRONT_AXIS") or "-y").strip().lower()
        cli_req["front_axis"] = fa_mv if fa_mv in {"z", "x", "y", "-z", "-x", "-y"} else "-y"
    req: dict[str, Any] = {
        **cli_req,
        "ss_steps": ss_steps, "shape_steps": shape_steps, "tex_steps": tex_steps,
        "step_cache": step_cache, "step_cache_thresh": step_cache_thresh,
        "keep_loaded": keep_loaded, "pin_memory": pin_memory,
        "compile": compile_mode, "attn_backend": attn_backend,
        "sdnq_mode": sdnq_mode, "to_glb_perfil": to_glb_perfil,
    }
    comando = [str(venv_py), str(script), *(arg for k, v in cli_req.items() for arg in (f"--{k.replace('_', '-')}", str(v)))]
    env_sub = env_subprocesso_trellis2(env)
    env_sub.update({
        "FORGE3D_TRELLIS2_SS_STEPS": str(ss_steps),
        "FORGE3D_TRELLIS2_SHAPE_STEPS": str(shape_steps),
        "FORGE3D_TRELLIS2_TEX_STEPS": str(tex_steps),
        "FORGE3D_TRELLIS2_STEP_CACHE": step_cache,
        "FORGE3D_TRELLIS2_STEP_CACHE_THRESH": str(step_cache_thresh),
        "FORGE3D_TRELLIS2_KEEP_LOADED": keep_loaded,
        "FORGE3D_TRELLIS2_PIN_MEMORY": pin_memory,
        "FORGE3D_TRELLIS2_COMPILE": compile_mode,
        "FORGE3D_TRELLIS2_SDNQ": sdnq_mode,
        "FORGE3D_TRELLIS2_TO_GLB_PERFIL": to_glb_perfil,
        "ATTN_BACKEND": attn_backend,
    })
    lock_fn = gpu_lock_factory if gpu_lock_factory is not None else contextlib.nullcontext
    t0 = time.monotonic()
    proc: subprocess.CompletedProcess[str] | None = None
    try:
        with lock_fn():
            if usar_worker_exec:
                try:
                    _worker.executar_via_worker(req, venv_py=venv_py, worker_script=script_trellis2_worker(), env=env_sub, timeout_s=timeout_s)
                except (TimeoutError, subprocess.TimeoutExpired):
                    encerrar_worker_trellis2()
                    raise
                except (RuntimeError, OSError, EOFError, ValueError) as exc:
                    encerrar_worker_trellis2()
                    if not resultado_path.is_file():
                        sys.stderr.write(f"[mesh_trellis] aviso warm worker falhou ({exc}); fallback para subprocesso unico\n")
                        proc = _diag.subproc_run(comando, capture_output=True, text=True, timeout=timeout_s, env=env_sub)
                    else:
                        sys.stderr.write(f"[mesh_trellis] aviso warm worker apos resultado ({exc})\n")
            else:
                proc = _diag.subproc_run(comando, capture_output=True, text=True, timeout=timeout_s, env=env_sub)
    except (subprocess.TimeoutExpired, TimeoutError):
        raise erro_provider_run(f"timeout de {timeout_s}s na inferencia TRELLIS.2 local", id=item.get("id"), modelo="trellis") from None
    except OSError as exc:
        raise erro_provider_run(f"falha ao executar venv TRELLIS.2: {exc}", id=item.get("id"), modelo="trellis") from exc

    if not resultado_path.is_file():
        det = {"exit": proc.returncode, "stderr": (proc.stderr or proc.stdout or "")[-2000:]} if proc is not None else {}
        raise erro_provider_run("trellis2_infer nao escreveu i23d_resultado.json", id=item.get("id"), modelo="trellis", **det)
    resultado = ler_json_obrigatorio(resultado_path, "trellis2_local", item.get("id"))
    if not resultado.get("ok"):
        raise erro_provider_run(f"TRELLIS.2 local falhou: {resultado.get('erro')}", id=item.get("id"), modelo="trellis", stderr=(resultado.get("traceback") or "")[-2000:])
    glb_out = destino / "modelo.glb"
    if not glb_out.is_file() or glb_out.stat().st_size == 0:
        raise erro_provider_run(f"TRELLIS.2 local nao produziu modelo.glb valido em {destino}", id=item.get("id"), modelo="trellis")

    resultado["provedor"] = "trellis2_local"
    resultado["modelo"] = validar_modelo_trellis_licenca(str(resultado.get("modelo") or modelo_canon))
    resultado["licenca"] = dict(LICENCAS["trellis"])
    resultado["preflight_2d"] = preflight_2d
    resultado.setdefault("tempo_s", round(time.monotonic() - t0, 3))
    resultado_path.write_text(json.dumps(resultado, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return resultado
