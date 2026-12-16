"""Audita densidade, costuras e materiais por primitiva glTF de personagem."""

import argparse
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from forge3d.qc_glb import _accessor, ler_glb_bin
from forge3d.qc_uv import _area_tri_2d, _area_tri_3d


def regiao(nome):
    if "Hand" in nome or nome.startswith(("Index","Thumb","Middle","Ring","Little")):
        return "maos"
    if nome.startswith(("Jaw","Head","Eye")):
        return "cabeca"
    if any(s in nome for s in ("Arm","Leg","Foot","Toe")):
        return "membros"
    return "torso"


def distancia_ilhas(faces, px):
    """Menor distância entre bordas de ilhas disjuntas num atlas sem sobreposição.

    Agrupa por aresta UV compartilhada. Para segmentos disjuntos o mínimo
    ocorre na projeção de pelo menos um extremo sobre o outro segmento.
    """
    pais = list(range(len(faces)))
    def raiz(i):
        while i != pais[i]:
            pais[i] = pais[pais[i]]
            i = pais[i]
        return i
    lados = defaultdict(list)
    for i, face in enumerate(faces):
        for a, b in zip(face, face[1:]+face[:1]):
            ids = lados[tuple(sorted((a,b)))]
            if ids:
                pais[raiz(i)] = raiz(ids[0])
            ids.append(i)
    bordas = [(raiz(ids[0]), a, b) for (a,b), ids in lados.items() if len(ids) == 1]
    if len({i for i, _, _ in bordas}) < 2:
        return None
    def distancia(p, a, b):
        x, y = b[0]-a[0], b[1]-a[1]
        t = ((p[0]-a[0])*x+(p[1]-a[1])*y)/(x*x+y*y or 1)
        t = min(1.,max(0.,t))
        return math.hypot(p[0]-a[0]-t*x,p[1]-a[1]-t*y)
    # Grades progressivas evitam comparar todas as arestas aos pares.
    escala = 128
    while escala:
        grade = defaultdict(list)
        melhor = math.inf
        for i,a,b in bordas:
            def faixa(eixo, a=a, b=b, escala=escala):
                lo,hi = sorted((int(a[eixo]*escala),int(b[eixo]*escala)))
                return range(lo, hi+2)
            for u in faixa(0):
                for v in faixa(1):
                    celula = grade[u,v]
                    for j,c,d in celula:
                        if i != j:
                            melhor = min(melhor, distancia(a,c,d), distancia(b,c,d),
                                         distancia(c,a,b), distancia(d,a,b))
                    celula.append((i,a,b))
        if melhor <= 1/escala or escala == 1:
            return melhor*px
        escala //= 2


def metricas(path, metros=1.0):
    g,b = ler_glb_bin(path)
    skin, = g["skins"]
    nomes = [g["nodes"][j]["name"] for j in skin["joints"]]
    prims = g["meshes"][0]["primitives"]
    if len(prims) == 1:
        return _medir(g, b, prims[0], nomes, metros)
    return {"primitivas": [
        dict(indice=i, material=p["material"], **_medir(g, b, p, nomes, metros))
        for i, p in enumerate(prims)
    ]}


def _medir(g, b, prim, nomes, metros):
    def ler(nome):
        return _accessor(g,b,prim["attributes"][nome])
    pos, uv, joints, weights = map(ler, ("POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0"))
    indices = [int(t[0]) for t in _accessor(g,b,prim["indices"])]
    mat = g["materials"][prim["material"]]
    maps = {}
    slots = {"orm": mat.get("occlusionTexture"), "normal": mat.get("normalTexture"),
             "albedo": mat["pbrMetallicRoughness"]["baseColorTexture"]}
    transforms = {}
    for chave, tex in slots.items():
        if tex is None:
            continue
        ext = tex.get("extensions", {}).get("KHR_texture_transform", {})
        if ext.get("texCoord", tex.get("texCoord", 0)) or ext.get("rotation", 0):
            raise ValueError("esperado primeiro canal UV sem rotação")
        transforms[chave] = ext
        view = g["bufferViews"][g["images"][g["textures"][tex["index"]]["source"]]["bufferView"]]
        offset = view.get("byteOffset",0)
        img = Image.open(io.BytesIO(b[offset:offset+view["byteLength"]]))
        maps[chave] = img.convert("RGB")
    grupos = defaultdict(list)
    arestas = defaultdict(set)
    for i in range(0,len(indices),3):
        ids = indices[i:i+3]
        votos = Counter()
        for j in ids:
            for k, peso in zip(joints[j], weights[j]):
                votos[regiao(nomes[int(k)])] += peso
        cat = votos.most_common(1)[0][0]
        xyz, st = [pos[j] for j in ids], [uv[j] for j in ids]
        for j in range(3):
            arestas[tuple(sorted((xyz[j],xyz[j-1])))].add(tuple(sorted((st[j],st[j-1]))))
        a = _area_tri_3d(*xyz)*metros**2
        area_uv = _area_tri_2d(*st)
        if not a or not area_uv:
            continue
        u,v = [sum(q)/3 for q in zip(*st)]
        dados = []
        for papel in slots:
            if papel not in maps:
                dados.extend([None]*3)
                continue
            img, ext = maps[papel], transforms[papel]
            s, t = amostra_uv(u, v, ext)
            dados.extend(img.getpixel((min(img.width-1, int(img.width*s)), min(img.height-1, int(img.height*t)))))
        grupos[cat].append((a,area_uv,*dados))
    px = maps["albedo"].width
    report = {}
    for cat, rows in grupos.items():
        a,st,*cores = zip(*rows)
        dens = [px*math.sqrt(v/x) for x,v in zip(a,st)]
        report[cat] = dict(area_m2=sum(a), uv=sum(st), px_m=px*math.sqrt(sum(st)/sum(a)),
                           cv_densidade=statistics.pstdev(dens)/statistics.mean(dens),
                           centroides=len(rows), media_orm_normal_rgb=[statistics.mean(c)/255 if c[0] is not None else None for c in cores])
    margem = min(min(u,1-u,v,1-v) for u,v in uv)*px
    faces = [tuple(uv[j] for j in indices[i:i+3]) for i in range(0,len(indices),3)]
    return dict(padding_min_px=distancia_ilhas(faces,px), regioes=report, borda_min_px=margem, costuras=sum(len(s)>1 for s in arestas.values()),
                resolucao={k:v.size for k,v in maps.items()},
                transformacoes=transforms, densidade="UV original antes da repetição")


def amostra_uv(u, v, ext):
    if not ext:
        return max(0, min(1, u)), max(0, min(1, v))
    sx, sy = ext.get("scale", (1, 1))
    x, y = ext.get("offset", (0, 0))
    return (u*sx+x) % 1, (v*sy+y) % 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path)
    parser.add_argument("--metros", type=float, default=1.)
    args = parser.parse_args()
    print(json.dumps(metricas(args.glb,args.metros),indent=2))
