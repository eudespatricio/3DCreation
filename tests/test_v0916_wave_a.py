"""Independent RED-phase unit/contract tests for Forge3D Wave A (v0.9.16)."""

from __future__ import annotations

import builtins
import gc
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import types
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge3d import animacao_pose, pipeline_overlap

RAIZ = Path(__file__).resolve().parents[1]
_REAL_HOME = Path.home()
_POST_IMPORT_MAT_GD = RAIZ / "addons" / "forge3d" / "post_import_materials.gd"
_GODOT_PROJ = RAIZ / "tools" / "godot_project"
_OPTIM_PATH = RAIZ / "tools" / "trellis2_optim.py"
_STEP_CACHE_PATH = RAIZ / "tools" / "trellis2_step_cache.py"


class _Vec3:
    def __init__(self, xyz=(0.0, 0.0, 0.0)) -> None:
        self.x, self.y, self.z = float(xyz[0]), float(xyz[1]), float(xyz[2])

    def __sub__(self, other: _Vec3) -> _Vec3:
        return _Vec3((self.x - other.x, self.y - other.y, self.z - other.z))

    def __add__(self, other: _Vec3) -> _Vec3:
        return _Vec3((self.x + other.x, self.y + other.y, self.z + other.z))

    @property
    def length(self) -> float:
        return (self.x * self.x + self.y * self.y + self.z * self.z) ** 0.5


@pytest.fixture()
def _autorig_mods(monkeypatch: pytest.MonkeyPatch):
    if "mathutils" not in sys.modules:
        mod_mu = types.ModuleType("mathutils")
        mod_mu.Vector = _Vec3  # type: ignore[attr-defined]
        mod_mu.Matrix = object  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "mathutils", mod_mu)
    if "bpy" not in sys.modules:
        monkeypatch.setitem(sys.modules, "bpy", types.ModuleType("bpy"))

    nomes = (
        "blender.autorig_const",
        "blender.autorig_marcos_tronco",
        "blender.autorig_pesos_coerencia",
        "blender.autorig_pesos_limites",
        "blender.autorig_grafo",
        "autorig_const",
        "autorig_marcos_tronco",
        "autorig_pesos_coerencia",
        "autorig_pesos_limites",
        "autorig_grafo",
    )
    pre = {n for n in nomes if n in sys.modules}
    from blender import autorig_grafo, autorig_marcos_tronco, autorig_pesos_limites

    try:
        yield autorig_marcos_tronco, autorig_grafo, autorig_pesos_limites
    finally:
        for n in nomes:
            if n not in pre:
                sys.modules.pop(n, None)


def _construir_malha_perfil(
    z_min: float,
    h: float,
    hw_fn,
    y_half_fn,
    dx_step: float = 0.015,
) -> tuple[list[_Vec3], list[tuple[int, int]]]:
    """Gera fatias conectadas nos eixos X/Y/Z em toda a banda do tronco."""
    coords: list[_Vec3] = []
    edges: list[tuple[int, int]] = []
    fracs = (0.47, 0.50, 0.53, 0.56, 0.59, 0.62, 0.65, 0.68, 0.71, 0.74, 0.77, 0.80, 0.83)
    prev_mid: int | None = None
    for f in fracs:
        z = z_min + f * h
        hw = float(hw_fn(f))
        yh = float(y_half_fn(f))
        ys = (-yh, -0.5 * yh, 0.0, 0.5 * yh, yh)
        n_half = max(3, int(round(hw / dx_step)))
        xs = [-hw + (2.0 * hw * k / (2 * n_half)) for k in range(2 * n_half + 1)]
        row_ids: list[list[int]] = []
        for y in ys:
            row: list[int] = []
            for x in xs:
                idx = len(coords)
                coords.append(_Vec3((x, y, z)))
                if row:
                    edges.append((row[-1], idx))
                row.append(idx)
            if row_ids:
                edges.extend(zip(row_ids[-1], row))
            row_ids.append(row)
        mid_idx = row_ids[len(ys) // 2][n_half]
        if prev_mid is not None:
            edges.append((prev_mid, mid_idx))
        prev_mid = mid_idx
    return coords, edges


# ------------------------------------------------------------------ 1. P0-1 Broad Shoulders & Chest Parity


def test_perfil_tronco_fatias_muscular_broad_shoulders_preserved(_autorig_mods) -> None:
    tronco, _, _ = _autorig_mods
    h, z_min = 2.40, 0.0

    def hw_muscular(f: float) -> float:
        if f <= 0.62:
            return 0.11 * h
        if f <= 0.65:
            return (0.11 + (0.13 - 0.11) * ((f - 0.62) / 0.03)) * h
        if f <= 0.77:
            return (0.13 + (0.18 - 0.13) * ((f - 0.65) / 0.12)) * h
        return 0.18 * h

    coords, edges = _construir_malha_perfil(z_min, h, hw_muscular, lambda _f: 0.10 * h)
    torso_hw, perfil = tronco._perfil_tronco_fatias(coords, edges, z_min, h)
    w_chest = tronco._largura_em_z(perfil, torso_hw, z_min + 0.74 * h)
    assert w_chest >= 0.155 * h, f"Broad muscular chest crushed flat: w={w_chest:.4f} (expected >= {0.155 * h:.4f})"


def test_perfil_tronco_fatias_regression_sudden_pauldron_still_capped(_autorig_mods) -> None:
    tronco, _, _ = _autorig_mods
    h, z_min = 1.74, 0.0

    def hw_pauldron(f: float) -> float:
        if f < 0.65:
            return 0.15
        if f <= 0.80:
            return 0.32
        return 0.14

    coords, edges = _construir_malha_perfil(z_min, h, hw_pauldron, lambda _f: 0.12)
    torso_hw, perfil = tronco._perfil_tronco_fatias(coords, edges, z_min, h)
    w_sh = tronco._largura_em_z(perfil, torso_hw, z_min + 0.75 * h)
    assert w_sh <= 0.20, f"Sudden pauldron leaked past cap: w={w_sh:.4f}"


def test_osso_permitido_chest_matches_uppertorso_parity_and_blocks_elbow_leak(_autorig_mods) -> None:
    _, grafo, limites = _autorig_mods
    h = 2.40
    m = {
        "z_min": 0.0,
        "altura": h,
        "cy": 0.0,
        "torso_hw": 0.36,
        "neck_hw": 0.09,
        "hip_z": 1.15,
        "spine_z": 1.27,
        "spine1_z": 1.39,
        "chest_z": 1.56,
        "chest_top_z": 1.82,
        "neck_z": 1.98,
        "head_top_z": 2.40,
        "knee_z": 0.58,
        "ankle_z": 0.14,
        "leg_x_L": -0.22,
        "leg_x_R": 0.22,
        "shoulder_z": 1.76,
        "shoulder_x_L": -0.43,
        "shoulder_x_R": 0.43,
        "elbow_x_L": -0.68,
        "elbow_x_R": 0.68,
        "braco_L": {"elbow": [-0.68, 0.0, 1.44], "wrist": [-0.88, 0.0, 1.12]},
        "braco_R": {"elbow": [0.68, 0.0, 1.44], "wrist": [0.88, 0.0, 1.12]},
    }
    b = limites._limites_anatomicos(m, tem_neck=True)
    assert b["arms_abducted"] == 1.0
    assert b["chest_z_min"] < b["arm_z_cut_lo"] < b["chest_z_max_collar"]

    vz_hi = b["arm_z_cut_lo"] + 0.05 * h
    vz_lo = b["arm_z_cut_lo"] - 0.02 * h
    assert vz_lo >= b["chest_z_min"]

    for sign in (-1.0, 1.0):
        vx_mid = sign * (b["tronco_max_x"] + 0.02 * h)
        assert grafo._osso_permitido("UpperTorso", _Vec3((vx_mid, 0.0, vz_hi)), m, False, True, b) is True
        assert grafo._osso_permitido("Chest", _Vec3((vx_mid, 0.0, vz_hi)), m, False, True, b) is True

        vx_out = sign * (b["tronco_max_x"] + 0.05 * h)
        assert grafo._osso_permitido("Chest", _Vec3((vx_out, 0.0, vz_hi)), m, False, True, b) is False

        vx_leak = sign * (b["tronco_max_x"] + 0.01 * h)
        assert grafo._osso_permitido("Chest", _Vec3((vx_leak, 0.0, vz_lo)), m, False, True, b) is False


# ------------------------------------------------------------------ 2. P1-3 Wide-Leg Gait & Tighter Heroine Stance


def test_calcular_aducao_perna_ancoras_wave_a_contracts() -> None:
    # Narrow rig (hip_ratio ~ 0.10): stays 0.0
    anc_narrow = {
        "Head": [0.0, 1.472, 0.0],
        "LeftUpperLeg": [-0.09, 0.806, 0.0],
        "RightUpperLeg": [0.09, 0.806, 0.0],
        "LeftFoot": [-0.09, 0.05, 0.0],
        "RightFoot": [0.09, 0.05, 0.0],
    }
    assert animacao_pose.calcular_aducao_perna_ancoras(anc_narrow, aducao_base_graus=4.5) == pytest.approx(0.0)

    # Medium/heroine rig (hip_ratio = 0.14, foot_ratio = 0.14): deadzone <= 0.115 & alvo_ratio ~ 0.068 -> > 0.0
    anc_heroine = {
        "Head": [0.0, 1.472, 0.0],
        "LeftUpperLeg": [-0.126, 0.806, 0.0],
        "RightUpperLeg": [0.126, 0.806, 0.0],
        "LeftFoot": [-0.126, 0.05, 0.0],
        "RightFoot": [0.126, 0.05, 0.0],
    }
    assert animacao_pose.calcular_aducao_perna_ancoras(anc_heroine, aducao_base_graus=4.5) > 0.0

    # Wide boss rig (h=2.40, UpperLeg/Foot at +-0.42, leg_len=1.05, hip_ratio=0.35): breaks 10.0 ceiling
    anc_boss = {
        "Head": [0.0, 1.946, 0.0],
        "LeftUpperLeg": [-0.42, 1.10, 0.0],
        "RightUpperLeg": [0.42, 1.10, 0.0],
        "LeftFoot": [-0.42, 0.05, 0.0],
        "RightFoot": [0.42, 0.05, 0.0],
    }
    boss_walk = animacao_pose.calcular_aducao_perna_ancoras(anc_boss, aducao_base_graus=4.5)
    boss_run = animacao_pose.calcular_aducao_perna_ancoras(anc_boss, aducao_base_graus=6.0)
    assert 10.0 < boss_walk <= 18.0, f"Wide boss walk adduction out of range: {boss_walk}"
    assert boss_walk - boss_run == pytest.approx(1.5, abs=0.05)

    # Splayed A-pose heroine (h=1.74, UpperLeg at +-0.18, Foot at +-0.25, foot_ratio ~ 0.29): > 7.0 deg
    anc_splayed = {
        "Head": [0.0, 1.4146, 0.0],
        "LeftUpperLeg": [-0.18, 0.90, 0.0],
        "RightUpperLeg": [0.18, 0.90, 0.0],
        "LeftFoot": [-0.25, 0.04, 0.0],
        "RightFoot": [0.25, 0.04, 0.0],
    }
    splayed_walk = animacao_pose.calcular_aducao_perna_ancoras(anc_splayed, aducao_base_graus=4.5)
    assert splayed_walk > 7.0, f"Splayed heroine adduction too small: {splayed_walk}"


# ------------------------------------------------------------------ 3. P1-2 Godot Emission Multiply & LOD1 Emissive


def _encontrar_godot() -> str | None:
    env_g = os.environ.get("FORGE3D_GODOT")
    if env_g and Path(env_g).is_file():
        return env_g
    if achado := shutil.which("godot"):
        return achado
    for base in (Path.home(), _REAL_HOME):
        cand = base / ".gemini" / "antigravity" / "bin" / "godot"
        if cand.is_file():
            return str(cand)
    return None


def test_godot_post_import_materials_emission_multiply_and_lod1_inheritance(tmp_path: Path) -> None:
    godot = _encontrar_godot()
    if not godot:
        pytest.skip("Godot 4 headless nao disponivel neste host")

    script = tmp_path / "check_wave_a_materials.gd"
    script.write_text(
        f"""extends SceneTree
const PostImportMaterials := preload({str(_POST_IMPORT_MAT_GD)!r})

func _fail(msg: String, n: Node = null) -> void:
\tprinterr("GODOT_WAVE_A_FAIL: " + msg)
\tif n != null:
\t\tn.free()
\tquit(1)

func _tex(c: Color) -> ImageTexture:
\tvar img := Image.create(8, 8, false, Image.FORMAT_RGBA8)
\timg.fill(c)
\treturn ImageTexture.create_from_image(img)

func _box_array_mesh(mat: Material) -> ArrayMesh:
\tvar bm := BoxMesh.new()
\tvar st := SurfaceTool.new()
\tst.create_from(bm, 0)
\tvar am := st.commit()
\tam.surface_set_material(0, mat)
\treturn am

func _initialize() -> void:
\tvar emb_tex := _tex(Color(0.15, 0.90, 1.0))
\tvar side_em := _tex(Color(1.0, 0.50, 0.10))

\t# 1. _copiar_base_material preserves emission_operator
\tvar src := StandardMaterial3D.new()
\tsrc.emission_enabled = true
\tsrc.emission = Color(0.2, 0.85, 1.0)
\tsrc.emission_texture = emb_tex
\tsrc.emission_energy_multiplier = 1.75
\tsrc.emission_operator = BaseMaterial3D.EMISSION_OP_MULTIPLY
\tvar dst := ORMMaterial3D.new()
\tPostImportMaterials._copiar_base_material(src, dst)
\tif dst.emission_operator != BaseMaterial3D.EMISSION_OP_MULTIPLY:
\t\t_fail("_copiar_base_material nao preservou emission_operator")
\t\treturn

\t# 2. _processar_material sets EMISSION_OP_MULTIPLY with sidecar OR embedded emission
\tvar raw_side := StandardMaterial3D.new()
\tvar out_side := PostImportMaterials._processar_material(raw_side, null, null, null, false, side_em) as BaseMaterial3D
\tif out_side == null or not out_side.emission_enabled or out_side.emission_operator != BaseMaterial3D.EMISSION_OP_MULTIPLY:
\t\t_fail("_processar_material com emissive_tex nao setou EMISSION_OP_MULTIPLY")
\t\treturn

\tvar raw_emb := StandardMaterial3D.new()
\traw_emb.emission_enabled = true
\traw_emb.emission_texture = emb_tex
\traw_emb.emission_operator = BaseMaterial3D.EMISSION_OP_ADD
\tvar out_emb := PostImportMaterials._processar_material(raw_emb, null, null, null, false, null) as BaseMaterial3D
\tif out_emb == null or out_emb.emission_operator != BaseMaterial3D.EMISSION_OP_MULTIPLY:
\t\t_fail("_processar_material com emission_texture embutida nao setou EMISSION_OP_MULTIPLY")
\t\treturn

\t# 3. LOD1 inherits LOD0 embedded emission when no external _emissive.png exists
\tvar root := Node3D.new()
\tvar mat_lod0 := StandardMaterial3D.new()
\tmat_lod0.emission_enabled = true
\tmat_lod0.emission = Color(0.25, 0.90, 1.0)
\tmat_lod0.emission_energy_multiplier = 1.60
\tmat_lod0.emission_texture = emb_tex
\tmat_lod0.emission_operator = BaseMaterial3D.EMISSION_OP_ADD

\tvar mi_lod0 := MeshInstance3D.new()
\tmi_lod0.name = "Heroi"
\tmi_lod0.mesh = _box_array_mesh(mat_lod0)
\troot.add_child(mi_lod0)

\tvar mat_lod1 := StandardMaterial3D.new()
\tmat_lod1.emission_enabled = false
\tmat_lod1.emission_texture = null
\tvar mi_lod1 := MeshInstance3D.new()
\tmi_lod1.name = "LOD1_Heroi"
\tmi_lod1.mesh = _box_array_mesh(mat_lod1)
\troot.add_child(mi_lod1)

\tPostImportMaterials._configurar_materiais(root, "", {{}}, {{}})

\tvar res0 := mi_lod0.mesh.surface_get_material(0) as BaseMaterial3D
\tvar res1 := mi_lod1.mesh.surface_get_material(0) as BaseMaterial3D
\tif res0 == null or res1 == null:
\t\t_fail("materiais nulos apos _configurar_materiais", root)
\t\treturn
\tif res0.emission_operator != BaseMaterial3D.EMISSION_OP_MULTIPLY:
\t\t_fail("LOD0 nao recebeu EMISSION_OP_MULTIPLY", root)
\t\treturn
\tif res1.emission_operator != BaseMaterial3D.EMISSION_OP_MULTIPLY:
\t\t_fail("LOD1 nao recebeu EMISSION_OP_MULTIPLY", root)
\t\treturn
\tif not res1.emission_enabled or res1.emission_texture != res0.emission_texture:
\t\t_fail("LOD1 nao herdou emission_texture de LOD0", root)
\t\treturn
\tif not res1.emission.is_equal_approx(res0.emission) or not is_equal_approx(res1.emission_energy_multiplier, res0.emission_energy_multiplier):
\t\t_fail("LOD1 nao herdou emission color/energy de LOD0", root)
\t\treturn

\troot.free()
\tprint("GODOT_WAVE_A_OK")
\tquit(0)
""",
        encoding="utf-8",
    )

    env = dict(os.environ)
    for sub in ("data", "config", "cache"):
        d = tmp_path / "_godot_xdg" / sub
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{sub.upper()}_HOME"] = str(d)

    proc = subprocess.run(
        [godot, "--headless", "--path", str(_GODOT_PROJ), "--script", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0 and "GODOT_WAVE_A_OK" in proc.stdout, proc.stdout + proc.stderr


# ------------------------------------------------------------------ 4. P1-1 Warm Worker Ref Cycles & Overlap RAM Guard


def _carregar_modulo(nome: str, caminho: Path):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_stage_profiler_no_cyclic_reference_leak() -> None:
    optim = _carregar_modulo("trellis2_optim_wave_a", _OPTIM_PATH)

    class _DummyMod:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def to(self, *_a, **_kw):
            self.calls.append("to")
            return self

        def cpu(self):
            self.calls.append("cpu")
            return self

        def cuda(self):
            self.calls.append("cuda")
            return self

    class _DummyPipe:
        def __init__(self, m) -> None:
            self.models = {"m": m}

        def sample_sparse_structure(self):
            return "ss"

        def load_sparse_structure_model(self):
            return self.models.get("m")

    gc.collect()
    gc_was = gc.isenabled()
    gc.disable()
    try:
        mod = _DummyMod()
        pipe = _DummyPipe(mod)
        wr_mod = weakref.ref(mod)
        wr_pipe = weakref.ref(pipe)
        prof = optim.instalar_profiler_estagios(pipe)
        mod.to("cuda")
        mod.cpu()
        mod.cuda()
        pipe.sample_sparse_structure()
        for fn_name in ("detach", "cleanup", "desinstalar"):
            fn = getattr(prof, fn_name, None)
            if callable(fn):
                fn()
                break
        pipe.models.clear()
        del mod, pipe, prof
        assert wr_mod() is None, "StageProfiler retained cyclic reference to model object"
        assert wr_pipe() is None, "StageProfiler retained cyclic reference to pipe object"
    finally:
        if gc_was:
            gc.enable()


def test_step_cache_controller_no_cyclic_reference_leak() -> None:
    step_cache = _carregar_modulo("trellis2_step_cache_wave_a", _STEP_CACHE_PATH)

    class _DummyFlow:
        def forward(self, x, t, cond=None):
            _ = (t, cond)
            return x

        def __call__(self, *a, **kw):
            return self.forward(*a, **kw)

    class _DummyPipe:
        def __init__(self, m) -> None:
            self.models = {"sparse_structure_flow_model": m}

        def load_sparse_structure_model(self):
            return self.models.get("sparse_structure_flow_model")

    gc.collect()
    gc_was = gc.isenabled()
    gc.disable()
    try:
        mod = _DummyFlow()
        pipe = _DummyPipe(mod)
        wr_mod = weakref.ref(mod)
        wr_pipe = weakref.ref(pipe)
        ctrl = step_cache.instalar_step_cache(pipe, mode="none")
        assert mod(42, 0.5) == 42
        for fn_name in ("cleanup", "detach", "desinstalar"):
            fn = getattr(ctrl, fn_name, None)
            if callable(fn):
                fn()
                break
        pipe.models.clear()
        del mod, pipe, ctrl
        assert wr_mod() is None, "StepCacheController retained cyclic reference to flow model"
        assert wr_pipe() is None, "StepCacheController retained cyclic reference to pipe object"
    finally:
        if gc_was:
            gc.enable()


def _mock_meminfo(monkeypatch: pytest.MonkeyPatch, mem_total_mb: int, mem_disp_mb: int) -> None:
    conteudo = f"MemTotal:       {int(mem_total_mb) * 1024} kB\nMemAvailable:   {int(mem_disp_mb) * 1024} kB\n"
    orig_is_file = Path.is_file
    orig_read_text = Path.read_text
    orig_open = builtins.open
    orig_sysconf = getattr(os, "sysconf", None)

    def _is_file(self: Path) -> bool:
        return True if str(self) == "/proc/meminfo" else orig_is_file(self)

    def _read_text(self: Path, *args, **kwargs) -> str:
        return conteudo if str(self) == "/proc/meminfo" else orig_read_text(self, *args, **kwargs)

    def _open(file, *args, **kwargs):
        if str(file) == "/proc/meminfo":
            return io.StringIO(conteudo)
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", _is_file)
    monkeypatch.setattr(Path, "read_text", _read_text)
    monkeypatch.setattr(builtins, "open", _open)
    if orig_sysconf is not None:
        pg = orig_sysconf("SC_PAGE_SIZE")

        def _sysconf(name):
            if name in ("SC_PHYS_PAGES", os.sysconf_names.get("SC_PHYS_PAGES")):
                return (int(mem_total_mb) * 1024 * 1024) // pg
            if name in ("SC_AVPHYS_PAGES", os.sysconf_names.get("SC_AVPHYS_PAGES")):
                return (int(mem_disp_mb) * 1024 * 1024) // pg
            return orig_sysconf(name)

        monkeypatch.setattr(os, "sysconf", _sysconf)


def test_overlap_ativo_ram_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FORGE3D_OVERLAP", raising=False)
    monkeypatch.setattr("forge3d.providers.obter", lambda rota: SimpleNamespace(usa_gpu=(rota == "mesh")))
    gpu2 = [
        {"id": "item_a", "rota": "mesh", "estado_previsto": "pronto", "cache_hit": False},
        {"id": "item_b", "rota": "mesh", "estado_previsto": "pronto", "cache_hit": False},
    ]

    # 12 GB WSL2 host, auto -> False (RAM OOM protection + preserve Cycles GPU)
    _mock_meminfo(monkeypatch, mem_total_mb=12000, mem_disp_mb=8000)
    assert pipeline_overlap.overlap_ativo(gpu2) is False

    # 24 GB host with 16 GB available, auto -> True
    _mock_meminfo(monkeypatch, mem_total_mb=24000, mem_disp_mb=16000)
    assert pipeline_overlap.overlap_ativo(gpu2) is True

    # 12 GB host, explicit "on" (flag and env) -> True
    _mock_meminfo(monkeypatch, mem_total_mb=12000, mem_disp_mb=8000)
    assert pipeline_overlap.overlap_ativo(gpu2, overlap=True) is True
    monkeypatch.setenv("FORGE3D_OVERLAP", "on")
    assert pipeline_overlap.overlap_ativo(gpu2) is True
    monkeypatch.delenv("FORGE3D_OVERLAP", raising=False)

    # 24 GB host with low available RAM (6 GB), auto -> False
    _mock_meminfo(monkeypatch, mem_total_mb=24000, mem_disp_mb=6000)
    assert pipeline_overlap.overlap_ativo(gpu2) is False
