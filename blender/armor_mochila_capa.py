"""Armor mochila capa."""

from __future__ import annotations

import math
import bmesh
import bpy
from mathutils import Matrix, Vector

if __package__:
    from .armor_uv import (
        _garantir_uv,
    )
    from .armor_texturas import (
        _criar_material_pbr_zona,
    )
    from .armor_primitivas import (
        _adicionar_loft_fechado_bm,
        _adicionar_toro_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _aplicar_suavizacao_modular,
        _bmesh_criar_objeto_multimat,
    )
else:
    from armor_uv import (
        _garantir_uv,
    )
    from armor_texturas import (
        _criar_material_pbr_zona,
    )
    from armor_primitivas import (
        _adicionar_loft_fechado_bm,
        _adicionar_toro_bm,
        _adicionar_tubo_curva_bm,
        _adicionar_gema_octaedrica_bm,
        _aplicar_suavizacao_modular,
        _bmesh_criar_objeto_multimat,
    )


def _criar_mochila_procedural(nome: str = "MochilaModular") -> "bpy.types.Object":
    """Cria mochila anatomica em couro selado com alcas peitorais, rolo de linho e fivelas."""
    mat_couro = _criar_material_pbr_zona(
        "Pack_SaddleLeather",
        (0.26, 0.14, 0.08, 1.0),
        metallic=0.0,
        roughness=0.68,
        textura_arquivo="leather_saddle_albedo.png",
        accent_color=(0.14, 0.07, 0.04, 1.0),
        bump_strength=0.20,
        noise_scale=36.0,
        zona_tag="couro_gasto",
    )
    mat_linho = _criar_material_pbr_zona(
        "Pack_LinenBedroll",
        (0.62, 0.55, 0.44, 1.0),
        metallic=0.0,
        roughness=0.84,
        textura_arquivo="linen_tunic_albedo.png",
        accent_color=(0.44, 0.38, 0.28, 1.0),
        bump_strength=0.24,
        noise_scale=64.0,
        zona_tag="tecido_linho",
        uv_scale=3.2,
        tint_srgb=(0.64, 0.57, 0.45),
    )
    mat_latao = _criar_material_pbr_zona(
        "Pack_BrassHardware",
        (0.77, 0.61, 0.22, 1.0),
        metallic=0.90,
        roughness=0.25,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.48, 0.36, 0.12, 1.0),
        bump_strength=0.08,
        noise_scale=52.0,
        zona_tag="bronze_latao",
    )

    bm = bmesh.new()

    # 1. Corpo principal ergonomico (concavidade em +Y_bl voltada para as costas, bojo em -Y_bl)
    aneis_corpo: list[list[tuple[float, float, float]]] = []
    n_z = 9
    n_rad = 16
    for iz in range(n_z):
        t = iz / float(n_z - 1)
        z = -0.35 + 0.36 * t
        escala_ext = 0.72 + 0.28 * math.sin(math.pi * (0.12 + 0.76 * t))
        hx = 0.142 * escala_ext
        hy_tras = 0.165 * (0.80 + 0.24 * math.sin(math.pi * (1.0 - t) ** 0.75)) * escala_ext
        hy_frente = 0.022 * escala_ext
        anel: list[tuple[float, float, float]] = []
        for ir in range(n_rad):
            ang = (2.0 * math.pi * ir) / float(n_rad)
            ca, sa = math.cos(ang), math.sin(ang)
            sup = (abs(ca) ** 3.2 + abs(sa) ** 3.2) ** (-1.0 / 3.2)
            ux = ca * sup
            uy = sa * sup
            x = hx * ux
            if uy >= 0.0:
                concavo = -0.020 * (1.0 - ux * ux)
                y = -0.012 + concavo + hy_frente * uy
            else:
                y = -0.012 + hy_tras * uy
            anel.append((x, y, z))
        aneis_corpo.append(anel)
    _adicionar_loft_fechado_bm(
        bm,
        aneis_corpo,
        mat_idx=0,
        ponto_base=(0.0, -0.09, -0.368),
        ponto_topo=(0.0, -0.085, 0.024),
    )

    # 2. Aba superior curva arredondada sobre a tampa
    aneis_aba: list[list[tuple[float, float, float]]] = []
    curva_aba = (
        (-0.012, 0.010, 0.0, 1.0),
        (-0.060, 0.040, 0.0, 1.0),
        (-0.135, 0.044, -0.45, 0.90),
        (-0.184, 0.004, -1.10, 0.45),
        (-0.194, -0.075, -1.48, 0.08),
        (-0.190, -0.155, -1.55, 0.02),
    )
    for idx_c, (cy, cz, ny, nz) in enumerate(curva_aba):
        larg_x = 0.148 if idx_c < 4 else (0.140 if idx_c == 4 else 0.122)
        esp = 0.0065
        perfil = (
            (-larg_x, cy + esp * ny, cz + esp * nz),
            (-larg_x * 0.65, cy + esp * ny, cz + esp * nz),
            (0.0, cy + esp * ny, cz + esp * nz),
            (larg_x * 0.65, cy + esp * ny, cz + esp * nz),
            (larg_x, cy + esp * ny, cz + esp * nz),
            (larg_x, cy - esp * ny, cz - esp * nz),
            (larg_x * 0.65, cy - esp * ny, cz - esp * nz),
            (0.0, cy - esp * ny, cz - esp * nz),
            (-larg_x * 0.65, cy - esp * ny, cz - esp * nz),
            (-larg_x, cy - esp * ny, cz - esp * nz),
        )
        aneis_aba.append(list(perfil))
    _adicionar_loft_fechado_bm(bm, aneis_aba, mat_idx=0)

    # 3. Duas tiras verticais dianteiras da aba + fivelas de latao
    for sx in (-0.072, 0.072):
        _adicionar_tubo_curva_bm(
            bm,
            [
                (sx, -0.015, 0.018),
                (sx, -0.065, 0.050),
                (sx, -0.142, 0.052),
                (sx, -0.194, 0.008),
                (sx, -0.203, -0.085),
                (sx, -0.201, -0.175),
                (sx, -0.190, -0.245),
            ],
            r_larg=0.014,
            r_esp=0.0045,
            segs=6,
            mat_idx=0,
        )
        _adicionar_gema_octaedrica_bm(
            bm,
            (sx, -0.208, -0.120),
            (0.020, 0.0065, 0.022),
            rot_euler=(0.0, 0.0, 0.0),
            mat_idx=2,
        )

    # 4. Rolo horizontal de linho/la amarrado no topo (Z > 0) + 2 cintas de couro
    aneis_rolo: list[list[tuple[float, float, float]]] = []
    for ix in range(8):
        tx = ix / 7.0
        x = -0.165 + 0.330 * tx
        estreita = 0.88 if (abs(abs(x) - 0.085) < 0.025) else (0.76 if ix in (0, 7) else 1.0)
        r_rolo = 0.046 * estreita
        anel_r: list[tuple[float, float, float]] = []
        for ir in range(12):
            a = (2.0 * math.pi * ir) / 12.0
            anel_r.append((x, -0.095 + r_rolo * math.cos(a), 0.092 + r_rolo * math.sin(a)))
        aneis_rolo.append(anel_r)
    _adicionar_loft_fechado_bm(
        bm,
        aneis_rolo,
        mat_idx=1,
        ponto_base=(-0.180, -0.095, 0.092),
        ponto_topo=(0.180, -0.095, 0.092),
    )
    rot_y90 = Matrix.Translation((0.0, -0.095, 0.092)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")
    for sx in (-0.085, 0.085):
        _adicionar_toro_bm(
            bm,
            major_r=0.045,
            minor_r=0.0055,
            segs_major=14,
            segs_minor=6,
            mat_idx=0,
            transform=Matrix.Translation((sx, 0.0, 0.0)) @ rot_y90,
        )

    # 5. Dois bolsos laterais arredondados
    for lado in (-1.0, 1.0):
        aneis_bolso: list[list[tuple[float, float, float]]] = []
        for iz in range(4):
            tz = iz / 3.0
            z = -0.295 + 0.165 * tz
            esc_b = 0.78 + 0.22 * math.sin(math.pi * (0.15 + 0.70 * tz))
            anel_b: list[tuple[float, float, float]] = []
            for ir in range(10):
                a = (2.0 * math.pi * ir) / 10.0
                ca, sa = math.cos(a), math.sin(a)
                sup = (abs(ca) ** 2.6 + abs(sa) ** 2.6) ** (-1.0 / 2.6)
                anel_b.append((
                    lado * (0.160 + 0.032 * esc_b * ca * sup),
                    -0.095 + 0.052 * esc_b * sa * sup,
                    z,
                ))
            aneis_bolso.append(anel_b)
        _adicionar_loft_fechado_bm(
            bm,
            aneis_bolso,
            mat_idx=0,
            ponto_base=(lado * 0.160, -0.095, -0.310),
            ponto_topo=(lado * 0.158, -0.095, -0.118),
        )

    # 6. Duas alcas anatomicas rentes aos ombros e claviculas (+Y_bl) + cinta esternal
    for lado in (-1.0, 1.0):
        _adicionar_tubo_curva_bm(
            bm,
            [
                (lado * 0.092, -0.015, -0.014),
                (lado * 0.104, 0.036, 0.038),
                (lado * 0.108, 0.102, 0.052),
                (lado * 0.110, 0.162, 0.004),
                (lado * 0.102, 0.188, -0.068),
                (lado * 0.132, 0.138, -0.168),
                (lado * 0.168, 0.032, -0.242),
                (lado * 0.135, -0.032, -0.296),
            ],
            r_larg=0.018,
            r_esp=0.0045,
            segs=6,
            mat_idx=0,
        )
    _adicionar_tubo_curva_bm(
        bm,
        [
            (-0.102, 0.192, -0.048),
            (-0.048, 0.198, -0.048),
            (0.0, 0.200, -0.048),
            (0.048, 0.198, -0.048),
            (0.102, 0.192, -0.048),
        ],
        r_larg=0.011,
        r_esp=0.004,
        segs=6,
        mat_idx=0,
    )
    _adicionar_gema_octaedrica_bm(
        bm,
        (0.0, 0.204, -0.048),
        (0.018, 0.006, 0.016),
        mat_idx=2,
    )

    return _bmesh_criar_objeto_multimat(nome, bm, [mat_couro, mat_linho, mat_latao], angulo_suave=48.0)


def _criar_capa_procedural(nome: str = "CapaSimuladaModular") -> "bpy.types.Object":
    """Cria capa de la carmesim com colarinho em U sobre os ombros, pregas profundas e fechos."""
    mat_tecido = _criar_material_pbr_zona(
        "Cape_WovenCloth",
        (0.361, 0.094, 0.125, 1.0),
        metallic=0.0,
        roughness=0.84,
        textura_arquivo="linen_tunic_albedo.png",
        accent_color=(0.20, 0.04, 0.06, 1.0),
        bump_strength=0.22,
        noise_scale=58.0,
        zona_tag="tecido_capa",
        uv_scale=3.5,
        tint_srgb=(0.361, 0.094, 0.125),
    )
    mat_fecho = _criar_material_pbr_zona(
        "Cape_GoldClasp",
        (0.831, 0.686, 0.216, 1.0),
        metallic=0.90,
        roughness=0.25,
        textura_arquivo="bronze_filigree_albedo.png",
        accent_color=(0.50, 0.39, 0.12, 1.0),
        bump_strength=0.08,
        noise_scale=54.0,
        zona_tag="ouro_ornamentado",
    )

    cena = bpy.context.scene
    frame_orig = cena.frame_current

    # Proxy headless de torso e omoplatas para colisao natural do caimento
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=0.18, location=(0.0, 0.115, -0.27))
    proxy = bpy.context.active_object
    proxy.name = f"{nome}_TorsoColProxy"
    proxy.scale = (1.02, 0.72, 1.65)
    bpy.ops.object.transform_apply(scale=True)
    proxy.modifiers.new(name="TorsoCollision", type="COLLISION")

    # Malha com colarinho em U abracando ombros/claviculas e pregas profundas
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=18, y_subdivisions=24, size=1.0)
    capa = bpy.context.active_object
    capa.name = nome
    for v in capa.data.vertices:
        u = v.co.x * 2.0  # -1..+1
        t = 0.5 - v.co.y  # 0 no colarinho (+Z), 1 na barra (-Z)
        largura_x = 0.195 + 0.175 * t
        x = u * largura_x
        pregas = 0.028 * (0.15 + 0.85 * t) * math.cos(5.0 * math.pi * u)
        u_col = max(0.0, (0.24 - t) / 0.24)
        abraco_u_clavicula = 0.125 * u_col * (abs(u) ** 1.6)
        abraco_ombro = 0.058 * (1.0 - t) * (u * u) + abraco_u_clavicula
        queda_z = 0.024 - 0.86 * t - 0.030 * (1.0 - t) * (u * u) - 0.018 * u_col * (abs(u) ** 2.0)
        y = -0.028 - 0.105 * t + abraco_ombro - pregas
        v.co = Vector((x, y, queda_z))

    vg_pin = capa.vertex_groups.new(name="PinCollar")
    for v in capa.data.vertices:
        if v.co.z > -0.045:
            peso = 1.0 if v.co.z > -0.015 else 0.72
            vg_pin.add([v.index], peso, "REPLACE")

    mc = capa.modifiers.new(name="Cloth", type="CLOTH")
    mc.settings.vertex_group_mass = "PinCollar"
    mc.settings.quality = 6
    mc.settings.mass = 0.42
    mc.settings.tension_stiffness = 14.0
    mc.settings.bending_stiffness = 0.30
    mc.settings.air_damping = 1.15
    mc.collision_settings.use_collision = True
    mc.collision_settings.distance_min = 0.008

    for f in range(1, 36):
        cena.frame_set(f)

    bpy.context.view_layer.objects.active = capa
    bpy.ops.object.modifier_apply(modifier="Cloth")
    bpy.data.objects.remove(proxy, do_unlink=True)
    cena.frame_set(frame_orig)

    ms = capa.modifiers.new(name="SolidifyCloth", type="SOLIDIFY")
    ms.thickness = 0.004
    ms.offset = 0.0
    ms.use_rim = True
    bpy.ops.object.modifier_apply(modifier="SolidifyCloth")

    # Adiciona 2 fechos metalicos sobre as pontas claviculares do colarinho em U
    bm = bmesh.new()
    bm.from_mesh(capa.data)
    for f in bm.faces:
        f.material_index = 0
    for sx in (-0.155, 0.155):
        _adicionar_gema_octaedrica_bm(
            bm,
            (sx, 0.115, 0.004),
            (0.026, 0.013, 0.024),
            rot_euler=(math.radians(18.0), 0.0, sx * -1.2),
            mat_idx=1,
        )
    capa.data.materials.clear()
    capa.data.materials.append(mat_tecido)
    capa.data.materials.append(mat_fecho)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    while bm.loops.layers.uv:
        bm.loops.layers.uv.remove(bm.loops.layers.uv[0])
    bm.to_mesh(capa.data)
    bm.free()
    _garantir_uv(capa, forcar=True)
    _aplicar_suavizacao_modular(capa, angulo_graus=65.0)
    capa["forge3d_angulo_suave"] = 65.0
    return capa


def _criar_mochila_capa_procedural(
    nome: str = "MochilaCapaModular",
    tipo: str = "mochila",
) -> "bpy.types.Object":
    """Despacha construtor dedicado entre ``mochila`` estruturada e ``capa`` simulada."""
    if str(tipo or "").strip().lower() in ("capa", "asas"):
        return _criar_capa_procedural(nome=nome)
    return _criar_mochila_procedural(nome=nome)
