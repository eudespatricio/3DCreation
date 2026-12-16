"""Releitura offline de LOD0 publicado. Não publica, não substitui verify ou exame artístico."""

import argparse
import hashlib
import json
import time
from pathlib import Path

from forge3d.qc_deformacao import _medir_deformacao_glb_lbs
from forge3d.qc_geom import topologia
from forge3d.qc_glb import ler_glb_bin, malha


def medir(caminho):
    if caminho is None:
        return {"estado": "sem fixture"}
    inicio = time.monotonic()
    p = Path(caminho).expanduser()
    m = json.loads(p.read_text())
    if not m["qc"]["aprovado"]:
        raise ValueError("QC de origem recusado")
    f, = [item for item in m["files"] if item["papel"] == "mesh"]
    arquivo = p.parent / f["caminho"]
    if arquivo.is_symlink() or arquivo.resolve().parent != p.parent.resolve():
        raise ValueError("arquivo externo")
    data = arquivo.read_bytes()
    if "sha256:" + hashlib.sha256(data).hexdigest() != f["sha256"]:
        raise ValueError("hash divergente")
    gltf, buf = ler_glb_bin(data)
    pts, tris = malha(gltf, buf)
    topo = topologia(pts, tris)
    anim = len(gltf.get("animations", []))
    deform = _medir_deformacao_glb_lbs(gltf, buf) if anim and gltf.get("skins") else None
    return dict(estado="medido", perfil=m["perfil"], versao=m["pipeline_version"], id=m["asset_id"],
                sha256=f["sha256"], bytes=len(data), triangulos=len(tris), vertices=len(pts),
                materiais=len(gltf.get("materials", [])), clipes=anim, topologia=topo,
                g16=deform, leitura_s=round(time.monotonic()-inicio, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matriz", type=Path, help="JSON com caminho de manifesto ou null por classe")
    args = parser.parse_args()
    saida = {}
    falhou = False
    for classe, path in json.loads(args.matriz.read_text()).items():
        try:
            saida[classe] = medir(path)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            saida[classe] = {"estado": "erro", "motivo": str(exc)}
            falhou = True
    print(json.dumps(saida, indent=2))
    raise SystemExit(int(falhou))
