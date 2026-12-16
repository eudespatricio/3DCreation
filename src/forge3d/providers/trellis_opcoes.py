"""Trellis opcoes."""

from __future__ import annotations

import math
import os
import re
import sys
from typing import Any
from . import mesh_diag as _diag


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
