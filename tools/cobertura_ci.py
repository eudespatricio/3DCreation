"""Reconcilia coleta, fases de execução e matriz obrigatória das duas versões Godot."""
from pathlib import Path
import json
import sys

GRUPOS = ("portoes", "blender", "captura", "mpfb", "raster", "recursos", "gpu")


def comparar(pasta):
    invalidos = []

    def ler(grupo, tipo):
        try:
            dados = json.loads((pasta / (grupo + ".json")).read_text())
            if isinstance(dados, tipo) and dados and all(isinstance(k, str) and k for k in dados):
                return dados
        except (OSError, ValueError):
            pass
        invalidos.append(grupo)
        return tipo()

    coleta = ler("coleta", list)
    vistos: set[str] = set()
    falhos, repetidos, pulados = [], [], []
    grupos = {g: ler(g, dict) for g in (*GRUPOS, "blender43")}
    for grupo in GRUPOS:
        rel = grupos[grupo]
        repetidos.extend(vistos.intersection(rel))
        vistos.update(rel)
        for k, fases in rel.items():
            if isinstance(fases, list) and "skipped" in fases:
                pulados.append(k)
            elif fases != ["passed"] * 3:
                falhos.append(k)
        print(grupo, len(rel))
    outra = grupos["blender43"]
    print("blender43", len(outra))
    resultado = dict(
        coletados=len(coleta), observados=len(vistos), relatorios_ausentes_vazios_ou_invalidos=invalidos,
        coleta_duplicada=len(set(coleta)) != len(coleta), faltam=sorted(set(coleta) - vistos),
        extras=sorted(vistos - set(coleta)), repetidos=sorted(repetidos), falhos=sorted(falhos),
        skips=sorted(pulados), diferencas_43=sorted(set(grupos["blender"]) ^ set(outra)),
        incompletos_43=sorted(k for k, v in outra.items() if v != ["passed"] * 3),
    )
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return int(any(v for k, v in resultado.items() if k not in ("coletados", "observados")))


if __name__ == "__main__":
    sys.exit(comparar(Path(sys.argv[1])))
