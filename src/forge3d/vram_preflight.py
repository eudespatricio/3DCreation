"""Estimativa deterministica de VRAM pre-download para pesos ``.safetensors`` e ``.gguf``."""

from __future__ import annotations

import io
import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO

__all__ = [
    "detectar_vram_gpu_mb", "estimar_gguf_bytes", "estimar_safetensors_bytes",
    "estimar_vram_caminho", "estimar_vram_hf_repo",
]

logger = logging.getLogger(__name__)
_MAX_HEADER_ST = 64 * 1024 * 1024
_MAX_STR_GGUF = 16 * 1024 * 1024
_MAX_ITENS_GGUF = 1_000_000
_KV_FIXO: dict[int, int] = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_GGML_TIPOS: dict[int, tuple[str, int, int]] = {
    0: ("F32", 1, 4), 1: ("F16", 1, 2), 2: ("Q4_0", 32, 18), 3: ("Q4_1", 32, 20),
    6: ("Q5_0", 32, 22), 7: ("Q5_1", 32, 24), 8: ("Q8_0", 32, 34), 9: ("Q8_1", 32, 36),
    10: ("Q2_K", 256, 84), 11: ("Q3_K", 256, 110), 12: ("Q4_K", 256, 144), 13: ("Q5_K", 256, 176),
    14: ("Q6_K", 256, 210), 15: ("Q8_K", 256, 292), 16: ("IQ2_XXS", 256, 66), 17: ("IQ2_XS", 256, 74),
    18: ("IQ3_XXS", 256, 98), 19: ("IQ1_S", 256, 50), 20: ("IQ4_NL", 32, 18), 21: ("IQ3_S", 256, 110),
    22: ("IQ2_S", 256, 82), 23: ("IQ4_XS", 256, 136), 24: ("I8", 1, 1), 25: ("I16", 1, 2),
    26: ("I32", 1, 4), 27: ("I64", 1, 8), 28: ("F64", 1, 8), 29: ("IQ1_M", 256, 56), 30: ("BF16", 1, 2),
}


def detectar_vram_gpu_mb(padrao_mb: float = 6144.0) -> float:
    """Le VRAM livre em MiB via ``nvidia-smi``; devolve ``padrao_mb`` quando sem GPU."""
    if not (exe := shutil.which("nvidia-smi")):
        return padrao_mb
    try:
        saida = subprocess.run(
            [exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        val = float(saida.splitlines()[0].strip()) if saida else 0.0
        return val if val > 0 else padrao_mb
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.debug("nvidia-smi indisponivel para detectar VRAM: %s", exc)
        return padrao_mb


def _parse_header_safetensors(header_raw: bytes, nome_arq: str, limite_payload: int | None) -> dict[str, Any]:
    try:
        cab = json.loads(header_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON safetensors invalido em {nome_arq}: {exc}") from exc
    if not isinstance(cab, dict):
        raise ValueError(f"cabecalho safetensors nao e objeto em {nome_arq}")

    tensores = weights_bytes = 0
    dtypes: dict[str, int] = {}
    for chave, info in cab.items():
        if chave == "__metadata__":
            continue
        if not isinstance(info, dict):
            raise ValueError(f"tensor malformado '{chave}' em {nome_arq}")
        dtype, offs = info.get("dtype"), info.get("data_offsets")
        if (
            not isinstance(dtype, str) or not isinstance(offs, list) or len(offs) != 2
            or not isinstance(offs[0], int) or not isinstance(offs[1], int)
            or isinstance(offs[0], bool) or isinstance(offs[1], bool) or offs[0] < 0 or offs[1] < offs[0]
        ):
            raise ValueError(f"data_offsets/dtype invalidos em '{chave}' ({nome_arq})")
        if limite_payload is not None and offs[1] > limite_payload:
            raise ValueError(f"safetensors truncado para '{chave}' em {nome_arq}")
        tensores += 1
        weights_bytes += offs[1] - offs[0]
        dtypes[dtype] = dtypes.get(dtype, 0) + 1
    return {"formato": "safetensors", "arquivo": nome_arq, "tensores": tensores, "weights_bytes": weights_bytes, "dtypes": dtypes}


def estimar_safetensors_bytes(caminho: Path) -> dict[str, Any]:
    """Le apenas o cabecalho JSON de um ``.safetensors`` e soma os bytes dos tensores."""
    p = Path(caminho)
    try:
        with p.open("rb") as f:
            tam_arq = f.seek(0, io.SEEK_END)
            if tam_arq < 8:
                raise ValueError(f"safetensors truncado (< 8B): {p}")
            f.seek(0)
            tam_cab = struct.unpack("<Q", f.read(8))[0]
            if tam_cab == 0 or tam_cab > _MAX_HEADER_ST or 8 + tam_cab > tam_arq:
                raise ValueError(f"cabecalho safetensors invalido ({tam_cab} B): {p}")
            cab_bytes = f.read(tam_cab)
    except OSError as exc:
        raise ValueError(f"erro de leitura em {p}: {exc}") from exc
    return _parse_header_safetensors(cab_bytes, str(p), tam_arq - 8 - tam_cab)


def _ler_exato(f: BinaryIO, n: int) -> bytes:
    dados = f.read(n)
    if len(dados) != n:
        raise ValueError("arquivo GGUF truncado")
    return dados


def _pular_str_gguf(f: BinaryIO) -> str:
    tam = struct.unpack("<Q", _ler_exato(f, 8))[0]
    if tam > _MAX_STR_GGUF:
        raise ValueError(f"string GGUF acima do limite: {tam}")
    try:
        return _ler_exato(f, tam).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"string GGUF UTF-8 invalida: {exc}") from exc


def _pular_valor_gguf(f: BinaryIO, vtype: int, prof: int = 0) -> None:
    if prof > 4:
        raise ValueError("aninhamento excessivo de array em GGUF")
    if (fixo := _KV_FIXO.get(vtype)) is not None:
        _ler_exato(f, fixo)
    elif vtype == 8:
        tam = struct.unpack("<Q", _ler_exato(f, 8))[0]
        if tam > _MAX_STR_GGUF:
            raise ValueError(f"valor string GGUF acima do limite: {tam}")
        _ler_exato(f, tam)
    elif vtype == 9:
        sub_t, qtd = struct.unpack("<IQ", _ler_exato(f, 12))
        if qtd > _MAX_ITENS_GGUF:
            raise ValueError(f"array GGUF acima do limite: {qtd}")
        if (sub_fixo := _KV_FIXO.get(sub_t)) is not None:
            _ler_exato(f, sub_fixo * qtd)
        else:
            for _ in range(qtd):
                _pular_valor_gguf(f, sub_t, prof + 1)
    else:
        raise ValueError(f"tipo de metadado GGUF desconhecido: {vtype}")


def estimar_gguf_bytes(caminho: Path) -> dict[str, Any]:
    """Valida e percorre metadados + tensor infos de um ``.gguf`` v2/v3."""
    p = Path(caminho)
    try:
        with p.open("rb") as f:
            tam_arq = f.seek(0, io.SEEK_END)
            f.seek(0)
            if _ler_exato(f, 4) != b"GGUF":
                raise ValueError(f"magic GGUF invalido: {p}")
            versao, n_tens, n_kv = struct.unpack("<IQQ", _ler_exato(f, 20))
            if versao not in (2, 3) or n_tens > _MAX_ITENS_GGUF or n_kv > _MAX_ITENS_GGUF:
                raise ValueError(f"cabecalho GGUF invalido (v={versao}): {p}")
            for _ in range(n_kv):
                _pular_str_gguf(f)
                _pular_valor_gguf(f, struct.unpack("<I", _ler_exato(f, 4))[0])
            weights_bytes = max_fim = 0
            tipos: dict[str, int] = {}
            for _ in range(n_tens):
                _pular_str_gguf(f)
                n_dims = struct.unpack("<I", _ler_exato(f, 4))[0]
                if n_dims > 16:
                    raise ValueError(f"n_dims GGUF invalido ({n_dims}): {p}")
                dims = [struct.unpack("<Q", _ler_exato(f, 8))[0] for _ in range(n_dims)]
                g_tipo, offset = struct.unpack("<IQ", _ler_exato(f, 12))
                if (info_t := _GGML_TIPOS.get(g_tipo)) is None:
                    raise ValueError(f"tipo GGML desconhecido ({g_tipo}): {p}")
                nome_t, bloco, bytes_bloco = info_t
                n_el = math.prod(dims) if dims else 0
                t_bytes = ((n_el + bloco - 1) // bloco) * bytes_bloco
                weights_bytes += t_bytes
                max_fim = max(max_fim, offset + t_bytes)
                tipos[nome_t] = tipos.get(nome_t, 0) + 1
            if f.tell() + max_fim > tam_arq:
                raise ValueError(f"payload GGUF truncado em {p}")
    except OSError as exc:
        raise ValueError(f"erro de leitura GGUF em {p}: {exc}") from exc
    return {"formato": "gguf", "arquivo": str(p), "versao": int(versao), "tensores": int(n_tens), "weights_bytes": int(weights_bytes), "tipos": tipos}


def _resumir_orcamento(
    alvo: str, detalhes: list[dict[str, Any]], vram_disponivel_mb: float | None, fator_overhead: float, ativacoes_mb: float
) -> dict[str, Any]:
    vram_disp = detectar_vram_gpu_mb() if vram_disponivel_mb is None else float(vram_disponivel_mb)
    weights_mb = sum(int(d["weights_bytes"]) for d in detalhes) / (1024.0 * 1024.0)
    est_mb = weights_mb * float(fator_overhead) + float(ativacoes_mb)
    return {
        "alvo": alvo, "arquivos": len(detalhes), "weights_mb": round(weights_mb, 4),
        "estimativa_vram_mb": round(est_mb, 2), "vram_disponivel_mb": round(vram_disp, 2),
        "folga_mb": round(vram_disp - est_mb, 2), "cabe": bool(est_mb <= vram_disp), "detalhes": detalhes,
    }


def _estimar_arquivo(p: Path) -> dict[str, Any]:
    suf = p.suffix.lower()
    if suf == ".safetensors":
        return estimar_safetensors_bytes(p)
    if suf == ".gguf":
        return estimar_gguf_bytes(p)
    raise ValueError(f"extensao de pesos nao suportada: {p.name}")


def estimar_vram_caminho(
    alvo: Path | str, *, vram_disponivel_mb: float | None = None, fator_overhead: float = 1.25, ativacoes_mb: float = 768.0
) -> dict[str, Any]:
    """Estima VRAM exigida para um arquivo de pesos ou diretorio local."""
    p = Path(alvo)
    if not p.exists():
        raise ValueError(f"caminho inexistente: {p}")
    detalhes: list[dict[str, Any]] = []
    if p.is_file():
        detalhes.append(_estimar_arquivo(p))
    else:
        for arq in sorted(p.rglob("*")):
            if arq.is_file() and arq.suffix.lower() in (".safetensors", ".gguf"):
                try:
                    detalhes.append(_estimar_arquivo(arq))
                except ValueError as exc:
                    logger.debug("arquivo de pesos corrompido ignorado em '%s': %s", arq, exc)
    return _resumir_orcamento(str(p), detalhes, vram_disponivel_mb, fator_overhead, ativacoes_mb)


def _safetensors_remoto(url: str, nome: str, tam_total: int | None, timeout_s: float) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-7"}), timeout=timeout_s) as r8:
            b8 = r8.read(8)
        if len(b8) < 8 or not (0 < (tam_cab := struct.unpack("<Q", b8)[0]) <= _MAX_HEADER_ST):
            return None
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes=8-{7 + tam_cab}"}), timeout=timeout_s) as rh:
            cab_b = rh.read(tam_cab)
        if len(cab_b) != tam_cab:
            return None
        lim = (tam_total - 8 - tam_cab) if tam_total is not None and tam_total >= 8 + tam_cab else None
        return _parse_header_safetensors(cab_b, nome, lim)
    except (OSError, urllib.error.URLError, ValueError, struct.error) as exc:
        logger.debug("inspecao Range remota falhou para '%s', usando tamanho da arvore: %s", nome, exc)
        return None


def estimar_vram_hf_repo(
    repo_id: str, *, vram_disponivel_mb: float | None = None, filtro_arquivo: str | None = None,
    fator_overhead: float = 1.25, ativacoes_mb: float = 768.0, timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Consulta a arvore do repositorio HuggingFace e estima VRAM antes do download."""
    repo = repo_id.strip().strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo:
        raise ValueError(f"repo_id invalido: {repo_id!r}")
    base = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/api/models/{repo}/tree/main?recursive=1"), timeout=timeout_s) as resp:
            arvore = json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"falha ao consultar HuggingFace '{repo}': {exc}") from exc

    itens = arvore.get("siblings", []) if isinstance(arvore, dict) else (arvore if isinstance(arvore, list) else [])
    filtro_low = filtro_arquivo.lower() if filtro_arquivo else None
    detalhes: list[dict[str, Any]] = []
    for ent in itens:
        if not isinstance(ent, dict) or ent.get("type", "file") != "file":
            continue
        rel = str(ent.get("path") or ent.get("rfilename") or "")
        suf = Path(rel).suffix.lower()
        if suf not in (".safetensors", ".gguf") or (filtro_low and filtro_low not in rel.lower()):
            continue
        tam_raw = ent["lfs"]["size"] if isinstance(ent.get("lfs"), dict) and isinstance(ent["lfs"].get("size"), int) else ent.get("size")
        tam = int(tam_raw) if isinstance(tam_raw, int) and tam_raw >= 0 else None
        det = _safetensors_remoto(f"{base}/{repo}/resolve/main/{rel}", rel, tam, timeout_s) if suf == ".safetensors" else None
        detalhes.append(det or {"formato": suf.lstrip("."), "arquivo": rel, "weights_bytes": tam or 0})
    return _resumir_orcamento(repo, detalhes, vram_disponivel_mb, fator_overhead, ativacoes_mb)
