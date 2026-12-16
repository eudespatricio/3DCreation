"""GAP-071. Um texel alterado dentro da ilha, outro intocado e fundo opcional."""

import io
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from forge3d import post
from forge3d.qc_glb import ler_glb_bin

SCRIPT = """
import bpy, json, sys, numpy as np
from pathlib import Path
job=json.loads(Path(sys.argv[-1]).read_text())
sys.path.insert(0,job["blender"])
import bake_pbr_semantico as sem, bake_pbr_bleed_pele as bleed
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
obj=bpy.context.object
scene=bpy.context.scene
im=bpy.data.images.load(job["png"])
n=32
ones=np.ones((n,n),np.float32)
zeros=np.zeros_like(ones)
hints=bpy.data.images.new("hints", n,n,float_buffer=True)
hints.pixels.foreach_set(np.stack([zeros,ones,ones,ones],axis=-1).ravel())
ms=dict(w_head=zeros,w_arms=ones,w_hands=zeros,w_torso=zeros)
info=sem.aplicar_pbr_semantico(scene,obj,hints,im,n,"teste",baked_masks=ms)
if hasattr(sem,"persistir_cor"):
    im=sem.persistir_cor(scene,im,job["png"],info)
mask=bpy.data.images.new("mask",n,n,float_buffer=True)
if job["dilatar"]: ones[0,:]=0
mask.pixels.foreach_set(np.stack([ones]*4,axis=-1).ravel())
bleed._heal.assar_mascara_ilhas_uv=lambda *args:mask
im,fill=bleed.dilatar_fundo_basecolor(scene,obj,im,job["png"],n,"teste")
mat=bpy.data.materials.new("pbr")
mat.use_nodes=True
obj.data.materials.append(mat)
nt=mat.node_tree
node=nt.nodes.new("ShaderNodeTexImage")
node.image=im
nt.links.new(node.outputs[0],nt.nodes.get("Principled BSDF").inputs["Base Color"])
bpy.ops.export_scene.gltf(filepath=job["glb"],export_format="GLB")
Path(job["out"]).write_text(json.dumps([info,fill,im.colorspace_settings.name]))
"""


@pytest.mark.blender
@pytest.mark.parametrize("dilatar", [False, True])
def test_blotch_png_glb(tmp_path, dilatar):
    png = tmp_path/"base.png"
    img = Image.new("RGBA", (32,32), (211,209,195,255))
    img.putpixel((16,16), (1,1,1,255))
    img.putpixel((4,4), (211,209,195,128))
    img.save(png)
    script = tmp_path/"probe.py"
    script.write_text(SCRIPT)
    job = tmp_path/"job.json"
    out = tmp_path/"out.json"
    glb = tmp_path/"m.glb"
    job.write_text(json.dumps(dict(png=str(png), glb=str(glb), out=str(out), dilatar=dilatar,
                                   blender=str(Path(__file__).resolve().parents[1]/"blender"))))
    subprocess.run([post.binario(), "-b", "--factory-startup", "--python-exit-code", "1",
                    "-P", str(script), "--", str(job)], check=True, timeout=60)
    info, fill, cs = json.loads(out.read_text())
    assert info["blotches_levantados"] == 1 and cs == "sRGB"
    assert fill["pixels_dilatados"] == (32 if dilatar else 0)
    g, b = ler_glb_bin(glb)
    view = g["bufferViews"][g["images"][0]["bufferView"]]
    offset = view.get("byteOffset",0)
    for data in (png.read_bytes(), b[offset:offset+view["byteLength"]]):
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        assert im.getpixel((16,16)) == pytest.approx((56,51,46,255), abs=1)
        assert im.getpixel((4,4)) == (211,209,195,128)
        assert im.getpixel((7,7)) == (211,209,195,255)


@pytest.mark.blender
def test_transicao_e_tecido(tmp_path):
    script = tmp_path/"transicao.py"
    job = tmp_path/"job.json"
    job.write_text(json.dumps({"scripts":str(Path(__file__).resolve().parents[1]/"blender"),"out":str(tmp_path/"out")}))
    script.write_text("""
import json,sys,numpy as np
from pathlib import Path
job=json.load(open(sys.argv[-1]))
sys.path.insert(0,job["scripts"])
import bake_pbr_semantico as s
n=32
zero=np.zeros((n,n),dtype=np.float32)
cor=zero[:,:,None]+np.array([.115,.125,.175])
bc,m,r,d=s.calcular_pbr_semantico_np(cor,zero,zero+.82,zero<1,w_head=zero,w_hands=zero,w_arms=zero,w_torso=zero+1)
v=s.visibilidade_suave(np.array([0,.065,.1]),np.ones(3))
Path(job["out"]).write_text(json.dumps([float(m.max()),float(r.mean()),v.tolist(),d["frac_tecido"]]))
""")
    subprocess.run([post.binario(), "-b", "--factory-startup", "--python-exit-code", "1",
                    "-P", str(script), "--", str(job)], check=True, timeout=60)
    met, rough, vis, tecido = json.loads((tmp_path/"out").read_text())
    assert met == 0 and .77 < rough < .9 and tecido == 1
    assert vis[0] == 1 and 0 < vis[1] < 1 and vis[2] == 0
