"""Armor acessorios."""

from __future__ import annotations

import math
import bmesh
import bpy
from mathutils import Matrix

if __package__:
    from .armor_texturas import (
        _criar_material_pbr_zona,
    )
    from .armor_primitivas import (
        _adicionar_caixa_chanfrada,
        _atribuir_mat_novas_faces,
        _adicionar_loft_fechado_bm,
        _adicionar_toro_bm,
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
        _adicionar_toro_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _bmesh_criar_objeto_multimat,
    )


def _criar_orbe_arcano_procedural(nome: str = "OrbeArcanoModular") -> "bpy.types.Object":
    """Cria orbe astrolabio de mao: nucleo estrelado emissivo, vidro refrativo e 2 aneis de ouro."""
    mat_nucleo = _criar_material_pbr_zona(
        "Orb_ArcaneCore",
        (0.094, 0.784, 1.0, 1.0),
        metallic=0.0,
        roughness=0.14,
        emission_color=(0.010, 0.575, 1.0, 1.0),
        emission_strength=2.6,
        zona_tag="nucleo_emissivo",
    )
    mat_vidro = _criar_material_pbr_zona(
        "Orb_RefractiveGlass",
        (0.72, 0.95, 1.0, 0.30),
        metallic=0.0,
        roughness=0.04,
        transmission=0.92,
        ior=1.52,
        alpha=0.28,
        blend_method="BLEND",
        zona_tag="vidro_refrativo",
    )
    mat_ouro = _criar_material_pbr_zona(
        "Orb_AstrolabeGold",
        (0.831, 0.686, 0.216, 1.0),
        metallic=0.94,
        roughness=0.20,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.55, 0.42, 0.12, 1.0),
        bump_strength=0.08,
        noise_scale=60.0,
        zona_tag="ouro_astrolabio",
    )

    bm = bmesh.new()

    # 1. Nucleo estrelado arcano interno (r=0.028 m, 80 tris)
    faces_0 = set(bm.faces)
    ret_core = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.028)
    for idx_v, v in enumerate(ret_core["verts"]):
        fator = 1.0 if (idx_v % 2 == 0) else 0.72
        v.co *= fator
    _atribuir_mat_novas_faces(bm, faces_0, 0)

    # 2. Casca esferica externa de vidro refrativo (subdiv=3 -> 320 tris suaves, r=0.062 m)
    faces_1 = set(bm.faces)
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.062)
    _atribuir_mat_novas_faces(bm, faces_1, 1)

    # 3. Dois aneis astrolabio circulares inclinados +/-34 graus + 4 engastes cardinais
    rot_pos = Matrix.Rotation(math.radians(34.0), 4, "X") @ Matrix.Rotation(math.radians(10.0), 4, "Y")
    rot_neg = Matrix.Rotation(math.radians(-34.0), 4, "X") @ Matrix.Rotation(math.radians(-10.0), 4, "Y")
    _adicionar_toro_bm(
        bm, major_r=0.075, minor_r=0.005, segs_major=32, segs_minor=10, mat_idx=2, transform=rot_pos
    )
    _adicionar_toro_bm(
        bm, major_r=0.081, minor_r=0.005, segs_major=32, segs_minor=10, mat_idx=2, transform=rot_neg
    )

    for cx, cy, cz, rx, ry, rz in (
        (0.075, 0.0, 0.0, 0.009, 0.007, 0.009),
        (-0.075, 0.0, 0.0, 0.009, 0.007, 0.009),
        (0.0, 0.067, 0.045, 0.007, 0.009, 0.009),
        (0.0, -0.067, -0.045, 0.007, 0.009, 0.009),
    ):
        _adicionar_gema_octaedrica_bm(bm, (cx, cy, cz), (rx, ry, rz), mat_idx=2)

    return _bmesh_criar_objeto_multimat(
        nome, bm, [mat_nucleo, mat_vidro, mat_ouro], angulo_suave=60.0
    )


def _criar_espada_arcana_procedural(nome: str = "EspadaArcanaModular") -> "bpy.types.Object":
    """Cria espada longa forjada centrada na empunhadura (0,0,0), lamina diamante e gema arcana."""
    mat_couro = _criar_material_pbr_zona(
        "Sword_LeatherHilt",
        (0.22, 0.12, 0.07, 1.0),
        metallic=0.0,
        roughness=0.68,
        textura_arquivo="leather_saddle_albedo.png",
        accent_color=(0.12, 0.06, 0.03, 1.0),
        bump_strength=0.18,
        noise_scale=52.0,
        zona_tag="couro_gasto",
    )
    mat_ouro = _criar_material_pbr_zona(
        "Sword_OrnateGold",
        (0.831, 0.686, 0.216, 1.0),
        metallic=0.92,
        roughness=0.24,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.52, 0.39, 0.11, 1.0),
        bump_strength=0.10,
        noise_scale=56.0,
        zona_tag="ouro_ornamentado",
    )
    mat_aco = _criar_material_pbr_zona(
        "Sword_ForgedSteel",
        (0.76, 0.80, 0.86, 1.0),
        metallic=0.92,
        roughness=0.28,
        textura_arquivo="steel_forged_albedo.png",
        accent_color=(0.62, 0.67, 0.74, 1.0),
        bump_strength=0.07,
        noise_scale=48.0,
        zona_tag="aco_forjado",
        tint_srgb=(0.76, 0.80, 0.86),
    )
    mat_gema = _criar_material_pbr_zona(
        "Sword_ArcaneGem",
        (0.094, 0.784, 1.0, 1.0),
        metallic=0.0,
        roughness=0.10,
        emission_color=(0.010, 0.575, 1.0, 1.0),
        emission_strength=2.6,
        zona_tag="gema_arcana",
    )

    bm = bmesh.new()

    # 1. Haste oval em couro (Z = -0.068 .. +0.062) + 6 cordoes envoltos centrados na palma (0,0,0)
    aneis_haste: list[list[tuple[float, float, float]]] = []
    for iz, z in enumerate((-0.068, -0.035, 0.0, 0.032, 0.062)):
        waist = 1.06 if iz == 2 else (0.98 if iz in (1, 3) else 0.92)
        anel = [
            (0.015 * waist * math.cos(2.0 * math.pi * k / 12.0),
             0.020 * waist * math.sin(2.0 * math.pi * k / 12.0),
             z)
            for k in range(12)
        ]
        aneis_haste.append(anel)
    _adicionar_loft_fechado_bm(bm, aneis_haste, mat_idx=0)

    for idx_w in range(6):
        zw = -0.052 + 0.020 * idx_w
        rot_cordao = Matrix.Translation((0.0, 0.0, zw)) @ Matrix.Rotation(math.radians(7.0), 4, "Y")
        _adicionar_toro_bm(
            bm,
            major_r=0.0155,
            minor_r=0.0028,
            segs_major=10,
            segs_minor=5,
            rx=1.0,
            ry=1.32,
            mat_idx=0,
            transform=rot_cordao,
        )

    # 2. Pomo facetado em gota invertida (Z = -0.112 .. -0.068)
    aneis_pomo: list[list[tuple[float, float, float]]] = []
    perfil_pomo = (
        (-0.112, 0.006, 0.006),
        (-0.102, 0.019, 0.016),
        (-0.090, 0.026, 0.021),
        (-0.078, 0.022, 0.018),
        (-0.068, 0.015, 0.019),
    )
    for z, rx, ry in perfil_pomo:
        anel = []
        for k in range(10):
            flute = 1.07 if (k % 2 == 0) else 0.94
            ang = (2.0 * math.pi * k) / 10.0
            anel.append((rx * flute * math.cos(ang), ry * flute * math.sin(ang), z))
        aneis_pomo.append(anel)
    _adicionar_loft_fechado_bm(bm, aneis_pomo, mat_idx=1)

    # 3. Guarda em S / quillons alargados (X in [-0.120, +0.120], Z in [+0.062, +0.098])
    aneis_guarda: list[list[tuple[float, float, float]]] = []
    n_g = 17
    for ig in range(n_g):
        u = -1.0 + 2.0 * (ig / float(n_g - 1))
        x = 0.120 * u
        flare = 1.0 + 0.55 * (abs(u) ** 2.4)
        ponta_taper = 0.52 if abs(u) > 0.96 else 1.0
        zc = 0.072 + 0.018 * (u * u) + 0.006 * math.sin(math.pi * u)
        yc = 0.010 * math.sin(math.pi * u)
        hw = 0.009 * flare * ponta_taper
        hh = 0.0085 * flare * ponta_taper
        anel_g = [
            (x, yc - hw, zc),
            (x, yc - hw * 0.45, zc + hh),
            (x, yc + hw * 0.45, zc + hh),
            (x, yc + hw, zc),
            (x, yc + hw * 0.45, zc - hh),
            (x, yc - hw * 0.45, zc - hh),
        ]
        aneis_guarda.append(anel_g)
    _adicionar_loft_fechado_bm(bm, aneis_guarda, mat_idx=1)

    # Colar chanfrado de ricasso + incrustacoes de gema arcana frontal/traseira
    aneis_ricasso: list[list[tuple[float, float, float]]] = []
    for z, sx, sy in ((0.062, 0.025, 0.023), (0.080, 0.036, 0.026), (0.104, 0.029, 0.018)):
        anel_r = []
        for k in range(8):
            ang = (2.0 * math.pi * k) / 8.0 + (math.pi / 8.0)
            anel_r.append((sx * math.cos(ang), sy * math.sin(ang), z))
        aneis_ricasso.append(anel_r)
    _adicionar_loft_fechado_bm(bm, aneis_ricasso, mat_idx=1)
    for sy_g in (-0.022, 0.022):
        _adicionar_gema_octaedrica_bm(bm, (0.0, sy_g, 0.082), (0.011, 0.0065, 0.015), mat_idx=3)

    # 4. Lamina de aco forjado de 8 faces (sulco central hollow-ground + gume duplo + ponta parabolica)
    aneis_lamina: list[list[tuple[float, float, float]]] = []
    n_lam = 16
    for il in range(n_lam):
        t = il / float(n_lam - 1)
        z = 0.095 + (0.905 - 0.095) * t
        if t < 0.72:
            afila_w = 1.0 - 0.24 * (t / 0.72)
        else:
            tp = (t - 0.72) / 0.28
            afila_w = 0.76 * max(0.08, 1.0 - (tp ** 1.55))
        w = 0.034 * afila_w
        esp_crista = 0.0085 * (1.0 - 0.58 * t)
        # Concavidade hollow-ground no meio da lamina (Z ~ 0.14..0.64)
        fuller = 0.62 if (0.05 < t < 0.70) else 0.88
        esp_ombro = esp_crista * fuller
        x_sh = w * 0.34
        anel_l = [
            (-w, 0.0, z),
            (-x_sh, esp_ombro, z),
            (0.0, esp_crista, z),
            (x_sh, esp_ombro, z),
            (w, 0.0, z),
            (x_sh, -esp_ombro, z),
            (0.0, -esp_crista, z),
            (-x_sh, -esp_ombro, z),
        ]
        aneis_lamina.append(anel_l)
    _adicionar_loft_fechado_bm(
        bm,
        aneis_lamina,
        mat_idx=2,
        ponto_topo=(0.0, 0.0, 0.920),
    )

    return _bmesh_criar_objeto_multimat(
        nome, bm, [mat_couro, mat_ouro, mat_aco, mat_gema], angulo_suave=36.0
    )


def _criar_sela_montaria_procedural(nome: str = "SelaMontariaModular") -> "bpy.types.Object":
    """Cria sela anatomica multi-zona em couro trabalhado, assento acolchoado e estribos de bronze."""
    mat_couro = _criar_material_pbr_zona(
        "Saddle_TooledLeather",
        (0.26, 0.14, 0.07, 1.0),
        metallic=0.02,
        roughness=0.66,
        textura_arquivo="leather_saddle_albedo.png",
        accent_color=(0.15, 0.08, 0.04, 1.0),
        bump_strength=0.18,
        noise_scale=44.0,
        zona_tag="leather",
    )
    mat_assento = _criar_material_pbr_zona(
        "Saddle_PaddedSeat",
        (0.36, 0.22, 0.13, 1.0),
        metallic=0.0,
        roughness=0.80,
        textura_arquivo="linen_tunic_albedo.png",
        accent_color=(0.24, 0.14, 0.08, 1.0),
        bump_strength=0.14,
        noise_scale=52.0,
        zona_tag="linen",
    )
    mat_bronze = _criar_material_pbr_zona(
        "Saddle_BrassTrim",
        (0.76, 0.56, 0.24, 1.0),
        metallic=0.90,
        roughness=0.26,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.50, 0.36, 0.14, 1.0),
        bump_strength=0.14,
        noise_scale=60.0,
        zona_tag="bronze",
    )

    bm = bmesh.new()
    # Arvore principal da sela em arco invertido U abracando o dorso cilindrico da montaria
    f_pre = set(bm.faces)
    verts_base = _adicionar_caixa_chanfrada(bm, (0.0, 0.0, 0.06), (0.44, 0.48, 0.055), subdiv=3)
    for v in verts_base:
        v.co.z -= 1.05 * (v.co.x ** 2) - 0.22 * (v.co.y ** 2)
    _atribuir_mat_novas_faces(bm, f_pre, 0)

    # Almofada central acolchoada do assento
    f_pre = set(bm.faces)
    verts_pad = _adicionar_caixa_chanfrada(bm, (0.0, -0.01, 0.088), (0.30, 0.30, 0.036), subdiv=2)
    for v in verts_pad:
        v.co.z -= 0.65 * (v.co.x ** 2) - 0.28 * (v.co.y ** 2)
    _atribuir_mat_novas_faces(bm, f_pre, 1)

    # Pomo frontal arqueado (+Y_bl) e cantle traseiro curvo (-Y_bl) + frisos de bronze
    f_pre = set(bm.faces)
    v_pom = _adicionar_caixa_chanfrada(bm, (0.0, 0.19, 0.125), (0.18, 0.075, 0.095), subdiv=2)
    for v in v_pom:
        v.co.z -= 1.2 * (v.co.x ** 2)
    v_can = _adicionar_caixa_chanfrada(bm, (0.0, -0.19, 0.135), (0.28, 0.085, 0.105), subdiv=2)
    for v in v_can:
        v.co.z -= 0.85 * (v.co.x ** 2)
        v.co.y -= 0.20 * (v.co.x ** 2)
    _atribuir_mat_novas_faces(bm, f_pre, 0)

    _adicionar_gema_octaedrica_bm(bm, (0.0, 0.225, 0.145), (0.042, 0.016, 0.032), mat_idx=2)
    _adicionar_gema_octaedrica_bm(bm, (0.0, -0.232, 0.162), (0.085, 0.016, 0.026), mat_idx=2)

    # Abas laterais curvas (flaps) + loros e estribos de bronze (±X_bl)
    for sx in (-1.0, 1.0):
        f_pre = set(bm.faces)
        v_flap = _adicionar_caixa_chanfrada(bm, (sx * 0.215, 0.0, -0.055), (0.028, 0.32, 0.19), subdiv=2)
        for v in v_flap:
            dz = v.co.z - 0.04
            v.co.x += sx * (-0.08 * dz)
        _atribuir_mat_novas_faces(bm, f_pre, 0)

        pts_loro = [
            (sx * 0.195, 0.03, 0.02),
            (sx * 0.228, 0.03, -0.07),
            (sx * 0.242, 0.03, -0.16),
        ]
        _adicionar_tubo_curva_bm(bm, pts_loro, 0.012, 0.004, segs=6, mat_idx=0)
        tm_estribo = Matrix.Translation((sx * 0.244, 0.03, -0.185)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")
        _adicionar_toro_bm(
            bm, 0.034, 0.006, segs_major=14, segs_minor=6, rx=0.85, ry=1.05, mat_idx=2, transform=tm_estribo
        )

    return _bmesh_criar_objeto_multimat(
        nome,
        bm,
        [mat_couro, mat_assento, mat_bronze],
        angulo_suave=46.0,
    )
