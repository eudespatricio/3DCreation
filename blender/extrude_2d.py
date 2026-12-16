"""Extrusao 2D limpa de silhuetas PNG (armas e capas) em ``bpy``/``bmesh`` puro.

Roda dentro do Python embutido do Blender 5.2+ usando apenas ``bpy``, ``bmesh``, ``mathutils``
e a biblioteca padrao (sem Pillow nem numpy, invariante I9).
"""

from __future__ import annotations

import math
import os
from array import array

import bpy



if __package__:
    from .extrude_mascara import (  # noqa: F401
        _MOORE_DIRS,
        _prox_pot,
        _amostrar_mascara,
        _maior_componente_8,
        _filtrar_buracos_pequenos,
        _expandir_2x2,
        _tracar_moore,
    )
    from .extrude_solido import (  # noqa: F401
        _UV_FRONT,
        _UV_RIM,
        _UV_BACK,
        _dist_borda,
        _ciclos_borda_bmesh,
        _area_assinada_xz,
        _corrigir_tris_colineares_2d,
        _construir_malha_solida,
    )
    from .extrude_contorno import (  # noqa: F401
        _dist_ponto_segmento,
        _rdp_aberto,
        _rdp_fechado,
        _seg_cruzam,
        _tem_auto_intersecao,
        _area_assinada,
        _limpar_colineares_e_duplicados,
        _garantir_min_pontos,
        _poligono_caixa_fallback,
        _simplificar_e_escalar,
        _largura_na_altura,
        _normalizar_poly_3d,
        _simplificar_buracos,
        _transformar_lista_com_ref,
        _orientar_arma_para_empunhadura,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from extrude_mascara import (  # noqa: F401
        _MOORE_DIRS,
        _prox_pot,
        _amostrar_mascara,
        _maior_componente_8,
        _filtrar_buracos_pequenos,
        _expandir_2x2,
        _tracar_moore,
    )
    from extrude_solido import (  # noqa: F401
        _UV_FRONT,
        _UV_RIM,
        _UV_BACK,
        _dist_borda,
        _ciclos_borda_bmesh,
        _area_assinada_xz,
        _corrigir_tris_colineares_2d,
        _construir_malha_solida,
    )
    from extrude_contorno import (  # noqa: F401
        _dist_ponto_segmento,
        _rdp_aberto,
        _rdp_fechado,
        _seg_cruzam,
        _tem_auto_intersecao,
        _area_assinada,
        _limpar_colineares_e_duplicados,
        _garantir_min_pontos,
        _poligono_caixa_fallback,
        _simplificar_e_escalar,
        _largura_na_altura,
        _normalizar_poly_3d,
        _simplificar_buracos,
        _transformar_lista_com_ref,
        _orientar_arma_para_empunhadura,
    )

def _preparar_textura(img_orig, nome: str, usa_alfa: bool):
    """Prepara imagem POT RGB limpa (sangria de borda transparente removida) e empacota."""
    w, h = int(img_orig.size[0]), int(img_orig.size[1])
    pot_w = _prox_pot(w)
    pot_h = _prox_pot(h)
    if pot_w != w or pot_h != h:
        img_orig.scale(pot_w, pot_h)
        w, h = pot_w, pot_h

    total = w * h * 4
    buf = array("f", [0.0]) * total
    img_orig.pixels.foreach_get(buf)

    if usa_alfa:
        # Preenche pixels transparentes com a media opaca e dilata 3px para eliminar halo escuro
        sr = sg = sb = 0.0
        n_op = 0
        for i in range(0, total, 4):
            if buf[i + 3] >= 0.45:
                sr += buf[i]
                sg += buf[i + 1]
                sb += buf[i + 2]
                n_op += 1
        media = (sr / n_op, sg / n_op, sb / n_op) if n_op > 0 else (0.5, 0.5, 0.5)

        ativo = [buf[i + 3] >= 0.45 for i in range(0, total, 4)]
        # Coleta fronteira inicial (pixels transparentes com vizinho opaco)
        fronteira: set[int] = set()
        for p, ok in enumerate(ativo):
            if not ok:
                continue
            x = p % w
            y = p // w
            if x > 0 and not ativo[p - 1]:
                fronteira.add(p - 1)
            if x + 1 < w and not ativo[p + 1]:
                fronteira.add(p + 1)
            if y > 0 and not ativo[p - w]:
                fronteira.add(p - w)
            if y + 1 < h and not ativo[p + w]:
                fronteira.add(p + w)

        for _ in range(3):
            if not fronteira:
                break
            preenchidos: list[tuple[int, float, float, float]] = []
            prox_fronteira: set[int] = set()
            for p in fronteira:
                if ativo[p]:
                    continue
                x = p % w
                y = p // w
                acc_r = acc_g = acc_b = 0.0
                cnt = 0
                vizinhos = []
                if x > 0:
                    vizinhos.append(p - 1)
                if x + 1 < w:
                    vizinhos.append(p + 1)
                if y > 0:
                    vizinhos.append(p - w)
                if y + 1 < h:
                    vizinhos.append(p + w)
                for np in vizinhos:
                    if ativo[np]:
                        ni = np * 4
                        acc_r += buf[ni]
                        acc_g += buf[ni + 1]
                        acc_b += buf[ni + 2]
                        cnt += 1
                    else:
                        prox_fronteira.add(np)
                if cnt > 0:
                    inv_c = 1.0 / cnt
                    preenchidos.append((p, acc_r * inv_c, acc_g * inv_c, acc_b * inv_c))
            for p, cr, cg, cb in preenchidos:
                pi = p * 4
                buf[pi] = cr
                buf[pi + 1] = cg
                buf[pi + 2] = cb
                ativo[p] = True
            fronteira = prox_fronteira

        for p, ok in enumerate(ativo):
            pi = p * 4
            if not ok:
                buf[pi] = media[0]
                buf[pi + 1] = media[1]
                buf[pi + 2] = media[2]
            buf[pi + 3] = 1.0
    else:
        orig_ativo = [True] * (w * h)
        sr = sg = sb = 0.0
        for i in range(0, total, 4):
            sr += buf[i]
            sg += buf[i + 1]
            sb += buf[i + 2]
            buf[i + 3] = 1.0
        inv_tot = 1.0 / float(max(1, w * h))
        media = (sr * inv_tot, sg * inv_tot, sb * inv_tot)

    # Cor media por linha para a faixa da borda lateral (_UV_RIM)
    if usa_alfa:
        # Considera opacos originais/dilatados antes do preenchimento uniforme de fundo?
        # Como `ativo` ja inclui dilatacao de 3px das bordas opacas, usamos pixels onde `ativo` eh True
        # e, se vazio na linha, caímos para `media`.
        orig_ativo = ativo

    row_colors: list[tuple[float, float, float]] = []
    for y in range(h):
        rr = rg = rb = 0.0
        cnt_r = 0
        row_base = y * w
        for x in range(w):
            p = row_base + x
            if orig_ativo[p]:
                pi = p * 4
                rr += buf[pi]
                rg += buf[pi + 1]
                rb += buf[pi + 2]
                cnt_r += 1
        if cnt_r > 0:
            inv_r = 1.0 / float(cnt_r)
            row_colors.append((rr * inv_r, rg * inv_r, rb * inv_r))
        else:
            row_colors.append(media)

    atlas_w = min(1024, max(128, w * 2))
    atlas_h = h
    atlas_buf = array("f", [0.0]) * (atlas_w * atlas_h * 4)

    fu0, fu1, fv0, fv1 = _UV_FRONT
    bu0, bu1, bv0, bv1 = _UV_BACK
    f_span_u = fu1 - fu0
    b_span_u = bu1 - bu0
    v_span = fv1 - fv0

    col_map: list[tuple[int, int, int, float, float]] = []
    for ax in range(atlas_w):
        u_atlas = (ax + 0.5) / float(atlas_w)
        if u_atlas <= 0.4675:
            u_src = max(0.0, min(1.0, (u_atlas - fu0) / f_span_u))
            fx = max(0.0, min(float(w - 1), u_src * float(w) - 0.5))
            x0 = int(math.floor(fx))
            x1 = min(w - 1, x0 + 1)
            tx = fx - x0
            col_map.append((1, x0, x1, tx, 1.0 - tx))
        elif u_atlas >= 0.5325:
            u_src = max(0.0, min(1.0, (u_atlas - bu0) / b_span_u))
            fx = max(0.0, min(float(w - 1), u_src * float(w) - 0.5))
            x0 = int(math.floor(fx))
            x1 = min(w - 1, x0 + 1)
            tx = fx - x0
            col_map.append((1, x0, x1, tx, 1.0 - tx))
        else:
            col_map.append((0, 0, 0, 0.0, 0.0))

    for ay in range(atlas_h):
        v_atlas = (ay + 0.5) / float(atlas_h)
        v_src = max(0.0, min(1.0, (v_atlas - fv0) / v_span))
        fy = max(0.0, min(float(h - 1), v_src * float(h) - 0.5))
        y0 = int(math.floor(fy))
        y1 = min(h - 1, y0 + 1)
        ty = fy - y0
        inv_ty = 1.0 - ty
        row0_off = y0 * w
        row1_off = y1 * w
        sy = max(0, min(h - 1, int(round(v_src * float(h - 1)))))
        rim_r, rim_g, rim_b = row_colors[sy]
        dst_row_off = ay * atlas_w
        for ax, (regiao, x0, x1, tx, inv_tx) in enumerate(col_map):
            di = (dst_row_off + ax) * 4
            if regiao == 0:
                atlas_buf[di] = rim_r
                atlas_buf[di + 1] = rim_g
                atlas_buf[di + 2] = rim_b
                atlas_buf[di + 3] = 1.0
            else:
                w00 = inv_tx * inv_ty
                w10 = tx * inv_ty
                w01 = inv_tx * ty
                w11 = tx * ty
                i00 = (row0_off + x0) * 4
                i10 = (row0_off + x1) * 4
                i01 = (row1_off + x0) * 4
                i11 = (row1_off + x1) * 4
                atlas_buf[di] = buf[i00] * w00 + buf[i10] * w10 + buf[i01] * w01 + buf[i11] * w11
                atlas_buf[di + 1] = (
                    buf[i00 + 1] * w00
                    + buf[i10 + 1] * w10
                    + buf[i01 + 1] * w01
                    + buf[i11 + 1] * w11
                )
                atlas_buf[di + 2] = (
                    buf[i00 + 2] * w00
                    + buf[i10 + 2] * w10
                    + buf[i01 + 2] * w01
                    + buf[i11 + 2] * w11
                )
                atlas_buf[di + 3] = 1.0

    img_out = bpy.data.images.new(f"{nome}_tex", width=atlas_w, height=atlas_h, alpha=False)
    img_out.colorspace_settings.name = "sRGB"
    img_out.pixels.foreach_set(atlas_buf)
    img_out.pack()
    if img_orig.users == 0:
        bpy.data.images.remove(img_orig)
    return img_out


def construir_malha_2d(
    imagem_png: str,
    modo: str = "arma",
    nome: str = "extrude_2d",
    saida_dir: str | None = None,
    pivot: str = "empunhadura",
) -> "bpy.types.Object":
    """Extrude uma silhueta 2D PNG para malha 3D estanque com UV frontal/traseira e material PBR."""
    img_orig = bpy.data.images.load(imagem_png, check_existing=False)
    w, h = int(img_orig.size[0]), int(img_orig.size[1])
    if w <= 0 or h <= 0:
        bpy.data.images.remove(img_orig)
        raise RuntimeError(f"imagem invalida para extrude_2d: {imagem_png}")

    buf = array("f", [0.0]) * (w * h * 4)
    img_orig.pixels.foreach_get(buf)

    mask, gw, gh, usa_alfa = _amostrar_mascara(buf, w, h, max_dim=128)
    comp = _maior_componente_8(mask, gw, gh)

    holes_poly: list[list[tuple[float, float]]] = []
    if len(comp) < 4:
        poly = _poligono_caixa_fallback()
        uv_bbox = (0.0, 1.0, 0.0, 1.0)
    else:
        pad = 2
        pw, ph = gw + 2 * pad, gh + 2 * pad
        grade = [[False] * pw for _ in range(ph)]
        for gx, gy in comp:
            grade[gy + pad][gx + pad] = True
        buracos_raw = _filtrar_buracos_pequenos(grade, pw, ph)
        exp = _expandir_2x2(grade, pw, ph)
        contorno = _tracar_moore(exp, pw + 1, ph + 1)
        poly, uv_bbox = _simplificar_e_escalar(contorno, gw, gh, pad=pad)
        holes_poly = _simplificar_buracos(buracos_raw, contorno)

    modo_lower = str(modo).lower()
    if modo_lower == "capa":
        modo_norm = "capa"
    elif modo_lower == "escudo":
        modo_norm = "escudo"
    else:
        modo_norm = "arma"

    poly, rotacao_graus, holes_poly = _orientar_arma_para_empunhadura(
        poly, modo_norm, str(pivot or "empunhadura"), holes=holes_poly
    )
    malha = _construir_malha_solida(
        poly, modo_norm, uv_bbox, nome, rotacao_graus=rotacao_graus, holes=holes_poly
    )
    obj = bpy.data.objects.new(nome, malha)
    bpy.context.collection.objects.link(obj)

    img_tex = _preparar_textura(img_orig, nome, usa_alfa)
    if saida_dir:
        os.makedirs(saida_dir, exist_ok=True)
        out_png = os.path.join(saida_dir, f"{nome}_baseColor.png")
        img_tex.filepath_raw = out_png
        img_tex.file_format = "PNG"
        img_tex.save()
        img_tex.pack()
    mat = bpy.data.materials.new(f"{nome}_mat")
    mat.use_nodes = True
    mat.use_backface_culling = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img_tex
    tex.extension = "EXTEND"
    tex.location = (-360, 260)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = (
            0.80 if modo_norm == "capa" else (0.35 if modo_norm == "escudo" else 0.45)
        )
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = 0.25 if modo_norm == "escudo" else 0.0
    obj.data.materials.append(mat)

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return obj
