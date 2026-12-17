import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from raster_uv import rasterizar  # noqa: E402


def oraculo(uv, faces, xyz, n):
    saida = np.zeros((n, n, 3))
    yy, xx = np.indices((n, n))
    pts = np.array([(xx.ravel()+.5)/n, (yy.ravel()+.5)/n, np.ones(n*n)])
    ids = np.full(n*n, -1)
    for j, tri in enumerate(faces):
        a = np.vstack([uv[tri].T, np.ones(3)])
        det = np.linalg.det(a)
        if abs(det) < 1e-14:
            continue
        w = np.linalg.solve(a, pts)
        dentro = (w >= -1e-12).all(axis=0)
        for i in range(3):
            dx, dy = (a[:2, (i+2)%3] - a[:2, (i+1)%3]) * np.sign(det)
            if dy < 0 or (dy == 0 and dx > 0):
                dentro &= w[i] > 1e-12
        dentro &= ids == -1
        saida.reshape(-1, 3)[dentro] = w[:, dentro].T @ xyz[tri]
        ids[dentro] = j
    return ids.reshape(n,n), saida


f = np.array([[0,1,2], [0,2,3], [4,5,6], [3,3,0], [7,8,9]])
uv = np.array([[0,0],[1,0],[1,1],[0,1],[0,0],[1,1],[.5,1],[.51,.51],[.52,.51],[.51,.52]])
v = np.c_[uv, np.ones(10)]
v[4:,2] = 0
cores = np.eye(3)[[0,1,2,0,1]]
for escala in (1., -1., 1.25, .875):
    for faces in (f, f[:,::-1].copy(), f[::-1].copy(), f[1:]):
        u = (uv-.5)*escala+.5
        ids, ref = oraculo(u, faces, v, 32)
        m, pts, donos = rasterizar(u, v, faces, 32, donos=True)
        assert np.array_equal(m, ids>=0) and np.array_equal(ids, donos)
        assert np.array_equal(cores[idos := ids[m]], cores[donos[m]]) and len(idos)
        assert np.isfinite(pts).all() and np.max(np.abs(pts-ref)) <= 2e-6
costura = np.array([[.1,.2],[.9,.8],[0.,1.],[1.,0.]])
m, p = rasterizar(costura, v[:4], [[0,1,2],[1,0,3]], 1)
assert m.all()
many = np.vstack([np.tile(f[3],(100001,1)), f[:2]])
m, p = rasterizar(uv,v,many,32)
assert m.all() and np.allclose(p[2,7], [7.5/32,2.5/32,1])
print("16 casos, FP=FN=0, IoU=1, 100003 faces OK")


def reabrir():
    import tempfile
    from types import SimpleNamespace
    import trimesh
    from PIL import Image
    import trellis2_retexture as rt

    pixels = np.array([[[255,0,0],[0,255,0]], [[0,0,255],[255,255,0]]], dtype=np.uint8)
    original = np.array([[0.,0.], [1.,0.], [1.,1.], [0.,1.]])
    material = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(pixels))
    geo = trimesh.Trimesh(vertices=np.c_[original,np.zeros(4)], faces=[[0,1,2],[2,3,0]], process=False,
                          visual=trimesh.visual.TextureVisuals(uv=original, material=material))
    with tempfile.TemporaryDirectory() as tmp:
        glb = Path(tmp)/"assimetrica.glb"
        rt._exportar_com_ucx(geo, [], glb)
        mesh, _ = rt._carregar_malha_e_ucx(glb)
        assert rt._conferir_uv(mesh,original) == 0 and np.array_equal(mesh.faces,geo.faces)
        assert np.array_equal(np.asarray(mesh.visual.material.baseColorTexture)[:,:,:3], pixels)
    for errada in (None,original[:-1],original+np.nan,original+2e-6,1-original):
        try:
            rt._conferir_uv(SimpleNamespace(visual=SimpleNamespace(uv=errada)),original)
        except RuntimeError:
            continue
        raise AssertionError("aceitou UV inválida")


reabrir()
