"""Poses de estresse rig-agnosticas e auditoria de grupos orfaos no Blender (P1)."""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Sequence
from typing import Any

if __package__:
    try:
        from .postprocess_deform import _agregar_pico_clipes, _amostrar_malha, _resumir_ratios
    except (ImportError, ModuleNotFoundError):
        _agregar_pico_clipes = _amostrar_malha = _resumir_ratios = None  # type: ignore[assignment]
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    try:
        from postprocess_deform import _agregar_pico_clipes, _amostrar_malha, _resumir_ratios
    except (ImportError, ModuleNotFoundError):
        _agregar_pico_clipes = _amostrar_malha = _resumir_ratios = None  # type: ignore[assignment]

try:
    import bpy
    from mathutils import Matrix

    HAS_BPY = True
except (ImportError, ModuleNotFoundError):
    bpy = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
    HAS_BPY = False

POSES_STRESS_PADRAO: tuple[dict[str, Any], ...] = (
    {
        "nome": "ombros_elevados",
        "rotacoes": (
            (("UpperArm.L", "LeftUpperArm", "Arm.L", "Shoulder.L"), "Y", 80.0),
            (("UpperArm.R", "RightUpperArm", "Arm.R", "Shoulder.R"), "Y", -80.0),
        ),
    },
    {
        "nome": "ombros_frente",
        "rotacoes": (
            (("UpperArm.L", "LeftUpperArm", "Arm.L"), "Z", -70.0),
            (("UpperArm.R", "RightUpperArm", "Arm.R"), "Z", 70.0),
            (("LowerArm.L", "LeftLowerArm", "ForeArm.L"), "Z", -45.0),
            (("LowerArm.R", "RightLowerArm", "ForeArm.R"), "Z", 45.0),
        ),
    },
    {
        "nome": "cotovelos_flex",
        "rotacoes": (
            (("LowerArm.L", "LeftLowerArm", "ForeArm.L"), "Z", -105.0),
            (("LowerArm.R", "RightLowerArm", "ForeArm.R"), "Z", 105.0),
        ),
    },
    {
        "nome": "quadris_flex_abducao",
        "rotacoes": (
            (("UpperLeg.L", "LeftUpperLeg", "Thigh.L"), "X", 75.0),
            (("UpperLeg.R", "RightUpperLeg", "Thigh.R"), "X", -45.0),
        ),
    },
    {
        "nome": "joelhos_flex",
        "rotacoes": (
            (("LowerLeg.L", "LeftLowerLeg", "Shin.L"), "X", -100.0),
            (("LowerLeg.R", "RightLowerLeg", "Shin.R"), "X", -100.0),
        ),
    },
    {
        "nome": "tronco_pescoco",
        "rotacoes": (
            (("Spine", "UpperTorso", "Chest", "LowerTorso"), "Z", 35.0),
            (("Neck", "Head"), "X", 30.0),
        ),
    },
)


def auditar_grupos_orfaos_blender(obj: Any, rig_obj: Any) -> dict[str, Any]:
    """Lista vertex groups em `obj` que nao correspondem a nenhum osso de `rig_obj`."""
    grupos = [vg.name for vg in getattr(obj, "vertex_groups", ())] if obj is not None else []
    ossos = (
        {b.name for b in rig_obj.data.bones}
        if rig_obj is not None and getattr(rig_obj, "data", None) is not None
        else set()
    )
    orfaos = [nome for nome in grupos if nome not in ossos]
    return {"ok": len(orfaos) == 0, "total_grupos": len(grupos), "grupos_orfaos": orfaos}


def _profundidade_osso(pb: Any) -> int:
    prof = 0
    atual = pb.parent
    while atual is not None:
        prof += 1
        atual = atual.parent
    return prof


def _iterar_rotacoes_pose(pose: dict[str, Any]) -> list[tuple[tuple[str, ...], str, float]]:
    bruto = pose.get("rotacoes", ())
    itens: list[tuple[tuple[str, ...], str, float]] = []
    if isinstance(bruto, dict):
        for chave, val in bruto.items():
            cands = (chave,) if isinstance(chave, str) else tuple(str(c) for c in chave)
            itens.append((cands, str(val[0]), float(val[1])))
        return itens
    for item in bruto:
        if isinstance(item, dict):
            cands = tuple(str(c) for c in item.get("ossos", ()))
            itens.append((cands, str(item["eixo"]), float(item["graus"])))
        else:
            cands_raw, eixo, graus = item
            cands = (cands_raw,) if isinstance(cands_raw, str) else tuple(str(c) for c in cands_raw)
            itens.append((cands, str(eixo), float(graus)))
    return itens


def _restaurar_poses(rig_obj: Any, orig_poses: dict[str, tuple[Any, ...]]) -> None:
    for pb in rig_obj.pose.bones:
        if pb.name in orig_poses:
            mode, loc, quat, eul, scl = orig_poses[pb.name]
            pb.rotation_mode = mode
            pb.location = loc.copy()
            pb.rotation_quaternion = quat.copy()
            pb.rotation_euler = eul.copy()
            pb.scale = scl.copy()


def _rotacionar_osso_mundo(rig_obj: Any, pb: Any, eixo: str, graus: float, arm_world: Any, arm_inv: Any) -> None:
    """Rotaciona `pb` em torno de eixo do mundo passando pela cabeca do osso (ignora bone roll)."""
    pb.rotation_mode = "QUATERNION"
    m_mundo = arm_world @ pb.matrix
    cabeca = m_mundo.translation.copy()
    r_mundo = Matrix.Rotation(math.radians(graus), 4, eixo.upper())
    m_novo = Matrix.Translation(cabeca) @ r_mundo @ Matrix.Translation(-cabeca) @ m_mundo
    pb.matrix = arm_inv @ m_novo


def medir_stress_poses(
    obj: Any,
    rig_obj: Any,
    *,
    poses: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Mede esticamento de arestas em poses canonicas de estresse, restaurando rig e modifiers no finally."""
    if not HAS_BPY or _amostrar_malha is None or _resumir_ratios is None or _agregar_pico_clipes is None:
        raise RuntimeError("medir_stress_poses requer Blender (bpy/mathutils)")
    if obj is None or getattr(obj, "type", None) != "MESH" or rig_obj is None or getattr(rig_obj, "pose", None) is None:
        return None
    arm_mods = [m for m in obj.modifiers if m.type == "ARMATURE"]
    poses_lista = tuple(poses) if poses is not None else POSES_STRESS_PADRAO
    if not arm_mods or not poses_lista:
        return None

    orig_vp = [(m, m.show_viewport, m.use_deform_preserve_volume) for m in arm_mods]
    orig_poses = {
        pb.name: (
            pb.rotation_mode,
            pb.location.copy(),
            pb.rotation_quaternion.copy(),
            pb.rotation_euler.copy(),
            pb.scale.copy(),
        )
        for pb in rig_obj.pose.bones
    }
    deps = bpy.context.evaluated_depsgraph_get()
    arm_world = rig_obj.matrix_world.copy()
    arm_inv = arm_world.inverted()

    try:
        for mod in arm_mods:
            mod.show_viewport = False
        deps.update()
        rest_co, edges_validas = _amostrar_malha(obj, deps, com_arestas=True)
        if not edges_validas:
            return None

        for mod in arm_mods:
            mod.show_viewport = True
            mod.use_deform_preserve_volume = False

        poses_res: list[dict[str, Any]] = []
        pose_bones = rig_obj.pose.bones

        for idx_pose, pose in enumerate(poses_lista):
            _restaurar_poses(rig_obj, orig_poses)
            deps.update()
            nome_pose = str(pose.get("nome") or f"pose_{idx_pose}")
            alvos: list[tuple[int, Any, str, float]] = []
            usados: set[str] = set()
            for cands, eixo, graus in _iterar_rotacoes_pose(pose):
                pb = next((pose_bones.get(c) for c in cands if pose_bones.get(c) is not None), None)
                if pb is not None and pb.name not in usados:
                    usados.add(pb.name)
                    alvos.append((_profundidade_osso(pb), pb, eixo, graus))
            alvos.sort(key=lambda item: item[0])

            for _, pb, eixo, graus in alvos:
                _rotacionar_osso_mundo(rig_obj, pb, eixo, graus, arm_world, arm_inv)
                deps.update()

            if not alvos:
                res_pose = _resumir_ratios([])
            else:
                ev, _ = _amostrar_malha(obj, deps)
                ratios = (
                    [math.dist(ev[i], ev[j]) / rest_len for i, j, rest_len in edges_validas]
                    if len(ev) == len(rest_co)
                    else []
                )
                res_pose = _resumir_ratios(ratios)

            poses_res.append({"nome": nome_pose, "ossos_movidos": len(alvos), **res_pose})

        orf = auditar_grupos_orfaos_blender(obj, rig_obj)
        return {
            "fonte": "blender_stress",
            **_agregar_pico_clipes(poses_res),
            "arestas_avaliadas": len(edges_validas),
            "poses": poses_res,
            "grupos_orfaos": orf["grupos_orfaos"],
        }
    finally:
        _restaurar_poses(rig_obj, orig_poses)
        for mod, vp, pv in orig_vp:
            mod.show_viewport = vp
            mod.use_deform_preserve_volume = pv
        bpy.context.evaluated_depsgraph_get().update()
