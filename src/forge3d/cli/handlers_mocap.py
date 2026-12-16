"""Handlers mocap."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from .output import emit_json


def _script_mocap_retarget() -> Path:
    from .. import paths
    from ..errors import erro_ambiente

    for base in (paths.raiz_dados(), Path(__file__).resolve().parents[1] / "data"):
        alvo = base / "blender" / "mocap_retarget.py"
        if alvo.is_file():
            return alvo
    raise erro_ambiente("blender/mocap_retarget.py nao encontrado (repo ou dados do pacote)")


def _ler_ancoras_manifesto_cli(caminho_man: str) -> dict[str, list[float]] | None:
    from .. import config
    from ..errors import erro_spec

    raw_p = Path(caminho_man).expanduser()
    config.validar_caminho(raw_p, campo="manifesto")
    arq = config.normalizar(raw_p)
    config.validar_caminho(arq, campo="manifesto")
    if not arq.is_file():
        raise erro_spec(f"import-anim: manifesto nao encontrado: {arq}", manifesto=str(arq))
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise erro_spec(f"import-anim: manifesto ilegivel '{arq}': {exc}") from exc
    if not isinstance(dados, dict):
        raise erro_spec(f"import-anim: manifesto '{arq}' precisa ser um objeto JSON")
    rig = dados.get("rig")
    anc = rig.get("ancoras") if isinstance(rig, dict) else None
    if isinstance(anc, dict) and anc:
        return {
            str(k): [float(v) for v in vals]
            for k, vals in anc.items()
            if isinstance(vals, (list, tuple)) and len(vals) == 3
        }
    partes = dados.get("partes")
    if isinstance(partes, list):
        ext = {
            str(p["nome"]): [float(v) for v in p["ancora"]]
            for p in partes
            if isinstance(p, dict) and p.get("nome") and isinstance(p.get("ancora"), (list, tuple)) and len(p["ancora"]) == 3
        }
        if ext:
            return ext
    return None


def import_anim(args) -> int:
    from .. import bvh_reader, config, motion_clip, post, profiles, rbx_anim
    from ..errors import erro_ambiente, erro_bpy, erro_spec

    orig_raw = Path(str(args.origem)).expanduser()
    out_raw = Path(str(args.out)).expanduser()
    config.validar_caminho(orig_raw, campo="origem")
    config.validar_caminho(out_raw, campo="out")
    orig_p = config.normalizar(orig_raw)
    out_p = config.normalizar(out_raw)
    config.validar_caminho(orig_p, campo="origem")
    config.validar_caminho(out_p, campo="out")
    if not orig_p.is_file():
        raise erro_spec(f"import-anim: arquivo de origem nao encontrado: {orig_p}", origem=str(orig_p))

    faixa_s: list[float] | None = None
    if args.faixa:
        partes_f = [p.strip() for p in str(args.faixa).split(",") if p.strip()]
        if len(partes_f) != 2:
            raise erro_spec(f"import-anim: --faixa invalida '{args.faixa}' (esperado INI,FIM)")
        try:
            faixa_s = [float(partes_f[0]), float(partes_f[1])]
        except ValueError as exc:
            raise erro_spec(f"import-anim: --faixa nao numerica '{args.faixa}'") from exc

    fmt = str(args.formato or "auto").strip().lower()
    if fmt == "auto":
        suf_in = orig_p.suffix.lower()
        if suf_in == ".bvh":
            fmt = "bvh"
        elif suf_in == ".json":
            fmt = "motion_clip"
        else:
            raise erro_spec(
                f"import-anim: nao foi possivel inferir formato de '{orig_p.name}' (use --formato bvh|motion_clip)"
            )

    if fmt == "bvh":
        clip = bvh_reader.ler_bvh(
            orig_p,
            nome=args.nome,
            loop=False if args.loop is None else bool(args.loop),
            in_place=True if args.in_place is None else bool(args.in_place),
            faixa_s=faixa_s,
            licenca=args.licenca if args.licenca is not None else "CC0-1.0",
        )
        if args.suavizar:
            clip = motion_clip.normalizar_clipe_mocap(clip, suavizar=True)
    else:
        clip = motion_clip.carregar_motion_clip(orig_p)
        if args.licenca is not None:
            clip["proveniencia"]["licenca"] = motion_clip.validar_licenca_animacao(
                args.licenca, extrator=clip["proveniencia"].get("extrator")
            )
        clip = motion_clip.normalizar_clipe_mocap(
            clip,
            nome=args.nome,
            loop=args.loop,
            in_place=args.in_place,
            faixa_s=faixa_s,
            suavizar=bool(args.suavizar),
        )

    perfil_doc = profiles.carregar(args.perfil)
    suf_out = out_p.suffix.lower()
    if suf_out == ".json":
        motion_clip.salvar_motion_clip(clip, out_p)
        relatorio: dict = {
            "ok": True,
            "formato_saida": "motion_clip",
            "saida": str(out_p),
            "bytes": out_p.stat().st_size,
            "clipe": clip["nome"],
            "fps": clip["fps"],
            "duracao_s": clip["duracao_s"],
            "frames": len(clip["frames"]),
            "loop": clip["loop"],
            "in_place": clip["in_place"],
            "perfil": args.perfil,
        }
    elif suf_out == ".rbxmx":
        ancoras_man = _ler_ancoras_manifesto_cli(args.manifesto) if args.manifesto else None
        mps = float((perfil_doc.get("unidades") or {}).get("metros_por_stud", 0.28))
        rel_rbx = rbx_anim.exportar_motion_clip_rbxmx(
            clip, out_p, modo_rig=str(args.modo_rig or "motor6d"), ancoras=ancoras_man, mps=mps
        )
        relatorio = {**rel_rbx, "formato_saida": "rbxmx", "perfil": args.perfil}
    elif suf_out == ".glb":
        if not args.alvo:
            raise erro_spec("import-anim: saida .glb exige --alvo <rig.glb>")
        alvo_raw = Path(str(args.alvo)).expanduser()
        config.validar_caminho(alvo_raw, campo="alvo")
        alvo_p = config.normalizar(alvo_raw)
        config.validar_caminho(alvo_p, campo="alvo")
        if not alvo_p.is_file():
            raise erro_spec(f"import-anim: rig --alvo nao encontrado: {alvo_p}", alvo=str(alvo_p))
        esq = profiles.esqueleto_padrao(perfil_doc)
        clipe_pipe = motion_clip.converter_para_clipe_pipeline(clip, perfil_doc, esq, origem_animacao=fmt)
        script_ret = _script_mocap_retarget()
        with tempfile.TemporaryDirectory(prefix="forge3d-import-anim-") as td:
            td_p = Path(td)
            tmp_glb = td_p / "retargeted.glb"
            res_json = td_p / "resultado.json"
            job_json = td_p / "job.json"
            job_json.write_text(
                json.dumps(
                    {
                        "alvo_glb": str(alvo_p),
                        "saida_glb": str(tmp_glb),
                        "saida_resultado": str(res_json),
                        "perfil": {k: v for k, v in perfil_doc.items() if not str(k).startswith("_")},
                        "clipes": [clipe_pipe],
                        "aplicar_ik_pes": True,
                        "aplicar_ground_clamp": True,
                    },
                    sort_keys=True,
                    indent=1,
                ),
                encoding="utf-8",
            )
            cmd = [
                post.binario(),
                "--background",
                "--factory-startup",
                "--python",
                str(script_ret),
                "--",
                str(job_json),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            except subprocess.TimeoutExpired as exc:
                raise erro_bpy("import-anim: timeout de 600s no Blender") from exc
            except OSError as exc:
                raise erro_ambiente(f"import-anim: falha ao executar Blender: {exc}") from exc
            if not res_json.is_file():
                raise erro_bpy(
                    "import-anim: Blender nao gravou resultado.json",
                    stderr=(proc.stderr or proc.stdout or "")[-2000:],
                )
            res_bl = json.loads(res_json.read_text(encoding="utf-8"))
            if not res_bl.get("ok") or not tmp_glb.is_file():
                raise erro_bpy(
                    f"import-anim: retarget Blender falhou: {res_bl.get('erro')}",
                    stderr=res_bl.get("traceback"),
                )
            out_p.parent.mkdir(parents=True, exist_ok=True)
            tmp_dest = out_p.with_name(out_p.name + ".tmp")
            shutil.copyfile(tmp_glb, tmp_dest)
            tmp_dest.replace(out_p)
        relatorio = {
            "ok": True,
            "formato_saida": "glb",
            "saida": str(out_p),
            "alvo": str(alvo_p),
            "bytes": out_p.stat().st_size,
            "clipe": clip["nome"],
            "duracao_s": clip["duracao_s"],
            "frames": len(clip["frames"]),
            "loop": clip["loop"],
            "perfil": args.perfil,
            "esqueleto": res_bl.get("esqueleto"),
            "animacoes": res_bl.get("animacoes", []),
        }
    else:
        raise erro_spec(
            f"import-anim: extensao de --out nao suportada '{suf_out}' (use .motion.json, .json, .rbxmx ou .glb)"
        )

    if args.json:
        emit_json(relatorio)
    else:
        print(
            f"{relatorio['formato_saida']} {relatorio['saida']}  clipe {relatorio['clipe']}  "
            f"{relatorio.get('frames', relatorio.get('keyframes', 0))} frames  {relatorio['bytes']} B"
        )
    return 0


def capture_anim(args) -> int:
    from ..errors import erro_spec
    from ..providers import mocap

    faixa_s: list[float] | None = None
    if args.faixa:
        partes_f = [p.strip() for p in str(args.faixa).split(",") if p.strip()]
        if len(partes_f) != 2:
            raise erro_spec(f"capture-anim: --faixa invalida '{args.faixa}' (esperado INI,FIM)")
        try:
            faixa_s = [float(partes_f[0]), float(partes_f[1])]
        except ValueError as exc:
            raise erro_spec(f"capture-anim: --faixa nao numerica '{args.faixa}'") from exc

    relatorio = mocap.capturar_video(
        args.video,
        args.out,
        extrator=str(args.extrator or "mediapipe"),
        nome=args.nome,
        fps=args.fps,
        faixa_s=faixa_s,
        in_place=bool(args.in_place),
        loop=bool(args.loop),
        suavizar=bool(args.suavizar),
        device=str(args.device or "auto"),
    )
    saida_cli = {k: v for k, v in relatorio.items() if k != "clip"}
    saida_cli["clipe"] = relatorio["nome"]
    if args.json:
        emit_json(saida_cli)
    else:
        print(
            f"motion_clip {relatorio['saida']}  clipe {relatorio['nome']}  "
            f"{relatorio['frames']} frames  {relatorio['duracao_s']}s  "
            f"extrator {relatorio['extrator']}  device {relatorio['device_usado']}  {relatorio['bytes']} B"
        )
    return 0
