"""Ajuste de suporte corporal em ações procedurais com canais esparsos."""

import importlib
import math
import bpy
from mathutils import Quaternion, Vector


def resolver_queda(mesh, rig, unidade, giro, *, detalhado=False):
    np = importlib.import_module("numpy")
    sc = bpy.context.scene
    ad = rig.animation_data
    if ad.action:
        raise ValueError("ação já ativa")
    original = ad.use_nla, sc.frame_current
    bones = rig.pose.bones
    orig = {p.name: p.matrix_basis.copy() for p in bones}
    r = "LowerTorso" in bones
    raiz = bones["LowerTorso" if r else "Hips"]
    ombro = "UpperTorso" if r else "Chest"
    eixo = Vector((0.965926, 0.258819, 0))
    eixo2 = Vector((-0.258819, 0.965926, 0))
    nomes = [g.name for g in mesh.vertex_groups]
    dom = np.array([nomes[max(v.groups, key=lambda a: a.weight).group] for v in mesh.data.vertices])

    def lados(s, rr):
        return ["Left" + rr, "Right" + rr] if r else [s + ".L", s + ".R"]

    def grupo(labels):
        idx = np.flatnonzero(np.isin(dom, labels))
        if not idx.size:
            raise ValueError("região corporal vazia")
        return idx

    maos = lados("Hand", "Hand")
    bracos = lados("UpperArm", "UpperArm")
    pernas = lados("UpperLeg", "UpperLeg")
    canelas = lados("LowerLeg", "LowerLeg")
    pes = lados("Foot", "Foot")
    setores = [grupo(["Head", "Jaw", "Neck"]), grupo([ombro, "Spine", "Hips", "LowerTorso"])]
    setores += [grupo([a, b]) for a, b in zip(pernas, canelas)]
    setores += [grupo([f, "Toe." + s]) for f, s in zip(pes, "LR")]
    for h, s in zip(maos, "LR"):
        ns = [n for n in nomes if n.endswith("." + s) and n.startswith(("Index", "Thumb", "Middle", "Little", "Ring"))]
        setores.append(grupo([h, *ns, h.replace("Hand", "LowerArm")]))
    # Genuflexão residual em um lado, mão de apoio e ponta das botas.
    # Rotação global aplicada na base de cada osso sem mudar seu comprimento.
    ajuste = [raiz.name, "UpperTorso" if r else "Spine", "Head", *pernas, *canelas, *bracos]
    if not r:
        ajuste.append("Neck")
    maximos = np.array([10, 15, 27, 14, 14, 18, 18, 31, 31] + ([] if r else [16]), float)
    if not r:
        maximos[1] = maximos[-1] = 0.001
    if detalhado:
        if r:
            raise ValueError("queda detalhada exige coluna segmentada")
        ajuste.append("Chest")
        maximos = np.append(maximos, 0.001)
    rot = rig.matrix_world.to_quaternion()
    inv = rig.matrix_world.to_3x3().inverted_safe()
    if raiz.parent:
        assert raiz.parent.name in ("Root", "HumanoidRootPart", "RootPart", "root"), raiz.parent.name

    def amostrar():
        bpy.context.view_layer.update()
        obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        x = np.empty((len(obj.data.vertices), 3), np.float32)
        obj.data.vertices.foreach_get("co", x.ravel())
        m = np.array(obj.matrix_world[2])
        return (x @ m[:3] + m[3]) * unidade * 1000

    def distancias():
        z = amostrar()
        return np.array([z[idx].min() for idx in setores] + [z.min()])

    acao = bpy.data.actions["death"]
    ad.use_nla = False
    ad.action = acao
    ad.action_slot = acao.slots[0]
    ini, fim = map(round, acao.frame_range)
    if fim - ini != 30:
        raise ValueError("queda fora da duração suportada")
    sc.frame_set(fim)
    diff = rig.matrix_world @ bones["Head"].head - rig.matrix_world @ raiz.head
    if diff.y < 0:
        eixo = -eixo
        eixo2 = -eixo2
    prev = None
    amostras = {}
    for f in range(ini, fim + 1):
        sc.frame_set(f)
        if detalhado:
            # Repartir o impacto entre pelve e tronco, evitando dobrar o colar.
            t = max(0.0, min(1.0, (f - ini - 7) / 7))
            for nome in ("Spine", "Chest"):
                p = bones[nome]
                p.rotation_quaternion = p.rotation_quaternion.slerp(Quaternion(), 0.5 * t * t * (3 - 2 * t))
            bpy.context.view_layer.update()
        amostras[f] = (
            {p.name: p.matrix_basis.copy() for p in bones},
            {a: rot @ bones[a].matrix.to_quaternion() for a in ajuste},
        )
    ad.action = None
    dados = {}
    novas = {}
    # De trás para frente. Evitar saltos entre mínimos vizinhos.
    for f in reversed(amostras):
        bases, mat = amostras[f]
        for p in bones:
            p.matrix_basis = bases[p.name]
        bpy.context.view_layer.update()
        bruto = distancias()
        transicao = (f - ini - 17.0) / 7 if detalhado else (f - ini - 16.0) / 4
        x = min(1.0, max(0.0, transicao))
        peso = x * x * (3.0 - 2 * x)
        if not r and f - ini <= 17:
            peso = 0.0
        roll = math.radians(giro * peso)

        def aplicar(v, mat=mat, roll=roll, bases=bases):
            for nome, angulo in zip(ajuste, v):
                p = bones[nome]
                m = mat[nome]
                g = Quaternion(eixo, math.radians(float(angulo)))
                if nome == "Head":
                    g = Quaternion(eixo2, roll) @ g
                p.matrix_basis = bases[nome]
                assert p.rotation_mode == "QUATERNION", p.rotation_mode
                p.rotation_quaternion = p.rotation_quaternion @ m.inverted() @ g @ m
            return distancias()

        if prev is None:
            prev = np.zeros(len(ajuste))
        if peso > 0.999:
            v = prev.copy()
            alvos = np.array([2.0, 0.0, 0.0, 6.0, 2.0, 9.0, 3.0, 17.0])

            def custo(v, alvos=alvos, prev=prev):
                z = aplicar(v)
                dif = z[:8] - alvos
                return np.r_[dif - dif.mean(), (z[-1] - z[:8].min()) * 2, v / maximos * 3, (v - prev) * 0.42]

            for _ in range(9):
                e = custo(v)
                J = np.column_stack([(custo(v + h) - e) / 0.12 for h in np.eye(len(v)) * 0.12])
                delta = np.linalg.lstsq(J, -e, rcond=None)[0]
                if np.linalg.norm(delta) < 0.02:
                    break
                v = np.clip(v + 0.80 * np.clip(delta, -9.0, 9.0), -maximos, maximos)
            prev = v
        else:
            v = peso * prev
        z = aplicar(v)
        dz = -float(z[-1])
        if raiz.parent:
            local = (
                raiz.bone.matrix_local.inverted_safe()
                @ raiz.parent.bone.matrix_local
                @ raiz.parent.matrix.inverted_safe()
            )
        else:
            local = raiz.bone.matrix_local.inverted_safe()
        raiz.location += local.to_3x3() @ inv @ Vector((0.0, 0.0, dz / (unidade * 1000)))
        final = distancias()
        if abs(final[-1]) >= 0.1:
            raise ValueError("resíduo de apoio")
        dados[f] = dict(
            medidas=final.tolist(),
            original=bruto.tolist(),
            delta_mm=dz,
            graus=dict(zip(ajuste, v.tolist())),
            giro=giro * peso,
        )
        novas[f] = {a: bones[a].matrix_basis.copy() for a in ajuste}
    ad.action = acao
    ad.action_slot = acao.slots[0]
    anterior = {}
    for f in amostras:
        for nome, base in novas[f].items():
            p = bones[nome]
            p.matrix_basis = base
            q = p.rotation_quaternion
            ref = anterior.get(nome, amostras[f][0][nome].to_quaternion())
            if q.dot(ref) < 0:
                q.negate()
            anterior[nome] = q.copy()
            p.keyframe_insert("rotation_quaternion", frame=f)
            if p == raiz:
                p.keyframe_insert("location", frame=f)
    for fc in acao.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
        if fc.data_path not in {bones[a].path_from_id("rotation_quaternion") for a in ajuste} | {
            raiz.path_from_id("location")
        }:
            continue
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
    for f in amostras:
        sc.frame_set(f)
        if np.max(np.abs(distancias() - dados[f]["medidas"])) >= 0.1:
            raise ValueError("ação divergiu após amostragem")
    ad.action = None
    for p in bones:
        p.matrix_basis = orig[p.name]
    ad.use_nla = original[0]
    sc.frame_set(original[1])
    return dados
