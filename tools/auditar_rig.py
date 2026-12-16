"""Diagnóstico de skins GLB do Forge3D na grade temporal de G16, sem Blender."""

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

from forge3d.qc_deformacao import (
    _extrair_geometria_skinned,
    _ler_output_anim,
    _medir_deformacao_glb_lbs,
    _ordem_nos,
)
from forge3d.qc_glb import ler_glb_bin


def influencias(nomes, pais, pesos):
    dados = {n: dict(positivos=0, relevantes=0, soma=0., maximo=0., subarvore=0) for n in nomes}
    for ws in pesos:
        ativos = set()
        for j, w in ws:
            if w <= 0:
                continue
            d = dados[nomes[j]]
            d["positivos"] += 1
            d["soma"] += w
            d["maximo"] = max(d["maximo"], w)
            if w >= .05:
                d["relevantes"] += 1
                while j is not None and j not in ativos:
                    ativos.add(j)
                    j = pais.get(j)
        for j in ativos:
            dados[nomes[j]]["subarvore"] += 1
    return dados


def mapa(path, pts, edges, ratios, titulo):
    im = Image.new("RGB", (1000, 620), "#14212c")
    draw = ImageDraw.Draw(im)
    for x, col, sinal in [(250, 0, -1), (750, 2, 1)]:
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        escala = min(470 / max(.001, hi[col]-lo[col]), 540 / max(.001, hi[1]-lo[1]))
        xy = [(x+sinal*(p[col]-(hi[col]+lo[col])/2)*escala, 300-(p[1]-(hi[1]+lo[1])/2)*escala) for p in pts]
        for r, (u, v, _) in sorted(zip(ratios, edges)):
            cor = "#fe5264" if r > 3 else "#ffbf51" if r > 2 else "#63c1ca" if r > 1.5 else "#405767"
            draw.line((xy[u], xy[v]), cor, 4 if r > 2 else 1)
        u, v, _ = edges[ratios.index(max(ratios))]
        draw.circle(xy[u], 13, outline="white", width=2)
    draw.text((25, 580), titulo + "    |    XY / ZY    |    ciano > 1.5x     amarelo > 2x     vermelho > 3x     circulo = pico", "white", font_size=16)
    im.save(path)


def auditar(path, out):
    out.mkdir(parents=True, exist_ok=True)
    gltf, buf = ler_glb_bin(path)
    nodes = gltf["nodes"]
    joints = gltf["skins"][0]["joints"]
    nomes = [nodes[i]["name"] for i in joints]
    pais, _ = _ordem_nos(nodes)
    pts, ws, edges = _extrair_geometria_skinned(gltf, buf, len(joints))
    dados = influencias(nomes, {j: joints.index(pais[i]) for j, i in enumerate(joints) if pais.get(i) in joints}, ws)
    for n, d in dados.items():
        par = n[:-1]+"R" if n.endswith(".L") else n.replace("Left", "Right")
        if par != n and par in dados:
            d["assimetria_soma_L_R"] = d["soma"]-dados[par]["soma"]
    for anim in gltf["animations"]:
        for c in anim["channels"]:
            if c["target"]["path"] != "rotation" or c["target"]["node"] not in joints:
                continue
            d = dados[nodes[c["target"]["node"]]["name"]]
            sampler = anim["samplers"][c["sampler"]]
            qs = _ler_output_anim(gltf, buf, sampler["output"])
            if sampler.get("interpolation") == "CUBICSPLINE":
                qs = qs[1::3]
            graus = [math.degrees(2*math.acos(min(1, abs(sum(x*y for x, y in zip(q, qs[0])))))) for q in qs]
            d.setdefault("graus_desde_inicio", {})[anim["name"]] = max(graus)
    disp = {n: {} for n in nomes}
    ativos = {i for u, v, _ in edges for i in (u, v)}
    dominantes = {i: nomes[max(ws[i], key=lambda x:x[1])[0]] for i in ativos if ws[i]}
    frames, picos, prev, inicio = {}, {}, {}, {}

    def observar(nome, t, pose, arestas, maximos):
        ratios = [math.dist(pose[u], pose[v])/comprimento for u, v, comprimento in arestas]
        pico = max(ratios)
        if nome not in inicio:
            inicio[nome] = pose.copy()
        diffs = [math.dist(pose[i], prev[nome][i]) for i in ativos] if nome in prev else [0.]
        prev[nome] = pose.copy()
        for i, n in dominantes.items():
            disp[n][nome] = max(disp[n].get(nome, 0), math.dist(inicio[nome][i], pose[i]))
        frames.setdefault(nome, []).append([t, pico, max(diffs)])
        if pico > picos.get(nome, {}).get("max", 0):
            u, v, comprimento = arestas[ratios.index(pico)]
            picos[nome] = dict(max=pico, t=t, quadro24=t*24, aresta=[u, v], comprimento=comprimento,
                               rest=[pts[u], pts[v]], pose=[pose[u], pose[v]],
                               pesos=[{nomes[j]:w for j,w in ws[i]} for i in (u,v)])
            if nome in ("run", "cast", "death"):
                mapa(out/f"{nome}.png", pose, arestas, ratios, f"{nome}   {t:.3f} s   {pico:.3f}x")
        picos[nome]["p99"] = sorted(maximos)[int(.99*(len(maximos)-1))]

    gate = _medir_deformacao_glb_lbs(gltf, buf, observar=observar)
    sem_efeito = [n for n,d in dados.items() if not d["subarvore"] and max(d.get("graus_desde_inicio",{}).values(), default=0)>.1]
    report = dict(ossos=dados, sem_efeito=sem_efeito, vertices=len(pts), sem_peso=ws.count([]),
                  deslocamento_dominante=disp, amostras=frames, picos=picos, g16=gate)
    (out/"rig.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("glb", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    auditar(args.glb, args.out)
