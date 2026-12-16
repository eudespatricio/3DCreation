"""Prova por reimportação de GLB AA. Job JSON com glb e out, sem mudar os clipes."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_preview import camera, configurar_render, luzes  # noqa: E402
from varrer_movimento import contatos  # noqa: E402


def medir(tarefa):
    glb, out = Path(tarefa["glb"]), Path(tarefa["out"])
    out.mkdir()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    scene = bpy.context.scene
    (arm,) = [o for o in scene.objects if o.type == "ARMATURE"]
    (corpo,) = [o for o in scene.objects if o.type == "MESH" and o.find_armature() == arm]
    ad = arm.animation_data
    ad.use_nla = False
    ad.action = None
    arm.data.pose_position = "REST"
    nomes = [g.name for g in corpo.vertex_groups]
    ws = [{nomes[g.group]: g.weight for g in v.groups if g.weight > 0} for v in corpo.data.vertices]
    dom = np.array([max(w, key=w.get) for w in ws])
    faces = [tuple(f.vertices) for f in corpo.data.polygons]
    grupos = [max(sorted(set(dom[list(f)])), key=list(dom[list(f)]).count) for f in faces]
    result = {"sha256": hashlib.sha256(glb.read_bytes()).hexdigest(), "poses": {}}
    dedos = {}
    for lado in "LR":
        for familia in ("Thumb", "Index", "Middle", "Ring", "Little"):
            for i in "123":
                nome = familia + i + "." + lado
                familia_osso = {nome, *(b.name for b in arm.data.bones[nome].children_recursive)}
                dedos[nome] = dict(
                    diretos=sum(nome in w for w in ws),
                    dominantes=int((dom == nome).sum()),
                    cadeia=sum(not familia_osso.isdisjoint(w) for w in ws),
                )
    result["falanges"] = dedos
    scene.cycles.device = "CPU"
    scene.cycles.denoising_use_gpu = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 3
    luzes(Vector((0, 0, 1)), 1.0)
    ref = {}
    for label, acao in (("aberta", None), ("relaxada", "idle"), ("conjuracao", "cast")):
        if acao:
            arm.data.pose_position = "POSE"
            ad.action = bpy.data.actions[acao]
            ad.action_slot = ad.action.slots[0]
            scene.frame_set(round(sum(ad.action.frame_range) * 0.5))
        bpy.context.view_layer.update()
        obj = corpo.evaluated_get(bpy.context.evaluated_depsgraph_get())
        x = np.array([obj.matrix_world @ v.co for v in obj.data.vertices])
        col = contatos(x, faces, grupos)
        r = dict(
            clipe=acao,
            frame=scene.frame_current if acao else None,
            pares={k: q for k, q in col.items() if any(n in k.split("/") for n in dedos)},
        )
        result["poses"][label] = r
        for lado in "LR":
            p = arm.pose.bones["Hand." + lado]
            mao = arm.matrix_world @ p.matrix
            inv = np.array(mao.inverted())
            local = x @ inv[:3, :3].T + inv[:3, 3]
            inicial = ref.setdefault(lado, local)
            r[lado] = {}
            for nome in dedos:
                ids = np.flatnonzero(dom == nome)
                if nome.endswith(lado) and len(ids):
                    delta = np.linalg.norm(local[ids] - inicial[ids], axis=1)
                    r[lado][nome] = dict(pico_mm=float(1000 * delta.max()), mediana_mm=float(1000 * np.median(delta)))
            alvo = x[np.isin(dom, ["Hand." + lado] + [n for n in dedos if n.endswith(lado)])]
            centro = Vector((alvo.max(axis=0) + alvo.min(axis=0)) * 0.5)
            base = Vector((1 if lado == "R" else -1, 0.24, 0.14))
            origem = arm.matrix_world @ arm.data.bones[p.name].matrix_local
            direcao = (mao @ origem.inverted()).to_3x3() @ base
            configurar_render(str(out / (label + lado + ".png")), 480, 8)
            camera(centro, 1.0, direcao, 0.264)
            assert scene.cycles.device == "CPU"
            bpy.ops.render.render(write_still=True)
    (out / "dados.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    for tarefa in json.loads(Path(sys.argv[-1]).read_text()):
        medir(tarefa)
