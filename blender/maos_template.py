"""Experimento opt-in de transferência anatômica. Não redistribui dados do template."""

import hashlib
import json

import bpy
import bmesh
from mathutils import Vector

if __package__:
    from .dedos_contato import anel_unico
else:
    from dedos_contato import anel_unico


def carregar(raiz):
    """Lê só os dois arquivos de dados MPFB avaliados, sem ativar o addon."""
    fonte = raiz / "3dobjs/base.obj"
    pesos = raiz / "rigs/standard/weights.default.json"
    a, b = fonte.read_bytes(), pesos.read_bytes()
    if (
        hashlib.sha256(a).hexdigest() != "8e761e6624b8f54536409135d1636da63b32486a90d4897f84e121d144f6fb4c"
        or hashlib.sha256(b).hexdigest() != "154b866774a8c2b055a8e86419f22a87b76c60440fdcb70bcb78345f00924e89"
    ):
        raise ValueError("base ou pesos fora da calibração")
    v, f, part = [], [], False
    for linha in a.decode().splitlines():
        if linha.startswith("v "):
            v.append(tuple(map(float, linha.split()[1:4])))
        if linha.startswith("g "):
            part = linha.strip() == "g body"
        if part and linha.startswith("f "):
            f.append([int(i.split("/")[0]) - 1 for i in linha.split()[1:]])
    return v, f, json.loads(b)["weights"]


familias = ("Thumb", "Index", "Middle", "Ring", "Little")


def media(vs):
    return sum(vs, Vector()) / len(vs)


def template(dados, q):
    if not 0.12 <= q <= 1.0:
        raise ValueError("redução inválida")
    v, f, w = dados
    ids = {
        i
        for n, g in w.items()
        if n.endswith(".L") and n.startswith(("finger", "wrist", "metacarpal"))
        for i, x in g
        if x > 0.15
    }
    fs = [a for a in f if all(i in ids for i in a)]
    ind = sorted({i for a in fs for i in a})
    ix = {j: i for i, j in enumerate(ind)}
    mesh = bpy.data.meshes.new("base")
    mesh.from_pydata([v[i] for i in ind], [], [[ix[i] for i in face] for face in fs])
    ob = bpy.data.objects.new("base", mesh)
    bpy.context.collection.objects.link(ob)
    centra = {}
    for k, fn in enumerate(familias, 1):
        for m in (1, 2, 3):
            nm = fn + str(m)
            gr = ob.vertex_groups.new(name=nm)
            c = []
            for i, val in w[f"finger{k}-{m}.L"]:
                if i not in ix:
                    continue
                gr.add([ix[i]], val, "REPLACE")
                if val > 0.4:
                    c.append(Vector(v[i]))
            centra[nm] = media(c)
    mod = ob.modifiers.new("reduzir", "DECIMATE")
    mod.ratio = q
    mod.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.verts.index_update()
    border = [a for a in bm.verts if a.is_boundary]
    orig = media([a.co for a in border])
    u = (centra["Middle3"] - orig).normalized()
    vec = centra["Index1"] - centra["Little1"]
    b = (vec - u * vec.dot(u)).normalized()
    c = u.cross(b)

    def proj(p):
        d = p - orig
        return Vector((d.dot(u), d.dot(b), d.dot(c)))

    factor = max(proj(a.co).x for a in bm.verts)
    pt = [proj(a.co) / factor for a in bm.verts]
    tri = [[a.index for a in t.verts] for t in bm.faces]
    wt = [{ob.vertex_groups[g.group].name: g.weight for g in a.groups} for a in ob.data.vertices]
    border = [a.index for a in border]
    bm.free()
    bpy.data.objects.remove(ob, do_unlink=True)
    bones = {}
    for fam in familias:
        a, b1, c1 = [proj(centra[fam + str(i)]) / factor for i in (1, 2, 3)]
        joints = [1.52 * a - 0.52 * b1, (a + b1) * 0.5, (b1 + c1) * 0.5, 1.6 * c1 - 0.6 * b1]
        for i in range(3):
            bones[fam + str(i + 1)] = joints[i : i + 2]
    return pt, tri, wt, border, bones


def adaptar(obj, marcos, dados, q):
    """Aplica após inspeção do operador, em cópia descartável e antes de UV e rig.

    Requer malha sólida no espaço do autorig. Não usar para luvas, punhos ou
    anatomias desconhecidas. Em falha descartar a cópia sem publicar.
    """
    pt, tri, wt, border, bones = template(dados, q)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    if not all(a.is_manifold for a in bm.edges):
        raise ValueError("pulso requer corpo fechado")
    regioes = {}
    marks = {}
    analise = {}
    for lado, s in [("R", 1), ("L", -1)]:
        br = marcos["braco_" + lado]
        p, t = map(Vector, (br["wrist"], br["tip"]))
        comprimento = (t - p).length
        u = (t - p).normalized()
        b = Vector((0, 1, 0))
        b = (b - u * b.dot(u)).normalized()
        c = -u.cross(b) * s
        # Abertura limitada à mão exterior. Preserva a braçadeira.
        apagar = [a for a in bm.verts if (a.co - p).dot(u) > comprimento * 0.02 and (a.co - p).length < comprimento * 1.36]
        bmesh.ops.delete(bm, geom=apagar, context="VERTS")
        eb = [e for e in bm.edges if e.is_boundary]
        bv = set(a for e in eb for a in e.verts)
        if len(eb) != len(bv) or not 6 <= len(eb) <= 64:
            raise ValueError(("contorno", len(eb), len(bv)))
        if not anel_unico([(e.verts[0], e.verts[1]) for e in eb]):
            raise ValueError("contornos desconectados")
        local = media([a.co for a in bv])
        desviomax = max((a.co - local).length for a in bv)
        if (local - p).length > comprimento * 0.25 or desviomax > comprimento * 0.4:
            raise ValueError("anatomia incompatível")

        def to(x, local=local, comprimento=comprimento, u=u, b=b, c=c):
            return local + comprimento * (u * (0.065 + 0.94 * x.x) + b * (1.15 * x.y) + c * (1.17 * x.z))

        novos = [bm.verts.new(to(x)) for x in pt]
        for i in border:
            a = novos[i]
            a.co += u * (0.066 * comprimento - (a.co - local).dot(u))
        for face in tri:
            bm.faces.new([novos[i] for i in face])
        es = [e for e in bm.edges if e.is_boundary]
        ponte = bmesh.ops.bridge_loops(bm, edges=es)
        if not all(e.is_manifold for e in bm.edges):
            raise ValueError("ponte")
        bmesh.ops.triangulate(bm, faces=ponte["faces"])
        for i, a in enumerate(novos):
            ws = {k + "." + lado: val for k, val in wt[i].items() if val > 0.015}
            ws["Hand." + lado] = max(0.0, 1 - sum(ws.values()))
            ws = sorted(((k, v) for k, v in ws.items() if v > 0.002), key=lambda x: -x[1])[:3]
            soma = sum(v for k, v in ws)
            regioes[a] = [(k, v / soma) for k, v in ws]
        for k, ps in bones.items():
            marks[k + "." + lado] = [tuple(to(x)) for x in ps]
        analise[lado] = dict(
            anel=len(bv),
            pulso=len(border),
            raio=desviomax,
            comprimento=comprimento,
            removidos=len(apagar),
            tri=len(tri),
            base=list(local),
        )
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.verts.index_update()
    pesos = {a.index: ws for a, ws in regioes.items()}
    analise["faces"] = len(bm.faces)
    analise["volume"] = bm.calc_volume(signed=True)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return pesos, marks, analise
