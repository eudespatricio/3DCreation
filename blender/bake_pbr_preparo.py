"""Bake pbr preparo."""

from __future__ import annotations

import sys
import os
try:
    import bpy
except ImportError:  # pragma: no cover - permite import puro em testes fora do Blender
    bpy = None  # type: ignore[assignment]

if __package__:
    from . import bake_pbr_config as _cfg
    from . import bake_pbr_proj as _proj
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr_config as _cfg
    import bake_pbr_proj as _proj



def _resolver_dimensoes_bake(px: int, px_sub: int | None, qualidade: str | None) -> tuple[int, int]:
    px_c = max(64, min(int(px), 4096))
    if px_sub is not None and int(px_sub) > 0:
        sub = max(64, min(int(px_sub), px_c))
        return px_c, (1024 if px_c >= 1024 and sub < 1024 else sub)
    q_low = str(qualidade or "").strip().lower()
    if px_c >= 4096:
        return px_c, (4096 if q_low == "ultra" else 2048)
    if px_c >= 2048:
        return px_c, (2048 if q_low == "ultra" else 1024)
    return px_c, (1024 if px_c >= 1024 else px_c)


def _descobrir_caminhos_hints_vistas(
    vistas_norm: dict[str, str],
    vistas_ortograficas: dict[str, str] | None,
    vistas_pbr_hints: dict | None,
    metallic_hint_png: str | None,
    roughness_hint_png: str | None,
) -> dict[str, tuple[str | None, str | None]]:
    """Resolve ``vista -> (metallic_png, roughness_png)`` por kwarg ou auto-descoberta em disco."""
    explicitos: dict[str, tuple[str | None, str | None]] = {}
    if isinstance(vistas_pbr_hints, dict):
        for k_raw, info_h in vistas_pbr_hints.items():
            k_low = str(k_raw or "").strip().lower()
            v_canon = next((vc for vc, meta in _proj._VISTAS_ORTO_DEF.items() if k_low in meta["aliases"]), None)
            if v_canon is None:
                continue
            if isinstance(info_h, dict):
                cm, cr = info_h.get("metallic") or info_h.get("metallic_hint"), info_h.get("roughness") or info_h.get("roughness_hint")
            elif isinstance(info_h, (tuple, list)) and len(info_h) >= 2:
                cm, cr = info_h[0], info_h[1]
            else:
                cm = cr = None
            m_ex = str(cm) if cm and os.path.isfile(str(cm)) else None
            r_ex = str(cr) if cr and os.path.isfile(str(cr)) else None
            if m_ex or r_ex:
                explicitos[v_canon] = (m_ex, r_ex)

    if not vistas_norm and not explicitos and not vistas_ortograficas:
        return {}

    dirs_por_vista: dict[str, list[str]] = {vk: [] for vk in _proj._VISTAS_ORTO_DEF}
    for vk, cam_n in vistas_norm.items():
        d_n = os.path.dirname(os.path.abspath(cam_n))
        if d_n not in dirs_por_vista[vk]:
            dirs_por_vista[vk].append(d_n)
    if isinstance(vistas_ortograficas, dict):
        for k_raw, cam_raw in vistas_ortograficas.items():
            if not cam_raw:
                continue
            k_low = str(k_raw or "").strip().lower()
            for vc, meta in _proj._VISTAS_ORTO_DEF.items():
                if k_low in meta["aliases"]:
                    d_r = os.path.dirname(os.path.abspath(str(cam_raw)))
                    if os.path.isdir(d_r) and d_r not in dirs_por_vista[vc]:
                        dirs_por_vista[vc].append(d_r)

    saida: dict[str, tuple[str | None, str | None]] = {}
    for vk in ("front", "back", "right", "left"):
        m_c, r_c = explicitos.get(vk, (None, None))
        for pasta in dirs_por_vista[vk]:
            p_m, p_r = os.path.join(pasta, f"vista_{vk}_metallic_hint.png"), os.path.join(pasta, f"vista_{vk}_roughness_hint.png")
            if m_c is None and os.path.isfile(p_m):
                m_c = p_m
            if r_c is None and os.path.isfile(p_r):
                r_c = p_r
        if vk == "front" and (vk in vistas_norm or vk in explicitos or dirs_por_vista["front"]):
            m_c = m_c or (metallic_hint_png if metallic_hint_png and os.path.isfile(metallic_hint_png) else None)
            r_c = r_c or (roughness_hint_png if roughness_hint_png and os.path.isfile(roughness_hint_png) else None)
            for pasta in dirs_por_vista["front"]:
                p_m, p_r = os.path.join(pasta, "metallic_hint.png"), os.path.join(pasta, "roughness_hint.png")
                m_c = m_c or (p_m if os.path.isfile(p_m) else None)
                r_c = r_c or (p_r if os.path.isfile(p_r) else None)
        if m_c is not None or r_c is not None:
            saida[vk] = (m_c, r_c)
    return saida


def _preparar_malha_low(obj, limite_triangulos: int, reparo_fn, decimar_fn, suavizar_fn, uv_fn) -> tuple[dict, dict, str, int]:
    decimar_fn(obj, int(limite_triangulos))
    info_reparo = reparo_fn(obj)
    if _cfg._contar_triangulos(obj) > int(limite_triangulos):
        decimar_fn(obj, max(50, int(int(limite_triangulos) * 0.97)))
        info_reparo = reparo_fn(obj)
    info_smooth = suavizar_fn(obj)
    info_uv = uv_fn(obj)
    if not obj.data.uv_layers:
        raise RuntimeError("malha low-poly sem camada UV apos uv_fn")
    return info_reparo, info_smooth, info_uv, _cfg._contar_triangulos(obj)


def _executar_retorno_multimaterial(
    obj, px: int, px_sub: int, limite_triangulos: int,
    reparo_fn, decimar_fn, suavizar_fn, uv_fn, preset_proc: str,
    alinh_tex: str = "auto",
) -> dict:
    tris_high = _cfg._contar_triangulos(obj)
    info_reparo, info_smooth, info_uv, tris_low = _preparar_malha_low(
        obj, limite_triangulos, reparo_fn, decimar_fn, suavizar_fn, uv_fn
    )
    bpy.context.view_layer.update()
    diag = _cfg._bbox_diag(obj)
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return {
        "textura_px": px, "normal_px": px_sub, "orm_px": px_sub,
        "alinhamento_textura": alinh_tex,
        "bake": {
            "textura_px": px, "normal_px": px_sub, "orm_px": px_sub,
            "cor_atributo": "multimaterial", "material_procedural": preset_proc or None,
            "alinhamento_textura": alinh_tex,
            "dispositivo_cycles": "PRESERVADO_MULTIMATERIAL", "samples": 0,
            "bbox_diag": round(diag, 6), "cage_extrusion": 0.0,
            "triangulos_high": tris_high, "triangulos_low": tris_low,
            "reparo": info_reparo, "smooth": info_smooth, "uv": info_uv,
            "origem_textura_aplicada": False, "vistas_ortograficas_aplicadas": [],
            "metallic_hint_aplicado": False, "roughness_hint_aplicado": False,
            "delight_hints_aplicados": False, "emissive_aplicado": False,
            "multimaterial_preservado": True, "materiais": len(obj.data.materials),
            "png_bytes": 0, "baseColor_bytes": 0, "normal_bytes": 0, "orm_bytes": 0,
        },
        "arquivos_textura": [],
    }


def _calcular_parametros_cage(
    diag: float, proteger_superficie: bool, tem_detalhe_alto: bool, tem_zonas: bool, tem_cor_vertice: bool,
    usar_pbr_nativo: bool = False,
) -> tuple[float, float]:
    if usar_pbr_nativo:
        return max(0.002, 0.004 * diag), max(0.008, 0.014 * diag)
    if proteger_superficie:
        return max(0.010, 0.014 * diag), max(0.025, 0.036 * diag)
    if (tem_detalhe_alto or tem_zonas) and not tem_cor_vertice:
        return max(0.004, min(0.012, 0.008 * diag)), max(0.012, min(0.030, 0.020 * diag))
    return max(0.02, 0.03 * diag), max(0.025, 0.06 * diag)
