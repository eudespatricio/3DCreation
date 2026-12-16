"""Apoio vertical opt-in do piloto, em espaço mundial, após FK e antes do export."""

from __future__ import annotations

import math
from array import array


def compensacoes(nome, pisos, altura):
    """A caminhada mantém apoio. A corrida preserva uma fase aérea.

    Não interpola ou troca rotações, nem impõe um deslocamento horizontal de jogo.
    """
    if nome not in {"idle", "walk", "run", "attack", "slash_combo", "cast", "block", "death"}:
        raise ValueError("clipe sem regra de apoio")
    if not pisos or not math.isfinite(altura) or altura <= 0:
        raise ValueError("amostra vazia ou altura inválida")
    if not all(math.isfinite(v) and abs(v) < 0.12 * altura for v in pisos):
        raise ValueError("distância do solo fora do estudo")
    if nome == "run":
        # A fase aérea começa depois do primeiro terço da excursão vertical.
        limiar = min(pisos) + (max(pisos) - min(pisos)) / 3
        return [-min(z, limiar) for z in pisos]
    return [-z for z in pisos]


def apoiar(obj, rig, acoes):
    import bpy
    from mathutils import Vector

    cena = bpy.context.scene
    ad = rig.animation_data
    raiz = rig.pose.bones.get("Hips") or rig.pose.bones.get("LowerTorso")
    anterior = ad.action, ad.use_nla, cena.frame_current
    orig = {p.name: p.matrix_basis.copy() for p in rig.pose.bones}
    if ad.action is not None or not raiz:
        raise ValueError("esperado rig em repouso sem ação ativa")
    altura = obj.dimensions.z
    refs = {}
    try:
        ad.use_nla = False
        for acao in acoes:
            ad.action = acao
            ad.action_slot = acao.slots[0]
            inicio, fim = map(round, acao.frame_range)
            pisos, locais = [], []
            frames = range(inicio, fim + 1)
            for frame in frames:
                cena.frame_set(frame)
                aval = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
                pisos.append(_altura_minima(aval))
                locais.append(raiz.location.copy())
            deltas = compensacoes(acao.name, pisos, altura)
            refs[acao.name] = dict(pisos=pisos, deltas=deltas)
            mov = raiz.bone.matrix_local.to_3x3().inverted_safe() @ rig.matrix_world.to_3x3().inverted_safe()
            for frame, loc, dz in zip(frames, locais, deltas, strict=True):
                raiz.location = loc + mov @ Vector((0.0, 0.0, dz))
                raiz.keyframe_insert("location", frame=frame)
            for fc in acao.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
                if fc.data_path == raiz.path_from_id("location"):
                    for k in fc.keyframe_points:
                        k.interpolation = "LINEAR"
            ad.action = None
            for pb in rig.pose.bones:
                pb.matrix_basis = orig[pb.name]
    finally:
        ad.action, ad.use_nla = anterior[:2]
        for pb in rig.pose.bones:
            pb.matrix_basis = orig[pb.name]
        cena.frame_set(anterior[2])
    return refs


def _altura_minima(obj):
    """Amostra a coordenada vertical em espaço mundial sem dependências extras."""
    co = array("f", [0.0]) * (3 * len(obj.data.vertices))
    obj.data.vertices.foreach_get("co", co)
    a, b, c, d = obj.matrix_world[2]
    pontos = iter(co)
    return min(a * x + b * y + c * z + d for x, y, z in zip(pontos, pontos, pontos, strict=True))
