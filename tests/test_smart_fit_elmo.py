"""Independent behavioral contract tests for cranial headgear Smart-Fit (Layer 1A/1B), QC G2, and Godot runtime fit."""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from forge3d import post, profiles
from forge3d.qc_gates import _avaliar_g2

RAIZ = Path(__file__).resolve().parents[1]
BLENDER_DIR = RAIZ / "blender"
POST_IMPORT_RIG_GD = RAIZ / "addons" / "forge3d" / "post_import_rig.gd"

if str(BLENDER_DIR) not in sys.path:
    sys.path.insert(0, str(BLENDER_DIR))

import smart_fit  # noqa: E402
import smart_fit_elmo  # noqa: E402


def _blender_bin() -> str:
    try:
        ok, _ = post.preflight()
        bin_path = post.binario() if ok else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        bin_path = None
    if not bin_path:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return bin_path


def _rodar_blender_script(tmp_path: Path, codigo: str, tag: str = "elmo") -> dict[str, Any]:
    blender = _blender_bin()
    out_json = tmp_path / f"out_{tag}.json"
    script = tmp_path / f"run_{tag}.py"
    script.write_text(codigo, encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(out_json)],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, f"Blender falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert out_json.is_file(), f"JSON nao gerado: {out_json}"
    return json.loads(out_json.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. Pure-Python unit contract tests


def test_normalizar_subtipo() -> None:
    assert smart_fit_elmo.HAS_BPY is False
    assert callable(smart_fit.posicionar_e_moldar_elmo)

    for alias in ("diadema", "circlet", "anel", "tiara", " Tiara ", "CIRCLET"):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "tiara"
    for alias in ("crown", "coroa", "Crown", " COROA "):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "coroa"
    for alias in ("helmet", "helm", "elmo", "capacete", "HELMET", " Helm "):
        assert smart_fit_elmo._normalizar_subtipo(alias) == "capacete"
    for unknown in ("", "auto", "capuz", "hat", "desconhecido"):
        assert smart_fit_elmo._normalizar_subtipo(unknown) == "auto"


def test_detectar_subtipo_e_medir_cavidade_elmo() -> None:
    pts_tiara: list[tuple[float, float, float]] = []
    pts_coroa: list[tuple[float, float, float]] = []
    pts_helm: list[tuple[float, float, float]] = []
    for i in range(24):
        ang = 2.0 * math.pi * (i / 24.0)
        ca, sa = math.cos(ang), math.sin(ang)
        for z in (0.0, 0.036):
            pts_tiara.extend([(0.1275 * ca, 0.1275 * sa, z), (0.1425 * ca, 0.1425 * sa, z)])
        for z in (0.0, 0.09, 0.18):
            pts_coroa.extend([(0.125 * ca, 0.125 * sa, z), (0.145 * ca, 0.145 * sa, z)])
        for k in range(6):
            alpha = 0.5 * math.pi * (k / 5.0)
            ri, ro = 0.125 * math.cos(alpha), 0.145 * math.cos(alpha)
            zi, zo = 0.10 + 0.12 * math.sin(alpha), 0.10 + 0.14 * math.sin(alpha)
            pts_helm.extend([(ri * ca, ri * sa, zi), (ro * ca, ro * sa, zo)])

    assert smart_fit_elmo._detectar_subtipo_elmo(pts_tiara) == "tiara"
    assert smart_fit_elmo._detectar_subtipo_elmo(pts_coroa) == "coroa"
    assert smart_fit_elmo._detectar_subtipo_elmo(pts_helm) == "capacete"

    cav = smart_fit_elmo._medir_cavidade_elmo(pts_tiara, "tiara", n_sectors=24)
    assert math.isclose(2.0 * cav["piece_rx_in"], 0.255, abs_tol=0.01)
    assert math.isclose(2.0 * cav["piece_ry_in"], 0.255, abs_tol=0.01)


def test_suavizar_perfil_polar_preserva_elipse_e_amortece_pico() -> None:
    n = 24
    const_out = smart_fit_elmo._suavizar_perfil_polar([0.105] * n, harmonicos=3)
    assert len(const_out) == n
    assert all(math.isfinite(v) and abs(v - 0.105) <= 1e-6 for v in const_out)

    a, b = 0.098, 0.118
    ellipse = [
        1.0 / math.hypot(math.cos(2.0 * math.pi * i / n) / a, math.sin(2.0 * math.pi * i / n) / b)
        for i in range(n)
    ]
    smoothed = smart_fit_elmo._suavizar_perfil_polar(ellipse, harmonicos=3)
    assert len(smoothed) == n
    assert all(math.isfinite(v) and v > 0.0 for v in smoothed)
    assert max(abs(s - e) for s, e in zip(smoothed, ellipse)) <= 0.0015

    spike_idx, spike_amp = 5, 0.080
    spiked = list(ellipse)
    spiked[spike_idx] += spike_amp
    smoothed_spiked = smart_fit_elmo._suavizar_perfil_polar(spiked, harmonicos=3)
    assert len(smoothed_spiked) == n
    assert all(math.isfinite(v) and v > 0.0 for v in smoothed_spiked)
    assert abs(smoothed_spiked[spike_idx] - ellipse[spike_idx]) <= 0.50 * spike_amp


def test_interpolar_setores_vazios_c_arch() -> None:
    n = 24
    gap_indices = {15, 16, 17, 18, 19, 20}
    vals: list[float | None] = [
        None if i in gap_indices else (0.102 + 0.010 * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    ]
    filled = smart_fit_elmo._interpolar_setores_vazios(vals)
    assert len(filled) == n
    assert all(math.isfinite(v) and v > 0.0 for v in filled)
    for i, orig in enumerate(vals):
        if orig is not None:
            assert abs(filled[i] - orig) <= 1e-9

    left_edge, right_edge = vals[14], vals[21]
    assert left_edge is not None and right_edge is not None
    lo, hi = min(left_edge, right_edge), max(left_edge, right_edge)
    for i in sorted(gap_indices):
        assert lo - 1e-6 <= filled[i] <= hi + 1e-6

    seq = [filled[14], *(filled[i] for i in range(15, 21)), filled[21]]
    assert max(abs(b - a) for a, b in zip(seq, seq[1:])) <= abs(right_edge - left_edge) + 1e-6

    wrap_gap = {22, 23, 0, 1, 2, 3}
    vals_wrap: list[float | None] = [
        None if i in wrap_gap else (0.105 + 0.008 * math.cos(2.0 * math.pi * i / n))
        for i in range(n)
    ]
    filled_wrap = smart_fit_elmo._interpolar_setores_vazios(vals_wrap)
    assert len(filled_wrap) == n and all(math.isfinite(v) and v > 0.0 for v in filled_wrap)


def test_sincronizar_pos_smart_fit_elmo_rig_none(monkeypatch: pytest.MonkeyPatch) -> None:
    mod_mu = types.ModuleType("mathutils")
    mod_mu.Vector, mod_mu.Matrix, mod_mu.Quaternion = object, object, object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "bpy", types.ModuleType("bpy"))
    monkeypatch.setitem(sys.modules, "bmesh", types.ModuleType("bmesh"))
    monkeypatch.setitem(sys.modules, "mathutils", mod_mu)
    pre_mods = set(sys.modules)
    bl_pkg = sys.modules.get("blender")
    pre_bl_attrs = set(vars(bl_pkg)) if bl_pkg is not None else set()
    try:
        from blender import postprocess_export_pipe as pep

        obj = SimpleNamespace(vertex_groups=[])
        _, _, esc_on = pep._sincronizar_pos_smart_fit(
            obj, rig_obj=None, grupos={}, info_gerada={"smart_fit": {"posicionar_elmo": {"aplicado": True}}},
            esqueleto_efetivo=None, escala_preservada=False,
        )
        assert esc_on is True
        _, _, esc_off = pep._sincronizar_pos_smart_fit(
            obj, rig_obj=None, grupos={}, info_gerada={"smart_fit": {"posicionar_elmo": {"aplicado": False}}},
            esqueleto_efetivo=None, escala_preservada=False,
        )
        assert esc_off is False
    finally:
        for name in list(sys.modules):
            if name not in pre_mods:
                sys.modules.pop(name, None)
        if bl_pkg is not None:
            for attr in list(vars(bl_pkg)):
                if attr not in pre_bl_attrs:
                    delattr(bl_pkg, attr)


@pytest.mark.parametrize(("altura_real", "altura_esperada"), [(0.085, 0.10), (0.31, 0.22)])
def test_g2_escala_preservada_elmo_rigido_encolhido_e_ampliado(altura_real: float, altura_esperada: float) -> None:
    perfil = profiles.carregar("godot4")
    item = {
        "id": "equip.elmo.teste", "tipo": "prop_estatico", "parte": "elmo",
        "altura_metros": altura_esperada, "pivot": "base", "anexo": {"parte": "elmo", "skinned": False},
    }
    info = {"bbox_m": [0.21, altura_real, 0.25], "min": [-0.105, 0.0, -0.125], "max": [0.105, altura_real, 0.125]}
    gate, _ = _avaliar_g2({}, b"", item, perfil, info, {"escala_preservada": True, "bbox_m": info["bbox_m"]}, 1.0, True)
    assert gate["status"] == "ok" and gate["medido"].get("escala_preservada") is True, gate
    gate_sem, _ = _avaliar_g2({}, b"", item, perfil, info, {"bbox_m": info["bbox_m"]}, 1.0, True)
    assert gate_sem["status"] == "falhou"


def test_post_import_rig_gd_contrato_elmo_adaptativo() -> None:
    src = POST_IMPORT_RIG_GD.read_text(encoding="utf-8")
    assert re.search(r"static\s+func\s+_medir_envelope_cabeca_skel\s*\(", src)

    m_aj = re.search(r"static\s+func\s+ajustar_elmo_a_cabeca\s*\((?s:.*?)(?=\nstatic\s+func\s+|\Z)", src)
    assert m_aj is not None, "ajustar_elmo_a_cabeca nao definida em post_import_rig.gd"
    aj_body = m_aj.group(0)
    assert re.search(r"_basis_orthonormal_positiva\([^)]*\)\s*\.\s*scaled(?:_local)?\s*\(", aj_body)
    assert not re.search(r"\.\s*scaled(?:_local)?\s*\(\s*Vector3\s*\([^)]*-", aj_body)
    assert not re.search(r"\bscale\s*=\s*Vector3\s*\([^)]*-", aj_body)
    assert "smart_fit" in aj_body and "corpo_glb" in aj_body and "0.12" in aj_body

    m_mc = re.search(r"static\s+func\s+montar_character_body\s*\((?s:.*?)(?=\nstatic\s+func\s+)", src)
    assert m_mc is not None, "montar_character_body nao definida em post_import_rig.gd"
    mc_body = m_mc.group(0)
    assert re.search(r"""["']elmo["']""", mc_body) and "ajustar_elmo_a_cabeca(" in mc_body


# ------------------------------------------------------------------ 2. Headless Blender physical & geometric contract tests


_BLENDER_BUNDLE_SCRIPT = r'''
import bmesh, bpy, json, math, statistics, sys
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, __BLENDER_DIR__)
import smart_fit, smart_fit_elmo


def _criar_corpo_e_rig(head_tail_z=1.74, flare_lower=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm = bmesh.new()
    def _add(sub, xform):
        for v in sub.verts:
            v.co = xform(v.co)
        tmp = bpy.data.meshes.new("_tmp_p")
        sub.to_mesh(tmp); sub.free(); bm.from_mesh(tmp); bpy.data.meshes.remove(tmp)
    for z0, z1, rx, ry in ((0.0, 1.40, 0.16, 0.10), (1.39, 1.56, 0.052, 0.052)):
        sub = bmesh.new()
        bmesh.ops.create_cone(sub, cap_ends=True, cap_tris=False, segments=24, radius1=1.0, radius2=1.0, depth=(z1 - z0))
        zc = 0.5 * (z0 + z1)
        _add(sub, lambda c, rx=rx, ry=ry, zc=zc: Vector((c.x * rx, c.y * ry, zc + c.z)))
    if flare_lower:
        sub_fl = bmesh.new()
        bmesh.ops.create_uvsphere(sub_fl, u_segments=40, v_segments=24, radius=1.0)
        _add(sub_fl, lambda c: Vector((c.x * 0.125, c.y * 0.140, 1.54 + c.z * 0.042)))
    sub = bmesh.new()
    bmesh.ops.create_uvsphere(sub, u_segments=48, v_segments=32, radius=1.0)
    _add(sub, lambda c: Vector((c.x * 0.095, c.y * 0.115, 1.65 + c.z * 0.090)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new("CorpoMesh"); bm.to_mesh(me); bm.free()
    corpo = bpy.data.objects.new("Corpo", me); bpy.context.collection.objects.link(corpo)
    arm = bpy.data.armatures.new("RigArm")
    rig = bpy.data.objects.new("Rig", arm); bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb, created = arm.edit_bones, {}
    for nome, pai, head, tail in (
        ("Root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.10)), ("Hips", "Root", (0.0, 0.0, 0.85), (0.0, 0.0, 0.95)),
        ("Spine", "Hips", (0.0, 0.0, 0.95), (0.0, 0.0, 1.15)), ("Chest", "Spine", (0.0, 0.0, 1.15), (0.0, 0.0, 1.38)),
        ("Neck", "Chest", (0.0, 0.0, 1.38), (0.0, 0.0, 1.49)), ("Head", "Neck", (0.0, 0.0, 1.49), (0.0, 0.0, head_tail_z)),
    ):
        b = eb.new(nome); b.head, b.tail = Vector(head), Vector(tail)
        if pai: b.parent = created[pai]
        created[nome] = b
    bpy.ops.object.mode_set(mode="OBJECT")
    corpo.parent = rig; bpy.context.view_layer.update()
    return corpo, rig


def _criar_anel_banda(nome, r_in_x, r_in_y, thick, altura_z, n_seg=48, arc_start=0.0, arc_span=2.0 * math.pi):
    bm, closed = bmesh.new(), abs(arc_span - 2.0 * math.pi) < 1e-6
    n_pts = n_seg if closed else (n_seg + 1)
    in_bot, out_bot, out_top, in_top = [], [], [], []
    for i in range(n_pts):
        ang = arc_start + arc_span * (i / n_seg)
        ca, sa = math.cos(ang), math.sin(ang)
        r_in_i = 1.0 / math.hypot(ca / r_in_x, sa / r_in_y)
        r_out_i = r_in_i + thick
        for lst, r, z in ((in_bot, r_in_i, 0.0), (out_bot, r_out_i, 0.0), (out_top, r_out_i, altura_z), (in_top, r_in_i, altura_z)):
            lst.append(bm.verts.new((r * ca, r * sa, z)))
    for i in range(n_seg):
        j = (i + 1) % n_pts
        for q in ((out_bot[i], out_bot[j], out_top[j], out_top[i]), (in_bot[j], in_bot[i], in_top[i], in_top[j]),
                  (in_top[i], out_top[i], out_top[j], in_top[j]), (out_bot[i], in_bot[i], in_bot[j], out_bot[j])):
            bm.faces.new(q)
    if not closed:
        bm.faces.new((in_bot[0], out_bot[0], out_top[0], in_top[0]))
        bm.faces.new((out_bot[-1], in_bot[-1], in_top[-1], out_top[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj)
    return obj


def _criar_capacete_fechado(nome, r_in=0.125, r_out=0.145, h_skirt=0.12, h_dome_in=0.115, h_dome_out=0.135, n_seg=48):
    bm, n_skirt, n_dome = bmesh.new(), 4, 10
    def _z_rim(theta):
        diff = abs(math.atan2(math.sin(theta - 0.5 * math.pi), math.cos(theta - 0.5 * math.pi)))
        return 0.105 if diff <= 0.45 else (0.105 * (1.0 - (diff - 0.45) / 0.20) if diff < 0.65 else 0.0)
    rings_in, rings_out = [], []
    for j in range(n_skirt + n_dome):
        ring_in, ring_out = [], []
        for i in range(n_seg):
            ang = 2.0 * math.pi * (i / n_seg)
            ca, sa, zr = math.cos(ang), math.sin(ang), _z_rim(ang)
            if j <= n_skirt:
                t = j / n_skirt
                ri, ro, zi, zo = r_in, r_out, zr + (h_skirt - zr) * t, zr + (h_skirt - zr) * t
            else:
                alpha = (0.5 * math.pi) * ((j - n_skirt) / n_dome)
                ri, ro = r_in * math.cos(alpha), r_out * math.cos(alpha)
                zi, zo = h_skirt + h_dome_in * math.sin(alpha), h_skirt + h_dome_out * math.sin(alpha)
            ring_in.append(bm.verts.new((ri * ca, ri * sa, zi)))
            ring_out.append(bm.verts.new((ro * ca, ro * sa, zo)))
        rings_in.append(ring_in); rings_out.append(ring_out)
    apex_in, apex_out = bm.verts.new((0.0, 0.0, h_skirt + h_dome_in)), bm.verts.new((0.0, 0.0, h_skirt + h_dome_out))
    for i in range(n_seg):
        ni = (i + 1) % n_seg
        bm.faces.new((rings_out[0][i], rings_in[0][i], rings_in[0][ni], rings_out[0][ni]))
        for j in range(len(rings_out) - 1):
            bm.faces.new((rings_out[j][i], rings_out[j][ni], rings_out[j + 1][ni], rings_out[j + 1][i]))
            bm.faces.new((rings_in[j][ni], rings_in[j][i], rings_in[j + 1][i], rings_in[j + 1][ni]))
        bm.faces.new((rings_out[-1][i], rings_out[-1][ni], apex_out))
        bm.faces.new((rings_in[-1][ni], rings_in[-1][i], apex_in))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(nome); bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new(nome, me); bpy.context.collection.objects.link(obj)
    return obj


def _contar_nao_manifold(obj):
    bm = bmesh.new(); bm.from_mesh(obj.data)
    nm = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    return nm


def _signed_dists_bvh(peca_obj, corpo_obj, offset_vec):
    bvh = BVHTree.FromObject(corpo_obj, bpy.context.evaluated_depsgraph_get())
    sds = []
    for v in peca_obj.data.vertices:
        p = peca_obj.matrix_world @ v.co + offset_vec
        loc, norm, _idx, dist = bvh.find_nearest(p)
        if loc is not None:
            sds.append((dist if (p - loc).dot(norm) >= 0.0 else -dist, p))
    return sds


def _medir_anel_geometrico(obj, offset_vec=Vector((0.0, 0.0, 0.0)), n_bins=24):
    pts = [obj.matrix_world @ v.co + offset_vec for v in obj.data.vertices]
    bins = [[] for _ in range(n_bins)]
    for p in pts:
        if math.hypot(p.x, p.y) >= 1e-6:
            bins[int((math.atan2(p.y, p.x) % (2.0 * math.pi)) / (2.0 * math.pi) * n_bins) % n_bins].append(math.hypot(p.x, p.y))
    r_in_r, r_in_l, r_in_f, r_in_b, thicks = [], [], [], [], []
    for idx, rs in enumerate(bins):
        if len(rs) < 2:
            continue
        r_in, r_out = min(rs), max(rs)
        thicks.append(r_out - r_in)
        ang = 2.0 * math.pi * ((idx + 0.5) / n_bins)
        ca, sa = math.cos(ang), math.sin(ang)
        if ca >= 0.80: r_in_r.append(r_in)
        elif ca <= -0.80: r_in_l.append(r_in)
        if sa >= 0.80: r_in_f.append(r_in)
        elif sa <= -0.80: r_in_b.append(r_in)
    return {
        "inner_w": (statistics.median(r_in_r) + statistics.median(r_in_l)) if (r_in_r and r_in_l) else None,
        "inner_d": (statistics.median(r_in_f) + statistics.median(r_in_b)) if (r_in_f and r_in_b) else None,
        "median_thick": statistics.median(thicks) if thicks else 0.0,
        "min_sector_r_in": min((min(b) for b in bins if b), default=0.0),
        "nan_count": sum(1 for p in pts if not (math.isfinite(p.x) and math.isfinite(p.y) and math.isfinite(p.z))),
    }


def _run_tiara_circ():
    corpo, rig = _criar_corpo_e_rig()
    tiara = _criar_anel_banda("TiaraCirc", 0.1275, 0.1275, 0.015, 0.036)
    res = smart_fit_elmo.posicionar_e_moldar_elmo(tiara, corpo_obj=corpo, rig_obj=rig, folga_m=0.004)
    bpy.context.view_layer.update()
    sock = Vector(res.get("socket_head_m", [0.0, 0.0, 1.6525]))
    sds = _signed_dists_bvh(tiara, corpo, offset_vec=sock)
    return {
        "has_bpy": bool(smart_fit_elmo.HAS_BPY), "res": res, "nm_mesh": _contar_nao_manifold(tiara),
        "local_min_z": min((tiara.matrix_world @ v.co).z for v in tiara.data.vertices),
        **_medir_anel_geometrico(tiara, offset_vec=sock), "min_sd": min(sd for sd, _ in sds),
    }


def _run_c_arch():
    corpo, rig = _criar_corpo_e_rig()
    c_arch = _criar_anel_banda("TiaraCArch", 0.125, 0.125, 0.015, 0.034, 48, -0.25 * math.pi, 1.5 * math.pi)
    res = smart_fit_elmo.posicionar_e_moldar_elmo(c_arch, corpo_obj=corpo, rig_obj=rig, folga_m=0.004)
    bpy.context.view_layer.update()
    sock = Vector(res.get("socket_head_m", [0.0, 0.0, 1.6525]))
    sds = _signed_dists_bvh(c_arch, corpo, offset_vec=sock)
    return {"res": res, "nm_mesh": _contar_nao_manifold(c_arch), **_medir_anel_geometrico(c_arch, offset_vec=sock), "min_sd": min(sd for sd, _ in sds)}


def _run_capacete():
    corpo, rig = _criar_corpo_e_rig()
    helm = _criar_capacete_fechado("CapaceteFechado")
    nm_before = _contar_nao_manifold(helm)
    res = smart_fit_elmo.posicionar_e_moldar_elmo(helm, corpo_obj=corpo, rig_obj=rig, folga_m=0.004)
    bpy.context.view_layer.update()
    sock = Vector(res.get("socket_head_m", [0.0, 0.0, 1.6525]))
    sds = _signed_dists_bvh(helm, corpo, offset_vec=sock)
    pts_world = [helm.matrix_world @ v.co + sock for v in helm.data.vertices]
    mw3 = helm.matrix_world.to_3x3()
    ceiling_zs = [
        pw.z for poly in helm.data.polygons if (mw3 @ poly.normal).normalized().z < -0.5
        for vi in poly.vertices for pw in [helm.matrix_world @ helm.data.vertices[vi].co + sock]
        if math.hypot(pw.x, pw.y) <= 0.020 and pw.z >= 1.66
    ]
    return {
        "nm_before": nm_before, "res": res, "nm_mesh": _contar_nao_manifold(helm),
        "nan_count": sum(1 for p in pts_world if not (math.isfinite(p.x) and math.isfinite(p.y) and math.isfinite(p.z))),
        "ceiling_count": len(ceiling_zs), "min_ceiling_z": min(ceiling_zs) if ceiling_zs else None,
        "min_sd": min(sd for sd, _ in sds), "min_sd_head": min(sd for sd, p in sds if p.z >= 1.56),
    }


def _run_camada_1b():
    corpo, rig = _criar_corpo_e_rig()
    ring_big = _criar_anel_banda("RingBig1B", 0.1275, 0.1275, 0.015, 0.036)
    res_big = smart_fit_elmo.posicionar_e_moldar_elmo(ring_big, corpo_obj=None, somente_se_fora_faixa=True)
    bpy.context.view_layer.update()
    geom_big = _medir_anel_geometrico(ring_big)

    ring_ok = _criar_anel_banda("RingOk1B", 0.100, 0.115, 0.015, 0.036)
    ok_before = [(v.co.x, v.co.y, v.co.z) for v in ring_ok.data.vertices]
    res_ok = smart_fit_elmo.posicionar_e_moldar_elmo(ring_ok, corpo_obj=None, somente_se_fora_faixa=True)
    max_diff_ok = max(max(abs(a - b) for a, b in zip(p0, (v.co.x, v.co.y, v.co.z))) for p0, v in zip(ok_before, ring_ok.data.vertices))

    ring_off = _criar_anel_banda("RingOff", 0.1275, 0.1275, 0.015, 0.036)
    off_before = [(v.co.x, v.co.y, v.co.z) for v in ring_off.data.vertices]
    res_off = smart_fit.aplicar_smart_fit_job(ring_off, {"parte": "elmo", "smart_fit": {"ativo": False}}, corpo_obj=corpo, rig_obj=rig)
    max_diff_off = max(max(abs(a - b) for a, b in zip(p0, (v.co.x, v.co.y, v.co.z))) for p0, v in zip(off_before, ring_off.data.vertices))

    ring_job = _criar_anel_banda("RingDispatch", 0.1275, 0.1275, 0.015, 0.036)
    res_job = smart_fit.aplicar_smart_fit_job(ring_job, {"parte": "elmo", "smart_fit": {"ativo": True, "folga_m": 0.004}}, corpo_obj=corpo, rig_obj=rig)
    return {
        "res_big": res_big, "big_inner_w": geom_big["inner_w"], "big_nm": _contar_nao_manifold(ring_big),
        "res_ok": res_ok, "max_diff_ok": max_diff_ok, "res_off": res_off, "max_diff_off": max_diff_off, "res_job": res_job,
    }


def _run_gltf_stub_head_tiara():
    corpo, rig = _criar_corpo_e_rig(head_tail_z=1.55, flare_lower=True)
    tiara = _criar_anel_banda("TiaraStubHead", 0.1275, 0.1275, 0.015, 0.036)
    res = smart_fit_elmo.posicionar_e_moldar_elmo(tiara, corpo_obj=corpo, rig_obj=rig, subtipo_elmo="tiara", folga_m=0.004)
    bpy.context.view_layer.update()
    sock = Vector(res.get("socket_head_m", [0.0, 0.0, 0.0]))
    sds = _signed_dists_bvh(tiara, corpo, offset_vec=sock)
    return {
        "res": res, "nm_mesh": _contar_nao_manifold(tiara),
        **_medir_anel_geometrico(tiara, offset_vec=sock), "min_sd": min(sd for sd, _ in sds),
    }


open(sys.argv[-1], "w", encoding="utf-8").write(json.dumps({
    "tiara_circ": _run_tiara_circ(), "c_arch": _run_c_arch(), "capacete": _run_capacete(),
    "camada_1b": _run_camada_1b(), "gltf_stub_head": _run_gltf_stub_head_tiara(),
}))
'''


@pytest.fixture(scope="module")
def _elmo_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp_dir = tmp_path_factory.mktemp("elmo_blender")
    script = _BLENDER_BUNDLE_SCRIPT.replace("__BLENDER_DIR__", repr(str(BLENDER_DIR)))
    return _rodar_blender_script(tmp_dir, script, tag="elmo_bundle")


@pytest.mark.blender
def test_blender_tiara_circular_sobredimensionada_em_cabeca_oval(_elmo_bundle: dict[str, Any]) -> None:
    data = _elmo_bundle["tiara_circ"]
    res = data["res"]
    assert data["has_bpy"] is True and res["aplicado"] is True and res["subtipo"] == "tiara"
    assert res["nao_manifold"] == 0 and data["nm_mesh"] == 0 and data["nan_count"] == 0
    assert 0.194 <= data["inner_w"] <= 0.214 and 0.234 <= data["inner_d"] <= 0.256, data
    assert data["min_sd"] >= 0.004 - 0.0015, data
    sx, sy, _ = res["escala_aplicada"]
    assert data["median_thick"] >= max(0.008, 0.65 * 0.015 * math.sqrt(sx * sy)), data
    assert -0.015 <= data["local_min_z"] <= 0.015, data


@pytest.mark.blender
def test_blender_tiara_c_arch_aberta_atras_em_cabeca_oval(_elmo_bundle: dict[str, Any]) -> None:
    data = _elmo_bundle["c_arch"]
    res = data["res"]
    assert res["aplicado"] is True and res["nao_manifold"] == 0 and data["nm_mesh"] == 0 and data["nan_count"] == 0
    assert 0.194 <= data["inner_w"] <= 0.214 and data["min_sector_r_in"] >= 0.085, data
    assert data["min_sd"] >= 0.004 - 0.0015, data


@pytest.mark.blender
def test_blender_capacete_fechado_em_cabeca_oval(_elmo_bundle: dict[str, Any]) -> None:
    data = _elmo_bundle["capacete"]
    res = data["res"]
    assert data["nm_before"] == 0 and res["aplicado"] is True and res["subtipo"] == "capacete"
    assert res["nao_manifold"] == 0 and data["nm_mesh"] == 0 and data["nan_count"] == 0
    assert data["ceiling_count"] >= 4 and data["min_ceiling_z"] >= 1.74 + 0.004 - 0.0015, data
    assert data["min_sd_head"] >= 0.004 - 0.002 and data["min_sd"] >= 0.004 - 0.002, data


@pytest.mark.blender
def test_blender_elmo_camada_1b_generico_e_opt_out(_elmo_bundle: dict[str, Any]) -> None:
    data = _elmo_bundle["camada_1b"]
    assert data["res_big"]["aplicado"] is True and data["big_nm"] == 0
    assert 0.188 <= data["big_inner_w"] <= 0.215, data
    assert data["res_ok"]["aplicado"] is False and data["max_diff_ok"] <= 1e-7
    assert data["res_off"]["aplicado"] is False and data["max_diff_off"] <= 1e-7
    assert data["res_job"]["aplicado"] is True and "posicionar_elmo" in data["res_job"]["operacoes"]


@pytest.mark.blender
def test_blender_gltf_stub_head_bone_reconstroi_altura_testa(_elmo_bundle: dict[str, Any]) -> None:
    data = _elmo_bundle["gltf_stub_head"]
    res = data["res"]
    assert res["aplicado"] is True and res["subtipo"] == "tiara"
    assert res["nao_manifold"] == 0 and data["nm_mesh"] == 0 and data["nan_count"] == 0
    assert 1.63 <= res["socket_head_m"][2] <= 1.68, res
    assert 0.194 <= data["inner_w"] <= 0.214 and 0.234 <= data["inner_d"] <= 0.256, data
    assert data["min_sd"] >= 0.004 - 0.0015, data
