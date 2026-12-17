"""Seleção explícita por processo e por item. Não persiste índices entre malhas."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import importlib
import os
from pathlib import Path

_atual = ContextVar("anatomia", default=None)
ACOES = {"idle", "walk", "run", "attack", "slash_combo", "cast", "block", "death"}


def selecionar(job, modo):
    item = job["item"]
    tags = set(item.get("tags", ()))
    if modo not in {"apoio", "livres", "protegida", "modular", "premium", "solida"}:
        return "", "desativado"
    if item.get("tipo") != "personagem_humanoide" or item.get("animacoes"):
        return "", "tipo ou movimento externo"
    if any(c["nome"] not in ACOES for c in job.get("clipes", ())):
        return "", "ação fora do conjunto corporal"
    esq = item.get("esqueleto") or (item.get("rig") or {}).get("esqueleto")
    if esq not in {"godot-humanoid-aa@1", "r15@1"}:
        return "", "esqueleto sem calibração"
    if modo == "premium" and (esq != "godot-humanoid-aa@1" or (item.get("limite_triangulos") or 0) < 30000):
        return "", "perfil ou orçamento fora da linha detalhada"
    if modo == "modular":
        if not item.get("template_humanoide"):
            return "", "sem template"
        return modo, "template com pose original e apoio procedural"
    if modo == "apoio":
        return modo, "somente locomoção procedural"
    protegida = tags & {"luvas", "luva", "gloves", "dedos_unidos"}
    if modo == "solida":
        if protegida or "corpo_solido" not in tags or item.get("parte") not in (None, "", "corpo"):
            return "", "exige volume corporal contínuo declarado"
        if item.get("rota") != "import" or not item.get("auto_rig") or item.get("frente_origem") not in ("+Y", "-Y"):
            return "", "esperado corpo importado com orientação"
        if not 1.2 <= float(item.get("altura_metros") or 0) <= 2.4:
            return "", "escala fora do domínio"
        return modo, "examinar casca"
    if modo == "protegida":
        if not protegida or not item.get("auto_rig") or item.get("rota") != "import":
            return "", "esperada luva ou mão unida em malha de importação sem rig"
        if item.get("frente_origem") not in ("+Y", "-Y") or not 1.2 <= float(item.get("altura_metros") or 0) <= 2.4:
            return "", "orientação ou escala fora do domínio"
        return modo, "preservar luva e suavizar pesos de ombro e braço"
    if protegida or tags & {"punho", "grip"}:
        return "", "mão protegida ou ocupada"
    if "maos_livres" not in tags:
        return "", "sem inspeção explícita de mãos livres"
    if not item.get("auto_rig") or item.get("rota") != "import" or item.get("frente_origem") not in ("+Y", "-Y"):
        return "", "origem sem orientação ou rig incompatível"
    if not item.get("origem_textura") or not 1.2 <= float(item.get("altura_metros") or 0) <= 2.4:
        return "", "escala ou textura fora do domínio"
    return modo, "verificar topologia"


@contextmanager
def contexto(job):
    modo, motivo = selecionar(job, os.getenv("FORGE3D_ANATOMIA", ""))
    if modo:
        try:
            importlib.import_module("numpy")
        except ImportError:
            modo, motivo = "", "NumPy indisponível no Blender"
    info = {"anatomia": {"modo": modo, "motivo": motivo}} if motivo != "desativado" else {}
    token = _atual.set(dict(modo=modo, info=info))
    try:
        yield
    finally:
        _atual.reset(token)


def por_item(func):
    @wraps(func)
    def executar(job):
        with contexto(job):
            return func(job)
    return executar


def estado():
    return _atual.get() or {}


def enxerto(obj):
    d = estado()
    return d.get("dados") if d.get("obj") == obj else None


def proporcoes(marcos, altura, detalhado):
    from mathutils import Vector

    comprimentos = []
    for lado, sinal in (("L", -1), ("R", 1)):
        br = marcos["braco_" + lado]
        p, t, e = (Vector(br[k]) for k in ("wrist", "tip", "elbow"))
        p = p.lerp(t, -0.30 if detalhado else -0.32)
        u = t - p
        if not 0.045 < u.length / altura < 0.16 or not u.dot(p - e) > 0:
            raise ValueError("punho sem extensão")
        if p.x * sinal < 0.13 * altura or abs(u.normalized().y) > 0.65:
            raise ValueError("punho interno ou mão fora do plano frontal")
        comprimentos.append(u.length)
        br["wrist"] = tuple(p)
    if max(comprimentos) > min(comprimentos) * 1.35:
        raise ValueError("assimetria de punhos")


def preparar_low(obj, ctx, info, alpha, bruto, rig, cfg, retopo, decimar, uv):
    import bpy
    if __package__:
        from . import postprocess_bruto as br, autorig, maos_template as mt
    else:
        import postprocess_bruto as br
        import autorig
        import maos_template as mt

    def comum():
        return br._preparar_low_antes_escala(obj, ctx, info, alpha, bruto, rig, cfg, retopo, decimar, uv)

    d = estado()
    if d.get("modo") == "solida":
        if __package__:
            from .corpo_solido import reconstruir
        else:
            from corpo_solido import reconstruir
        try:
            if rig or alpha or ctx.get("eh_armadura_modular") or bruto.get("armadura_modular"):
                raise ValueError("não reconstruir rig, recorte ou armadura modular")
            info["anatomia"]["exterior"] = reconstruir(obj)
            d["solido"] = obj
            info["anatomia"]["motivo"] = "reconstruída a superfície externa"
        except ValueError as exc:
            info["anatomia"]["motivo"] = str(exc)
        return comum()
    if d.get("modo") not in ("livres", "premium"):
        return comum()
    raiz = Path(os.getenv("FORGE3D_MPFB_DADOS", ""))
    try:
        if rig or alpha or ctx.get("eh_armadura_modular") or ctx["limite_tris"] < 15000:
            raise ValueError("rig existente, acessório, transparência ou orçamento insuficiente")
        if not raiz.is_absolute():
            raise ValueError("diretório MPFB ausente")
        template = mt.carregar(raiz)
    except (OSError, ValueError) as exc:
        info["anatomia"]["motivo"] = str(exc) if isinstance(exc, ValueError) else "MPFB indisponível"
        return comum()

    detalhado = ctx["limite_tris"] >= 30000
    alvo = ctx["limite_tris"] - (4800 if detalhado else 0)
    original = obj.data
    obj.data = original.copy()
    tentativa = {}

    def montar(o, **kw):
        m = autorig.estimar_marcos(o)
        proporcoes(m, o.dimensions.z, detalhado)
        fracao = 0.52 if d["modo"] == "premium" else (0.76 if detalhado else 0.19)
        rows, bones, diag = mt.adaptar(o, m, template, fracao)
        if diag["faces"] > ctx["limite_tris"] or diag["volume"] <= 0:
            raise ValueError("volume ou orçamento incompatível")
        for lado in "LR":
            m["braco_" + lado]["wrist"] = tuple(diag[lado]["base"])
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        for face in o.data.polygons:
            face.use_smooth = True
        pts = [tuple(v.co) for v in o.data.vertices]
        res = uv(o, **kw)
        if pts != [tuple(v.co) for v in o.data.vertices]:
            raise ValueError("UV mudou a ordem dos vértices")
        d.update(obj=o, dados=dict(rows=rows, bones=bones, m=m))
        tentativa["maos_template"] = diag
        return res

    try:
        resposta = br._preparar_low_antes_escala(
            obj, dict(ctx, limite_tris=alvo), tentativa, alpha, bruto, rig, cfg, retopo, decimar, montar
        )
    except (ValueError, RuntimeError, ArithmeticError, IndexError, KeyError) as exc:
        d.pop("dados", None)
        br._rp._trocar_mesh_seguro(obj, original)
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        info["anatomia"]["motivo"] = str(exc)
        return comum()
    if original.users == 0:
        bpy.data.meshes.remove(original)
    info.update(tentativa)
    info["anatomia"]["motivo"] = "mãos adaptadas"
    return resposta


def usa_apoio(obj):
    """Só a reconstrução aceita deve mudar o movimento de um corpo sólido."""
    d = estado()
    if d.get("modo") == "solida":
        return obj is not None and d.get("solido") == obj
    return bool(enxerto(obj)) or d.get("modo") in ("apoio", "protegida", "modular")


def animar_com_apoio(obj, rig, job, perfil, animar):
    d = estado()
    cs = job["clipes"]
    if not usa_apoio(obj):
        return animar(rig, cs, perfil=perfil)
    import bpy
    if __package__:
        from .dedos_contato import flexao_maos_livres
        from .apoio_malha import apoiar
        from .locomocao import estabilizar
        from .queda_corpo import resolver_queda
    else:
        from dedos_contato import flexao_maos_livres
        from apoio_malha import apoiar
        from locomocao import estabilizar
        from queda_corpo import resolver_queda

    poses = flexao_maos_livres(cs, detalhado=d["modo"] == "premium") if enxerto(obj) else cs
    resultado = animar(rig, poses, perfil=perfil)
    acoes = [bpy.data.actions[c["nome"]] for c in cs]
    unidade = 1 / float((perfil.get("unidades") or {}).get("escala_saida", 1))
    info = d["info"]["anatomia"]
    apoiar(obj, rig, acoes)
    for acao in acoes:
        if acao.name in ("walk", "run"):
            info[acao.name] = estabilizar(obj, rig, acao, unidade)
        elif acao.name == "death" and enxerto(obj):
            dados = resolver_queda(obj, rig, unidade, 0, detalhado=d["modo"] == "premium")
            info["queda"] = dados[max(dados)]["medidas"]
    return resultado


def regularizar_bracos_aa(pesos, adj, altura):
    """Evita transferir o salto de Shoulder para arestas curtas perto do cotovelo."""
    if __package__:
        from .dedos_contato import suavizar_cintura_escapular
    else:
        from dedos_contato import suavizar_cintura_escapular
    # Inclui a transição do peitoral ao braço sem deslocar vértices exclusivos do tronco.
    bracos = {f"{nome}.{lado}" for nome in ("Shoulder", "UpperArm", "LowerArm") for lado in "LR"}
    vizinhos = bracos | {"Chest", "Spine", "UpperChest", "Hand.L", "Hand.R"}
    regiao = {i: ws for i, ws in pesos.items()
              if any(n in bracos for n, _ in ws) and all(n in vizinhos for n, _ in ws)}
    suavizar_cintura_escapular(regiao, adj, altura)
    for i, ws in regiao.items():
        # Mantém exatamente a influência da mão e reserva seu espaço no limite glTF de quatro.
        fixos = [(k, x) for k, x in pesos[i] if k.startswith("Hand.")]
        livres = [(k, x) for k, x in ws if not k.startswith("Hand.")][:4-len(fixos)]
        total = sum(x for _, x in livres)
        if total > 0:
            restante = 1.0 - sum(x for _, x in fixos)
            pesos[i] = fixos + [(k, x * restante / total) for k, x in livres]
