"""Handlers CLI de upload, exportacao Roblox e sincronizacao."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import publish
from .output import emit_json


def _ler_manifesto_dict(arq_man: Path) -> dict | None:
    try:
        dados = json.loads(arq_man.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return dados if isinstance(dados, dict) else None


def _extrair_meta_manifesto(arq_man: Path, dados: dict) -> dict[str, str]:
    meta: dict[str, str] = {"origem": str(arq_man.parent)}
    raw_proj = dados.get("projeto")
    if isinstance(raw_proj, str):
        proj = raw_proj.strip()
        if proj:
            meta["projeto"] = proj
    return meta


def _metadados_manifesto_adjacente(arquivo_res: Path, nome_relatorio: str) -> dict[str, str]:
    arquivo_alvo = arquivo_res.resolve(strict=False)
    pastas: list[Path] = []
    for pasta_cand in (arquivo_alvo.parent, arquivo_alvo.parent.parent):
        if pasta_cand.is_dir() and pasta_cand not in pastas:
            pastas.append(pasta_cand)
    if not pastas:
        return {}

    # Prioridade 1: <stem>.manifest.json no diretorio direto do arquivo
    direto = arquivo_alvo.parent / f"{arquivo_alvo.stem}.manifest.json"
    if direto.is_file():
        dados_direto = _ler_manifesto_dict(direto)
        if dados_direto is not None:
            return _extrair_meta_manifesto(direto, dados_direto)

    candidatos: list[tuple[Path, dict]] = []
    vistos: set[Path] = set()
    for pasta in pastas:
        try:
            arqs = sorted(pasta.glob("*.manifest.json"))
        except OSError:
            continue
        for arq_man in arqs:
            if arq_man in vistos:
                continue
            vistos.add(arq_man)
            dados = _ler_manifesto_dict(arq_man)
            if dados is not None:
                candidatos.append((arq_man, dados))

    # Prioridade 2: correspondencia exata de caminho resolvido em files[].caminho
    for arq_man, dados in candidatos:
        raw_files = dados.get("files")
        if not isinstance(raw_files, list):
            continue
        for item in raw_files:
            if not isinstance(item, dict):
                continue
            raw_caminho = item.get("caminho")
            if not isinstance(raw_caminho, str) or not raw_caminho.strip():
                continue
            try:
                caminho_item = (arq_man.parent / raw_caminho.strip()).resolve(strict=False)
            except (OSError, ValueError, TypeError):
                continue
            if caminho_item == arquivo_alvo:
                return _extrair_meta_manifesto(arq_man, dados)

    # Prioridade 3 (fallback): correspondencia por asset_id/id do manifesto
    alvos_id = {arquivo_alvo.stem, nome_relatorio}
    for arq_man, dados in candidatos:
        try:
            raw_aid = dados.get("asset_id") or dados.get("id")
            if isinstance(raw_aid, (str, int)) and not isinstance(raw_aid, bool):
                aid = str(raw_aid).strip()
            else:
                aid = ""
        except (ValueError, TypeError):
            continue
        if aid and aid in alvos_id:
            return _extrair_meta_manifesto(arq_man, dados)
    return {}


def upload_asset(args, asset_type: str) -> int:
    from .. import upload

    arquivo_res = Path(args.arquivo).expanduser().resolve(strict=False)
    relatorio = upload.executar(
        args.arquivo,
        asset_type=asset_type,
        nome=args.nome,
        descricao=args.descricao,
        creator_id=args.creator_id,
        creator_type=args.creator_type,
        dry_run=args.dry_run,
        intervalo=args.intervalo,
        max_espera=args.max_espera,
        strip_embedded_textures=bool(getattr(args, "strip_embedded_textures", False)),
        wait_approved=bool(getattr(args, "wait_approved", True)),
        cdn_wait_s=getattr(args, "cdn_wait", None),
    )
    if not relatorio["dry_run"]:
        registro_ledger: dict[str, str] = {
            "evento": "upload",
            "id": str(relatorio["nome"]),
            "asset_id": str(relatorio["asset_id"]),
            "asset_type": str(relatorio["asset_type"]),
            "arquivo": str(arquivo_res),
        }
        registro_ledger.update(
            _metadados_manifesto_adjacente(arquivo_res, str(relatorio["nome"]))
        )
        publish.registrar_ledger(registro_ledger)

    if args.json:
        emit_json(relatorio)
    elif relatorio["dry_run"]:
        print("dry-run: nenhum request enviado")
        print(f"  POST {relatorio['url']}")
        print(
            f"  tipo {relatorio['asset_type']}  creator {relatorio['creator']}  "
            f"nome {relatorio['nome']}  {relatorio['bytes']} B  {relatorio['content_type']}"
        )
        print(f"  key: {'encontrada (nao impressa)' if relatorio['key_presente'] else 'ausente'}")
    else:
        print(
            f"{relatorio['asset_type']} assetId {relatorio['asset_id']}  "
            f"operation {relatorio['operation']}  moderacao {relatorio['moderation']}  "
            f"{relatorio['bytes']} B"
        )
    return 0


def upload_model(args) -> int:
    return upload_asset(args, "Model")


def upload_image(args) -> int:
    return upload_asset(args, "Image")


def upload_animation(args) -> int:
    return upload_asset(args, "Animation")


def export_anim(args) -> int:
    from .. import profiles, rbx
    from ..errors import erro_spec

    modo_rig = str(getattr(args, "modo_rig", "motor6d") or "motor6d")
    manifesto = getattr(args, "manifesto", None)

    if args.todos:
        relatorio = rbx.exportar_animacoes(
            args.lote,
            args.item,
            list(profiles.ANIMACOES_SUPORTADAS),
            saida=args.saida,
            modo_rig=modo_rig,
            manifesto=manifesto,
        )
    else:
        clipes = list(dict.fromkeys(c.strip() for c in str(args.clipe).split(",") if c.strip()))
        if not clipes:
            raise erro_spec("export-anim: informe ao menos um clipe em --clipe ou use --todos")
        if len(clipes) == 1:
            relatorio = rbx.exportar_animacao(
                args.lote,
                args.item,
                clipes[0],
                saida=args.saida,
                modo_rig=modo_rig,
                manifesto=manifesto,
            )
        else:
            relatorio = rbx.exportar_animacoes(
                args.lote,
                args.item,
                clipes,
                saida=args.saida,
                modo_rig=modo_rig,
                manifesto=manifesto,
            )

    if args.json:
        emit_json(relatorio)
    elif "clipes" in relatorio:
        nomes = ",".join(relatorio["clipes"])
        kf_resumo = ", ".join(f"{k}:{v}" for k, v in relatorio["keyframes"].items())
        print(
            f"rbxmx {relatorio['saida']}  clipes {nomes}  "
            f"keyframes ({kf_resumo})  {relatorio['bytes']} B"
        )
    else:
        print(
            f"rbxmx {relatorio['saida']}  clipe {relatorio['clipe']}  "
            f"{relatorio['keyframes']} keyframes  {relatorio['bytes']} B"
        )
    return 0


def export_r15(args) -> int:
    from .. import rbx
    from ..errors import erro_spec

    asset_ids_map: dict[str, str] | None = None
    raw_asset_ids = getattr(args, "asset_ids", None)
    if raw_asset_ids:
        arq_ids = Path(str(raw_asset_ids)).expanduser()
        try:
            dados_ids = json.loads(arq_ids.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise erro_spec(f"export-r15: falha ao ler --asset-ids '{arq_ids}': {exc}") from exc
        if not isinstance(dados_ids, dict):
            raise erro_spec(f"export-r15: --asset-ids '{arq_ids}' precisa ser um objeto JSON")
        asset_ids_map = {
            str(k): str(v) for k, v in dados_ids.items() if k and v is not None and str(v).strip()
        }

    model_id = getattr(args, "model_id", None)
    rascunho_local = bool(getattr(args, "rascunho_local", False))
    relatorio = rbx.exportar_r15(
        args.lote,
        args.item,
        args.saida,
        anchored_root=args.anchored_root,
        texturas_dir=args.texturas_dir,
        asset_ids=asset_ids_map,
        ledger=False if args.no_ledger else True,
        modo_rig=args.modo_rig,
        model_id=model_id,
        exigir_asset_ids=(not rascunho_local and not model_id),
    )
    if args.json:
        emit_json(relatorio)
    else:
        extra = "  +SurfaceAppearance" if relatorio.get("textura") else ""
        if relatorio.get("model_id"):
            extra += f"  model_id={relatorio['model_id']}"
        print(
            f"rbxlx {relatorio['saida']}  {relatorio['partes']} partes  "
            f"{relatorio['motores']} motores  {relatorio['bytes']} B{extra}"
        )
        sa = relatorio.get("surface_appearance") or {}
        if any(str(v).startswith("rbxassetid://") for v in sa.values()):
            print(
                "nota: PlaceId == 0 no .rbxlx local; no Roblox Studio use 'Save to Roblox' "
                "(ou 3D Importer) para pre-carregar os Image rbxassetid:// do SurfaceAppearance."
            )
    return 0


def export_surface(args) -> int:
    from .. import rbx

    origem = Path(args.origem).expanduser()
    item_id = (args.item or "").strip() or None
    saida: str | Path | None = args.saida
    if saida is None and origem.exists():
        if origem.is_file():
            nome_base = item_id
            if not nome_base:
                try:
                    dados = json.loads(origem.read_text(encoding="utf-8"))
                    if isinstance(dados, dict):
                        nome_base = str(dados.get("asset_id") or dados.get("id") or "").strip() or None
                except (OSError, ValueError):
                    nome_base = None
            if not nome_base:
                nome_base = origem.stem.removesuffix(".manifest")
            saida = origem.parent / f"{nome_base}_surface.rbxmx"
        elif origem.is_dir():
            nome_base = item_id or "surface"
            saida = origem / f"{nome_base}_surface.rbxmx"

    relatorio = rbx.exportar_surface_appearance(
        origem,
        item_id=item_id,
        saida=saida,
        ledger=None if args.no_ledger else True,
    )
    if args.json:
        emit_json(relatorio)
    else:
        canais = ",".join(sorted(relatorio["mapas"]))
        print(
            f"rbxmx {relatorio['saida']}  canais {canais}  "
            f"materiais {relatorio['materiais']}  {relatorio['bytes']} B"
        )
    return 0


def export_acessorio(args) -> int:
    from .. import rbx

    origem = Path(args.origem).expanduser()
    item_id = (args.item or "").strip() or None
    tipo_item = str(getattr(args, "tipo", "Accessory") or "Accessory")
    sufixo = "tool" if tipo_item.strip().lower() == "tool" else "accessory"
    saida: str | Path | None = args.saida
    if saida is None and origem.exists():
        if origem.is_file():
            nome_base = item_id or origem.stem.removesuffix(".manifest")
            saida = origem.parent / f"{nome_base}_{sufixo}.rbxmx"
        elif origem.is_dir():
            nome_base = item_id or sufixo
            saida = origem / f"{nome_base}_{sufixo}.rbxmx"

    relatorio = rbx.exportar_acessorio_rbxmx(
        origem,
        item_id=item_id,
        saida=saida,
        ledger=None if args.no_ledger else True,
        tipo_item_roblox=tipo_item,
    )
    if args.json:
        emit_json(relatorio)
    else:
        print(
            f"rbxmx {relatorio['saida']}  attachment {relatorio['attachment']}  "
            f"skinned={relatorio['skinned']}  {relatorio['bytes']} B"
        )
    return 0


def sync_cmd(args) -> int:
    from .. import sync

    relatorio = sync.executar(
        args.origem,
        args.para,
        limpar=args.limpar,
        rojo_lua=args.rojo_lua,
        godot_gd=args.godot_gd,
        gd_class_name=args.gd_class_name,
        res_prefix=args.res_prefix,
    )
    if args.json:
        emit_json(relatorio)
    else:
        extra = f"  rojo={relatorio['rojo_lua']} ({relatorio['rojo_assets']})" if "rojo_lua" in relatorio else ""
        if "godot_gd" in relatorio:
            extra += f"  godot={relatorio['godot_gd']} ({relatorio['godot_assets']})"
        print(
            f"sync {relatorio['origem']} -> {relatorio['destino']}  "
            f"{relatorio['ativos']} ativo(s), {len(relatorio['copiados'])} copiado(s), "
            f"{len(relatorio['removidos'])} removido(s), {relatorio['bytes']} B{extra}"
        )
    return 0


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
