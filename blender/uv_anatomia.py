"""Regiões para análise de ilhas UV com rigs de 16 e 56 ossos."""

import math

_VG_HEAD = frozenset({"Head", "Neck"})
_VG_TORSO = frozenset({
    "UpperTorso", "LowerTorso", "Spine", "Spine1", "Spine2",
    "Chest", "UpperChest", "Hips", "Shoulder.L", "Shoulder.R",
})
_VG_LIMBS = frozenset({
    "UpperArm.L", "UpperArm.R", "LowerArm.L", "LowerArm.R", "Hand.L", "Hand.R",
    "UpperLeg.L", "UpperLeg.R", "LowerLeg.L", "LowerLeg.R", "Foot.L", "Foot.R", "Toe.L", "Toe.R",
    "LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm", "LeftHand", "RightHand",
    "LeftUpperLeg", "RightUpperLeg", "LeftLowerLeg", "RightLowerLeg", "LeftFoot", "RightFoot",
})


def categoria(nome: str) -> str:
    if nome in {"Hand.L", "Hand.R", "LeftHand", "RightHand"} or nome.startswith(
        ("Index", "Thumb", "Middle", "Little", "Ring")
    ) and nome.endswith((".L", ".R")) and nome[-3:-2] in {"1", "2", "3"}:
        return "hands"
    if nome in _VG_HEAD:
        return "head"
    if nome in _VG_TORSO:
        return "torso"
    return "limbs" if nome in _VG_LIMBS else "other"


def _classificar_faces_por_vg(obj) -> tuple[dict[int, str], set[int], set[int]]:
    mesh = obj.data
    vg_cat = {vg.index: categoria(vg.name) for vg in obj.vertex_groups}
    v_dom: dict[int, tuple[str, float]] = {}
    for v in mesh.vertices:
        acc = {"head": 0.0, "torso": 0.0, "limbs": 0.0, "hands": 0.0, "other": 0.0}
        for g in v.groups:
            acc[vg_cat.get(g.group, "other")] += float(g.weight)
        best_c = max(acc, key=lambda k: acc[k])
        v_dom[v.index] = (best_c, acc[best_c])
    cat_face: dict[int, str] = {}
    head_faces, limb_faces = set(), set()
    for p in mesh.polygons:
        acc = {"head": 0.0, "torso": 0.0, "limbs": 0.0, "hands": 0.0, "other": 0.0}
        for vi in p.vertices:
            c, w = v_dom.get(vi, ("other", 0.0))
            acc[c] += w if w > 0.0 else 0.01
        dom = max(acc, key=lambda k: acc[k])
        cat_face[p.index] = dom
        if dom == "head":
            head_faces.add(p.index)
        elif dom in ("limbs", "hands"):
            limb_faces.add(p.index)
    return cat_face, head_faces, limb_faces


def _corrigir_pincas_triangulares(mesh, layer):
    """Separa só triângulos muito comprimidos, antes do empacotamento com rollback."""
    from statistics import median
    if __package__:
        from . import postprocess_uv_boost as _uvb
    else:
        import postprocess_uv_boost as _uvb

    uv = mesh.uv_layers[layer].data
    razoes = {}
    for f in mesh.polygons:
        if f.loop_total != 3 or f.area <= 1.e-10:
            continue
        a, b, c = (uv[i].uv for i in f.loop_indices)
        razoes[f.index] = _uvb._area_tri_2d(a, b, c)/f.area
    if not razoes:
        return 0
    alvo = median(razoes.values())
    if alvo <= 0:
        return 0
    total = 0
    for i, valor in razoes.items():
        if alvo/12. <= valor <= alvo*12.:
            continue
        f = mesh.polygons[i]
        a, b, c = (mesh.vertices[v].co for v in f.vertices)
        x = (b-a).normalized()
        y = f.normal.cross(x).normalized()
        fator = math.sqrt(alvo)
        for j, p in zip(f.loop_indices, (a, b, c), strict=True):
            uv[j].uv = (2.+(p-a).dot(x)*fator, 2.+(p-a).dot(y)*fator)
        total += 1
    return total
