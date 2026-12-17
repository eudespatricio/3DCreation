"""Compara os nodeids realmente executados e a coleta, incluindo skips e interseções."""
from pathlib import Path
import json
import sys


def comparar(pasta):
    coleta = json.loads((pasta/"coleta.json").read_text())
    vistos: set[str] = set()
    falhos, repetidos, pulados = [], [], []
    for grupo in ("portoes","blender","captura","mpfb","raster","recursos","gpu"):
        arq = pasta/(grupo+".json")
        rel = json.loads(arq.read_text()) if arq.exists() else {}
        repetidos.extend(vistos.intersection(rel))
        vistos.update(rel)
        pulados.extend(k for k,v in rel.items() if "skipped" in v)
        falhos.extend(k for k,v in rel.items() if v != ["passed"]*3 and "skipped" not in v)
        print(grupo, len(rel))
    resultado = dict(coletados=len(coleta), observados=len(vistos), faltam=sorted(set(coleta)-vistos),
                     extras=sorted(vistos-set(coleta)), repetidos=repetidos, falhos=falhos, skips=pulados)
    matriz = pasta / "blender43.json"
    if matriz.exists():
        outra = json.loads(matriz.read_text())
        base = json.loads((pasta / "blender.json").read_text())
        resultado["diferencas_43"] = sorted(set(base) ^ set(outra))
        resultado["incompletos_43"] = sorted(k for k, v in outra.items() if v != ["passed"] * 3)
        print("blender43", len(outra))
    print(json.dumps(resultado,ensure_ascii=False,indent=2))
    return int(any(v for v in resultado.values() if isinstance(v,list)))


if __name__ == "__main__":
    sys.exit(comparar(Path(sys.argv[1])))
