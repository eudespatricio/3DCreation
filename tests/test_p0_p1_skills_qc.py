"""Testes independentes P0/P1 (RED phase — Pure Python, sem GPU e sem Blender)."""

from __future__ import annotations

import http.server
import io
import json
import math
import re
import struct
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from forge3d import doctor, profiles, qc_gates, qc_gates_ext, qc_glb, qc_midia

RAIZ = Path(__file__).resolve().parents[1]
_ADDONS_GD = (
    "plugin.gd",
    "post_import.gd",
    "post_import_lod_col.gd",
    "post_import_materials.gd",
    "post_import_rig.gd",
    "scene_post_import_plugin.gd",
)


def _png_solido(cor: tuple[int, ...], w: int = 32, h: int = 32, mode: str = "RGBA") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (w, h), cor).save(buf, format="PNG")
    return buf.getvalue()


def _png_grad_x(fn_px: Any, w: int = 32, h: int = 32, mode: str = "RGBA") -> bytes:
    im = Image.new(mode, (w, h))
    im.putdata([fn_px(x, y) for y in range(h) for x in range(w)])
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _pack_glb(gltf: dict[str, Any], bin_data: bytes) -> bytes:
    bin_chunk = bin_data + b"\x00" * ((-len(bin_data)) % 4)
    doc = {**gltf, "asset": gltf.get("asset", {"version": "2.0"})}
    if bin_chunk:
        doc["buffers"] = [{"byteLength": len(bin_chunk)}]
    json_raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    json_chunk = json_raw + b" " * ((-len(json_raw)) % 4)
    total = 12 + 8 + len(json_chunk) + (8 + len(bin_chunk) if bin_chunk else 0)
    out = bytearray(struct.pack("<IIIII", 0x46546C67, 2, total, len(json_chunk), 0x4E4F534A))
    out.extend(json_chunk)
    if bin_chunk:
        out.extend(struct.pack("<II", len(bin_chunk), 0x004E4942))
        out.extend(bin_chunk)
    return bytes(out)


def _caixa_mesh(cx: float, cy: float, cz: float, sx: float, sy: float, sz: float) -> tuple[list, list]:
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    verts = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7),
    ]
    return verts, tris


def _glb_simples(
    posicoes: list[tuple[float, float, float]],
    triangulos: list[tuple[int, int, int]],
    *,
    basecolor_png: bytes | None = None,
    mr_png: bytes | None = None,
    joints: list[tuple[str, tuple[float, float, float], list[int]]] | None = None,
    skin_juntas: list[tuple[int, int, int, int]] | None = None,
    skin_pesos: list[tuple[float, float, float, float]] | None = None,
    anims: list[tuple[str, list[float], dict[int, list[tuple[float, float, float, float]]]]] | None = None,
) -> tuple[dict[str, Any], bytes]:
    buf, bvs, accs = bytearray(), [], []

    def _add_bv(payload: bytes) -> int:
        buf.extend(b"\x00" * ((-len(buf)) % 4))
        off = len(buf)
        buf.extend(payload)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(payload)})
        return len(bvs) - 1

    def _add_acc(payload: bytes, comp: int, typ: str, count: int, mn=None, mx=None) -> int:
        acc: dict[str, Any] = {"bufferView": _add_bv(payload), "componentType": comp, "count": count, "type": typ}
        if mn is not None and mx is not None:
            acc["min"], acc["max"] = mn, mx
        accs.append(acc)
        return len(accs) - 1

    mn = [min(p[d] for p in posicoes) for d in range(3)]
    mx = [max(p[d] for p in posicoes) for d in range(3)]
    pos_acc = _add_acc(b"".join(struct.pack("<fff", *p) for p in posicoes), 5126, "VEC3", len(posicoes), mn, mx)
    uv_acc = _add_acc(b"".join(struct.pack("<ff", (i % 2) * 1.0, (i // 2 % 2) * 1.0) for i in range(len(posicoes))), 5126, "VEC2", len(posicoes))
    idx_flat = [i for tri in triangulos for i in tri]
    idx_acc = _add_acc(b"".join(struct.pack("<I", i) for i in idx_flat), 5125, "SCALAR", len(idx_flat))
    attrs: dict[str, int] = {"POSITION": pos_acc, "TEXCOORD_0": uv_acc}
    if skin_juntas is not None and skin_pesos is not None:
        attrs["JOINTS_0"] = _add_acc(b"".join(struct.pack("<HHHH", *j) for j in skin_juntas), 5123, "VEC4", len(skin_juntas))
        attrs["WEIGHTS_0"] = _add_acc(b"".join(struct.pack("<ffff", *w) for w in skin_pesos), 5126, "VEC4", len(skin_pesos))

    images, textures, pbr = [], [], {"metallicFactor": 1.0, "roughnessFactor": 1.0}
    for key, png in (("baseColorTexture", basecolor_png), ("metallicRoughnessTexture", mr_png)):
        if png is not None:
            images.append({"bufferView": _add_bv(png), "mimeType": "image/png"})
            textures.append({"source": len(images) - 1})
            pbr[key] = {"index": len(textures) - 1}

    nodes: list[dict[str, Any]] = [{"name": "MeshNode", "mesh": 0}]
    gltf: dict[str, Any] = {
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes,
        "meshes": [{"primitives": [{"attributes": attrs, "indices": idx_acc, "material": 0}]}],
        "materials": [{"name": "Mat0", "pbrMetallicRoughness": pbr}],
        "textures": textures, "images": images, "accessors": accs, "bufferViews": bvs,
    }
    if joints is not None:
        nodes[0]["skin"] = 0
        base_j = len(nodes)
        for name, trans, children in joints:
            no: dict[str, Any] = {"name": name, "translation": list(trans)}
            if children:
                no["children"] = [base_j + c for c in children]
            nodes.append(no)
        gltf["scenes"][0]["nodes"].append(base_j)
        ident = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        ibm_acc = _add_acc(b"".join(struct.pack("<16f", *ident) for _ in joints), 5126, "MAT4", len(joints))
        gltf["skins"] = [{"joints": [base_j + i for i in range(len(joints))], "inverseBindMatrices": ibm_acc}]
        if anims:
            gltf["animations"] = []
            for nome_anim, tempos, canais_rot in anims:
                t_acc = _add_acc(b"".join(struct.pack("<f", t) for t in tempos), 5126, "SCALAR", len(tempos), [min(tempos)], [max(tempos)])
                samplers, channels = [], []
                for j_local, quats in canais_rot.items():
                    q_acc = _add_acc(b"".join(struct.pack("<ffff", *q) for q in quats), 5126, "VEC4", len(quats))
                    samplers.append({"input": t_acc, "output": q_acc, "interpolation": "LINEAR"})
                    channels.append({"sampler": len(samplers) - 1, "target": {"node": base_j + j_local, "path": "rotation"}})
                gltf["animations"].append({"name": nome_anim, "samplers": samplers, "channels": channels})

    return qc_glb.ler_glb_bin(_pack_glb(gltf, bytes(buf)))


def _build_safetensors(tensors: dict[str, tuple[str, list[int]]], payload_bytes: int) -> bytes:
    header: dict[str, Any] = {"__metadata__": {"format": "pt"}}
    off = 0
    sizes = {"F32": 4, "F16": 2, "BF16": 2, "I8": 1}
    for name, (dtype, shape) in tensors.items():
        n_bytes = math.prod(shape) * sizes[dtype]
        header[name] = {"dtype": dtype, "shape": shape, "data_offsets": [off, off + n_bytes]}
        off += n_bytes
    h_bytes = json.dumps(header).encode("utf-8")
    return struct.pack("<Q", len(h_bytes)) + h_bytes + (b"\x00" * max(off, payload_bytes))


def _build_gguf_v3(tensors: list[tuple[str, list[int], int]]) -> bytes:
    def _s(txt: str) -> bytes:
        b = txt.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    out = bytearray(b"GGUF")
    out.extend(struct.pack("<IQQ", 3, len(tensors), 1))
    out.extend(_s("general.name") + struct.pack("<I", 8) + _s("unit-test"))
    off = 0
    for name, dims, ggml_type in tensors:
        out.extend(_s(name) + struct.pack("<I", len(dims)))
        for d in dims:
            out.extend(struct.pack("<Q", d))
        out.extend(struct.pack("<IQ", ggml_type, off))
        n_el = math.prod(dims)
        off += n_el * 2 if ggml_type == 1 else (n_el // 32) * 18
    out.extend(b"\x00" * (32 + off))
    return bytes(out)


def test_p0_ci_verify_godot_log_gate_and_all_addons(tmp_path: Path) -> None:
    ci_txt = (RAIZ / "tools" / "ci_verify.sh").read_text(encoding="utf-8")
    m = re.search(r"rodar_godot_check\s*\(\)\s*\{.*?\n\}", ci_txt, flags=re.DOTALL)
    assert m, "Funcao rodar_godot_check() ausente em tools/ci_verify.sh"
    fn_src = m.group(0)
    for gd in _ADDONS_GD:
        assert re.search(rf"rodar_godot_check\b.*--check-only\b.*addons/forge3d/{re.escape(gd)}", ci_txt)
    assert re.search(r"rodar_godot_check\b.*godot_post_import_check\.gd", ci_txt)
    assert re.search(r"rodar_godot_check\b.*godot_rig_axes_check\.gd", ci_txt)
    for ln in ci_txt.replace(fn_src, "").splitlines():
        assert not ln.lstrip().startswith('"$GODOT_BIN"')

    def _run_stub(stdout_txt: str, exit_code: int) -> subprocess.CompletedProcess[str]:
        stub = tmp_path / "godot_stub.sh"
        stub.write_text(f"#!/usr/bin/env bash\ncat <<'EOF'\n{stdout_txt}\nEOF\nexit {exit_code}\n", encoding="utf-8")
        stub.chmod(0o755)
        raiz_tmp = tmp_path / "raiz_run"
        raiz_tmp.mkdir(exist_ok=True)
        script = f'set -euo pipefail\nRAIZ="{raiz_tmp}"\nGODOT_BIN="{stub}"\n{fn_src}\nrodar_godot_check --headless --quit\n'
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=15)

    assert _run_stub("Godot Engine v4.3.stable\nOK", 0).returncode == 0
    assert _run_stub("SCRIPT ERROR: Trying to assign Nil", 0).returncode != 0
    assert _run_stub("Parse Error: Unexpected identifier", 0).returncode != 0
    assert _run_stub("ERROR: 3 resources still in use at exit.", 0).returncode != 0
    assert _run_stub("OK", 2).returncode != 0


def test_p1_pbr_sanidade_metricas_prioridade_e_g4_hook(tmp_path: Path) -> None:
    from forge3d.qc_pbr import avaliar_sanidade_pbr, avaliar_sanidade_pbr_glb

    assert avaliar_sanidade_pbr(None) == {"avaliado": False, "avisos": []}
    assert avaliar_sanidade_pbr(b"corrupt") == {"avaliado": False, "avisos": []}

    rough_grad = _png_grad_x(lambda x, _y: (60 + x * 5, 60 + x * 5, 60 + x * 5), mode="RGB")
    bom = avaliar_sanidade_pbr(_png_solido((128, 128, 128, 255)), roughness_bytes=rough_grad)
    assert bom["avaliado"] is True and bom["avisos"] == [] and bom["roughness_plano"] is False
    assert bom["albedo_dieletrico_media_srgb"] == pytest.approx(128.0, abs=1.0)

    alpha_split = _png_grad_x(lambda x, _y: (0, 0, 0, 0) if x < 16 else (128, 128, 128, 255))
    res_alpha = avaliar_sanidade_pbr(alpha_split, roughness_bytes=rough_grad)
    assert res_alpha["avaliado"] is True and res_alpha["avisos"] == []
    assert res_alpha["albedo_dieletrico_media_srgb"] == pytest.approx(128.0, abs=1.0)
    assert avaliar_sanidade_pbr(_png_solido((120, 120, 120, 10)))["avaliado"] is True

    assert "dieletrico_muito_escuro" not in avaliar_sanidade_pbr(_png_solido((25, 25, 25, 255)))["avisos"]
    assert "dieletrico_muito_claro" not in avaliar_sanidade_pbr(_png_solido((225, 225, 225, 255)))["avisos"]
    assert "dieletrico_muito_escuro" in avaliar_sanidade_pbr(_png_solido((15, 15, 15, 255)))["avisos"]
    assert "dieletrico_muito_claro" in avaliar_sanidade_pbr(_png_solido((240, 240, 240, 255)))["avisos"]
    assert "albedo_extremo" in avaliar_sanidade_pbr(_png_solido((252, 252, 252, 255)))["avisos"]

    gutter_png = _png_grad_x(lambda x, _y: (0, 0, 0, 255) if x < 13 else (128, 128, 128, 255), w=32, h=32)
    res_gutter = avaliar_sanidade_pbr(gutter_png, roughness_bytes=rough_grad)
    assert res_gutter["fundo_uv_filtrado"] is True
    assert res_gutter["fundo_uv_preto_frac"] == pytest.approx(13.0 / 32.0, abs=0.03)
    assert res_gutter["albedo_dieletrico_media_srgb"] == pytest.approx(128.0, abs=1.0)
    assert "dieletrico_muito_escuro" not in res_gutter["avisos"]
    assert "albedo_extremo" not in res_gutter["avisos"]

    metal_ok = avaliar_sanidade_pbr(
        _png_solido((150, 150, 150, 255)), metallic_bytes=_png_solido((255, 255, 255), mode="RGB"),
        roughness_bytes=_png_grad_x(lambda x, _y: (124 if x % 2 == 0 else 132,) * 3, mode="RGB"),
    )
    assert "metal_albedo_escuro" not in metal_ok["avisos"] and metal_ok["roughness_plano"] is False

    metal_escuro = avaliar_sanidade_pbr(
        _png_solido((80, 80, 80, 255)), metallic_bytes=_png_solido((255, 255, 255), mode="RGB"),
        roughness_bytes=_png_solido((128, 128, 128), mode="RGB"),
    )
    assert {"metal_albedo_escuro", "roughness_plano"} <= set(metal_escuro["avisos"])

    met_half = _png_grad_x(lambda x, _y: (255, 255, 255) if x < 16 else (0, 0, 0), mode="RGB")
    alb_half = _png_grad_x(lambda x, _y: (80, 80, 80, 255) if x < 16 else (150, 150, 150, 255))
    assert "metal_albedo_escuro" in avaliar_sanidade_pbr(alb_half, metallic_bytes=met_half)["avisos"]

    orm_png = _png_grad_x(lambda x, _y: (255, 40 + x * 4, 255), mode="RGB")
    prio = avaliar_sanidade_pbr(
        _png_solido((128, 128, 128, 255)), orm_bytes=orm_png,
        metallic_bytes=_png_solido((0, 0, 0), mode="RGB"),
        roughness_bytes=_png_solido((200, 200, 200), mode="RGB"),
    )
    assert prio["metal_frac"] == pytest.approx(0.0, abs=0.01)
    assert prio["roughness_media"] == pytest.approx(200.0 / 255.0, abs=0.02) and prio["roughness_plano"] is True

    pos, tris = _caixa_mesh(0, 0, 0, 1, 1, 1)
    gltf, binario = _glb_simples(pos, tris, basecolor_png=_png_solido((15, 15, 15, 255)), mr_png=_png_solido((0, 128, 0, 255)))
    assert {"dieletrico_muito_escuro", "roughness_plano"} <= set(avaliar_sanidade_pbr_glb(gltf, binario, tmp_path, [])["avisos"])

    perfil = profiles.carregar("godot4")
    g4 = qc_gates._avaliar_g4(gltf, binario, {"id": "pbr.01"}, perfil, qc_glb.analisar(gltf, binario), tmp_path, [])
    assert g4["status"] == "ok" and g4["medido"]["pbr_sanidade"]["avaliado"] is True
    assert "dieletrico_muito_escuro" in g4["medido"]["pbr_sanidade"]["avisos"]

    (tmp_path / "albedo.png").write_bytes(_png_solido((240, 240, 240, 255)))
    (tmp_path / "orm.png").write_bytes(_png_grad_x(lambda x, _y: (255, 40 + x * 4, 0), mode="RGB"))
    gltf_sc, bin_sc = _glb_simples(pos, tris)
    sc_res = avaliar_sanidade_pbr_glb(gltf_sc, bin_sc, tmp_path, [{"papel": "basecolor", "caminho": "albedo.png"}, {"papel": "orm", "caminho": "orm.png"}])
    assert sc_res["avaliado"] is True and "dieletrico_muito_claro" in sc_res["avisos"]

    subpasta = tmp_path / "sub_asset"
    subpasta.mkdir()
    (tmp_path / "secret.png").write_bytes(_png_solido((10, 10, 10, 255)))
    trav = avaliar_sanidade_pbr_glb(gltf_sc, bin_sc, subpasta, [{"papel": "basecolor", "caminho": "../secret.png"}])
    assert trav["avaliado"] is False and trav["avisos"] == []


def _quat_z(ang_rad: float) -> tuple[float, float, float, float]:
    return (0.0, 0.0, math.sin(0.5 * ang_rad), math.cos(0.5 * ang_rad))


def test_p1_loop_velocidade_costura_e_hook_qc_midia() -> None:
    from forge3d.qc_loop_vel import avaliar_velocidade_costura_loop

    assert avaliar_velocidade_costura_loop({"B": [_quat_z(0.0)] * 3})["avaliado"] is False
    assert avaliar_velocidade_costura_loop({"B": [_quat_z(0.0)] * 6})["ossos_avaliados"] == 0

    smooth = [_quat_z(0.4 * math.sin(2.0 * math.pi * k / 16.0)) for k in range(17)]
    ok_res = avaliar_velocidade_costura_loop({"UpperLeg.L": smooth})
    assert ok_res["avaliado"] is True and ok_res["ok"] is True
    assert ok_res["ossos_reversao"] == [] and ok_res["ossos_salto_vel"] == []

    # Smooth cosine knee extremum across seam (velocity crosses 0 smoothly, continuous acceleration)
    knee_cos = [_quat_z(0.5 * math.cos(2.0 * math.pi * k / 24.0)) for k in range(25)]
    cos_res = avaliar_velocidade_costura_loop({"Knee.L": knee_cos})
    assert cos_res["ok"] is True and cos_res["max_razao_curvatura"] <= 2.0 and cos_res["avisos"] == []

    # True 24fps triangle-wave V-cusp reversal across seam (len=25)
    tri_cusp = [_quat_z(0.8 * abs(1.0 - (2.0 * k / 24.0))) for k in range(25)]
    cusp_res = avaliar_velocidade_costura_loop({"UpperLeg.L": tri_cusp})
    assert cusp_res["ok"] is False and "UpperLeg.L" in cusp_res["ossos_reversao"]
    assert "reversao_velocidade_costura" in cusp_res["avisos"]

    reversao = [_quat_z(a) for a in (0.0, 0.25, 0.5, 0.25, 0.0)]
    rev_res = avaliar_velocidade_costura_loop({"UpperLeg.L": reversao})
    assert rev_res["ok"] is False and "UpperLeg.L" in rev_res["ossos_reversao"] and rev_res["ossos_salto_vel"] == []
    assert "reversao_velocidade_costura" in rev_res["avisos"]

    salto = [_quat_z(a) for a in (0.0, 0.30, 0.15, -0.04, 0.0)]
    salto_res = avaliar_velocidade_costura_loop({"UpperArm.L": salto})
    assert salto_res["ok"] is False and "UpperArm.L" in salto_res["ossos_salto_vel"] and salto_res["ossos_reversao"] == []
    assert salto_res["max_razao_vel"] > 3.0 and "salto_velocidade_costura" in salto_res["avisos"]

    pos, tris = _caixa_mesh(0, 0.5, 0, 0.4, 1.0, 0.4)
    joints = [("Hips", (0.0, 0.0, 0.0), [1]), ("UpperLeg.L", (-0.1, 0.0, 0.0), [])]
    j_attr = [(0, 0, 0, 0) if p[0] > 0 else (1, 0, 0, 0) for p in pos]
    anims = [
        ("idle", [k / 16.0 for k in range(17)], {1: smooth}),
        ("walk", [k / 4.0 for k in range(5)], {1: reversao}),
        ("attack", [k / 4.0 for k in range(5)], {1: reversao}),
    ]
    gltf, binario = _glb_simples(pos, tris, joints=joints, skin_juntas=j_attr, skin_pesos=[(1.0, 0.0, 0.0, 0.0)] * len(pos), anims=anims)
    por_nome = {c["nome"]: c for c in qc_midia.animacoes(gltf, binario)}
    assert por_nome["idle"]["loop_velocidade"]["ok"] is True
    assert por_nome["walk"]["loop_velocidade"]["ok"] is False
    assert "UpperLeg.L" in por_nome["walk"]["loop_velocidade"]["ossos_reversao"]
    assert "loop_velocidade" not in por_nome["attack"]


def test_p1_geom_extra_z_fighting_ilhas_e_hook_g1() -> None:
    from forge3d.qc_geom_extra import auditar_malha_extra, classificar_ilhas, detectar_z_fighting

    p0, t0 = _caixa_mesh(0, 0, 0, 1, 1, 1)
    assert detectar_z_fighting(p0, t0, max_tris=4)["motivo"] == "acima_max_tris"
    assert detectar_z_fighting(p0, t0)["pares"] == 0

    pos_zf = [
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0004), (1.0, 0.0, 0.0004), (0.0, 1.0, 0.0004),
        (2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (2.0, 1.0, 0.0),
        (2.0, 0.0, 0.0004), (2.0, 1.0, 0.0004), (3.0, 0.0, 0.0004),
        (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0),
    ]
    zf = detectar_z_fighting(pos_zf, [(0, 1, 2), (3, 4, 5), (6, 7, 8), (9, 10, 11), (12, 13, 14)])
    assert zf["avaliado"] is True and zf["pares"] == 2
    assert zf["pares_mesmo_sentido"] == 1 and zf["pares_costas"] == 1 and len(zf["exemplos"]) >= 2

    pa, ta = _caixa_mesh(0.0, 0.5, 0.0, 2.0, 2.0, 2.0)
    pos_il = list(pa) + [(0.0, 0.5, 1.0)]
    tris_il = [t for t in ta if t not in ((4, 5, 6), (4, 6, 7))] + [(4, 5, 8), (5, 6, 8), (6, 7, 8), (7, 4, 8)]
    for cx, cy, cz, sx in ((0.0, 0.5, 0.0, 0.3), (1.151, 0.5, 0.0, 0.3), (5.0, -0.5, 0.0, 0.4)):
        base = len(pos_il)
        pv, tv = _caixa_mesh(cx, cy, cz, sx, sx, sx)
        pos_il.extend(pv)
        tris_il.extend((a + base, b + base, c + base) for a, b, c in tv)

    ilhas = classificar_ilhas(pos_il, tris_il, tol=0.002)
    assert ilhas["avaliado"] is True and ilhas["total_ilhas"] == 4
    assert (ilhas["ilhas_encapsuladas"], ilhas["ilhas_contato"], ilhas["ilhas_flutuantes"]) == (1, 1, 1)
    assert ilhas["menor_y"] == pytest.approx(-0.7, abs=1e-4)

    b_zf = len(pos_il)
    pos_comb = pos_il + [(10.0, 0.0, 0.0), (11.0, 0.0, 0.0), (10.0, 1.0, 0.0), (10.0, 0.0, 0.0004), (11.0, 0.0, 0.0004), (10.0, 1.0, 0.0004)]
    gltf, binario = _glb_simples(pos_comb, tris_il + [(b_zf, b_zf + 1, b_zf + 2), (b_zf + 3, b_zf + 4, b_zf + 5)])
    extra = auditar_malha_extra(gltf, binario)
    assert extra["z_fighting"]["pares"] >= 1 and extra["ilhas"]["total_ilhas"] >= 4
    assert extra["avisos"] == []  # 1 same-side pair (<5) and 1 floating island (<4) do not trigger severe alerts
    g1 = qc_gates._avaliar_g1(gltf, binario, {}, profiles.carregar("godot4")["validacao"], False, False, {})
    assert g1["medido"]["qa_malha_extra"]["z_fighting"]["pares"] >= 1

    # Thin double-sided cloth (6 opposite-winding pairs, 0 same-side) -> avisos == []
    pos_cloth, tris_cloth = [], []
    for k in range(6):
        x0 = k * 2.0
        b = len(pos_cloth)
        pos_cloth.extend([(x0, 0.0, 0.0), (x0 + 1.0, 0.0, 0.0), (x0, 1.0, 0.0), (x0, 0.0, 0.0004), (x0, 1.0, 0.0004), (x0 + 1.0, 0.0, 0.0004)])
        tris_cloth.extend([(b, b + 1, b + 2), (b + 3, b + 4, b + 5)])
    g_cl, b_cl = _glb_simples(pos_cloth, tris_cloth)
    ex_cl = auditar_malha_extra(g_cl, b_cl)
    assert ex_cl["z_fighting"]["pares_costas"] == 6 and ex_cl["avisos"] == []

    # >= 5 same-side coplanar pairs & >= 0.5% + >= 4 isolated floating islands (>= 15%)
    pos_sev, tris_sev = list(pa), list(ta)
    for k in range(5):
        x0 = 10.0 + k * 2.0
        b = len(pos_sev)
        pos_sev.extend([(x0, 0.0, 0.0), (x0 + 1.0, 0.0, 0.0), (x0, 1.0, 0.0), (x0, 0.0, 0.0004), (x0 + 1.0, 0.0, 0.0004), (x0, 1.0, 0.0004)])
        tris_sev.extend([(b, b + 1, b + 2), (b + 3, b + 4, b + 5)])
    for k in range(4):
        x0 = 30.0 + k * 2.0
        b = len(pos_sev)
        pos_sev.extend([(x0, 0.0, 0.0), (x0 + 1.0, 0.0, 0.0), (x0, 1.0, 0.0)])
        tris_sev.append((b, b + 1, b + 2))
    g_sev, b_sev = _glb_simples(pos_sev, tris_sev)
    ex_sev = auditar_malha_extra(g_sev, b_sev)
    assert {"z_fighting_severo", "ilhas_flutuantes_excessivas"} <= set(ex_sev["avisos"])


def test_p1_rig_auditoria_simetria_e_hook_g6() -> None:
    from forge3d.qc_skin_audit import auditar_rig_glb, espelhar_nome_osso

    assert espelhar_nome_osso("UpperArm.L") == "UpperArm.R"
    assert espelhar_nome_osso("Arm_L") == "Arm_R"
    assert espelhar_nome_osso("LeftUpperArm") == "RightUpperArm"
    assert espelhar_nome_osso("Hips") is None

    pos_sym = [(-0.3, 1.0, 0.0), (-0.5, 1.0, 0.0), (-0.3, 1.2, 0.0), (0.3, 1.0, 0.0), (0.5, 1.0, 0.0), (0.3, 1.2, 0.0)]
    tris_sym = [(0, 1, 2), (3, 5, 4)]
    joints_sym = [
        ("Hips", (0.0, 0.8, 0.0), [1, 3]),
        ("UpperArm.L", (-0.2, 0.4, 0.0), [2]), ("LowerArm.L", (-0.3, 0.0, 0.0), []),
        ("UpperArm.R", (0.2, 0.4, 0.0), [4]), ("LowerArm.R", (0.3, 0.0, 0.0), []),
    ]
    w_sym = [(1.0, 0.0, 0.0, 0.0)] * 6
    gltf_ok, bin_ok = _glb_simples(pos_sym, tris_sym, joints=joints_sym, skin_juntas=[(1, 0, 0, 0)] * 3 + [(3, 0, 0, 0)] * 3, skin_pesos=w_sym)
    res_ok = auditar_rig_glb(gltf_ok, bin_ok)
    assert res_ok["avaliado"] is True and res_ok["ossos_sem_par"] == [] and res_ok["ossos_comprimento_zero"] == []
    assert res_ok["vertices_pareados"] == 6 and res_ok["vertices_assimetricos"] == 0

    joints_bad = joints_sym + [("Wing.L", (-0.1, 0.5, -0.1), []), ("ZeroBone", (0.0, 0.5, 0.0), [7]), ("ZeroTip", (0.0, 0.0, 0.0), [])]
    joints_bad[0] = ("Hips", (0.0, 0.8, 0.0), [1, 3, 5, 6])
    gltf_bad, bin_bad = _glb_simples(pos_sym, tris_sym, joints=joints_bad, skin_juntas=[(1, 0, 0, 0)] * 3 + [(0, 0, 0, 0)] * 3, skin_pesos=w_sym)
    res_bad = auditar_rig_glb(gltf_bad, bin_bad)
    assert "Wing.L" in res_bad["ossos_sem_par"] and res_bad["ossos_comprimento_zero"]
    assert res_bad["vertices_assimetricos"] >= 2 and res_bad["frac_assimetria_pesos"] > 0.0
    assert "pesos_assimetricos" not in res_bad["avisos"]  # vertices_pareados < 20 suppresses noisy weight alert

    pos_big = [(-0.3 - i * 0.02, 1.0 + i * 0.01, 0.0) for i in range(10)] + [(0.3 + i * 0.02, 1.0 + i * 0.01, 0.0) for i in range(10)]
    tris_big = [(0, 1, 2), (10, 12, 11)]
    g_big, b_big = _glb_simples(pos_big, tris_big, joints=joints_sym, skin_juntas=[(1, 0, 0, 0)] * 10 + [(0, 0, 0, 0)] * 10, skin_pesos=[(1.0, 0.0, 0.0, 0.0)] * 20)
    res_big = auditar_rig_glb(g_big, b_big)
    assert res_big["vertices_pareados"] >= 20 and res_big["frac_assimetria_pesos"] > 0.15
    assert "pesos_assimetricos" in res_big["avisos"]

    g6 = qc_gates_ext._avaliar_g6(
        gltf_ok, bin_ok, {"id": "rig.01", "auto_rig": True, "esqueleto": "godot-humanoid@1"},
        profiles.carregar("godot4"), qc_glb.analisar(gltf_ok, bin_ok), {"esqueleto": "godot-humanoid@1"}, {},
    )
    assert g6["medido"]["rig_auditoria"]["avaliado"] is True


def test_p1_vram_preflight_local_hf_cli_e_doctor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forge3d.vram_preflight import (
        estimar_gguf_bytes,
        estimar_safetensors_bytes,
        estimar_vram_caminho,
        estimar_vram_hf_repo,
    )

    st_bytes = _build_safetensors({"w1": ("F16", [1024, 1024]), "w2": ("BF16", [512, 1024])}, 3_145_728)
    st_path = tmp_path / "model.safetensors"
    st_path.write_bytes(st_bytes)
    st_res = estimar_safetensors_bytes(st_path)
    assert st_res["formato"] == "safetensors" and st_res["tensores"] == 2 and st_res["weights_bytes"] == 3_145_728

    (tmp_path / "bad.safetensors").write_bytes(struct.pack("<Q", 65 * 1024 * 1024) + b"{}")
    with pytest.raises(ValueError):
        estimar_safetensors_bytes(tmp_path / "bad.safetensors")
    (tmp_path / "trunc.safetensors").write_bytes(b"\x04\x00")
    with pytest.raises(ValueError):
        estimar_safetensors_bytes(tmp_path / "trunc.safetensors")

    gguf_path = tmp_path / "weights.gguf"
    gguf_path.write_bytes(_build_gguf_v3([("t0", [64, 32], 1), ("t1", [64], 2)]))
    gguf_res = estimar_gguf_bytes(gguf_path)
    assert gguf_res["formato"] == "gguf" and gguf_res["versao"] == 3 and gguf_res["tensores"] == 2 and gguf_res["weights_bytes"] == 4132
    (tmp_path / "bad.gguf").write_bytes(b"NOPE" + b"\x00" * 32)
    with pytest.raises(ValueError):
        estimar_gguf_bytes(tmp_path / "bad.gguf")

    cam_ok = estimar_vram_caminho(tmp_path, vram_disponivel_mb=2048.0)
    assert cam_ok["cabe"] is True and cam_ok["folga_mb"] > 0
    assert cam_ok["estimativa_vram_mb"] == pytest.approx(cam_ok["weights_mb"] * 1.25 + 768.0, rel=1e-3)
    assert estimar_vram_caminho(tmp_path, vram_disponivel_mb=256.0)["cabe"] is False

    cli = RAIZ / "tools" / "vram_preflight.py"
    p_ok = subprocess.run([sys.executable, str(cli), "--path", str(tmp_path), "--vram-mb", "2048", "--json"], capture_output=True, text=True, timeout=15)
    assert p_ok.returncode == 0 and json.loads(p_ok.stdout)["cabe"] is True
    p_no = subprocess.run([sys.executable, str(cli), "--path", str(tmp_path), "--vram-mb", "256", "--json"], capture_output=True, text=True, timeout=15)
    assert p_no.returncode == 6 and json.loads(p_no.stdout)["cabe"] is False
    assert subprocess.run([sys.executable, str(cli), "--vram-mb", "256"], capture_output=True, text=True, timeout=15).returncode == 2

    class _HFHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            return None

        def _send(self, code: int, body: bytes, ctype: str = "application/octet-stream", extra: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0].endswith("/model.safetensors"):
                self._send(200, b"", extra={"Accept-Ranges": "bytes", "Content-Length": str(len(st_bytes))})
            else:
                self._send(404, b"")

        def do_GET(self) -> None:  # noqa: N802
            rota = self.path.split("?", 1)[0]
            if rota.startswith("/api/models/") and "/tree/" not in rota:
                self._send(200, json.dumps({"siblings": [{"rfilename": "model.safetensors", "size": len(st_bytes)}]}).encode(), "application/json")
            elif rota.startswith("/api/models/") and "/tree/" in rota:
                self._send(200, json.dumps([{"type": "file", "path": "model.safetensors", "size": len(st_bytes)}]).encode(), "application/json")
            elif rota.endswith("/model.safetensors"):
                rng = self.headers.get("Range")
                if rng and rng.startswith("bytes="):
                    s, e = rng[6:].split("-", 1)
                    a, b = int(s or 0), min(len(st_bytes) - 1, int(e) if e else len(st_bytes) - 1)
                    self._send(206, st_bytes[a : b + 1], extra={"Accept-Ranges": "bytes", "Content-Range": f"bytes {a}-{b}/{len(st_bytes)}"})
                else:
                    self._send(200, st_bytes, extra={"Accept-Ranges": "bytes"})
            else:
                self._send(404, b"")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _HFHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    orig_urlopen, base = urllib.request.urlopen, f"http://127.0.0.1:{srv.server_address[1]}"

    def _local_urlopen(url_or_req: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(url_or_req, str):
            url_or_req = url_or_req.replace("https://huggingface.co", base)
        elif hasattr(url_or_req, "full_url"):
            url_or_req = urllib.request.Request(
                url_or_req.full_url.replace("https://huggingface.co", base),
                headers=dict(url_or_req.header_items()), method=url_or_req.get_method(),
            )
        return orig_urlopen(url_or_req, *args, **kwargs)

    try:
        monkeypatch.setattr(urllib.request, "urlopen", _local_urlopen)
        monkeypatch.setenv("HF_ENDPOINT", base)
        hf_res = estimar_vram_hf_repo("org/fake-repo", vram_disponivel_mb=2048.0, filtro_arquivo="model")
        assert hf_res["cabe"] is True and hf_res["weights_mb"] == pytest.approx(3.0, abs=0.05)
    finally:
        srv.shutdown()
        srv.server_close()

    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "f_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "f_cfg"))
    doc_checks = {c["nome"]: c for c in doctor.checar()["checks"]}
    assert "vram_preflight" in doc_checks and doc_checks["vram_preflight"]["critico"] is False
