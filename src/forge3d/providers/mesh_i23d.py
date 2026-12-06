"""Execucao i23d (cutout 2D, delight com emissive e inferencia TripoSR)."""

from __future__ import annotations

import contextlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import concept_preflight as _preflight
from . import mesh_diag as _diag
from . import mesh_trellis as _trellis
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


def _processar_vistas_i23d(
    vistas: dict[str, str], modelo: dict[str, Any], arquivos: list[Path], destino: Path,
    origem_textura: str, delight_ativo: bool, dl_script: Path,
    delight_fn: Callable[[Path, Path, dict[str, str]], dict[str, Any]], env: dict[str, str],
) -> None:
    eh_trellis = _diag.facade_attr("modelo_escolhido", _diag.modelo_escolhido)() == "trellis"
    if eh_trellis:
        for v_extra in ("left", "right"):
            raw_rm = vistas.pop(v_extra, None)
            if raw_rm:
                p_rm = Path(raw_rm)
                if p_rm in arquivos:
                    arquivos.remove(p_rm)

    if "front" in vistas and origem_textura:
        front_tex = destino / origem_textura
        if front_tex.is_file():
            vistas["front"] = str(front_tex)
            if front_tex not in arquivos:
                arquivos.append(front_tex)

    pbr_hints: dict[str, dict[str, str]] = {}
    front_hints: dict[str, str] = {}
    if modelo.get("metallic_hint"):
        front_hints["metallic"] = str(modelo["metallic_hint"])
    if modelo.get("roughness_hint"):
        front_hints["roughness"] = str(modelo["roughness_hint"])
    if front_hints:
        pbr_hints["front"] = front_hints

    pg_script = _diag.facade_attr("script_pose_guard", _diag.script_pose_guard)()
    py_img = _diag.facade_attr("_python_imagem", _diag._python_imagem)()
    if not py_img.is_file():
        py_img = Path(sys.executable)
    timeout_s = _diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S)
    alfa_fn = _diag.facade_attr("_alfa_util", _diag._alfa_util)

    for v in ("back", "left", "right"):
        raw_v = vistas.get(v)
        if not raw_v:
            continue
        v_atual = Path(raw_v)
        if not v_atual.is_file():
            continue
        if not alfa_fn(v_atual)[0]:
            pre_back = (destino / "input_back_rgba.png") if v == "back" else None
            if pre_back is not None and pre_back.is_file() and alfa_fn(pre_back)[0]:
                v_atual = pre_back
                if pre_back not in arquivos:
                    arquivos.append(pre_back)
            elif pg_script.is_file():
                rgba_v = destino / f"concept_{v}_rgba.png"
                cut_json = destino / f"cutout_{v}_resultado.json"
                try:
                    proc = _diag.subproc_run(
                        [
                            str(py_img), str(pg_script), "--acao", "decompor",
                            "--imagem", str(v_atual), "--saida-png", str(rgba_v), "--resultado", str(cut_json),
                        ],
                        capture_output=True, text=True, timeout=timeout_s, env=env,
                    )
                    if proc.returncode == 0 and rgba_v.is_file():
                        v_atual = rgba_v
                        if rgba_v not in arquivos:
                            arquivos.append(rgba_v)
                    else:
                        sys.stderr.write(f"[mesh_i23d] aviso recorte 2D vista '{v}' falhou (exit {proc.returncode}); mantendo original\n")
                except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
                    sys.stderr.write(f"[mesh_i23d] aviso recorte 2D vista '{v}' indisponivel ({exc}); mantendo original\n")
            else:
                sys.stderr.write(f"[mesh_i23d] aviso pose_guard.py ausente ({pg_script}); mantendo vista '{v}' original\n")

        if delight_ativo and not eh_trellis and dl_script.is_file() and v_atual.is_file():
            subdir_v = destino / f"_dl_{v}"
            subdir_v.mkdir(parents=True, exist_ok=True)
            try:
                dl_v = delight_fn(v_atual, subdir_v, env)
                alb_nome = str(dl_v.get("albedo") or "")
                alb_src = subdir_v / alb_nome if alb_nome else None
                if alb_src is not None and alb_src.is_file():
                    delit_v = destino / f"concept_{v}_delit.png"
                    shutil.copyfile(alb_src, delit_v)
                    v_atual = delit_v
                    if delit_v not in arquivos:
                        arquivos.append(delit_v)
                hints_v: dict[str, str] = {}
                for chave_dl, chave_out, sufixo_arq in (
                    ("metallic_hint", "metallic", "metallic_hint.png"),
                    ("roughness_hint", "roughness", "roughness_hint.png"),
                ):
                    nome_h = str(dl_v.get(chave_dl) or "")
                    src_h = subdir_v / nome_h if nome_h else None
                    if src_h is not None and src_h.is_file():
                        dst_h = destino / f"vista_{v}_{sufixo_arq}"
                        shutil.copyfile(src_h, dst_h)
                        hints_v[chave_out] = dst_h.name
                        if dst_h not in arquivos:
                            arquivos.append(dst_h)
                if hints_v:
                    pbr_hints[v] = hints_v
            except (subprocess.TimeoutExpired, OSError, ValueError, KeyError) as exc:
                sys.stderr.write(f"[mesh_i23d] aviso delight vista '{v}' falhou ({exc}); mantendo {v_atual.name}\n")
            finally:
                shutil.rmtree(subdir_v, ignore_errors=True)
        vistas[v] = str(v_atual)

    modelo["vistas_ortograficas"] = dict(vistas)
    if pbr_hints:
        modelo["vistas_pbr_hints"] = pbr_hints


def _item_eh_3_4(item: dict[str, Any], concept_meta: dict[str, Any] | None) -> bool:
    tags = item.get("tags") or ()
    if isinstance(tags, (list, tuple, set)):
        for tag in tags:
            tl = str(tag or "").strip().lower()
            if any(k in tl for k in ("3/4", "3_4", "three_quarter", "three-quarter", "tres_quartos")):
                return True
    for chave in ("angulo", "camera", "view"):
        vl = str(item.get(chave) or "").strip().lower()
        if any(k in vl for k in ("3/4", "3_4", "three_quarter")):
            return True
    return isinstance(concept_meta, dict) and (
        concept_meta.get("vista_3_4") is True or "3/4" in str(concept_meta.get("pose") or "").lower()
    )


def _resolver_back_trellis(
    vo_item: Any, concept_meta: dict[str, Any] | None, preservar_back: bool, env: dict[str, str], item_id: Any,
) -> Path | None:
    from ..errors import erro_provider_run

    if not preservar_back:
        return None
    try:
        if _trellis.multiview_back_trellis2(env) == "off":
            return None
    except ValueError as exc:
        raise erro_provider_run(f"parametro invalido para TRELLIS.2 local: {exc}", id=item_id, modelo="trellis") from exc
    cands: list[Any] = []
    if isinstance(vo_item, dict):
        cands.append(vo_item.get("back"))
    if isinstance(concept_meta, dict) and isinstance(concept_meta.get("vistas"), dict):
        cands.append(concept_meta["vistas"].get("back"))
    for raw in cands:
        if raw:
            p = Path(str(raw)).expanduser()
            if p.is_file():
                return p
    return None


def executar_i23d_step(
    item: dict, destino: Path, imagem: Path, concept_meta: dict | None,
    env: dict[str, str], t0: float,
    pose_guard_fn: Callable[[dict, Path, Path, dict[str, str]], tuple[Path, dict[str, Any]]],
    delight_fn: Callable[[Path, Path, dict[str, str]], dict[str, Any]],
    gpu_lock_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    from ..errors import erro_provider_run

    qualidade_fn = _diag.facade_attr("_qualidade", _diag._qualidade)
    decidir_rembg = _diag.facade_attr("_decidir_rembg", _diag._decidir_rembg)
    delight_ativo_fn = _diag.facade_attr("_delight_ativo", _diag._delight_ativo)
    dl_script_fn = _diag.facade_attr("script_delight", _diag.script_delight)

    resultado_path = destino / "i23d_resultado.json"
    modelo_ativo = _diag.facade_attr("modelo_escolhido", _diag.modelo_escolhido)()
    vistas_raw = item.get("vistas")
    pediu_v4 = (not isinstance(vistas_raw, bool)) and vistas_raw in (4, "4")
    pediu_v1 = (not isinstance(vistas_raw, bool)) and vistas_raw in (1, "1")
    vo_item = item.get("vistas_ortograficas")
    tem_back_exp = isinstance(vo_item, dict) and bool(str(vo_item.get("back") or "").strip())
    tem_back_cmeta = (
        isinstance(concept_meta, dict)
        and isinstance(concept_meta.get("vistas"), dict)
        and bool(str(concept_meta["vistas"].get("back") or "").strip())
    )
    eh_humanoide = str(item.get("tipo") or "").strip().lower() == "personagem_humanoide"
    preservar_back_trellis = (
        modelo_ativo == "trellis"
        and not _item_eh_3_4(item, concept_meta)
        and not pediu_v1
        and ((eh_humanoide and (pediu_v4 or tem_back_cmeta)) or tem_back_exp)
    )
    if modelo_ativo == "trellis":
        remover_fundo, motivo_rembg = decidir_rembg(imagem, concept_meta)
        pose_guard_report: dict[str, Any] = {"modo": "trellis2_local", "ignorado": True}
        back_src_path = _resolver_back_trellis(vo_item, concept_meta, preservar_back_trellis, env, item.get("id"))
        fn_tr = _trellis.executar_i23d_trellis2_local
        params_tr = inspect.signature(fn_tr).parameters
        aceita_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params_tr.values())
        kwargs_tr: dict[str, Any] = {}
        if "gpu_lock_factory" in params_tr:
            kwargs_tr["gpu_lock_factory"] = gpu_lock_factory
        if back_src_path is not None and ("imagem_back" in params_tr or aceita_kw):
            kwargs_tr["imagem_back"] = back_src_path
        resultado = fn_tr(item, destino, imagem, env, **kwargs_tr)
        preflight_2d = resultado.get("preflight_2d")
    else:
        dir_venv_fn = _diag.facade_attr("dir_venv", _diag.dir_venv)
        infer_fn = _diag.facade_attr("script_inferencia", _diag.script_inferencia)
        rembg_mod_fn = _diag.facade_attr("_rembg_modelo", _diag._rembg_modelo)
        device_fn = _diag.facade_attr("_device", _diag._device)
        imagem, pose_guard_report = pose_guard_fn(item, imagem, destino, env)
        destino.mkdir(parents=True, exist_ok=True)
        imagem, preflight_2d = _preflight.validar_e_preparar_concept_2d(imagem, destino, item=item, env=env)
        if not preflight_2d.get("ok", True):
            erros_pf = ", ".join(str(e) for e in (preflight_2d.get("erros") or ())) or "invalido"
            raise erro_provider_run(f"preflight 2D reprovou concept ({erros_pf})", id=item.get("id"), preflight_2d=preflight_2d)

        mc_default = "320" if qualidade_fn(item) in ("hero", "ultra") else "256"
        resolucao = os.environ.get("FORGE3D_MC_RESOLUTION", mc_default)
        timeout_s = _diag.facade_attr("TIMEOUT_S", _diag.TIMEOUT_S)
        modelo_hf = _diag.facade_attr("MODELO_HF", _diag.MODELO_HF)
        dev_str = device_fn()
        comando = [
            str(dir_venv_fn() / "bin" / "python"), str(infer_fn()), "--imagem", str(imagem),
            "--saida-dir", str(destino), "--resultado", str(resultado_path),
            "--modelo", modelo_hf, "--mc-resolution", str(int(resolucao)), "--device", dev_str,
        ]
        remover_fundo, motivo_rembg = decidir_rembg(imagem, concept_meta)
        if remover_fundo:
            comando.extend(["--remover-fundo", "--rembg-modelo", rembg_mod_fn()])

        lock_ctx = (
            gpu_lock_factory()
            if (gpu_lock_factory is not None and not dev_str.startswith("cpu"))
            else contextlib.nullcontext()
        )
        try:
            with lock_ctx:
                proc = _diag.subproc_run(
                    comando, capture_output=True, text=True, timeout=timeout_s, env=env
                )
        except subprocess.TimeoutExpired:
            raise erro_provider_run(f"timeout de {timeout_s}s na inferência i23d", id=item.get("id")) from None
        except OSError as exc:
            raise erro_provider_run(f"falha ao executar a venv de i23d: {exc}", id=item.get("id")) from exc

        if not resultado_path.is_file():
            raise erro_provider_run(
                "i23d não escreveu resultado.json",
                id=item.get("id"), exit=proc.returncode, stderr=(proc.stderr or proc.stdout or "")[-2000:],
            )
        resultado = ler_json_obrigatorio(resultado_path, "i23d", item.get("id"))
        if not resultado.get("ok"):
            raise erro_provider_run(
                f"i23d falhou: {resultado.get('erro')}",
                id=item.get("id"), stderr=(resultado.get("traceback") or "")[-2000:],
            )
        resultado["preflight_2d"] = preflight_2d

    glb = destino / "modelo.glb"
    if not glb.is_file():
        raise erro_provider_run(f"i23d não produziu modelo.glb em {destino}", id=item.get("id"))

    input_png = destino / "input.png"
    input_rgba_png = destino / "input_rgba.png"
    entrada_tex = input_rgba_png if input_rgba_png.is_file() else input_png
    delight_ativo = delight_ativo_fn(item)
    delight_report: dict[str, Any] = {"ativo": delight_ativo, "executado": False}
    origem_textura = entrada_tex.name
    metallic_hint = ""
    roughness_hint = ""
    emissive_hint = ""
    arquivos_extras = [input_rgba_png] if input_rgba_png.is_file() else []
    if delight_ativo and dl_script_fn().is_file() and entrada_tex.is_file():
        dl = delight_fn(entrada_tex, destino, env)
        delight_report = dl["report"]
        if dl["albedo"]:
            origem_textura = dl["albedo"]
        metallic_hint = dl["metallic_hint"]
        roughness_hint = dl["roughness_hint"]
        emissive_hint = dl.get("emissive_hint", "")
        arquivos_extras = [*arquivos_extras, *dl["arquivos"]]

    qual_item = qualidade_fn(item)
    tex_default = ("1024" if item.get("material_procedural") else "2048") if qual_item in ("hero", "ultra") else "1024"
    tex_max_lim = 2048 if qual_item in ("hero", "ultra") else 1024
    textura_px = int(os.environ.get("FORGE3D_TEX_PX", tex_default))
    modelo: dict[str, Any] = {
        "schema": "forge3d/bruto-arquivo@1",
        "arquivo": "modelo.glb",
        "origem_nome": imagem.name,
        "canonicalizar": True,
        "textura_px": max(64, min(textura_px, tex_max_lim)),
        "retopologia": str(item.get("retopologia") or "auto"),
        "pivos": {},
        "concept": concept_meta,
        "proteger_decimate": item.get("tipo")
        in ("personagem_humanoide", "criatura", "criatura_quadrupede", "criatura_alada", "montaria"),
    }
    if resultado.get("provedor") == "trellis2_local":
        modelo["frente_origem"] = "-Y"
    if item.get("material_procedural"):
        modelo["material_procedural"] = str(item["material_procedural"])
    if item.get("quadriflow_faces"):
        modelo["quadriflow_faces"] = int(item["quadriflow_faces"])
    if entrada_tex.is_file() or not delight_ativo:
        modelo["origem_textura"] = origem_textura
    if metallic_hint:
        modelo["metallic_hint"] = metallic_hint
    if roughness_hint:
        modelo["roughness_hint"] = roughness_hint
    if emissive_hint:
        modelo["emissive_hint"] = emissive_hint

    arq_modelo = destino / "modelo.json"
    arquivos = [arq_modelo, glb, resultado_path, input_png, *arquivos_extras]
    vistas_4_pedidas = (
        pediu_v4
        or bool((concept_meta or {}).get("vistas_extras_ignoradas_single_view"))
        or any(k in ((concept_meta or {}).get("vistas") or {}) for k in ("back", "left", "right"))
        or any(k in (vo_item or {}) for k in ("back", "left", "right"))
    )
    item_vistas, cmeta_vistas = item, concept_meta
    if modelo_ativo == "trellis":
        chaves_keep = ("front", "back") if preservar_back_trellis else ()
        if isinstance(vo_item, dict):
            item_vistas = {**item, "vistas_ortograficas": {k: v for k, v in vo_item.items() if k in chaves_keep}}
        if isinstance(concept_meta, dict) and isinstance(concept_meta.get("vistas"), dict):
            cmeta_vistas = {**concept_meta, "vistas": {k: v for k, v in concept_meta["vistas"].items() if k in chaves_keep}}
            if not preservar_back_trellis:
                modelo["concept"] = cmeta_vistas

    vistas_meta: dict[str, Any] = {}
    vistas = anexar_concept_vistas(modelo, vistas_meta, arquivos, destino, item_vistas, cmeta_vistas)
    if vistas:
        _processar_vistas_i23d(
            vistas, modelo, arquivos, destino, origem_textura, delight_ativo, dl_script_fn(), delight_fn, env
        )
    elif modelo_ativo == "trellis" and not preservar_back_trellis:
        modelo["vistas_ortograficas"] = {}
    if resultado.get("multiview_back") is True:
        modelo["multiview_back"] = True
    arq_modelo.write_text(
        json.dumps(modelo, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    if modelo_ativo == "trellis":
        if resultado.get("multiview_back") is True:
            resultado.pop("vistas_extras_ignoradas_single_view", None)
            vistas_laterais_pedidas = (
                pediu_v4
                or any(k in ((concept_meta or {}).get("vistas") or {}) for k in ("left", "right"))
                or any(k in (vo_item or {}) for k in ("left", "right"))
            )
            if vistas_laterais_pedidas:
                resultado["vistas_laterais_ignoradas_multiview_back"] = True
        elif vistas_4_pedidas:
            resultado["vistas_extras_ignoradas_single_view"] = True
    resultado["rembg"] = remover_fundo
    resultado["rembg_motivo"] = motivo_rembg
    resultado["pose_guard"] = pose_guard_report
    resultado["delight"] = delight_report
    resultado["tempo_provider_s"] = round(time.monotonic() - t0, 3)
    resultado_path.write_text(
        json.dumps(resultado, sort_keys=True, indent=1) + "\n", encoding="utf-8"
    )
    return {
        "schema": str(modelo["schema"]), "arquivos": arquivos, "resultado": resultado,
        "remover_fundo": remover_fundo, "motivo_rembg": motivo_rembg,
        "pose_guard_report": pose_guard_report, "delight_report": delight_report,
        "vistas_ortograficas": vistas or None,
    }
