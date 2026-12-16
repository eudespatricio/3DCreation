"""Blender 5.2, GLB reaberto. Amostragem densa complementar, sem alterar G16."""
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def contatos(pos, faces, grupos):
    """Exclui vizinhos topológicos e vértices coincidentes de costuras UV."""
    pts = pos.tolist()
    tree = BVHTree.FromPolygons(pts, faces, all_triangles=True)
    pares = {}
    for a, b in tree.overlap(tree):
        if b <= a or not set(faces[a]).isdisjoint(faces[b]):
            continue
        if any(np.linalg.norm(pos[i]-pos[j]) < 1e-6 for i in faces[a] for j in faces[b]):
            continue
        chave = "/".join(sorted((grupos[a], grupos[b])))
        pares[chave] = pares.get(chave, 0) + 1
    return pares


def resumo(picos):
    return dict(max=float(picos.max()), p99=float(np.quantile(picos, .99, method="lower")),
                gt2=float((picos > 2).mean()), gt3=float((picos > 3).mean()))


def varrer(glb, unidade):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    scene = bpy.context.scene
    arm, = [o for o in scene.objects if o.type == "ARMATURE"]
    mesh, = [o for o in scene.objects if o.type == "MESH" and o.find_armature() == arm]
    ad = arm.animation_data
    ad.use_nla = False
    ad.action = None
    arm.data.pose_position = "REST"

    def posicoes():
        bpy.context.view_layer.update()
        obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        x = np.empty((len(obj.data.vertices), 3), np.float32)
        obj.data.vertices.foreach_get("co", x.ravel())
        m = np.array(obj.matrix_world)
        return (x @ m[:3, :3].T + m[:3, 3])*unidade

    base = posicoes()
    faces = [tuple(f.vertices) for f in mesh.data.polygons]
    assert all(len(f) == 3 for f in faces)
    nomes = [g.name for g in mesh.vertex_groups]
    dom = np.array([nomes[max(v.groups, key=lambda g:g.weight).group] for v in mesh.data.vertices])
    grupos = [max(sorted(set(dom[list(f)])), key=list(dom[list(f)]).count) for f in faces]
    i, j = np.array([e.vertices[:] for e in mesh.data.edges]).T
    dist = np.linalg.norm(base[i]-base[j], axis=1)
    assert dist.min() > 0
    rep = dict(sha256=hashlib.sha256(glb.read_bytes()).hexdigest(), metros=unidade,
               arestas=len(dist), fps=scene.render.fps, repouso=contatos(base, faces, grupos), clipes={})
    pes, dedos = {}, {}
    for lado, prefixo in (("L", "Left"), ("R", "Right")):
        pes[lado] = np.flatnonzero(np.isin(dom, ["Foot."+lado, "Toe."+lado, prefixo+"Foot"]))
        if "Hand."+lado in nomes:
            for familia in ("Index", "Middle", "Thumb", "Ring", "Little"):
                for k in "123":
                    nome = familia+k+"."+lado
                    ids = np.flatnonzero(dom == nome)
                    if len(ids):
                        dedos[nome] = ids

    arm.data.pose_position = "POSE"
    for acao in bpy.data.actions:
        ad.action = acao
        ad.action_slot = acao.slots[0]
        ini, fim = map(round, acao.frame_range)
        picos = np.zeros_like(dist)
        frames, ant, inicial = [], None, {}
        for q in range(ini, fim+1):
            scene.frame_set(q)
            x = posicoes()
            ratio = np.linalg.norm(x[i]-x[j], axis=1)/dist
            picos = np.maximum(ratio, picos)
            pares = contatos(x, faces, grupos)
            frame = dict(q=q, **resumo(ratio), pares=pares, intersecoes=sum(pares.values()),
                         solo_mm=float(x[:, 2].min()*1000), pes={}, relativo_palma_mm={})
            for lado, ids in pes.items():
                if not len(ids):
                    continue
                sola = ids[x[ids, 2] <= .01]
                comuns = sola[ant[sola, 2] <= .01] if ant is not None else []
                delta = np.linalg.norm(x[comuns,:2]-ant[comuns,:2], axis=1) if len(comuns) else None
                frame["pes"][lado] = dict(min_mm=float(x[ids,2].min()*1000), contato=len(sola),
                                          deriva_mm=float(np.median(delta)*1000) if delta is not None else None)
            for nome, ids in dedos.items():
                p = arm.pose.bones["Hand."+nome[-1]]
                inv = np.array((arm.matrix_world @ p.matrix).inverted())
                local = x[ids] @ inv[:3,:3].T + unidade*inv[:3,3]
                inicial.setdefault(nome, local)
                frame["relativo_palma_mm"][nome] = float(np.linalg.norm(local-inicial[nome], axis=1).max()*1000)
            if ant is not None:
                frame["passo_mm"] = float(np.linalg.norm(x-ant, axis=1).max()*1000)
            frames.append(frame)
            ant = x
        rep["clipes"][acao.name] = dict(**resumo(picos), quadros=frames)
    return rep


if __name__ == "__main__":
    job = json.loads(Path(sys.argv[-1]).read_text())
    for tarefa in job:
        dados = varrer(Path(tarefa["glb"]), tarefa["metros"])
        Path(tarefa["saida"]).write_text(json.dumps(dados, indent=2))
