"""Telemetria de sanidade fisica PBR (albedo dieletrico, metal escuro, roughness plano)."""

from __future__ import annotations

import base64
import io
import logging
import math
import struct
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from PIL import Image, UnidentifiedImageError

from .qc_glb_mat import _eh_int

__all__ = [
    "LIMIAR_ALBEDO_EXTREMO_FRAC",
    "LIMIAR_DIELETRICO_CLARO_SRGB",
    "LIMIAR_DIELETRICO_ESCURO_SRGB",
    "LIMIAR_FUNDO_UV_PRETO_MAX_FRAC",
    "LIMIAR_FUNDO_UV_PRETO_MIN_FRAC",
    "LIMIAR_METAL_ESCURO_FRAC",
    "LIMIAR_METAL_FRAC_MIN",
    "LIMIAR_METAL_LUM_ESCURO_SRGB",
    "LIMIAR_ROUGHNESS_PLANO_STD",
    "avaliar_sanidade_pbr",
    "avaliar_sanidade_pbr_glb",
]

logger = logging.getLogger(__name__)

LIMIAR_DIELETRICO_ESCURO_SRGB = 20.0
LIMIAR_DIELETRICO_CLARO_SRGB = 235.0
LIMIAR_METAL_FRAC_MIN = 0.10
LIMIAR_METAL_LUM_ESCURO_SRGB = 130.0
LIMIAR_METAL_ESCURO_FRAC = 0.50
LIMIAR_ROUGHNESS_PLANO_STD = 0.010
LIMIAR_ALBEDO_EXTREMO_FRAC = 0.15
LIMIAR_FUNDO_UV_PRETO_MIN_FRAC = 0.02
LIMIAR_FUNDO_UV_PRETO_MAX_FRAC = 0.95


def _abrir_imagem(dados: bytes | None) -> Image.Image | None:
    if not dados:
        return None
    try:
        with Image.open(io.BytesIO(dados)) as im:
            im.load()
            return im.copy() if im.size[0] > 0 and im.size[1] > 0 else None
    except (OSError, ValueError, EOFError, struct.error, UnidentifiedImageError) as exc:
        logger.debug("mapa PBR ilegivel ignorado: %s", exc)
        return None


def _redimensionar(im: Image.Image, alvo: tuple[int, int]) -> Image.Image:
    return im.resize(alvo, Image.Resampling.BILINEAR) if im.size != alvo else im


def avaliar_sanidade_pbr(
    basecolor_bytes: bytes | None,
    *,
    orm_bytes: bytes | None = None,
    metallic_bytes: bytes | None = None,
    roughness_bytes: bytes | None = None,
    max_px: int = 256,
) -> dict[str, Any]:
    """Mede metricas fisicas sRGB/lineares de mapas PBR sem reprovar o gate G4."""
    im_bc = _abrir_imagem(basecolor_bytes)
    im_orm = _abrir_imagem(orm_bytes)
    im_met = _abrir_imagem(metallic_bytes)
    im_rough = _abrir_imagem(roughness_bytes)

    ref = next((m for m in (im_bc, im_orm, im_met, im_rough) if m is not None), None)
    if ref is None:
        return {"avaliado": False, "avisos": []}

    limite = max(1, int(max_px))
    w0, h0 = ref.size
    esc = limite / float(max(w0, h0)) if max(w0, h0) > limite else 1.0
    alvo = (max(1, round(w0 * esc)), max(1, round(h0 * esc)))

    n_total = alvo[0] * alvo[1]
    indices = list(range(n_total))
    rgb_px: list[tuple[int, int, int]] | None = None
    alpha_filtrado = False

    if im_bc is not None:
        tem_alpha = im_bc.mode in ("RGBA", "LA") or "transparency" in im_bc.info
        dados_bc = list(_redimensionar(im_bc.convert("RGBA" if tem_alpha else "RGB"), alvo).getdata())
        if tem_alpha:
            opacos = [i for i, p in enumerate(dados_bc) if p[3] >= 128]
            if 0 < len(opacos) < n_total:
                indices = opacos
                alpha_filtrado = True
        rgb_px = [(int(p[0]), int(p[1]), int(p[2])) for p in dados_bc]

    fundo_uv_preto_frac = 0.0
    fundo_uv_filtrado = False
    if rgb_px is not None and indices:
        pretos = sum(1 for i in indices if rgb_px[i] == (0, 0, 0))
        exact_black_frac = pretos / len(indices)
        fundo_uv_preto_frac = round(exact_black_frac, 4)
        if (
            not alpha_filtrado
            and LIMIAR_FUNDO_UV_PRETO_MIN_FRAC <= exact_black_frac < LIMIAR_FUNDO_UV_PRETO_MAX_FRAC
        ):
            nao_pretos = [i for i in indices if rgb_px[i] != (0, 0, 0)]
            if nao_pretos:
                indices = nao_pretos
                fundo_uv_filtrado = True

    orm_px = list(_redimensionar(im_orm.convert("RGB"), alvo).getdata()) if im_orm is not None else None
    if im_met is not None:
        met_vals = [p[0] / 255.0 for p in list(_redimensionar(im_met.convert("RGB"), alvo).getdata())]
    elif orm_px is not None:
        met_vals = [p[2] / 255.0 for p in orm_px]
    else:
        met_vals = [0.0] * n_total

    rough_vals: list[float] | None = None
    if im_rough is not None:
        rough_vals = [p[0] / 255.0 for p in list(_redimensionar(im_rough.convert("RGB"), alvo).getdata())]
    elif orm_px is not None:
        rough_vals = [p[1] / 255.0 for p in orm_px]

    n_val = len(indices)
    albedo_diel_media: float | None = None
    albedo_extremo_frac = 0.0
    lums: list[float] = []

    if rgb_px is not None and n_val > 0:
        lums = [0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in rgb_px]
        if diel := [lums[i] for i in indices if met_vals[i] < 0.2]:
            albedo_diel_media = round(sum(diel) / len(diel), 2)
        extremos = sum(1 for i in indices if max(rgb_px[i]) <= 5 or min(rgb_px[i]) >= 250)
        albedo_extremo_frac = round(extremos / n_val, 4)

    metais = [i for i in indices if met_vals[i] >= 0.8]
    metal_frac = round(len(metais) / n_val, 4) if n_val > 0 else 0.0
    metal_escuro_frac = (
        round(sum(1 for i in metais if lums[i] < LIMIAR_METAL_LUM_ESCURO_SRGB) / len(metais), 4)
        if rgb_px is not None and metal_frac >= LIMIAR_METAL_FRAC_MIN and metais
        else 0.0
    )

    rough_media: float | None = None
    rough_std: float | None = None
    if rough_vals is not None and n_val > 0:
        amostra_r = [rough_vals[i] for i in indices]
        media_r = sum(amostra_r) / n_val
        rough_media = round(media_r, 4)
        rough_std = round(math.sqrt(sum((v - media_r) ** 2 for v in amostra_r) / n_val), 4)
    rough_plano = bool(rough_std is not None and rough_std < LIMIAR_ROUGHNESS_PLANO_STD)

    avisos: list[str] = []
    if albedo_diel_media is not None and albedo_diel_media < LIMIAR_DIELETRICO_ESCURO_SRGB:
        avisos.append("dieletrico_muito_escuro")
    if albedo_diel_media is not None and albedo_diel_media > LIMIAR_DIELETRICO_CLARO_SRGB:
        avisos.append("dieletrico_muito_claro")
    if metal_frac >= LIMIAR_METAL_FRAC_MIN and metal_escuro_frac >= LIMIAR_METAL_ESCURO_FRAC:
        avisos.append("metal_albedo_escuro")
    if rough_plano:
        avisos.append("roughness_plano")
    if albedo_extremo_frac >= LIMIAR_ALBEDO_EXTREMO_FRAC:
        avisos.append("albedo_extremo")

    return {
        "avaliado": True,
        "albedo_dieletrico_media_srgb": albedo_diel_media,
        "albedo_extremo_frac": albedo_extremo_frac,
        "metal_frac": metal_frac,
        "metal_escuro_frac": metal_escuro_frac,
        "roughness_media": rough_media,
        "roughness_std": rough_std,
        "roughness_plano": rough_plano,
        "fundo_uv_preto_frac": fundo_uv_preto_frac,
        "fundo_uv_filtrado": fundo_uv_filtrado,
        "avisos": avisos,
    }


def _ler_arquivo_confinado(pasta_res: Path, rel_path: str, origem: str) -> bytes | None:
    if not rel_path or "://" in rel_path:
        logger.warning("%s PBR com URI externa/invalida ignorado: '%s'", origem, rel_path)
        return None
    try:
        caminho = (pasta_res / rel_path).resolve()
    except OSError as exc:
        logger.warning("caminho %s PBR invalido '%s': %s", origem, rel_path, exc)
        return None
    if not caminho.is_relative_to(pasta_res):
        logger.warning("%s PBR fora da pasta do asset ignorado: '%s'", origem, rel_path)
        return None
    if not caminho.is_file():
        return None
    try:
        return caminho.read_bytes()
    except OSError as exc:
        logger.debug("falha ao ler %s PBR '%s': %s", origem, caminho, exc)
        return None


def _bytes_imagem_gltf(
    gltf: dict[str, Any], binario: bytes, tex_info: Any, *, pasta_res: Path | None = None
) -> bytes | None:
    if not isinstance(tex_info, dict):
        return None
    texs, imgs, vistas = gltf.get("textures"), gltf.get("images"), gltf.get("bufferViews")
    ti = tex_info.get("index")
    if not isinstance(texs, list) or not isinstance(imgs, list) or not _eh_int(ti) or not (0 <= ti < len(texs)):
        return None
    src = texs[ti].get("source") if isinstance(texs[ti], dict) else None
    if not _eh_int(src) or not (0 <= src < len(imgs)) or not isinstance(imgs[src], dict):
        return None
    im = imgs[src]
    bv_idx = im.get("bufferView")
    if isinstance(vistas, list) and _eh_int(bv_idx) and 0 <= bv_idx < len(vistas) and isinstance(vistas[bv_idx], dict):
        off, tam = vistas[bv_idx].get("byteOffset", 0), vistas[bv_idx].get("byteLength", 0)
        if _eh_int(off) and off >= 0 and _eh_int(tam) and tam > 0:
            return binario[off : off + tam]
    uri = im.get("uri")
    if isinstance(uri, str) and uri:
        if uri.startswith("data:") and "," in uri:
            cab, corpo = uri.split(",", 1)
            if ";base64" in cab:
                try:
                    return base64.b64decode(corpo)
                except ValueError as exc:
                    logger.debug("data URI base64 invalida em imagem glTF: %s", exc)
        elif pasta_res is not None:
            return _ler_arquivo_confinado(pasta_res, unquote(uri), "uri glTF")
    return None


def avaliar_sanidade_pbr_glb(
    gltf: dict[str, Any], binario: bytes, pasta: Path, arquivos: list[dict[str, Any]]
) -> dict[str, Any]:
    """Resolve sidecars e texturas PBR embutidas no GLB e executa a telemetria."""
    pasta_res = pasta.resolve()
    bc_b = orm_b = met_b = rough_b = None
    for arq in arquivos:
        if not isinstance(arq, dict) or not arq.get("caminho"):
            continue
        papel = str(arq.get("papel") or "").strip().lower()
        dados = _ler_arquivo_confinado(pasta_res, str(arq["caminho"]), "sidecar")
        if dados is None:
            continue
        if papel in ("basecolor", "albedo", "textura") and (bc_b is None or papel == "basecolor"):
            bc_b = dados
        elif papel == "orm" and orm_b is None:
            orm_b = dados
        elif papel == "metallic" and met_b is None:
            met_b = dados
        elif papel == "roughness" and rough_b is None:
            rough_b = dados

    if isinstance(mats := gltf.get("materials"), list):
        for mat in mats:
            pbr = mat.get("pbrMetallicRoughness") if isinstance(mat, dict) else None
            if isinstance(pbr, dict):
                bc_b = bc_b or _bytes_imagem_gltf(gltf, binario, pbr.get("baseColorTexture"), pasta_res=pasta_res)
                orm_b = orm_b or _bytes_imagem_gltf(
                    gltf, binario, pbr.get("metallicRoughnessTexture"), pasta_res=pasta_res
                )

    return avaliar_sanidade_pbr(bc_b, orm_bytes=orm_b, metallic_bytes=met_b, roughness_bytes=rough_b)
