"""Mesh imagens."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from . import mesh_diag as _diag
from .mesh_templates import anexar_concept_vistas, ler_json_obrigatorio


def resolver_imagem_origem(item: dict) -> Path:
    from ..errors import erro_provider_run

    raw_orig = str(item.get("origem") or "").strip()
    if not raw_orig:
        raise erro_provider_run("imagem de concept vazia", id=item.get("id"))
    imagem = Path(raw_orig).expanduser()
    if not imagem.is_file():
        raise erro_provider_run(f"imagem de concept inexistente: {imagem}", id=item.get("id"))
    if imagem.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise erro_provider_run(
            f"formato de concept não suportado: {imagem.suffix}", id=item.get("id")
        )
    return imagem


def executar_cutout_2d(
    imagem: Path, destino: Path, env: dict[str, str], item_id: Any
) -> tuple[Path, dict[str, Any]]:
    from ..errors import erro_provider_run

    cutout_png = destino / "input_cutout.png"
    cutout_json = destino / "cutout_resultado.json"
    pg_script = _diag.facade_attr("script_pose_guard", _diag.script_pose_guard)()
    py_img = _diag.facade_attr("_python_imagem", _diag._python_imagem)()
    if not py_img.is_file():
        py_img = Path(sys.executable)
    if not pg_script.is_file():
        raise erro_provider_run(f"pose_guard.py ausente em {pg_script}", id=item_id)

    timeout_s = _diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S)
    try:
        proc = _diag.subproc_run(
            [
                str(py_img), str(pg_script), "--acao", "decompor",
                "--imagem", str(imagem), "--saida-png", str(cutout_png), "--resultado", str(cutout_json),
            ],
            capture_output=True, text=True, timeout=timeout_s, env=env,
        )
    except subprocess.TimeoutExpired:
        raise erro_provider_run(f"timeout de {timeout_s}s no recorte 2D", id=item_id) from None
    except OSError as exc:
        raise erro_provider_run(f"falha ao executar recorte 2D: {exc}", id=item_id) from exc

    if proc.returncode != 0:
        raise erro_provider_run(
            "falha no recorte 2D (pose_guard --acao decompor)",
            id=item_id, exit=proc.returncode, stderr=(proc.stderr or proc.stdout or "")[-1500:],
        )
    info: dict[str, Any] = {}
    if cutout_json.is_file():
        info = ler_json_obrigatorio(cutout_json, "recorte 2D", item_id)
        if not info.get("ok"):
            raise erro_provider_run(f"recorte 2D falhou: {info.get('erro')}", id=item_id)
    if not cutout_png.is_file():
        raise erro_provider_run(f"recorte 2D nao produziu {cutout_png.name} em {destino}", id=item_id)
    return cutout_png, info


def executar_delight(
    entrada_png: Path, destino: Path, env: dict[str, str]
) -> dict[str, Any]:
    dl_script = _diag.facade_attr("script_delight", _diag.script_delight)()
    py_img = _diag.facade_attr("_python_imagem", _diag._python_imagem)()
    if not py_img.is_file():
        py_img = Path(sys.executable)
    albedo_png = destino / "input_delit.png"
    metallic_png = destino / "metallic_hint.png"
    roughness_png = destino / "roughness_hint.png"
    emissive_png = destino / "emissive_hint.png"
    delight_json = destino / "delight_resultado.json"

    report: dict[str, Any] = {"ativo": True, "executado": False}
    try:
        proc = _diag.subproc_run(
            [
                str(py_img), str(dl_script), "--imagem", str(entrada_png),
                "--saida-albedo", str(albedo_png), "--saida-metallic", str(metallic_png),
                "--saida-roughness", str(roughness_png), "--saida-emissive", str(emissive_png),
                "--resultado", str(delight_json),
            ],
            capture_output=True, text=True, timeout=_diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S), env=env,
        )
    except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
        report["erro"] = str(exc)
        sys.stderr.write(f"[mesh] aviso delight indisponivel: {exc}\n")
        return {"report": report, "albedo": "", "metallic_hint": "", "roughness_hint": "", "emissive_hint": "", "arquivos": []}
    if delight_json.is_file():
        try:
            report.update(json.loads(delight_json.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            report["erro_leitura_json"] = str(exc)
            sys.stderr.write(f"[mesh] aviso delight_resultado.json invalido: {exc}\n")
    if proc.returncode != 0:
        report["returncode"] = proc.returncode
        report.setdefault("erro", (proc.stderr or proc.stdout or f"exit {proc.returncode}")[-500:])

    arquivos_extras: list[Path] = []
    if proc.returncode == 0:
        for candidato in (albedo_png, metallic_png, roughness_png, emissive_png):
            if candidato.is_file():
                arquivos_extras.append(candidato)
        if albedo_png in arquivos_extras:
            report["executado"] = True

    return {
        "report": report,
        "albedo": "input_delit.png" if albedo_png in arquivos_extras else "",
        "metallic_hint": "metallic_hint.png" if metallic_png in arquivos_extras else "",
        "roughness_hint": "roughness_hint.png" if roughness_png in arquivos_extras else "",
        "emissive_hint": "emissive_hint.png" if emissive_png in arquivos_extras else "",
        "arquivos": arquivos_extras,
    }


def executar_extrude_2d(
    item: dict, destino: Path, imagem: Path, concept_meta: dict | None,
    env: dict[str, str], t0: float,
    cutout_fn: Callable[[Path, Path, dict[str, str], Any], tuple[Path, dict[str, Any]]],
    delight_fn: Callable[[Path, Path, dict[str, str]], dict[str, Any]],
) -> tuple[str, list[Path], dict[str, Any]]:
    delight_ativo = _diag.facade_attr("_delight_ativo", _diag._delight_ativo)(item)
    dl_script = _diag.facade_attr("script_delight", _diag.script_delight)()
    cutout_png, cutout_info = cutout_fn(imagem, destino, env, item.get("id"))
    delight_meta: dict[str, Any] = {"ativo": delight_ativo, "executado": False}
    arquivos_extras: list[Path] = []
    metallic_hint = roughness_hint = emissive_hint = origem_textura = ""
    if delight_ativo and dl_script.is_file() and cutout_png.is_file():
        dl = delight_fn(cutout_png, destino, env)
        delight_meta, origem_textura = dl["report"], dl["albedo"]
        metallic_hint, roughness_hint = dl["metallic_hint"], dl["roughness_hint"]
        emissive_hint, arquivos_extras = dl.get("emissive_hint", ""), dl["arquivos"]

    modelo: dict[str, Any] = {
        "schema": "forge3d/bruto-extrude@1", "modo": str(item.get("parte") or "arma"),
        "imagem": "input_cutout.png", "origem_nome": imagem.name, "pivos": {}, "concept": concept_meta,
    }
    for chave_m, val_m in (
        ("origem_textura", origem_textura), ("metallic_hint", metallic_hint),
        ("roughness_hint", roughness_hint), ("emissive_hint", emissive_hint),
    ):
        if val_m:
            modelo[chave_m] = val_m

    arq_modelo, resultado_path = destino / "modelo.json", destino / "i23d_resultado.json"
    arquivos = [arq_modelo, cutout_png, resultado_path, *arquivos_extras]
    meta_raw: dict[str, Any] = {
        "modelo": "procedural", "modo": modelo["modo"],
        "cutout": cutout_info, "delight": delight_meta, "concept": concept_meta,
    }
    anexar_concept_vistas(modelo, meta_raw, arquivos, destino, item, concept_meta)
    arq_modelo.write_text(json.dumps(modelo, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    resultado: dict[str, Any] = {
        "ok": True, "modo": "extrude_2d", "modelo": "procedural", "parte": modelo["modo"],
        "cutout": cutout_info, "delight": delight_meta, "tempo_provider_s": round(time.monotonic() - t0, 3),
    }
    resultado_path.write_text(json.dumps(resultado, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return "forge3d/bruto-extrude@1", arquivos, meta_raw
