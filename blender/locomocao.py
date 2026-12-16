"""Compensação cíclica no plano de apoio por mínimos quadrados em espaço mundial."""

import importlib


def ajustar(n, amostras, altura):
    """Minimiza o resíduo com velocidade longitudinal constante e retorno suave.

    n é o número de intervalos. O deslocamento do último quadro fecha no primeiro.
    Cada pé participa separadamente inclusive quando há apoio duplo.
    """
    np = importlib.import_module("numpy")

    if n < 4 or len(amostras) < 4:
        return None
    i = np.eye(n)
    d = i - np.roll(i, 1, axis=0)
    dd = d - np.roll(d, 1, axis=0)
    v = np.array([delta for _, delta in amostras])
    alvo = v.mean(axis=0)
    alvo[0] = 0
    a = np.vstack(([d[f % n] for f, _ in amostras], 0.4 * dd, 0.24 * i))
    b = np.vstack((alvo - v, np.zeros((2 * n, 2))))
    x = np.linalg.lstsq(a, b, rcond=None)[0]
    limite = 0.047 * altura
    x *= limite / max(limite, np.linalg.norm(x, axis=1).max())
    return np.vstack((x, x[0])), -float(alvo[1])


def estabilizar(mesh, rig, acao, unidade):
    import bpy
    from mathutils import Vector

    np = importlib.import_module("numpy")
    cena = bpy.context.scene
    ad = rig.animation_data
    raiz = rig.pose.bones.get("Hips") or rig.pose.bones.get("LowerTorso")
    orig = {p.name: p.matrix_basis.copy() for p in rig.pose.bones}
    anterior = ad.use_nla, cena.frame_current
    h = mesh.dimensions.z
    nomes = [g.name for g in mesh.vertex_groups]
    dom = np.array([nomes[max(v.groups, key=lambda g: g.weight).group] for v in mesh.data.vertices])
    pes = [
        np.flatnonzero(np.isin(dom, ["Foot." + s, "Toe." + s, a + "Foot"])) for s, a in (("L", "Left"), ("R", "Right"))
    ]
    if not all(len(ids) for ids in pes):
        return {"motivo": "sem vértices dominantes nos dois pés"}
    try:
        ad.use_nla = False
        ad.action = acao
        ad.action_slot = acao.slots[0]
        ini, fim = map(round, acao.frame_range)
        amostras, bases = [], []
        antes = None
        for f in range(ini, fim + 1):
            cena.frame_set(f)
            obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
            x = np.empty((len(obj.data.vertices), 3), np.float32)
            obj.data.vertices.foreach_get("co", x.ravel())
            mat = np.array(obj.matrix_world)
            x = x @ mat[:3, :3].T + mat[:3, 3]
            if antes is not None:
                for ids in pes:
                    j = ids[(x[ids, 2] <= 0.01 / unidade) & (antes[ids, 2] <= 0.01 / unidade)]
                    if len(j):
                        amostras.append((f - ini, np.median(x[j, :2] - antes[j, :2], axis=0)))
            antes = x
            local = raiz.bone.matrix_local.inverted_safe()
            if raiz.parent:
                local = local @ raiz.parent.bone.matrix_local @ raiz.parent.matrix.inverted_safe()
            bases.append((raiz.location.copy(), local.to_3x3() @ rig.matrix_world.to_3x3().inverted_safe()))
        solucao = ajustar(fim - ini, amostras, h)
        if solucao is None:
            return {"motivo": "apoio insuficiente"}
        ajustes, passo = solucao
        for f, ((loc, inv), (dx, dy)) in enumerate(zip(bases, ajustes, strict=True), ini):
            raiz.location = loc + inv @ Vector((dx, dy, 0))
            raiz.keyframe_insert("location", frame=f)
        for fc in acao.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
            if fc.data_path == raiz.path_from_id("location"):
                for k in fc.keyframe_points:
                    k.interpolation = "LINEAR"
        return {"apoios": len(amostras), "velocidade_m_s": passo * unidade * cena.render.fps}
    finally:
        ad.action = None
        ad.use_nla = anterior[0]
        for p in rig.pose.bones:
            p.matrix_basis = orig[p.name]
        cena.frame_set(anterior[1])
