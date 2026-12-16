"""Acabamento adaptativo de mãos livres por dominância e cor de pele."""

import importlib
import bake_pbr_config as cfg
import bake_pbr_maps as mapas
import bake_pbr_bleed_pele as pele_linear
import bake_pbr_rosto_proj as rosto
from bake_pbr_semantico import _img_para_np, _redim_2d


def localizar(obj, mn, mx, pos, nrm, valid, masks, graft):
    np = importlib.import_module("numpy")
    z = pos[:, :, 2]
    x = np.abs((pos[:, :, 0] - 0.5) * (mx[0] - mn[0]) / (mx[2] - mn[2]))
    neck = valid & (masks["w_head"] > 0.12) & (z > 0.862) & (z < 0.875) & (x < 0.021) & (pos[:, :, 1] > 0.535)
    graft["neck"] = np.where(neck)
    graft["fade"] = (
        np.clip((0.021 - x[neck]) / 0.011, 0.0, 1.0) * np.clip((0.0064 - np.abs(z[neck] - 0.8686)) / 0.003, 0.0, 1.0)
    )[:, None]
    patch = (
        (masks["w_head"] > 0.7)
        & (z > 0.886)
        & (z < 0.955)
        & (x < 0.038)
        & (nrm[:, :, 1] > 0.45)
        & (pos[:, :, 1] > 0.60)
        & valid
    )
    graft["face"] = np.where(patch)
    graft["rim"] = (
        np.clip((0.038 - x[patch]) / 0.009, 0.0, 1.0) * np.clip((0.0345 - np.abs(z[patch] - 0.9205)) / 0.007, 0.0, 1.0)
    )[:, None]
    usar = masks["w_hands"] > 0.48
    co = pos[usar, :3] * (mx - mn) + mn
    nor = nrm[usar, :3]
    pp = np.array([obj.matrix_world @ v.co for v in obj.data.vertices])
    pts = pp
    # Unidade da largura da unha em função da altura.
    mm = 1 / (mx[2] - mn[2])
    tom = np.zeros(len(co), np.float32)
    unha = tom.copy()
    for lado, direcao in [("L", -1), ("R", 1)]:
        for dedo in ("Thumb", "Index", "Middle", "Ring", "Little"):
            for z in ("1", "3"):
                nome = dedo + z + "." + lado
                ns = [i for i, pesos in graft["rows"].items() if pesos[0][0] == nome]
                if len(ns) < 3:
                    continue
                if max(ns) >= len(pts):
                    continue
                nuvem = pts[ns]
                centro = nuvem.mean(axis=0)
                d = (co - centro) * mm
                tom = np.maximum(tom, np.exp(-np.sum(d * d, axis=1) / (0.0082 if z == "1" else 0.007) ** 2))
                if dedo == "Thumb" or z == "1":
                    continue
                eixo = np.linalg.svd(nuvem - centro, full_matrices=False)[2][0]
                if eixo[2] > 0:
                    eixo = -eixo
                fora = np.array([direcao, 0, 0])
                trans = np.cross(eixo, fora)
                if np.linalg.norm(trans) < 0.4:
                    continue
                trans /= np.linalg.norm(trans)
                topo = np.cross(trans, eixo)
                eixo_mm = (nuvem - centro) @ eixo * mm
                h = 0.003 if dedo == "Little" else 0.0033
                dz = (d @ eixo - eixo_mm.max() + h + 0.001) / h
                dist = dz**2 + (d @ trans / (h * 0.70)) ** 2
                zona = (
                    np.clip(1.9 - 1.65 * dist, 0.0, 1.0)
                    * np.clip((nor @ topo - 0.18) * 2.7, 0.0, 1.0)
                    * (d @ topo > 0.0012)
                )
                unha = np.maximum(unha, zona)
    graft["tom"] = tom[:, None]
    graft["unha"] = unha[:, None]


def pintar(cena, bc, bc_path, nm, nm_path, info, masks, graft):
    np = importlib.import_module("numpy")
    estado = cfg._capturar_estado_cena(cena)
    try:
        cfg._configurar_render_png_linear(cena)
        h = masks["w_hands"]
        t = np.clip((h - 0.48) / 0.45, 0.0, 1.0)
        t = t * t * (3.0 - 2.0 * t)
        rgb = _img_para_np(bc)
        lin = pele_linear._imagem_bc_pixels_lineares(bc)
        p = rgb[(masks["w_head"] > 0.75) & masks["valid"].astype(bool), :3]
        if lin:
            p = pele_linear._linear_para_srgb_np(p)
        r, g, b = p.T
        pele = p[(r > 0.60) & (r < 0.99) & (r > g + 0.05) & (g > b + 0.015) & (r - b < 0.36)]
        if len(pele) < 100:
            info["pele_template"] = {"motivo": "amostra de pele insuficiente"}
            return bc, nm
        cor = np.median(pele, axis=0)
        info["pele_template"] = dict(srgb=cor.tolist(), n=int(len(pele)), texels=int((t > 0.5).sum()))
        # Pigmento só na faixa ocluída do queixo. A gola fica abaixo da máscara.
        cord = cor * np.array([0.644, 0.548, 0.51], np.float32)
        if lin:
            cord = rosto._srgb_to_lin(cord)
        neck = graft["neck"]
        rgb[neck[0], neck[1], :3] += (cord - rgb[neck[0], neck[1], :3]) * (0.86 * graft["fade"])
        # Contraste local dentro da superfície, sem ler o fundo dos recortes.
        i, j = graft["face"]
        centro = rgb[i, j, :3]
        baixa = np.zeros_like(centro)
        valido = masks["valid"].astype(bool)
        for a, b in ((0, 1), (0, -1), (1, 0), (-1, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):
            y = (i + a).clip(0, valido.shape[0] - 1)
            x = (j + b).clip(0, valido.shape[1] - 1)
            baixa += np.where(valido[y, x, None], rgb[y, x, :3], centro)
        delta = np.clip(0.58 * (centro - baixa * 0.125), -0.052, 0.052)
        rgb[i, j, :3] = np.clip(centro + graft["rim"] * delta, 0.0, 1.0)
        info["pele_template"].update(pescoco=len(neck[0]), face=len(i))
        del baixa, centro, valido
        cor = (
            cor
            + np.array([0.038, 0.018, 0.019], dtype=np.float32)
            + graft["tom"] * np.array([0.034, -0.017, -0.012], dtype=np.float32)
        )
        cor += graft["unha"] * np.array([0.085, 0.077, 0.10], dtype=np.float32)
        cor = np.clip(cor, 0, 1)
        info["pele_template"]["unha_texels"] = int((graft["unha"] > 0.5).sum())
        if lin:
            cor = rosto._srgb_to_lin(cor)
        mask = t > 0
        mix = t[mask, None]
        rgb[mask, :3] += mix * (cor - rgb[mask, :3] + 0.055 * np.clip(rgb[mask, :3] - cor, -0.2, 0.2))
        bc.pixels.foreach_set(rgb.ravel())
        del rgb
        bc = mapas._salvar_e_recarregar_png(bc, bc_path, "sRGB", cena)
        nm_arr = _img_para_np(nm)
        t[neck] = 0.80 * graft["fade"][:, 0]
        wsm = _redim_2d(t, *nm_arr.shape[:2])
        nm_arr[:, :, :3] += wsm[:, :, None] * (np.array([0.5, 0.5, 1.0], np.float32) - nm_arr[:, :, :3])
        nm.pixels.foreach_set(nm_arr.ravel())
        del nm_arr
        nm = mapas._salvar_e_recarregar_png(nm, nm_path, "Non-Color", cena)
        return bc, nm
    finally:
        cfg._restaurar_estado_cena(cena, estado)
