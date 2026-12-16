"""Reconstrução da superfície externa de um corpo explicitamente sólido antes do bake."""

import importlib
from collections import deque


def preencher(casca):
    """Marca ar exterior por conectividade de face. Entrada com margem livre."""
    np = importlib.import_module("numpy")

    ar = np.pad(~casca, 1)
    ar[[0, -1], :, :] = ar[:, [0, -1], :] = ar[:, :, [0, -1]] = False
    plano, linha, _ = ar.strides
    livre = memoryview(ar.ravel().view(np.uint8))
    inicio = plano + linha + 1
    fila = deque([inicio])
    livre[inicio] = 0
    offsets = (plano, -plano, linha, -linha, 1, -1)
    while fila:
        i = fila.popleft()
        for d in offsets:
            j = i + d
            if livre[j]:
                livre[j] = 0
                fila.append(j)
    return casca | ar[1:-1, 1:-1, 1:-1]


def raster(t, forma):
    """Subdivide os triângulos em lotes até o maior lado ficar menor que um voxel."""
    np = importlib.import_module("numpy")

    occ = np.zeros(forma, dtype=bool)
    while len(t):
        if len(t) > 2000000:
            raise ValueError("área excessiva para fechamento")
        occ[tuple(np.rint(t[:, 0]).astype(int).T)] = True
        resto = t[np.any(np.ptp(t, axis=1) > 0.80, axis=1)]
        if not len(resto):
            break
        if len(resto) > 500000:
            raise ValueError("subdivisão excessiva")
        a, b, c = resto.transpose(1, 0, 2)
        ab, bc, ca = (a+b)/2, (b+c)/2, (c+a)/2
        t = np.concatenate([np.stack(tri, axis=1) for tri in (
            (a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)
        )])
    return occ


def fechar(occ, raio):
    """Fecha pequenas fissuras e remove a expansão após preencher cavidades."""
    np = importlib.import_module("numpy")

    for op in [np.logical_or, np.logical_and]:
        for _ in range(raio):
            for eixo in range(3):
                occ = op(occ, op(np.roll(occ, 1, axis=eixo), np.roll(occ, -1, axis=eixo)))
        if op is np.logical_or:
            occ = preencher(occ)
    return occ


def extrair(occ):
    np = importlib.import_module("numpy")

    faces = []
    for eixo in range(3):
        di, dj, dk = np.roll(np.eye(3, dtype=int), eixo, axis=1)
        for sentido in (-1, 1):
            p = np.argwhere(occ & ~np.roll(occ, -sentido, axis=eixo))
            cantos = np.array([[0, 0, 0], dj, dj+dk, dk])[::sentido]
            faces.append(p[:, None, :] + (di if sentido == 1 else 0) + cantos)
    f = np.concatenate(faces)
    if not 1000 <= len(f) <= 260000:
        raise ValueError("superfície fora do domínio")
    ids, indices = np.unique(np.ravel_multi_index(f.T, occ.shape), return_inverse=True)
    return np.stack(np.unravel_index(ids, occ.shape), axis=1)-0.5, indices.reshape(4, -1).T


def reconstruir(obj, raio=2):
    import bpy
    import bmesh
    np = importlib.import_module("numpy")

    if __package__:
        from .postprocess_voxel import _contar_topo_bm
    else:
        from postprocess_voxel import _contar_topo_bm
    m = obj.data
    if not 3000 <= len(m.polygons) <= 240000 or obj.modifiers or obj.vertex_groups or m.shape_keys:
        raise ValueError("volume, modificadores ou pesos incompatíveis")
    coords = np.empty((len(m.vertices), 3), np.float32)
    m.vertices.foreach_get("co", coords.ravel())
    ext = np.ptp(coords, axis=0)
    h = ext[2]
    if not np.isfinite(ext).all() or not 0 < h or not 0.08*h < min(ext) or max(ext) > h:
        raise ValueError("esperado humanoide em pé")
    nm, _, bordas = _contar_topo_bm(obj, weld_dist=float(h*1e-6))
    if nm < .02*len(m.polygons) or not bordas:
        raise ValueError("sem indício suficiente de casca aberta")
    passo = h/240
    origem = coords.min(axis=0)-6*passo
    pontos = (coords-origem)/passo
    m.calc_loop_triangles()
    if len(m.loop_triangles) > 250000:
        raise ValueError("triangulação excessiva")
    tri = np.empty((len(m.loop_triangles), 3), np.int32)
    m.loop_triangles.foreach_get("vertices", tri.ravel())
    forma = np.ceil(ext/passo).astype(int)+13
    if np.prod(forma) > 5000000:
        raise ValueError("grade excessiva")
    v, f = extrair(fechar(raster(pontos[tri], forma), raio))
    mesh = bpy.data.meshes.new("Exterior")
    temp = bpy.data.objects.new("Exterior", mesh)
    bpy.context.collection.objects.link(temp)
    copia = None
    try:
        mesh.from_pydata((v*passo+origem).tolist(), [], f.tolist())
        mesh.update()
        sm = temp.modifiers.new("Relaxar", "SMOOTH")
        sm.factor, sm.iterations = 1, 5
        rem = temp.modifiers.new("Regularizar", "REMESH")
        rem.mode, rem.voxel_size = "VOXEL", float(passo*1.15)
        sm = temp.modifiers.new("Suavizar", "SMOOTH")
        sm.factor, sm.iterations = .85, 3
        dep = bpy.context.evaluated_depsgraph_get()
        copia = bpy.data.meshes.new_from_object(temp.evaluated_get(dep), depsgraph=dep)
        bm = bmesh.new()
        try:
            bm.from_mesh(copia)
            if any(not e.is_manifold for e in bm.edges):
                raise ValueError("volume aberto")
            if len(bm.verts)-len(bm.edges)+len(bm.faces) != 2:
                raise ValueError("persistem túneis ou fragmentos")
            if not bm.verts:
                raise ValueError("sem volume")
            inicio = next(iter(bm.verts))
            pilha = [inicio]
            inicio.tag = True
            total = 0
            while pilha:
                vert = pilha.pop()
                total += 1
                for edge in vert.link_edges:
                    outro = edge.other_vert(vert)
                    if not outro.tag:
                        pilha.append(outro)
                        outro.tag = True
            if total != len(bm.verts):
                raise ValueError("várias ilhas")
            xyz = np.array([tuple(i.co) for i in bm.verts])
            if max(abs(np.ptp(xyz, axis=0)/ext-1)) > .05:
                raise ValueError("extensões divergentes")
            razao = bm.calc_volume()/np.prod(ext)
            if not .08 < razao < .4:
                raise ValueError("volume incompatível")
        finally:
            bm.free()
        obj.data = copia
        if not m.users:
            bpy.data.meshes.remove(m)
        return dict(arestas_irregulares=nm, bordas=bordas, raio=raio, ocupacao=float(razao))
    finally:
        bpy.data.objects.remove(temp, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        if copia is not None and not copia.users:
            bpy.data.meshes.remove(copia)
