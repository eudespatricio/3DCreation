"""Trellis cache."""

from __future__ import annotations

import hashlib
import math
import os
import sys
from pathlib import Path

from . import mesh_diag as _diag
from .trellis_opcoes import (
    _COMPILE_MODOS,
    _MULTIVIEW_BACK_MODOS,
)


def _hash_arquivo_curto(caminho: Path) -> str:
    try:
        if caminho.is_file():
            return hashlib.sha256(caminho.read_bytes()).hexdigest()[:8]
    except OSError as exc:
        print(f"[mesh_trellis] aviso hash D6 {caminho}: {exc}", file=sys.stderr)
        return f"err:{type(exc).__name__}"
    return "ausente"


def _thresh_canonico_tag() -> str:
    raw = os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.12").strip() or "0.12"
    try:
        val = float(raw)
        if math.isfinite(val):
            return f"{val:g}"
    except ValueError as exc:
        print(f"[mesh_trellis] aviso thresh D6 invalido ({raw!r}): {exc}", file=sys.stderr)
    return raw


def cache_tag_trellis2() -> str:
    """Resumo deterministico das opcoes e codigo TRELLIS.2 para invalidacao de cache (D6)."""
    from .mesh_trellis import (
        _MAPA_MIT_NORM,
        MODELO_TRELLIS_PADRAO,
        dir_models_trellis2,
        dir_repo_trellis2,
        script_trellis2_infer,
    )

    raw_mod = os.environ.get("FORGE3D_I23D_TRELLIS_MODEL", MODELO_TRELLIS_PADRAO).strip() or MODELO_TRELLIS_PADRAO
    mod = _MAPA_MIT_NORM.get(raw_mod.lower(), raw_mod)
    script = script_trellis2_infer()
    script_hash = _hash_arquivo_curto(script)
    extras = [
        _hash_arquivo_curto(script.with_name(f"trellis2_{nome}.py"))
        for nome in ("cli", "export", "multiview", "kernels", "profiler", "worker")
    ]
    optim_hash = _hash_arquivo_curto(script.with_name("trellis2_optim.py"))
    sdnq_hash = _hash_arquivo_curto(script.with_name("trellis2_sdnq.py"))
    step_cache_hash = _hash_arquivo_curto(script.with_name("trellis2_step_cache.py"))
    sc = os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE", "auto").strip().lower() or "auto"
    sc_ativo_d6 = sc not in ("none", "auto") or (
        sc == "auto" and _diag.facade_attr("_qualidade", _diag._qualidade)(None) == "draft"
    )
    sc_thresh = _thresh_canonico_tag() if sc_ativo_d6 else ""
    sc_force = os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_FORCE", "").strip()
    comp_raw = os.environ.get("FORGE3D_TRELLIS2_COMPILE", "0").strip().lower() or "0"
    comp = _COMPILE_MODOS.get(comp_raw, comp_raw)
    attn = os.environ.get("ATTN_BACKEND", "flash_attn").strip().lower() or "flash_attn"
    mvb_raw = os.environ.get("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "").strip().lower()
    mvb = _MULTIVIEW_BACK_MODOS.get(mvb_raw, mvb_raw)
    sdnq_raw = os.environ.get("FORGE3D_TRELLIS2_SDNQ", "auto").strip().lower() or "auto"
    sdnq_dir_raw = os.environ.get("FORGE3D_TRELLIS2_SDNQ_DIR", "").strip()
    to_glb_p = os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "standard").strip().lower() or "standard"
    pipe_raw = os.environ.get("FORGE3D_TRELLIS2_PIPELINE_TYPE", "512").strip().lower() or "512"
    partes = [
        mod,
        os.environ.get("FORGE3D_TRELLIS2_QUANT", "BF16").strip().upper() or "BF16",
        pipe_raw,
        os.environ.get("FORGE3D_TRELLIS2_STEPS", "").strip() or "auto12_25",
        os.environ.get("FORGE3D_TRELLIS2_SS_STEPS", "").strip() or "auto_ss",
        os.environ.get("FORGE3D_TRELLIS2_SHAPE_STEPS", "").strip() or "auto_shape",
        os.environ.get("FORGE3D_TRELLIS2_TEX_STEPS", "").strip() or "auto_tex",
        sc, sc_thresh, sc_force, "" if comp == "0" else comp, attn, f"mvb={mvb}",
        f"sdnq={sdnq_raw}", sdnq_dir_raw, f"glb={to_glb_p}",
        os.environ.get("FORGE3D_TRELLIS2_SHAPE_GUIDANCE", "7.5").strip() or "7.5",
        os.environ.get("FORGE3D_TRELLIS2_TEX_GUIDANCE", "").strip() or "auto1_3",
        os.environ.get("FORGE3D_TRELLIS2_REMESH_PROJECT", "0.9").strip() or "0.9",
        os.environ.get("FORGE3D_TRELLIS2_DECIMATION", "").strip(),
        os.environ.get("FORGE3D_TRELLIS2_TEXTURE_SIZE", "").strip(),
        os.environ.get("FORGE3D_I23D_DECIMATION_TARGET", "").strip(),
        str(dir_repo_trellis2()), str(dir_models_trellis2()), str(script),
        script_hash, *extras, optim_hash, sdnq_hash, step_cache_hash,
    ]
    if pipe_raw == "1024_cascade_chunked":
        partes.append(_hash_arquivo_curto(script.with_name("trellis2_chunked_1024.py")))
    sha8 = hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()[:8]
    return f"tr2{sha8}"
