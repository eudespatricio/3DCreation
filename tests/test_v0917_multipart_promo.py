"""Clean-room unit, contract, CLI, hygiene, and pure-NumPy tests for v0.9.17 multipart promo."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import struct
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from PIL import Image

import forge3d
import forge3d.canonical as canonical
import forge3d.config as config
import forge3d.plan as plan
import forge3d.post as post
import forge3d.spec as spec
import forge3d.spec_canon as spec_canon
from forge3d.errors import ForgeError
from forge3d.providers import importer, mesh_trellis

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
VENV_I23D_PY = Path.home() / ".cache/forge3d/venv-i23d/bin/python"
VENV_MOCAP_PY = Path.home() / ".venvs/mocap/bin/python"
VENV_CONCEPT_PY = Path.home() / ".venvs/concept/bin/python"
_ANTIGRAVITY_BLENDER = Path.home() / ".gemini/antigravity/bin/blender"


@pytest.fixture(autouse=True)
def _isolar_ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "cfg" / "config.yaml"))
    monkeypatch.delenv("FORGE3D_TRELLIS2_PIPELINE_TYPE", raising=False)
    config.adicionar(tmp_path)


def _minimal_glb_bytes() -> bytes:
    gltf_json = json.dumps({"asset": {"version": "2.0"}, "scenes": [{"nodes": []}], "scene": 0}).encode("utf-8")
    gltf_padded = gltf_json + (b" " * ((4 - (len(gltf_json) % 4)) % 4))
    return struct.pack("<III", 0x46546C67, 2, 20 + len(gltf_padded)) + struct.pack("<II", len(gltf_padded), 0x4E4F534A) + gltf_padded


def _salvar_png(path: Path, rgba: tuple[int, int, int, int], size: tuple[int, int] = (32, 32)) -> Path:
    Image.new("RGBA", size, rgba).save(path)
    return path


def _criar_fixtures_import(tmp_path: Path) -> dict[str, Path]:
    d = tmp_path / "inputs"
    d.mkdir(parents=True, exist_ok=True)
    glb = d / "avatar_source.glb"
    glb.write_bytes(_minimal_glb_bytes())
    cores = {
        "tex": ("albedo_src.png", (210, 80, 65, 255)),
        "back": ("back_src.png", (55, 160, 95, 255)),
        "emissive": ("emissive_src.png", (30, 120, 240, 255)),
        "front_o": ("ortho_front.png", (200, 150, 120, 255)),
        "back_o": ("ortho_back.png", (90, 110, 155, 255)),
        "left_o": ("ortho_left.png", (140, 130, 100, 255)),
        "right_o": ("ortho_right.png", (120, 145, 115, 255)),
        "cu_rosto": ("closeup_face.png", (230, 185, 155, 255)),
        "cu_tf": ("closeup_torso_front.png", (180, 175, 165, 255)),
        "cu_tc": ("closeup_torso_back.png", (75, 65, 60, 255)),
    }
    return {"glb": glb, **{k: _salvar_png(d / fname, col) for k, (fname, col) in cores.items()}}


def _base_spec_v7(tmp_path: Path, item_extra: dict[str, Any], glb_path: Path) -> dict[str, Any]:
    item = {"id": "char.sentinel.alpha", "tipo": "personagem_humanoide", "rota": "import", "origem": str(glb_path), "altura_metros": 1.80, **item_extra}
    return {"schema": "forge3d/spec@7", "projeto": "demo_v0917", "perfil": "godot4", "destino_exportacao": str(tmp_path / "saida"), "lote": [item]}


def _carregar_via_yaml(tmp_path: Path, nome: str, doc: dict[str, Any]) -> dict[str, Any]:
    arq = tmp_path / f"{nome}.yaml"
    arq.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec.carregar_arquivo(arq)


def _executar_numpy_script(tmp_path: Path, nome: str, script: str) -> dict[str, Any]:
    cfg_path, out_json, script_path = tmp_path / f"{nome}_cfg.json", tmp_path / f"{nome}_out.json", tmp_path / f"{nome}_run.py"
    cfg_path.write_text(json.dumps({"blender_dir": str(BLENDER_DIR), "out_json": str(out_json)}), encoding="utf-8")
    script_path.write_text(script, encoding="utf-8")

    candidatos = ([sys.executable] if importlib.util.find_spec("numpy") is not None else []) + [
        str(c) for c in (VENV_I23D_PY, VENV_MOCAP_PY, VENV_CONCEPT_PY) if c.is_file()
    ]
    for py_bin in candidatos:
        if subprocess.run([py_bin, "-c", "import numpy"], capture_output=True, text=True, timeout=15, check=False).returncode == 0:
            proc = subprocess.run([py_bin, str(script_path), str(cfg_path)], capture_output=True, text=True, timeout=60, check=False)
            assert proc.returncode == 0, f"NumPy script ({nome}) falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
            return json.loads(out_json.read_text(encoding="utf-8"))

    blender_bin = str(_ANTIGRAVITY_BLENDER) if _ANTIGRAVITY_BLENDER.is_file() else None
    if blender_bin is None:
        try:
            ok, _ = post.preflight()
            blender_bin = post.binario() if ok else None
        except Exception:
            blender_bin = None
    if blender_bin:
        cmd = [blender_bin, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path), "--", str(cfg_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        assert proc.returncode == 0, f"Blender NumPy ({nome}) falhou:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
        return json.loads(out_json.read_text(encoding="utf-8"))

    pytest.skip("Interpretador Python com NumPy nao disponivel")
    return {}


def test_spec_v7_schema_accepts_promo_fields_and_rejects_invalid_enum_or_keys(tmp_path: Path) -> None:
    schema = json.loads((RAIZ / "schemas" / "spec.v7.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    fx = _criar_fixtures_import(tmp_path)

    for eixo in ("-Y", "+Y", "-Z", "+Z"):
        extra = {
            "frente_origem": eixo,
            "origem_textura": str(fx["tex"]),
            "vista_back": str(fx["back"]),
            "emissive_hint": str(fx["emissive"]),
            "vistas_ortograficas": {"front": str(fx["front_o"]), "back": str(fx["back_o"]), "left": str(fx["left_o"]), "right": str(fx["right_o"])},
            "closeups": {"rosto": str(fx["cu_rosto"]), "torso_frente": str(fx["cu_tf"]), "torso_costas": str(fx["cu_tc"])},
        }
        doc = _base_spec_v7(tmp_path, extra, fx["glb"])
        validator.validate(doc)
        spec_doc, _, _ = spec.preparar(_carregar_via_yaml(tmp_path, f"ok_{eixo.replace('+', 'p').replace('-', 'm')}", doc))
        assert spec_doc["lote"][0]["frente_origem"] == eixo

    doc_bad_frente = _base_spec_v7(tmp_path, {"frente_origem": "X"}, fx["glb"])
    assert not validator.is_valid(doc_bad_frente)
    with pytest.raises(ForgeError) as exc_frente:
        spec.preparar(_carregar_via_yaml(tmp_path, "bad_frente", doc_bad_frente))
    assert exc_frente.value.codigo == "FORGE-E-SPEC"

    doc_bad_cu = _base_spec_v7(tmp_path, {"closeups": {"rosto": str(fx["cu_rosto"]), "chave_invalida": str(fx["cu_tf"])}}, fx["glb"])
    assert not validator.is_valid(doc_bad_cu)
    with pytest.raises(ForgeError) as exc_cu:
        spec.preparar(_carregar_via_yaml(tmp_path, "bad_closeup", doc_bad_cu))
    assert exc_cu.value.codigo == "FORGE-E-SPEC"


@pytest.mark.parametrize(("campo", "montar_valor"), [
    ("origem_textura", lambda p: p), ("vista_back", lambda p: p), ("emissive_hint", lambda p: p),
    ("vistas_ortograficas", lambda p: {"front": p}), ("closeups", lambda p: {"rosto": p}),
])
def test_spec_regras_rejects_missing_and_mnt_paths(tmp_path: Path, campo: str, montar_valor: Any) -> None:
    fx = _criar_fixtures_import(tmp_path)
    for tag, bad_path in (("miss", str(tmp_path / "ausente_404.png")), ("mnt", "/mnt/c/temp/proibido_i12.png")):
        doc = _base_spec_v7(tmp_path, {campo: montar_valor(bad_path)}, fx["glb"])
        with pytest.raises(ForgeError) as exc_info:
            spec.preparar(_carregar_via_yaml(tmp_path, f"{tag}_{campo}", doc))
        assert exc_info.value.codigo == "FORGE-E-SPEC"


def test_spec_canon_resolver_item_hashes_optional_and_cache_invalidation(tmp_path: Path) -> None:
    fx = _criar_fixtures_import(tmp_path)
    hash_keys = ("origem_textura_hash", "vista_back_hash", "emissive_hint_hash", "vistas_ortograficas_hashes", "closeups_hashes")

    doc_plain = _base_spec_v7(tmp_path, {}, fx["glb"])
    spec_plain, perfil, _ = spec.preparar(_carregar_via_yaml(tmp_path, "plain_a", copy.deepcopy(doc_plain)))
    res_plain_a = spec_canon.resolver_item(spec_plain["lote"][0])
    for hk in hash_keys:
        assert hk not in res_plain_a

    spec_plain_b, _, _ = spec.preparar(_carregar_via_yaml(tmp_path, "plain_b", copy.deepcopy(doc_plain)))
    res_plain_b = spec_canon.resolver_item(spec_plain_b["lote"][0])
    perfil_chave = plan.perfil_resolvido(perfil)
    chave_plain = canonical.chave_cache(res_plain_a, "0.9.17", {"import": "0.1.0"}, perfil_chave)
    assert chave_plain == canonical.chave_cache(res_plain_b, "0.9.17", {"import": "0.1.0"}, perfil_chave)

    doc_full = _base_spec_v7(
        tmp_path,
        {
            "frente_origem": "-Y",
            "origem_textura": str(fx["tex"]),
            "vista_back": str(fx["back"]),
            "emissive_hint": str(fx["emissive"]),
            "vistas_ortograficas": {"front": str(fx["front_o"]), "back": str(fx["back_o"])},
            "closeups": {"rosto": str(fx["cu_rosto"]), "torso_frente": str(fx["cu_tf"]), "torso_costas": str(fx["cu_tc"])},
        },
        fx["glb"],
    )
    spec_f1, _, _ = spec.preparar(_carregar_via_yaml(tmp_path, "full_1", copy.deepcopy(doc_full)))
    res_f1 = spec_canon.resolver_item(spec_f1["lote"][0])
    for hk in hash_keys:
        assert hk in res_f1 and res_f1[hk]
    assert set(res_f1["vistas_ortograficas_hashes"]) == {"front", "back"}
    assert set(res_f1["closeups_hashes"]) == {"rosto", "torso_frente", "torso_costas"}
    chave_f1 = canonical.chave_cache(res_f1, "0.9.17", {"import": "0.1.0"}, perfil_chave)
    assert chave_f1 != chave_plain

    _salvar_png(fx["cu_rosto"], (12, 240, 99, 255))
    spec_f2, _, _ = spec.preparar(_carregar_via_yaml(tmp_path, "full_2", copy.deepcopy(doc_full)))
    res_f2 = spec_canon.resolver_item(spec_f2["lote"][0])
    chave_f2 = canonical.chave_cache(res_f2, "0.9.17", {"import": "0.1.0"}, perfil_chave)
    assert res_f2["closeups_hashes"]["rosto"] != res_f1["closeups_hashes"]["rosto"] and chave_f2 != chave_f1

    _salvar_png(fx["tex"], (99, 14, 200, 255))
    spec_f3, _, _ = spec.preparar(_carregar_via_yaml(tmp_path, "full_3", copy.deepcopy(doc_full)))
    res_f3 = spec_canon.resolver_item(spec_f3["lote"][0])
    chave_f3 = canonical.chave_cache(res_f3, "0.9.17", {"import": "0.1.0"}, perfil_chave)
    assert res_f3["origem_textura_hash"] != res_f2["origem_textura_hash"] and chave_f3 != chave_f2


def test_importer_provider_gerar_copies_assets_and_populates_import_meta(tmp_path: Path) -> None:
    fx = _criar_fixtures_import(tmp_path)
    prov = importer.ImportProvider()
    assert getattr(importer, "VERSAO", prov.versao) == "0.1.2" and prov.versao == "0.1.2"

    doc = _base_spec_v7(tmp_path, {
        "frente_origem": "-Y", "origem_textura": str(fx["tex"]), "vista_back": str(fx["back"]), "emissive_hint": str(fx["emissive"]),
        "closeups": {"rosto": str(fx["cu_rosto"]), "torso_frente": str(fx["cu_tf"]), "torso_costas": str(fx["cu_tc"])},
    }, fx["glb"])
    spec_doc, perfil, _ = spec.preparar(_carregar_via_yaml(tmp_path, "imp_promo", doc))
    dest = tmp_path / "staging_import"
    raw = prov.gerar(spec_doc["lote"][0], perfil, dest)

    meta: dict[str, Any] = {}
    if (dest / "modelo.json").is_file():
        meta.update(json.loads((dest / "modelo.json").read_text(encoding="utf-8")))
    meta.update(raw.meta or {})

    assert meta.get("rota_origem") == "import"
    assert meta.get("frente_origem") == "-Y"
    assert meta.get("canonicalizar") is True

    vistas = meta.get("vistas_ortograficas") or {}
    assert "front" in vistas and "back" in vistas
    for vk in ("front", "back"):
        vp = Path(vistas[vk]) if Path(vistas[vk]).is_absolute() else (dest / vistas[vk])
        assert vp.is_file()

    hashes_destino = {canonical.sha256_arquivo(p) for p in dest.rglob("*") if p.is_file()}
    for chave_src in ("tex", "back", "emissive", "cu_rosto", "cu_tf", "cu_tc"):
        assert canonical.sha256_arquivo(fx[chave_src]) in hashes_destino, f"{chave_src} ausente em destino/"


def test_trellis2_cli_help_and_pipeline_type_cache_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    venv_py = RAIZ / ".venv" / "bin" / "python"
    py_bin = str(venv_py) if venv_py.is_file() else sys.executable
    script_path = RAIZ / "tools" / "trellis2_infer.py"

    proc = subprocess.run([py_bin, str(script_path), "--help"], capture_output=True, text=True, timeout=30, check=False)
    assert proc.returncode == 0, f"trellis2_infer.py --help falhou:\n{proc.stderr}"
    assert "--pipeline-type" in proc.stdout and "1024_cascade_chunked" in proc.stdout

    tree = ast.parse(script_path.with_name("trellis2_cli.py").read_text(encoding="utf-8"))
    found_arg = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument":
            pos_strs = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if "--pipeline-type" in pos_strs:
                found_arg = True
                kw_map = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords if kw.arg in ("default", "choices")}
                assert kw_map.get("default") == "512" and "1024_cascade_chunked" in (kw_map.get("choices") or ())
    assert found_arg

    monkeypatch.delenv("FORGE3D_TRELLIS2_PIPELINE_TYPE", raising=False)
    assert mesh_trellis.pipeline_type_trellis2() == "512"
    tags = {}
    for pt in ("512", "1024_cascade", "1024_cascade_chunked"):
        monkeypatch.setenv("FORGE3D_TRELLIS2_PIPELINE_TYPE", pt)
        assert mesh_trellis.pipeline_type_trellis2() == pt
        tags[pt] = mesh_trellis.cache_tag_trellis2()
        assert isinstance(tags[pt], str) and tags[pt]
    assert len(set(tags.values())) == 3


def test_v0917_line_caps_and_version_parity() -> None:
    limites = {
        "blender/postprocess_uv_regioes.py": 350,
        "blender/bake_pbr_proj_regioes.py": 400,
        "blender/bake_pbr_semantico.py": 300,
        "blender/kitbash_weld_helper.py": 280,
        "tools/trellis2_chunked_1024.py": 380,
    }
    for rel, teto in limites.items():
        caminho = RAIZ / rel
        assert caminho.is_file(), f"Modulo obrigatorio ausente: {rel}"
        n_linhas = len(caminho.read_text(encoding="utf-8").splitlines())
        assert 0 < n_linhas <= teto, f"{rel} excedeu teto {teto}L ({n_linhas}L)"

    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == "0.9.21"
    assert forge3d.__version__ == "0.9.21"
    assert forge3d.PIPELINE_VERSION == "0.9.21"
    assert post.PIPELINE_VERSION == "0.9.21"


_SCRIPT_PROJ_REGIOES_NUMPY = r"""
import inspect, json, sys
from pathlib import Path
import numpy as np

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_proj_regioes as proj_reg

alpha = np.zeros((64, 64), dtype=np.float32)
alpha[12:52, 12:52] = 1.0
eroded = np.asarray(proj_reg.erodir_alpha_px(alpha, 10), dtype=np.float32)
core_min = float(eroded[22:42, 22:42].min())
ring_mask = (alpha > 0.5) & (~np.pad(np.ones((20, 20), dtype=bool), ((22, 22), (22, 22))))
ring_max = float(eroded[ring_mask].max())
outside_max = float(eroded[alpha == 0.0].max())

def _synth_torso(ug, vg, su=1.0, sv=1.0, du=0.0, dv=0.0):
    x, y = 0.50 + (ug - du - 0.50) / su, 0.50 + (vg - dv - 0.50) / sv
    in_sil = (np.abs(x - 0.50) <= (0.28 - 0.06 * np.abs(y - 0.55))) & (y >= 0.16) & (y <= 0.84)
    rgb = np.full(ug.shape + (3,), 0.22, dtype=np.float32)
    rgb[in_sil & (np.abs((x - 0.50) + 0.55 * (y - 0.50)) <= 0.055)] = [0.88, 0.82, 0.72]
    rgb[in_sil & (((x - 0.50) / 0.09) ** 2 + ((y - 0.62) / 0.08) ** 2 <= 1.0)] = [0.95, 0.76, 0.25]
    rgb[in_sil & (np.abs(y - 0.30) <= 0.035)] = [0.08, 0.07, 0.07]
    return np.dstack([rgb, np.where(in_sil, 1.0, 0.0).astype(np.float32)])

un, vn = np.meshgrid(np.linspace(0.0, 1.0, 128, dtype=np.float32), np.linspace(0.0, 1.0, 128, dtype=np.float32))
nat_rgba = _synth_torso(un, vn)
src_bbox = (0.10, 0.90, 0.10, 0.90)
us, vs = np.meshgrid(np.linspace(0.0, 1.0, 192, dtype=np.float32), np.linspace(0.0, 1.0, 192, dtype=np.float32))
u_norm, v_norm = (us - 0.10) / 0.80, (vs - 0.10) / 0.80
rng = np.random.default_rng(123)
reg_ok = proj_reg.registrar_camada_4dof(nat_rgba, _synth_torso(u_norm, v_norm, su=1.02, sv=0.99, du=0.008, dv=-0.008), src_bbox)
reg_stretch = proj_reg.registrar_camada_4dof(nat_rgba, _synth_torso(u_norm, v_norm, su=1.42, sv=1.00), src_bbox)
reg_noise = proj_reg.registrar_camada_4dof(nat_rgba, np.dstack([rng.random((192, 192, 3), dtype=np.float32), np.ones((192, 192), dtype=np.float32)]), src_bbox)

m_torso = np.asarray(proj_reg.mascara_torso_por_ossos(
    np.array([1.0, 0.70, 0.65, 0.80, 0.0], dtype=np.float32),
    np.array([0.0, 0.30, 0.15, 0.10, 0.0], dtype=np.float32),
    np.array([0.0, 0.00, 0.10, 0.05, 0.0], dtype=np.float32),
    np.array([0.0, 0.00, 0.06, 0.05, 0.0], dtype=np.float32),
), dtype=np.float32)

H, W = 32, 32
nm_base = np.dstack([np.full((H, W), 0.5, dtype=np.float32), np.full((H, W), 0.5, dtype=np.float32), np.full((H, W), 1.0, dtype=np.float32)])
yy, xx = np.meshgrid(np.arange(H, dtype=np.float32), np.arange(W, dtype=np.float32), indexing="ij")
stripe = (0.5 + 0.45 * np.sin(xx * 0.9) * np.cos(yy * 0.7)).astype(np.float32)
albedo_rgb = np.dstack([stripe, stripe * 0.9, stripe * 0.8]).astype(np.float32)

def _call_scharr(proj_w_val, edge_bool, joint_val):
    fn = proj_reg.aplicar_micro_normal_scharr_whiteout
    sig = inspect.signature(fn)
    rules = [
        (lambda p: "norm" in p or "nrm" in p or p.startswith("nm"), lambda: nm_base.copy()),
        (lambda p: "valid" in p, lambda: np.ones((H, W), dtype=bool)),
        (lambda p: p == "proj_weight" or ("proj" in p and "min" not in p) or p in ("weight", "peso", "w_proj"), lambda: np.full((H, W), proj_w_val, dtype=np.float32)),
        (lambda p: "edge" in p or "borda" in p or "near_closeup" in p, lambda: np.full((H, W), edge_bool, dtype=bool)),
        (lambda p: "joint_str" in p or "forca_junt" in p, lambda: 0.06),
        (lambda p: "torso_str" in p or "forca_tors" in p, lambda: 0.35),
        (lambda p: "face_str" in p or "forca_rost" in p or "head_str" in p, lambda: 0.14),
        (lambda p: "limb" in p and "str" in p, lambda: 0.18),
        (lambda p: "joint" in p or "junt" in p, lambda: np.full((H, W), joint_val, dtype=np.float32)),
        (lambda p: "torso" in p, lambda: np.full((H, W), 1.0 - joint_val, dtype=np.float32)),
        (lambda p: "limb" in p, lambda: np.zeros((H, W), dtype=np.float32)),
        (lambda p: "face" in p or "rosto" in p or "head" in p, lambda: np.zeros((H, W), dtype=np.float32)),
        (lambda p: "luma" in p or "gray" in p or "height" in p, lambda: stripe.copy()),
        (lambda p: any(k in p for k in ("rgb", "srgb", "albedo", "bc", "cor", "color", "img", "src")), lambda: albedo_rgb.copy()),
    ]
    pos, kw = [], {}
    for pname, param in sig.parameters.items():
        hit = next((mk() for pred, mk in rules if pred(pname.lower())), None)
        if hit is None:
            if param.default is not inspect.Parameter.empty:
                continue
            raise RuntimeError(f"Unmapped {pname} in {sig}")
        if param.kind == inspect.Parameter.POSITIONAL_ONLY:
            pos.append(hit)
        else:
            kw[pname] = hit
    res = fn(*pos, **kw)
    res = res[0] if isinstance(res, tuple) else (res.get("normal_rgb", res.get("normal", nm_base)) if isinstance(res, dict) else res)
    return np.asarray(res, dtype=np.float32)

nm_low, nm_edge, nm_torso, nm_joint = _call_scharr(0.25, False, 0.0), _call_scharr(1.0, True, 0.0), _call_scharr(1.0, False, 0.0), _call_scharr(1.0, False, 1.0)
neutral = np.array([0.5, 0.5, 1.0], dtype=np.float32)
Path(cfg["out_json"]).write_text(json.dumps({
    "core_min": core_min, "ring_max": ring_max, "outside_max": outside_max,
    "reg_ok": bool(reg_ok.get("aceito")), "reg_stretch": bool(reg_stretch.get("aceito")), "reg_noise": bool(reg_noise.get("aceito")),
    "m_torso": [float(x) for x in m_torso],
    "err_low_proj": float(np.max(np.abs(nm_low[4:-4, 4:-4] - neutral))),
    "err_near_edge": float(np.max(np.abs(nm_edge[4:-4, 4:-4] - neutral))),
    "pert_torso": float(np.mean(np.linalg.norm(nm_torso[4:-4, 4:-4, :2] - 0.5, axis=-1))),
    "pert_joint": float(np.mean(np.linalg.norm(nm_joint[4:-4, 4:-4, :2] - 0.5, axis=-1))),
}), encoding="utf-8")
"""

@pytest.mark.recursos
def test_bake_pbr_proj_regioes_pure_numpy_helpers(tmp_path: Path) -> None:
    d = _executar_numpy_script(tmp_path, "proj_regioes_np", _SCRIPT_PROJ_REGIOES_NUMPY)
    assert d["core_min"] >= 0.99 and d["ring_max"] <= 0.01 and d["outside_max"] == 0.0
    assert d["reg_ok"] is True and d["reg_stretch"] is False and d["reg_noise"] is False
    mt = d["m_torso"]
    assert mt[0] > 0.90 and mt[1] == 0.0 and mt[2] == 0.0 and mt[4] == 0.0
    assert d["err_low_proj"] < 1e-5 and d["err_near_edge"] < 1e-5
    assert d["pert_torso"] > 0.01 and d["pert_joint"] < 0.35 * d["pert_torso"]


_SCRIPT_PBR_SEMANTICO_NUMPY = r"""
import inspect, json, sys
from pathlib import Path
import numpy as np

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_semantico as sem

BH, H, W = 16, 128, 32
bc = np.zeros((H, W, 3), dtype=np.float32)
rows = [[0.86, 0.67, 0.55], [0.18, 0.11, 0.07], [0.88, 0.86, 0.81], [0.11, 0.10, 0.09], [0.72, 0.58, 0.324], [0.17, 0.16, 0.15], [0.45, 0.441, 0.432], [0.45, 0.441, 0.432]]
for idx, rgb in enumerate(rows):
    bc[idx * BH : (idx + 1) * BH, :] = rgb
rough_init = np.full((H, W), 0.52, dtype=np.float32)
met_init = np.zeros((H, W), dtype=np.float32); met_init[6 * BH :, :] = 0.85
w_head = np.zeros((H, W), dtype=np.float32); w_head[0 : 2 * BH, :] = 1.0
w_torso = np.zeros((H, W), dtype=np.float32)
for idx in (2, 3, 4, 6, 7):
    w_torso[idx * BH : (idx + 1) * BH, :] = 1.0
w_arms = np.zeros((H, W), dtype=np.float32); w_arms[5 * BH : 6 * BH, :] = 1.0
zeros = np.zeros((H, W), dtype=np.float32)

def _run_sem(elmo_flag):
    fn = sem.calcular_pbr_semantico_np
    sig = inspect.signature(fn)
    bc_in, r_in, m_in = bc.copy(), rough_init.copy(), met_init.copy()
    pnames = list(sig.parameters.keys())
    rules = [
        (lambda p: "elmo" in p or "helmet" in p, elmo_flag),
        (lambda p: "valid" in p, np.ones((H, W), dtype=bool)),
        (lambda p: any(k in p for k in ("base", "bc", "albedo", "rgb", "srgb", "cor", "color")), bc_in),
        (lambda p: "rough" in p or "rgh" in p or p.startswith("r_"), r_in),
        (lambda p: ("met" in p and "dl_" not in p) or p.startswith("m_"), m_in),
        (lambda p: "head" in p or "cabeca" in p or "rosto" in p, w_head),
        (lambda p: "torso" in p, w_torso),
        (lambda p: "arm" in p or "braco" in p, w_arms),
        (lambda p: "leg" in p or "perna" in p or "hand" in p or "mao" in p, zeros),
    ]
    pos, kw = [], {}
    for pname, param in sig.parameters.items():
        hit = next((v for pred, v in rules if pred(pname.lower())), None)
        if hit is None:
            if param.default is not inspect.Parameter.empty:
                continue
            raise RuntimeError(f"Unmapped {pname} in {sig}")
        if param.kind == inspect.Parameter.POSITIONAL_ONLY:
            pos.append(hit)
        else:
            kw[pname] = hit
    ret = fn(*pos, **kw)
    info, r_out, m_out, bc_out = {}, r_in, m_in, bc_in
    if isinstance(ret, dict):
        info = ret
        r_out = np.asarray(ret.get("roughness", r_in), dtype=np.float32)
        m_out = np.asarray(ret.get("metallic", m_in), dtype=np.float32)
        bc_out = np.asarray(ret.get("base_rgb", ret.get("baseColor", bc_in)), dtype=np.float32)
    elif isinstance(ret, tuple):
        arrs_2d = [np.asarray(x, dtype=np.float32) for x in ret if hasattr(x, "ndim") and np.asarray(x).ndim == 2]
        arrs_3d = [np.asarray(x, dtype=np.float32) for x in ret if hasattr(x, "ndim") and np.asarray(x).ndim == 3]
        info = next((x for x in ret if isinstance(x, dict)), {})
        bc_out = arrs_3d[0] if arrs_3d else bc_in
        if len(arrs_2d) >= 2:
            r_idx = next((i for i, n in enumerate(pnames) if "rough" in n.lower() or "rgh" in n.lower()), 1)
            m_idx = next((i for i, n in enumerate(pnames) if "met" in n.lower() and "dl_" not in n.lower()), 0)
            r_out, m_out = (arrs_2d[1], arrs_2d[0]) if m_idx < r_idx else (arrs_2d[0], arrs_2d[1])
    return bc_out, r_out, m_out, info

bc_act, r_act, m_act, info_act = _run_sem(False)
bc_helm, r_helm, m_helm, info_helm = _run_sem(True)
Path(cfg["out_json"]).write_text(json.dumps({
    "row_rough": [float(np.mean(r_act[i * BH + 6 : i * BH + 10, 6:-6])) for i in range(8)],
    "row_met": [float(np.mean(m_act[i * BH + 6 : i * BH + 10, 6:-6])) for i in range(8)],
    "info_act": {k: v for k, v in info_act.items() if isinstance(v, (int, float, str, bool))},
    "bc_min_delta": float(np.min(bc_act - bc)),
    "arm_bc_min_delta": float(np.min(bc_act[5 * BH : 6 * BH] - bc[5 * BH : 6 * BH])),
    "helm_aplicado": info_helm.get("aplicado", False),
    "helm_untouched": bool(np.array_equal(r_helm, rough_init) and np.array_equal(m_helm, met_init) and np.array_equal(bc_helm, bc)),
}), encoding="utf-8")
"""

@pytest.mark.recursos
def test_bake_pbr_semantico_material_zones_arm_guard_and_steel_compat(tmp_path: Path) -> None:
    d = _executar_numpy_script(tmp_path, "pbr_semantico_np", _SCRIPT_PBR_SEMANTICO_NUMPY)
    rr, rm = d["row_rough"], d["row_met"]
    for idx, target in ((0, 0.50), (1, 0.62), (2, 0.41), (3, 0.75)):
        assert rm[idx] == 0.0 and abs(rr[idx] - target) <= 0.08
    assert 0.76 <= rm[4] <= 0.84 and 0.26 <= rr[4] <= 0.36
    assert rr[5] < 0.55 and rm[5] == 0.0 and d["arm_bc_min_delta"] >= -1e-6 and d["bc_min_delta"] >= -1e-6
    assert rm[6] >= 0.70
    assert d["helm_aplicado"] is False and d["helm_untouched"] is True
