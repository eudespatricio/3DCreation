"""V0912 r15 gates. """

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from forge3d import (
    animacao,
    profiles,
    qc_roblox,
    qc_roblox_anim,
    rbx,
    rbx_acessorio,
    rbx_anim,
    rbx_r15_model,
    sync_rojo,
)
from forge3d.cli import comandos
from forge3d.errors import ForgeError
from tests.test_v0912_roblox_parity import (
    _ANC_NARROW,
    _ANC_WIDE,
    _LOTE_R15,
    _cf_pos_rot,
    _pose_mats,
    _r15_partes_e_ancoras,
    _z_row,
)
from tests.test_v0912_roblox_parity import (
    _isolar_forge3d as _isolar_forge3d,
)

# ------------------------------------------------------------------ 4) Grip & Tool export


def test_grip_socket_and_tool_export(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "Grip" in rbx_acessorio._MAPA_ATT_SOCKETS["RightGripAttachment"]
    man = {
        "schema": "forge3d/manifest@7", "asset_id": "arma.espada.01", "anexo": {"parte": "arma"},
        "sockets": [{"nome": "Grip", "osso": "Weapon", "posicao_local": [0.05, -0.4, 0.1],
                     "rotacao_quat_wxyz": [0.70710678, 0.70710678, 0.0, 0.0], "frente_local": [0.0, 0.0, -1.0]}],
        "texturas": {"ColorMap": "rbxassetid://777"},
    }
    rot90x = [1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0]

    acc_res = rbx_acessorio.exportar_acessorio_rbxmx(man, saida=tmp_path / "acc.rbxmx", ledger=False)
    assert acc_res["classe_roblox"] == "Accessory"
    acc_item = ET.fromstring(acc_res["xml"]).find("Item[@class='Accessory']")
    assert acc_item is not None
    ap_pos, ap_rot = _cf_pos_rot(acc_item.find("Properties/CoordinateFrame[@name='AttachmentPoint']"))
    att_pos, att_rot = _cf_pos_rot(acc_item.find(".//Item[@class='Attachment']/Properties/CoordinateFrame[@name='CFrame']"))
    assert ap_pos == pytest.approx((0.05, -0.4, 0.1), abs=1e-5) and ap_rot == pytest.approx(rot90x, abs=1e-5)
    assert att_pos == pytest.approx((0.05, -0.4, 0.1), abs=1e-5) and att_rot == pytest.approx(rot90x, abs=1e-5)

    for tipo_arg in ("Tool", "tool"):
        tool_res = rbx_acessorio.exportar_acessorio_rbxmx(
            man, saida=tmp_path / f"item_{tipo_arg}.rbxmx", ledger=False, tipo_item_roblox=tipo_arg
        )
        assert tool_res["classe_roblox"] == "Tool"
        root_t = ET.fromstring(tool_res["xml"])
        tool_el = root_t.find("Item[@class='Tool']")
        assert tool_el is not None
        assert tool_el.findtext("Properties/bool[@name='RequiresHandle']") == "true"
        assert tool_el.findtext("Properties/bool[@name='CanBeDropped']") == "true"
        g_pos, g_rot = _cf_pos_rot(tool_el.find("Properties/CoordinateFrame[@name='Grip']"))
        assert g_pos == pytest.approx((0.05, -0.4, 0.1), abs=1e-5) and g_rot == pytest.approx(rot90x, abs=1e-5)
        handle = tool_el.find("Item[@class='MeshPart']")
        assert handle is not None and handle.findtext("Properties/string[@name='Name']") == "Handle"
        assert handle.find("Item[@class='Attachment']") is not None and handle.find("Item[@class='SurfaceAppearance']") is not None
        assert not [el for el in root_t.iter("Item") if el.get("class") == "WeldConstraint"]

    with pytest.raises(ForgeError) as exc_info:
        rbx_acessorio.exportar_acessorio_rbxmx(man, saida=tmp_path / "bad.rbxmx", ledger=False, tipo_item_roblox="Hat")
    assert exc_info.value.codigo == "FORGE-E-SPEC"

    man_path = tmp_path / "arma.espada.01.manifest.json"
    man_path.write_text(json.dumps(man), encoding="utf-8")
    assert comandos.despachar(["export-acessorio", str(man_path), "--tipo", "Tool", "--no-ledger", "--json"]) == 0
    cli_out = json.loads(capsys.readouterr().out)
    expected_out = tmp_path / "arma.espada.01_tool.rbxmx"
    assert cli_out["classe_roblox"] == "Tool" and expected_out.is_file() and Path(cli_out["saida"]) == expected_out


# ------------------------------------------------------------------ 5) rbx_r15_model attachments & SurfaceAppearance


def test_rbx_r15_model_attachments_surface_and_png_strip(tmp_path: Path) -> None:
    partes, ancoras = _r15_partes_e_ancoras()
    seg_man = {
        "schema": "forge3d/manifest@7", "asset_id": "heroi.seg.01",
        "rig": {"modo": "motor6d", "ancoras": ancoras}, "partes": partes,
        "texturas": {"ColorMap": "heroi_baseColor.png", "NormalMap": "heroi_normal.png", "MetalnessMap": "heroi_metal.png"},
        "files": [{"papel": "textura_roughness", "caminho": "heroi_roughness.png"}],
    }
    perfil = profiles.carregar("roblox-r15")
    item = {"id": "heroi.seg.01", "esqueleto": "r15@1", "animacoes_base": ["idle", "walk"]}
    aids = {"ColorMap": "111", "NormalMap": "222", "RoughnessMap": "333", "MetalnessMap": "444"}

    out_ok = tmp_path / "model_ok.rbxlx"
    res = rbx_r15_model.exportar_r15_model(
        item, perfil, "heroi.seg.01", "r15@1", 0.28, "987654",
        saida=out_ok, ledger=False, modo_rig="motor6d", manifesto=seg_man, asset_ids=aids,
    )
    assert res["attachments_script"] is True and res["textura"] is True
    assert res["surface_appearance"] == {
        "ColorMap": "rbxassetid://111", "NormalMap": "rbxassetid://222",
        "RoughnessMap": "rbxassetid://333", "MetalnessMap": "rbxassetid://444",
    }

    root = ET.parse(out_ok).getroot()
    load_script = next(el for el in root.iter("Item")
                       if el.get("class") == "Script" and el.findtext("Properties/string[@name='Name']") == "Forge3DLoadModel")
    src = load_script.findtext("Properties/ProtectedString[@name='Source']") or ""
    for tok in ("RightGripAttachment", "LeftGripAttachment", "BodyBackAttachment", "HatAttachment",
                "LeftCollarAttachment", "RightCollarAttachment", "SurfaceAppearance", "Enum.AlphaMode.Overlay",
                "rbxassetid://111", "rbxassetid://222", "rbxassetid://333", "rbxassetid://444"):
        assert tok in src

    res_rbx = rbx.exportar_r15(
        _LOTE_R15, "personagem.r15.guard.01", saida=tmp_path / "via_rbx.rbxlx",
        model_id="987654", manifesto=seg_man, asset_ids=aids, ledger=False,
    )
    assert res_rbx["attachments_script"] is True and res_rbx["textura"] is True

    for modo in ("motor6d", "bone"):
        out_png = tmp_path / f"model_nopng_{modo}.rbxlx"
        res_nopng = rbx_r15_model.exportar_r15_model(
            item, perfil, "heroi.seg.01", "r15@1", 0.28, "987654", saida=out_png, ledger=False,
            modo_rig=modo, manifesto=seg_man, mapas_pbr={"MetalnessMap": "local_metalness.png"},
        )
        assert res_nopng["textura"] is False and "surface_appearance" not in res_nopng
        assert ".png" not in out_png.read_text(encoding="utf-8").lower()


# ------------------------------------------------------------------ 6) QC G13 & G14 hardening


def test_qc_g13_ancoras_laterality_and_zero_x() -> None:
    partes_ok, anc_ok = _r15_partes_e_ancoras()
    assert qc_roblox.verificar_g13_ancoras({"rig": {"modo": "motor6d"}}, {"partes": partes_ok, "ancoras": anc_ok}, 3.5714)["status"] == "ok"
    for inv in ("left", "right"):
        partes_inv, anc_inv = _r15_partes_e_ancoras(invert_arm=inv)
        res_inv = qc_roblox.verificar_g13_ancoras({"rig": {"modo": "motor6d"}}, {"partes": partes_inv, "ancoras": anc_inv}, 3.5714)
        assert res_inv["status"] == "falhou" and res_inv["codigo"] == "FORGE-E-QC"
        assert any("lateralidade_invertida" in p for p in res_inv["medido"]["problemas"])
    partes_z, anc_z = _r15_partes_e_ancoras(zero_x=True)
    assert qc_roblox.verificar_g13_ancoras({"rig": {"modo": "motor6d"}}, {"partes": partes_z, "ancoras": anc_z}, 3.5714)["status"] == "ok"


def _mutar_pose_z_rbxmx(src: Path, dst: Path, bone: str, *, modo: str) -> None:
    root = ET.parse(src).getroot()
    for pose in root.iter("Item"):
        if pose.get("class") != "Pose" or pose.findtext("Properties/string[@name='Name']") != bone:
            continue
        cf = pose.find("Properties/CoordinateFrame[@name='CFrame']")
        assert cf is not None
        vals = ([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0] if modo == "identidade"
                else [float(cf.findtext(f"R{i}{j}") or 0.0) for i in range(3) for j in range(3)])
        if modo != "identidade":
            vals[1], vals[3], vals[5], vals[7] = -vals[1], -vals[3], -vals[5], -vals[7]
        for idx, (i, j) in enumerate((i, j) for i in range(3) for j in range(3)):
            if (node := cf.find(f"R{i}{j}")) is not None:
                node.text = f"{vals[idx]:.6f}"
    dst.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def test_qc_g14_ancoras_propagation_and_sign_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    perfil = profiles.carregar("roblox-r15")
    item_idle = {"id": "p.idle", "esqueleto": "r15@1", "rig": {"modo": "motor6d"}, "animacoes_base": ["idle"]}
    assert (qc_roblox_anim.verificar_g14_animacao_roblox(item_idle, perfil, tmp_path, [], ancoras=_ANC_WIDE)["medido"]["amplitude_max_graus"]
            > qc_roblox_anim.verificar_g14_animacao_roblox(item_idle, perfil, tmp_path, [], ancoras=None)["medido"]["amplitude_max_graus"])

    capturado: dict[str, Any] = {}
    orig_seq = rbx_anim._sequencia_xml

    def _spy_seq(clipe: dict, ref: int, mps: float = 0.28, *, ancoras=None, modo_rig: str = "motor6d"):
        linhas, prox = orig_seq(clipe, ref, mps=mps, ancoras=ancoras, modo_rig=modo_rig)
        if clipe.get("nome") == "walk":
            capturado["ancoras"], capturado["seq"] = ancoras, ET.fromstring("\n".join(linhas))
        return linhas, prox

    item_walk = {"id": "p.walk", "esqueleto": "r15@1", "rig": {"modo": "motor6d"}, "animacoes_base": ["walk"]}
    with monkeypatch.context() as mp:
        mp.setattr(rbx_anim, "_sequencia_xml", _spy_seq)
        g14_walk_wide = qc_roblox_anim.verificar_g14_animacao_roblox(item_walk, perfil, tmp_path, [], ancoras=_ANC_WIDE)
    assert g14_walk_wide["status"] == "ok" and capturado["ancoras"] == _ANC_WIDE
    seq_narrow = ET.fromstring("\n".join(orig_seq(animacao.clipes(perfil, "r15@1", ["walk"])[0], 1, ancoras=_ANC_NARROW, modo_rig="motor6d")[0]))
    assert sum(abs(_z_row(m)) for m in _pose_mats(capturado["seq"], "LeftUpperLeg")) > sum(abs(_z_row(m)) for m in _pose_mats(seq_narrow, "LeftUpperLeg"))

    walk_ok, atk_ok = tmp_path / "walk_ok.rbxmx", tmp_path / "atk_ok.rbxmx"
    rbx_anim.exportar_animacao(_LOTE_R15, "personagem.r15.guard.01", "walk", saida=walk_ok)
    rbx_anim.exportar_animacao(_LOTE_R15, "personagem.r15.guard.01", "attack", saida=atk_ok)
    item_m6d = {"id": "p.m6d", "esqueleto": "r15@1", "rig": {"modo": "motor6d"}}
    assert qc_roblox_anim.verificar_g14_animacao_roblox(item_m6d, perfil, tmp_path, [{"papel": "animacao", "caminho": "walk_ok.rbxmx"}])["status"] == "ok"
    assert qc_roblox_anim.verificar_g14_animacao_roblox(
        item_m6d, perfil, tmp_path, [{"papel": "animacao", "caminho": "walk_ok.rbxmx"}, {"papel": "animacao", "caminho": "atk_ok.rbxmx"}]
    )["status"] == "ok"
    for idx, (src_p, bone, modo_mut, esperado, incl_walk) in enumerate((
        (walk_ok, "LeftUpperLeg", "inverter", "sinal_z_invertido:walk:LeftUpperLeg", False),
        (walk_ok, "LeftFoot", "identidade", "sinal_z_invertido:walk:LeftFoot", False),
        (walk_ok, "LeftFoot", "inverter", "sinal_z_invertido:walk:LeftFoot", False),
        (atk_ok, "RightUpperArm", "inverter", "sinal_z_invertido:attack:RightUpperArm", True),
    )):
        mut = tmp_path / f"bad_{idx}.rbxmx"
        _mutar_pose_z_rbxmx(src_p, mut, bone, modo=modo_mut)
        arqs = ([{"papel": "animacao", "caminho": "walk_ok.rbxmx"}] if incl_walk else []) + [{"papel": "animacao", "caminho": mut.name}]
        g14_bad = qc_roblox_anim.verificar_g14_animacao_roblox(item_m6d, perfil, tmp_path, arqs)
        assert g14_bad["status"] == "falhou" and esperado in g14_bad["medido"]["problemas"]


def test_profiles_and_sync_rojo_metadata(tmp_path: Path) -> None:
    p_r15 = profiles.carregar("roblox-r15")
    assert p_r15["rig"]["max_ossos"] == 64
    ret_r15, map_r15 = p_r15["rig"]["retarget"], p_r15["rig"]["mapas"]
    assert ret_r15["r15@1"]["raiz"] == "HumanoidRootPart"
    assert ret_r15["r15@1"]["mao_e"] == "LeftHand" and ret_r15["r15@1"]["mao_d"] == "RightHand"
    assert len(ret_r15["r15@1"]) == 19
    for esq in ("quadruped@1", "winged_mount@1"):
        assert ret_r15[esq] and map_r15[esq] and set(ret_r15[esq].values()) <= set(map_r15[esq])
    assert {"pata_dianteira_e", "pata_traseira_d", "sela"} <= set(ret_r15["quadruped@1"])
    assert {"asa_ombro_e", "asa_ponta_d", "sela"} <= set(ret_r15["winged_mount@1"])
    p_aa80 = profiles.carregar("roblox-aa-80")
    assert p_aa80["rig"]["retarget"]["r15@1"]["mao_e"] == "LeftHand" and p_aa80["rig"]["retarget"]["r15@1"]["mao_d"] == "RightHand"

    origem_dir, outro_dir = tmp_path / "origem_proj", tmp_path / "outro_proj"
    sock_stub = [{"nome": "Grip", "osso": "Weapon", "posicao_local": [0.0, 0.0, 0.0], "rotacao_quat_wxyz": [1.0, 0.0, 0.0, 0.0], "frente_local": [0.0, 0.0, -1.0]}]
    for pasta, aid, proj, rbx_id, parte, osso, pnome in (
        (origem_dir, "espada.01", "jogo_a", "111222", "arma", "RightHand", "Handle"),
        (outro_dir, "alien.01", "jogo_b", "999888", "capa", "UpperTorso", "Wing"),
    ):
        pasta.mkdir()
        (pasta / f"{aid}.manifest.json").write_text(json.dumps({
            "schema": "forge3d/manifest@7", "asset_id": aid, "projeto": proj, "rbxassetid": rbx_id,
            "anexo": {"parte": parte, "osso": osso}, "sockets": sock_stub, "partes": [{"nome": pnome, "arquivo": f"{pnome}.glb"}],
        }), encoding="utf-8")

    lua_meta = tmp_path / "rojo_out" / "Assets.lua"
    res_meta = sync_rojo.gerar_assets_lua([origem_dir, outro_dir], lua_meta, origem_escopo=origem_dir, incluir_metadados=True)
    assert set(res_meta["metadados"]) == {"espada.01"} and set(res_meta["metadados"]["espada.01"]) == {"anexo", "sockets", "partes"}
    txt_meta = lua_meta.read_text(encoding="utf-8")
    assert "Assets._meta = {" in txt_meta and '"espada.01"' in txt_meta and "alien.01" not in txt_meta
    assert all(k in txt_meta for k in ('"anexo"', '"sockets"', '"partes"'))

    lua_default = tmp_path / "rojo_out" / "AssetsDefault.lua"
    res_default = sync_rojo.gerar_assets_lua([origem_dir, outro_dir], lua_default, origem_escopo=origem_dir)
    assert "metadados" not in res_default and "_meta" not in lua_default.read_text(encoding="utf-8")
