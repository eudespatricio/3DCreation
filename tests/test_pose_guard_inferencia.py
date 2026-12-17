"""Pose guard inferencia. """

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from tests.test_pose_guard_delight import (
    CONCEPT_INFER_PATH,
    DELIGHT_PATH,
    I23D_PATH,
    POSE_GUARD_PATH,
    _carregar_modulo,
    _desenhar_placa_pbr,
    _desenhar_silhueta_arms_down,
    _desenhar_silhueta_tpose,
)


@pytest.mark.skipif(
    not (Path.home() / ".cache" / "forge3d" / "venv-i23d" / "bin" / "python").is_file(),
    reason="venv-i23d nao instalada neste host",
)
@pytest.mark.recursos
def test_pose_guard_e_delight_cli_cv2_na_venv_i23d(tmp_path):
    """Garante execucao real com cv2+numpy nas ferramentas CLI dentro da venv-i23d."""
    py = str(Path.home() / ".cache" / "forge3d" / "venv-i23d" / "bin" / "python")
    tpose = _desenhar_silhueta_tpose(tmp_path / "tpose.png")
    pg_json = tmp_path / "pg.json"
    p1 = subprocess.run(
        [py, str(POSE_GUARD_PATH), "--imagem", str(tpose), "--resultado", str(pg_json)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert p1.returncode == 0
    pg_res = json.loads(pg_json.read_text(encoding="utf-8"))
    assert pg_res["ok"] is True
    assert pg_res["pose"] == "tpose_apose"

    dl_json = tmp_path / "dl.json"
    albedo = tmp_path / "albedo.png"
    metallic = tmp_path / "metallic.png"
    roughness = tmp_path / "roughness.png"
    p2 = subprocess.run(
        [
            py,
            str(DELIGHT_PATH),
            "--imagem",
            str(tpose),
            "--saida-albedo",
            str(albedo),
            "--saida-metallic",
            str(metallic),
            "--saida-roughness",
            str(roughness),
            "--resultado",
            str(dl_json),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert p2.returncode == 0
    dl_res = json.loads(dl_json.read_text(encoding="utf-8"))
    assert dl_res["ok"] is True
    assert dl_res["backend"] == "cv2+numpy"
    assert albedo.is_file() and metallic.is_file() and roughness.is_file()

    # Verifica tambem arms_down e mascaras PBR em imagem com armadura prata/ouro vs pano no cv2
    arms_down = _desenhar_silhueta_arms_down(tmp_path / "arms_down.png")
    pg_down_json = tmp_path / "pg_down.json"
    subprocess.run(
        [py, str(POSE_GUARD_PATH), "--imagem", str(arms_down), "--resultado", str(pg_down_json)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(pg_down_json.read_text(encoding="utf-8"))["pose"] == "arms_down"

    pbr_in = tmp_path / "pbr_in.png"
    img_pbr = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    _desenhar_placa_pbr(img_pbr)
    img_pbr.save(pbr_in)

    m_cv2 = tmp_path / "m_cv2.png"
    r_cv2 = tmp_path / "r_cv2.png"
    dl_cv2 = tmp_path / "dl_cv2.json"
    subprocess.run(
        [
            py,
            str(DELIGHT_PATH),
            "--imagem",
            str(pbr_in),
            "--saida-metallic",
            str(m_cv2),
            "--saida-roughness",
            str(r_cv2),
            "--resultado",
            str(dl_cv2),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    with Image.open(m_cv2) as mm, Image.open(r_cv2) as rr:
        assert mm.getpixel((24, 24)) > 180
        assert mm.getpixel((92, 32)) > 180
        assert mm.getpixel((32, 92)) < 30
        assert rr.getpixel((92, 32)) < 110
        assert rr.getpixel((32, 92)) > 180

    # Verifica tambem ausencia de halo metalico sobre fundo cinza (128,128,128) opaco no cv2
    opaco_in = tmp_path / "opaco_128.png"
    img_op = Image.new("RGB", (192, 192), (128, 128, 128))
    d_op = ImageDraw.Draw(img_op)
    d_op.rectangle((64, 36, 128, 96), fill=(215, 215, 218))
    d_op.rectangle((68, 96, 124, 168), fill=(40, 45, 58))
    d_op.rectangle((86, 92, 106, 102), fill=(215, 170, 58))
    img_op.save(opaco_in)
    m_op = tmp_path / "m_op.png"
    subprocess.run(
        [py, str(DELIGHT_PATH), "--imagem", str(opaco_in), "--saida-metallic", str(m_op)],
        capture_output=True,
        text=True,
        check=True,
    )
    with Image.open(m_op) as mm_op:
        assert mm_op.getpixel((60, 50)) == 0
        assert mm_op.getpixel((65, 50)) == 0
        assert mm_op.getpixel((132, 120)) == 0
        assert mm_op.getpixel((96, 97)) > 180


# ------------------------------------------------------------------ BiRefNet fallback


def test_i23d_criar_sessao_rembg_fallback_offline_para_u2net(monkeypatch):
    mod = _carregar_modulo("i23d_rembg_test", I23D_PATH)
    chamadas: list[str] = []

    def fake_new_session(model_name: str = "u2net"):
        chamadas.append(model_name)
        if model_name == "birefnet-general":
            raise ConnectionError("offline")
        return f"sessao:{model_name}"

    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=fake_new_session))
    sessao, usado, fallback = mod._criar_sessao_rembg("birefnet-general")
    assert sessao == "sessao:u2net"
    assert usado == "u2net"
    assert fallback is True
    assert chamadas == ["birefnet-general", "u2net"]

    # Quando o modelo solicitado funciona, nao ativa fallback.
    def fake_ok(model_name: str = "u2net"):
        return f"sessao:{model_name}"

    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=fake_ok))
    sessao2, usado2, fallback2 = mod._criar_sessao_rembg("birefnet-general")
    assert sessao2 == "sessao:birefnet-general"
    assert usado2 == "birefnet-general"
    assert fallback2 is False

    # Nome de modelo inexistente propaga ValueError em vez de mascarar erro.
    def fake_unknown(model_name: str = "u2net"):
        raise ValueError(f"No session class found for model '{model_name}'")

    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=fake_unknown))
    with pytest.raises(ValueError):
        mod._criar_sessao_rembg("modelo_desconhecido")


# ------------------------------------------------------------------ concept_infer img2img


def test_concept_infer_controlnet_img2img_cpu_mock(monkeypatch, tmp_path):
    mod = _carregar_modulo("concept_infer_img2img_test", CONCEPT_INFER_PATH)

    init_img = tmp_path / "init.png"
    pose_img = tmp_path / "pose.png"
    Image.new("RGBA", (64, 64), (180, 120, 80, 255)).save(init_img)
    Image.new("RGB", (64, 64), (0, 0, 0)).save(pose_img)
    saida = tmp_path / "repose.png"
    res_json = tmp_path / "repose.json"
    capturado: dict = {}

    class _FakeVae:
        def to(self, dtype=None):
            return None

        def decode(self, z, *a, **kw):
            return [z]

    class _FakeTok:
        eos_token_id = 2

        def __call__(self, txt, truncation=False, add_special_tokens=True):
            return {"input_ids": [1, 2, 3]}

        def decode(self, ids, skip_special_tokens=True):
            return "hero"

    class _FakePipe:
        def __init__(self):
            self.tokenizer = _FakeTok()
            self.vae = _FakeVae()
            self.unet = SimpleNamespace(config=SimpleNamespace(_name_or_path="snap/sd15"))

        def set_progress_bar_config(self, disable=True):
            return None

        def enable_attention_slicing(self):
            return None

        def enable_vae_slicing(self):
            return None

        def enable_model_cpu_offload(self):
            return None

        def to(self, device):
            return None

        def __call__(self, **kwargs):
            capturado["call_kwargs"] = kwargs
            return SimpleNamespace(images=[Image.new("RGB", (64, 64), (150, 150, 150))])

    class _FakeCN:
        @classmethod
        def from_pretrained(cls, *a, **kw):
            return "cn"

    class _FakeCNImg2Img:
        @classmethod
        def from_pretrained(cls, *a, **kw):
            capturado["loaded_cls"] = "StableDiffusionControlNetImg2ImgPipeline"
            return _FakePipe()

    fake_torch = SimpleNamespace(
        float16="float16",
        float32="float32",
        cuda=SimpleNamespace(is_available=lambda: False),
        manual_seed=lambda s: None,
        Generator=lambda device=None: SimpleNamespace(manual_seed=lambda s: "gen"),
    )
    fake_diffusers = SimpleNamespace(
        StableDiffusionPipeline=_FakeCNImg2Img,
        ControlNetModel=_FakeCN,
        StableDiffusionControlNetImg2ImgPipeline=_FakeCNImg2Img,
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "diffusers", fake_diffusers)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "concept_infer.py",
            "--prompt",
            "knight",
            "--saida",
            str(saida),
            "--resultado",
            str(res_json),
            "--largura",
            "64",
            "--altura",
            "64",
            "--controlnet",
            "lllyasviel/control_v11p_sd15_openpose",
            "--pose-imagem",
            str(pose_img),
            "--init-imagem",
            str(init_img),
            "--strength",
            "0.45",
            "--device",
            "cpu",
        ],
    )
    assert mod.main() == 0
    dados = json.loads(res_json.read_text(encoding="utf-8"))
    assert dados["ok"] is True
    assert dados["modo"] == "controlnet_img2img"
    assert dados["strength"] == 0.45
    assert capturado["loaded_cls"] == "StableDiffusionControlNetImg2ImgPipeline"
    assert capturado["call_kwargs"]["strength"] == 0.45
    assert isinstance(capturado["call_kwargs"]["image"], Image.Image)
    assert isinstance(capturado["call_kwargs"]["control_image"], Image.Image)
