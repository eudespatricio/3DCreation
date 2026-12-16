"""Armor estilo."""

from __future__ import annotations

from typing import Any


_CORES_PROMPT: dict[str, tuple[float, float, float]] = {
    "esmeralda": (0.10, 0.56, 0.34),
    "emerald": (0.10, 0.56, 0.34),
    "jade": (0.14, 0.58, 0.42),
    "verde": (0.15, 0.50, 0.25),
    "green": (0.15, 0.50, 0.25),
    "dourado": (0.85, 0.68, 0.24),
    "dourada": (0.85, 0.68, 0.24),
    "ouro": (0.85, 0.68, 0.24),
    "gold": (0.85, 0.68, 0.24),
    "golden": (0.85, 0.68, 0.24),
    "prata": (0.72, 0.75, 0.79),
    "prateado": (0.72, 0.75, 0.79),
    "prateada": (0.72, 0.75, 0.79),
    "silver": (0.72, 0.75, 0.79),
    "mithril": (0.76, 0.82, 0.88),
    "aco": (0.52, 0.55, 0.59),
    "aço": (0.52, 0.55, 0.59),
    "steel": (0.52, 0.55, 0.59),
    "ferro": (0.44, 0.46, 0.50),
    "iron": (0.44, 0.46, 0.50),
    "bronze": (0.72, 0.45, 0.24),
    "cobre": (0.76, 0.42, 0.25),
    "copper": (0.76, 0.42, 0.25),
    "obsidiana": (0.12, 0.13, 0.16),
    "obsidian": (0.12, 0.13, 0.16),
    "gunmetal": (0.24, 0.26, 0.30),
    "sombrio": (0.16, 0.17, 0.20),
    "dark": (0.18, 0.19, 0.22),
    "preto": (0.11, 0.12, 0.14),
    "black": (0.11, 0.12, 0.14),
    "rubi": (0.64, 0.14, 0.16),
    "ruby": (0.64, 0.14, 0.16),
    "vermelho": (0.64, 0.15, 0.15),
    "crimson": (0.60, 0.12, 0.16),
    "red": (0.64, 0.15, 0.15),
    "safira": (0.16, 0.34, 0.68),
    "sapphire": (0.16, 0.34, 0.68),
    "azul": (0.18, 0.36, 0.68),
    "blue": (0.18, 0.36, 0.68),
    "ametista": (0.46, 0.22, 0.62),
    "amethyst": (0.46, 0.22, 0.62),
    "roxo": (0.44, 0.22, 0.58),
    "purple": (0.44, 0.22, 0.58),
    "couro": (0.36, 0.22, 0.13),
    "leather": (0.36, 0.22, 0.13),
    "marrom": (0.36, 0.22, 0.13),
    "brown": (0.36, 0.22, 0.13),
    "marfim": (0.84, 0.82, 0.76),
    "ivory": (0.84, 0.82, 0.76),
    "branco": (0.84, 0.84, 0.86),
    "white": (0.84, 0.84, 0.86),
}


def _parse_cor_hex(valor: str) -> tuple[float, float, float] | None:
    """Converte '#rrggbb' ou '#rgb' para tupla sRGB [0..1]."""
    s = (valor or "").strip().lstrip("#")
    if len(s) == 3 and all(c in "0123456789abcdefABCDEF" for c in s):
        s = "".join(c * 2 for c in s)
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    return None


def _resolver_estilo_visual(job: dict) -> dict[str, Any]:
    """Extrai cor base, acento, metallic e roughness a partir de cor/paleta/prompt."""
    cores: list[tuple[float, float, float]] = []

    cor_raw = job.get("cor")
    if isinstance(cor_raw, str):
        parsed = _parse_cor_hex(cor_raw) or _CORES_PROMPT.get(cor_raw.strip().lower())
        if parsed:
            cores.append(parsed)

    paleta_raw = job.get("paleta")
    tokens_paleta: list[str] = []
    if isinstance(paleta_raw, (list, tuple)):
        tokens_paleta = [str(x).strip() for x in paleta_raw if str(x).strip()]
    elif isinstance(paleta_raw, str):
        tokens_paleta = [t.strip() for t in paleta_raw.replace(";", ",").split(",") if t.strip()]

    for tok in tokens_paleta:
        parsed = _parse_cor_hex(tok) or _CORES_PROMPT.get(tok.lower())
        if parsed:
            cores.append(parsed)

    prompt = str(job.get("prompt") or "").strip().lower()
    if prompt:
        for palavra, rgb in _CORES_PROMPT.items():
            if palavra in prompt and rgb not in cores:
                cores.append(rgb)

    tint = cores[0] if cores else None
    accent = cores[1] if len(cores) > 1 else None

    parte = str(job.get("parte") or "").strip().lower()
    nao_metal = any(
        k in prompt for k in ("couro", "leather", "tecido", "cloth", "fabric", "veludo", "velvet", "linho", "linen", "madeira", "wood")
    )
    e_metal = any(
        k in prompt
        for k in (
            "metal", "armadura", "armor", "placa", "plate", "steel", "aco", "aço",
            "ferro", "iron", "ouro", "dourad", "gold", "prata", "pratead", "silver",
            "bronze", "cobre", "copper", "chrome", "titanium", "mithril", "cavaleiro", "knight",
        )
    )

    if nao_metal and not e_metal:
        metallic = 0.05
        roughness = 0.62
    elif e_metal or parte in ("elmo", "peitoral", "ombreiras", "escudo", "botas", "luvas"):
        metallic = 0.85 if e_metal else 0.55
        if any(k in prompt for k in ("polido", "polished", "ouro", "gold", "dourad", "prata", "silver", "esmeralda", "emerald")):
            roughness = 0.24
        elif any(k in prompt for k in ("gasto", "worn", "velho", "aged", "rust", "ferrugem")):
            roughness = 0.45
        else:
            roughness = 0.32
    else:
        metallic = 0.12
        roughness = 0.55

    if job.get("metallic") is not None:
        metallic = max(0.0, min(1.0, float(job["metallic"])))
    if job.get("roughness") is not None:
        roughness = max(0.05, min(1.0, float(job["roughness"])))

    return {
        "tint": tint,
        "accent": accent,
        "metallic": metallic,
        "roughness": roughness,
        "has_custom": bool(tint or prompt or cor_raw or paleta_raw),
    }
