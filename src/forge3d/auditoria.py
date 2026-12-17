"""Verificação e pacote de entrega. Sem rede nem importação de conteúdo externo."""
import json
from pathlib import Path
import tempfile
import zipfile

from . import paths
from .errors import erro_licenca
from .inventario import inventario, resumo, sha
from .licencas import USOS, avaliar, comprovantes, politica, conferir


def inspecionar_glb(p: Path) -> dict:
    from .qc import ler_glb_bin
    doc, _ = ler_glb_bin(p)
    links = [x["uri"] for k in ("images","buffers") for x in doc.get(k, []) if "uri" in x]
    return {"conteudo":sha(p), "externos":len(links),
            "incorporados":{k:len(doc.get(k, [])) for k in ("images","textures","materials","skins","animations","meshes")}}


def relatar_ativos(pasta: Path) -> list[dict]:
    """Lê o inventário da saída sem confiar em URI, metadados livres ou autodeclaração."""
    from .errors import ForgeError
    from .publicacao import coordenar
    from .publish import _caminho_seguro
    from .verify import _avaliar
    if not pasta.is_dir():
        raise erro_licenca("destino ausente")
    with coordenar(pasta, "audit-licenses"):
        if not _avaliar(pasta, None)["ok"]:
            raise erro_licenca("destino reprovado no verify")
        itens = []
        for f in sorted(pasta.glob("*.manifest.json")):
            if f.is_symlink():
                raise erro_licenca("manifesto externo")
            man = json.loads(f.read_bytes())
            provedores = man.get("providers", {})
            item: dict = {"asset":man["asset_id"], "rota":man["rota"], "manifesto":sha(f),
                          "provedores_sha256":resumo(provedores), "incorporados":[], "usos":{}}
            for arq in man["files"]:
                caminho = _caminho_seguro(pasta,arq["caminho"])
                dados = {"tipo":arq["papel"], "sha256":sha(caminho)}
                if caminho.suffix == ".glb":
                    dados["glb"] = inspecionar_glb(caminho)
                elif caminho.suffix == ".blend":
                    dados["vinculos"] = "exige abertura isolada com Blender"
                item["incorporados"].append(dados)
            for uso in USOS:
                situacao = {"estado":"revisão privada", "bloqueios":[]}
                if uso != "avaliacao":
                    try:
                        conferir(pasta, man, uso)
                    except (ForgeError, KeyError):
                        motivo = politica()["pendentes"].get(man["rota"],[])
                        situacao = {"estado":"bloqueado", "bloqueios":["sem recibo aplicável", *motivo]}
                    else:
                        situacao["estado"] = "verificado"
                item["usos"][uso] = situacao
            itens.append(item)
        if not itens:
            raise erro_licenca("nenhum manifesto")
        return itens


def entrega(pasta: Path, uso: str) -> tuple[dict,dict]:
    from .verify import _avaliar
    if uso == "avaliacao":
        raise erro_licenca("indique finalidade comercial para conferir entrega")
    p = politica()
    nome = p["id"]+".manifest.json"
    man = json.loads((pasta/nome).read_text())
    conferir(pasta, man, uso)
    arquivos = {nome, *comprovantes(man, uso), *(x["caminho"] for x in man["files"])}
    if {f.name for f in pasta.iterdir()} != arquivos or any((pasta/k).is_symlink() for k in arquivos):
        raise erro_licenca("conjunto de entrega incompleto ou extra")
    dados = {k:(pasta/k).read_bytes() for k in sorted(arquivos)}
    for k,b in dados.items():
        if k.endswith(".json") and any(x in b for x in (b"/home/",b"/mnt/",b"file:",b":\\\\")):
            raise erro_licenca("caminho privado no pacote")
    glb = inspecionar_glb(pasta/(p["id"]+".glb"))
    if glb["externos"] or not _avaliar(pasta,None)["ok"]:
        raise erro_licenca("falha de integridade ou vínculo externo")
    return dados, {"asset":p["id"],"finalidade":uso,"glb":glb,"manifesto":resumo(man)}


def offline(arquivo: Path, uso: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(arquivo) as z:
        raiz = Path(tmp)
        if len(z.infolist()) > 32 or sum(i.file_size for i in z.infolist()) > 16*1024**2 or z.testzip() is not None:
            raise erro_licenca("CRC inválido")
        for i in z.infolist():
            if (i.filename in ("",".","..") or "/" in i.filename or "\\" in i.filename or
                    i.file_size > 16*1024**2 or i.is_dir() or (raiz/i.filename).exists()):
                raise erro_licenca("entrada ZIP inválida")
            (raiz/i.filename).write_bytes(z.read(i))
        dados, rel = entrega(raiz,uso)
        from io import BytesIO
        canonico = BytesIO()
        with zipfile.ZipFile(canonico,"w") as original:
            for nome,b in dados.items():
                original.writestr(zipfile.ZipInfo(nome), b)
        if arquivo.stat().st_size != canonico.tell() or arquivo.read_bytes() != canonico.getvalue():
            raise erro_licenca("estrutura ZIP divergente")
        return dict(rel, arquivo_sha256=sha(arquivo))


def empacotar(pasta: Path, uso: str) -> dict:
    from .publicacao import coordenar
    with coordenar(pasta, "audit-licenses"):
        dados, _ = entrega(pasta, uso)
    destino = paths.raiz_estado() / "entregas"
    destino.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=destino) as tmp:
        f = Path(tmp)/"prova.zip"
        with zipfile.ZipFile(f,"x") as z:
            for nome,b in dados.items():
                z.writestr(zipfile.ZipInfo(nome),b)
        rel = offline(f,uso)
        nome = rel["arquivo_sha256"]+".zip"
        f.replace(destino/nome)
        return dict(rel, pacote="entregas/"+nome)


def auditar(args) -> tuple[dict,int]:
    p = politica()
    uso = args.finalidade
    rel = {"schema":"forge3d/audit@1","politica":resumo(p),"finalidade":uso}
    try:
        if args.rastros and not args.completo:
            raise erro_licenca("rastros exigem inventário completo")
        if args.zip:
            rel["entrega"] = offline(Path(args.zip),uso)
        elif args.pacote:
            rel["entrega"] = empacotar(Path(args.pacote).resolve(),uso)
        elif args.destino:
            if uso == "avaliacao":
                rel["ativos"] = relatar_ativos(Path(args.destino).resolve())
            else:
                pasta = Path(args.destino).resolve()
                ativos = relatar_ativos(pasta)
                negados = [{"id": a["asset"], "motivos": a["usos"][uso]["bloqueios"]} for a in ativos
                           if a["usos"][uso]["estado"] != "verificado"]
                if negados:
                    raise erro_licenca("entrega bloqueada para " + uso, itens=negados)
                from .publicacao import coordenar
                with coordenar(pasta, "audit-licenses"):
                    _,rel["entrega"] = entrega(pasta,uso)
        else:
            from .licencas import novas_dependencias
            raiz = paths.raiz_dados()
            if args.ci:
                problemas = novas_dependencias(raiz)
                if problemas:
                    raise erro_licenca("dependência sem revisão", motivos=problemas)
            sbom = inventario(raiz,args.completo)
            if args.rastros:
                from .inventario import processos
                sbom["processos"] = processos(Path(args.rastros), raiz/"tools/raster_uv.py")
            rel["sbom"] = sbom
            rel["rotas"] = {k: {u:{"bloqueios":v} for u in USOS} for k,v in p["pendentes"].items()}
            for usos in rel["rotas"].values():
                usos["avaliacao"] = {"estado":"revisar permissão privada", "pendencias":usos["avaliacao"]["bloqueios"]}
            rel["rotas"]["fixture"] = {u:{"bloqueios":avaliar(p,"primitiva",u)} for u in USOS}
            rel["restritos_instalados"] = {k:[x["id"] for x in dist if x["id"] in p["restritos"]]
                                            for k,dist in sbom["ambientes"].items()}
            if uso != "avaliacao":
                raise erro_licenca("inventário não autoriza ativos, confira a entrega")
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile, RuntimeError) as e:
        raise erro_licenca("entrega ou evidência inválida", falha=type(e).__name__) from e
    return {**rel,"exit":0},0


def argumentos(sub):
    a = sub.add_parser("audit-licenses", help="inventário e verificação de licença por finalidade")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--completo",action="store_true")
    g.add_argument("--ci",action="store_true")
    for k in ("destino","pacote","zip"):
        g.add_argument("--"+k)
    a.add_argument("--rastros", help="diretório de registros privados, com --completo")
    a.add_argument("--finalidade",choices=USOS,default="avaliacao")
    a.add_argument("--json",action="store_true")
