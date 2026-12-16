"""Autorig sockets."""

from __future__ import annotations

import sys
import os
import math
from mathutils import Matrix, Vector
if __package__:
    from .autorig_const import (
        _MAT_BL_PARA_GLTF_LINHAS,
        _OSSOS_ASA,
        _OSSOS_PATA,
        _SOCKETS_ALIASES_PARTE,
        _SOCKETS_MAPA,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    from autorig_const import (
        _MAT_BL_PARA_GLTF_LINHAS,
        _OSSOS_ASA,
        _OSSOS_PATA,
        _SOCKETS_ALIASES_PARTE,
        _SOCKETS_MAPA,
    )



def extrair_ancoras(rig_obj) -> dict[str, list[float]]:
    """Extrai cabecas de todos os ossos em coordenadas Y-up (x, z, -y) no espaco do mundo."""
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return {}
    mw = rig_obj.matrix_world
    ancoras: dict[str, list[float]] = {}
    for bone in rig_obj.data.bones:
        p = mw @ bone.head_local
        ancoras[bone.name] = [round(float(p.x), 5), round(float(p.z), 5), round(float(-p.y), 5)]
    return ancoras


def _delta_ombro_humanoide(
    nome_socket: str, osso, mesh_obj, verts_mesh: list[Vector], s_rig: float
) -> Vector:
    """Ancora socket Shoulder.L/R sobre a curva do deltoide."""
    delta_bl = (osso.tail_local - osso.head_local) * 0.68 + Vector((0.0, 0.0, 0.030 * s_rig))
    anchor_bl = osso.head_local + delta_bl
    if anchor_bl.z < osso.head_local.z + 0.02 * s_rig:
        delta_bl.z += (osso.head_local.z + 0.02 * s_rig) - anchor_bl.z
        anchor_bl = osso.head_local + delta_bl
    if not verts_mesh:
        return delta_bl

    lado = "L" if nome_socket == "Shoulder.L" else "R"
    deltoid_verts: list[Vector] = []
    if mesh_obj is not None and getattr(mesh_obj, "vertex_groups", None):
        vg_ids = {
            vg.index
            for vg in mesh_obj.vertex_groups
            if vg.name in (nome_socket, f"UpperArm.{lado}", osso.name)
        }
        if vg_ids:
            for v in mesh_obj.data.vertices:
                if (
                    abs(v.co.x - anchor_bl.x) <= 0.10 * s_rig
                    and abs(v.co.y - anchor_bl.y) <= 0.12 * s_rig
                    and osso.tail_local.z - 0.10 * s_rig <= v.co.z <= osso.tail_local.z + 0.16 * s_rig
                    and any(g.group in vg_ids and g.weight > 0.15 for g in v.groups)
                ):
                    deltoid_verts.append(v.co)
    if not deltoid_verts:
        deltoid_verts = [
            v
            for v in verts_mesh
            if abs(v.x - anchor_bl.x) <= 0.08 * s_rig
            and abs(v.y - anchor_bl.y) <= 0.10 * s_rig
            and osso.tail_local.z - 0.08 * s_rig <= v.z <= osso.tail_local.z + 0.14 * s_rig
        ]
    if deltoid_verts:
        max_z_sh = max(v.z for v in deltoid_verts)
        target_z = min(
            osso.tail_local.z + 0.12 * s_rig,
            max(osso.tail_local.z + 0.035 * s_rig, max_z_sh - 0.032 * s_rig),
        )
        delta_bl.z += target_z - anchor_bl.z
    return delta_bl


def extrair_sockets(
    rig_obj,
    mesh_obj=None,
    solicitados: list[str] | tuple[str, ...] | None = None,
) -> list[dict]:
    """Extrai sockets locais em coordenadas glTF (+Y Up, -Z Frente, det=+1) para manifest@5."""
    if rig_obj is None or getattr(rig_obj, "type", None) != "ARMATURE":
        return []
    ossos = rig_obj.data.bones
    e_criatura = any(
        b.name in _OSSOS_ASA or b.name in _OSSOS_PATA or b.name == "MountSeat" for b in ossos
    )
    zs_rig = [z for b in ossos for z in (b.head_local.z, b.tail_local.z)]
    rig_height_z = (max(zs_rig) - min(zs_rig)) if zs_rig else 0.0
    s_rig = max(rig_height_z / 1.75, 1.0)

    if solicitados:
        ordem: list[str] = []
        for s in solicitados:
            chave = _SOCKETS_ALIASES_PARTE.get(str(s), str(s))
            if chave in _SOCKETS_MAPA and chave not in ordem:
                ordem.append(chave)
        if "Back" in ordem and not e_criatura and "Cape" in ossos and "Cape" not in ordem:
            ordem.insert(ordem.index("Back") + 1, "Cape")
    else:
        ordem = ["Hand.R", "Hand.L", "Back"]
        if not e_criatura and "Cape" in ossos:
            ordem.append("Cape")
        ordem.extend(["Head", "Shoulder.L", "Shoulder.R"])
        if e_criatura or "MountSeat" in ossos:
            ordem.append("MountSeat")

    verts_mesh: list[Vector] = []
    if mesh_obj is not None and getattr(mesh_obj, "type", None) == "MESH":
        verts_mesh = [v.co.copy() for v in mesh_obj.data.vertices]

    mat_bl_gltf = Matrix(_MAT_BL_PARA_GLTF_LINHAS)
    eh_r15 = ("HumanoidRootPart" in ossos) and ("RightHand" in ossos)
    saida: list[dict] = []
    for nome_socket in ordem:
        candidatos = _SOCKETS_MAPA.get(nome_socket, (nome_socket,))
        osso = next((ossos[c] for c in candidatos if c in ossos), None)
        if osso is None:
            continue

        if eh_r15:
            # rbx_r15_rig.py posiciona attachments em Y-up studs sobre MeshParts alinhadas ao mundo;
            # emitir rotacao identidade e delta Y-up relativo ao ponto padrao da parte.
            if nome_socket == "Hand.R":
                vetor_mao = osso.tail_local - osso.head_local
                escala_mao = max(vetor_mao.length, 0.05) / 0.10
                pos_out = [
                    -0.004 * escala_mao,
                    0.20 * vetor_mao.length,
                    -0.015 * escala_mao,
                ]
            elif nome_socket == "Hand.L":
                vetor_mao = osso.tail_local - osso.head_local
                escala_mao = max(vetor_mao.length, 0.05) / 0.10
                pos_out = [
                    0.003 * escala_mao,
                    0.20 * vetor_mao.length,
                    -0.014 * escala_mao,
                ]
            elif nome_socket in ("Back", "Cape"):
                pos_out = [0.0, 0.0, 0.02 * s_rig]
            else:
                pos_out = [0.0, 0.0, 0.0]
            saida.append(
                {
                    "nome": nome_socket,
                    "osso": osso.name,
                    "posicao_local": [round(float(c), 5) for c in pos_out],
                    "rotacao_quat_wxyz": [1.0, 0.0, 0.0, 0.0],
                    "frente_local": [0.0, 0.0, -1.0],
                }
            )
            continue

        m_bone_3x3 = osso.matrix_local.to_3x3().normalized()
        r_gltf = (mat_bl_gltf @ m_bone_3x3).to_quaternion().normalized().to_matrix()
        r_socket = r_gltf.inverted()
        quat = r_socket.to_quaternion().normalized()
        if quat.w < 0.0:
            quat = -quat

        delta_bl = Vector((0.0, 0.0, 0.0))
        if nome_socket == "Hand.R":
            vetor_mao = osso.tail_local - osso.head_local
            tem_dedos_r = "Thumb1.R" in ossos
            fator_r = 0.84 if tem_dedos_r else 0.42
            comp_ref_r = vetor_mao.length * (2.0 if tem_dedos_r else 1.0)
            escala_mao = max(comp_ref_r, 0.05) / 0.10
            delta_bl = vetor_mao * fator_r + (
                m_bone_3x3 @ Vector((-0.004 * escala_mao, 0.0, 0.015 * escala_mao))
            )
        elif nome_socket == "Hand.L":
            vetor_mao = osso.tail_local - osso.head_local
            tem_dedos_l = "Thumb1.L" in ossos
            fator_l = 0.76 if tem_dedos_l else 0.38
            comp_ref_l = vetor_mao.length * (2.0 if tem_dedos_l else 1.0)
            escala_mao = max(comp_ref_l, 0.05) / 0.10
            delta_bl = vetor_mao * fator_l + (
                m_bone_3x3 @ Vector((0.003 * escala_mao, 0.0, 0.014 * escala_mao))
            )
        elif nome_socket == "Back":
            meio_osso = (osso.head_local + osso.tail_local) * 0.5
            dorsal_y = -0.14 * s_rig
            if verts_mesh:
                faixa_z = [
                    v for v in verts_mesh
                    if abs(v.z - meio_osso.z) <= max(0.14 * s_rig, osso.length * 0.9) and abs(v.x) <= 0.18 * s_rig
                ]
                if faixa_z:
                    min_y = min(v.y for v in faixa_z)
                    if e_criatura:
                        max_z_dorso = max(v.z for v in faixa_z)
                        delta_bl = Vector((0.0, 0.0, max(0.06 * s_rig, max_z_dorso - meio_osso.z + 0.02 * s_rig)))
                    else:
                        dorsal_y = min(-0.08 * s_rig, min_y - meio_osso.y - 0.02 * s_rig)
                        delta_bl = (osso.tail_local - osso.head_local) * 0.5 + Vector((0.0, dorsal_y, 0.0))
                else:
                    delta_bl = (osso.tail_local - osso.head_local) * 0.5 + Vector((0.0, dorsal_y, 0.0))
            else:
                delta_bl = (osso.tail_local - osso.head_local) * 0.5 + Vector((0.0, dorsal_y, 0.0))
        elif nome_socket == "Cape" and not e_criatura:
            base_delta = (
                Vector((0.0, 0.0, 0.0))
                if osso.name == "Cape"
                else (osso.tail_local - osso.head_local) * 0.85
            )
            collar_pt = osso.head_local + base_delta
            head_y = float(collar_pt.y)
            collar_z = float(collar_pt.z)
            dorsal_y = -0.025 * s_rig if osso.name == "Cape" else -0.14 * s_rig
            if verts_mesh:
                faixa_collar = [
                    v
                    for v in verts_mesh
                    if abs(v.z - collar_z) <= 0.08 * s_rig and abs(v.x) <= 0.16 * s_rig
                ]
                if faixa_collar:
                    min_y_collar = min(v.y for v in faixa_collar)
                    dorsal_y = min(-0.025 * s_rig, min_y_collar - head_y - 0.015 * s_rig)
            delta_bl = base_delta + Vector((0.0, dorsal_y, 0.0))
        elif nome_socket == "Head" and not e_criatura:
            delta_bl = (osso.tail_local - osso.head_local) * 0.65
        elif nome_socket in ("Shoulder.L", "Shoulder.R") and not e_criatura:
            delta_bl = _delta_ombro_humanoide(nome_socket, osso, mesh_obj, verts_mesh, s_rig)
            ang_y = math.radians(90.0 if nome_socket == "Shoulder.L" else -90.0)
            r_socket = (r_socket @ Matrix.Rotation(ang_y, 3, "Y")).normalized()
            quat = r_socket.to_quaternion().normalized()
            if quat.w < 0.0:
                quat = -quat

        pos_local_bl = m_bone_3x3.inverted() @ delta_bl
        saida.append(
            {
                "nome": nome_socket,
                "osso": osso.name,
                "posicao_local": [round(float(pos_local_bl.x), 5), round(float(pos_local_bl.y), 5), round(float(pos_local_bl.z), 5)],
                "rotacao_quat_wxyz": [round(float(quat.w), 6), round(float(quat.x), 6), round(float(quat.y), 6), round(float(quat.z), 6)],
                "frente_local": [0.0, 0.0, -1.0],
            }
        )
    return saida
