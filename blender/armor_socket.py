"""Armor socket."""

from __future__ import annotations

import math
import bpy
from mathutils import Matrix, Vector


def _aplicar_transformes(obj) -> None:
    """Aplica location, rotation e scale mantendo identidade no objeto."""
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


_MAT_GLTF_PARA_BL_LINHAS = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))


def _ajustar_pivo_socket(
    obj,
    parte: str,
    osso_alvo: str,
    cabeca_osso: Vector | None = None,
    matriz_osso: Matrix | None = None,
) -> None:
    """Ajusta o pivo do acessorio rigido para o espaco local do osso alvo (M_bone_rest.inverted())."""
    obj.parent = None
    _aplicar_transformes(obj)

    verts = obj.data.vertices
    if not verts:
        obj.location = Vector((0.0, 0.0, 0.0))
        return

    xs = [v.co.x for v in verts]
    ys = [v.co.y for v in verts]
    zs = [v.co.z for v in verts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    centro = Vector(((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, (min_z + max_z) * 0.5))
    diag = Vector((max_x - min_x, max_y - min_y, max_z - min_z)).length

    ref_cabeca = cabeca_osso
    if ref_cabeca is None and matriz_osso is not None:
        ref_cabeca = matriz_osso.translation.copy()

    # Detecta se a malha foi modelada em coordenadas do corpo (proxima ao osso) ou na origem (procedural)
    lateral_mismatch = (
        ref_cabeca is not None
        and abs(ref_cabeca.x) > 0.12
        and abs(centro.x) < 0.05
        and abs(centro.x - ref_cabeca.x) > 0.15
    )
    na_origem = (
        ref_cabeca is None
        or lateral_mismatch
        or (
            centro.length <= max(diag * 0.6, 0.20)
            and (centro - ref_cabeca).length > max(diag * 0.75, 0.35)
        )
    )

    if not na_origem and matriz_osso is not None:
        m_inv = matriz_osso.inverted_safe()
        p_inv = Matrix(_MAT_GLTF_PARA_BL_LINHAS).to_4x4()
        xform = p_inv @ m_inv
        for v in verts:
            v.co = xform @ v.co
    elif not na_origem and ref_cabeca is not None:
        delta = -ref_cabeca
        for v in verts:
            v.co += delta
    else:
        # Malha standalone centrada na origem: aplica ancoragem canonica por tipo de parte
        if parte == "arma":
            if min_z < -0.05 and max_z > 0.5:
                ancora = Vector((0.0, 0.0, 0.0))
            else:
                ancora = Vector((centro.x, centro.y, min_z + 0.12 * max(max_z - min_z, 1e-4)))
        elif parte == "escudo":
            # Lado interno de pegada no antebraco (-Y_bl), face convexa externa em +Y_bl
            ancora = Vector((centro.x, min_y + 0.15 * max(max_y - min_y, 1e-4), centro.z))
        elif parte == "mochila":
            if min_y < -0.10 and max_y > 0.05 and min_z < -0.25 and max_z > 0.02:
                ancora = Vector((0.0, 0.0, 0.0))
            else:
                ancora = Vector((centro.x, max_y, max_z - 0.12 * max(max_z - min_z, 1e-4)))
        elif parte in ("capa", "asas"):
            if min_z < -0.50 and max_z <= 0.12 and (max_z - min_z) > (max_y - min_y) * 1.5:
                ancora = Vector((0.0, 0.0, 0.0))
            else:
                # Ancoragem dorsal na borda superior-frontal (+Y_bl, z alto) para pender em -Z_bl
                ancora = Vector((centro.x, max_y, max_z - 0.12 * max(max_z - min_z, 1e-4)))
        elif parte == "sela":
            ancora = Vector((centro.x, centro.y, min_z + 0.25 * max(max_z - min_z, 1e-4)))
        else:
            ancora = centro
        for v in verts:
            v.co -= ancora

    # Garante que capa nao sobressaia horizontalmente como prancha (deve pender em -Z_bl)
    if parte == "capa":
        ys_pos = [v.co.y for v in verts]
        zs_pos = [v.co.z for v in verts]
        span_y = max(ys_pos) - min(ys_pos)
        span_z = max(zs_pos) - min(zs_pos)
        if span_y > span_z * 1.5 and span_y > 0.15:
            rot_x = Matrix.Rotation(-math.pi * 0.5, 4, "X")
            for v in verts:
                v.co = rot_x @ v.co
        # Garante que o topo da capa fique proximo a Z=0 e o tecido penda para -Z_bl
        z_topo = max(v.co.z for v in verts)
        if z_topo > 0.15:
            shift_z = 0.08 - z_topo
            for v in verts:
                v.co.z += shift_z

    obj.data.update()
    obj.location = Vector((0.0, 0.0, 0.0))
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = Vector((1.0, 1.0, 1.0))
    _aplicar_transformes(obj)
