"""Helper de solda UV-preserving e emissivo opcional de gema para props kitbash/vazados."""

from __future__ import annotations

import importlib
import math
from typing import Any

try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback fora do Blender
    np = None  # type: ignore[assignment]

try:
    import bmesh
except ImportError:  # pragma: no cover - permite import puro numpy fora do Blender
    bmesh = None  # type: ignore[assignment]

def _componentes_faces(bm) -> list[list]:
    bm.faces.ensure_lookup_table()
    vistos: set[int] = set()
    comps: list[list] = []
    for f0 in bm.faces:
        if not f0.is_valid or f0.index in vistos:
            continue
        comp, pilha = [], [f0]
        vistos.add(f0.index)
        while pilha:
            fc = pilha.pop()
            comp.append(fc)
            for e in fc.edges:
                for fn in e.link_faces:
                    if fn.is_valid and fn.index not in vistos:
                        vistos.add(fn.index)
                        pilha.append(fn)
        comps.append(comp)
    return comps

def _garantir_tabelas_bm(bm) -> None:
    for seq in (bm.verts, bm.edges, bm.faces):
        if hasattr(seq, "ensure_lookup_table"):
            seq.ensure_lookup_table()


def _limpar_soltos(bm) -> None:
    if (se := [e for e in bm.edges if e.is_valid and not e.link_faces]):
        bmesh.ops.delete(bm, geom=se, context="EDGES")
    if (sv := [v for v in bm.verts if v.is_valid and not v.link_faces]):
        bmesh.ops.delete(bm, geom=sv, context="VERTS")
    _garantir_tabelas_bm(bm)


def _diagonal_bm(bm) -> float:
    if not bm.verts:
        return 0.0
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    return math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)


def _ciclos_borda_simples(bm) -> list[list[tuple[Any, Any, Any]]]:
    """Decompoe arestas de borda (1 face) em ciclos simples (a, b, edge) independentes de winding."""
    adj: dict[Any, list[tuple[Any, Any]]] = {}
    for e in bm.edges:
        if e.is_valid and len(e.link_faces) == 1:
            u, v = e.verts[0], e.verts[1]
            adj.setdefault(u, []).append((v, e))
            adj.setdefault(v, []).append((u, e))
    usadas: set = set()
    ciclos: list[list[tuple[Any, Any, Any]]] = []
    for a0, lista in adj.items():
        for b0, e0 in lista:
            if e0 in usadas:
                continue
            pilha: list[tuple[Any, Any, Any]] = []
            pos_v: dict[Any, int] = {}
            cur_a, cur_b, cur_e = a0, b0, e0
            while True:
                usadas.add(cur_e)
                pos_v[cur_a] = len(pilha)
                pilha.append((cur_a, cur_b, cur_e))
                if cur_b in pos_v:
                    idx = pos_v[cur_b]
                    ciclos.append(pilha[idx:])
                    pilha = pilha[:idx]
                    pos_v = {x[0]: i for i, x in enumerate(pilha)}
                nxt = next(((nb, ne) for nb, ne in adj.get(cur_b, ()) if ne not in usadas), None)
                if nxt is None:
                    break
                cur_a, (cur_b, cur_e) = cur_b, nxt
    return ciclos


def _fechar_buracos_pequenos(bm, max_lados: int, max_perim: float) -> int:
    """Fecha apenas ciclos de borda pequenos (n_arestas <= max_lados e perimetro <= max_perim)."""
    fechados = 0
    uv_lay = bm.loops.layers.uv.active
    for cyc in _ciclos_borda_simples(bm):
        if len(cyc) < 3 or len(cyc) > int(max_lados):
            continue
        if any(not e.is_valid or len(e.link_faces) != 1 for _, _, e in cyc):
            continue
        if sum(float(e.calc_length()) for _, _, e in cyc) > float(max_perim):
            continue
        vs = [a for a, _, _ in cyc]
        if len(cyc) == 3:
            try:
                bm.faces.new((vs[0], vs[1], vs[2]))
                fechados += 1
                continue
            except ValueError:
                pass
        # Centroid fan fill: nunca colide com cordas internas existentes -> 0 arestas nao-manifold
        co_c = sum((v.co.copy() for v in vs[1:]), vs[0].co.copy()) / float(len(vs))
        vc = bm.verts.new(co_c)
        uv_ref = {
            a: lp[uv_lay].uv.copy()
            for a, _, e in cyc if uv_lay is not None
            for lp in e.link_faces[0].loops if lp.vert is a
        }
        uvals = list(uv_ref.values())
        uv_c = (sum((u.copy() for u in uvals[1:]), uvals[0].copy()) / float(len(uvals))) if uvals else None
        criou_f = 0
        for a, b, _ in cyc:
            try:
                nf = bm.faces.new((a, b, vc))
            except ValueError:
                continue
            criou_f += 1
            if uv_lay is not None:
                for lp in nf.loops:
                    if lp.vert in uv_ref:
                        lp[uv_lay].uv = uv_ref[lp.vert]
                    elif lp.vert is vc and uv_c is not None:
                        lp[uv_lay].uv = uv_c
        if criou_f:
            fechados += 1
        elif vc.is_valid and not vc.link_faces:
            bm.verts.remove(vc)
    return fechados


def sellar_costuras_kitbash(
    obj,
    *,
    dist_solda: float = 1.5e-4,
    min_faces_ilha: int = 12,
    max_lados_buraco: int = 16,
    max_perimetro_frac: float = 0.12,
    max_passes: int = 6,
    permitir_vazado: bool = False,
    commit_se_conflito: bool = False,
) -> dict[str, Any]:
    """Solda costuras UV, remove micro-ilhas de ruido e fecha apenas buracos pequenos preservando arcos."""
    _ = permitir_vazado
    vazio = {
        "aplicado": False, "bnd_antes": 0, "bnd_depois": 0, "nm_antes": 0, "nm_depois": 0,
        "ilhas_removidas": 0, "buracos_fechados": 0, "comps_depois": 0, "genus_est": 0,
        "estanque": False, "conflito_winding": False,
    }
    if bmesh is None or obj is None or getattr(obj, "type", None) != "MESH" or getattr(obj, "data", None) is None:
        return vazio
    if not obj.data.polygons:
        return vazio

    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        _garantir_tabelas_bm(bm)
        if not bm.verts or not bm.faces or not hasattr(bm.verts[0], "co"):
            return vazio
        bnd_antes = sum(1 for e in bm.edges if len(e.link_faces) == 1)
        nm_antes = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        diag = max(_diagonal_bm(bm), 1e-6)
        dist_eff = max(float(dist_solda), diag * 1.5e-4)
        max_perim = float(max_perimetro_frac) * diag
        ilhas_rem = 0
        buracos_fech = 0

        for passo in range(max(1, int(max_passes))):
            if passo == 0 and bm.verts:
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=dist_eff)
                _garantir_tabelas_bm(bm)
            # Remove faces degeneradas duplicadas antes de inspecionar fins nao-manifold
            vistos_f: set[frozenset] = set()
            dups = []
            for f in bm.faces:
                if not f.is_valid:
                    continue
                key = frozenset(f.verts)
                if len(key) < 3 or key in vistos_f:
                    dups.append(f)
                else:
                    vistos_f.add(key)
            if dups:
                bmesh.ops.delete(bm, geom=dups, context="FACES")
                _limpar_soltos(bm)

            # Remove apenas micro-ilhas de ruido (< min_faces_ilha e < 2% do total, nunca o maior componente)
            comps = _componentes_faces(bm)
            total_f = len(bm.faces)
            if len(comps) > 1 and total_f > 0:
                maior_f = max(len(c) for c in comps)
                ruido_comps = [
                    c for c in comps
                    if len(c) < int(min_faces_ilha) and len(c) < maior_f and (len(c) / float(total_f)) < 0.02
                ]
                if ruido_comps and sum(len(c) for c in ruido_comps) < total_f:
                    bmesh.ops.delete(bm, geom=[f for c in ruido_comps for f in c], context="FACES")
                    _limpar_soltos(bm)
                    ilhas_rem += len(ruido_comps)

            # Remove aletas nao-manifold excedentes (mantem as 2 maiores faces por aresta T)
            t_edges = [e for e in bm.edges if e.is_valid and len(e.link_faces) > 2]
            if t_edges:
                excedentes = set()
                for e in t_edges:
                    ord_f = sorted((f for f in e.link_faces if f.is_valid), key=lambda f: f.calc_area())
                    excedentes.update(ord_f[: max(0, len(ord_f) - 2)])
                if excedentes and len(excedentes) < len(bm.faces):
                    bmesh.ops.delete(bm, geom=list(excedentes), context="FACES")
                    _limpar_soltos(bm)

            buracos_fech += _fechar_buracos_pequenos(bm, max_lados=int(max_lados_buraco), max_perim=max_perim)
            if (ngons := [f for f in bm.faces if f.is_valid and len(f.verts) > 3]):
                bmesh.ops.triangulate(bm, faces=ngons)
                _garantir_tabelas_bm(bm)
            bnd_cur = sum(1 for e in bm.edges if e.is_valid and len(e.link_faces) == 1)
            nm_cur = sum(1 for e in bm.edges if e.is_valid and len(e.link_faces) > 2)
            if bnd_cur == 0 and nm_cur == 0:
                break

        _limpar_soltos(bm)
        if bm.faces:
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.verts.index_update()
        dir_edges: set[tuple[int, int]] = set()
        conflito_w = any(
            (k := (lp.vert.index, lp.link_loop_next.vert.index)) in dir_edges or dir_edges.add(k)
            for f in bm.faces if f.is_valid for lp in f.loops
        )
        bnd_depois = sum(1 for e in bm.edges if e.is_valid and len(e.link_faces) == 1)
        nm_depois = sum(1 for e in bm.edges if e.is_valid and len(e.link_faces) > 2)
        comps_depois = len(_componentes_faces(bm))
        nv, ne, nf = len(bm.verts), len(bm.edges), len(bm.faces)
        estanque = bool(bnd_depois == 0 and nm_depois == 0 and not conflito_w and nf >= 4)
        genus_est = max(0, int(round((2 * comps_depois - (nv - ne + nf)) / 2.0))) if estanque else 0
        aplicado = bool(not conflito_w or commit_se_conflito)
        if aplicado:
            bm.to_mesh(obj.data)
            obj.data.update()
        return {
            "aplicado": aplicado, "bnd_antes": int(bnd_antes), "bnd_depois": int(bnd_depois),
            "nm_antes": int(nm_antes), "nm_depois": int(nm_depois),
            "ilhas_removidas": int(ilhas_rem), "buracos_fechados": int(buracos_fech),
            "comps_depois": int(comps_depois), "genus_est": int(genus_est),
            "estanque": estanque, "conflito_winding": bool(conflito_w),
        }
    finally:
        bm.free()


def aplicar_emissivo_gema_opcional(base_color_srgb, *, limiar_sat: float = 0.45, limiar_val: float = 0.25) -> np.ndarray | None:
    """Extrai mapa emissivo RGB (H, W, 3) apenas para regioes saturadas de gema; None se ausentes."""
    if np is None:
        return None
    arr = np.asarray(base_color_srgb, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return None
    rgb = np.clip(arr[:, :, :3], 0.0, 1.0)
    mx = np.maximum(np.maximum(rgb[:, :, 0], rgb[:, :, 1]), rgb[:, :, 2])
    mn = np.minimum(np.minimum(rgb[:, :, 0], rgb[:, :, 1]), rgb[:, :, 2])
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    mask = (sat >= float(limiar_sat)) & (mx >= float(limiar_val))
    if int(np.count_nonzero(mask)) < 8:
        return None
    peso = np.clip((sat - float(limiar_sat)) / max(1.0 - float(limiar_sat), 1e-4), 0.0, 1.0)
    peso = np.where(mask, 0.35 + 0.65 * peso, 0.0).astype(np.float32)
    return np.clip(rgb * peso[:, :, None], 0.0, 1.0).astype(np.float32)
