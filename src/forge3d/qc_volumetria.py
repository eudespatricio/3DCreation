"""Portao G15b: avaliacao volumetrica e multi-angulo em Python puro + Pillow."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
import logging
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .errors import ForgeError
from .qc_fidelidade import _carregar_mascara_arquivo
from .qc_geom import topologia
from .qc_glb import malha

logger = logging.getLogger(__name__)

MIN_DEPTH_RATIO_G15B = 0.08
MIN_DEPTH_RATIO_SOFT_G15B = 0.12
MIN_AABB_FILL_G15B = 0.06
MIN_SHELL_SOLIDITY_G15B = 0.11
MIN_FRONT_BACK_COVERAGE_G15B = 0.55
MAX_THIN_SLICE_FRAC_G15B = 0.55
MIN_Z_FILL_G15B = 0.16
MIN_BACK_IOU_G15B = 0.40
MAX_INTERIOR_HOLE_RATIO = 0.015
MAX_INTERIOR_HOLE_COUNT = 4
_TAGS_ISENTAS_VAZADO = frozenset({"vazado", "portal", "arco", "anel", "grade", "ponte"})
_PARTES_PARES_G15B = frozenset({"ombreiras", "luvas", "botas"})
_PARTES_CASCA_G15B = frozenset({"peitoral", "elmo", "calcas", "calças", "botas", "luvas", "ombreiras"})
_MARGEM_GRID = 4


def _nao_aplicavel() -> dict[str, Any]:
    return {
        "aplicavel": False,
        "aprovado": True,
        "motivos": [],
        "depth_ratio_z": 0.0,
        "aabb_fill": 0.0,
        "shell_solidity": 0.0,
        "front_cov": 0.0,
        "back_cov": 0.0,
        "thin_slice_frac": 0.0,
        "z_fill_ratio": 0.0,
        "back_iou": None,
        "interior_hole_area_ratio": 0.0,
        "interior_hole_count": 0,
        "buracos_por_vista": {},
    }


def _deve_pular(
    gltf: dict,
    pos: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    item: dict,
) -> bool:
    if not pos or not tris:
        return True
    raw_asset = gltf.get("asset")
    gen = str((raw_asset.get("generator") if isinstance(raw_asset, dict) else "") or "").strip().lower()
    if len(tris) <= 48 or gen.startswith("forge3d-e2e") or gen.startswith("forge3d-test"):
        return True
    rota = str(item.get("rota") or "").strip()
    if bool(item.get("extrudir_2d")) or rota == "extrude_2d":
        return True
    if bool(item.get("alpha_cards")):
        return True
    raw_anexo = item.get("anexo")
    parte = str(
        item.get("parte") or (raw_anexo.get("parte") if isinstance(raw_anexo, dict) else "") or ""
    ).strip()
    if parte in ("arma", "escudo", "capa"):
        return True
    if str(item.get("tipo") or "").strip() in ("textura", "mapa_setor"):
        return True
    return rota == "blocky" and len(tris) <= 128


def _rasterizar_volumetria_frontal(
    pos: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    dz: float,
    tamanho: int,
    margem: int = _MARGEM_GRID,
) -> tuple[float, float, float, float, float]:
    us = [-p[0] for p in pos]
    vs = [p[1] for p in pos]
    min_u, max_v = min(us), max(vs)
    bw = max(max(us) - min_u, 1e-6)
    bh = max(max_v - min(vs), 1e-6)
    escala = max(1, tamanho - 2 * margem) / max(bw, bh)
    ox = (tamanho - bw * escala) / 2.0
    oy = (tamanho - bh * escala) / 2.0
    sx_v = [ox + (u - min_u) * escala for u in us]
    sy_v = [oy + (max_v - v) * escala for v in vs]

    n_cel = tamanho * tamanho
    touched = [False] * n_cel
    z_min = [math.inf] * n_cel
    z_max = [-math.inf] * n_cel
    has_front = [False] * n_cel
    has_back = [False] * n_cel
    n_pts = len(pos)

    for a, b, c in tris:
        if a < 0 or b < 0 or c < 0 or a >= n_pts or b >= n_pts or c >= n_pts:
            continue
        pa, pb, pc = pos[a], pos[b], pos[c]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        norma = math.sqrt(nx * nx + ny * ny + nz * nz)
        if norma <= 1e-12:
            continue
        nz_u = nz / norma
        eh_front = nz_u < -0.1
        eh_back = nz_u > 0.1

        x0, y0, z0 = sx_v[a], sy_v[a], pa[2]
        x1, y1, z1 = sx_v[b], sy_v[b], pb[2]
        x2, y2, z2 = sx_v[c], sy_v[c], pc[2]
        det = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
        if abs(det) <= 1e-12:
            continue
        inv_det = 1.0 / det
        ix0 = max(0, min(tamanho - 1, int(math.floor(min(x0, x1, x2)))))
        ix1 = max(0, min(tamanho - 1, int(math.floor(max(x0, x1, x2)))))
        iy0 = max(0, min(tamanho - 1, int(math.floor(min(y0, y1, y2)))))
        iy1 = max(0, min(tamanho - 1, int(math.floor(max(y0, y1, y2)))))
        zlo, zhi = min(z0, z1, z2), max(z0, z1, z2)

        for py in range(iy0, iy1 + 1):
            cy = py + 0.5
            row = py * tamanho
            for px in range(ix0, ix1 + 1):
                cx = px + 0.5
                w0 = ((x1 - cx) * (y2 - cy) - (y1 - cy) * (x2 - cx)) * inv_det
                if w0 < -1e-6:
                    continue
                w1 = ((x2 - cx) * (y0 - cy) - (y2 - cy) * (x0 - cx)) * inv_det
                if w1 < -1e-6:
                    continue
                w2 = 1.0 - w0 - w1
                if w2 < -1e-6:
                    continue
                zp = max(zlo, min(zhi, w0 * z0 + w1 * z1 + w2 * z2))
                idx = row + px
                touched[idx] = True
                if zp < z_min[idx]:
                    z_min[idx] = zp
                if zp > z_max[idx]:
                    z_max[idx] = zp
                if eh_front:
                    has_front[idx] = True
                if eh_back:
                    has_back[idx] = True

    sil_idxs = [i for i, t in enumerate(touched) if t]
    sil_pixels = len(sil_idxs)
    denom_px = float(max(1, sil_pixels))
    dz_safe = max(dz, 1e-6)
    lim_fino = 0.05 * dz_safe
    front_cov = sum(1 for i in sil_idxs if has_front[i]) / denom_px
    back_cov = sum(1 for i in sil_idxs if has_back[i]) / denom_px
    spans = [z_max[i] - z_min[i] for i in sil_idxs]
    thin_slice_frac = sum(1 for s in spans if s < lim_fino) / denom_px
    z_fill_ratio = (sum(spans) / denom_px) / dz_safe if sil_pixels > 0 else 0.0
    sil_bbox_frac = sil_pixels / max(1.0, (bw * escala) * (bh * escala))
    return front_cov, back_cov, thin_slice_frac, z_fill_ratio, sil_bbox_frac


def _calcular_back_iou(
    pos: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    concept_back: Path | None,
    tamanho: int,
    margem: int = _MARGEM_GRID,
) -> float | None:
    if concept_back is None:
        return None
    cb_path = Path(concept_back)
    if not cb_path.is_file():
        return None
    try:
        m_back = (
            _carregar_mascara_arquivo(cb_path)
            if tamanho == 64
            else _carregar_mascara_arquivo(cb_path, tamanho=tamanho)
        )
    except ForgeError as exc:
        logger.debug("concept_back ilegivel em G15b '%s': %s", cb_path, exc)
        return None

    us = [p[0] for p in pos]
    vs = [p[1] for p in pos]
    min_u, max_v = min(us), max(vs)
    bw = max(max(us) - min_u, 1e-6)
    bh = max(max_v - min(vs), 1e-6)
    escala = max(1, tamanho - 2 * margem) / max(bw, bh)
    ox = (tamanho - bw * escala) / 2.0
    oy = (tamanho - bh * escala) / 2.0
    im = Image.new("L", (tamanho, tamanho), 0)
    draw, n_pts = ImageDraw.Draw(im), len(us)
    for a, b, c in tris:
        if min(a, b, c) >= 0 and max(a, b, c) < n_pts:
            pts_2d = [(ox + (us[i] - min_u) * escala, oy + (max_v - vs[i]) * escala) for i in (a, b, c)]
            draw.polygon(pts_2d, fill=255)
    mask_glb, mask_ref = list(im.getdata()), m_back["mask"]
    inter = sum(1 for a, b in zip(mask_ref, mask_glb) if a > 0 and b > 0)
    uniao = sum(1 for a, b in zip(mask_ref, mask_glb) if a > 0 or b > 0)
    return inter / float(uniao) if uniao > 0 else 0.0


def detectar_buracos_silhueta_2d(
    mask_bin: Sequence[bool], w: int, h: int, *, min_area_px: int = 3
) -> dict[str, Any]:
    """Detecta buracos internos (fundo nao alcancavel da borda) via BFS 4-conexo em mascara binaria."""
    total = w * h
    if w <= 0 or h <= 0 or len(mask_bin) < total:
        return {"filled_px": 0, "hole_px": 0, "interior_hole_area_ratio": 0.0, "interior_hole_count": 0}
    filled_px = sum(1 for i in range(total) if mask_bin[i])
    if filled_px == 0:
        return {"filled_px": 0, "hole_px": 0, "interior_hole_area_ratio": 0.0, "interior_hole_count": 0}

    exterior = bytearray(total)
    fila: deque[int] = deque()
    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if not mask_bin[idx] and not exterior[idx]:
                exterior[idx] = 1
                fila.append(idx)
    for y in range(1, h - 1):
        for x in (0, w - 1):
            idx = y * w + x
            if not mask_bin[idx] and not exterior[idx]:
                exterior[idx] = 1
                fila.append(idx)

    while fila:
        cur = fila.popleft()
        cx, cy = cur % w, cur // w
        if cx > 0 and not mask_bin[cur - 1] and not exterior[cur - 1]:
            exterior[cur - 1] = 1
            fila.append(cur - 1)
        if cx + 1 < w and not mask_bin[cur + 1] and not exterior[cur + 1]:
            exterior[cur + 1] = 1
            fila.append(cur + 1)
        if cy > 0 and not mask_bin[cur - w] and not exterior[cur - w]:
            exterior[cur - w] = 1
            fila.append(cur - w)
        if cy + 1 < h and not mask_bin[cur + w] and not exterior[cur + w]:
            exterior[cur + w] = 1
            fila.append(cur + w)

    visitado_h = bytearray(total)
    hole_px = 0
    interior_hole_count = 0
    for idx0 in range(total):
        if mask_bin[idx0] or exterior[idx0] or visitado_h[idx0]:
            continue
        visitado_h[idx0] = 1
        fila.append(idx0)
        comp_area = 0
        while fila:
            cur = fila.popleft()
            comp_area += 1
            cx, cy = cur % w, cur // w
            if cx > 0 and not mask_bin[cur - 1] and not exterior[cur - 1] and not visitado_h[cur - 1]:
                visitado_h[cur - 1] = 1
                fila.append(cur - 1)
            if cx + 1 < w and not mask_bin[cur + 1] and not exterior[cur + 1] and not visitado_h[cur + 1]:
                visitado_h[cur + 1] = 1
                fila.append(cur + 1)
            if cy > 0 and not mask_bin[cur - w] and not exterior[cur - w] and not visitado_h[cur - w]:
                visitado_h[cur - w] = 1
                fila.append(cur - w)
            if cy + 1 < h and not mask_bin[cur + w] and not exterior[cur + w] and not visitado_h[cur + w]:
                visitado_h[cur + w] = 1
                fila.append(cur + w)
        if comp_area >= min_area_px:
            interior_hole_count += 1
            hole_px += comp_area

    denom = filled_px + hole_px
    ratio = round(hole_px / float(denom), 6) if denom > 0 else 0.0
    return {
        "filled_px": filled_px,
        "hole_px": hole_px,
        "interior_hole_area_ratio": ratio,
        "interior_hole_count": interior_hole_count,
    }


def _rasterizar_vista_2d(
    pos: Sequence[tuple[float, float, float]],
    tris: Sequence[tuple[int, int, int]],
    eixos: tuple[tuple[int, float], tuple[int, float]],
    tamanho: int,
    margem: int = _MARGEM_GRID,
) -> list[bool]:
    (iu, su), (iv, sv) = eixos
    us = [p[iu] * su for p in pos]
    vs = [p[iv] * sv for p in pos]
    min_u, max_v = min(us), max(vs)
    bw = max(max(us) - min_u, 1e-6)
    bh = max(max_v - min(vs), 1e-6)
    escala = max(1, tamanho - 2 * margem) / max(bw, bh)
    ox = (tamanho - bw * escala) / 2.0
    oy = (tamanho - bh * escala) / 2.0
    sx_v = [ox + (u - min_u) * escala for u in us]
    sy_v = [oy + (max_v - v) * escala for v in vs]

    im = Image.new("L", (tamanho, tamanho), 0)
    draw, n_pts = ImageDraw.Draw(im), len(pos)
    for a, b, c in tris:
        if 0 <= a < n_pts and 0 <= b < n_pts and 0 <= c < n_pts:
            draw.polygon([(sx_v[a], sy_v[a]), (sx_v[b], sy_v[b]), (sx_v[c], sy_v[c])], fill=255)
    return [px > 0 for px in list(im.getdata())]


def avaliar_buracos_silhueta_glb(
    pos: Sequence[tuple[float, float, float]],
    tris: Sequence[tuple[int, int, int]],
    item: dict,
    *,
    tamanho: int = 96,
) -> dict[str, Any]:
    """Rasteriza 5 vistas ortograficas e reprova perfuracoes internas nao autorizadas."""
    item_d = item if isinstance(item, dict) else {}
    tags = {str(t).strip().lower() for t in (item_d.get("tags") or [])}
    rota = str(item_d.get("rota") or "").strip()
    isento = (
        not pos
        or not tris
        or len(tris) <= 48
        or bool(item_d.get("permitir_vazado"))
        or bool(tags & _TAGS_ISENTAS_VAZADO)
        or bool(item_d.get("alpha_cards"))
        or bool(item_d.get("extrudir_2d"))
        or rota == "extrude_2d"
        or str(item_d.get("tipo") or "").strip() in ("textura", "mapa_setor")
        or (rota == "blocky" and len(tris) <= 128)
    )
    if isento:
        return {
            "aplicavel": False,
            "aprovado": True,
            "motivos": [],
            "max_interior_hole_area_ratio": 0.0,
            "max_interior_hole_count": 0,
            "buracos_por_vista": {},
        }

    tam = max(24, int(tamanho))
    vistas_proj: dict[str, tuple[tuple[int, float], tuple[int, float]]] = {
        "front": ((0, 1.0), (1, 1.0)),
        "back": ((0, -1.0), (1, 1.0)),
        "left": ((2, 1.0), (1, 1.0)),
        "right": ((2, -1.0), (1, 1.0)),
        "top": ((0, 1.0), (2, 1.0)),
    }
    buracos_por_vista: dict[str, dict[str, Any]] = {}
    max_ratio = 0.0
    max_count = 0
    for nome_v, eixos_v in vistas_proj.items():
        mask_v = _rasterizar_vista_2d(pos, tris, eixos_v, tam)
        res_v = detectar_buracos_silhueta_2d(mask_v, tam, tam, min_area_px=3)
        buracos_por_vista[nome_v] = res_v
        max_ratio = max(max_ratio, float(res_v["interior_hole_area_ratio"]))
        max_count = max(max_count, int(res_v["interior_hole_count"]))

    motivos: list[str] = []
    if max_ratio > MAX_INTERIOR_HOLE_RATIO or max_count > MAX_INTERIOR_HOLE_COUNT:
        motivos.append("silhueta_buracos_internos")
    return {
        "aplicavel": True,
        "aprovado": len(motivos) == 0,
        "motivos": motivos,
        "max_interior_hole_area_ratio": round(max_ratio, 6),
        "max_interior_hole_count": max_count,
        "buracos_por_vista": buracos_por_vista,
    }


def avaliar_volumetria_glb(
    gltf: dict,
    binario: bytes,
    item: dict,
    info: dict,
    *,
    concept_back: Path | None = None,
    tamanho: int = 64,
    permitir_pares_smartfit: bool = True,
) -> dict[str, Any]:
    """Avalia volumetria 3D e cobertura frontal/traseira do GLB (G15b)."""
    pos, tris = malha(gltf, binario) if gltf.get("meshes") else ([], [])
    item_d = item if isinstance(item, dict) else {}
    if _deve_pular(gltf, pos, tris, item_d):
        return _nao_aplicavel()

    dx = max(p[0] for p in pos) - min(p[0] for p in pos)
    dy = max(p[1] for p in pos) - min(p[1] for p in pos)
    dz = max(p[2] for p in pos) - min(p[2] for p in pos)
    raw_anexo = item_d.get("anexo")
    parte = str(item_d.get("parte") or (raw_anexo.get("parte") if isinstance(raw_anexo, dict) else "") or "").strip().lower()
    dx_eff, par_espalhado = dx, False
    if permitir_pares_smartfit and parte in _PARTES_PARES_G15B:
        xs = [p[0] for p in pos]
        mx = 0.5 * (min(xs) + max(xs))
        xl, xr = [x for x in xs if x < mx], [x for x in xs if x >= mx]
        if xl and xr and (min(xr) - max(xl)) > 0.15 * dx:
            dx_eff = max(max(xl) - min(xl), max(xr) - min(xr), 1e-6)
            par_espalhado = True
    depth_ratio_z = dz / max(dx_eff, dy, 1e-6)

    g1_med = info.get("g1_medido") if isinstance(info, dict) else None
    g1_dict = g1_med if isinstance(g1_med, dict) else {}
    topo = {} if ("aabb_fill" in g1_dict and "nao_manifold" in g1_dict) else topologia(pos, tris)
    aabb_fill = float(g1_dict["aabb_fill"] if "aabb_fill" in g1_dict else topo["aabb_fill"])
    nao_manifold = int(g1_dict["nao_manifold"] if "nao_manifold" in g1_dict else topo["nao_manifold"])

    front_cov, back_cov, thin_slice_frac, z_fill_ratio, sil_bbox_frac = _rasterizar_volumetria_frontal(
        pos, tris, dz, max(16, int(tamanho))
    )
    back_iou = _calcular_back_iou(pos, tris, concept_back, max(16, int(tamanho)))
    shell_solidity = aabb_fill / max(sil_bbox_frac * z_fill_ratio, 1e-6)
    bur_res = avaliar_buracos_silhueta_glb(pos, tris, item_d, tamanho=max(96, int(tamanho)))

    eh_casca_armadura = (
        parte in _PARTES_CASCA_G15B
        and bool(item_d.get("permitir_vazado"))
        and depth_ratio_z >= 0.25
        and z_fill_ratio >= 0.35
        and front_cov >= 0.90
        and back_cov >= 0.90
        and thin_slice_frac <= 0.25
        and aabb_fill >= 0.025
    )

    eh_casca_par_smartfit = (
        par_espalhado
        and bool(item_d.get("permitir_vazado"))
        and depth_ratio_z >= 0.25
        and z_fill_ratio >= 0.22
        and front_cov >= 0.90
        and back_cov >= 0.90
        and thin_slice_frac <= 0.20
        and shell_solidity >= 0.055
    )

    motivos: list[str] = []
    if depth_ratio_z < MIN_DEPTH_RATIO_G15B or (
        depth_ratio_z < MIN_DEPTH_RATIO_SOFT_G15B and (aabb_fill < 0.15 or z_fill_ratio < 0.35)
    ):
        motivos.append("colapso_profundidade_z")
    if nao_manifold == 0 and aabb_fill < MIN_AABB_FILL_G15B and shell_solidity < MIN_SHELL_SOLIDITY_G15B and not eh_casca_armadura and not eh_casca_par_smartfit:
        motivos.append("volume_baixo_aabb")
    if front_cov < MIN_FRONT_BACK_COVERAGE_G15B:
        motivos.append("buraco_cobertura_frontal")
    if back_cov < MIN_FRONT_BACK_COVERAGE_G15B:
        motivos.append("cavidade_ou_cobertura_traseira")
    if thin_slice_frac > MAX_THIN_SLICE_FRAC_G15B:
        motivos.append("casca_fina_colapsada")
    eh_alado_solido = shell_solidity >= 0.50 and front_cov >= 0.90 and back_cov >= 0.90
    if z_fill_ratio < MIN_Z_FILL_G15B and aabb_fill < 0.14 and not eh_alado_solido:
        motivos.append("cavidade_profunda_z")
    if back_iou is not None and back_iou < MIN_BACK_IOU_G15B:
        motivos.append("baixa_fidelidade_traseira")
    if bur_res["aplicavel"] and not bur_res["aprovado"]:
        for motivo_b in bur_res["motivos"]:
            if motivo_b not in motivos:
                motivos.append(motivo_b)

    return {
        "aplicavel": True,
        "aprovado": len(motivos) == 0,
        "motivos": motivos,
        "depth_ratio_z": round(depth_ratio_z, 4),
        "aabb_fill": round(aabb_fill, 4),
        "shell_solidity": round(shell_solidity, 4),
        "front_cov": round(front_cov, 4),
        "back_cov": round(back_cov, 4),
        "thin_slice_frac": round(thin_slice_frac, 4),
        "z_fill_ratio": round(z_fill_ratio, 4),
        "back_iou": None if back_iou is None else round(back_iou, 4),
        "interior_hole_area_ratio": bur_res["max_interior_hole_area_ratio"],
        "interior_hole_count": bur_res["max_interior_hole_count"],
        "buracos_por_vista": bur_res["buracos_por_vista"],
    }
