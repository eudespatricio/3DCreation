"""Postprocess protecao."""

from __future__ import annotations

import sys
import os
import bmesh
import bpy
from mathutils import Vector
if __package__:
    from .postprocess_scene import _selecionar
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from postprocess_scene import _selecionar



def _criar_vg_protecao(obj) -> str | None:
    if not obj.data.vertices:
        return None
    mw = obj.matrix_world
    coords = [mw @ v.co for v in obj.data.vertices]
    z_min = min(c.z for c in coords)
    if (h := max(c.z for c in coords) - z_min) <= 0.0:
        return None
    cx = 0.5 * (min(c.x for c in coords) + max(c.x for c in coords))
    vg_name = "forge3d_decimate_peso"
    vg_temp = obj.vertex_groups.new(name=vg_name)
    cabeca, pes, maos, pernas, resto = [], [], [], [], []
    # DECIMATE Collapse (invert_vertex_group=False) preserva mais os pesos MENORES.
    z_cabeca, z_pes, z_pernas = z_min + 0.78 * h, z_min + 0.14 * h, z_min + 0.50 * h
    z_mao_min, z_mao_max, x_mao = z_min + 0.30 * h, z_min + 0.70 * h, 0.20 * h
    for v, co in zip(obj.data.vertices, coords):
        if co.z >= z_cabeca:
            cabeca.append(v.index)
        elif co.z <= z_pes:
            pes.append(v.index)
        elif z_mao_min <= co.z <= z_mao_max and abs(co.x - cx) >= x_mao:
            maos.append(v.index)
        elif co.z <= z_pernas:
            pernas.append(v.index)
        else:
            resto.append(v.index)
    for grupo, peso in ((cabeca, 0.35), (pes, 0.75), (maos, 0.45), (pernas, 0.85), (resto, 1.0)):
        if grupo:
            vg_temp.add(grupo, peso, "REPLACE")
    return vg_name


def _smoothstep(t: float) -> float:
    x = max(0.0, min(1.0, float(t)))
    return x * x * (3.0 - 2.0 * x)


def _medir_bins_y_externo(
    world_cos: list[Vector],
    cx: float,
    z_lo: float,
    z_hi: float,
    x_pl: float,
    n_bins: int,
) -> dict[int, list[tuple[float, float, list[float]]]]:
    """Agrupa profundidade Y por fatia Z em cada lado externo (|x - cx| >= x_pl)."""
    dz = (z_hi - z_lo) / float(n_bins)
    por_lado: dict[int, dict[int, list[float]]] = {-1: {}, 1: {}}
    for co in world_cos:
        ax = abs(co.x - cx)
        if ax < x_pl or co.z < z_lo or co.z > z_hi:
            continue
        lado = -1 if co.x < cx else 1
        b = min(n_bins - 1, max(0, int((co.z - z_lo) / dz)))
        por_lado[lado].setdefault(b, []).append(float(co.y))
    bins_lado: dict[int, list[tuple[float, float, list[float]]]] = {-1: [], 1: []}
    for lado in (-1, 1):
        for b in sorted(por_lado[lado]):
            ys = por_lado[lado][b]
            if len(ys) >= 2:
                bins_lado[lado].append((z_lo + (b + 0.5) * dz, sum(ys) / float(len(ys)), ys))
    return bins_lado


def _interpolar_perfil_z(perfil: list[tuple[float, float, float]], z: float) -> tuple[float, float]:
    """Interpola (y_centroide, scale_y) ao longo das fatias Z populadas."""
    if len(perfil) == 1 or z <= perfil[0][0]:
        return perfil[0][1], perfil[0][2]
    if z >= perfil[-1][0]:
        return perfil[-1][1], perfil[-1][2]
    for i in range(len(perfil) - 1):
        z0, yc0, sc0 = perfil[i]
        z1, yc1, sc1 = perfil[i + 1]
        if z0 <= z <= z1:
            t = (z - z0) / max(z1 - z0, 1e-8)
            return yc0 + (yc1 - yc0) * t, sc0 + (sc1 - sc0) * t
    return perfil[-1][1], perfil[-1][2]


def afinar_maos_protuberantes_humanoide(
    obj,
    altura_min_z: float = 0.36,
    altura_max_z: float = 0.64,
    x_inicio: float = 0.20,
    x_pleno: float = 0.23,
    ratio_prof_y_max: float = 0.045,
) -> dict:
    """Afina maos/luvas protuberantes em Y no espaco mundo mantendo X/Z e silhueta frontal intactos."""
    vazio = {"aplicado": False, "prof_y_antes_m": 0.0, "prof_y_depois_m": 0.0, "verts_ajustados": 0}
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return vazio
    if not obj.data.vertices:
        return vazio
    if getattr(obj, "mode", "OBJECT") != "OBJECT" and hasattr(bpy.ops.object, "mode_set"):
        _selecionar(obj)
        bpy.ops.object.mode_set(mode="OBJECT")

    mw = obj.matrix_world.copy()
    if abs(mw.determinant()) < 1e-12:
        return vazio
    mw_inv = mw.inverted()
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        if not bm.verts:
            return vazio
        world_cos = [mw @ v.co for v in bm.verts]
        xs = [c.x for c in world_cos]
        zs = [c.z for c in world_cos]
        z_min, z_max = min(zs), max(zs)
        h = z_max - z_min
        if h <= 1e-6:
            return vazio
        cx = 0.5 * (min(xs) + max(xs))
        z_lo = z_min + float(altura_min_z) * h
        z_hi = z_min + float(altura_max_z) * h
        if z_hi <= z_lo + 1e-6:
            return vazio
        x_in = float(x_inicio) * h
        x_pl = float(x_pleno) * h
        limiar_gatilho = 0.048 * h
        prof_alvo = float(ratio_prof_y_max) * h
        n_bins = 8
        dz = (z_hi - z_lo) / float(n_bins)
        z_fade = 0.03 * h

        bins_brutos = _medir_bins_y_externo(world_cos, cx, z_lo, z_hi, x_pl, n_bins)
        prof_antes = max(
            (max(ys) - min(ys) for lado in (-1, 1) for _zc, _yc, ys in bins_brutos[lado]),
            default=0.0,
        )
        if prof_antes <= limiar_gatilho:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        perfis_lado: dict[int, list[tuple[float, float, float]]] = {}
        bins_espessos: dict[int, dict[int, tuple[float, float]]] = {-1: {}, 1: {}}
        for lado in (-1, 1):
            perfil: list[tuple[float, float, float]] = []
            for zc, yc, ys in bins_brutos[lado]:
                depth = max(ys) - min(ys)
                sc = (prof_alvo / depth) if depth > limiar_gatilho else 1.0
                perfil.append((zc, yc, sc))
                if sc < 1.0:
                    b_idx = min(n_bins - 1, max(0, int((zc - z_lo) / dz)))
                    bins_espessos[lado][b_idx] = (yc, sc)
            if any(sc < 1.0 for _zc, _yc, sc in perfil):
                perfis_lado[lado] = perfil

        if not perfis_lado:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        verts_ajustados = 0
        for v, co in zip(bm.verts, world_cos):
            lado = -1 if co.x < cx else 1
            perfil = perfis_lado.get(lado)
            if not perfil:
                continue
            ax = abs(co.x - cx)
            if ax <= x_in or co.z < (z_lo - z_fade) or co.z > (z_hi + z_fade):
                continue
            wx = 1.0 if ax >= x_pl else _smoothstep((ax - x_in) / max(x_pl - x_in, 1e-8))
            if co.z < z_lo:
                wz = _smoothstep((co.z - (z_lo - z_fade)) / max(z_fade, 1e-8))
            elif co.z > z_hi:
                wz = _smoothstep(((z_hi + z_fade) - co.z) / max(z_fade, 1e-8))
            else:
                wz = 1.0
            yc_loc, sc_loc = _interpolar_perfil_z(perfil, float(co.z))
            if z_lo <= co.z <= z_hi:
                b_v = min(n_bins - 1, max(0, int((co.z - z_lo) / dz)))
                if b_v in bins_espessos[lado]:
                    yc_bin, sc_bin = bins_espessos[lado][b_v]
                    if sc_bin < sc_loc:
                        sc_loc = sc_bin
                        yc_loc = yc_bin
            sc_eff = 1.0 + (wx * wz) * (sc_loc - 1.0)
            new_y = yc_loc + (float(co.y) - yc_loc) * sc_eff
            if abs(new_y - float(co.y)) > 1e-7:
                v.co = mw_inv @ Vector((float(co.x), new_y, float(co.z)))
                verts_ajustados += 1

        if verts_ajustados == 0:
            return {
                "aplicado": False,
                "prof_y_antes_m": round(prof_antes, 5),
                "prof_y_depois_m": round(prof_antes, 5),
                "verts_ajustados": 0,
            }

        world_pos = [mw @ v.co for v in bm.verts]
        bins_pos = _medir_bins_y_externo(world_pos, cx, z_lo, z_hi, x_pl, n_bins)
        prof_depois = max(
            (max(ys) - min(ys) for lado in (-1, 1) for _zc, _yc, ys in bins_pos[lado]),
            default=0.0,
        )
        bm.normal_update()
        bm.to_mesh(obj.data)
        obj.data.update()
        return {
            "aplicado": True,
            "prof_y_antes_m": round(prof_antes, 5),
            "prof_y_depois_m": round(prof_depois, 5),
            "verts_ajustados": verts_ajustados,
        }
    finally:
        bm.free()
