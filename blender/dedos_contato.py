"""Continuidade anatômica. Funções puras para o rig e para a bancada GLB."""


def familias_unidas(nomes, arestas):
    """Recebe dominantes de falanges de um mesmo lado, já filtradas por distância."""
    unidas = set()
    for i, j in arestas:
        a, b = nomes[i][:-3], nomes[j][:-3]
        if a != b:
            unidas.update((a, b))
    return unidas


_CADEIAS = {
    "UpperLeg.L": ("LowerLeg.L", "Hips"),
    "UpperLeg.R": ("LowerLeg.R", "Hips"),
    "LeftUpperLeg": ("LeftLowerLeg", "LowerTorso"),
    "RightUpperLeg": ("RightLowerLeg", "LowerTorso"),
}


def regularizar_joelhos(pesos, adj, altura):
    """Atenua degraus no lado femoral, mantendo a influência do quadril e a soma.

    Só aplica difusão em arestas curtas da mesma cadeia. Impede a difusão para
    a pelvis, outra perna, pé ou acessório isolado. Duas passagens simultâneas.
    """
    if altura <= 0:
        return
    cadeia = {}
    for i, ws in pesos.items():
        if not ws or ws[0][0] not in _CADEIAS:
            continue
        coxa = ws[0][0]
        canela, quadril = _CADEIAS[coxa]
        if all(n in (coxa, canela, quadril) for n, _ in ws):
            cadeia[i] = coxa

    for _ in range(2):
        novos = {}
        for i, coxa in cadeia.items():
            canela, quadril = _CADEIAS[coxa]
            linha = dict(pesos[i])
            atual = linha.get(canela, 0.)
            vizinhos = []
            for j, distancia in adj[i]:
                if cadeia.get(j) != coxa or not 0 < distancia < .025 * altura:
                    continue
                delta = dict(pesos[j]).get(canela, 0.) - atual
                excesso = abs(delta) - 12 * distancia / altura
                if excesso > 0:
                    vizinhos.append(excesso if delta > 0 else -excesso)
            if not vizinhos:
                continue
            livre = linha[coxa]+atual
            alvo = max(0., min(livre*.5, atual+.42*sum(vizinhos)/len(vizinhos)))
            linha[coxa], linha[canela] = livre-alvo, alvo
            novos[i] = sorted(((n, w) for n, w in linha.items() if w > 0), key=lambda par: -par[1])
        pesos.update(novos)


def anel_unico(arestas):
    """Só aceita um contorno de pulso fechado, simples e conexo."""
    grafo = {}
    for a, b in arestas:
        if a == b or b in grafo.get(a, ()):
            return False
        grafo.setdefault(a, set()).add(b)
        grafo.setdefault(b, set()).add(a)
    if len(grafo) < 6 or any(len(v) != 2 for v in grafo.values()):
        return False
    vistos = set()
    fila = [next(iter(grafo))]
    while fila:
        atual = fila.pop()
        if atual not in vistos:
            vistos.add(atual)
            fila.extend(grafo[atual] - vistos)
    return len(vistos) == len(grafo)


def suavizar_cintura_escapular(pesos, adj, altura, passos=7):
    """Suaviza saltos só nas cadeias superiores e sem transferir para outro braço."""
    if altura <= 0:
        return
    torso = {"Head", "Neck", "Chest", "UpperChest", "UpperTorso", "LowerTorso", "Spine", "Hips"}
    lados = (
        {"LeftHand", "Hand.L", "LeftUpperArm", "Shoulder.L", "UpperArm.L", "LowerArm.L", "LeftLowerArm"},
        {"RightHand", "Hand.R", "RightUpperArm", "Shoulder.R", "UpperArm.R", "LowerArm.R", "RightLowerArm"},
    )
    regioes = {}
    for i, ws in pesos.items():
        nomes = {n for n, _ in ws}
        if (
            not nomes
            or not any(
                "Arm" in k or "Shoulder" in k or "Torso" in k or k in ("Neck", "Head", "Chest", "UpperChest")
                for k in nomes
            )
            or nomes <= {"Hips", "LowerTorso"}
        ):
            continue
        for lado in lados:
            if nomes <= torso | lado:
                regioes[i] = lado if nomes & lado else set()
                break
    for _ in range(passos):
        novos = {}
        for i, lado in regioes.items():
            linha = dict(pesos[i])
            soma = {}
            total = 0.0
            for j, d in adj[i]:
                if j not in regioes or not 0 < d < 0.025 * altura or lado != regioes[j]:
                    continue
                outra = dict(pesos[j])
                salto = max(abs(linha.get(k, 0.0) - outra.get(k, 0.0)) for k in linha.keys() | outra.keys())
                ganho = 1.0 - 3.0 * d / altura / max(salto, 1.0e-9)
                if ganho <= 0.0:
                    continue
                for k, valor in outra.items():
                    soma[k] = soma.get(k, 0.0) + ganho * valor
                total += ganho
            if not total:
                continue
            t = 0.55 * min(1.0, total)
            mistura = [
                (k, (1 - t) * linha.get(k, 0.0) + t * soma.get(k, 0.0) / total)
                for k in sorted(linha.keys() | soma.keys())
            ]
            maiores = sorted(mistura, key=lambda item: -item[1])[:3]
            norma = sum(x for _, x in maiores)
            novos[i] = [(k, x / norma) for k, x in maiores if x > 0.0]
        pesos.update(novos)
    # Dilui a troca abrupta de terceira influência entre peito e antebraço.
    _atenuar_transicao(pesos)


def _atenuar_transicao(pesos):
    for i, ws in list(pesos.items()):
        if not ws:
            continue
        principal = ws[0][0]
        if principal not in ("UpperArm.L", "UpperArm.R"):
            continue
        lado = principal[-1]
        prox, dist = "Shoulder." + lado, "LowerArm." + lado
        linha = dict(ws)
        if prox not in linha:
            continue
        pc = linha.get("Chest", 0.0) * max(0.0, min(0.9, (linha[principal] - 0.35) * 3.0))
        pl = linha.get(dist, 0.0) * max(0.0, min(0.75, linha[prox] * 3.0))
        linha["Chest"] = linha.get("Chest", 0) - pc
        linha[dist] = linha.get(dist, 0) - pl
        linha[principal] += pl + 0.38 * pc
        linha[prox] += 0.62 * pc
        pesos[i] = sorted(((k, w) for k, w in linha.items() if w > 0), key=lambda x: -x[1])


def flexao_maos_livres(clipes, *, detalhado=False):
    """Ajuste opt-in estudado com as falanges MPFB em repouso, sem objeto na mão."""
    import copy

    fatores = {"1": 0.64, "2": 0.70, "3": 0.48} if detalhado else {"1": 0.85, "2": 0.72, "3": 0.48}
    cs = copy.deepcopy(clipes)
    for clip in cs:
        for key in clip["chaves"]:
            orig = {r["osso"]: r["graus"] for r in key["poses"]}
            for r in key["poses"]:
                k = r["osso"]
                if (
                    k[:-3] not in ("Thumb", "Index", "Middle", "Ring", "Little")
                    or k[-2:] not in (".R", ".L")
                    or k[-3] not in "123"
                ):
                    continue
                if k.endswith(".R") and clip["nome"] in ("idle", "walk", "run"):
                    r["graus"] = orig.get(k[:-1] + "L", r["graus"])
                r["graus"] *= fatores[k[-3]]
    return cs
