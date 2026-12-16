"""V0916 lyra cutout. """

from __future__ import annotations

import re
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import cutout_clean
import pose_guard
import pytest
import trellis2_infer
from PIL import Image

from forge3d.providers import concept_prompt, mesh_trellis
from tests.test_v0916_lyra_split_fixes import (
    POST_IMPORT_RIG_GD,
    _bbox_opaco,
    _salvar_estudio_png,
)


def test_modelo_rembg_padrao_cpu_sem_env_e_sem_lite(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("FORGE3D_REMBG_MODELO", raising=False)
    monkeypatch.delenv("FORGE3D_I23D_DEVICE", raising=False)
    monkeypatch.delenv("FORGE3D_DEVICE", raising=False)
    monkeypatch.setenv("U2NET_HOME", str(tmp_path))

    monkeypatch.setattr(cutout_clean, "onnx_tem_cuda", lambda: False)
    assert cutout_clean.modelo_rembg_padrao_cpu() == "u2net"

    monkeypatch.setattr(cutout_clean, "onnx_tem_cuda", lambda: True)
    m_cpu = cutout_clean.modelo_rembg_padrao_cpu()
    assert m_cpu != "birefnet-general" and m_cpu == "u2net"

    monkeypatch.setenv("FORGE3D_I23D_DEVICE", "cpu")
    assert cutout_clean.modelo_rembg_padrao_cpu() == "u2net"


def test_decompor_silhueta_arma_bbox_guard_espada_e_largura(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("FORGE3D_CUTOUT_FAST_STUDIO", raising=False)
    monkeypatch.delenv("FORGE3D_REMBG_MODELO", raising=False)

    espada_png = _salvar_estudio_png(
        tmp_path / "espada.png",
        (160, 220),
        [((74, 22, 86, 154), (110, 128, 158, 255)), ((52, 152, 108, 166), (170, 130, 45, 255)), ((72, 166, 88, 200), (80, 45, 25, 255))],
    )
    tira_png = _salvar_estudio_png(tmp_path / "tira.png", (220, 140), [((24, 54, 196, 84), (70, 125, 175, 255))])

    def _mock_crop(pred):
        def _fn(rgba: Image.Image, session=None):
            _ = session
            out = rgba.copy()
            px = out.load()
            for y in range(out.height):
                for x in range(out.width):
                    r, g, b, _ = px[x, y]
                    px[x, y] = (r, g, b, 255 if pred(x, y) else 0)
            return out
        return _fn

    fake_rembg = types.SimpleNamespace(new_session=lambda m, **kw: (m, kw), remove=_mock_crop(lambda x, y: y >= 152))
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    res_h = pose_guard.decompor_silhueta_arma(espada_png, tmp_path / "espada_out.png")
    assert res_h["bbox_guard_ativado"] is True
    with Image.open(tmp_path / "espada_out.png") as out_h:
        bb_h = _bbox_opaco(out_h)
        assert bb_h is not None and (bb_h[3] - bb_h[1]) >= 130

    fake_rembg.remove = _mock_crop(lambda x, y: 88 <= x <= 132)
    res_w = pose_guard.decompor_silhueta_arma(tira_png, tmp_path / "tira_out.png")
    assert res_w["bbox_guard_ativado"] is True
    with Image.open(tmp_path / "tira_out.png") as out_w:
        bb_w = _bbox_opaco(out_w)
        assert bb_w is not None and (bb_w[2] - bb_w[0]) >= 130


def test_decompor_silhueta_arma_edge_cases_tiny_e_sombra_piso(monkeypatch, tmp_path: Path):
    tiny_png = _salvar_estudio_png(tmp_path / "tiny.png", (140, 140), [((65, 65, 75, 75), (40, 90, 160, 255))])

    def _crop(pred):
        def _fn(rgba: Image.Image, session=None):
            _ = session
            out = rgba.copy()
            px = out.load()
            for y in range(out.height):
                for x in range(out.width):
                    r, g, b, _ = px[x, y]
                    px[x, y] = (r, g, b, 255 if pred(x, y) else 0)
            return out
        return _fn

    fake_rembg = types.SimpleNamespace(new_session=lambda m, **kw: m, remove=_crop(lambda x, y: 68 <= x <= 72 and 68 <= y <= 72))
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)
    monkeypatch.delenv("FORGE3D_CUTOUT_FAST_STUDIO", raising=False)
    assert pose_guard.decompor_silhueta_arma(tiny_png, tmp_path / "tiny_out.png")["bbox_guard_ativado"] is False

    sombra_png = _salvar_estudio_png(
        tmp_path / "sombra.png",
        (160, 180),
        [((68, 22, 92, 142), (55, 110, 185, 255)), ((14, 142, 146, 158), (165, 165, 165, 255))],
    )
    fake_rembg.remove = _crop(lambda x, y: 68 <= x <= 92 and 22 <= y <= 142)
    monkeypatch.setenv("FORGE3D_CUTOUT_FAST_STUDIO", "1")
    res_sombra = pose_guard.decompor_silhueta_arma(sombra_png, tmp_path / "sombra_out.png")
    assert res_sombra["fast_studio_fallback_rembg"] is True and res_sombra["bbox_guard_ativado"] is False
    with Image.open(tmp_path / "sombra_out.png") as out_s:
        bb = _bbox_opaco(out_s)
        assert bb is not None and (bb[2] - bb[0]) < 60


@pytest.mark.parametrize("modo_falha", ["sigkill_minus9", "timeout", "sem_png"])
def test_recortar_rgba_se_opaco_fallback_pil_em_falhas(monkeypatch, tmp_path: Path, modo_falha: str):
    src_png = _salvar_estudio_png(tmp_path / "input.png", (128, 128), [((36, 24, 92, 104), (50, 130, 190, 255))], mode="RGB")
    pg_fake = tmp_path / "pose_guard.py"
    pg_fake.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(mesh_trellis._diag, "script_pose_guard", lambda: pg_fake)
    monkeypatch.setattr(mesh_trellis._diag, "_python_imagem", lambda: Path(sys.executable))

    def _fake_subproc(*args, **kwargs):
        _ = (args, kwargs)
        if modo_falha == "sigkill_minus9":
            return subprocess.CompletedProcess(["pose_guard.py"], -9, stdout="", stderr="oom")
        if modo_falha == "timeout":
            raise subprocess.TimeoutExpired(cmd="pose_guard.py", timeout=1)
        return subprocess.CompletedProcess(["pose_guard.py"], 0, stdout="", stderr="")

    monkeypatch.setattr(mesh_trellis._diag, "subproc_run", _fake_subproc)
    rgba_dst, json_dst = tmp_path / "rgba.png", tmp_path / "cutout.json"
    assert mesh_trellis._recortar_rgba_se_opaco(src_png, rgba_dst, json_dst, {}, "front") == rgba_dst
    assert rgba_dst.is_file() and json_dst.is_file()
    with Image.open(rgba_dst) as im:
        assert im.mode == "RGBA" and im.getchannel("A").getextrema() == (0, 255)


def test_trellis2_garantir_rgba_e_executar_pipe_sem_rembg(tmp_path: Path):
    rgb_path = _salvar_estudio_png(tmp_path / "rgb.png", (96, 96), [((28, 20, 68, 76), (180, 70, 55, 255))], mode="RGB")
    rgba_path = _salvar_estudio_png(tmp_path / "opaca.png", (96, 96), [((28, 20, 68, 76), (70, 150, 180, 255))], mode="RGBA")

    class _DummyPipe:
        rembg_model = None

        def preprocess_image(self, img: Image.Image) -> Image.Image:
            min_a, max_a = img.getchannel("A").getextrema()
            assert img.mode == "RGBA" and min_a < 250 and max_a == 255
            return img

        def run(self, image: Image.Image, **kwargs):
            self.preprocess_image(image)
            return {"mode": "single", "steps": kwargs["tex_slat_sampler_params"]["steps"]}

        def run_multiview(self, front: Image.Image, back: Image.Image, **kwargs):
            return {"mode": "multiview", "front": front.mode, "back": back.mode, "axis": kwargs["front_axis"]}

    pipe = _DummyPipe()
    with Image.open(rgb_path) as im_rgb, Image.open(rgba_path) as im_opaca:
        for conv in (trellis2_infer._garantir_rgba_sem_rembg(pipe, im_rgb), trellis2_infer._garantir_rgba_sem_rembg(pipe, im_opaca)):
            assert conv.mode == "RGBA" and conv.getchannel("A").getextrema() == (0, 255)
        args = SimpleNamespace(steps=12, ss_steps=None, shape_steps=None, tex_steps=None, seed=42, pipeline_type="512", shape_guidance=3.0, tex_guidance=3.0, max_tokens=49152, front_axis="z", blend_temperature=2.0)
        assert trellis2_infer._executar_pipe_inferencia(pipe, im_rgb, args) == {"mode": "single", "steps": 12}
        assert trellis2_infer._executar_pipe_inferencia(pipe, im_rgb, args, img_back=im_opaca)["mode"] == "multiview"


def test_concept_prompt_rig_prop_capa_maos_e_vistas():
    p_eq = concept_prompt.reforcar_prompt_rig("steel sword", {"tipo": "prop_equipavel"})
    p_est = concept_prompt.reforcar_prompt_rig("stone altar", {"tipo": "prop_estatico"})
    assert concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL in p_eq and concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL in p_est

    p_capa = concept_prompt.reforcar_prompt_rig("crimson cloak", {"tipo": "prop_equipavel", "parte": "capa"})
    assert concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL in p_capa and concept_prompt.DIRETRIZ_CAPA_ABERTA in p_capa
    capa_dir_low = concept_prompt.DIRETRIZ_CAPA_ABERTA.lower()
    for termo in ("continuous", "no split front lapels", "no side slits", "no armhole cutouts"):
        assert termo in capa_dir_low
    assert "front view" not in capa_dir_low

    p_char = concept_prompt.reforcar_prompt_rig("knight", {"tipo": "personagem_humanoide", "parte": "capa", "auto_rig": True})
    assert concept_prompt.DIRETRIZ_RIG_MAOS in p_char and concept_prompt.DIRETRIZ_RIG_APOSE in p_char
    assert concept_prompt.DIRETRIZ_CAPA_ABERTA not in p_char and concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL not in p_char

    assert concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL in concept_prompt.prompt_para_vista(p_eq, "front")
    for vista in ("back", "left", "right"):
        p_out = concept_prompt.prompt_para_vista(p_eq, vista)
        assert concept_prompt.DIRETRIZ_PROP_ELEVACAO_FRONTAL not in p_out and "front view" not in p_out.lower()


def test_post_import_rig_gd_contrato_estatico():
    gd = POST_IMPORT_RIG_GD.read_text(encoding="utf-8")
    assert 'extends "post_import_sockets.gd"' in gd
    gd += POST_IMPORT_RIG_GD.with_name("post_import_sockets.gd").read_text(encoding="utf-8")
    assert '"Cape": "Socket_Cape"' in gd and '"Socket_Cape": "Socket_Cape"' in gd
    assert '{"marker": "Socket_Cape", "ossos": ["Cape", "Chest"]' in gd
    assert "elif eh_bone_local and tem_quat_custom:" in gd and "marker.basis = local_quat_basis" in gd
    bloco = re.search(r"static func attach_skinned_mesh\b.*?\n\treturn true", gd, re.DOTALL)
    assert bloco is not None
    txt = bloco.group(0)
    for trecho in ("_remapear_skin_para_esqueleto(mesh_inst, src_skel, target_skel)", "mesh_inst.owner = null", "target_skel.add_child(mesh_inst)", "mesh_inst.owner = target_skel.owner", "mesh_inst.skeleton = mesh_inst.get_path_to(target_skel)"):
        assert trecho in txt
