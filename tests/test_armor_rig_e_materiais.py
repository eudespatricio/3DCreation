"""Armor rig e materiais. """

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from forge3d import post, profiles, qc
from forge3d.errors import ForgeError
from forge3d.providers import mesh

# ------------------------------------------------------------------ Execucao Blender modular_armor.py


@pytest.mark.blender
@pytest.mark.mpfb
def test_blender_modular_armor_gera_peitoral_skinned_e_elmo_socket(tmp_path):
    if not _tem_mpfb2_clothes():
        pytest.fail("MPFB2 clothes nao instalados no ambiente")
    try:
        blender_bin = post.binario()
    except ForgeError:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")

    # 1. Testa Peitoral Skinned com DATA_TRANSFER
    dir_peitoral = tmp_path / "peitoral"
    dir_peitoral.mkdir()
    job_peitoral = {
        "saida": str(dir_peitoral),
        "parte": "peitoral",
        "origem": "male_casualsuit01",
        "esqueleto": "godot-humanoid@1",
        "limite_triangulos": 9000,
        "skinned": True,
    }
    jf_peitoral = dir_peitoral / "job.json"
    jf_peitoral.write_text(json.dumps(job_peitoral), encoding="utf-8")

    proc = subprocess.run(
        [blender_bin, "-b", "--python", "blender/modular_armor.py", "--", str(jf_peitoral)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"Blender peitoral falhou: {proc.stderr}"
    assert (dir_peitoral / "template_armor.glb").is_file()
    rel_p = json.loads((dir_peitoral / "relatorio.json").read_text(encoding="utf-8"))
    assert rel_p["ok"] is True
    assert rel_p["skinned"] is True
    assert rel_p["osso"] == "Chest"
    assert rel_p["esqueleto"] == "godot-humanoid@1"
    assert rel_p["triangulos"] <= 9000

    # 2. Testa Elmo Socket Rigido
    dir_elmo = tmp_path / "elmo"
    dir_elmo.mkdir()
    job_elmo = {
        "saida": str(dir_elmo),
        "parte": "elmo",
        "origem": "fedora01",
        "limite_triangulos": 5000,
        "skinned": False,
    }
    jf_elmo = dir_elmo / "job.json"
    jf_elmo.write_text(json.dumps(job_elmo), encoding="utf-8")

    proc_elmo = subprocess.run(
        [blender_bin, "-b", "--python", "blender/modular_armor.py", "--", str(jf_elmo)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc_elmo.returncode == 0, f"Blender elmo falhou: {proc_elmo.stderr}"
    assert (dir_elmo / "template_armor.glb").is_file()
    rel_e = json.loads((dir_elmo / "relatorio.json").read_text(encoding="utf-8"))
    assert rel_e["ok"] is True
    assert rel_e["skinned"] is False
    assert rel_e["osso"] == "Head"

    # 3. Regressao V4: nenhum nome de ativo MakeHuman vaza em materials ou images do GLB
    for glb_cand in (dir_peitoral / "template_armor.glb", dir_elmo / "template_armor.glb"):
        g_cand = qc.ler_glb(glb_cand)
        for mat_c in g_cand.get("materials", []):
            nm_m = str(mat_c.get("name") or "").lower()
            assert not nm_m.startswith("human."), f"V4: nome de material vazou: {nm_m}"
            assert "casualsuit" not in nm_m and "fedora" not in nm_m, f"V4: origem vazou: {nm_m}"
            assert mat_c.get("alphaMode") != "BLEND", f"V4: alphaMode BLEND indevido em {nm_m}"
        for img_c in g_cand.get("images", []):
            nm_i = str(img_c.get("name") or "").lower()
            assert "casualsuit" not in nm_i, f"V4: imagem interna vazou: {nm_i}"


def _tem_mpfb2_clothes() -> bool:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    cfg_root = Path(xdg) if xdg else (Path.home() / ".config")
    base = cfg_root / "blender" / "5.2" / "extensions"
    return base.is_dir() and any(base.glob("**/mpfb/data/clothes/shoes01/shoes01.mhclo"))


def test_custo_preflight_e_licenca_rotas_cpu(monkeypatch):
    """Modular armor (incl. escudo) e extrude_2d nao exigem GPU VRAM; template sem origem exige."""
    monkeypatch.setattr("forge3d.post.binario", lambda: "/usr/bin/blender")
    prov = mesh.MeshProvider()
    perfil = profiles.carregar("godot4")

    item_escudo = {
        "id": "set.teste.escudo.01",
        "tipo": "prop_equipavel",
        "rota": "mesh",
        "parte": "escudo",
        "altura_metros": 0.85,
        "prompt": "escudo templario prateado",
        "seed": 11,
    }
    assert mesh._usar_modular_armor(item_escudo) is True
    assert mesh._usar_modular_armor({**item_escudo, "extrudir_2d": True}) is False

    c_armor = prov.custo(item_escudo, perfil)
    assert c_armor["vram_mb"] == 0
    ok_a, _ = prov.preflight_item(item_escudo)
    assert ok_a is True

    item_extrude = {
        "id": "prop.espada.01",
        "tipo": "prop_equipavel",
        "rota": "mesh",
        "parte": "arma",
        "extrudir_2d": True,
        "altura_metros": 1.1,
        "prompt": "espada longa de aco",
        "seed": 12,
    }
    c_ext = prov.custo(item_extrude, perfil)
    assert c_ext["vram_mb"] == 0

    item_hum = {
        "id": "char.heroi.01",
        "tipo": "personagem_humanoide",
        "rota": "mesh",
        "altura_metros": 1.75,
        "prompt": "guerreiro medieval em A-pose",
        "seed": 13,
    }
    c_hum = prov.custo(item_hum, perfil)
    assert 3500 <= c_hum["vram_mb"] <= 4000


def test_r15_mapeamento_e_mhclo_aninhado_e_estilo(tmp_path):
    """r15@1 usa ossos R15, _encontrar_mhclo resolve URIs aninhadas e estilo parseia prompt/paleta/cor."""
    import importlib.util

    spec_mod = importlib.util.spec_from_file_location(
        "modular_armor_mod",
        Path(__file__).resolve().parent.parent / "blender" / "modular_armor.py",
    )
    assert spec_mod and spec_mod.loader
    import sys
    import types

    fake_bpy = types.ModuleType("bpy")
    fake_bmesh = types.ModuleType("bmesh")
    fake_mu = types.ModuleType("mathutils")
    fake_mu.Matrix = object
    fake_mu.Quaternion = object
    fake_mu.Vector = object
    sys_backup = {k: sys.modules.get(k) for k in ("bpy", "bmesh", "mathutils")}
    sys.modules["bpy"] = fake_bpy
    sys.modules["bmesh"] = fake_bmesh
    sys.modules["mathutils"] = fake_mu
    try:
        mod = importlib.util.module_from_spec(spec_mod)
        spec_mod.loader.exec_module(mod)
    finally:
        for k, v in sys_backup.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    assert mod._osso_socket("peitoral", "r15@1") == "UpperTorso"
    assert mod._osso_socket("calcas", "r15@1") == "LowerTorso"
    assert mod._osso_socket("elmo", "r15@1") == "Head"
    assert mod._osso_socket("escudo", "r15@1") == "LeftHand"
    assert mod._osso_socket("luvas", "r15@1") == "RightHand"
    assert mod._osso_socket("botas", "r15@1") == "RightFoot"
    assert mod._osso_socket("ombreiras", "r15@1") == "LeftUpperArm"

    clothes_dir = tmp_path / "clothes" / "cavaleiro" / "elmo01"
    clothes_dir.mkdir(parents=True)
    mhclo_alvo = clothes_dir / "elmo01.mhclo"
    mhclo_alvo.write_text("name elmo01\n", encoding="utf-8")

    ant_env = os.environ.get("FORGE3D_MPFB_ASSETS")
    os.environ["FORGE3D_MPFB_ASSETS"] = str(tmp_path)
    try:
        achado = mod._encontrar_mhclo("makehuman://clothes/cavaleiro/elmo01", subpasta="clothes")
        assert Path(achado).resolve() == mhclo_alvo.resolve()
    finally:
        if ant_env is None:
            os.environ.pop("FORGE3D_MPFB_ASSETS", None)
        else:
            os.environ["FORGE3D_MPFB_ASSETS"] = ant_env

    estilo = mod._resolver_estilo_visual(
        {
            "parte": "peitoral",
            "prompt": "armadura de esmeralda e ouro polido",
            "paleta": ["#198f57", "#d9ad3d"],
        }
    )
    assert estilo["tint"] is not None and estilo["tint"][1] > estilo["tint"][0]
    assert estilo["metallic"] >= 0.8
    assert estilo["roughness"] < 0.35


def test_extrude_orientacao_espada_invertida():
    """Espada desenhada de ponta-cabeca e virada 180 graus quando pivot == 'empunhadura'."""
    import importlib.util
    import sys
    import types

    spec_mod = importlib.util.spec_from_file_location(
        "extrude_2d_mod",
        Path(__file__).resolve().parent.parent / "blender" / "extrude_2d.py",
    )
    assert spec_mod and spec_mod.loader
    sys_backup = {k: sys.modules.get(k) for k in ("bpy", "bmesh")}
    sys.modules["bpy"] = types.ModuleType("bpy")
    sys.modules["bmesh"] = types.ModuleType("bmesh")
    try:
        mod = importlib.util.module_from_spec(spec_mod)
        spec_mod.loader.exec_module(mod)
    finally:
        for k, v in sys_backup.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    # Espada de ponta-cabeca: ponta fina em z=0, lamina alargando ate z=0.70, guarda em z=0.72..0.80, cabo z=0.80..1.0
    espada_invertida = [
        (0.0, 0.0),
        (0.06, 0.25),
        (0.08, 0.70),
        (0.24, 0.72),
        (0.24, 0.79),
        (0.04, 0.80),
        (0.04, 1.00),
        (-0.04, 1.00),
        (-0.04, 0.80),
        (-0.24, 0.79),
        (-0.24, 0.72),
        (-0.08, 0.70),
        (-0.06, 0.25),
    ]
    pts_corrigidos, rot, _ = mod._orientar_arma_para_empunhadura(espada_invertida, "arma", "empunhadura")
    assert rot == 180
    assert mod._largura_na_altura(pts_corrigidos, 0.97) < mod._largura_na_altura(pts_corrigidos, 0.25)

    # Machado normal (cabo uniforme embaixo, lamina em cima) NAO deve ser invertido
    machado_em_pe = [
        (-0.03, 0.0),
        (0.03, 0.0),
        (0.03, 0.65),
        (0.22, 0.70),
        (0.24, 0.95),
        (0.03, 1.00),
        (-0.03, 1.00),
        (-0.03, 0.65),
    ]
    _, rot_ax, _ = mod._orientar_arma_para_empunhadura(machado_em_pe, "arma", "empunhadura")
    assert rot_ax == 0


def test_delight_bronze_e_gunmetal():
    """delight._mapas_pbr_pil reconhece bronze/cobre e gunmetal escuro com contraste sem quebrar couro."""
    import importlib.util

    from PIL import Image, ImageDraw

    spec_mod = importlib.util.spec_from_file_location(
        "delight_mod",
        Path(__file__).resolve().parent.parent / "tools" / "delight.py",
    )
    assert spec_mod and spec_mod.loader
    mod = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(mod)

    # Bronze com realce especular sobre fundo transparente (contraste >= 18)
    im_bronze = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d_b = ImageDraw.Draw(im_bronze)
    d_b.rectangle([(8, 8), (56, 56)], fill=(195, 118, 56, 255))
    d_b.rectangle([(24, 24), (40, 40)], fill=(245, 195, 130, 255))
    met_b, _ = mod._mapas_pbr_pil(im_bronze)
    assert met_b.getpixel((23, 32)) >= 200

    # Gunmetal escuro com realce sobre fundo transparente
    im_gun = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d_g = ImageDraw.Draw(im_gun)
    d_g.rectangle([(8, 8), (56, 56)], fill=(66, 70, 76, 255))
    d_g.rectangle([(26, 26), (38, 38)], fill=(125, 130, 138, 255))
    met_g, _ = mod._mapas_pbr_pil(im_gun)
    assert met_g.getpixel((25, 32)) >= 190


@pytest.mark.blender
def test_autorig_composicao_quaternions_multiplos_eixos():
    """aplicar_animacoes_multi compoe rotacoes no mesmo osso e frame sem sobrescrever eixo anterior."""
    script = """
import bpy, math, sys
from mathutils import Quaternion
sys.path.insert(0, ".")
from blender import autorig
bpy.ops.wm.read_factory_settings(use_empty=True)
arm = bpy.data.armatures.new("a")
rig = bpy.data.objects.new("rig", arm)
bpy.context.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
b = arm.edit_bones.new("UpperArm.L")
b.head = (0, 0, 1)
b.tail = (0.3, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
clipes = [{
    "nome": "slash",
    "duracao_s": 0.5,
    "fps": 24,
    "ossos": ["UpperArm.L"],
    "chaves": [{
        "frame": 1,
        "poses": [
            {"osso": "UpperArm.L", "eixo": "X", "graus": 30.0},
            {"osso": "UpperArm.L", "eixo": "Z", "graus": 45.0},
        ],
    }],
}]
autorig.aplicar_animacoes_multi(rig, clipes)
qx = Quaternion((1, 0, 0), math.radians(30.0))
qz = Quaternion((0, 0, 1), math.radians(45.0))
esperado = qx @ qz
acao = bpy.data.actions["slash"]
bpy.context.scene.frame_set(1)
rig.animation_data.action = acao
bpy.context.view_layer.update()
obtido = rig.pose.bones["UpperArm.L"].rotation_quaternion
dot = abs(obtido.dot(esperado))
assert dot > 0.9999, f"dot={dot}, obtido={obtido}, esperado={esperado}"
print("QUAT_COMPOSE_OK")
"""
    proc = subprocess.run(
        ["blender", "-b", "--python-expr", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0 and "QUAT_COMPOSE_OK" in proc.stdout, proc.stderr + proc.stdout
