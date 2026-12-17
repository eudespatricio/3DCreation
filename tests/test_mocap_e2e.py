"""Onda 3 (Fase 2) — Suite E2E consolidada Video->MoCap->Blender 5.2->Godot 4 & Roblox R15."""

from __future__ import annotations

import importlib.util, json, math, os, shutil, subprocess, sys  # noqa: E401
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import jsonschema, pytest, yaml  # noqa: E401

from forge3d import config, motion_clip, post, profiles, qc_roblox_anim, rbx, sync_godot_sidecars
from forge3d.canonical import sha256_arquivo
from forge3d.cli.main import main
from forge3d.providers import mocap

RAIZ = Path(__file__).resolve().parents[1]
_REAL_HOME = Path.home()
SCHEMAS_DIR, EXEMPLOS_DIR = RAIZ / "schemas", RAIZ / "examples"
GODOT_PROJ, ANIM_CHECK_GD = RAIZ / "tools" / "godot_project", RAIZ / "tools" / "godot_anim_check.gd"

_BLENDER_WALK_RENDER_SCRIPT = r"""
import json, math, os, sys
import bpy
from mathutils import Euler, Vector

cfg = json.loads(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8").read())
out_dir, n_frames = cfg["out_dir"], int(cfg["n_frames"])
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine, sc.cycles.device, sc.cycles.samples = "CYCLES", "CPU", 6
sc.cycles.use_denoising, sc.cycles.max_bounces, sc.cycles.diffuse_bounces, sc.cycles.glossy_bounces = False, 1, 1, 0
sc.render.resolution_x = sc.render.resolution_y = 448
sc.render.resolution_percentage, sc.render.fps = 100, 24
sc.render.image_settings.file_format, sc.render.image_settings.color_mode = "PNG", "RGB"

world = bpy.data.worlds.new("StudioWorld")
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg:
    bg.inputs["Color"].default_value, bg.inputs["Strength"].default_value = (0.90, 0.89, 0.87, 1.0), 1.2
sc.world = world

def _mat(nome, rgba, rough=0.7, emit=0.28):
    m = bpy.data.materials.new(nome)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value, bsdf.inputs["Roughness"].default_value = rgba, rough
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value, bsdf.inputs["Emission Strength"].default_value = rgba, emit
    return m

m_skin = _mat("Skin", (0.82, 0.62, 0.48, 1.0))
m_shirt = _mat("Shirt", (0.14, 0.34, 0.66, 1.0))
m_pants = _mat("Pants", (0.14, 0.16, 0.24, 1.0))
m_shoe = _mat("Shoe", (0.06, 0.06, 0.07, 1.0))
m_hair = _mat("Hair", (0.09, 0.06, 0.04, 1.0))
m_eye = _mat("Eye", (0.03, 0.03, 0.04, 1.0))
m_sclera = _mat("Sclera", (0.96, 0.96, 0.96, 1.0))
m_mouth = _mat("Mouth", (0.55, 0.24, 0.22, 1.0))
m_floor = _mat("Floor", (0.64, 0.66, 0.69, 1.0), rough=0.95, emit=0.05)

bpy.ops.mesh.primitive_plane_add(size=10.0, location=(0.0, 0.0, 0.0))
bpy.context.active_object.data.materials.append(m_floor)

arm_data = bpy.data.armatures.new("WalkArm")
arm_obj = bpy.data.objects.new("WalkRig", arm_data)
bpy.context.collection.objects.link(arm_obj)
bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="EDIT")
eb_def = [
    ("Hips", None, (0.0, 0.0, 0.94), (0.0, 0.0, 1.06)),
    ("Spine", "Hips", (0.0, 0.0, 1.06), (0.0, 0.0, 1.44)),
    ("Neck", "Spine", (0.0, 0.0, 1.44), (0.0, 0.0, 1.54)),
    ("Head", "Neck", (0.0, 0.0, 1.54), (0.0, 0.0, 1.78)),
    ("UpperArm.L", "Spine", (-0.21, 0.0, 1.42), (-0.36, 0.0, 1.15)),
    ("LowerArm.L", "UpperArm.L", (-0.36, 0.0, 1.15), (-0.44, 0.0, 0.88)),
    ("UpperArm.R", "Spine", (0.21, 0.0, 1.42), (0.36, 0.0, 1.15)),
    ("LowerArm.R", "UpperArm.R", (0.36, 0.0, 1.15), (0.44, 0.0, 0.88)),
    ("UpperLeg.L", "Hips", (-0.10, 0.0, 0.92), (-0.10, 0.0, 0.49)),
    ("LowerLeg.L", "UpperLeg.L", (-0.10, 0.0, 0.49), (-0.10, 0.0, 0.08)),
    ("Foot.L", "LowerLeg.L", (-0.10, 0.0, 0.08), (-0.10, 0.14, 0.02)),
    ("UpperLeg.R", "Hips", (0.10, 0.0, 0.92), (0.10, 0.0, 0.49)),
    ("LowerLeg.R", "UpperLeg.R", (0.10, 0.0, 0.49), (0.10, 0.0, 0.08)),
    ("Foot.R", "LowerLeg.R", (0.10, 0.0, 0.08), (0.10, 0.14, 0.02)),
]
ebs = {}
for nome, pai, head, tail in eb_def:
    b = arm_data.edit_bones.new(nome)
    b.head, b.tail = Vector(head), Vector(tail)
    if pai:
        b.parent = ebs[pai]
    ebs[nome] = b
bpy.ops.object.mode_set(mode="OBJECT")

def _peca(nome, osso, loc, scale, mat, segs=16):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=10, radius=1.0, location=loc)
    ob = bpy.context.active_object
    ob.name, ob.scale = nome, scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ob.data.materials.append(mat)
    ob.parent, ob.parent_type, ob.parent_bone = arm_obj, "BONE", osso
    ob.matrix_parent_inverse = (arm_obj.matrix_world @ arm_obj.pose.bones[osso].matrix).inverted()

_peca("Pelvis", "Hips", (0.0, 0.0, 0.95), (0.16, 0.11, 0.11), m_pants)
_peca("Torso", "Spine", (0.0, 0.0, 1.25), (0.19, 0.12, 0.22), m_shirt)
_peca("NeckM", "Neck", (0.0, 0.0, 1.49), (0.055, 0.055, 0.075), m_skin)
_peca("HeadM", "Head", (0.0, 0.0, 1.65), (0.105, 0.115, 0.13), m_skin)
_peca("HairCap", "Head", (0.0, -0.015, 1.71), (0.112, 0.118, 0.08), m_hair)
_peca("MouthM", "Head", (0.0, 0.108, 1.595), (0.030, 0.012, 0.011), m_mouth, segs=8)
for sgn, tag in ((-1, "L"), (1, "R")):
    _peca(f"EyeW_{tag}", "Head", (sgn * 0.038, 0.104, 1.665), (0.019, 0.012, 0.014), m_sclera, segs=10)
    _peca(f"EyeP_{tag}", "Head", (sgn * 0.038, 0.114, 1.665), (0.009, 0.008, 0.009), m_eye, segs=8)
    _peca(f"UA_{tag}", f"UpperArm.{tag}", (sgn * 0.285, 0.0, 1.285), (0.064, 0.064, 0.165), m_shirt)
    _peca(f"LA_{tag}", f"LowerArm.{tag}", (sgn * 0.40, 0.0, 1.015), (0.052, 0.052, 0.15), m_skin)
    _peca(f"Hand_{tag}", f"LowerArm.{tag}", (sgn * 0.45, 0.0, 0.855), (0.044, 0.036, 0.058), m_skin)
    _peca(f"UL_{tag}", f"UpperLeg.{tag}", (sgn * 0.10, 0.0, 0.705), (0.084, 0.084, 0.23), m_pants)
    _peca(f"LL_{tag}", f"LowerLeg.{tag}", (sgn * 0.10, 0.0, 0.285), (0.066, 0.066, 0.22), m_skin)
    _peca(f"Ft_{tag}", f"Foot.{tag}", (sgn * 0.10, 0.055, 0.045), (0.056, 0.11, 0.046), m_shoe)

for nome_l, loc_l, ener in (("Key", (-1.6, 3.6, 2.6), 210.0), ("Fill", (2.0, 3.2, 1.8), 140.0), ("Rim", (0.0, -2.5, 2.4), 90.0)):
    ld = bpy.data.lights.new(nome_l, "AREA")
    ld.energy, ld.size = ener, 2.8
    lo = bpy.data.objects.new(nome_l, ld)
    bpy.context.collection.objects.link(lo)
    lo.location = Vector(loc_l)
    lo.rotation_euler = (Vector((0.0, 0.0, 0.95)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cd = bpy.data.cameras.new("Cam")
cd.lens = 40.0
co = bpy.data.objects.new("Cam", cd)
bpy.context.collection.objects.link(co)
co.location = Vector((0.0, 4.15, 0.92))
co.rotation_euler = (Vector((0.0, 0.0, 0.90)) - co.location).normalized().to_track_quat("-Z", "Y").to_euler()
sc.camera = co

for pb in arm_obj.pose.bones:
    pb.rotation_mode = "XYZ"

for idx in range(n_frames):
    fr = idx + 1
    sc.frame_set(fr)
    ph = 2.0 * math.pi * (idx / max(1, n_frames))
    sw = math.sin(ph)
    arm_obj.pose.bones["Hips"].location = Vector((0.0, 0.0, 0.025 * math.sin(2.0 * ph)))
    arm_obj.pose.bones["Spine"].rotation_euler = Euler((0.02, 0.0, 0.07 * sw), "XYZ")
    arm_obj.pose.bones["UpperLeg.L"].rotation_euler = Euler((0.36 * sw, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["LowerLeg.L"].rotation_euler = Euler((-0.40 * max(0.0, -sw) - 0.06, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["UpperLeg.R"].rotation_euler = Euler((-0.36 * sw, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["LowerLeg.R"].rotation_euler = Euler((-0.40 * max(0.0, sw) - 0.06, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["UpperArm.L"].rotation_euler = Euler((-0.32 * sw, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["LowerArm.L"].rotation_euler = Euler((0.26 + 0.18 * max(0.0, sw), 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["UpperArm.R"].rotation_euler = Euler((0.32 * sw, 0.0, 0.0), "XYZ")
    arm_obj.pose.bones["LowerArm.R"].rotation_euler = Euler((0.26 + 0.18 * max(0.0, -sw), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    sc.render.filepath = os.path.join(out_dir, f"frame_{fr:04d}.png")
    bpy.ops.render.render(write_still=True)
"""


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        bl = post.binario() if ok else None
    except Exception:
        bl = None
    if not bl:
        pytest.fail("Blender 5.2 nao disponivel neste host")
    return bl


def _exigir_godot() -> str:
    env_g = os.environ.get("FORGE3D_GODOT")
    if env_g and Path(env_g).is_file():
        return env_g
    if achado := shutil.which("godot"):
        return achado
    for base in (Path.home(), _REAL_HOME):
        cand = base / ".gemini" / "antigravity" / "bin" / "godot"
        if cand.is_file():
            return str(cand)
    pytest.fail("Godot 4 headless nao disponivel neste host")


def _exigir_mocap_venv() -> Path:
    py, modelo = mocap.venv_python(), mocap.modelo_landmarker()
    if py is None or not py.is_file() or not modelo.is_file():
        pytest.fail("~/.venvs/mocap ou pose_landmarker_full.task indisponivel neste host")
    return py


def _cli(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    try:
        rc = int(main(argv))
    except SystemExit as exc:
        rc = int(exc.code) if isinstance(exc.code, int) else 2
    out, err = capsys.readouterr()
    return rc, out, err


def _rodar_godot(godot: str, args: list[str], tmp_dir: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for sub in ("data", "config", "cache"):
        d = tmp_dir / "_godot_xdg" / sub
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{sub.upper()}_HOME"] = str(d)
    return subprocess.run([godot, "--headless", "--path", str(GODOT_PROJ), *args], env=env, capture_output=True, text=True, timeout=90, check=False)


def _carregar_r15_anim_studio() -> Any:
    spec_mod = importlib.util.spec_from_file_location("r15_anim_studio", RAIZ / "tools" / "r15_anim_studio.py")
    assert spec_mod and spec_mod.loader
    mod = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(mod)
    return mod


def _cf_pos(pos: list[float]) -> tuple:
    return ((float(pos[0]), float(pos[1]), float(pos[2])), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)))


def _cf_12(t: list[float]) -> tuple:
    return ((float(t[0]), float(t[1]), float(t[2])), ((float(t[3]), float(t[4]), float(t[5])), (float(t[6]), float(t[7]), float(t[8])), (float(t[9]), float(t[10]), float(t[11]))))


def _cf_mul(a: tuple, b: tuple) -> tuple:
    pa, ra = a
    pb, rb = b
    return (tuple(pa[i] + sum(ra[i][k] * pb[k] for k in range(3)) for i in range(3)), tuple(tuple(sum(ra[i][k] * rb[k][j] for k in range(3)) for j in range(3)) for i in range(3)))


def _cf_inv(a: tuple) -> tuple:
    pa, ra = a
    rt = tuple(tuple(ra[j][i] for j in range(3)) for i in range(3))
    return (tuple(-sum(rt[i][k] * pa[k] for k in range(3)) for i in range(3)), rt)


def _avaliar_fk_roblox(dados_studio: dict[str, Any], idx_chave: int) -> dict[str, tuple[float, float, float]]:
    """Resolve exatamente Part1.CFrame = Part0.CFrame * C0 * Transform * C1:Inverse()."""
    chave = dados_studio["clipe"]["chaves"][idx_chave]
    poses = {k: _cf_12(v) for k, v in chave["poses"].items() if len(v) == 12}
    ident = _cf_pos([0.0, 0.0, 0.0])
    motores = {m["part1"]: m for m in dados_studio["motores"] if m.get("part0") and m.get("part1")}
    cf: dict[str, tuple] = {"HumanoidRootPart": _cf_pos(dados_studio["partes"]["HumanoidRootPart"]["cframe"])}
    pendentes = dict(motores)
    mudou = True
    while mudou:
        mudou = False
        for filho in list(pendentes):
            m = pendentes[filho]
            if m["part0"] in cf:
                tr = poses.get(m["part1"]) or poses.get(m["nome"]) or ident
                cf[filho] = _cf_mul(_cf_mul(_cf_mul(cf[m["part0"]], _cf_pos(m["c0"])), tr), _cf_inv(_cf_pos(m["c1"])))
                del pendentes[filho]
                mudou = True
    assert not pendentes, f"motores desconectados na cadeia FK: {sorted(pendentes)}"
    return {k: v[0] for k, v in cf.items()}


def _assert_xml_hrp_e_priority(caminho_xml: Path, *, exigir_idle_priority0: bool = False) -> None:
    raiz = ElementTree.parse(caminho_xml).getroot()
    seqs = [el for el in raiz.iter("Item") if el.get("class") == "KeyframeSequence"]
    assert seqs, f"nenhuma KeyframeSequence em {caminho_xml}"
    achou_idle = False
    for seq in seqs:
        nome = seq.findtext("Properties/string[@name='Name']") or ""
        if nome == "idle":
            achou_idle = True
            assert int(seq.findtext("Properties/token[@name='Priority']") or -1) == 0
        kfs = seq.findall("Item[@class='Keyframe']")
        assert len(kfs) >= 2
        for kf in kfs:
            raizes = kf.findall("Item[@class='Pose']")
            assert len(raizes) == 1
            hrp = raizes[0]
            assert (hrp.findtext("Properties/string[@name='Name']") or "") == "HumanoidRootPart"
            assert abs(float(hrp.findtext("Properties/float[@name='Weight']") or 1.0)) <= 1e-5
            assert hrp.findall("Item[@class='Pose']")
    if exigir_idle_priority0:
        assert achou_idle, f"clipe 'idle' ausente em {caminho_xml}"


@pytest.fixture(scope="module")
def e2e_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    base = tmp_path_factory.mktemp("mocap_e2e")
    mp = pytest.MonkeyPatch()
    mp.setenv("FORGE3D_HOME", str(base / "forge_home"))
    mp.setenv("FORGE3D_CONFIG", str(base / "forge_cfg"))
    config.adicionar(base)
    try:
        yield {"base": base}
    finally:
        mp.undo()


def _garantir_captura_real(e2e_env: dict[str, Any]) -> Path:
    if "walk_cap" in e2e_env and Path(e2e_env["walk_cap"]).is_file():
        return Path(e2e_env["walk_cap"])
    blender, py_mocap = _exigir_blender(), _exigir_mocap_venv()
    base: Path = e2e_env["base"]
    frames_dir = base / "render_walk"
    frames_dir.mkdir(parents=True, exist_ok=True)
    cfg_p, script_p = base / "render_cfg.json", base / "render_walk.py"
    cfg_p.write_text(json.dumps({"out_dir": str(frames_dir), "n_frames": 16}), encoding="utf-8")
    script_p.write_text(_BLENDER_WALK_RENDER_SCRIPT, encoding="utf-8")
    proc_bl = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_p), "--", str(cfg_p)], capture_output=True, text=True, timeout=240, check=False)
    assert proc_bl.returncode == 0, f"Blender render falhou:\n{proc_bl.stdout[-1500:]}\n{proc_bl.stderr[-1500:]}"
    assert len(sorted(frames_dir.glob("frame_*.png"))) == 16

    walk_mp4 = base / "walk.mp4"
    enc_code = "import glob, sys, cv2\npngs = sorted(glob.glob(sys.argv[1] + '/frame_*.png'))\nh, w = cv2.imread(pngs[0]).shape[:2]\nvw = cv2.VideoWriter(sys.argv[2], cv2.VideoWriter_fourcc(*'mp4v'), 24.0, (w, h))\nassert vw.isOpened()\nfor p in pngs: vw.write(cv2.imread(p))\nvw.release()\n"
    proc_mp4 = subprocess.run([str(py_mocap), "-c", enc_code, str(frames_dir), str(walk_mp4)], capture_output=True, text=True, timeout=30, check=False)
    assert proc_mp4.returncode == 0 and walk_mp4.is_file() and walk_mp4.stat().st_size > 2048, proc_mp4.stderr

    walk_cap = base / "walk_cap.motion.json"
    proc_cap = subprocess.run([sys.executable, "-m", "forge3d.cli.main", "capture-anim", str(walk_mp4), "--extrator", "mediapipe", "--out", str(walk_cap), "--in-place", "--json"], capture_output=True, text=True, timeout=120, check=False)
    assert proc_cap.returncode == 0, f"capture-anim falhou:\nSTDOUT:{proc_cap.stdout}\nSTDERR:{proc_cap.stderr}"
    rel_cap = json.loads(proc_cap.stdout)
    assert rel_cap["ok"] is True and walk_cap.is_file()
    e2e_env.update({"walk_mp4": walk_mp4, "walk_cap": walk_cap, "cap_rel": rel_cap})
    return walk_cap


def _escrever_spec7(caminho: Path, *, projeto: str, perfil: str, destino: Path, item_id: str, esqueleto: str, walk_cap: Path, incluir_idle: bool = False) -> Path:
    bvh_p, mc_p = EXEMPLOS_DIR / "clip_walk.bvh", EXEMPLOS_DIR / "clip_walk.motion.json"
    anims: list[dict[str, Any]] = [{"nome": "idle", "formato": "keyframe", "loop": True}] if incluir_idle else []
    anims.extend([
        {"nome": "walk_bvh", "formato": "bvh", "origem": str(bvh_p), "sha256": sha256_arquivo(bvh_p), "loop": True, "in_place": True, "licenca": "CC0-1.0"},
        {"nome": "walk_canon", "formato": "motion_clip", "origem": str(mc_p), "sha256": sha256_arquivo(mc_p), "loop": True, "in_place": True, "faixa_s": [0.0, 1.0], "licenca": "CC0-1.0"},
        {"nome": "walk_cap", "formato": "motion_clip", "origem": str(walk_cap), "sha256": sha256_arquivo(walk_cap), "loop": False, "in_place": True, "licenca": {"modelo": "MediaPipe Pose Landmarker (Apache-2.0)", "uso_comercial": True, "notice": "Apache-2.0"}},
    ])
    doc = {
        "schema": "forge3d/spec@7", "projeto": projeto, "perfil": perfil, "destino_exportacao": str(destino),
        "estilo_global": "blocky_voxel", "politica": {"falha": "abortar", "custo_max_min": 15, "seed_base": 20261210},
        "lote": [{
            "id": item_id, "tipo": "personagem_humanoide", "rota": "blocky", "prompt": "Stylized scout humanoid for MoCap E2E",
            "altura_metros": 1.80, "pivot": "base", "limite_triangulos": 8000, "material": "opaque", "colisao": "box",
            "auto_rig": True, "esqueleto": esqueleto, "animacoes": anims, "quantidade_cena": 1, "lod": [100], "tags": ["e2e", "mocap"],
        }],
    }
    caminho.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return caminho


def _garantir_publicados(e2e_env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    if "godot_glb" in e2e_env and "r15_lote" in e2e_env:
        return e2e_env
    _exigir_blender()
    walk_cap, base = _garantir_captura_real(e2e_env), e2e_env["base"]
    dest_gd_a, dest_gd_b, dest_r15_a, dest_r15_b = base / "out_gd_a", base / "out_gd_b", base / "out_r15_a", base / "out_r15_b"
    lotes = [
        _escrever_spec7(base / "lote_gd_a.yaml", projeto="e2e_mocap_gd", perfil="godot4", destino=dest_gd_a, item_id="hero.e2e.godot.01", esqueleto="godot-humanoid@1", walk_cap=walk_cap),
        _escrever_spec7(base / "lote_gd_b.yaml", projeto="e2e_mocap_gd", perfil="godot4", destino=dest_gd_b, item_id="hero.e2e.godot.01", esqueleto="godot-humanoid@1", walk_cap=walk_cap),
        _escrever_spec7(base / "lote_r15_a.yaml", projeto="e2e_mocap_r15", perfil="roblox-r15", destino=dest_r15_a, item_id="hero.e2e.r15.01", esqueleto="r15@1", walk_cap=walk_cap, incluir_idle=True),
        _escrever_spec7(base / "lote_r15_b.yaml", projeto="e2e_mocap_r15", perfil="roblox-r15", destino=dest_r15_b, item_id="hero.e2e.r15.01", esqueleto="r15@1", walk_cap=walk_cap, incluir_idle=True),
    ]
    for lote in lotes:
        rc, out, err = _cli(["run", str(lote), "--no-cache", "--json"], capsys)
        assert rc == 0 and json.loads(out)["resumo"]["publicados"] == 1, f"run {lote.name} falhou (rc={rc}):\n{out}\n{err}"
    e2e_env.update({
        "dest_gd_a": dest_gd_a, "dest_gd_b": dest_gd_b, "godot_glb": dest_gd_a / "hero.e2e.godot.01.glb",
        "godot_man": dest_gd_a / "hero.e2e.godot.01.manifest.json", "dest_r15_a": dest_r15_a, "dest_r15_b": dest_r15_b,
        "r15_lote": lotes[2], "r15_man": dest_r15_a / "hero.e2e.r15.01.manifest.json", "r15_item": "hero.e2e.r15.01",
    })
    return e2e_env


@pytest.mark.captura
@pytest.mark.blender
def test_e2e_a_blender_render_to_mediapipe_capture(e2e_env: dict[str, Any]) -> None:
    walk_cap = _garantir_captura_real(e2e_env)
    schema_mc = json.loads((SCHEMAS_DIR / "motion_clip.v1.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema_mc).validate(json.loads(walk_cap.read_text(encoding="utf-8")))
    clip = motion_clip.carregar_motion_clip(walk_cap)
    assert clip["schema"] == "forge3d/motion_clip@1" and clip["in_place"] is True
    assert len(clip["frames"]) >= 12 and clip["confianca"]["media"] > 0.4
    assert clip["proveniencia"]["extrator"] == "mediapipe_pose_landmarker@1" and clip["proveniencia"]["licenca"]["uso_comercial"] is True
    assert clip["proveniencia"]["origem_sha256"].removeprefix("sha256:") == sha256_arquivo(e2e_env["walk_mp4"]).removeprefix("sha256:")


@pytest.mark.captura
@pytest.mark.blender
def test_e2e_b_spec7_run_i1_determinism_and_verify(e2e_env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    ctx = _garantir_publicados(e2e_env, capsys)
    schema_m8 = json.loads((SCHEMAS_DIR / "manifest.v8.schema.json").read_text(encoding="utf-8"))
    for dest_a, dest_b, aid, esperados in (
        (ctx["dest_gd_a"], ctx["dest_gd_b"], "hero.e2e.godot.01", {"walk_bvh": (True, "bvh"), "walk_canon": (True, "motion_clip"), "walk_cap": (False, "motion_clip")}),
        (ctx["dest_r15_a"], ctx["dest_r15_b"], "hero.e2e.r15.01", {"idle": (True, "keyframe"), "walk_bvh": (True, "bvh"), "walk_canon": (True, "motion_clip"), "walk_cap": (False, "motion_clip")}),
    ):
        assert (dest_a / f"{aid}.glb").read_bytes() == (dest_b / f"{aid}.glb").read_bytes(), f"I1 quebrado em {aid}.glb"
        man_a = json.loads((dest_a / f"{aid}.manifest.json").read_text(encoding="utf-8"))
        man_b = json.loads((dest_b / f"{aid}.manifest.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema_m8).validate(man_a)
        assert man_a["schema"] == "forge3d/manifest@8" and man_a["determinism"] == "D1"
        assert {f["caminho"]: f["sha256"] for f in man_a["files"]} == {f["caminho"]: f["sha256"] for f in man_b["files"]}
        anims = {a["nome"]: a for a in man_a["animacoes"]}
        for nome_c, (loop_exp, orig_exp) in esperados.items():
            assert anims[nome_c].get("loop") is loop_exp and anims[nome_c].get("origem_animacao") == orig_exp
        gates = {g["id"]: g["status"] for g in man_a["qc"]["gates"]}
        assert man_a["qc"]["aprovado"] is True and all(st != "falhou" for st in gates.values())
        assert {"G1", "G2", "G6", "G10", "G16"}.issubset(gates)

        rc_v, out_v, err_v = _cli(["verify", str(dest_a), "--json"], capsys)
        assert rc_v == 0, f"verify {dest_a} falhou:\n{out_v}\n{err_v}"
        rel_v = json.loads(out_v)
        assert rel_v["ok"] is True and rel_v["erros"] == []


@pytest.mark.captura
@pytest.mark.blender
@pytest.mark.godot
def test_e2e_c_godot4_sidecars_and_headless_anim_check(e2e_env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    godot, ctx = _exigir_godot(), _garantir_publicados(e2e_env, capsys)
    glb, man = Path(ctx["godot_glb"]), json.loads(Path(ctx["godot_man"]).read_text(encoding="utf-8"))
    sidecars = sync_godot_sidecars.aplicar_sidecars_godot(glb, "mocap-e2e", manifesto=man)
    glb_imp = Path(f"{glb}.import")
    assert glb_imp in sidecars and glb_imp.is_file()
    txt_imp = glb_imp.read_text(encoding="utf-8")
    for nome_c, exp_mode in (("walk_bvh", 1), ("walk_canon", 1), ("walk_cap", 0)):
        pos = txt_imp.find(f'"{nome_c}":')
        assert pos >= 0 and f'"settings/loop_mode": {exp_mode}' in txt_imp[pos : pos + 120]
    for clipe in ("walk_bvh", "walk_canon", "walk_cap"):
        proc = _rodar_godot(godot, ["--script", str(ANIM_CHECK_GD), "--", str(glb), clipe], ctx["base"])
        assert proc.returncode == 0 and "GODOT_ANIM_OK" in proc.stdout, f"Godot ({clipe}):\n{proc.stdout}\n{proc.stderr}"


@pytest.mark.captura
@pytest.mark.blender
def test_e2e_d_roblox_r15_motor6d_bone_g14_and_fk_chain(e2e_env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    ctx = _garantir_publicados(e2e_env, capsys)
    base, lote_r15, man_p = Path(ctx["base"]), Path(ctx["r15_lote"]), Path(ctx["r15_man"])
    man_r15, item_id, walk_cap = json.loads(man_p.read_text(encoding="utf-8")), ctx["r15_item"], Path(ctx["walk_cap"])
    perfil_r15, item_spec = profiles.carregar("roblox-r15"), yaml.safe_load(lote_r15.read_text(encoding="utf-8"))["lote"][0]
    ancoras_man = (man_r15.get("rig") or {}).get("ancoras")

    for modo in ("motor6d", "bone"):
        out_imp = base / f"imp_walk_cap_{modo}.rbxmx"
        cmd_imp = ["import-anim", str(walk_cap), "--perfil", "roblox-r15", "--modo-rig", modo, "--out", str(out_imp), "--json"]
        if modo == "bone":
            cmd_imp.extend(["--manifesto", str(man_p)])
        rc_i, out_i, err_i = _cli(cmd_imp, capsys)
        assert rc_i == 0 and json.loads(out_i)["ok"] is True, f"import-anim {modo}:\n{out_i}\n{err_i}"
        _assert_xml_hrp_e_priority(out_imp, exigir_idle_priority0=False)
        place_i = rbx.ler_place(out_imp)
        assert len(place_i["clipes"]) == 1 and place_i["clipes"][0]["loop"] is False

        out_exp = base / f"exp_anims_{modo}.rbxmx"
        rc_e, out_e, err_e = _cli(
            ["export-anim", str(lote_r15), "--item", item_id, "--clipe", "idle,walk_bvh,walk_canon,walk_cap", "--modo-rig", modo, "--manifesto", str(man_p), "--saida", str(out_exp), "--json"],
            capsys,
        )
        assert rc_e == 0 and json.loads(out_e)["ok"] is True, f"export-anim {modo}:\n{out_e}\n{err_e}"
        _assert_xml_hrp_e_priority(out_exp, exigir_idle_priority0=True)
        nomes_e = {c["nome"]: c for c in rbx.ler_place(out_exp)["clipes"]}
        assert {"idle", "walk_bvh", "walk_canon", "walk_cap"}.issubset(nomes_e)
        assert nomes_e["idle"]["priority"] == 0 and nomes_e["walk_bvh"]["loop"] is True and nomes_e["walk_cap"]["loop"] is False

        item_g14 = {**item_spec, "rig": {"esqueleto": "r15@1", "modo": modo}}
        g14 = qc_roblox_anim.verificar_g14_animacao_roblox(item_g14, perfil_r15, out_exp.parent, [{"caminho": out_exp.name, "papel": "animacao"}], ancoras=ancoras_man)
        assert g14["status"] == "ok", f"G14 ({modo}) falhou: {g14}"

    out_place = base / "hero_r15_place.rbxlx"
    rc_p, out_p, err_p = _cli(["export-r15", str(lote_r15), "--item", item_id, "--rascunho-local", "--no-ledger", "--saida", str(out_place), "--json"], capsys)
    assert rc_p == 0, f"export-r15 falhou:\n{out_p}\n{err_p}"
    place = rbx.ler_place(out_place)
    assert len(place["partes"]) >= 16 and len(place["motores"]) >= 15
    studio_mod = _carregar_r15_anim_studio()
    for clipe_fk in ("walk_bvh", "walk_cap"):
        dados = studio_mod._dados(place, clipe_fk)
        assert len(dados["clipe"]["chaves"]) >= 4
        pos_f0 = _avaliar_fk_roblox(dados, 0)
        maior_desl = 0.0
        for idx_k in range(len(dados["clipe"]["chaves"])):
            pos_k = _avaliar_fk_roblox(dados, idx_k)
            assert len(pos_k) >= 16
            for parte, xyz in pos_k.items():
                assert all(math.isfinite(c) for c in xyz)
                maior_desl = max(maior_desl, math.dist(xyz, pos_f0[parte]))
        assert maior_desl > 0.05, f"deslocamento FK trivial em {clipe_fk}: {maior_desl:.4f} studs"
