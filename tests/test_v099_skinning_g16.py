"""V099 skinning g16. """

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from forge3d import animacao, post, profiles, qc
from tests.test_v099_def06_g16 import (
    RAIZ,
    _dist_hier_par,
    _multi_node_glb,
    _skinned_animated_glb,
)
from tests.test_v099_def06_g16 import (
    _isolar_forge3d as _isolar_forge3d,
)


def test_c3_autorig_pesos_coerencia_unitario() -> None:
    blender_dir = str(RAIZ / "blender")
    if blender_dir not in sys.path:
        sys.path.insert(0, blender_dir)
    import autorig_pesos_coerencia as apc

    assert apc.MAX_INFLUENCIAS_VERTICE == 3
    top3 = apc.normalizar_top_k([(0.5, "A"), (0.3, "B"), (0.15, "C"), (0.05, "D")], max_k=3)
    assert [n for n, _ in top3] == ["A", "B", "C"] and sum(w for _, w in top3) == pytest.approx(1.0, abs=1e-6)

    ossos_g = [
        {"nome": "Root", "pai": None}, {"nome": "Hips", "pai": "Root"}, {"nome": "Spine", "pai": "Hips"},
        {"nome": "Chest", "pai": "Spine"}, {"nome": "Neck", "pai": "Chest"}, {"nome": "Head", "pai": "Neck"},
        {"nome": "Shoulder.L", "pai": "Chest"}, {"nome": "UpperArm.L", "pai": "Shoulder.L"},
        {"nome": "LowerArm.L", "pai": "UpperArm.L"}, {"nome": "Hand.L", "pai": "LowerArm.L"},
        {"nome": "Shoulder.R", "pai": "Chest"}, {"nome": "UpperArm.R", "pai": "Shoulder.R"},
        {"nome": "LowerArm.R", "pai": "UpperArm.R"}, {"nome": "Hand.R", "pai": "LowerArm.R"},
        {"nome": "UpperLeg.L", "pai": "Hips"}, {"nome": "UpperLeg.R", "pai": "Hips"},
    ]
    _, dist_g, lca_g = apc.construir_hierarquia_ossos(ossos_g)
    assert lca_g("Head", "UpperArm.L") == "Chest"
    r_head = apc.filtrar_pesos_coerentes([(0.65, "Head"), (0.25, "Neck"), (0.10, "UpperArm.L")], dist_g, max_k=3)
    assert "UpperArm.L" not in dict(r_head) and sum(w for _, w in r_head) == pytest.approx(1.0, abs=1e-6)
    r_hips = apc.filtrar_pesos_coerentes([(0.55, "Hips"), (0.20, "Spine"), (0.15, "UpperLeg.L"), (0.08, "UpperLeg.R"), (0.25, "LowerArm.R")], dist_g, max_k=3)
    assert "LowerArm.R" not in dict(r_hips) and len(r_hips) <= 3 and sum(w for _, w in r_hips) == pytest.approx(1.0, abs=1e-6)

    ossos_r15 = [
        {"nome": "HumanoidRootPart", "pai": None}, {"nome": "LowerTorso", "pai": "HumanoidRootPart"},
        {"nome": "UpperTorso", "pai": "LowerTorso"}, {"nome": "LeftUpperArm", "pai": "UpperTorso"},
        {"nome": "LeftLowerArm", "pai": "LeftUpperArm"}, {"nome": "LeftHand", "pai": "LeftLowerArm"},
        {"nome": "LeftUpperLeg", "pai": "LowerTorso"}, {"nome": "RightUpperLeg", "pai": "LowerTorso"},
    ]
    _, dist_r15, _ = apc.construir_hierarquia_ossos(ossos_r15)
    r_hand = apc.filtrar_pesos_coerentes([(0.60, "LeftHand"), (0.30, "LeftUpperLeg"), (0.10, "LeftLowerArm")], dist_r15, max_k=3)
    assert "LeftUpperLeg" not in dict(r_hand) and "LeftHand" in dict(r_hand) and sum(w for _, w in r_hand) == pytest.approx(1.0, abs=1e-6)

    # Root / HumanoidRootPart NAO podem servir de atalho entre pernas ou bracos opostos
    ossos_at = [
        {"nome": "Root", "pai": None}, {"nome": "UpperLeg.L", "pai": "Root"}, {"nome": "UpperLeg.R", "pai": "Root"},
        {"nome": "HumanoidRootPart", "pai": None}, {"nome": "LeftUpperArm", "pai": "HumanoidRootPart"}, {"nome": "RightUpperArm", "pai": "HumanoidRootPart"},
    ]
    _, dist_at, lca_at = apc.construir_hierarquia_ossos(ossos_at)
    assert lca_at("UpperLeg.L", "UpperLeg.R") is None
    assert _dist_hier_par(dist_at, "UpperLeg.L", "UpperLeg.R") >= 3
    assert _dist_hier_par(dist_at, "LeftUpperArm", "RightUpperArm") >= 3
    assert dict(apc.filtrar_pesos_coerentes([(0.7, "UpperLeg.L"), (0.3, "UpperLeg.R")], dist_at, max_k=3)) == {"UpperLeg.L": pytest.approx(1.0, abs=1e-6)}


@pytest.mark.blender
def test_c3_autorig_blender_ombreiras_cinto_e_coerencia(tmp_path: Path) -> None:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")

    clipes = animacao.clipes(profiles.carregar("godot4-aa"), "godot-humanoid-aa@1", ["walk", "attack"])
    cfg_path, out_json, script = tmp_path / "cfg.json", tmp_path / "res.json", tmp_path / "run_c3.py"
    cfg_path.write_text(json.dumps({"blender_dir": str(RAIZ / "blender"), "clipes": clipes, "out_json": str(out_json)}), encoding="utf-8")
    script.write_text(
        """
import json, sys, bpy, bmesh
cfg = json.loads(open(sys.argv[-1], encoding="utf-8").read())
sys.path.insert(0, cfg["blender_dir"])
import autorig, autorig_pesos_coerencia as apc, postprocess

bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()
def add_box(target, cx, cy, cz, sx, sy, sz):
    for v in bmesh.ops.create_cube(target, size=1.0)["verts"]:
        v.co.x, v.co.y, v.co.z = v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz

for args in ((0,0,1.06,.28,.16,.56),(0,0,1.42,.11,.11,.14),(0,0,1.67,.20,.22,.34),(.11,0,.42,.13,.13,.84),(-.11,0,.42,.13,.13,.84),(.29,0,1.04,.10,.10,.68),(-.29,0,1.04,.10,.10,.68),(.45,0,1.58,.38,.18,.14),(-.45,0,1.58,.38,.18,.14)):
    add_box(bm, *args)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=2, use_grid_fill=True)
bm_belt = bmesh.new()
for cx, cy, sx, sy in ((0,.12,.36,.04),(0,-.12,.36,.04),(.18,0,.04,.22),(-.18,0,.04,.22)):
    add_box(bm_belt, cx, cy, 0.90, sx, sy, 0.08)
bmesh.ops.subdivide_edges(bm_belt, edges=list(bm_belt.edges), cuts=1, use_grid_fill=True)
me_belt = bpy.data.meshes.new("belt_tmp"); bm_belt.to_mesh(me_belt); bm_belt.free()
n_body = len(bm.verts); bm.from_mesh(me_belt); bpy.data.meshes.remove(me_belt)

me = bpy.data.meshes.new("hero_aa"); bm.to_mesh(me); bm.free()
obj = bpy.data.objects.new("hero_aa", me); bpy.context.collection.objects.link(obj)
rig_obj, _ = autorig.auto_rigar_humanoide(obj, "godot-humanoid-aa@1", postprocess.criar_armadura)
geradas = autorig.aplicar_animacoes_multi(rig_obj, cfg["clipes"])

_, dist_hier, _ = apc.construir_hierarquia_ossos([{"nome": b.name, "pai": b.parent.name if b.parent else None} for b in rig_obj.data.bones])
def _d(a, b):
    if (a, b) in dist_hier: return int(dist_hier[(a, b)])
    if (b, a) in dist_hier: return int(dist_hier[(b, a)])
    sub = dist_hier.get(a)
    return int(sub[b]) if isinstance(sub, dict) and b in sub else 999

zs = [v.co.z for v in obj.data.vertices]
h, neck_z, shoulder_z = max(zs) - min(zs), float(rig_obj.data.bones["Head"].head_local.z), float(rig_obj.data.bones["UpperArm.L"].head_local.z)
vgs = {vg.index: vg.name for vg in obj.vertex_groups}
arm_bones = {"UpperArm.L", "LowerArm.L", "Hand.L", "UpperArm.R", "LowerArm.R", "Hand.R"}
gt3 = pauldron_n = pauldron_head = belt_n = belt_arm = incoh = 0
for vi, v in enumerate(obj.data.vertices):
    names = [vgs[g.group] for g in v.groups if g.weight > 1e-6]
    gt3 += int(len(names) > 3)
    incoh += int(any(_d(names[i], names[j]) >= 3 for i in range(len(names)) for j in range(i + 1, len(names))))
    if abs(v.co.x) > 0.25 * h and v.co.z >= neck_z:
        pauldron_n += 1; pauldron_head += int("Head" in names)
    if vi >= n_body:
        belt_n += 1; belt_arm += int(any(n in arm_bones for n in names))
belt_max_z = max(obj.data.vertices[vi].co.z for vi in range(n_body, len(obj.data.vertices)))
open(cfg["out_json"], "w", encoding="utf-8").write(json.dumps({
    "geradas": geradas, "gt3": gt3, "pauldron_n": pauldron_n, "pauldron_head": pauldron_head,
    "belt_n": belt_n, "belt_arm": belt_arm, "incoh": incoh, "belt_max_z": belt_max_z, "shoulder_z": shoulder_z, "h": h,
}))
""",
        encoding="utf-8",
    )
    proc = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(cfg_path)], capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    res = json.loads(out_json.read_text(encoding="utf-8"))
    nomes_geradas = {g["nome"] if isinstance(g, dict) else g for g in res["geradas"]}
    assert nomes_geradas >= {"walk", "attack"} and res["pauldron_n"] > 0 and res["belt_n"] > 0
    assert res["belt_max_z"] < res["shoulder_z"] - 0.14 * res["h"]
    assert res["gt3"] == 0 and res["pauldron_head"] == 0 and res["belt_arm"] == 0 and res["incoh"] == 0, res


# ------------------------------------------------------------------ Contrato 4: Gate G16 (qc_deformacao & qc.verificar)
def test_c4_g16_constantes_e_nao_aplicavel(tmp_path: Path) -> None:
    from forge3d import qc_deformacao

    assert qc_deformacao.LIMIAR_G16_MAX_STRETCH == pytest.approx(8.5)
    assert qc_deformacao.LIMIAR_G16_FRAC_GT_2X == pytest.approx(0.01)
    assert qc_deformacao.LIMIAR_G16_FRAC_GT_3X == pytest.approx(0.0025)
    assert qc_deformacao.LIMIAR_G16_RIGIDO_MAX == pytest.approx(1.05)
    assert "G16" in qc.GATES

    perfil = profiles.carregar("godot4-aa")
    g_p, b_p = qc.ler_glb_bin(_multi_node_glb({"Box": ((0.0, 0.5, 0.0), (0.3, 0.5, 0.3))}))
    res_p = qc_deformacao.verificar_g16_deformacao(g_p, b_p, {"id": "p.01", "tipo": "prop_estatico"}, perfil, tmp_path, {}, {})
    assert res_p["id"] == "G16" and res_p["status"] == "ok" and res_p["medido"]["aplicavel"] is False

    g_na, b_na = qc.ler_glb_bin(_skinned_animated_glb(tear_def06=False, include_anim=False))
    res_na = qc_deformacao.verificar_g16_deformacao(g_na, b_na, {"id": "h.01", "auto_rig": True}, perfil, tmp_path, {}, {})
    assert res_na["id"] == "G16" and res_na["status"] == "ok" and res_na["medido"]["aplicavel"] is False


def test_c4_g16_skinned_rasgo_def06_vs_limpo_e_qc_verificar(tmp_path: Path) -> None:
    from forge3d import qc_deformacao

    perfil = profiles.carregar("godot4-aa")
    item_rig = {"id": "hero.skin.01", "tipo": "personagem_humanoide", "auto_rig": True, "esqueleto": "godot-humanoid-aa@1", "animacoes_base": ["walk"]}

    raw_tear = _skinned_animated_glb(tear_def06=True, rot_deg=90.0, include_anim=True)
    g_tear, b_tear = qc.ler_glb_bin(raw_tear)
    res_lbs = qc_deformacao.verificar_g16_deformacao(g_tear, b_tear, item_rig, perfil, tmp_path, {}, {})
    assert res_lbs["id"] == "G16" and res_lbs["status"] == "falhou" and res_lbs["codigo"] == "FORGE-E-QC"
    assert res_lbs["medido"]["aplicavel"] is True and float(res_lbs["medido"]["max_stretch"]) > qc_deformacao.LIMIAR_G16_MAX_STRETCH

    raw_ok = _skinned_animated_glb(tear_def06=False, rot_deg=35.0, include_anim=True)
    g_ok, b_ok = qc.ler_glb_bin(raw_ok)
    res_ok = qc_deformacao.verificar_g16_deformacao(g_ok, b_ok, item_rig, perfil, tmp_path, {}, {})
    assert res_ok["id"] == "G16" and res_ok["status"] == "ok" and res_ok["medido"]["aplicavel"] is True
    assert float(res_ok["medido"]["max_stretch"]) <= 1.2

    res_med = qc_deformacao.verificar_g16_deformacao(
        g_ok, b_ok, item_rig, perfil, tmp_path, {},
        {"deformacao_anim": {"max_stretch": 12.4, "frac_gt_2x": 0.03, "frac_gt_3x": 0.01}},
    )
    assert res_med["id"] == "G16" and res_med["status"] == "falhou" and res_med["codigo"] == "FORGE-E-QC"

    tear_path = tmp_path / "tear.glb"
    tear_path.write_bytes(raw_tear)
    rel = qc.verificar(
        {**item_rig, "altura_metros": 1.0, "pivot": "base", "limite_triangulos": 5000, "colisao": "none"},
        perfil, tmp_path, {"arquivos": [{"caminho": tear_path.name, "papel": "mesh", "nivel": 0, "triangulos": 24}], "medidas": {}},
    )
    g16 = next((g for g in rel["gates"] if g["id"] == "G16"), None)
    assert g16 is not None and g16["status"] == "falhou" and g16["codigo"] == "FORGE-E-QC" and rel["aprovado"] is False


def test_c4_g16_motor6d_rigido_valido_e_falhas(tmp_path: Path) -> None:
    from forge3d import qc_deformacao

    perfil = profiles.carregar("roblox-aa-80")
    g_main, b_main = qc.ler_glb_bin(_multi_node_glb({"Main": ((0.0, 0.5, 0.0), (0.3, 0.5, 0.3))}))
    partes = [{"nome": "LowerTorso", "arquivo": "LowerTorso.glb"}, {"nome": "UpperTorso", "arquivo": "UpperTorso.glb"}, {"nome": "Head", "arquivo": "Head.glb"}]
    comb_name = "hero_partes_combinadas.glb"
    item_m6d = {"id": "hero.m6d.01", "auto_rig": True, "esqueleto": "r15@1",
                "rig": {"modo": "motor6d", "esqueleto": "r15@1", "partes_combinadas": comb_name}, "partes": partes}
    resultado = {"arquivos": [{"caminho": "hero.glb", "papel": "mesh"}, {"caminho": comb_name, "papel": "partes_combinadas"}],
                 "partes": partes, "partes_combinadas": comb_name}
    comb_path = tmp_path / comb_name

    # 1) Valido watertight com todos os nos -> ok
    comb_path.write_bytes(_multi_node_glb({"LowerTorso": ((0, .3, 0), (.2, .3, .2)), "UpperTorso": ((0, .9, 0), (.2, .3, .2)), "Head": ((0, 1.4, 0), (.15, .15, .15))}))
    res_ok = qc_deformacao.verificar_g16_deformacao(g_main, b_main, item_m6d, perfil, tmp_path, resultado, {})
    assert res_ok["id"] == "G16" and res_ok["status"] == "ok" and res_ok["medido"]["modo"] == "motor6d_rigido"
    assert float(res_ok["medido"]["max_stretch"]) == pytest.approx(1.0)

    # 2) No de parte ausente -> falhou
    comb_path.write_bytes(_multi_node_glb({"LowerTorso": ((0, .3, 0), (.2, .3, .2)), "UpperTorso": ((0, .9, 0), (.2, .3, .2))}))
    res_node = qc_deformacao.verificar_g16_deformacao(g_main, b_main, item_m6d, perfil, tmp_path, resultado, {})
    assert res_node["status"] == "falhou" and res_node["codigo"] == "FORGE-E-QC"

    # 3) Geometria nao-manifold -> falhou
    comb_path.write_bytes(_multi_node_glb({"LowerTorso": ((0, .3, 0), (.2, .3, .2)), "UpperTorso": ((0, .9, 0), (.2, .3, .2)), "Head": ((0, 1.4, 0), (.15, .15, .15))}, non_manifold_node="Head"))
    res_nm = qc_deformacao.verificar_g16_deformacao(g_main, b_main, item_m6d, perfil, tmp_path, resultado, {})
    assert res_nm["status"] == "falhou" and res_nm["codigo"] == "FORGE-E-QC"

    # 4) Arquivo partes_combinadas.glb ausente -> falhou
    comb_path.unlink()
    res_miss = qc_deformacao.verificar_g16_deformacao(g_main, b_main, item_m6d, perfil, tmp_path, resultado, {})
    assert res_miss["status"] == "falhou" and res_miss["codigo"] == "FORGE-E-QC"
