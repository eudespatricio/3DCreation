"""Armor escudo."""

from __future__ import annotations

import math
import bmesh
import bpy
from mathutils import Vector

if __package__:
    from .armor_texturas import (
        _criar_material_pbr_zona,
    )
    from .armor_primitivas import (
        _adicionar_caixa_chanfrada,
        _atribuir_mat_novas_faces,
        _adicionar_loft_fechado_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _bmesh_criar_objeto_multimat,
    )
else:
    from armor_texturas import (
        _criar_material_pbr_zona,
    )
    from armor_primitivas import (
        _adicionar_caixa_chanfrada,
        _atribuir_mat_novas_faces,
        _adicionar_loft_fechado_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _bmesh_criar_objeto_multimat,
    )


def _criar_escudo_procedural(nome: str = "EscudoModular") -> "bpy.types.Object":
    """Cria escudo heater curvado multi-zona 2-manifold (aco forjado, borda/umbo de bronze e alcas de couro)."""
    mat_aco = _criar_material_pbr_zona(
        "Shield_ForgedSteel",
        (0.46, 0.49, 0.54, 1.0),
        metallic=0.86,
        roughness=0.30,
        textura_arquivo="steel_forged_albedo.png",
        accent_color=(0.30, 0.33, 0.38, 1.0),
        bump_strength=0.14,
        noise_scale=52.0,
        zona_tag="steel",
    )
    mat_bronze = _criar_material_pbr_zona(
        "Shield_BronzeTrim",
        (0.76, 0.56, 0.24, 1.0),
        metallic=0.90,
        roughness=0.25,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.52, 0.36, 0.14, 1.0),
        bump_strength=0.16,
        noise_scale=64.0,
        zona_tag="bronze",
    )
    mat_couro = _criar_material_pbr_zona(
        "Shield_LeatherGrip",
        (0.24, 0.13, 0.07, 1.0),
        metallic=0.02,
        roughness=0.70,
        textura_arquivo="leather_saddle_albedo.png",
        accent_color=(0.14, 0.07, 0.04, 1.0),
        bump_strength=0.18,
        noise_scale=44.0,
        zona_tag="leather",
    )

    bm = bmesh.new()
    meia_larg = 0.28
    z_topo = 0.36
    z_base = -0.40
    esp = 0.026

    def _curv_y(x_val: float, z_val: float) -> float:
        nx = min(1.15, abs(x_val) / meia_larg)
        nz = (z_val - 0.02) / 0.40
        return 0.062 * (1.0 - 0.82 * nx * nx) - 0.010 * nz * nz

    # Contorno heater suavizado (24 pontos bem espacados, sentido horario visto de +Y)
    contorno_xz: list[tuple[float, float]] = []
    # Borda superior levemente arqueada (-X -> +X)
    for k in range(6):
        u = -0.86 + (1.72 * k) / 5.0
        contorno_xz.append((meia_larg * u, z_topo + 0.018 * (1.0 - u * u)))
    # Flanco direito ogival (+X -> ponta inferior)
    for k in range(1, 9):
        s = k / 9.0
        larg_f = math.pow(max(0.0, math.cos(s * math.pi * 0.48)), 0.72)
        z_v = z_topo * 0.92 - (z_topo * 0.92 - z_base) * s
        contorno_xz.append((meia_larg * larg_f, z_v))
    # Ponta inferior arredondada
    contorno_xz.append((0.0, z_base))
    # Flanco esquerdo simetrico (ponta inferior -> -X)
    for k in range(8, 0, -1):
        s = k / 9.0
        larg_f = math.pow(max(0.0, math.cos(s * math.pi * 0.48)), 0.72)
        z_v = z_topo * 0.92 - (z_topo * 0.92 - z_base) * s
        contorno_xz.append((-meia_larg * larg_f, z_v))

    z_centro = 0.02
    aneis_corpo: list[list[tuple[float, float, float]]] = []
    # Casca traseira (-Y) -> borda -> face frontal convexa (+Y)
    for escala_r, offset_y in (
        (0.42, -esp * 0.50),
        (0.84, -esp * 0.50),
        (0.99, -esp * 0.32),
        (1.00, esp * 0.32),
        (0.86, esp * 0.50),
        (0.42, esp * 0.54),
    ):
        anel_c: list[tuple[float, float, float]] = []
        for cx, cz in contorno_xz:
            px = cx * escala_r
            pz = z_centro + (cz - z_centro) * escala_r
            py = _curv_y(px, pz) + offset_y
            anel_c.append((px, py, pz))
        aneis_corpo.append(anel_c)

    _adicionar_loft_fechado_bm(
        bm,
        aneis_corpo,
        mat_idx=0,
        ponto_base=(0.0, _curv_y(0.0, z_centro) - esp * 0.50, z_centro),
        ponto_topo=(0.0, _curv_y(0.0, z_centro) + esp * 0.58, z_centro),
    )

    # Moldura perimetral fechada em bronze (toro deformado 2-manifold ao redor da borda)
    pts_borda = [Vector((cx, _curv_y(cx, cz), cz)) for cx, cz in contorno_xz]
    n_borda = len(pts_borda)
    segs_rim = 6
    r_rim_rad = 0.016
    r_rim_esp = 0.019
    aneis_rim: list[list[bmesh.types.BMVert]] = []
    for i in range(n_borda):
        p_prev = pts_borda[(i - 1) % n_borda]
        p_curr = pts_borda[i]
        p_next = pts_borda[(i + 1) % n_borda]
        tang = (p_next - p_prev).normalized()
        n_frente = Vector((0.0, 1.0, 0.0))
        rad_out = tang.cross(n_frente)
        if rad_out.length < 1e-6:
            rad_out = Vector((1.0, 0.0, 0.0))
        else:
            rad_out.normalize()
        # Garante que rad_out aponte para fora do centro do escudo no plano XZ
        dir_centro = Vector((p_curr.x, 0.0, p_curr.z - z_centro))
        if rad_out.dot(dir_centro) < 0.0:
            rad_out = -rad_out
        eixo_esp = rad_out.cross(tang).normalized()
        anel_v: list[bmesh.types.BMVert] = []
        for k in range(segs_rim):
            ang = (2.0 * math.pi * k) / float(segs_rim)
            pt = p_curr + rad_out * (r_rim_rad * math.cos(ang)) + eixo_esp * (r_rim_esp * math.sin(ang))
            anel_v.append(bm.verts.new((pt.x, pt.y, pt.z)))
        aneis_rim.append(anel_v)

    for i in range(n_borda):
        a0 = aneis_rim[i]
        a1 = aneis_rim[(i + 1) % n_borda]
        for k in range(segs_rim):
            k2 = (k + 1) % segs_rim
            f_rim = bm.faces.new((a0[k], a1[k], a1[k2], a0[k2]))
            f_rim.material_index = 1

    # Umbo central (boss de bronze abaulado) + nervura heráldica vertical na face frontal (+Y)
    z_boss = 0.055
    y_boss_base = _curv_y(0.0, z_boss) + esp * 0.44
    aneis_boss: list[list[tuple[float, float, float]]] = []
    for r_b, dy_b in ((0.082, -0.004), (0.086, 0.008), (0.058, 0.022), (0.032, 0.040)):
        anel_b: list[tuple[float, float, float]] = []
        for k in range(16):
            ang = (2.0 * math.pi * k) / 16.0
            anel_b.append((r_b * math.cos(ang), y_boss_base + dy_b, z_boss + r_b * math.sin(ang)))
        aneis_boss.append(anel_b)
    _adicionar_loft_fechado_bm(
        bm,
        aneis_boss,
        mat_idx=1,
        ponto_base=(0.0, y_boss_base - 0.006, z_boss),
        ponto_topo=(0.0, y_boss_base + 0.048, z_boss),
    )

    # Nervura vertical de filigrana de bronze
    _adicionar_gema_octaedrica_bm(
        bm,
        (0.0, _curv_y(0.0, 0.02) + esp * 0.54, 0.01),
        (0.020, 0.010, 0.24),
        mat_idx=1,
    )

    # Alcas traseiras de couro (enarmes) e almofada de antebraco em -Y
    faces_pre_pad = set(bm.faces)
    verts_pad = _adicionar_caixa_chanfrada(
        bm,
        (0.0, _curv_y(0.0, 0.04) - esp * 0.58, 0.04),
        (0.17, 0.016, 0.18),
        subdiv=1,
    )
    for vp in verts_pad:
        vp.co.y += _curv_y(vp.co.x, vp.co.z) - _curv_y(0.0, 0.04)
    _atribuir_mat_novas_faces(bm, faces_pre_pad, 2)

    for sx_alca in (-0.068, 0.068):
        y_anc = _curv_y(sx_alca, 0.04) - esp * 0.48
        pts_alca: list[tuple[float, float, float]] = []
        for k in range(7):
            t_a = k / 6.0
            ang_a = math.pi * t_a
            z_a = 0.04 + 0.075 * math.cos(ang_a)
            y_a = y_anc - 0.052 * math.sin(ang_a)
            pts_alca.append((sx_alca, y_a, z_a))
        _adicionar_tubo_curva_bm(bm, pts_alca, 0.013, 0.005, segs=6, mat_idx=2)

    return _bmesh_criar_objeto_multimat(
        nome,
        bm,
        [mat_aco, mat_bronze, mat_couro],
        angulo_suave=44.0,
    )
