"""Integracao opt-in Z-Image-Turbo (Apache-2.0) via ``stable-diffusion.cpp`` (``sd-cli``, I9)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import erro_provider_run
from .concept_prompt import negativo_efetivo, reforcar_prompt_rig, sufixo_efetivo


def dir_sdcpp() -> Path:
    env = os.environ.get("FORGE3D_SDCPP_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return Path.home() / ".cache" / "forge3d" / "sdcpp"


def resolver_binario_sdcpp() -> Path | None:
    """Resolve binario ``sd-cli`` via env, cache local ou PATH."""
    env = os.environ.get("FORGE3D_SDCPP_BIN", "").strip()
    if env:
        p = Path(env).expanduser().resolve()
        return p if p.is_file() else None
    local = dir_sdcpp() / "bin" / "sd-cli"
    if local.is_file():
        return local
    found = shutil.which("sd-cli")
    return Path(found).resolve() if found else None


def dir_modelos_zimage() -> Path:
    env = os.environ.get("FORGE3D_ZIMAGE_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return dir_sdcpp() / "models" / "z-image-turbo"


def _primeiro_existente(raiz: Path, padroes: tuple[str, ...]) -> Path | None:
    if not raiz.is_dir():
        return None
    for pat in padroes:
        cands = sorted(p for p in raiz.glob(pat) if p.is_file())
        if cands:
            return cands[0]
    return None


def resolver_modelo_zimage() -> dict[str, Path] | None:
    """Resolve caminhos ``diffusion``, ``vae`` e ``llm`` para Z-Image-Turbo no cache local."""
    raiz = dir_modelos_zimage()
    diffusion = _primeiro_existente(
        raiz, ("*z_image*turbo*.gguf", "*z-image-turbo*.gguf", "*z_image*.gguf", "*.safetensors")
    )
    if diffusion is not None and diffusion.name in ("ae.safetensors", "vae.safetensors"):
        diffusion = _primeiro_existente(raiz, ("*z_image*turbo*.gguf", "*z-image-turbo*.gguf", "*diffusion*.safetensors"))
    vae = _primeiro_existente(raiz, ("ae.safetensors", "*vae*.safetensors"))
    llm = _primeiro_existente(raiz, ("*qwen*.gguf", "*llm*.gguf"))
    if diffusion is None or vae is None or llm is None:
        return None
    return {"diffusion": diffusion, "vae": vae, "llm": llm}


def preflight_sdcpp() -> tuple[bool, str]:
    """Valida binario ``sd-cli`` e pesos GGUF/VAE/LLM do Z-Image-Turbo."""
    bin_path = resolver_binario_sdcpp()
    if bin_path is None:
        return False, (
            f"P3.5: binario sd-cli ausente; instale em {dir_sdcpp() / 'bin' / 'sd-cli'} "
            "ou defina FORGE3D_SDCPP_BIN"
        )
    modelos = resolver_modelo_zimage()
    if modelos is None:
        return False, (
            f"P3.5: pesos Z-Image-Turbo ausentes/incompletos em {dir_modelos_zimage()} "
            "(esperado diffusion GGUF + ae.safetensors + qwen*.gguf)"
        )
    return True, f"pronto (Z-Image-Turbo via {bin_path.name}: {modelos['diffusion'].name})"


def _script_sdcpp_infer() -> Path:
    from .. import paths

    env = os.environ.get("FORGE3D_SDCPP_SCRIPT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    em_dados = paths.raiz_dados() / "tools" / "concept_sdcpp_infer.py"
    if em_dados.is_file() or "FORGE3D_ROOT" in os.environ:
        return em_dados
    cand = Path(__file__).resolve().parents[3] / "tools" / "concept_sdcpp_infer.py"
    return cand if cand.is_file() else em_dados


def montar_comando_sdcpp(item: dict, destino: Path) -> tuple[list[str], dict[str, Any]]:
    """Monta linha de comando ``sd-cli`` e metadados de execucao para Z-Image-Turbo."""
    bin_path = resolver_binario_sdcpp()
    modelos = resolver_modelo_zimage()
    if bin_path is None or modelos is None:
        ok, razao = preflight_sdcpp()
        raise ValueError(razao if not ok else "sd-cli/pesos Z-Image-Turbo indisponiveis")

    prompt = reforcar_prompt_rig((item.get("prompt") or "").strip(), item)
    sufixo = os.environ.get("FORGE3D_CONCEPT_SUFIXO", "").strip()
    if not sufixo:
        from .concept_prompt import SUFIXO_PADRAO

        sufixo = SUFIXO_PADRAO
    efetivo = sufixo_efetivo(prompt, sufixo)
    prompt_final = f"{prompt}, {efetivo}" if (prompt and efetivo) else (prompt or efetivo)
    negative_final = negativo_efetivo(item)
    seed = int(item.get("seed", 20261110))
    largura = int(os.environ.get("FORGE3D_CONCEPT_LARGURA", "512").strip() or "512")
    altura = int(os.environ.get("FORGE3D_CONCEPT_ALTURA", "512").strip() or "512")
    passos = int(os.environ.get("FORGE3D_ZIMAGE_PASSOS", "8").strip() or "8")
    cfg_scale = float(os.environ.get("FORGE3D_ZIMAGE_CFG", "1.0").strip() or "1.0")
    png = destino / "concept.png"
    resultado_path = destino / "concept_resultado.json"

    cmd = [
        str(bin_path),
        "--diffusion-model", str(modelos["diffusion"]),
        "--vae", str(modelos["vae"]),
        "--llm", str(modelos["llm"]),
        "--cfg-scale", str(cfg_scale),
        "--steps", str(passos),
        "-W", str(largura),
        "-H", str(altura),
        "-s", str(seed),
        "--offload-to-cpu",
        "--diffusion-fa",
        "-p", prompt_final,
        "-n", negative_final,
        "-o", str(png),
    ]
    info: dict[str, Any] = {
        "sd_cli": bin_path,
        "modelos": modelos,
        "png": png,
        "resultado_path": resultado_path,
        "prompt_final": prompt_final,
        "negative_final": negative_final,
        "seed": seed,
        "largura": largura,
        "altura": altura,
        "passos": passos,
        "cfg_scale": cfg_scale,
    }
    return cmd, info


def gerar_conceito_zimage(
    item: dict,
    destino: Path,
    *,
    versao: str,
    licenca: dict[str, Any],
    escrever_metadados_fn: Callable[[Path, dict[str, Any]], tuple[Path, Path]],
    normalizar_fn: Callable[[Path], tuple[int, int, str]],
    timeout_s: int = 300,
    subprocess_mod: Any = subprocess,
) -> dict[str, Any]:
    """Executa Z-Image-Turbo via ``tools/concept_sdcpp_infer.py`` (I9 JSON) e grava sidecar."""
    destino.mkdir(parents=True, exist_ok=True)
    _, info = montar_comando_sdcpp(item, destino)
    png: Path = info["png"]
    resultado_path: Path = info["resultado_path"]
    if resultado_path.exists():
        resultado_path.unlink()
    modelos: dict[str, Path] = info["modelos"]
    wrapper_cmd = [
        sys.executable, str(_script_sdcpp_infer()),
        "--sd-cli", str(info["sd_cli"]),
        "--diffusion-model", str(modelos["diffusion"]),
        "--vae", str(modelos["vae"]),
        "--llm", str(modelos["llm"]),
        "--prompt", str(info["prompt_final"]),
        "--negative", str(info["negative_final"]),
        "--seed", str(info["seed"]),
        "--largura", str(info["largura"]),
        "--altura", str(info["altura"]),
        "--passos", str(info["passos"]),
        "--cfg-scale", str(info["cfg_scale"]),
        "--saida", str(png),
        "--resultado", str(resultado_path),
    ]
    t0 = time.monotonic()
    try:
        proc = subprocess_mod.run(wrapper_cmd, check=False, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise erro_provider_run(f"timeout de {timeout_s}s no concept Z-Image-Turbo", id=item.get("id")) from None
    except OSError as exc:
        raise erro_provider_run(f"falha ao executar Z-Image-Turbo: {exc}", id=item.get("id")) from exc

    if not resultado_path.is_file():
        raise erro_provider_run(
            "concept_sdcpp_infer nao escreveu concept_resultado.json",
            id=item.get("id"), exit=proc.returncode, stderr=(proc.stderr or proc.stdout or "")[-1500:],
        )
    resultado = json.loads(resultado_path.read_text(encoding="utf-8"))
    if not resultado.get("ok") or not png.is_file():
        raise erro_provider_run(f"Z-Image-Turbo falhou: {resultado.get('erro')}", id=item.get("id"))

    w_real, h_real, dig = normalizar_fn(png)
    resultado.update({
        "provider_conceito": "z_image_turbo",
        "modelo": f"z_image_turbo/{modelos['diffusion'].name}",
        "tempo_provider_s": round(time.monotonic() - t0, 3),
        "versao": versao,
        "licenca": dict(licenca),
        "prompt_final": info["prompt_final"],
        "negativo": info["negative_final"],
        "pose": "",
        "largura_real": w_real,
        "altura_real": h_real,
        "revisao": dig[:12],
    })
    escrever_metadados_fn(destino, resultado)
    return {"png": png, "meta": resultado}


def sufixo_versao_env(resolver_prov_fn: Callable[[dict | None], str]) -> str:
    """Normaliza ``FORGE3D_CONCEPT_ATTENTION_SLICING`` e ``FORGE3D_PROVIDER_CONCEITO`` para cache (D6)."""
    suf = ""
    as_raw = os.environ.get("FORGE3D_CONCEPT_ATTENTION_SLICING", "").strip().lower()
    as_norm = (
        "" if as_raw in ("", "auto")
        else "on" if as_raw in ("on", "1", "true", "sim")
        else "off" if as_raw in ("off", "0", "false", "nao")
        else "".join(c for c in as_raw if c.isalnum() or c in "-_")
    )
    if as_norm:
        suf += f"+as{as_norm}"
    if os.environ.get("FORGE3D_PROVIDER_CONCEITO", "").strip():
        try:
            prov_res = resolver_prov_fn(None)
            if prov_res != "sd15":
                suf += f"+prov{prov_res}"
        except ValueError as exc:
            print(f"[concept] aviso FORGE3D_PROVIDER_CONCEITO em versao: {exc}", file=sys.stderr)
            suf += "+prov_invalido"
    return suf
