#!/usr/bin/env python3
"""Compositor 3D Kitbash guiado por LLM (Gemini) e Vault CC0 — I7, I9, D18.

Fluxo:
1. Consulta ``VaultCC0.buscar_semantico`` para recuperar pecas CC0 e texturas PBR.
2. Gera plano de montagem via ``cloud_ai.planejar_kitbash_gemini`` (ou ``--plan-json``).
3. Executa o Blender 5.2.x headless via arquivo JSON em disco (I9), aplicando encaixe
   de superficie ``BVHTree`` com folga de ``1.5 mm`` (``0.0015 m``) e calculo de pegada
   cilindrica (``smart_fit`` ou fallback ``BVHTree`` embutido).
4. Exporta ``.glb`` 100% manifold (``nao_manifold == 0``).
5. Opcionalmente (``--render``) gera turntable 2x2 via ``tools/render_preview.py`` e
   valida via ``tools/visual_qa_critic.py``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any



if __package__:
    from .kitbash_worker import (  # noqa: F401
        RAIZ_REPO,
        _executar_worker_blender,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from kitbash_worker import (  # noqa: F401
        RAIZ_REPO,
        _executar_worker_blender,
    )

if str(RAIZ_REPO / "src") not in sys.path:
    sys.path.insert(0, str(RAIZ_REPO / "src"))
if str(RAIZ_REPO / "tools") not in sys.path:
    sys.path.insert(0, str(RAIZ_REPO / "tools"))


def _resolver_plano_explicito_ou_gemini(
    prompt: str,
    pecas_catalogo: list[dict[str, Any]],
    plan_json: str | Path | None = None,
) -> dict[str, Any]:
    from forge3d.providers import cloud_ai

    if plan_json is not None and str(plan_json).strip():
        cand = Path(str(plan_json))
        if cand.is_file():
            texto = cand.read_text(encoding="utf-8")
        else:
            texto = str(plan_json)
        parcial = cloud_ai._parsear_plano_kitbash_json(texto, prompt, pecas_catalogo)
        return {
            "ok": True,
            "modo": "plan_json",
            "modelo": "explicit_plan_json",
            "prompt": prompt,
            "estilo": parcial["estilo"],
            "pecas": parcial["pecas"],
            "pbr_zonas": parcial["pbr_zonas"],
            "licenca": dict(cloud_ai.LICENCAS_CLOUD["gemini_kitbash"]),
        }
    return cloud_ai.planejar_kitbash_gemini(prompt, pecas_catalogo)


def compor_kitbash(
    prompt: str,
    *,
    vault_dir: Path | str | None = None,
    out_glb: Path | str | None = None,
    out_dir: Path | str | None = None,
    plan_json: str | Path | None = None,
    render: bool = False,
    size: int = 320,
    samples: int = 16,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Executa o pipeline completo de composicao Kitbash CC0 + LLM."""
    from forge3d import paths, post
    from forge3d.vault import VaultCC0, sha256_arquivo, validar_licenca_cc0
    from vault_sync_cc0 import seed_local_cc0

    vault = VaultCC0(vault_dir)
    if not vault.listar_ativos():
        seed_local_cc0(vault, gerar_embeddings=True)

    verif = vault.validar_integridade(levantar=True)
    candidatos = vault.buscar_semantico(prompt, top_k=8)
    pecas_malha = [c for c in candidatos if c.get("tipo") in ("kitbash_part", "mesh")]
    if not pecas_malha:
        pecas_malha = vault.listar_ativos(tipo="kitbash_part") or vault.listar_ativos(tipo="mesh")

    plano = _resolver_plano_explicito_ou_gemini(prompt, pecas_malha, plan_json=plan_json)

    pasta_saida = Path(out_dir) if out_dir else (paths.dir_saida() / "kitbash")
    pasta_saida.mkdir(parents=True, exist_ok=True)
    caminho_glb = Path(out_glb) if out_glb else (pasta_saida / "kitbash_assembled.glb")
    if not caminho_glb.is_absolute():
        caminho_glb = (pasta_saida / caminho_glb).resolve()

    mapa_ativos = {a["asset_id"]: a for a in vault.listar_ativos()}
    pecas_job: list[dict[str, Any]] = []
    for idx, p in enumerate(plano["pecas"]):
        pid = str(p.get("id") or "")
        ativo_vault = mapa_ativos.get(pid)
        if ativo_vault is None and pecas_malha:
            ativo_vault = pecas_malha[idx % len(pecas_malha)]
            pid = ativo_vault["asset_id"]
        if ativo_vault is not None:
            validar_licenca_cc0(
                ativo_vault["licenca"],
                origem=ativo_vault["origem"],
                modelo=ativo_vault.get("modelo", ""),
            )
            caminho_peca = ativo_vault["caminho"]
            sha_peca = ativo_vault["sha256"]
        else:
            caminho_peca = ""
            sha_peca = ""

        pecas_job.append(
            {
                "id": pid,
                "papel": p.get("papel", "base" if idx == 0 else "attachment"),
                "snap_para": p.get("snap_para"),
                "escala": p.get("escala", 1.0),
                "pbr_zona": p.get("pbr_zona", "aco_forjado"),
                "direcao_snap": p.get("direcao_snap", [0.0, 0.0, 1.0]),
                "folga_m": float(p.get("folga_m", 0.0015)),
                "caminho": caminho_peca,
                "sha256": sha_peca,
            }
        )

    job_in_path = pasta_saida / "kitbash_job_in.json"
    job_out_path = pasta_saida / "kitbash_job_out.json"
    plan_out_path = pasta_saida / "kitbash_plan.json"

    job_payload = {
        "prompt": prompt,
        "estilo": plano["estilo"],
        "out_glb": str(caminho_glb),
        "snap_folga_m": 0.0015,
        "pecas": pecas_job,
        "pbr_zonas": plano["pbr_zonas"],
    }
    job_in_path.write_text(json.dumps(job_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    plan_out_path.write_text(json.dumps(plano, indent=2, ensure_ascii=False), encoding="utf-8")

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "prompt": prompt,
            "vault_dir": str(vault.vault_dir),
            "integridade_vault": verif,
            "plano": plano,
            "job_in": str(job_in_path),
            "plan_json": str(plan_out_path),
            "out_glb": str(caminho_glb),
        }

    bl_bin = post.binario()
    cmd = [
        bl_bin,
        "--background",
        "--factory-startup",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        "--blender-worker",
        str(job_in_path),
        str(job_out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if proc.returncode != 0 or not job_out_path.is_file():
        raise RuntimeError(
            f"falha na composicao kitbash no Blender (rc={proc.returncode}): "
            f"{(proc.stderr or proc.stdout or '')[-400:]}"
        )

    res_blender = json.loads(job_out_path.read_text(encoding="utf-8"))
    if int(res_blender.get("nao_manifold", 1)) != 0:
        raise RuntimeError(f"malha kitbash exportada nao e manifold: {res_blender}")

    digest_glb = sha256_arquivo(caminho_glb)
    relatorio: dict[str, Any] = {
        "ok": True,
        "dry_run": False,
        "prompt": prompt,
        "vault_dir": str(vault.vault_dir),
        "out_glb": str(caminho_glb),
        "sha256": digest_glb,
        "plano": plano,
        "geometria": {
            "vertices": res_blender["vertices"],
            "triangulos": res_blender["triangulos"],
            "nao_manifold": res_blender["nao_manifold"],
            "snap_folga_m": res_blender["snap_folga_m"],
        },
        "grip_info": res_blender["grip_info"],
        "pecas_montadas": res_blender["pecas_montadas"],
    }

    if render:
        import visual_qa_critic

        turntable_png = pasta_saida / f"{caminho_glb.stem}_turntable.png"
        cmd_render = [
            bl_bin,
            "--background",
            "--factory-startup",
            "--python",
            str(RAIZ_REPO / "tools" / "render_preview.py"),
            "--",
            "--turntable",
            str(caminho_glb),
            str(turntable_png),
            "--size",
            str(int(size)),
            "--samples",
            str(int(samples)),
        ]
        proc_r = subprocess.run(cmd_render, capture_output=True, text=True, timeout=240, check=False)
        if proc_r.returncode != 0 or not turntable_png.is_file():
            raise RuntimeError(
                f"falha ao renderizar turntable do kitbash (rc={proc_r.returncode}): "
                f"{(proc_r.stderr or proc_r.stdout or '')[-400:]}"
            )
        qa_rel = visual_qa_critic.avaliar_turntable_png(turntable_png)
        relatorio["turntable_png"] = str(turntable_png)
        relatorio["qa_visual"] = qa_rel

    return relatorio


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw_argv:
        pos_sep = raw_argv[raw_argv.index("--") + 1 :]
        if pos_sep and pos_sep[0] == "--blender-worker":
            return _executar_worker_blender(Path(pos_sep[1]), Path(pos_sep[2]))
    if raw_argv and raw_argv[0] == "--blender-worker":
        return _executar_worker_blender(Path(raw_argv[1]), Path(raw_argv[2]))

    parser = argparse.ArgumentParser(
        description="Compositor 3D Kitbash guiado por Gemini e Vault CC0"
    )
    parser.add_argument("--prompt", required=True, help="Descricao do ativo a montar via kitbash CC0")
    parser.add_argument("--vault-dir", type=Path, default=None, help="Diretorio do Vault CC0")
    parser.add_argument("--out-glb", type=Path, default=None, help="Caminho do arquivo .glb de saida")
    parser.add_argument("--out-dir", type=Path, default=None, help="Pasta de trabalho e artefatos de saida")
    parser.add_argument("--plan-json", default=None, help="Caminho ou JSON inline de plano de montagem")
    parser.add_argument("--render", action="store_true", help="Renderiza turntable 2x2 e roda visual_qa_critic")
    parser.add_argument("--size", type=int, default=320, help="Resolucao por vista no turntable (padrao: 320)")
    parser.add_argument("--samples", type=int, default=16, help="Samples Cycles no turntable (padrao: 16)")
    parser.add_argument("--dry-run", action="store_true", help="Gera plano e job JSON sem invocar o Blender")
    parser.add_argument("--json", action="store_true", dest="em_json", help="Imprime relatorio em JSON")
    args = parser.parse_args(raw_argv)

    try:
        relatorio = compor_kitbash(
            args.prompt,
            vault_dir=args.vault_dir,
            out_glb=args.out_glb,
            out_dir=args.out_dir,
            plan_json=args.plan_json,
            render=args.render,
            size=args.size,
            samples=args.samples,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        if args.em_json:
            print(json.dumps({"ok": False, "erro": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    if args.em_json:
        print(json.dumps(relatorio, indent=2, ensure_ascii=False))
    else:
        print(f"KITBASH_OK {relatorio['out_glb']} (dry_run={relatorio['dry_run']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
