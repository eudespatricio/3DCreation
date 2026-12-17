"""Execucao individual de item no pipeline: gerar -> pos-processar -> segmentar -> QC -> cache."""

from __future__ import annotations

import copy
import inspect
import time
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import (
    __version__,
    animacao,
    cache_diag,
    locks,
    motion_clip,
    paths,
    post,
    profiles,
    providers,
    publish,
    qc_geom,
    qc_glb,
    spec,
)
from .canonical import sha256_arquivo
from .errors import EXIT_QC, ForgeError, erro_licenca
from .plan import perfil_resolvido

__all__ = ["_falha_recuperavel_pos_cpu", "executar_item", "finalizar_item_cpu", "preparar_item_bruto"]


def _aceita_kwarg(fn: Callable[..., Any], nome: str) -> bool:
    """``fn`` aceita ``nome`` por keyword (explicito ou ``**kwargs``)? Builtins sem assinatura: nao."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    p = params.get(nome)
    if p is not None and p.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    ):
        return True
    return any(param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values())


def _esqueleto_divergente(medidas: dict) -> tuple[str, str] | None:
    """D-03: devolve (pedido, real) quando o esqueleto medido difere do pedido; None quando ok."""
    pedido = medidas.get("esqueleto_pedido")
    real = medidas.get("esqueleto")
    if pedido and real and str(pedido) != str(real):
        return str(pedido), str(real)
    return None


def _clipes_pedidos(item: dict) -> list[str] | None:
    bruto = [*(item.get("animacoes_base") or []), *(item.get("clipes") or [])]
    if not bruto:
        return None
    return list(dict.fromkeys(str(c) for c in bruto))


def _resolver_clipes_pos(item: dict, perfil: dict) -> list[dict]:
    """Combina clipes procedurais (`animacoes_base`/`clipes`) e MoCap (`animacoes[]` bvh/motion_clip) em CPU."""
    esq = profiles.esqueleto_para_item(perfil, item)
    seed_eff = item.get("seed") if str(item.get("rota") or "") != "blocky" else None
    entries = [a for a in (item.get("animacoes") or []) if isinstance(a, dict) and a.get("nome")]
    mocap_por_nome = {
        str(a["nome"]).strip(): a
        for a in entries
        if str(a.get("formato") or "").strip().lower() in ("bvh", "motion_clip")
    }
    decl_por_nome = {str(a["nome"]).strip(): a for a in entries if str(a["nome"]).strip() not in mocap_por_nome}
    nomes_proc = [
        n
        for n in list(dict.fromkeys([*(_clipes_pedidos(item) or []), *decl_por_nome.keys()]))
        if n not in mocap_por_nome
    ]
    saida: list[dict] = []
    for g in animacao.clipes(perfil, esq, nomes_proc or None, seed=seed_eff, postura_preset=item.get("postura_preset")):
        g_out = dict(g)
        nome_g = str(g_out["nome"])
        if nome_g in decl_por_nome:
            decl = decl_por_nome[nome_g]
            if "loop" in decl and decl["loop"] is not None:
                g_out["loop"] = bool(decl["loop"])
            g_out["origem_animacao"] = str(decl.get("formato") or "keyframe")
        else:
            g_out.setdefault("origem_animacao", "procedural")
        saida.append(g_out)
    for entry in entries:
        nome_e = str(entry["nome"]).strip()
        if nome_e in mocap_por_nome:
            saida.append(motion_clip.carregar_clipe_animacao_item(entry, perfil, esq))
    return saida


def _pos_processar(
    item: dict,
    perfil: dict,
    bruto,
    run_id: str,
    *,
    env_extra: dict[str, str] | None = None,
) -> dict:
    eh_retry = bool(env_extra and str(env_extra.get("FORGE3D_POST_RETRY") or "").strip() == "1")
    final = paths.dir_staging() / run_id / item["id"] / ("final_retry" if eh_retry else "final")
    if eh_retry and final.exists():
        shutil.rmtree(final)
    final.mkdir(parents=True, exist_ok=True)
    job: dict = {
        "bruto_dir": str(bruto.dir),
        "bruto_arquivo": "modelo.json",
        "saida_dir": str(final),
        "saida_resultado": str(final / "resultado.json"),
        "perfil": perfil_resolvido(perfil),
        "item": {k: v for k, v in item.items() if not k.startswith("_")},
        "nome_base": item["id"],
        "nome_arquivo": f"{item['id']}.glb",
        # D66/D69: clipes procedurais e MoCap (`bvh`/`motion_clip`, 0 GPU) viajam prontos para o Blender.
        "clipes": _resolver_clipes_pos(item, perfil),
    }
    for chave_opt in (
        "material_procedural",
        "suavizacao_normais",
        "provider_conceito",
        "template_humanoide",
        "sockets",
        "detalhe_alto",
        "pbr_zonas",
        "quantidade_cena",
        "render_fidelity_roblox",
        "alpha_cards",
        "alinhamento_textura",
        "smart_fit",
    ):
        if chave_opt in item:
            job[chave_opt] = item[chave_opt]
    if "clipes" in item:
        job["clipes_pedidos"] = list(item["clipes"])

    resultado = post.executar(job, env_extra=env_extra) if env_extra is not None else post.executar(job)
    medidas_res = resultado.get("medidas")
    if isinstance(medidas_res, dict) and isinstance(medidas_res.get("animacoes"), list):
        meta_clipes = {str(c.get("nome") or ""): c for c in (job.get("clipes") or []) if isinstance(c, dict)}
        for anim_m in medidas_res["animacoes"]:
            if isinstance(anim_m, dict) and (src_c := meta_clipes.get(str(anim_m.get("nome") or ""))) is not None:
                if "loop" in src_c and "loop" not in anim_m:
                    anim_m["loop"] = bool(src_c["loop"])
                anim_m.setdefault("origem_animacao", str(src_c.get("origem_animacao") or "procedural"))
    for arq in resultado.get("arquivos", []):
        caminho = final / arq["caminho"]
        arq["bytes"] = caminho.stat().st_size if caminho.is_file() else 0
        arq["sha256"] = sha256_arquivo(caminho) if caminho.is_file() else "sha256:" + "0" * 64
    resultado["dir_final"] = str(final)
    return resultado


def preparar_item_bruto(
    item: dict,
    tarefa: dict,
    *,
    perfil: dict,
    run_id: str,
    no_cache: bool = False,
    esperar_gpu_lock: bool = False,
) -> dict[str, Any]:
    """Estagio 1 (GPU): cache ou ``provider.gerar`` + checagem de licenca comercial (I7).

    Sem escrita fora do staging bruto; o estagio 2 (Blender/QC/cache) mora em ``finalizar_item_cpu``.
    """
    inicio = time.monotonic()
    entrada_cache = None if no_cache else publish.ler_cache(tarefa["chave"])
    if entrada_cache is not None:
        return {"cache_hit": True, "entrada_cache": entrada_cache}

    provider = providers.obter(item["rota"])
    staging = paths.dir_staging() / run_id / item["id"] / "bruto"
    staging.mkdir(parents=True, exist_ok=True)
    if getattr(provider, "usa_gpu", False):
        # D11/I6: um job de GPU por vez; o segundo falha com exit 6 em vez de CUDA OOM
        gerar_fn: Callable[..., Any] = provider.gerar
        if getattr(provider, "gerencia_lock_gpu", False) and _aceita_kwarg(
            gerar_fn, "gpu_lock_factory"
        ):
            bruto = gerar_fn(
                item,
                perfil,
                staging,
                gpu_lock_factory=lambda: locks.lock_gpu(run_id, esperar=esperar_gpu_lock),
            )
        else:
            with locks.lock_gpu(run_id, esperar=esperar_gpu_lock):
                bruto = provider.gerar(item, perfil, staging)
    else:
        bruto = provider.gerar(item, perfil, staging)

    modelo_meta = str((bruto.meta or {}).get("modelo") or "").strip()
    licenca = providers.licenca_de(modelo_meta) if modelo_meta else dict(provider.licenca)
    if licenca.get("uso_comercial") is not True:
        raise erro_licenca(
            f"provider '{provider.nome}' sem uso comercial permitido (I7)",
            modelo=licenca.get("modelo", modelo_meta or provider.nome),
        )
    return {"cache_hit": False, "tempos_s": {"provider": time.monotonic() - inicio}, "bruto": bruto, "provider": provider, "licenca": licenca}


def _segmentar_motor6d(item: dict, resultado: dict) -> None:
    """F06: segmentacao em partes articuladas executa ANTES do QC para G12/G13 validarem as partes."""
    from . import segmentacao

    arquivo_mesh = next((a for a in resultado.get("arquivos", []) if a.get("papel") == "mesh"), None)
    if arquivo_mesh is None:
        raise ForgeError(
            "FORGE-E-QC",
            "segmentacao: resultado sem papel mesh",
            EXIT_QC,
            {"id": item["id"]},
        )
    info_seg = segmentacao.dividir(
        Path(resultado["dir_final"]) / arquivo_mesh["caminho"],
        item,
        Path(resultado["dir_final"]),
    )
    resultado["partes"] = info_seg["partes"]
    resultado["ancoras"] = info_seg["ancoras"]
    if info_seg.get("partes_combinadas"):
        resultado["partes_combinadas"] = info_seg["partes_combinadas"]
    resultado["arquivos"] = list(resultado.get("arquivos", [])) + info_seg["arquivos"]


def _falha_recuperavel_pos_cpu(relatorio_qc: dict, bruto_dir: Path | None) -> tuple[bool, list[str]]:
    """Verifica se falha de QC vem apenas de pos-processo Blender com bruto solido recuperavel em CPU."""
    if os.environ.get("FORGE3D_CPU_RETRY", "1").strip().lower() in ("0", "false", "off") or bruto_dir is None:
        return False, []
    modelo_glb = Path(bruto_dir) / "modelo.glb"
    if not modelo_glb.is_file():
        return False, []
    falhos = [g for g in (relatorio_qc.get("gates") or []) if g.get("status") == "falhou"]
    if not falhos:
        return False, []
    ids_falhos: list[str] = []
    for gate in falhos:
        gid = str(gate.get("id") or "")
        motivo_gate = str(gate.get("motivo") or (gate.get("medido") or {}).get("motivo") or "")
        if gid in ("G1", "G3", "G9") or (
            gid == "G15" and motivo_gate in ("volumetria_g15b_reprovada", "silhueta_buracos_internos")
        ):
            ids_falhos.append(gid)
        else:
            return False, []
    try:
        gltf, binario = qc_glb.ler_glb_bin(modelo_glb)
        pos, tris = qc_glb.malha(gltf, binario)
        if pos is None or tris is None or len(pos) == 0 or len(tris) == 0:
            return False, []
        topo = qc_geom.topologia(pos, tris)
        if not isinstance(topo, dict) or float(topo.get("aabb_fill", 0.0)) < 0.06:
            return False, []
    except (ForgeError, OSError, ValueError, TypeError, IndexError) as exc:
        print(f"[pipeline_item] aviso leitura bruto para CPU retry ({modelo_glb}): {exc}", file=sys.stderr)
        return False, []
    return True, ids_falhos


def _rodar_pos_e_qc(
    item_exec: dict,
    item_qc: dict,
    perfil: dict,
    prep: dict[str, Any],
    run_id: str,
    pos_fn: Callable[..., dict],
    env_extra_post: dict[str, str] | None,
    qc_mod: Any,
) -> tuple[dict, dict]:
    inicio = time.monotonic()
    bruto, provider, licenca = prep["bruto"], prep["provider"], prep["licenca"]
    if env_extra_post and _aceita_kwarg(pos_fn, "env_extra"):
        resultado = pos_fn(item_exec, perfil, bruto, run_id, env_extra=env_extra_post)
    else:
        resultado = pos_fn(item_exec, perfil, bruto, run_id)
    resultado["determinism"] = provider.determinism
    resultado["licenca"] = licenca
    divergencia = _esqueleto_divergente(resultado.get("medidas") or {})
    if divergencia:
        pedido, real = divergencia
        raise ForgeError(
            "FORGE-E-QC",
            f"esqueleto pedido '{pedido}' difere do real medido '{real}'",
            EXIT_QC,
            {"esqueleto_pedido": pedido, "esqueleto_real": real},
        )
    if (item_qc.get("partes") or []) and str((item_qc.get("rig") or {}).get("modo") or "") == "motor6d":
        _segmentar_motor6d(item_qc, resultado)
    agora = time.monotonic()
    tempos = prep.setdefault("tempos_s", {})
    tempos["pos"] = tempos.get("pos", 0.0) + agora - inicio
    relatorio_qc = qc_mod.verificar(item_qc, perfil, Path(resultado["dir_final"]), resultado)
    tempos["qc"] = tempos.get("qc", 0.0) + time.monotonic() - agora
    return resultado, relatorio_qc


def _processar_bruto(
    item: dict,
    tarefa: dict,
    prep: dict[str, Any],
    *,
    perfil: dict,
    run_id: str,
    pos_fn: Callable[..., dict],
    env_extra_post: dict[str, str] | None,
) -> tuple[dict, dict, dict, dict]:
    from . import qc as qc_mod

    provider, bruto, licenca = prep["provider"], prep["bruto"], prep["licenca"]
    resultado, relatorio_qc = _rodar_pos_e_qc(item, item, perfil, prep, run_id, pos_fn, env_extra_post, qc_mod)
    if not relatorio_qc["aprovado"]:
        bruto_dir_raw = getattr(bruto, "dir", None)
        bruto_dir = Path(str(bruto_dir_raw)) if bruto_dir_raw is not None else None
        recuperavel, ids_falhos = _falha_recuperavel_pos_cpu(relatorio_qc, bruto_dir)
        if recuperavel:
            item_retry = copy.deepcopy(item)
            item_retry["retopologia"] = "padrao"
            if str(item.get("tipo") or "") == "prop_estatico" and any(g in ("G1", "G15") for g in ids_falhos):
                suav = dict(item_retry.get("suavizacao_normais") or {})
                suav["modo"] = "hard_surface"
                item_retry["suavizacao_normais"] = suav
            env_retry = {
                **(env_extra_post or {}),
                "FORGE3D_POST_RETRY": "1",
                "FORGE3D_UV_FALLBACK_STRICT": "1",
                "FORGE3D_SKIP_ESPUMA_INTERNA": "1",
                "FORGE3D_RETRY_VOXEL_SOLIDIFY": "1",
            }
            resultado, relatorio_qc = _rodar_pos_e_qc(item_retry, item, perfil, prep, run_id, pos_fn, env_retry, qc_mod)
            if relatorio_qc["aprovado"]:
                resultado["cpu_retry_recuperado"] = True
    if not relatorio_qc["aprovado"]:
        falhou = [g["id"] for g in relatorio_qc["gates"] if g["status"] == "falhou"]
        raise ForgeError(
            "FORGE-E-QC",
            f"QC reprovou: {', '.join(falhou)}",
            EXIT_QC,
            {"gates": falhou, "relatorio": relatorio_qc},
        )

    provedor = {
        "nome": provider.nome,
        "versao": provider.versao,
        "determinism": provider.determinism,
    }
    publish.salvar_cache(
        tarefa["chave"],
        Path(resultado["dir_final"]),
        {
            "resultado": resultado,
            "qc": relatorio_qc,
            "provider": provedor,
            "licenca": licenca,
            "item": spec.resolver_item(item),
            # material em claro da chave: base do diagnostico de miss (cache_diag)
            "chave_material": cache_diag.material_chave_cache(
                item, __version__, provider, perfil_resolvido(perfil)
            ),
        },
    )
    return resultado, relatorio_qc, provedor, licenca


def finalizar_item_cpu(
    item: dict,
    tarefa: dict,
    prep: dict[str, Any],
    *,
    spec_doc: dict,
    perfil: dict,
    spec_hash: str,
    destino: Path,
    run_id: str,
    publicar_arquivos: bool,
    adiar_publicacao: bool = False,
    pos_processar_fn: Callable | None = None,
    env_extra_post: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Estagio 2 (CPU/Blender): pos-processo -> segmentacao -> QC -> cache -> manifesto."""
    # ``_pos_processar`` resolvido na chamada (nao no import) para monkeypatch no modulo valer.
    pos_fn = pos_processar_fn or _pos_processar
    eh_cache_hit = bool(prep["cache_hit"])
    if eh_cache_hit:
        origem, entrada = prep["entrada_cache"]
        resultado = entrada["resultado"]
        relatorio_qc = entrada["qc"]
        provedor = entrada["provider"]
        licenca = entrada["licenca"]
        estado = "cache_hit" if publicar_arquivos else "aprovado_nao_publicado"
    else:
        resultado, relatorio_qc, provedor, licenca = _processar_bruto(
            item, tarefa, prep, perfil=perfil, run_id=run_id, pos_fn=pos_fn,
            env_extra_post=env_extra_post,
        )
        origem = Path(resultado["dir_final"])
        estado = "publicado" if publicar_arquivos else "aprovado_nao_publicado"

    from .licencas import fontes_ok, marcar
    if not fontes_ok(licenca, resultado) or not fontes_ok(resultado.get("licenca", licenca), resultado):
        raise erro_licenca("licença de fonte ou cache recusada")
    manifesto = publish.montar_manifesto(
        item=item,
        spec_doc=spec_doc,
        spec_hash=spec_hash,
        perfil_nome=spec_doc["perfil"],
        perfil=perfil,
        provider=provedor,
        resultado=resultado,
        relatorio_qc=relatorio_qc,
        licenca=licenca,
        run_id=run_id,
    )

    marcar(manifesto, spec_doc, item)
    publica_agora = publicar_arquivos and not adiar_publicacao
    artefatos: list[dict] = []
    if publica_agora:
        artefatos = publish.publicar(origem, destino, manifesto, run_id)

    saida_item: dict = {
        "id": item["id"],
        "estado": estado,
        "rota": item["rota"],
        "determinism": resultado.get("determinism", "D1"),
        "qc": "aprovado" if relatorio_qc["aprovado"] else "reprovado",
        "cache_hit": eh_cache_hit,
        "tempos_s": prep.get("tempos_s", {}),
        "trabalho_executado": not eh_cache_hit,
        "triangulos": relatorio_qc["medidas"]["triangulos"],
        "artefatos": artefatos,
        "manifesto": f"{item['id']}.manifest.json" if publica_agora else None,
        "manifesto_doc": manifesto if publica_agora else None,
    }
    if adiar_publicacao:
        saida_item["_staging"] = {
            "origem": origem,
            "manifesto": manifesto,
            "resultado": resultado,
            "relatorio_qc": relatorio_qc,
            "eh_cache_hit": eh_cache_hit,
        }
    for chave_meta in ("orientacao_export", "sockets", "sombreamento"):
        valor_meta = resultado.get(chave_meta)
        if valor_meta:
            saida_item[chave_meta] = valor_meta
    return saida_item


def executar_item(
    item: dict,
    tarefa: dict,
    *,
    spec_doc: dict,
    perfil: dict,
    spec_hash: str,
    destino: Path,
    run_id: str,
    publicar_arquivos: bool,
    no_cache: bool = False,
    adiar_publicacao: bool = False,
    pos_processar_fn: Callable | None = None,
) -> dict:
    """Caminho serial: estagio 1 seguido do estagio 2 no mesmo thread (comportamento historico)."""
    prep = preparar_item_bruto(item, tarefa, perfil=perfil, run_id=run_id, no_cache=no_cache)
    return finalizar_item_cpu(
        item,
        tarefa,
        prep,
        spec_doc=spec_doc,
        perfil=perfil,
        spec_hash=spec_hash,
        destino=destino,
        run_id=run_id,
        publicar_arquivos=publicar_arquivos,
        adiar_publicacao=adiar_publicacao,
        pos_processar_fn=pos_processar_fn,
    )
