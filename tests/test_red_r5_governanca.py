"""Red r5 governanca. """

from __future__ import annotations

import ast
import re

import forge3d
from forge3d import post
from tests.test_red_r5_qc import (
    RAIZ,
)


def test_f27_ast_zero_except_silencioso_em_src_e_blender() -> None:
    silenciosos: list[str] = []
    for base in ("src/forge3d", "blender"):
        for arq in sorted((RAIZ / base).rglob("*.py")):
            arvore = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
            for no in ast.walk(arvore):
                if not isinstance(no, ast.ExceptHandler):
                    continue
                amplo = no.type is None or (isinstance(no.type, ast.Name) and no.type.id in ("Exception", "BaseException"))
                if not amplo or len(no.body) != 1:
                    continue
                stmt = no.body[0]
                eh_sil = isinstance(stmt, (ast.Pass, ast.Continue)) or (
                    isinstance(stmt, ast.Return)
                    and (stmt.value is None or (isinstance(stmt.value, ast.Constant) and stmt.value.value in (None, False)))
                )
                if eh_sil:
                    silenciosos.append(f"{arq.relative_to(RAIZ)}:{no.lineno}")
    assert silenciosos == [], f"except silencioso encontrado: {silenciosos}"


def test_f27_modulos_core_r2_r5_ate_500_linhas() -> None:
    alvos = [
        "src/forge3d/qc.py", "src/forge3d/rbx.py", "src/forge3d/spec.py", "src/forge3d/sync.py",
        "src/forge3d/pipeline.py", "src/forge3d/plan.py", "src/forge3d/upload.py",
        "src/forge3d/providers/mesh.py", "src/forge3d/providers/cloud_ai.py", "src/forge3d/providers/concept.py",
        "blender/template_body.py", "blender/autorig.py", "blender/postprocess.py", "blender/bake_pbr.py",
        "blender/smart_fit.py", "blender/procedural_pbr.py", "addons/forge3d/post_import.gd",
        "tools/visual_qa_critic.py", "tools/delight.py",
    ]
    acima = {
        rel: len((RAIZ / rel).read_text(encoding="utf-8").splitlines())
        for rel in alvos
        if (RAIZ / rel).is_file() and len((RAIZ / rel).read_text(encoding="utf-8").splitlines()) > 500
    }
    assert acima == {}, f"modulos acima de 500 linhas: {acima}"


def test_f27_pipeline_version_acima_de_0_9_4() -> None:
    pyproject = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    assert m is not None
    v_py = m.group(1)
    assert v_py == forge3d.__version__ == forge3d.PIPELINE_VERSION == post.PIPELINE_VERSION
    assert tuple(int(p) for p in v_py.split(".")[:3]) > (0, 9, 4)
