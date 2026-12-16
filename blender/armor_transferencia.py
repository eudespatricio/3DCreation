"""Armor transferencia."""

from __future__ import annotations

import os
import sys
import bpy
from mathutils import Vector
try:
    import autorig
except ImportError:
    from blender import autorig



_OSSOS_SOCKET_PADRAO: dict[str, str] = {
    "elmo": "Head",
    "ombreiras": "Shoulder.L",
    "peitoral": "Chest",
    "luvas": "Hand.R",
    "calcas": "Hips",
    "botas": "Foot.R",
    "escudo": "LowerArm.L",
    "capa": "Chest",
    "mochila": "Chest",
    "asas": "Chest",
    "orbe": "Hand.L",
    "sela": "MountSeat",
    "cabelo": "Head",
    "arma": "Hand.R",
    "corpo": "Root",
}

_OSSOS_R15_PADRAO: dict[str, str] = {
    "elmo": "Head",
    "ombreiras": "LeftUpperArm",
    "peitoral": "UpperTorso",
    "luvas": "RightHand",
    "calcas": "LowerTorso",
    "botas": "RightFoot",
    "escudo": "LeftHand",
    "capa": "UpperTorso",
    "mochila": "UpperTorso",
    "asas": "UpperTorso",
    "orbe": "LeftHand",
    "sela": "UpperTorso",
    "cabelo": "Head",
    "arma": "RightHand",
    "corpo": "HumanoidRootPart",
}

_OSSOS_AA_PADRAO: dict[str, str] = dict(_OSSOS_SOCKET_PADRAO, capa="Cape")

_OSSOS_POR_ESQUELETO: dict[str, dict[str, str]] = {
    "godot-humanoid@1": _OSSOS_SOCKET_PADRAO,
    "godot-humanoid-aa@1": _OSSOS_AA_PADRAO,
    "r15@1": _OSSOS_R15_PADRAO,
}


def _osso_socket(parte: str, esqueleto: str = "godot-humanoid@1") -> str:
    """Retorna o nome do osso alvo para a parte e esqueleto especificados."""
    tabela = _OSSOS_POR_ESQUELETO.get(esqueleto, _OSSOS_SOCKET_PADRAO)
    return tabela.get(parte) or _OSSOS_SOCKET_PADRAO.get(parte, "Chest")


_SKINNED_PADRAO: dict[str, bool] = {
    "peitoral": True,
    "luvas": True,
    "calcas": True,
    "botas": True,
    "corpo": True,
    "elmo": False,
    "ombreiras": True,
    "escudo": False,
    "capa": False,
    "mochila": False,
    "asas": False,
    "orbe": False,
    "sela": False,
    "cabelo": False,
    "arma": False,
}


def _encontrar_mhclo(item_ou_caminho: str, subpasta: str = "clothes") -> str:
    """Localiza asset .mhclo nos pacotes MPFB2 e diretorios locais sem caminhos fixos (I15)."""
    bruto = (item_ou_caminho or "").strip()
    if not bruto:
        raise SystemExit(f"caminho MakeHuman vazio para {subpasta}")
    if os.path.isfile(bruto):
        return bruto

    estilo = bruto
    if estilo.startswith("makehuman://"):
        estilo = estilo[len("makehuman://"):]
    estilo = estilo.strip("/")
    if estilo.startswith(f"{subpasta}/"):
        estilo = estilo[len(f"{subpasta}/"):]
    elif estilo.startswith("clothes/"):
        estilo = estilo[len("clothes/"):]
    elif estilo.startswith("hair/"):
        estilo = estilo[len("hair/"):]
    estilo = estilo.strip("/")
    if estilo.endswith(".mhclo"):
        estilo = estilo[:-6]
    rel = estilo.replace("\\", "/").strip("/")
    if not rel:
        raise SystemExit(f"caminho MakeHuman vazio para {subpasta}")
    base = os.path.basename(rel)

    raizes: list[str] = []
    for env_var in ("FORGE3D_MPFB_ASSETS", "FORGE3D_MAKEHUMAN_DIR"):
        env_dir = os.environ.get(env_var, "").strip()
        if env_dir:
            raizes.extend([
                os.path.join(env_dir, subpasta),
                os.path.join(env_dir, "clothes"),
                os.path.join(env_dir, "hair"),
                env_dir,
            ])

    try:
        from bl_ext.user_default.mpfb.services.locationservice import LocationService

        user_data = LocationService.get_user_data(subpasta)
        if user_data:
            raizes.append(user_data)
        user_clothes = LocationService.get_user_data("clothes")
        if user_clothes:
            raizes.append(user_clothes)
    except (ImportError, AttributeError, KeyError, RuntimeError, OSError, TypeError) as exc:
        print(f"[modular_armor] LocationService indisponivel ({subpasta}): {exc}", file=sys.stderr)

    try:
        from bl_ext.user_default.mpfb.services.assetservice import AssetService

        raizes.extend(AssetService.get_asset_roots(subpasta))
        raizes.extend(AssetService.get_asset_roots("clothes"))
    except (ImportError, AttributeError, KeyError, RuntimeError, OSError, TypeError) as exc:
        print(f"[modular_armor] AssetService indisponivel ({subpasta}): {exc}", file=sys.stderr)

    cfg_dir = ""
    try:
        cfg_dir = bpy.utils.user_resource("CONFIG") or ""
    except (AttributeError, RuntimeError, OSError, ValueError) as exc:
        print(f"[modular_armor] bpy.utils.user_resource('CONFIG') indisponivel: {exc}", file=sys.stderr)
        cfg_dir = ""
    if cfg_dir:
        for p in (subpasta, "clothes", "hair"):
            raizes.extend([
                os.path.join(cfg_dir, "extensions", ".user", "user_default", "mpfb", "data", p),
                os.path.join(cfg_dir, "extensions", "user_default", "mpfb", "data", p),
            ])

    ver_bl = (
        f"{bpy.app.version[0]}.{bpy.app.version[1]}"
        if hasattr(bpy, "app") and hasattr(bpy.app, "version")
        else "5.2"
    )
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        for p in (subpasta, "clothes", "hair"):
            raizes.append(
                os.path.join(xdg, "blender", ver_bl, "extensions", ".user", "user_default", "mpfb", "data", p)
            )

    home = os.path.expanduser("~")
    for p in (subpasta, "clothes", "hair"):
        raizes.extend([
            os.path.join(home, ".config", "blender", ver_bl, "extensions", ".user", "user_default", "mpfb", "data", p),
            os.path.join(home, ".config", "blender", ver_bl, "extensions", "user_default", "mpfb", "data", p),
        ])

    vistos: set[str] = set()
    rel_os = os.path.join(*rel.split("/")) if "/" in rel else rel
    for raiz in raizes:
        if not raiz or raiz in vistos or not os.path.isdir(raiz):
            continue
        vistos.add(raiz)
        for candidato in (
            os.path.join(raiz, f"{rel_os}.mhclo"),
            os.path.join(raiz, rel_os, f"{base}.mhclo"),
        ):
            if os.path.isfile(candidato):
                return candidato

    # Busca recursiva priorizando subcaminho completo antes do nome base
    rel_suffix_a = os.path.normpath(f"{rel_os}.mhclo")
    rel_suffix_b = os.path.normpath(os.path.join(rel_os, f"{base}.mhclo"))
    for raiz in vistos:
        for root, _, files in os.walk(raiz):
            if f"{base}.mhclo" in files:
                full = os.path.normpath(os.path.join(root, f"{base}.mhclo"))
                if "/" in rel and not (full.endswith(rel_suffix_a) or full.endswith(rel_suffix_b)):
                    continue
                return full

    for raiz in vistos:
        for root, _, files in os.walk(raiz):
            if f"{base}.mhclo" in files:
                return os.path.join(root, f"{base}.mhclo")

    raise SystemExit(f"peca MakeHuman '{rel}' nao encontrada nos pacotes MPFB2 locais")


def _criar_armadura(ossos: list[dict], nome: str = "Armature") -> "bpy.types.Object":
    """Cria objeto Armature com hierarquia de ossos para rigging e export glTF."""
    arm = bpy.data.armatures.new("forge3d_rig")
    obj = bpy.data.objects.new(nome, arm)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    criados = {}
    for osso in ossos:
        eb = arm.edit_bones.new(osso["nome"])
        eb.head = Vector(osso["cabeca"])
        eb.tail = Vector(osso["cauda"])
        criados[osso["nome"]] = eb
    for osso in ossos:
        pai = osso.get("pai")
        if pai and pai in criados and pai != osso["nome"]:
            criados[osso["nome"]].parent = criados[pai]
            criados[osso["nome"]].use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.select_set(False)
    return obj


def _transferir_pesos_esqueleto(
    body_obj,
    cloth_obj,
    rig_obj,
    parte: str = "",
) -> None:
    """Aplica DATA_TRANSFER do corpo base (23 ou 56 ossos) para a peca e garante pesos limpos."""
    mod = cloth_obj.modifiers.new(name="DATA_TRANSFER", type="DATA_TRANSFER")
    mod.object = body_obj
    mod.use_vert_data = True
    mod.data_types_verts = {"VGROUP_WEIGHTS"}
    mod.vert_mapping = "POLYINTERP_NEAREST"
    mod.layers_vgroup_select_src = "ALL"
    mod.layers_vgroup_select_dst = "NAME"

    bpy.context.view_layer.objects.active = cloth_obj
    bpy.ops.object.datalayout_transfer(modifier="DATA_TRANSFER")
    bpy.ops.object.modifier_apply(modifier="DATA_TRANSFER")

    # Filtra grupos: mantem apenas os ossos validos do esqueleto de referencia
    ossos_validos = {b.name for b in rig_obj.data.bones}
    for vg in list(cloth_obj.vertex_groups):
        if vg.name not in ossos_validos:
            cloth_obj.vertex_groups.remove(vg)

    # Garante todos os grupos nao-raiz e refina luvas/manoplas nas falanges (56 ossos)
    raizes = getattr(autorig, "_RAIZES", {"Root", "HumanoidRootPart"})
    ossos_dedos = getattr(autorig, "_OSSOS_DEDOS", set())
    tem_dedos = any(b.name in ossos_dedos for b in rig_obj.data.bones)
    vgs_por_nome = {vg.name: vg for vg in cloth_obj.vertex_groups}
    for b in rig_obj.data.bones:
        if b.name not in raizes and b.name not in vgs_por_nome:
            vgs_por_nome[b.name] = cloth_obj.vertex_groups.new(name=b.name)

    segmentos_ossos = [
        (b.name, b.head_local.copy(), b.tail_local.copy())
        for b in rig_obj.data.bones
        if b.name not in raizes
    ]
    segmentos_mao_dedos: dict[str, list[tuple[str, Vector, Vector]]] = {}
    if tem_dedos:
        for lado in ("L", "R"):
            alvos_l = [
                (b.name, b.head_local.copy(), b.tail_local.copy())
                for b in rig_obj.data.bones
                if b.name == f"Hand.{lado}" or (b.name in ossos_dedos and b.name.endswith(f".{lado}"))
            ]
            if alvos_l:
                segmentos_mao_dedos[f"Hand.{lado}"] = alvos_l

    idx_para_nome = {vg.index: vg.name for vg in cloth_obj.vertex_groups}
    for v in cloth_obj.data.vertices:
        pesos_v = [(idx_para_nome[g.group], float(g.weight)) for g in v.groups if g.group in idx_para_nome and g.weight > 1e-6]
        if not pesos_v and segmentos_ossos:
            cands = sorted(
                ((autorig._dist_ponto_segmento(v.co, h_b, t_b), n_b) for n_b, h_b, t_b in segmentos_ossos),
                key=lambda item: item[0],
            )[:4]
            inv_w = [(1.0 / ((d + 0.005) ** 4), n_b) for d, n_b in cands]
            for n_b, w_b in autorig._normalizar_top4(inv_w):
                vgs_por_nome[n_b].add([v.index], w_b, "REPLACE")
        elif parte in ("luvas", "manoplas") and tem_dedos:
            for hand_n, segs_mao in segmentos_mao_dedos.items():
                w_h = sum(w for n, w in pesos_v if n == hand_n)
                if w_h < 0.05:
                    continue
                hand_bone = rig_obj.data.bones.get(hand_n)
                if hand_bone is None:
                    continue
                hand_dir = (hand_bone.tail_local - hand_bone.head_local)
                if hand_dir.length > 1e-4 and (v.co - hand_bone.head_local).dot(hand_dir.normalized()) < 0.35 * hand_dir.length:
                    continue
                inv_f = [
                    (1.0 / ((autorig._dist_ponto_segmento(v.co, hb, tb) + (0.012 if nb == hand_n else 0.0025)) ** 5), nb)
                    for nb, hb, tb in segs_mao
                ]
                dist_f = autorig._normalizar_top4(inv_f)
                mistura = [(w, n) for n, w in pesos_v if n != hand_n]
                for nb, wb in dist_f:
                    mistura.append((w_h * wb, nb))
                for vg in list(cloth_obj.vertex_groups):
                    if any(g.group == vg.index for g in v.groups):
                        vg.remove([v.index])
                for nb, wb in autorig._normalizar_top4(mistura):
                    vgs_por_nome[nb].add([v.index], wb, "REPLACE")

    autorig._normalizar_grupos_e_mapear(cloth_obj)

    # Vincula Armature modifier com preservacao de volume (Dual Quaternion)
    cloth_obj.parent = rig_obj
    arm_mod = cloth_obj.modifiers.new(name="Armature", type="ARMATURE")
    arm_mod.object = rig_obj
    arm_mod.use_deform_preserve_volume = True
