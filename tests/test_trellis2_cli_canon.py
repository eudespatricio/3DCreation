"""Trellis2 cli canon. """

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.test_trellis2_local import (
    _BLENDER_BIN,
    _FORBIDDEN,
    RAIZ,
    SCRIPT_INFER,
    _escrever_png,
)
from tests.test_trellis2_local import (
    _isolar_ambiente as _isolar_ambiente,
)


# 6. CLI tools/trellis2_infer.py & contrato I9 (JSON em disco, zero stdout)
def test_trellis2_infer_cli_help_sem_gpu() -> None:
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}
    proc = subprocess.run([sys.executable, str(SCRIPT_INFER), "--help"], capture_output=True, text=True, timeout=30, env=env)
    assert proc.returncode == 0 and "--imagem" in proc.stdout and "--resultado" in proc.stdout


@pytest.mark.parametrize(
    ("caso", "extra"),
    [
        ("imagem_ausente", []), ("png_corrompido", []), ("models_ausente", []),
        ("steps_zero", ["--steps", "0"]), ("steps_alto", ["--steps", "201"]),
        ("tex_baixo", ["--texture-size", "128"]), ("tex_alto", ["--texture-size", "8192"]),
        ("decim_baixo", ["--decimation-target", "1000"]), ("decim_alto", ["--decimation-target", "500000"]),
        ("remesh_neg", ["--remesh-project", "-0.1"]), ("remesh_alto", ["--remesh-project", "1.5"]),
        ("seed_neg", ["--seed", "-1"]),
    ],
)
def test_trellis2_infer_cli_erros_i9_json_zero_stdout(tmp_path: Path, caso: str, extra: list[str]) -> None:
    img = tmp_path / f"{caso}.png"
    if caso == "png_corrompido":
        img.write_bytes(b"corrupt-png-bytes")
    elif caso != "imagem_ausente":
        _escrever_png(img)
    models_dir = tmp_path / f"models_{caso}"
    (models_dir / "Trellis2" if caso != "models_ausente" else models_dir).mkdir(parents=True, exist_ok=True)
    repo_dir = tmp_path / f"repo_{caso}"
    (repo_dir / "trellis2_gguf").mkdir(parents=True, exist_ok=True)
    res_json = tmp_path / f"res_{caso}.json"

    proc = subprocess.run(
        [
            sys.executable, str(SCRIPT_INFER),
            "--imagem", str(img), "--saida-dir", str(tmp_path / f"out_{caso}"),
            "--resultado", str(res_json), "--models-dir", str(models_dir), "--repo-dir", str(repo_dir),
            *extra,
        ],
        capture_output=True, text=True, timeout=30, env={**os.environ, "CUDA_VISIBLE_DEVICES": ""},
    )
    assert proc.returncode != 0 and proc.stdout == ""
    dados = json.loads(res_json.read_text(encoding="utf-8"))
    assert dados["ok"] is False and isinstance(dados.get("erro"), str) and dados["erro"].strip()


# 7. Guarda anti-sobras Colab/remoto
def test_zero_sobras_colab_ou_remoto() -> None:
    assert list((RAIZ / "tools").glob("colab_trellis_*.py")) == []
    ocorrencias: list[str] = []
    for base in (RAIZ / "src" / "forge3d", RAIZ / "tools"):
        for py_arq in sorted(base.rglob("*.py")):
            if "__pycache__" in py_arq.parts:
                continue
            texto = py_arq.read_text(encoding="utf-8")
            for tok in _FORBIDDEN:
                if tok in texto:
                    ocorrencias.append(f"{py_arq.relative_to(RAIZ)}:text:{tok}")
            for node in ast.walk(ast.parse(texto, filename=str(py_arq))):
                vals = [node.value] if isinstance(node, ast.Constant) and isinstance(node.value, str) else (
                    [node.id] if isinstance(node, ast.Name) else (
                        [node.attr] if isinstance(node, ast.Attribute) else (
                            [node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else []
                        )
                    )
                )
                for val in vals:
                    for tok in _FORBIDDEN:
                        if tok in val:
                            ocorrencias.append(f"{py_arq.relative_to(RAIZ)}:ast:{tok}")
    assert ocorrencias == [], f"sobras Colab/remoto encontradas: {ocorrencias}"


# 8. Regressao live E2E (D133): canon -Y em criatura larga e preservacao PBR/UV0
@pytest.mark.blender
def test_canonicalizar_frente_menos_y_nao_tomba_criatura_larga() -> None:
    codigo = f"""
import json, sys
sys.path.insert(0, {str(RAIZ / "blender")!r})
import bpy, postprocess, postprocess_canon
postprocess.limpar_cena()
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
for v in obj.data.vertices:
    v.co.x *= 1.00
    v.co.y *= 0.62
    v.co.z = (v.co.z + 0.5) * 0.86
    if v.co.z > 0.55:
        v.co.x *= 1.25
obj.data.update()
info = postprocess_canon.canonicalizar(obj, "criatura", frente_origem="-Y")
cs = [v.co for v in obj.data.vertices]
exts = [max(c[i] for c in cs) - min(c[i] for c in cs) for i in range(3)]
print("CANON_W:" + json.dumps({{"info": info, "exts": exts}}))
"""
    proc = subprocess.run([_BLENDER_BIN, "--background", "--factory-startup", "--python-expr", codigo], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(next(ln for ln in proc.stdout.splitlines() if ln.startswith("CANON_W:"))[8:])
    assert out["info"]["altura_eixo"] == "Z" and out["info"]["largura_eixo"] == "X" and out["info"]["profundidade_eixo"] == "Y"
    assert out["info"]["frente_origem"] == "-Y" and out["info"]["girado_frente"] is True and out["info"]["invertido"] is False
    assert out["exts"][0] > out["exts"][2] > out["exts"][1]


def test_postprocess_bruto_preserva_pbr_nativo_trellis2_e_uv_pos_decimate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(RAIZ / "blender"))
    reparo_calls: list[str] = []
    obj = types.SimpleNamespace(vertex_groups=[], data=types.SimpleNamespace(uv_layers=["UVMap"], materials=["m"], color_attributes=[], polygons=[1] * 20000))
    stubs = {k: types.SimpleNamespace() for k in ("bmesh", "autorig", "extrude_2d")} | {
        "bpy": types.SimpleNamespace(data=types.SimpleNamespace(objects=[])),
        "mathutils": types.SimpleNamespace(Matrix=object, Vector=object),
        "organic_sculpt": types.SimpleNamespace(contar_componentes=lambda _o: 1, soldar_componentes_organicos=lambda _o: {}, aplicar_corrective_smooth=lambda _o, **_kw: {}),
        "bake_pbr": types.SimpleNamespace(deve_ativar_bake_high_low=lambda it, **_kw: it.get("material") == "pbr", objeto_tem_pbr_nativo=lambda _o: True, px_bake_recomendado=lambda _q, _req=None, **_kw: (2048, 2048)),
        "postprocess_canon": types.SimpleNamespace(_alinhar_frente_humanoide=lambda _o: {}, canonicalizar=lambda _o, *_a, **_kw: {}),
        "postprocess_normals_uv": types.SimpleNamespace(aplicar_weighted_normal=lambda _o: {}, suavizar_por_angulo=lambda _o, **_kw: {}),
        "postprocess_repair": types.SimpleNamespace(reparar_malha=lambda _o, **_kw: reparo_calls.append("r") or {"ok": True}),
        "postprocess_scene": types.SimpleNamespace(TIPOS_ORGANICOS=(), _aplicar_transformes=lambda _o: None, _detectar_esqueleto_pelos_ossos=lambda _r: None, _resolver_opcional_bruto=lambda _d, _n: None, criar_armadura=lambda _o: None, importar_fonte=lambda _p: None, malha_triangulada=lambda o: len(o.data.polygons), objetos_colisao_ucx=lambda: [], unir_malhas=lambda: obj),
    }
    for k, v in stubs.items():
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("_pb_test", RAIZ / "blender" / "postprocess_bruto.py")
    assert spec and spec.loader
    pb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pb)
    info: dict = {}
    ctx = pb._preparar_bruto_arquivo({}, {"arquivo": "modelo.glb", "frente_origem": "-Y"}, "/tmp", {"limite_triangulos": 16000, "material": "opaque"}, {"soldar_componentes_organicos": False, "eh_organico": True, "angulo_graus": 65.0, "corrective_smooth": False, "weighted_normals": False}, "ultra", False, 2048, None, None, info)
    assert ctx["usar_bake_high_low"] is True and info["reparo_inicial"]["adiado_high_pbr_nativo"] is True and reparo_calls == []
    info2: dict = {}
    pb._reduzir_e_suavizar_sem_bake(obj, None, {}, ctx, {"corrective_smooth": False, "weighted_normals": False}, False, info2, lambda *_a, **_kw: False, lambda o, lim, **_kw: o.data.uv_layers.clear() or lim, lambda o: o.data.uv_layers.append("UVMap") or "UVMap")
    assert info2["uv"] == "UVMap" and obj.data.uv_layers == ["UVMap"]

    arm = types.SimpleNamespace(type="ARMATURE")
    pb.bpy.data.objects.append(arm)
    pb.TIPOS_ORGANICOS = ("personagem_humanoide",)
    for frente in ("+X", "-Y"):
        item = {"tipo": "personagem_humanoide", "limite_triangulos": 16000, "auto_rig": True}
        bruto = {"arquivo": "rig.glb", "canonicalizar": True, "frente_origem": frente}
        cfg = {"soldar_componentes_organicos": False, "eh_organico": True, "angulo_graus": 65.0, "corrective_smooth": False, "weighted_normals": False}
        info = {}
        pb._preparar_bruto_arquivo({}, bruto, "/tmp", item, cfg, "hero", False, 2048, None, None, info)
        assert info["canonicalizacao"]["motivo"] == "rig_preexistente"
        rig, *_ = pb._aplicar_rig_bruto_arquivo(obj, arm, {}, {}, item, {}, bruto, info, None, None)
        assert rig is arm and "alinhamento_frente_pos_decimate" not in info
