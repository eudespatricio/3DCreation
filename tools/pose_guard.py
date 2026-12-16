"""Pose Guard e decomposicao 2D de silhuetas (Setup Onda 2 / Onda 3).

Roda via CLI (canal JSON em disco, I9) dentro de ``venv-i23d`` ou ``venv-concept``
com ``cv2`` + ``numpy`` + ``PIL``, e tambem funciona com fallback Pillow puro em CPU.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

from PIL import Image

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from cutout_clean import (  # noqa: E402
    avaliar_qualidade_fast_studio as _avaliar_qualidade_fast_studio,
    criar_sessao_rembg_otimizada,
    estimar_cor_fundo_borda,
    limpar_bolsos_fundo_borda,
    limpar_halo_e_sangrar_rgb,
    modelo_rembg_padrao_cpu,
    preencher_micro_buracos_internos as _preencher_micro_buracos_internos,
    recortar_com_margem_segura,
    recorte_rapido_estudio as _recorte_rapido_estudio,
)

try:  # noqa: SIM105 - opcional no nucleo .venv sem numpy/cv2
    import cv2
    import numpy as np

    _TEM_CV2 = True
except ImportError:
    cv2 = None
    np = None
    _TEM_CV2 = False



if __package__:
    from .pose_silhueta import (  # noqa: F401
        _limpar_mascara_cv2,
        _mascara_foreground_cv2,
        _mascara_foreground_pil,
        _manter_maior_componente_pil,
        _percentil,
        _analisar_perfil_silhueta,
        detectar_pose_imagem,
    )
else:
    import sys
    from pathlib import Path as _ModulePath

    _module_dir = str(_ModulePath(__file__).resolve().parent)
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)
    from pose_silhueta import (  # noqa: F401
        _limpar_mascara_cv2,
        _mascara_foreground_cv2,
        _mascara_foreground_pil,
        _manter_maior_componente_pil,
        _percentil,
        _analisar_perfil_silhueta,
        detectar_pose_imagem,
    )

def _salvar(caminho: str | Path, obj: dict[str, Any]) -> None:
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(obj, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _bbox_fg_dim(img: Image.Image, lim_a: int = 160) -> tuple[int, int]:
    """Retorna ``(largura, altura)`` da bbox de pixels foreground (fallback >= 24 se max < lim_a)."""
    rgba = img.convert("RGBA")
    a_ch = rgba.getchannel("A")
    _, a_max = a_ch.getextrema()
    lim = lim_a if a_max >= lim_a else 24
    if a_max < lim:
        return (0, 0)
    bbox = a_ch.point(lambda v: 255 if v >= lim else 0).getbbox()
    if not bbox:
        return (0, 0)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def _retencao_bbox(w_out: int, h_out: int, w_ref: int, h_ref: int) -> tuple[float, float]:
    """Score monotonic de retencao da bbox (area normalizada, menor eixo)."""
    rw = min(1.0, w_out / float(max(w_ref, 1)))
    rh = min(1.0, h_out / float(max(h_ref, 1)))
    return (rw * rh, min(rw, rh))


def _modelo_birefnet_recuperacao(modelo_tentado: str) -> str | None:
    """Retorna modelo BiRefNet em cache local se disponivel e ainda nao tentado."""
    u2net_home = Path(os.environ.get("U2NET_HOME", str(Path.home() / ".u2net"))).expanduser()
    for cand in ("birefnet-general", "birefnet-general-lite"):
        if cand != modelo_tentado and (u2net_home / f"{cand}.onnx").is_file():
            return cand
    return None


def _mesclar_alfa_fast_cut_limpo(
    recorte: Image.Image,
    fast_cut: Image.Image,
    rgba_orig: Image.Image,
    bg_rgb: tuple[float, float, float],
) -> Image.Image:
    """Une pixels de ``recorte`` com pixels nao-fringe de ``fast_cut`` preservando laminas finas."""
    if fast_cut.size != recorte.size or rgba_orig.size != recorte.size:
        return recorte
    rec = recorte.convert("RGBA")
    fc = fast_cut.convert("RGBA")
    orig = rgba_orig.convert("RGBA")
    br, bg_g, bb = float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2])
    bg_is_bright = (0.299 * br + 0.587 * bg_g + 0.114 * bb) >= 180.0
    lim_borda = 35.0 if bg_is_bright else 24.0

    if _TEM_CV2:
        arr_rec = np.array(rec)
        arr_fc = np.array(fc)
        arr_orig = np.array(orig)
        fast_fg = arr_fc[:, :, 3] >= 160
        if not np.any(fast_fg):
            return rec
        dist_bg = np.linalg.norm(
            arr_fc[:, :, :3].astype(np.float32) - np.array([br, bg_g, bb], dtype=np.float32),
            axis=2,
        )
        interior = cv2.erode(fast_fg.astype(np.uint8), np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
        borda_fc = fast_fg & ~interior
        fast_limpo = fast_fg & (dist_bg >= 22.0) & ~(borda_fc & (dist_bg < lim_borda))
        adicionar = (arr_rec[:, :, 3] < 160) & fast_limpo
        if not np.any(adicionar):
            return rec
        arr_rec[adicionar, :3] = arr_orig[adicionar, :3]
        arr_rec[adicionar, 3] = 255
        return Image.fromarray(arr_rec, mode="RGBA")

    w, h = rec.size
    raw_rec = bytearray(rec.tobytes())
    raw_fc = fc.tobytes()
    raw_orig = orig.tobytes()
    fast_fg = [raw_fc[i * 4 + 3] >= 160 for i in range(w * h)]
    alterado = False
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if raw_rec[idx * 4 + 3] >= 160 or not fast_fg[idx]:
                continue
            o = idx * 4
            dist = ((raw_fc[o] - br) ** 2 + (raw_fc[o + 1] - bg_g) ** 2 + (raw_fc[o + 2] - bb) ** 2) ** 0.5
            eh_borda = x == 0 or x == w - 1 or y == 0 or y == h - 1 or not (
                fast_fg[idx - 1] and fast_fg[idx + 1] and fast_fg[idx - w] and fast_fg[idx + w]
            )
            if dist < 22.0 or (eh_borda and dist < lim_borda):
                continue
            raw_rec[o : o + 3] = raw_orig[o : o + 3]
            raw_rec[o + 3] = 255
            alterado = True
    return Image.frombytes("RGBA", (w, h), bytes(raw_rec)) if alterado else rec


def _aplicar_guarda_bbox_rembg(
    recorte: Image.Image,
    metodo: str,
    modelo_usado: str,
    rgba: Image.Image,
    bg_rgb: tuple[float, float, float],
    rembg_mod: Any,
    rembg_avisos: list[str],
    *,
    fast_cut: Image.Image | None,
    fast_studio_fallback_rembg: bool,
    fast_qual: dict[str, Any] | None,
) -> tuple[Image.Image, str, bool]:
    """Garante retencao >=70% da bbox de referencia contra amputacao (ex.: laminas metalicas)."""
    if fast_studio_fallback_rembg and fast_qual is not None and fast_qual.get("bottom_shadow_detected"):
        return recorte, metodo, False
    ref_cut = fast_cut if fast_cut is not None else _recorte_rapido_estudio(rgba, bg_rgb)
    if ref_cut is None:
        return recorte, metodo, False
    ref_qual = fast_qual if (fast_qual is not None and fast_cut is not None) else _avaliar_qualidade_fast_studio(ref_cut, bg_rgb)
    if ref_qual.get("bottom_shadow_detected"):
        return recorte, metodo, False
    w_ref, h_ref = _bbox_fg_dim(ref_cut, 160)
    if w_ref < 16 or h_ref < 16:
        return recorte, metodo, False

    w_out, h_out = _bbox_fg_dim(recorte, 160)
    if h_out >= 0.70 * h_ref and w_out >= 0.70 * w_ref:
        return recorte, metodo, False

    msg_bg = f"bbox_guard ativado ({modelo_usado} {w_out}x{h_out} vs ref {w_ref}x{h_ref})"
    rembg_avisos.append(msg_bg)
    print(f"[pose_guard] aviso {msg_bg}", file=sys.stderr)

    cand_bi = _modelo_birefnet_recuperacao(modelo_usado)
    if cand_bi is not None:
        gc.collect()
        sessao_bi = None
        try:
            sessao_bi = criar_sessao_rembg_otimizada(rembg_mod, cand_bi, cpu_only=True, intra_threads=2)
            rec_bi = rembg_mod.remove(rgba, session=sessao_bi).convert("RGBA")
            w_bi, h_bi = _bbox_fg_dim(rec_bi, 160)
            if w_bi > 0 and h_bi > 0 and _retencao_bbox(w_bi, h_bi, w_ref, h_ref) > _retencao_bbox(w_out, h_out, w_ref, h_ref):
                recorte, metodo = rec_bi, f"rembg:{cand_bi}"
                w_out, h_out = w_bi, h_bi
        except (OSError, RuntimeError, LookupError, ValueError, AttributeError, MemoryError) as exc_bi:
            msg_bi = f"bbox_guard retry '{cand_bi}' falhou ({type(exc_bi).__name__}: {exc_bi})"
            rembg_avisos.append(msg_bi)
            print(f"[pose_guard] aviso {msg_bi}", file=sys.stderr)
        finally:
            del sessao_bi
            gc.collect()

    if h_out < 0.70 * h_ref or w_out < 0.70 * w_ref:
        qual_antes = _avaliar_qualidade_fast_studio(recorte, bg_rgb)
        mesclada = _mesclar_alfa_fast_cut_limpo(recorte, ref_cut, rgba, bg_rgb)
        qual_depois = _avaliar_qualidade_fast_studio(mesclada, bg_rgb)
        if not qual_antes.get("bottom_shadow_detected") and qual_depois.get("bottom_shadow_detected"):
            msg_rej = "bbox_guard rejeitou mescla com sombra de piso"
            rembg_avisos.append(msg_rej)
            print(f"[pose_guard] aviso {msg_rej}", file=sys.stderr)
        else:
            recorte = mesclada
            msg_merge = "bbox_guard mesclou alfa fast_cut limpo"
            rembg_avisos.append(msg_merge)
            print(f"[pose_guard] aviso {msg_merge}", file=sys.stderr)

    return recorte, metodo, True


def _remover_ilhas_ruido(recorte: Image.Image) -> Image.Image:
    if _TEM_CV2:
        arr = np.array(recorte)
        lim_a = 160 if int(np.count_nonzero(arr[:, :, 3] >= 160)) > 0 else 24
        fg_limpo = _limpar_mascara_cv2(np.where(arr[:, :, 3] >= lim_a, np.uint8(255), np.uint8(0)))
        if int(np.count_nonzero(fg_limpo)) > 0:
            arr[fg_limpo == 0] = 0
            return Image.fromarray(arr, mode="RGBA")
        return recorte
    w, h = recorte.size
    raw = bytearray(recorte.tobytes())
    lim_a = 160 if any(a >= 160 for a in raw[3::4]) else 24
    grade = [[1 if raw[(y * w + x) * 4 + 3] >= lim_a else 0 for x in range(w)] for y in range(h)]
    grade = _manter_maior_componente_pil(grade, w, h)
    if any(any(row) for row in grade):
        for y in range(h):
            for x in range(w):
                if not grade[y][x]:
                    idx = (y * w + x) * 4
                    raw[idx : idx + 4] = b"\x00\x00\x00\x00"
        return Image.frombytes("RGBA", (w, h), bytes(raw))
    return recorte


def decompor_silhueta_arma(imagem_path: str | Path, saida_png: str | Path) -> dict[str, Any]:
    """Isola recorte RGBA limpo, sem halo semitransparente e com margem segura."""
    caminho = Path(imagem_path)
    if not caminho.is_file():
        raise FileNotFoundError(f"imagem nao encontrada: {caminho}")
    with Image.open(caminho) as img:
        rgba = img.convert("RGBA")

    bg_rgb = estimar_cor_fundo_borda(rgba)
    era_opaca = rgba.getchannel("A").getextrema()[0] >= 250
    metodo, recorte, usou_rembg = "alpha", rgba, False
    rembg_avisos: list[str] = []
    fast_studio_fallback_rembg, fast_qual, fast_cut = False, None, None
    bbox_guard_ativado = False

    if era_opaca:
        usou_fast = False
        if os.environ.get("FORGE3D_CUTOUT_FAST_STUDIO", "").strip() == "1":
            fast_cut = _recorte_rapido_estudio(rgba, bg_rgb)
            if fast_cut is not None:
                fast_qual = _avaliar_qualidade_fast_studio(fast_cut, bg_rgb)
                if fast_qual["ok"]:
                    recorte, metodo, usou_fast = fast_cut, "fast_studio", True
                else:
                    fast_studio_fallback_rembg = True
                    msg_fs = f"fast_studio reprovado ({fast_qual['motivo']}); fallback rembg:u2net"
                    rembg_avisos.append(msg_fs)
                    print(f"[pose_guard] aviso {msg_fs}", file=sys.stderr)
        if not usou_fast:
            try:
                import rembg

                rembg_modelo = "u2net" if fast_studio_fallback_rembg else modelo_rembg_padrao_cpu()
                sessao = None
                try:
                    sessao = criar_sessao_rembg_otimizada(rembg, rembg_modelo)
                    metodo = f"rembg:{rembg_modelo}"
                except (OSError, RuntimeError, ImportError, LookupError, ValueError) as exc:
                    if rembg_modelo == "u2net" or "No session class found" in str(exc):
                        raise
                    msg_u2 = f"rembg '{rembg_modelo}' falhou ({type(exc).__name__}: {exc}); fallback u2net"
                    rembg_avisos.append(msg_u2)
                    print(f"[pose_guard] aviso {msg_u2}", file=sys.stderr)
                    sessao = criar_sessao_rembg_otimizada(rembg, "u2net")
                    metodo = "rembg:u2net"
                try:
                    recorte = rembg.remove(rgba, session=sessao).convert("RGBA")
                finally:
                    del sessao
                usou_rembg = True
                modelo_usado = metodo.split(":", 1)[1] if ":" in metodo else rembg_modelo
                recorte, metodo, bbox_guard_ativado = _aplicar_guarda_bbox_rembg(
                    recorte,
                    metodo,
                    modelo_usado,
                    rgba,
                    bg_rgb,
                    rembg,
                    rembg_avisos,
                    fast_cut=fast_cut,
                    fast_studio_fallback_rembg=fast_studio_fallback_rembg,
                    fast_qual=fast_qual,
                )
            except (ImportError, OSError, RuntimeError, LookupError, ValueError, AttributeError) as exc:
                usou_rembg = False
                msg_local = f"rembg indisponivel ({type(exc).__name__}: {exc}); fallback recorte local"
                rembg_avisos.append(msg_local)
                print(f"[pose_guard] aviso {msg_local}", file=sys.stderr)

            if not usou_rembg:
                if _TEM_CV2:
                    mask_u8, m_sub = _mascara_foreground_cv2(rgba)
                    arr = np.array(rgba)
                    arr[:, :, 3] = np.where(mask_u8 > 0, np.uint8(255), np.uint8(0))
                    recorte, metodo = Image.fromarray(arr, mode="RGBA"), m_sub
                else:
                    grade, w, h, m_sub = _mascara_foreground_pil(rgba)
                    grade = _manter_maior_componente_pil(grade, w, h)
                    raw = bytearray(rgba.tobytes())
                    for y in range(h):
                        for x in range(w):
                            if not grade[y][x]:
                                raw[(y * w + x) * 4 : (y * w + x) * 4 + 4] = b"\x00\x00\x00\x00"
                    recorte, metodo = Image.frombytes("RGBA", (w, h), bytes(raw)), m_sub

    recorte = _remover_ilhas_ruido(recorte)
    bolsos_removidos = 0
    if era_opaca and usou_rembg:
        recorte, bolsos_removidos = limpar_bolsos_fundo_borda(recorte, rgba, bg_rgb)
    recorte, buracos_1 = _preencher_micro_buracos_internos(recorte, rgba)
    recorte = limpar_halo_e_sangrar_rgb(recorte, bg_rgb, usou_rembg=usou_rembg, alpha_corte=160, bleed_px=6)
    recorte, buracos_2 = _preencher_micro_buracos_internos(recorte, rgba)
    qual_final = _avaliar_qualidade_fast_studio(recorte, bg_rgb)
    recorte = recortar_com_margem_segura(recorte, margem_frac=0.12)

    alfa_bytes = recorte.getchannel("A").tobytes()
    total = max(len(alfa_bytes), 1)
    opacos = sum(1 for a in alfa_bytes if a >= 160)
    halo_semi = sum(1 for a in alfa_bytes if 0 < a < 255) / total

    destino = Path(saida_png)
    destino.parent.mkdir(parents=True, exist_ok=True)
    recorte.save(destino, format="PNG")
    return {
        "ok": True,
        "imagem": str(destino),
        "largura": recorte.width,
        "altura": recorte.height,
        "area_fg": round(opacos / total, 4),
        "halo_semitransparente": round(halo_semi, 6),
        "metodo": metodo,
        "border_bright_frac": float(qual_final["border_bright_frac"]),
        "bottom_shadow_detected": bool(qual_final["bottom_shadow_detected"]),
        "fast_studio_fallback_rembg": fast_studio_fallback_rembg,
        "bbox_guard_ativado": bbox_guard_ativado,
        "bolsos_fundo_removidos": bolsos_removidos,
        "internal_holes_filled": buracos_1 + buracos_2,
        **({"avisos": rembg_avisos} if rembg_avisos else {}),
    }


def _args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pose Guard e decomposicao 2D — canal JSON")
    p.add_argument("--imagem", required=True)
    p.add_argument("--resultado", required=True)
    p.add_argument("--acao", default="detectar", choices=["detectar", "decompor"])
    p.add_argument("--saida-png", default="")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(argv)
    resultado: dict[str, Any] = {
        "ok": False,
        "acao": args.acao,
        "imagem": str(Path(args.imagem).expanduser()),
    }
    try:
        if args.acao == "decompor":
            if not args.saida_png:
                raise ValueError("--saida-png e obrigatorio com --acao decompor")
            info = decompor_silhueta_arma(args.imagem, args.saida_png)
            resultado.update(info)
        else:
            info = detectar_pose_imagem(args.imagem)
            resultado.update(info)
            resultado["ok"] = True
        return 0
    except Exception as exc:  # noqa: BLE001 - erro vira arquivo JSON (I9)
        resultado.update({"ok": False, "erro": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=8)})
        return 1
    finally:
        _salvar(args.resultado, resultado)


if __name__ == "__main__":
    raise SystemExit(main())
