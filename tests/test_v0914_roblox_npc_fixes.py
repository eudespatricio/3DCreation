"""Independent contract tests (v0.9.14, @pytest.mark.blender) for Roblox NPC fixes:
1. G2 pivot invariance after natural relaxed rest-pose bake (explorador / guarda_atento, base / centro, escala_preservada).
2. G3 UV texel-density spread guard (< 1000x) during head unwrap & priority boost on folded rear bun and ~600x pre-spread.
3. G6 r15@1 UpperArm ownership & deform bounds under heavy head+bun vertex mass (>= 40% verts).
4. r15@1 burly/clad hip (UpperLeg <-> LowerTorso) & shoulder (UpperTorso <-> UpperArm) smooth blending + G16 bounds.
5. 2-ring _suavizar_aneis_juntas isolation, L/R midline barrier, blocked pairs, and aneis=1 compatibility.
6. godot-humanoid@1 Chest / Shoulder.L / Shoulder.R non-regression & deform bounds.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from forge3d import animacao, config, post, profiles, qc
from forge3d.qc_gates import _avaliar_g2

RAIZ = Path(__file__).resolve().parents[1]
_BLENDER_DIR = RAIZ / "blender"

CORE_R15_LIMB_BONES = (
    "LeftUpperArm",
    "RightUpperArm",
    "LeftLowerArm",
    "RightLowerArm",
    "LeftHand",
    "RightHand",
    "LeftUpperLeg",
    "RightUpperLeg",
    "LeftLowerLeg",
    "RightLowerLeg",
    "LeftFoot",
    "RightFoot",
)
ARM_BONES = ("LeftUpperArm", "RightUpperArm", "LeftLowerArm", "RightLowerArm", "LeftHand", "RightHand")


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender



@pytest.fixture(scope="module")
def _bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    work = tmp_path_factory.mktemp("v0914_roblox_npc_fixes")
    perfil_roblox = profiles.carregar("roblox-aa-80")
    perfil_godot = profiles.carregar("godot4")
    cfg = {
        "blender_dir": str(_BLENDER_DIR),
        "work": str(work),
        "out_json": str(work / "out.json"),
        "perfil_roblox": perfil_roblox,
        "clipes_g6": animacao.clipes(perfil_roblox, "r15@1", ["idle", "walk", "cast", "jump", "attack", "block"]),
        "clipes_godot": animacao.clipes(perfil_godot, "godot-humanoid@1", ["idle", "walk", "cast", "jump", "attack", "block"]),
        "arm_bones": list(ARM_BONES),
    }
    (work / "cfg.json").write_text(json.dumps(cfg, default=str), encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).with_name("_npc_batch.py")),
            "--",
            str(work / "cfg.json"),
        ],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert proc.returncode == 0, (
        f"Blender v0.9.14 falhou:\nSTDOUT={proc.stdout[-3000:]}\nSTDERR={proc.stderr[-3000:]}"
    )
    return json.loads((work / "out.json").read_text(encoding="utf-8"))


def _cena(bundle: dict[str, Any], nome: str) -> dict[str, Any]:
    dados = bundle[nome]
    assert "erro" not in dados, f"cenario '{nome}' falhou no Blender:\n{dados.get('erro')}"
    return dados


@pytest.mark.blender
@pytest.mark.parametrize(
    ("cenario", "pivot_nome"),
    [
        ("g2_explorador_base", "base"),
        ("g2_explorador_centro", "centro"),
        ("g2_guarda_base", "base"),
        ("g2_guarda_centro", "centro"),
    ],
)
def test_g2_pivot_invariance_after_natural_relaxed_rest_bake(
    _bundle: dict[str, Any], cenario: str, pivot_nome: str
) -> None:
    c = _cena(_bundle, cenario)
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]
    for bname, cnt in c["cluster_counts"].items():
        assert cnt >= 5, f"cluster {bname} muito pequeno para verificacao: {cnt}"

    ab = c["aabb_after"]
    assert abs(ab["cx"]) <= 1e-4, f"{cenario}: AABB cx={ab['cx']}"
    assert abs(ab["cy"]) <= 1e-4, f"{cenario}: AABB cy={ab['cy']}"
    if pivot_nome == "base":
        assert abs(ab["min_z"]) <= 1e-4, f"{cenario}: AABB min_z={ab['min_z']}"
    else:
        assert abs(ab["cz"]) <= 1e-4, f"{cenario}: AABB cz={ab['cz']}"

    for bname in ("Head", "LeftHand", "RightHand"):
        assert c["drift"][bname] <= 0.08, f"{cenario}: drift {bname}={c['drift'][bname]}"
    assert c["head_offset"]["dx"] <= 0.08 and c["head_offset"]["dy"] <= 0.08, c["head_offset"]

    perfil = profiles.carregar("roblox-aa-80")
    escala = qc.escala_do_perfil(perfil)
    gltf, binario = qc.ler_glb_bin(Path(c["glb_path"]))
    info_glb = qc.analisar(gltf, binario)
    g2_gate, _ = _avaliar_g2(gltf, binario, c["item"], perfil, info_glb, {"bbox_m": info_glb["bbox_m"]}, escala, True)
    assert g2_gate["status"] == "ok", g2_gate


@pytest.mark.blender
def test_g2_escala_preservada_does_not_shift_pivot(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g2_escala_preservada")
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]
    bb, ab = c["aabb_before"], c["aabb_after"]
    assert abs(ab["min_z"] - bb["min_z"]) <= 0.02 and ab["min_z"] > 0.40, (bb, ab)
    assert abs(ab["cx"] - bb["cx"]) <= 0.15 and ab["cx"] > 0.30, (bb, ab)
    assert abs(ab["cy"] - bb["cy"]) <= 0.15 and ab["cy"] < -0.25, (bb, ab)
    for bname in ("Head", "LeftHand", "RightHand"):
        assert c["drift"][bname] <= 0.08, f"drift {bname}={c['drift'][bname]}"


@pytest.mark.blender
@pytest.mark.parametrize("modo", ["auto", "seq"])
def test_g3_uv_texel_density_guard_folded_rear_bun(_bundle: dict[str, Any], modo: str) -> None:
    c = _cena(_bundle, "g3_bun")
    assert c["n_bun_verts"] >= 30 and c["n_face_verts"] >= 30, c
    m = c[modo]
    assert m["has_uv"] is True
    assert m["n_tris"] >= 600 and m["n_tris_gt_1e6"] >= 600, m
    assert m["collapsed"] == 0 and m["out_of_range"] == 0 and m["overlapping"] is False, m
    assert m["spread"] < 1000.0, m


@pytest.mark.blender
def test_g3_uv_texel_density_guard_pre_boost_600x_edge_case(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g3_600x")
    assert c["n_polys"] >= 400
    pre, post_m = c["pre"], c["post"]
    assert pre["collapsed"] == 0 and pre["out_of_range"] == 0 and pre["overlapping"] is False, pre
    assert 500.0 <= pre["spread"] <= 700.0, f"pre-boost spread inesperado: {pre['spread']}"
    assert post_m["collapsed"] == 0 and post_m["out_of_range"] == 0 and post_m["overlapping"] is False, post_m
    assert post_m["spread"] < 1000.0, post_m


@pytest.mark.blender
def test_g6_r15_limb_ownership_and_deform_with_heavy_head_mass(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "g6_heavy_head")
    assert c["n_comps"] == 1, f"malha nao esta em superficie unica conectada: {c['n_comps']}"
    assert c["head_bun_share"] >= 0.40, f"cabeca+coque < 40% dos vertices: {c['head_bun_share']:.3f}"

    total = c["total_verts"]
    min_required = 0.008 * total
    dom = c["dom_counts"]
    for bname in CORE_R15_LIMB_BONES:
        assert dom.get(bname, 0) >= min_required, (
            f"osso {bname} tem {dom.get(bname, 0)}/{total} verts dominantes (< 0.8% = {min_required:.1f})"
        )

    assert c["n_midline_verts"] >= 10 and c["neck_midline_count"] >= 5, c
    assert c["max_midline_arm_weight"] <= 0.05, c
    assert c["max_stretch"] <= 8.5, f"max_stretch={c['max_stretch']}"


@pytest.mark.blender
def test_r15_burly_hip_transition_smoothness_and_seed_guard(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "burly_r15")
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]

    sc = c["seed_checks"]
    assert sc["above_near"] is False, f"semente LeftUpperLeg aceitou acima de leg_top_z+0.02h: {sc}"
    assert sc["above_far"] is False, f"semente LeftUpperLeg aceitou muito acima do quadril: {sc}"
    assert sc["below_ok"] is True, f"semente LeftUpperLeg rejeitou coxa valida: {sc}"

    for lado in ("hip_l", "hip_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 20 and tr["n_edges"] >= 15, f"{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{lado} sem sobreposicao suave LowerTorso<->UpperLeg: {tr}"
        assert tr["n_binary_cliffs"] == 0, f"{lado} tem degrau binario 0->1: {tr}"
        assert tr["max_jump_a"] <= 0.70, f"{lado} salto LowerTorso={tr['max_jump_a']:.3f}: {tr}"
        assert tr["max_jump_b"] <= 0.70, f"{lado} salto UpperLeg={tr['max_jump_b']:.3f}: {tr}"


@pytest.mark.blender
@pytest.mark.parametrize("cenario", ["burly_r15", "clad_r15"])
def test_r15_burly_clad_shoulder_transition_and_g16(_bundle: dict[str, Any], cenario: str) -> None:
    c = _cena(_bundle, cenario)
    assert c["pose_natural"].get("aplicado") is True, c["pose_natural"]

    for lado in ("sh_l", "sh_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 20 and tr["n_edges"] >= 15, f"{cenario}.{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{cenario}.{lado} sem sobreposicao suave UpperTorso<->UpperArm: {tr}"
        assert tr["n_binary_cliffs"] == 0, f"{cenario}.{lado} tem degrau binario 0->1: {tr}"
        assert tr["max_jump_a"] <= 0.75, f"{cenario}.{lado} salto UpperTorso={tr['max_jump_a']:.3f}: {tr}"
        assert tr["max_jump_b"] <= 0.75, f"{cenario}.{lado} salto UpperArm={tr['max_jump_b']:.3f}: {tr}"

    df = c["deform"]
    assert df is not None and df["arestas_avaliadas"] >= 500, df
    assert df["max_stretch"] <= 8.5, f"{cenario}: G16 max_stretch={df['max_stretch']}"
    assert df["frac_gt_20"] <= 0.01, f"{cenario}: G16 frac_gt_20={df['frac_gt_20']}"
    assert df["frac_gt_30"] <= 0.0025, f"{cenario}: G16 frac_gt_30={df['frac_gt_30']}"


@pytest.mark.blender
def test_suavizar_aneis_juntas_2ring_isolation_and_blocked_pairs(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "aneis_juntas")
    a1, a2 = c["a1"], c["a2"]

    # Default aneis=1: ring 1 (1, 4) receives neighbor weight, ring 2 (0, 5) stays untouched at 1.0
    assert a1["1"].get("LeftUpperArm", 0.0) > 0.01, a1["1"]
    assert a1["4"].get("UpperTorso", 0.0) > 0.01, a1["4"]
    assert a1["0"].get("LeftUpperArm", 0.0) == 0.0 and a1["0"].get("UpperTorso", 0.0) == pytest.approx(1.0), a1["0"]
    assert a1["5"].get("UpperTorso", 0.0) == 0.0 and a1["5"].get("LeftUpperArm", 0.0) == pytest.approx(1.0), a1["5"]

    # aneis=2: ring 2 (0, 5) receives smooth cross-joint bleed while keeping L/R & blocked-pair isolation
    assert a2["0"].get("LeftUpperArm", 0.0) > 0.005, a2["0"]
    assert a2["5"].get("UpperTorso", 0.0) > 0.005, a2["5"]

    # Midline L/R barrier enforced by permitido_fn even across 2 rings
    assert a2["6"].get("RightUpperArm", 0.0) == 0.0, f"v6 (-X) recebeu RightUpperArm: {a2['6']}"
    assert a2["7"].get("LeftUpperArm", 0.0) == 0.0, f"v7 (+X) recebeu LeftUpperArm: {a2['7']}"

    # Blocked pairs UpperTorso <-> Head and Chest <-> Head never cross-bleed
    assert a2["10"].get("Head", 0.0) == 0.0 and a2["11"].get("UpperTorso", 0.0) == 0.0, (a2["10"], a2["11"])
    gh = c["godot_chest_head"]
    assert gh["0"].get("Head", 0.0) == 0.0 and gh["1"].get("Chest", 0.0) == 0.0, gh
    assert gh["0"].get("Shoulder.L", 0.0) > 0.05, gh["0"]


@pytest.mark.blender
def test_godot_humanoid_chest_shoulder_non_regression(_bundle: dict[str, Any]) -> None:
    c = _cena(_bundle, "godot_non_reg")
    r15_only = {"LowerTorso", "UpperTorso", "LeftUpperArm", "RightUpperArm", "LeftUpperLeg", "RightUpperLeg"}
    assert not (set(c["vg_names"]) & r15_only), f"vazamento R15 em godot-humanoid@1: {c['vg_names']}"
    assert not (set(c["bone_names"]) & r15_only), f"ossos R15 em godot-humanoid@1: {c['bone_names']}"

    total = c["total_verts"]
    dom = c["dom_counts"]
    for bname in ("Chest", "Shoulder.L", "Shoulder.R", "UpperArm.L", "UpperArm.R", "UpperLeg.L", "UpperLeg.R"):
        assert dom.get(bname, 0) >= 0.005 * total, f"{bname} com poucos vertices ({dom.get(bname, 0)}/{total})"

    assert c["wrong_side_l"] == 0 and c["wrong_side_r"] == 0, c
    assert c["max_midline_arm_weight"] <= 0.05, c

    for lado in ("chest_sh_l", "chest_sh_r"):
        tr = c[lado]
        assert tr["n_reg"] >= 15 and tr["n_binary_cliffs"] == 0, f"{lado}: {tr}"
        assert tr["n_overlap"] >= 4, f"{lado} sem sobreposicao Chest<->Shoulder/Arm: {tr}"

    df = c["deform"]
    assert df is not None and df["arestas_avaliadas"] >= 500, df
    assert df["max_stretch"] <= 8.5, f"godot G16 max_stretch={df['max_stretch']}"
    assert df["frac_gt_20"] <= 0.01, f"godot G16 frac_gt_20={df['frac_gt_20']}"
    assert df["frac_gt_30"] <= 0.0025, f"godot G16 frac_gt_30={df['frac_gt_30']}"
