"""Blender em background. Entrada por arquivo JSON, saída em pasta privada."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_preview import bbox_objetos, camera, configurar_render, limpar, luzes  # noqa: E402


def intersecoes(pts, faces):
    tree = BVHTree.FromPolygons(pts, faces, all_triangles=True)
    return sum(a < b and not set(faces[a]).intersection(faces[b])
               and not {tuple(pts[i]) for i in faces[a]}.intersection(tuple(pts[i]) for i in faces[b])
               for a, b in tree.overlap(tree))


def inspecionar(job):
    limpar()
    dst = Path(job["out"])
    dst.mkdir(parents=True, exist_ok=True)
    def digest(p):
        with Path(p).open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    indice = {"glb": digest(job["glb"])}
    bpy.ops.import_scene.gltf(filepath=job["glb"])
    scene = bpy.context.scene
    arm, = [o for o in scene.objects if o.type == "ARMATURE"]
    mesh, = [o for o in scene.objects if o.type == "MESH" and o.modifiers.get("Armature")]
    ad = arm.animation_data
    ad.use_nla = False
    ad.action = None
    arm.data.pose_position = "REST"
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 4

    def positions():
        bpy.context.view_layer.update()
        o = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        ps = np.empty((len(o.data.vertices), 3), dtype=np.float32)
        o.data.vertices.foreach_get("co", ps.ravel())
        m = np.array(o.matrix_world)
        return ps @ m[:3, :3].T + m[:3, 3]

    rest = positions()
    lo, hi = bbox_objetos()
    center = (lo+hi)/2
    rad = (hi-lo).length/2
    h = hi.z-lo.z
    span = max(h, 1.25*(hi.x-lo.x))*1.17
    luzes(center, rad)
    faces = [tuple(f.vertices) for f in mesh.data.polygons]
    names = [g.name for g in mesh.vertex_groups]
    weights = [{names[g.group]: g.weight for g in v.groups if g.weight > 0} for v in mesh.data.vertices]
    images = {n.image.name: list(n.image.size) for mat in mesh.data.materials for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image}
    rep = dict(vertices=len(rest), tris=len(faces), altura=h, base=lo.z, ossos=len(arm.data.bones),
               materiais=len(mesh.data.materials), imagens=images, uv=len(mesh.data.uv_layers),
               matriz=[list(r) for r in mesh.matrix_world], armadura=[list(r) for r in arm.matrix_world],
               sem_peso=sum(not row for row in weights), influencias=max(map(len, weights)),
               erro_soma=max(abs(sum(row.values())-1) for row in weights), clipes={},
               device=scene.cycles.device, blender=bpy.app.version_string, cameras={})
    if "ficha" in job:
        ficha = job["ficha"]
        if "sha256" in ficha:
            assert indice["glb"] == ficha["sha256"]
        assert len(images) == 3 and all(min(x)>0 for x in images.values())
        assert rep["materiais"] == 1 and rep["uv"] and rep["ossos"] == ficha["joints"]
        assert abs(h*ficha["metres_per_unit"]-ficha["geometry"]["bbox_m"][1]) <= .005*h*ficha["metres_per_unit"]
        assert abs(lo.z*ficha["metres_per_unit"]) < .001
        assert rep["sem_peso"] == 0 and rep["erro_soma"] < .001 and rep["influencias"] <= 4
        assert rep["tris"] == ficha["geometry"]["triangulos"]
        assert {a.name for a in bpy.data.actions} == set(ficha["clips"])

    ref = job.get("referencia", {})
    def draw(tag, direction, focus=center, scale=span):
        if tag not in job.get("render", []) or (dst/(tag+".png")).exists():
            return
        if tag in ref:
            focus, scale = Vector(ref[tag][0]), ref[tag][1]
        rep["cameras"][tag] = [list(focus), scale, direction]
        configurar_render(str(dst/(tag+".png")), job.get("size", 448), job.get("samples", 6))
        camera(focus, rad, Vector(direction), scale)
        assert scene.cycles.device == "CPU"
        bpy.ops.render.render(write_still=True)
        indice[tag] = digest(dst/(tag+".png"))

    draw("frente", (0,1,0))
    draw("costas", (0,-1,0))
    draw("tres_quartos", (.8,1,.07))
    draw("rosto", (.22,1,.02), center+Vector((0,0,.414*h)), .217*h)
    for lado, sign in (("L",-1),("R",1)):
        hand = f"Hand.{lado}" if f"Hand.{lado}" in names else ("LeftHand" if sign<0 else "RightHand")
        selection = rest[[w.get(hand,0)>.45 for w in weights]]
        if len(selection):
            p = Vector((selection.min(axis=0)+selection.max(axis=0))/2)
            draw("mao_"+lado, (sign*.88,1,-.12), p, .158*h)
    arm.data.pose_position = "POSE"
    for act in bpy.data.actions:
        ad.action = act
        ad.action_slot = act.slots[0]
        f,g = act.frame_range
        scene.frame_set(int(f))
        inicio = positions()
        info = dict(intervalo=[f,g], deslocamentos=[], intersecoes={})
        for n in range(5):
            frame = round(f+(g-f)*n/4)
            scene.frame_set(frame)
            pos = positions()
            info["deslocamentos"].append(float(np.linalg.norm(pos-inicio, axis=1).max()/h))
            if act.name in ("run", "cast", "death"):
                info["intersecoes"][frame] = intersecoes(pos.tolist(), faces)
            if n == 1 and act.name == "run":
                draw("corrida", (.75,1,0))
            if n == 2 and act.name == "cast":
                draw("magia", (-.5,1,0))
            if n == 0 and act.name == "run":
                draw("pico", (-1,.55,0), center-Vector((0,0,.17*h)), .48*h)
        assert max(info["deslocamentos"]) > .0001, act.name
        rep["clipes"][act.name] = info
    ad.action = None
    arm.data.pose_position = "REST"
    for obj in scene.objects:
        if obj.type == "LIGHT":
            if obj.name == "key":
                obj.location = center+Vector((-2.1,.24,.85))*rad
                obj.rotation_euler = (center-obj.location).to_track_quat("-Z","Y").to_euler()
                obj.data.size = .65*rad
            else:
                obj.data.energy *= .35
    draw("rasante", (0,1,0))
    clay = bpy.data.materials.new("argila")
    clay.use_nodes = True
    mat = clay.node_tree
    bsdf = mat.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (.52,.57,.62,1)
    mesh.data.materials[0] = clay
    draw("argila", (.8,1,.07))
    wire = mat.nodes.new("ShaderNodeWireframe")
    wire.inputs["Size"].default_value = h*.00065
    mix = mat.nodes.new("ShaderNodeMixRGB")
    mix.inputs[1].default_value = (.67,.72,.73,1)
    mix.inputs[2].default_value = (.012,.024,.05,1)
    mat.links.new(wire.outputs[0], mix.inputs[0])
    mat.links.new(mix.outputs[0], bsdf.inputs["Base Color"])
    draw("wire", (0,1,0))
    if job.get("render") and set(indice) == {"glb", *job["render"]}:
        (dst/"imagens.json").write_text(json.dumps(indice, indent=2))
    (dst/"inspecao.json").write_text(json.dumps(rep, indent=2))


if __name__ == "__main__":
    inspecionar(json.loads(Path(sys.argv[-1]).read_text()))
