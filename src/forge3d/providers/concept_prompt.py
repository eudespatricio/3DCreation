"""Prompts CLIP, negativos, vistas ortograficas e politica de pose ControlNet para ``concept``."""

from __future__ import annotations

import importlib.util
import json
import os
import re
from collections.abc import Sequence
from pathlib import Path

LIMITE_TOKENS_CLIP = 77

SUFIXO_PADRAO = (
    "isolated object, front view, centered, plain neutral light gray background, "
    "game asset concept art, soft studio lighting, high detail"
)

NEGATIVO_PADRAO = (
    "blurry, low quality, cropped, text, watermark, logo, multiple views, "
    "busy background, extra limbs, deformed, duplicate, frame, "
    "halo, rim light, backlighting, shadow, drop shadow, white border"
)

VISTAS_ORTOGRAFICAS = ("front", "back", "left", "right")

SUFIXOS_VISTA_ORTOGRAFICA: dict[str, str] = {
    "front": "orthographic front view, straight-on, symmetrical canonical pose",
    "back": "orthographic back view, rear view, straight-on",
    "left": "orthographic left side profile view, straight-on",
    "right": "orthographic right side profile view, straight-on",
}

DIRETIVAS_VISTA_FIGURA_UNICA: dict[str, str] = {
    "front": (
        "single isolated character only, orthographic front view facing camera, "
        "arms extended in T-pose/A-pose, centered"
    ),
    "back": (
        "single isolated character only, strictly ONE figure centered, orthographic rear back view "
        "seen from behind, NOT a turnaround sheet, NOT side-by-side, same T-pose/A-pose arms extended"
    ),
    "left": (
        "single isolated character only, strictly ONE figure centered, orthographic left side profile "
        "facing LEFT, NOT a turnaround sheet, arms raised horizontally in T-pose/A-pose"
    ),
    "right": (
        "single isolated character only, strictly ONE figure centered, orthographic right side profile "
        "facing RIGHT, NOT a turnaround sheet, arms raised horizontally in T-pose/A-pose"
    ),
}

DIRETRIZ_RIG_APOSE = (
    "open A-pose arms at 45 degrees clearly separated from hips and legs, "
    "visible neck and lower collar, legs apart"
)

DIRETRIZ_RIG_MAOS = (
    "slender anatomically proportional hands and wrists with fingers gently together, "
    "never oversized bulky mittens"
)

DIRETRIZ_PROP_ELEVACAO_FRONTAL = (
    "strict centered 0-degree yaw facing straight forward, no 3/4 side rotation"
)

DIRETRIZ_CAPA_ABERTA = (
    "single continuous uninterrupted solid rear cloak panel from left edge to right edge, "
    "thick sculpted vertical cloth folds, no split front lapels, no side slits, "
    "no armhole cutouts, no dark cut-through gaps, flat cape drape without closed front tube"
)

_TIPOS_PERSONAGEM = frozenset(
    {"personagem_humanoide", "criatura", "criatura_quadrupede", "criatura_alada", "montaria"}
)

_DIRETIVAS_VISTA_SEM_POSE: dict[str, str] = {
    "front": "single isolated character only, orthographic front view facing camera, centered",
    "back": (
        "single isolated character only, strictly ONE figure centered, orthographic rear back view "
        "seen from behind, NOT a turnaround sheet, NOT side-by-side"
    ),
    "left": (
        "single isolated character only, strictly ONE figure centered, orthographic left side profile "
        "facing LEFT, NOT a turnaround sheet"
    ),
    "right": (
        "single isolated character only, strictly ONE figure centered, orthographic right side profile "
        "facing RIGHT, NOT a turnaround sheet"
    ),
}

_RE_VISTA_CONFLITANTE = re.compile(
    r"\b(orthographic\s+)?(full\s+body\s+)?((left|right)\s+side|(rear\s+)?back|front|rear|left|right|side)\s+(view|profile)\b",
    re.IGNORECASE,
)


def _limpar_frases_vista(prompt: str) -> str:
    sem_vista = _RE_VISTA_CONFLITANTE.sub("", prompt or "")
    frags = [re.sub(r"\s{2,}", " ", frag).strip(" ;") for frag in sem_vista.split(",")]
    return ", ".join(frag for frag in frags if frag)


def sufixo_efetivo(prompt: str, sufixo: str) -> str:
    """Sufixo sem os trechos que o prompt ja repete (C11)."""
    alvo = (prompt or "").lower()
    partes = []
    for fragmento in (sufixo or "").split(","):
        limpo = fragmento.strip()
        if not limpo or limpo.lower() in alvo:
            continue
        partes.append(limpo)
    return ", ".join(partes)


def estimar_tokens_clip(texto: str) -> int:
    """Estimativa conservadora de tokens CLIP (inclui BOS/EOS)."""
    tokens = re.findall(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]", texto or "")
    total = 2
    for tok in tokens:
        if tok.isalnum() and len(tok) > 9:
            total += max(1, (len(tok) + 5) // 6)
        else:
            total += 1
    return total


def combinar_prompt(
    prompt: str,
    sufixo: str,
    limite_tokens: int = LIMITE_TOKENS_CLIP,
) -> str:
    """Mescla ``prompt`` + ``sufixo`` mantendo ``prompt`` intacto dentro do limite CLIP."""
    base = (prompt or "").strip()
    efetivo = sufixo_efetivo(base, sufixo)
    if not efetivo:
        return base
    atual = base
    for fragmento in efetivo.split(","):
        limpo = fragmento.strip()
        if not limpo:
            continue
        candidato = f"{atual}, {limpo}" if atual else limpo
        if estimar_tokens_clip(candidato) <= limite_tokens:
            atual = candidato
    return atual


def _anexar_diretivas(base: str, diretivas: Sequence[str]) -> str:
    atual = base
    for diretiva in diretivas:
        extra = sufixo_efetivo(atual, diretiva)
        if extra:
            atual = f"{atual}, {extra}" if atual else extra
    return atual


def reforcar_prompt_prop(prompt: str, item: dict | None) -> str:
    """Enforca elevacao ortografica 0-deg em props e silhueta aberta para ``parte == 'capa'``."""
    base = (prompt or "").strip()
    it = item or {}
    tipo = str(it.get("tipo") or "").strip()
    parte = str(it.get("parte") or "").strip().lower()
    diretivas: list[str] = []
    if tipo in ("prop_equipavel", "prop_estatico"):
        diretivas.append(DIRETRIZ_PROP_ELEVACAO_FRONTAL)
    if parte == "capa" and tipo not in _TIPOS_PERSONAGEM:
        diretivas.append(DIRETRIZ_CAPA_ABERTA)
    return _anexar_diretivas(base, diretivas)


_TERMOS_MAOS_ABERTAS = (
    "open palm",
    "palms facing",
    "fingers splayed",
    "separated fingers",
    "spread fingers",
    "all five",
)


def reforcar_prompt_rig(prompt: str, item: dict | None) -> str:
    """Reforca A-pose/maos proporcionais em personagens e elevacao ortografica/capa em props."""
    it = item or {}
    tipo = it.get("tipo")
    atual = reforcar_prompt_prop(prompt, it)
    diretivas: list[str] = []
    if bool(it.get("auto_rig")) and tipo in ("personagem_humanoide", "criatura"):
        diretivas.append(DIRETRIZ_RIG_APOSE)
    if tipo == "personagem_humanoide":
        low = atual.lower()
        if any(termo in low for termo in _TERMOS_MAOS_ABERTAS):
            diretivas.append("slender anatomically proportional hands and wrists, never oversized bulky mittens")
        else:
            diretivas.append(DIRETRIZ_RIG_MAOS)
    return _anexar_diretivas(atual, diretivas)


def prompt_para_vista(
    prompt: str,
    vista: str,
    sufixo: str | None = None,
    *,
    auto_rig: bool = False,
) -> str:
    """Constroi prompt ortografico para uma vista especifica (front/back/left/right)."""
    if vista not in SUFIXOS_VISTA_ORTOGRAFICA:
        raise ValueError(
            f"vista ortografica invalida: {vista!r} (use {', '.join(VISTAS_ORTOGRAFICAS)})"
        )
    limpo = (prompt or "").strip()
    if vista != "front":
        limpo = limpo.replace(DIRETRIZ_PROP_ELEVACAO_FRONTAL, "")
    base = _limpar_frases_vista(limpo)
    suf_bruto = (
        sufixo if sufixo is not None else os.environ.get("FORGE3D_CONCEPT_SUFIXO", SUFIXO_PADRAO)
    ).strip()
    frags_base = [
        frag.strip()
        for frag in suf_bruto.split(",")
        if frag.strip() and frag.strip().lower() != "front view"
    ]
    diretiva_vista = _DIRETIVAS_VISTA_SEM_POSE[vista] if auto_rig else DIRETIVAS_VISTA_FIGURA_UNICA[vista]
    acumulado = f"{base}, {SUFIXOS_VISTA_ORTOGRAFICA[vista]}, {diretiva_vista}"
    rig_efetivo = sufixo_efetivo(acumulado, DIRETRIZ_RIG_APOSE) if auto_rig else ""
    if rig_efetivo:
        acumulado = f"{acumulado}, {rig_efetivo}"
    efetivo = sufixo_efetivo(acumulado, ", ".join(frags_base))
    partes = [
        p
        for p in (
            base,
            SUFIXOS_VISTA_ORTOGRAFICA[vista],
            diretiva_vista,
            rig_efetivo,
            efetivo,
        )
        if p
    ]
    return ", ".join(partes)


def _chave_env_item(item_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", item_id).strip("_").upper()
    return f"FORGE3D_CONCEPT_NEGATIVO_{slug}" if slug else ""


def negativo_efetivo(item: dict) -> str:
    """Combina negativo global + por item (env/meta) sem quebrar ``spec@1..@3``."""
    base = os.environ.get("FORGE3D_CONCEPT_NEGATIVO", NEGATIVO_PADRAO).strip()
    extras: list[str] = []

    for chave in ("negativo", "negative"):
        val = item.get(chave)
        if isinstance(val, str) and val.strip():
            extras.append(val.strip())

    meta = item.get("meta")
    if isinstance(meta, dict):
        for chave in ("negativo", "negative"):
            val = meta.get(chave)
            if isinstance(val, str) and val.strip():
                extras.append(val.strip())

    mapa_raw = os.environ.get("FORGE3D_CONCEPT_NEGATIVO_MAP", "").strip()
    mapa: dict[str, object] | None = None
    if mapa_raw:
        try:
            parsed = json.loads(mapa_raw)
        except ValueError as exc:
            raise ValueError(f"FORGE3D_CONCEPT_NEGATIVO_MAP JSON invalido: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("FORGE3D_CONCEPT_NEGATIVO_MAP deve ser um objeto JSON (dict)")
        mapa = parsed

    item_id = str(item.get("id") or "").strip()
    if item_id:
        if mapa is not None:
            val_mapa = mapa.get(item_id)
            if isinstance(val_mapa, str):
                extras.append(val_mapa.strip())
        env_item = _chave_env_item(item_id)
        if env_item:
            val_env = os.environ.get(env_item, "").strip()
            if val_env:
                extras.append(val_env)

    partes: list[str] = []
    vistos: set[str] = set()
    for bloco in [base, *extras]:
        for frag in (bloco or "").split(","):
            limpo = frag.strip()
            if not limpo:
                continue
            chave = limpo.lower()
            if chave not in vistos:
                vistos.add(chave)
                partes.append(limpo)
    return ", ".join(partes)


def _pose_env_raw() -> str:
    return os.environ.get("FORGE3D_CONCEPT_POSE", "").strip().lower().replace("-", "")


def resolver_pose_com_estado(item: dict, *, controlnet_ok: bool) -> str:
    """Resolve ``FORGE3D_CONCEPT_POSE`` dado o estado de disponibilidade do ControlNet."""
    if "FORGE3D_CONCEPT_POSE" not in os.environ:
        if (
            item.get("tipo") == "personagem_humanoide"
            and bool(item.get("auto_rig"))
            and controlnet_ok
        ):
            return "apose"
        return ""
    raw = _pose_env_raw()
    if raw in ("", "none", "off", "0"):
        return ""
    if raw in ("tpose", "apose"):
        return raw
    if raw == "auto":
        if item.get("tipo") == "personagem_humanoide" and controlnet_ok:
            return "apose" if item.get("auto_rig") else "tpose"
        return ""
    raise ValueError(
        f"FORGE3D_CONCEPT_POSE invalido: {raw!r} (use '', 'tpose', 'apose' ou 'auto')"
    )


def estado_pose_cache_com_estado(*, controlnet_ok: bool) -> str:
    """Resumo deterministico da politica de pose ControlNet para chave de cache (D6)."""
    cn = "cn1" if controlnet_ok else "cn0"
    if "FORGE3D_CONCEPT_POSE" not in os.environ:
        return f"smart_{cn}"
    raw = _pose_env_raw()
    if raw in ("", "none", "off", "0"):
        return "off"
    if raw == "auto":
        return f"auto_{cn}"
    return raw


def gerar_pose_png(
    pose: str, destino_png: Path, largura: int, altura: int, script: Path
) -> Path:
    if not script.is_file():
        raise FileNotFoundError(f"script pose_map ausente em {script}")
    spec = importlib.util.spec_from_file_location("forge3d_pose_map", script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"nao foi possivel carregar {script}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.gerar_pose_map(pose, destino_png, largura=largura, altura=altura)
