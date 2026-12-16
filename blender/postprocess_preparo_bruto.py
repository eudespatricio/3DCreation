"""Postprocess preparo bruto."""

from __future__ import annotations

from array import array
import inspect
import os
import sys
import bmesh
import bpy
if __package__:
    from . import bake_pbr, extrude_2d
    from . import postprocess_uv_boost as _uvb
    from .postprocess_normals_uv import aplicar_weighted_normal, suavizar_por_angulo
    from .postprocess_repair import reparar_malha
    from .postprocess_scene import (
        _resolver_opcional_bruto, malha_triangulada,
    )
else:
    _BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
    if _BLENDER_DIR not in sys.path:
        sys.path.insert(0, _BLENDER_DIR)
    import bake_pbr
    import extrude_2d
    import postprocess_uv_boost as _uvb
    from postprocess_normals_uv import aplicar_weighted_normal, suavizar_por_angulo
    from postprocess_repair import reparar_malha
    from postprocess_scene import (
        _resolver_opcional_bruto, malha_triangulada,
    )



def _chamar_compat(fn, *args, **kwargs):
    """Chama ``fn`` repassando apenas kwargs aceitos por sua assinatura (compat mocks 1/2-arg)."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)
    aceitos = {
        k: v
        for k, v in kwargs.items()
        if (p := params.get(k)) is not None
        and p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return fn(*args, **aceitos)


def _uv_densidade_extrema(obj, limiar: float = 950.0) -> bool:
    """Detecta razao extrema de densidade texel (G3) ou UV colapsada antes do export."""
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return False
    me = obj.data
    if not me.uv_layers or not me.loops:
        return False
    uv_act = me.uv_layers.active or me.uv_layers[0]
    buf = array("f", [0.0] * (len(me.loops) * 2))
    uv_act.data.foreach_get("uv", buf)
    r_min, r_max, col = _uvb._metricas_densidade_uv_buf(me, buf, None)
    return bool(col > 0 or (r_max > 0.0 and (r_min <= 0.0 or (r_max / r_min) > limiar)))


def _resolver_marcar_sharp(cfg_suav: dict) -> bool:
    if "marcar_sharp" in cfg_suav and cfg_suav["marcar_sharp"] is not None:
        return bool(cfg_suav["marcar_sharp"])
    return not (bool(cfg_suav.get("eh_organico", False)) and not bool(cfg_suav.get("weighted_normals", False)))


def _sincronizar_flag_sem_sharp(obj, marcar_sharp: bool) -> None:
    """Propaga opt-out de sharp edges no objeto e na malha para reparo/LOD pos-escala."""
    for alvo in (obj, getattr(obj, "data", None)):
        if alvo is None or not hasattr(alvo, "__setitem__"):
            continue
        if marcar_sharp:
            if hasattr(alvo, "__contains__") and "_forge3d_sem_sharp" in alvo:
                del alvo["_forge3d_sem_sharp"]
        else:
            alvo["_forge3d_sem_sharp"] = 1


def _aplicar_corrective_smooth_organico(
    obj, *, iteracoes: int = 2, fator: float = 0.30, proteger_rosto: bool = False
) -> dict:
    """Relaxa facetas pos-decimate via LENGTH_WEIGHTED sem encolher silhueta antes do bake."""
    vg_cs_name: str | None = None
    if obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None or not obj.data.vertices:
        return {"aplicado": False, "iteracoes": 0, "rosto_protegido": False}
    if not hasattr(obj, "modifiers") or not hasattr(bpy, "ops"):
        return {"aplicado": False, "iteracoes": 0, "rosto_protegido": False}
    iters = max(1, min(int(iteracoes), 12))
    fac = max(0.05, min(float(fator), 1.0))
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    if getattr(obj, "mode", "OBJECT") != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    backup = obj.data.copy()
    try:
        if proteger_rosto and hasattr(obj, "vertex_groups"):
            coords = [obj.matrix_world @ v.co for v in obj.data.vertices]
            z_min = min(c.z for c in coords)
            h = max(c.z for c in coords) - z_min
            if h > 1e-6:
                vg_temp = obj.vertex_groups.new(name="forge3d_csmooth_peso")
                vg_cs_name = vg_temp.name
                baixo, alto = [], []
                for v, co in zip(obj.data.vertices, coords):
                    tz = (co.z - z_min) / h
                    if tz <= 0.78:
                        baixo.append(v.index)
                    elif tz >= 0.84:
                        alto.append(v.index)
                    else:
                        vg_temp.add([v.index], 1.0 - 0.75 * ((tz - 0.78) / 0.06), "REPLACE")
                if baixo:
                    vg_temp.add(baixo, 1.0, "REPLACE")
                if alto:
                    vg_temp.add(alto, 0.25, "REPLACE")
        mod = obj.modifiers.new(name="Forge3DCorrectiveSmoothLow", type="CORRECTIVE_SMOOTH")
        if hasattr(mod, "smooth_type"):
            mod.smooth_type = "LENGTH_WEIGHTED"
        mod.factor = fac
        mod.iterations = iters
        if hasattr(mod, "use_only_smooth"):
            mod.use_only_smooth = True
        if hasattr(mod, "use_pin_boundary"):
            mod.use_pin_boundary = True
        if vg_cs_name is not None and hasattr(mod, "vertex_group"):
            mod.vertex_group = vg_cs_name
        bpy.ops.object.modifier_apply(modifier=mod.name)
        if len(obj.data.vertices) < 4 or len(obj.data.polygons) < 4:
            raise RuntimeError("corrective_smooth_low zerou malha")
        obj.data.update()
        bpy.data.meshes.remove(backup)
        return {
            "aplicado": True,
            "modo": "corrective_smooth_length_weighted",
            "iteracoes": iters,
            "fator": fac,
            "rosto_protegido": bool(vg_cs_name is not None),
        }
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        print(f"[postprocess] aviso corrective_smooth low em {obj.name}: {exc}", file=sys.stderr)
        antiga = obj.data
        obj.data = backup
        if antiga is not None and antiga.users == 0:
            bpy.data.meshes.remove(antiga)
        return {
            "aplicado": False,
            "modo": "corrective_smooth_falhou",
            "iteracoes": 0,
            "erro": str(exc),
            "rosto_protegido": bool(vg_cs_name is not None),
        }
    finally:
        if vg_cs_name is not None and hasattr(obj, "vertex_groups"):
            vg_ref = obj.vertex_groups.get(vg_cs_name)
            if vg_ref is not None:
                obj.vertex_groups.remove(vg_ref)


def _inspecionar_ou_podar_ilhas_organicas(obj) -> tuple[bool, int]:
    """Retorna ``(deve_soldar_voxel, faces_ruido_removidas)`` via BFS de faces em bmesh."""
    if obj is None or obj.type != "MESH" or not obj.data or not obj.data.polygons:
        return False, 0
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        total = len(bm.faces)
        if total <= 1:
            return False, 0
        vistos: set[int] = set()
        comps: list[list] = []
        for f0 in bm.faces:
            if f0.index in vistos:
                continue
            comp, pilha = [f0], [f0]
            vistos.add(f0.index)
            while pilha:
                fc = pilha.pop()
                for v in fc.verts:
                    for fn in v.link_faces:
                        if fn.index not in vistos:
                            vistos.add(fn.index)
                            comp.append(fn)
                            pilha.append(fn)
            comps.append(comp)
        if len(comps) <= 1:
            return False, 0
        maior_frac = max(len(c) for c in comps) / float(total)
        substanciais = sum(1 for c in comps if len(c) >= 0.05 * total)
        if substanciais >= 2 and maior_frac < 0.90:
            return True, 0
        ruido = [f for c in comps if len(c) < 0.02 * total for f in c]
        if ruido:
            bmesh.ops.delete(bm, geom=ruido, context="FACES")
            soltos = [v for v in bm.verts if not v.link_faces]
            if soltos:
                bmesh.ops.delete(bm, geom=soltos, context="VERTS")
            bm.normal_update()
            bm.to_mesh(obj.data)
            obj.data.update()
        return False, len(ruido)
    finally:
        bm.free()


def _processar_bruto_extrude(
    bruto: dict, bruto_dir: str, saida_dir: str, nome_base: str, item: dict, perfil: dict,
    cfg_suav: dict, qualidade_item: str, alpha_cards_ativo: bool, textura_max_perfil: int,
    info_gerada: dict, texturas_geradas: list[dict], decimar_fn,
) -> tuple:
    imagem_path = _resolver_opcional_bruto(
        bruto_dir, bruto.get("origem_textura")
    ) or os.path.join(bruto_dir, bruto["imagem"])
    modo = str(bruto.get("modo", "arma"))
    obj = extrude_2d.construir_malha_2d(
        imagem_path, modo=modo, nome=nome_base, saida_dir=saida_dir,
        pivot=str(item.get("pivot") or "empunhadura"),
    )
    base_tex_path = os.path.join(saida_dir, f"{nome_base}_baseColor.png")
    if os.path.isfile(base_tex_path):
        texturas_geradas.append(
            {"caminho": f"{nome_base}_baseColor.png", "papel": "textura", "bytes": os.path.getsize(base_tex_path)}
        )
    info_gerada["extrude_2d"] = {"modo": modo, "triangulos_iniciais": malha_triangulada(obj)}
    info_gerada["reparo_inicial"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    limite_tris = int(item["limite_triangulos"])
    if malha_triangulada(obj) > limite_tris:
        _chamar_compat(
            decimar_fn, obj, limite_tris,
            eh_organico=bool(cfg_suav.get("eh_organico", False)),
            angulo_sharp_graus=float(cfg_suav.get("angulo_graus", 38.0)),
        )
        info_gerada["reparo_pos_decimate"] = reparar_malha(obj, permitir_bordas_abertas=alpha_cards_ativo)
    angulo_smooth = float(cfg_suav["angulo_graus"])
    marcar_sharp = _resolver_marcar_sharp(cfg_suav)
    _sincronizar_flag_sem_sharp(obj, marcar_sharp)
    info_gerada["smooth"] = _chamar_compat(
        suavizar_por_angulo, obj, angulo_graus=angulo_smooth, marcar_sharp=marcar_sharp
    )
    weighted = False
    if cfg_suav["weighted_normals"]:
        info_gerada["weighted_normal"] = aplicar_weighted_normal(obj)
        weighted = True
    met_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("metallic_hint"))
    rough_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("roughness_hint"))
    em_hint = _resolver_opcional_bruto(bruto_dir, bruto.get("emissive_hint"))
    if met_hint or rough_hint or em_hint:
        px_ext, _ = bake_pbr.px_bake_recomendado(
            qualidade_item, bruto.get("textura_px"), teto_perfil=textura_max_perfil or None
        )
        res_hints = bake_pbr.aplicar_hints_orm_em_material(
            obj, saida_dir, nome_base, px_ext,
            metallic_hint_png=met_hint, roughness_hint_png=rough_hint,
            emissive_hint=em_hint,
            perfil_nome=str(perfil.get("perfil") or item.get("perfil") or ""),
        )
        if res_hints:
            texturas_geradas.extend(res_hints["arquivos_textura"])
    return obj, {}, True, angulo_smooth, weighted
