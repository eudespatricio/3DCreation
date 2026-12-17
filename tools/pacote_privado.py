"""Monta uma prévia interna de um personagem por publicação, sem acesso a lojas."""

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

from forge3d import config, paths, publish
from forge3d.publicacao import coordenar
from forge3d.qc_glb import ler_glb_bin


def sha(data):
    return hashlib.sha256(data).hexdigest()


def exigir(ok, mensagem):
    if not ok:
        raise ValueError(mensagem)


def licenca(doc):
    exigir(doc.get("uso_comercial") is True and doc.get("modelo") and doc.get("notice"), "licença indeterminada")
    aviso = doc["notice"]
    exigir(isinstance(aviso, str) and aviso.strip().lower() not in {"", "?", "unknown", "pendente", "indeterminada"},
           "crédito indeterminado")
    # A prévia nunca concede direitos, inclusive em importações declaradas pelo usuário.
    exigir(doc["modelo"] == "asset de autoria propria" or
           (doc["modelo"] == "entrada externa sem cessao presumida" and " | Forge3D/1 avaliacao " in aviso), "créditos de terceiros exigem revisão específica")


def conferir_json(valor):
    if isinstance(valor, dict):
        for k, v in valor.items():
            exigir(k not in {"uri", "extras", "prompt", "token", "password"}, "recurso externo ou metadado privado")
            conferir_json(v)
    elif isinstance(valor, list):
        for item in valor:
            conferir_json(item)
    elif isinstance(valor, str):
        exigir(not re.search(r"[/\\:@\r\n]|api.key|secret|bearer ", valor, re.I)
               or valor == "image/png" or re.fullmatch(r"Khronos glTF Blender I/O v[.0-9]+", valor), "texto não portátil")


def nome_seguro(nome):
    exigir(all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", s) for s in nome.split("/")), "caminho externo")


def extrair(arquivo, destino, hash_esperado):
    with arquivo.open("rb") as fp:
        exigir(hashlib.file_digest(fp, "sha256").hexdigest() == hash_esperado, "hash do ZIP divergente")
        fp.seek(0)
        with zipfile.ZipFile(fp) as z:
            nomes = z.namelist()
            for nome in nomes:
                nome_seguro(nome)
            exigir(len(set(n.lower() for n in nomes)) == len(nomes) and "SHA256SUMS" in nomes, "índice inválido")
            exigir(sum(i.file_size for i in z.infolist()) <= 512*1024**2, "prévia acima de 512 MiB")
            linhas = z.read("SHA256SUMS").decode().splitlines()
            tabela = dict(linha.split("  ", 1)[::-1] for linha in linhas)
            exigir(len(linhas) == len(tabela) and set(tabela) == set(nomes)-{"SHA256SUMS"}, "inventário incompleto")
            for n, h in tabela.items():
                exigir(sha(z.read(n)) == h, "arquivo adulterado")
            destino.mkdir(mode=0o700)
            for n in nomes:
                p = destino/n
                p.parent.mkdir(exist_ok=True, parents=True)
                p.write_bytes(z.read(n))


def png(data, limpar=False):
    with Image.open(io.BytesIO(data)) as im:
        exigir(im.format == "PNG", "formato inesperado")
        tamanho = im.size
        if limpar:
            buf = io.BytesIO()
            copia = im.convert("RGB")
            copia.info.clear()
            copia.save(buf, "PNG")
            return buf.getvalue()
        exigir(not im.text and set(im.getexif()) <= {282, 283}, "metadados de imagem")
        with Image.open(io.BytesIO(data)) as check:
            check.verify()
        return tamanho


def coletar(raiz, pasta, unidade, arquivos):
    origem = config.normalizar(raiz)
    config.validar_caminho(origem)
    with coordenar(origem, "previa"):
        manifests = list(origem.glob("*.manifest.json"))
        exigir(len(manifests) == 1 and not manifests[0].is_symlink(), "esperada uma publicação")
        man = json.loads(manifests[0].read_text())
        licenca(man["licenca"])
        for f in man["files"]:
            nome_seguro(f["caminho"])
            p = origem/f["caminho"]
            exigir(p.resolve().is_relative_to(origem) and p.is_file() and not p.is_symlink(), "arquivo inseguro")
        exigir(publish.verificar(origem)["ok"] and man["qc"]["aprovado"], "QC recusado")
        exigir(man["unidades_export"]["metros_por_unidade"] == unidade, "escala incompatível")
        exigir(man["orientacao_export"]["frente_gltf"] == "-Z" and man["orientacao_export"]["cima_gltf"] == "+Y",
               "eixos incompatíveis")
        exigir(man["rig"]["modo"] == "skinned" and not man.get("partes"), "somente skin contínua")
        exigir(man["perfil"].startswith("godot" if unidade == 1 else "roblox"), "perfil incompatível")
        for f in man["files"]:
            nome = f["caminho"]
            if f["papel"] != "mesh" and not nome.endswith(("_baseColor.png", "_normal.png", "_orm.png", "_metallic.png", "_roughness.png")):
                continue
            data = (origem/nome).read_bytes()
            exigir("sha256:"+sha(data) == f["sha256"], "arquivo alterado durante leitura")
            if nome.endswith(".png"):
                png(data)
            arquivos[pasta+"/"+nome] = data
    mesh, = [v for k, v in arquivos.items() if k.startswith(pasta+"/") and k.endswith(".glb")]
    g, b = ler_glb_bin(mesh)
    conferir_json(g)
    exigir(len(g["skins"]) == 1 and len(g["materials"]) == 1, "esperada uma skin e um material")
    mat = g["materials"][0]
    pbr = mat["pbrMetallicRoughness"]
    exigir(mat["occlusionTexture"]["index"] == pbr["metallicRoughnessTexture"]["index"], "ORM ausente")
    mapas = {}
    for papel, ref in [("baseColor", pbr["baseColorTexture"]), ("normal", mat["normalTexture"]), ("orm", mat["occlusionTexture"])]:
        img = g["images"][g["textures"][ref["index"]]["source"]]
        view = g["bufferViews"][img["bufferView"]]
        offset = view.get("byteOffset", 0)
        data = b[offset:offset+view["byteLength"]]
        exigir(arquivos[pasta+"/"+man["asset_id"]+"_"+papel+".png"] == data, "mapa externo divergente")
        mapas[papel] = png(data)
    clips = {a["nome"]:dict(seconds=a["duracao_s"], loop=a["loop"]) for a in man["animacoes"]}
    exigir(set(clips) == {a["name"] for a in g["animations"]}, "clipes divergentes")
    exigir(next(g for g in man["qc"]["gates"] if g["id"] == "G2")["medido"]["pivo_regra"] == "base", "pivô incompatível")
    return dict(sha256=sha(mesh), id=man["asset_id"], profile=man["perfil"], geometry=man["geometry"], metres_per_unit=unidade,
                skeleton=man["rig"]["esqueleto"], joints=len(g["skins"][0]["joints"]), clips=clips, maps=mapas)


LEIA = """# Prévia privada / Private preview

Uso exclusivo para avaliação. Direitos, créditos e licença final pendentes. Venda e redistribuição não autorizadas.
Internal evaluation only. Rights, credits and final license pending. No sale or redistribution.

## Português
Abra o GLB de Metros no importador glTF 2.0 com escala 1. É também a versão Godot.
O arquivo inclui rig, clipes e texturas. No Blender importe glTF e selecione uma ação no Editor de ações.
No Godot 4 importe como cena e confira os loops da ficha. Nenhum plugin é necessário para abrir o GLB.
R15 é uma alternativa skinned em studs (0,28 m), sem pacote de Studio ou IDs. Para abrir em metros use 0,28.
O pivô fica na base, Y aponta para cima e a frente é -Z.
No alvo R15 confira a orientação +Z.
Mapas externos são opcionais. BaseColor em sRGB, normal tangente OpenGL +Y e ORM em dados lineares
(R oclusão, G rugosidade, B metalicidade). Não aplique correção de gama a mapas de dados.
Dedos podem mover-se em conjunto. Olhos pintados não têm controle independente. Confira contatos em ação.
Somente a malha principal. Sem colisores, LODs adicionais ou garantia de execução em uma engine.
Consulte ficha.json para clipes, dimensões e arquivos. Integridade via sha256sum -c SHA256SUMS.

## English
Import the Metros GLB as glTF 2.0 at scale 1. This is also the Godot variant.
Rig, animations and textures are embedded. In Blender choose an action in the Action Editor.
In Godot 4 import as a scene and check loop settings against ficha.json. No plugin required to open the GLB.
The skinned R15 alternative uses studs (0.28 m). Scale by 0.28 for metres. No Studio package or asset IDs.
Base pivot, Y up and -Z forward.
Check +Z orientation in the R15 target.
Optional external maps use sRGB base color, linear OpenGL +Y tangent normal and linear ORM
(R occlusion, G roughness, B metallic). Fingers may move together. Painted eyes have no independent control.
Check contact during motion. Main mesh only. No colliders, extra LODs or engine runtime warranty.
See ficha.json for clips, dimensions and files. Run sha256sum -c SHA256SUMS to check contents.

Créditos / Credits · Entrada externa, direitos de cada fonte sujeitos a revisão. Rig e movimento procedurais Forge3D.
Imported model declared original, authorship to be confirmed. Procedural rig and animation by Forge3D.
"""


def instrucoes(incluir_r15):
    if incluir_r15:
        return LEIA
    return "\n".join(linha for linha in LEIA.splitlines() if "R15" not in linha) + "\n"


def compatibilidade(ficha, prova):
    """Só transcreve versões declaradas para bytes testados, sem texto livre do operador."""
    linhas = ["", "## Testes locais / Local checks", ""]
    exigir(set(prova) == set(ficha), "variantes divergentes")
    for variante, registro in prova.items():
        exigir(ficha[variante]["sha256"] == registro["sha256"], "GLB diferente do testado")
        versao = registro["blender"]
        exigir(re.fullmatch(r"5[.]2[.]\d+( LTS)?", versao), "versão inválida")
        linha = f"- {variante} · Blender {versao} · importação e reprodução / import and playback"
        if "godot" in registro:
            versao = registro["godot"]
            exigir(variante == "Metros" and re.fullmatch(r"4[.]\d+[.]\d+", versao), "engine inválida")
            linha += f" · Godot {versao} headless"
        linhas.append(linha)
    linhas.append("Sem teste de Studio ou desempenho em jogo. No Studio or in-game performance test.")
    return "\n".join(linhas)+"\n"


def nota_template(ficha):
    """Escolha explícita do preparador da prévia, sem inferir origem pela aparência."""
    exigir(ficha["Metros"]["joints"] == 56, "rig do estudo incompatível")
    if "R15" in ficha:
        exigir(ficha["R15"]["joints"] == 16, "rig alternativo incompatível")
    return """
## Mãos / Hands

Mãos adaptadas da base e dos pesos padrão MPFB (MakeHuman, CC0).
Em Metros há 30 falanges. O movimento e a aparência das mãos devem ser revistos antes do uso.
Hands adapted from the MPFB base mesh and standard weights (MakeHuman, CC0).
Metros has 30 finger joints. Review motion and hand appearance before use.
https://static.makehumancommunity.org/about/license.html

CC0 refere-se à base indicada. Não há concessão de direitos sobre o personagem completo.
CC0 covers the identified source. No rights to the complete character are granted.
"""


def montar(metros, r15, galeria=None, provas=None, *, maos_mpfb=False):
    arquivos = {}
    ficha = {"Metros": coletar(metros, "Metros", 1., arquivos)}
    if r15:
        ficha["R15"] = coletar(r15, "R15", .28, arquivos)
        exigir(ficha["Metros"]["id"] == ficha["R15"]["id"], "personagens diferentes")
    texto = instrucoes(bool(r15))
    if maos_mpfb:
        texto += nota_template(ficha)
    if provas:
        config.validar_caminho(provas.resolve())
        texto += compatibilidade(ficha, json.loads(provas.read_text()))
    if galeria:
        config.validar_caminho(galeria.resolve())
        exigir(not galeria.is_symlink(), "galeria redirecionada")
        for k in ficha:
            indice = galeria/k/"imagens.json"
            exigir(not indice.is_symlink() and indice.resolve().is_relative_to(galeria.resolve()), "índice externo")
            registro = json.loads(indice.read_text())
            exigir(registro["glb"] == ficha[k]["sha256"], "galeria de outro GLB")
            for tag in ("frente", "costas", "corrida", "magia", "rosto", "wire", "tres_quartos", "mao_L", "mao_R"):
                p = galeria/k/(tag+".png")
                exigir(not p.is_symlink() and p.resolve().is_relative_to(galeria.resolve()), "imagem externa")
                dados = p.read_bytes()
                exigir(sha(dados) == registro[tag], "render alterado")
                arquivos[f"Galeria/{k}/{tag}.png"] = png(dados, limpar=True)
    arquivos["README.md"] = texto.encode()
    ficha["files"] = sorted([*arquivos, "ficha.json", "SHA256SUMS"])
    arquivos["ficha.json"] = json.dumps(ficha, indent=2).encode()
    arquivos["SHA256SUMS"] = "".join(f"{sha(d)}  {n}\n" for n,d in sorted(arquivos.items())).encode()
    root = paths.raiz_estado()/"previas"
    config.validar_caminho(root.resolve())
    exigir(not root.is_symlink(), "raiz redirecionada")
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    dst = Path(tempfile.mkdtemp(dir=root))
    tmp = dst/"staging.zip"
    with zipfile.ZipFile(tmp, "x") as z:
        for n,d in sorted(arquivos.items()):
            nome_seguro(n)
            z.writestr(zipfile.ZipInfo(n), d)
    with tmp.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    extrair(tmp, dst/"comprador", digest)
    final = dst/"PREVIA-INTERNA.zip"
    os.replace(tmp, final)
    (dst/"sha256.txt").write_text(f"{digest}  {final.name}\n")
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metros", type=Path)
    parser.add_argument("--r15", type=Path)
    parser.add_argument("--galeria", type=Path)
    parser.add_argument("--provas", type=Path)
    parser.add_argument("--maos-mpfb", action="store_true", help="declarar uso da base e pesos CC0 revisados")
    args = parser.parse_args()
    print(montar(args.metros, args.r15, args.galeria, args.provas, maos_mpfb=args.maos_mpfb))
