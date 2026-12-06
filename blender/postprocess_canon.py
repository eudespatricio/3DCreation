"""Camada L1 de postprocess: canonicalizacao de orientacao e alinhamento de frente."""

from __future__ import annotations

import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

if __package__:
    from .postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        TIPOS_ORGANICOS,
        _aplicar_transformes,
        bbox_local,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import (
        LIMIAR_SCORE_FRENTE,
        TIPOS_ORGANICOS,
        _aplicar_transformes,
        bbox_local,
    )


def _extensao_faixa(obj, z0: float, z1: float) -> float:
    """Area da faixa horizontal [z0,z1] no plano XY: cabeca fina vs base larga."""
    xs: list[float] = []
    ys: list[float] = []
    for v in obj.data.vertices:
        co = obj.matrix_world @ v.co
        if z0 <= co.z <= z1:
            xs.append(co.x)
            ys.append(co.y)
    if not xs:
        return 0.0
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def _recentrar_na_origem(obj) -> None:
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    if not xs:
        return
    desloc = Vector((-(min(xs) + max(xs)) / 2.0, -(min(ys) + max(ys)) / 2.0, -min(zs)))
    obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
    _aplicar_transformes(obj)


def _alinhar_yaw_prop_por_silhueta(obj, concept_path: str, tamanho: int = 64, margem: int = 4) -> dict:
    """Desambigua giro de 180 graus em Z para prop_equipavel comparando silhueta frontal contra o concept."""
    if not concept_path or not os.path.isfile(concept_path) or not getattr(obj, "data", None) or not obj.data.vertices:
        return {}
    img = bpy.data.images.load(concept_path, check_existing=False)
    try:
        w, h = int(img.size[0]), int(img.size[1])
        if w <= 0 or h <= 0:
            return {}
        px, passo = list(img.pixels[:]), max(1, max(w, h) // 256)
        usar_alpha = any(a < 0.99 for a in px[3::4][:: max(1, (len(px) // 4) // 256)])
        r0, g0, b0 = px[0], px[1], px[2]
        fg_pts = [
            (x, y)
            for y in range(0, h, passo)
            for x in range(0, w, passo)
            if (lambda i: (px[i + 3] > 0.5) if usar_alpha else (abs(px[i] - r0) + abs(px[i + 1] - g0) + abs(px[i + 2] - b0) > 0.20))(y * w * 4 + x * 4)
        ]
        if len(fg_pts) < 8:
            return {}
        x0, x1 = min(p[0] for p in fg_pts), max(p[0] for p in fg_pts)
        y0, y1 = min(p[1] for p in fg_pts), max(p[1] for p in fg_pts)
        cw, ch, inner = max(x1 - x0 + passo, 1), max(y1 - y0 + passo, 1), max(1, tamanho - 2 * margem)
        sc_c = inner / float(max(cw, ch))
        ox_c, oy_c = 0.5 * (tamanho - cw * sc_c), 0.5 * (tamanho - ch * sc_c)
        mc = {(max(0, min(tamanho - 1, int(ox_c + (px_x - x0) * sc_c))), max(0, min(tamanho - 1, int(oy_c + (px_y - y0) * sc_c)))) for px_x, px_y in fg_pts}
        xs = [float(v.co.x) for v in obj.data.vertices]
        zs = [float(v.co.z) for v in obj.data.vertices]
        min_x, max_x, min_z, max_z = min(xs), max(xs), min(zs), max(zs)
        bw, bh = max(max_x - min_x, 1e-6), max(max_z - min_z, 1e-6)
        sc_m = inner / float(max(bw, bh))
        ox_m, oy_m = 0.5 * (tamanho - bw * sc_m), 0.5 * (tamanho - bh * sc_m)

        def _grid(inv_x: bool) -> set[tuple[int, int]]:
            u0 = min_x if inv_x else -max_x
            grade: set[tuple[int, int]] = set()
            for poly in obj.data.polygons:
                if len(poly.vertices) < 3:
                    continue
                gxs = [max(0, min(tamanho - 1, int(ox_m + ((xs[vi] if inv_x else -xs[vi]) - u0) * sc_m))) for vi in poly.vertices]
                gzs = [max(0, min(tamanho - 1, int(oy_m + (zs[vi] - min_z) * sc_m))) for vi in poly.vertices]
                for ix in range(min(gxs), max(gxs) + 1):
                    for iz in range(min(gzs), max(gzs) + 1):
                        grade.add((ix, iz))
            return grade

        m0, m180 = _grid(False), _grid(True)
        iou_0 = len(mc & m0) / float(len(mc | m0) or 1)
        iou_180 = len(mc & m180) / float(len(mc | m180) or 1)
        if iou_180 > iou_0 + 0.04:
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            return {"girado_silhueta_180": True, "iou_0": round(iou_0, 4), "iou_180": round(iou_180, 4)}
        return {"girado_silhueta_180": False, "iou_0": round(iou_0, 4), "iou_180": round(iou_180, 4)}
    finally:
        if img.name in bpy.data.images and img.users == 0:
            bpy.data.images.remove(img)


def canonicalizar(
    obj,
    tipo: str | None = None,
    frente_origem: str | None = None,
    concept_path: str | None = None,
) -> dict:
    """Altura em Z, largura em X, profundidade em Y, base em Z=0 (tools/normalize_mesh.py)."""
    minimo, maximo = bbox_local()
    extensao = maximo - minimo
    frente_norm = str(frente_origem or "").strip().upper()
    ordem = sorted(range(3), key=lambda i: extensao[i])
    profundidade = ordem[0]
    quadrupede = frente_norm != "-Y" and (
        tipo in ("criatura", "criatura_quadrupede", "montaria")
        and extensao[2] >= 0.30 * max(extensao)
        and max(extensao[0], extensao[1]) > 1.15 * extensao[2]
    )
    criatura_alada = (
        tipo == "criatura_alada"
        and extensao[2] >= 0.30 * max(extensao)
    )
    if frente_norm == "-Y" or tipo in ("prop_estatico", "modulo_cenario"):
        largura, profundidade, altura = 0, 1, 2
    elif quadrupede:
        altura = 2
        profundidade = max((0, 1), key=lambda i: extensao[i])
        largura = 1 - profundidade
    elif criatura_alada:
        altura = 2
        largura, profundidade = 0, 1
    elif (
        tipo in TIPOS_ORGANICOS
        and profundidade == 1
        and extensao[2] >= 0.55 * extensao[0]
    ):
        altura, largura = 2, 0
    else:
        largura, altura = ordem[1], ordem[2]
    destinos = (largura, profundidade, altura)
    linhas = []
    for origem in destinos:
        linha = [0.0, 0.0, 0.0]
        linha[origem] = 1.0
        linhas.append(linha)
    det_neg = Matrix(linhas).determinant() < 0
    if det_neg:
        # permutacao impar espelharia a malha (logo/texto invertido)
        linhas[1] = [-v for v in linhas[1]]
    rot = Matrix(linhas).to_4x4()
    obj.matrix_world = rot @ obj.matrix_world
    _aplicar_transformes(obj)
    minimo, maximo = bbox_local()
    desloc = Vector(
        (-(minimo.x + maximo.x) / 2.0, -(minimo.y + maximo.y) / 2.0, -minimo.z)
    )
    obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
    _aplicar_transformes(obj)

    info: dict = {
        "altura_eixo": "XYZ"[altura],
        "largura_eixo": "XYZ"[largura],
        "profundidade_eixo": "XYZ"[profundidade],
    }
    frente_norm = str(frente_origem or "").strip().upper()
    if quadrupede:
        info["invertido"] = False
        if frente_norm == "-Y" and not det_neg:
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["girado_frente"] = True
        else:
            info["girado_frente"] = False
        if frente_norm == "-Y":
            info["frente_origem"] = "-Y"
        info["quadrupede"] = True
        return info

    if tipo in ("personagem_humanoide", "criatura") and frente_norm != "-Y":
        minimo, maximo = bbox_local()
        altura_z = maximo.z - minimo.z
        n = 12
        areas = []
        for i in range(n):
            z0 = minimo.z + altura_z * i / n
            z1 = minimo.z + altura_z * (i + 1) / n
            areas.append(_extensao_faixa(obj, z0, z1))
        total = sum(areas)
        centro = (
            sum(a * (i + 0.5) for i, a in enumerate(areas)) / total if total else 0.0
        )
        info["centro_area"] = round(centro, 3)
        info["areas"] = [round(a, 6) for a in areas]
        razao_ends = (areas[-1] / areas[0]) if areas and areas[0] > 0 else 0.0
        info["razao_topo_base"] = round(razao_ends, 3)
        fatia = max(altura_z * 0.02, 1e-6)
        area_base_fina = _extensao_faixa(obj, minimo.z, minimo.z + fatia)
        area_topo_fina = _extensao_faixa(obj, maximo.z - fatia, maximo.z)
        invertido_contato = area_base_fina > 0 and area_topo_fina > 3.0 * area_base_fina
        upright_contato = area_topo_fina > 0 and area_base_fina > 3.0 * area_topo_fina
        info["contato_base"] = round(area_base_fina, 6)
        info["contato_topo"] = round(area_topo_fina, 6)
        info["invertido_contato"] = invertido_contato
        deve_inverter = invertido_contato or (
            not upright_contato
            and (razao_ends > 1.5 or (centro < n * 0.48 and razao_ends >= 0.5))
        )
        if total > 0 and deve_inverter:
            # rotacao pura 180 deg em X (det=+1): preserva lateralidade e winding sem espelhar
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "X") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["invertido"] = True
        else:
            info["invertido"] = False
    elif frente_norm == "-Y":
        info["invertido"] = False

    if frente_norm == "-Y":
        y_invertido = bool(det_neg) ^ bool(info.get("invertido"))
        if not y_invertido:
            obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
            _aplicar_transformes(obj)
            _recentrar_na_origem(obj)
            info["girado_frente"] = True
        else:
            info["girado_frente"] = False
        info["frente_origem"] = "-Y"
        if tipo in ("personagem_humanoide", "criatura"):
            sf = _medir_score_frente_humanoide(obj)
            if sf is not None:
                info["score_frente"] = round(sf, 5)
    elif tipo in ("personagem_humanoide", "criatura"):
        info.update(_alinhar_frente_humanoide(obj))
    if tipo == "prop_equipavel" and concept_path:
        info.update(_alinhar_yaw_prop_por_silhueta(obj, concept_path))
    return info


def _medir_score_frente_humanoide(obj) -> float | None:
    """Metrica identica ao qc._g2_orientacao: (pes - canelas) em Y local / altura_z."""
    zs = [v.co.z for v in obj.data.vertices]
    if not zs:
        return None
    z_min, z_max = min(zs), max(zs)
    altura_z = z_max - z_min
    if altura_z <= 1e-6:
        return None
    pes_ys = [v.co.y for v in obj.data.vertices if v.co.z <= z_min + 0.06 * altura_z]
    canela_ys = [
        v.co.y
        for v in obj.data.vertices
        if z_min + 0.12 * altura_z <= v.co.z <= z_min + 0.30 * altura_z
    ]
    if not pes_ys or not canela_ys:
        return None
    pes_mean = sum(pes_ys) / len(pes_ys)
    pes_mid = 0.5 * (min(pes_ys) + max(pes_ys))
    can_mean = sum(canela_ys) / len(canela_ys)
    can_mid = 0.5 * (min(canela_ys) + max(canela_ys))
    return 0.5 * ((pes_mean - can_mean) + (pes_mid - can_mid)) / altura_z


def _alinhar_frente_humanoide(obj, limiar: float = LIMIAR_SCORE_FRENTE) -> dict:
    """Gira 180 em Z quando score_frente < -limiar (mesmo limiar do G2) e recentra a base."""
    score_frente = _medir_score_frente_humanoide(obj)
    info: dict = {}
    if score_frente is not None:
        info["score_frente"] = round(score_frente, 5)
    girado_frente = False
    if score_frente is not None and score_frente < -limiar:
        obj.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ obj.matrix_world
        _aplicar_transformes(obj)
        xs = [v.co.x for v in obj.data.vertices]
        ys = [v.co.y for v in obj.data.vertices]
        zs = [v.co.z for v in obj.data.vertices]
        desloc = Vector((-(min(xs) + max(xs)) / 2.0, -(min(ys) + max(ys)) / 2.0, -min(zs)))
        obj.matrix_world = Matrix.Translation(desloc) @ obj.matrix_world
        _aplicar_transformes(obj)
        girado_frente = True
    info["girado_frente"] = girado_frente
    return info
