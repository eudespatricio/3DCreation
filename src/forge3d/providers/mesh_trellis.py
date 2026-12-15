"""Orquestracao em subprocesso isolado para TRELLIS.2-4B local (MIT, D18/D26/D29/I9)."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import math
import os
import re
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
_QUANTS_VALIDAS = ("BF16", "Q8_0", "Q4_K_M")
_PIPELINE_TYPES_VALIDOS = ("512", "1024_cascade", "1024_cascade_chunked")
_STEP_CACHE_MODOS = ("auto", "none", "magcache", "taylorseer")
_TIPOS_ORGANICOS_STEP_CACHE = frozenset({
    "personagem_humanoide",
    "criatura",
    "criatura_quadrupede",
    "criatura_alada",
    "montaria",
})
_TAGS_SUB_ORGANICAS = ("dino", "criatura", "pluma", "organico")
_TAGS_EXATAS_ORGANICAS = frozenset({"pet", "pets", "pena", "penas", "asa", "asas"})
_ATTN_BACKENDS_VALIDOS = ("flash_attn", "sdpa", "sageattn", "xformers", "naive")
_FLAG_AUTO_BOOL = {"auto": "auto", "1": "1", "true": "1", "on": "1", "0": "0", "false": "0", "off": "0"}
_MULTIVIEW_BACK_MODOS = {
    "": "auto", "auto": "auto",
    "0": "off", "false": "off", "off": "off", "nao": "off", "no": "off",
    "1": "on", "true": "on", "on": "on", "sim": "on", "yes": "on",
}
_COMPILE_MODOS = {"0": "0", "off": "0", "false": "0", "1": "default", "default": "default", "reduce-overhead": "reduce-overhead"}
_SDNQ_MODOS = ("auto", "hybrid", "off")
_TO_GLB_PERFIS = ("standard", "p5b")
_TIPOS_PROP_SUAVE_TEX_CFG = frozenset({
    "prop", "prop_estatico", "prop_equipavel", "modulo_cenario",
    "arquitetura", "cenario", "estrutura", "arma", "mobiliario", "veiculo",
})
_TIPOS_ORG_CHAR_TEX_CFG = frozenset({
    "personagem_humanoide", "personagem", "humanoide", "character", "boss", "npc",
    "criatura", "criatura_quadrupede", "criatura_alada", "montaria", "monstro", "animal", "organico",
})
_CUES_ORG_CHAR_TEX_CFG = (
    "organico", "organic", "criatura", "creature", "personagem", "character",
    "humanoid", "humanoide", "boss", "monstro", "monster", "animal", "dino",
    "pluma", "pelagem", "fur", "pele", "skin",
)
_TAGS_EXATAS_CHAR_TEX_CFG = frozenset({"pet", "pets", "pena", "penas", "asa", "asas", "npc", "hero"})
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


def quant_trellis2() -> str:
    raw = os.environ.get("FORGE3D_TRELLIS2_QUANT", "BF16").strip().upper() or "BF16"
    if raw not in _QUANTS_VALIDAS:
        raise ValueError(f"FORGE3D_TRELLIS2_QUANT invalido: {raw!r} (aceitos: {', '.join(_QUANTS_VALIDAS)})")
    return raw


def pipeline_type_trellis2() -> str:
    raw = os.environ.get("FORGE3D_TRELLIS2_PIPELINE_TYPE", "512").strip().lower() or "512"
    if raw not in _PIPELINE_TYPES_VALIDOS:
        raise ValueError(
            f"FORGE3D_TRELLIS2_PIPELINE_TYPE invalido: {raw!r} (aceitos: {', '.join(_PIPELINE_TYPES_VALIDOS)})"
        )
    return raw


def steps_trellis2(item: dict[str, Any] | None = None) -> int:
    """Resolve passos de sampler: env ``FORGE3D_TRELLIS2_STEPS`` ou 25 (hero/ultra) vs 12."""
    raw = os.environ.get("FORGE3D_TRELLIS2_STEPS", "").strip()
    if raw:
        val = int(raw)
        if not (1 <= val <= 200):
            raise ValueError(f"FORGE3D_TRELLIS2_STEPS deve estar em [1, 200]: {raw!r}")
        return val
    qual = _diag.facade_attr("_qualidade", _diag._qualidade)(item)
    return 25 if qual in ("hero", "ultra") else 12


def _passo_estagio_env(env_var: str, default: int) -> int:
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        return default
    val = int(raw)
    if not (1 <= val <= 200):
        raise ValueError(f"{env_var} deve estar em [1, 200]: {raw!r}")
    return val


def steps_por_estagio_trellis2(item: dict[str, Any] | None = None) -> tuple[int, int, int]:
    """Resolve ``(ss_steps, shape_steps, tex_steps)`` desacoplando ``sparse_structure`` em hero."""
    base = steps_trellis2(item)
    ss_default = base if os.environ.get("FORGE3D_TRELLIS2_STEPS", "").strip() else min(base, 12)
    return (
        _passo_estagio_env("FORGE3D_TRELLIS2_SS_STEPS", ss_default),
        _passo_estagio_env("FORGE3D_TRELLIS2_SHAPE_STEPS", base),
        _passo_estagio_env("FORGE3D_TRELLIS2_TEX_STEPS", base),
    )


def _eh_item_organico_ou_ultra(item: dict[str, Any] | None) -> bool:
    """Retorna True para itens hero/ultra ou organicos onde step cache agride detalhe fino."""
    if not isinstance(item, dict):
        return False
    qual = str(_diag.facade_attr("_qualidade", _diag._qualidade)(item) or "").strip().lower()
    if qual in ("ultra", "hero"):
        return True
    suav = item.get("suavizacao_normais")
    if isinstance(suav, dict) and str(suav.get("modo") or "").strip().lower() == "organico":
        return True
    if str(item.get("tipo") or "").strip().lower() in _TIPOS_ORGANICOS_STEP_CACHE:
        return True
    tags = item.get("tags") or ()
    if isinstance(tags, (list, tuple, set)):
        for tag in tags:
            tl = str(tag or "").strip().lower()
            if any(sub in tl for sub in _TAGS_SUB_ORGANICAS):
                return True
            if set(re.split(r"[^a-z0-9]+", tl)) & _TAGS_EXATAS_ORGANICAS:
                return True
    return False


def step_cache_trellis2(item: dict[str, Any] | None = None) -> str:
    """Resolve ``FORGE3D_TRELLIS2_STEP_CACHE`` (``auto`` | ``none`` | ``magcache`` | ``taylorseer``)."""
    raw = os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE", "").strip().lower() or "auto"
    if raw not in _STEP_CACHE_MODOS:
        raise ValueError(f"FORGE3D_TRELLIS2_STEP_CACHE invalido: {raw!r} (aceitos: {', '.join(_STEP_CACHE_MODOS)})")
    if raw == "auto":
        if item is None:
            return "none"
        qual = str(_diag.facade_attr("_qualidade", _diag._qualidade)(item) or "").strip().lower()
        return "magcache" if (qual == "draft" and not _eh_item_organico_ou_ultra(item)) else "none"
    if raw == "magcache" and item is not None and _eh_item_organico_ou_ultra(item):
        if os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_FORCE", "").strip() != "1":
            print(
                f"[mesh_trellis] aviso step_cache=magcache desabilitado em item organico/hero/ultra ({item.get('id', '?')}); "
                "defina FORGE3D_TRELLIS2_STEP_CACHE_FORCE=1 para forcar",
                file=sys.stderr,
            )
            return "none"
    return raw


def step_cache_thresh_trellis2() -> float:
    """Resolve ``FORGE3D_TRELLIS2_STEP_CACHE_THRESH`` em ``(0.0, 1.0]`` (padrao ``0.12``)."""
    raw = os.environ.get("FORGE3D_TRELLIS2_STEP_CACHE_THRESH", "0.12").strip() or "0.12"
    val = float(raw)
    if not math.isfinite(val) or not (0.0 < val <= 1.0):
        raise ValueError(f"FORGE3D_TRELLIS2_STEP_CACHE_THRESH deve estar em (0.0, 1.0]: {raw!r}")
    return val


def keep_loaded_trellis2() -> str:
    """Resolve ``FORGE3D_TRELLIS2_KEEP_LOADED`` (``auto`` | ``1`` | ``0``)."""
    raw = os.environ.get("FORGE3D_TRELLIS2_KEEP_LOADED", "auto").strip().lower() or "auto"
    norm = _FLAG_AUTO_BOOL.get(raw)
    if norm is None:
        raise ValueError(f"FORGE3D_TRELLIS2_KEEP_LOADED invalido: {raw!r}")
    return norm


def pin_memory_trellis2() -> str:
    """Resolve ``FORGE3D_TRELLIS2_PIN_MEMORY`` (``auto`` | ``1`` | ``0``)."""
    raw = os.environ.get("FORGE3D_TRELLIS2_PIN_MEMORY", "auto").strip().lower() or "auto"
    norm = _FLAG_AUTO_BOOL.get(raw)
    if norm is None:
        raise ValueError(f"FORGE3D_TRELLIS2_PIN_MEMORY invalido: {raw!r}")
    return norm


def multiview_back_trellis2(env: dict[str, str] | None = None) -> str:
    """Resolve ``FORGE3D_TRELLIS2_MULTIVIEW_BACK`` (``auto`` | ``on`` | ``off``)."""
    if env is not None and "FORGE3D_TRELLIS2_MULTIVIEW_BACK" in env:
        bruto = env.get("FORGE3D_TRELLIS2_MULTIVIEW_BACK")
    else:
        bruto = os.environ.get("FORGE3D_TRELLIS2_MULTIVIEW_BACK", "")
    raw = str(bruto or "").strip().lower()
    norm = _MULTIVIEW_BACK_MODOS.get(raw)
    if norm is None:
        raise ValueError(f"FORGE3D_TRELLIS2_MULTIVIEW_BACK invalido: {raw!r} (aceitos: auto, on, off)")
    return norm


def compile_trellis2() -> str:
    """Resolve ``FORGE3D_TRELLIS2_COMPILE`` (``0`` | ``default`` | ``reduce-overhead``)."""
    raw = os.environ.get("FORGE3D_TRELLIS2_COMPILE", "0").strip().lower() or "0"
    norm = _COMPILE_MODOS.get(raw)
    if norm is None:
        raise ValueError(f"FORGE3D_TRELLIS2_COMPILE invalido: {raw!r}")
    return norm


def sdnq_trellis2(env: dict[str, str] | None = None) -> str:
    """Resolve ``FORGE3D_TRELLIS2_SDNQ`` (``auto`` | ``hybrid`` | ``off``)."""
    bruto = env.get("FORGE3D_TRELLIS2_SDNQ") if (env is not None and "FORGE3D_TRELLIS2_SDNQ" in env) else os.environ.get("FORGE3D_TRELLIS2_SDNQ", "auto")
    raw = str(bruto or "auto").strip().lower() or "auto"
    if raw not in _SDNQ_MODOS:
        raise ValueError(f"FORGE3D_TRELLIS2_SDNQ invalido: {raw!r} (aceitos: {', '.join(_SDNQ_MODOS)})")
    return raw


def perfil_to_glb_trellis2(env: dict[str, str] | None = None) -> str:
    """Resolve ``FORGE3D_TRELLIS2_TO_GLB_PERFIL`` (``standard`` | ``p5b``)."""
    bruto = (
        env.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL")
        if (env is not None and "FORGE3D_TRELLIS2_TO_GLB_PERFIL" in env)
        else os.environ.get("FORGE3D_TRELLIS2_TO_GLB_PERFIL", "standard")
    )
    raw = str(bruto or "standard").strip().lower() or "standard"
    if raw not in _TO_GLB_PERFIS:
        raise ValueError(f"FORGE3D_TRELLIS2_TO_GLB_PERFIL invalido: {raw!r} (aceitos: {', '.join(_TO_GLB_PERFIS)})")
    return raw


def attn_backend_trellis2() -> str:
    """Resolve ``ATTN_BACKEND`` para TRELLIS.2."""
    raw = os.environ.get("ATTN_BACKEND", "flash_attn").strip().lower() or "flash_attn"
    if raw not in _ATTN_BACKENDS_VALIDOS:
        raise ValueError(f"ATTN_BACKEND invalido: {raw!r} (aceitos: {', '.join(_ATTN_BACKENDS_VALIDOS)})")
    return raw


def shape_guidance_trellis2() -> float:
    raw = os.environ.get("FORGE3D_TRELLIS2_SHAPE_GUIDANCE", "7.5").strip() or "7.5"
    val = float(raw)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"FORGE3D_TRELLIS2_SHAPE_GUIDANCE deve ser > 0: {raw!r}")
    return val


def tex_guidance_trellis2(item: dict[str, Any] | None = None) -> float:
    """Resolve CFG de textura: override de env, ``alinhamento_textura``, ``1.0`` em props lisos, ``3.0`` em organicos/personagens/None."""
    raw = os.environ.get("FORGE3D_TRELLIS2_TEX_GUIDANCE", "").strip()
    if raw:
        val = float(raw)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError(f"FORGE3D_TRELLIS2_TEX_GUIDANCE deve ser >= 0: {raw!r}")
        return val
    if not isinstance(item, dict) or not item:
        return 3.0
    alinh = str(item.get("alinhamento_textura") or "").strip().lower()
    if alinh == "imagem":
        return 3.0
    if alinh == "geometria":
        return 1.0
    suav = item.get("suavizacao_normais")
    if isinstance(suav, dict) and str(suav.get("modo") or "").strip().lower() == "organico":
        return 3.0
    if item.get("auto_rig") is True or bool(item.get("rig")) or bool(item.get("esqueleto")):
        return 3.0
    tipo = str(item.get("tipo") or "").strip().lower()
    cat = str(item.get("categoria") or "").strip().lower()
    if (
        tipo in _TIPOS_ORG_CHAR_TEX_CFG
        or cat in _TIPOS_ORG_CHAR_TEX_CFG
        or any(c in tipo or c in cat for c in _CUES_ORG_CHAR_TEX_CFG)
    ):
        return 3.0
    tags = item.get("tags") or ()
    if isinstance(tags, (list, tuple, set)):
        for tag in tags:
            tl = str(tag or "").strip().lower()
            if any(c in tl for c in _CUES_ORG_CHAR_TEX_CFG):
                return 3.0
            if set(re.split(r"[^a-z0-9]+", tl)) & _TAGS_EXATAS_CHAR_TEX_CFG:
                return 3.0
    if tipo in _TIPOS_PROP_SUAVE_TEX_CFG or cat in _TIPOS_PROP_SUAVE_TEX_CFG:
        return 1.0
    return 3.0


def remesh_project_trellis2() -> float:
    raw = os.environ.get("FORGE3D_TRELLIS2_REMESH_PROJECT", "0.9").strip() or "0.9"
    val = float(raw)
    if not math.isfinite(val) or not (0.0 <= val <= 1.0):
        raise ValueError(f"FORGE3D_TRELLIS2_REMESH_PROJECT deve estar em [0.0, 1.0]: {raw!r}")
    return val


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
    raw_mod = os.environ.get("FORGE3D_I23D_TRELLIS_MODEL", MODELO_TRELLIS_PADRAO).strip() or MODELO_TRELLIS_PADRAO
    mod = _MAPA_MIT_NORM.get(raw_mod.lower(), raw_mod)
    script = script_trellis2_infer()
    script_hash = _hash_arquivo_curto(script)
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
        script_hash, optim_hash, sdnq_hash, step_cache_hash,
    ]
    if pipe_raw == "1024_cascade_chunked":
        partes.append(_hash_arquivo_curto(script.with_name("trellis2_chunked_1024.py")))
    sha8 = hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()[:8]
    return f"tr2{sha8}"


def calcular_decimation_target(item: dict[str, Any], env: dict[str, str] | None = None) -> int:
    """Calcula ``decimation_target`` para ``o_voxel.postprocess.to_glb`` no TRELLIS.2."""
    env_t2 = (
        env.get("FORGE3D_TRELLIS2_DECIMATION", "").strip()
        if (env is not None and "FORGE3D_TRELLIS2_DECIMATION" in env)
        else os.environ.get("FORGE3D_TRELLIS2_DECIMATION", "").strip()
    )
    env_i23d = (
        env.get("FORGE3D_I23D_DECIMATION_TARGET", "").strip()
        if (env is not None and "FORGE3D_I23D_DECIMATION_TARGET" in env)
        else os.environ.get("FORGE3D_I23D_DECIMATION_TARGET", "").strip()
    )
    env_raw = env_t2 or env_i23d
    if env_raw:
        val = int(env_raw)
        if val <= 0:
            nome_v = "FORGE3D_TRELLIS2_DECIMATION" if env_t2 else "FORGE3D_I23D_DECIMATION_TARGET"
            raise ValueError(f"{nome_v} deve ser > 0: {env_raw!r}")
        return max(8_000, min(300_000, val))
    lim_item = int((item or {}).get("limite_triangulos") or 0)
    qual = str(_diag.facade_attr("_qualidade", _diag._qualidade)(item) or "").strip().lower()
    if perfil_to_glb_trellis2(env) == "p5b" and qual in ("hero", "ultra"):
        return max(160_000, lim_item)
    alvo = min(max(int((item or {}).get("limite_triangulos") or 16_000) * 4, 48_000), 100_000)
    return max(alvo, lim_item)


def texture_size_trellis2(item: dict[str, Any] | None = None, env: dict[str, str] | None = None) -> int:
    """Resolve ``texture_size`` do ``o_voxel.to_glb`` (4096 em ``p5b`` hero/ultra, desacoplado de ``FORGE3D_TEX_PX``)."""
    raw_t2 = (
        env.get("FORGE3D_TRELLIS2_TEXTURE_SIZE", "").strip()
        if (env is not None and "FORGE3D_TRELLIS2_TEXTURE_SIZE" in env)
        else os.environ.get("FORGE3D_TRELLIS2_TEXTURE_SIZE", "").strip()
    )
    if raw_t2:
        val = int(raw_t2)
        if not (256 <= val <= 4096):
            raise ValueError(f"FORGE3D_TRELLIS2_TEXTURE_SIZE deve estar em [256, 4096]: {raw_t2!r}")
        return val
    qual = str(_diag.facade_attr("_qualidade", _diag._qualidade)(item) or "").strip().lower()
    if perfil_to_glb_trellis2(env) == "p5b" and qual in ("hero", "ultra"):
        return 4096
    return int(os.environ.get("FORGE3D_TEX_PX", "2048" if qual in ("hero", "ultra") else "1024"))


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
        codigo = "import json, torch, o_voxel, flex_gemm, nvdiffrast, cumesh; print(json.dumps({'torch': torch.__version__, 'cuda': bool(torch.cuda.is_available())}))"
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


def _carregar_cutout_clean(pg_script: Path | None = None) -> Any:
    """Carrega ``tools/cutout_clean.py`` sem acoplar ``src/`` ao layout do repositorio."""
    candidatos: list[Path] = []
    if pg_script is not None:
        candidatos.append(pg_script.parent / "cutout_clean.py")
    candidatos.extend([
        paths.raiz_dados() / "tools" / "cutout_clean.py",
        Path(__file__).resolve().parents[3] / "tools" / "cutout_clean.py",
    ])
    caminho = next((c for c in candidatos if c.is_file()), None)
    if caminho is None:
        raise FileNotFoundError(f"cutout_clean.py ausente ({candidatos[0]})")
    spec = importlib.util.spec_from_file_location("forge3d_cutout_clean", caminho)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"falha ao carregar {caminho}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _recorte_emergencia_pil_em_disco(
    imagem: Path,
    rgba_destino: Path,
    json_destino: Path,
    pg_script: Path,
    label: str,
    motivo: str,
) -> Path:
    """Fallback em processo zero-ONNX para garantir RGBA valido quando subprocesso de recorte falha."""
    from PIL import Image

    cc = _carregar_cutout_clean(pg_script)
    with Image.open(imagem) as im:
        recorte = cc.recorte_estudio_emergencia_pil(im.convert("RGBA"))
    rgba_destino.parent.mkdir(parents=True, exist_ok=True)
    recorte.save(rgba_destino, format="PNG")
    alfa_bytes = recorte.getchannel("A").tobytes()
    total = max(len(alfa_bytes), 1)
    opacos = sum(1 for a in alfa_bytes if a >= 160)
    json_destino.parent.mkdir(parents=True, exist_ok=True)
    json_destino.write_text(
        json.dumps(
            {
                "ok": True,
                "acao": "decompor",
                "imagem": str(rgba_destino),
                "origem": str(imagem),
                "largura": recorte.width,
                "altura": recorte.height,
                "area_fg": round(opacos / total, 4),
                "metodo": "emergencia_pil_pos_falha",
                "motivo_falha": motivo,
                "bbox_guard_ativado": False,
            },
            sort_keys=True,
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    sys.stderr.write(
        f"[mesh_trellis] aviso recorte 2D {label} falhou ({motivo}); "
        f"aplicado recorte_estudio_emergencia_pil -> {rgba_destino.name}\n"
    )
    return rgba_destino


def _rgba_tem_fg(caminho: Path) -> bool:
    from PIL import Image

    try:
        with Image.open(caminho) as im:
            alphas = im.convert("RGBA").getchannel("A").tobytes()
            return bool(alphas) and max(alphas) >= 24
    except (OSError, ValueError):
        return False


def _recortar_rgba_se_opaco(
    imagem: Path, rgba_destino: Path, json_destino: Path, env: dict[str, str], label: str,
) -> Path | None:
    if _diag.facade_attr("_alfa_util", _diag._alfa_util)(imagem)[0]:
        if imagem.resolve() != rgba_destino.resolve():
            shutil.copyfile(imagem, rgba_destino)
        return rgba_destino

    pg_script = _diag.facade_attr("script_pose_guard", _diag.script_pose_guard)()
    py_img = _diag.facade_attr("_python_imagem", _diag._python_imagem)()
    if not py_img.is_file():
        py_img = Path(sys.executable)
    motivo_falha = f"pose_guard.py ausente ({pg_script})"
    if pg_script.is_file():
        try:
            proc = _diag.subproc_run(
                [str(py_img), str(pg_script), "--acao", "decompor", "--imagem", str(imagem), "--saida-png", str(rgba_destino), "--resultado", str(json_destino)],
                capture_output=True, text=True, timeout=_diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S), env=env,
            )
            if proc.returncode == 0 and rgba_destino.is_file():
                if _rgba_tem_fg(rgba_destino):
                    return rgba_destino
                rgba_destino.unlink(missing_ok=True)
                sys.stderr.write(f"[mesh_trellis] aviso recorte 2D {label} zerou silhueta; mantendo imagem opaca\n")
                return None
            motivo_falha = f"exit {proc.returncode}"
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            motivo_falha = f"{type(exc).__name__}: {exc}"
    cand = _recorte_emergencia_pil_em_disco(imagem, rgba_destino, json_destino, pg_script, label, motivo_falha)
    if cand.is_file() and not _rgba_tem_fg(cand):
        cand.unlink(missing_ok=True)
        return None
    return cand


def _preparar_inputs_locais(imagem: Path, destino: Path, env: dict[str, str]) -> tuple[Path, Path | None]:
    input_png = destino / "input.png"
    if imagem.resolve() != input_png.resolve():
        shutil.copyfile(imagem, input_png)
    input_rgba = _recortar_rgba_se_opaco(
        imagem, destino / "input_rgba.png", destino / "cutout_front_resultado.json", env, "input"
    )
    return input_png, input_rgba


def _preparar_back_local(
    imagem_back: Path | None, destino: Path, env: dict[str, str], mvb_mode: str,
) -> Path | None:
    if imagem_back is None or mvb_mode == "off":
        return None
    back_path = Path(imagem_back).expanduser()
    if not back_path.is_file():
        return None
    back_rgba = _recortar_rgba_se_opaco(
        back_path, destino / "input_back_rgba.png", destino / "cutout_back_resultado.json", env, "back"
    )
    if back_rgba is not None and back_rgba.is_file():
        return back_rgba
    input_back = destino / "input_back.png"
    if back_path.resolve() != input_back.resolve():
        shutil.copyfile(back_path, input_back)
    return input_back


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
