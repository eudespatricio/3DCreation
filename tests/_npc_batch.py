import json
import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "blender"))


sys.path.insert(0, os.path.dirname(__file__))
from _npc_geometria import run_g2_case, run_g3_600x_edge_case, run_g3_bun_cases
from _npc_skin import run_aneis_juntas_contract, run_burly_r15_case, run_g6_heavy_head, run_godot_non_regression

cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
out = {}
for nome, fn in (
    ("g2_explorador_base", lambda: run_g2_case("explorador", "base", False)),
    ("g2_explorador_centro", lambda: run_g2_case("explorador", "centro", False)),
    ("g2_guarda_base", lambda: run_g2_case("guarda_atento", "base", False)),
    ("g2_guarda_centro", lambda: run_g2_case("guarda_atento", "centro", False)),
    ("g2_escala_preservada", lambda: run_g2_case("explorador", "base", True)),
    ("g3_bun", run_g3_bun_cases),
    ("g3_600x", run_g3_600x_edge_case),
    ("g6_heavy_head", run_g6_heavy_head),
    ("burly_r15", lambda: run_burly_r15_case(False)),
    ("clad_r15", lambda: run_burly_r15_case(True)),
    ("aneis_juntas", run_aneis_juntas_contract),
    ("godot_non_reg", run_godot_non_regression),
):
    try:
        out[nome] = fn()
    except Exception:
        out[nome] = {"erro": traceback.format_exc()}
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps(out, default=str))
