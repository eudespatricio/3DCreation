"""Testes comportamentais independentes para cutout de sombra, reuso de back RGBA e guarda de alfa no bake back."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from forge3d import config, post
from forge3d.providers import mesh as mesh_mod
from forge3d.providers import mesh_i23d

RAIZ = Path(__file__).resolve().parents[1]
TOOLS_DIR = RAIZ / "tools"
BLENDER_DIR = RAIZ / "blender"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import pose_guard  # noqa: E402


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _salvar_estudio_png(
    destino: Path,
    size: tuple[int, int],
    caixas: list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]],
    *,
    bg: tuple[int, int, int, int] = (190, 190, 190, 255),
    mode: str = "RGBA",
) -> Path:
    im = Image.new("RGBA", size, bg)
    draw = ImageDraw.Draw(im)
    for (x0, y0, x1, y1), cor in caixas:
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=cor)
    (im.convert(mode) if mode != "RGBA" else im).save(destino, format="PNG")
    return destino


def _bbox_opaco(img: Image.Image, limiar: int = 160) -> tuple[int, int, int, int] | None:
    mask = img.convert("RGBA").getchannel("A").point(lambda a: 255 if a >= limiar else 0)
    return mask.getbbox()


def _mock_rembg_crop(pred: Any) -> types.SimpleNamespace:
    def _remove(rgba: Image.Image, session: Any = None) -> Image.Image:
        _ = session
        out = rgba.copy()
        px = out.load()
        assert px is not None
        for y in range(out.height):
            for x in range(out.width):
                r, g, b, _ = px[x, y]
                px[x, y] = (r, g, b, 255 if pred(x, y) else 0)
        return out

    return types.SimpleNamespace(new_session=lambda m, **kw: (m, kw), remove=_remove)


def _exigir_blender() -> str:
    try:
        ok, _ = post.preflight()
        blender = post.binario() if ok else None
    except Exception:
        blender = None
    if not blender:
        pytest.skip("Blender 5.2 nao disponivel neste ambiente")
    return blender


# ------------------------------------------------------------------ Contract A


@pytest.mark.parametrize("fast_studio_env", [None, "0"])
def test_contract_a_decompor_silhueta_exclui_sombra_piso_larga(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_studio_env: str | None
) -> None:
    monkeypatch.delenv("FORGE3D_REMBG_MODELO", raising=False)
    if fast_studio_env is None:
        monkeypatch.delenv("FORGE3D_CUTOUT_FAST_STUDIO", raising=False)
    else:
        monkeypatch.setenv("FORGE3D_CUTOUT_FAST_STUDIO", fast_studio_env)

    # Estudio opaco (190,190,190): sombra neutra larga no piso (~10% altura) + sujeito vertical centralizado
    src_png = _salvar_estudio_png(
        tmp_path / "studio_com_sombra.png",
        (200, 240),
        [
            ((20, 198, 180, 222), (145, 145, 145, 255)),
            ((82, 20, 118, 200), (55, 105, 185, 255)),
        ],
        bg=(190, 190, 190, 255),
    )
    out_png = tmp_path / "cutout_sem_sombra.png"
    fake_rembg = _mock_rembg_crop(lambda x, y: 82 <= x < 118 and 20 <= y < 200)
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    res = pose_guard.decompor_silhueta_arma(src_png, out_png)
    assert res["ok"] is True
    assert res["bbox_guard_ativado"] is False
    assert res["fast_studio_fallback_rembg"] is False
    assert out_png.is_file()

    with Image.open(out_png) as out_im:
        bb = _bbox_opaco(out_im)
        assert bb is not None
        fg_w = bb[2] - bb[0]
        fg_h = bb[3] - bb[1]
        assert 28 <= fg_w <= 46, f"Largura inclui sombra do piso ({fg_w}px, bbox={bb})"
        assert fg_h >= 165
        assert fg_w < fg_h * 0.35


@pytest.mark.parametrize("fast_studio_env", [None, "0"])
def test_contract_a_bbox_guard_recupera_amputacao_severa_sem_sombra(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_studio_env: str | None
) -> None:
    monkeypatch.delenv("FORGE3D_REMBG_MODELO", raising=False)
    if fast_studio_env is None:
        monkeypatch.delenv("FORGE3D_CUTOUT_FAST_STUDIO", raising=False)
    else:
        monkeypatch.setenv("FORGE3D_CUTOUT_FAST_STUDIO", fast_studio_env)

    espada_png = _salvar_estudio_png(
        tmp_path / "espada_sem_sombra.png",
        (160, 220),
        [
            ((74, 22, 86, 154), (110, 128, 158, 255)),
            ((52, 152, 108, 166), (170, 130, 45, 255)),
            ((72, 166, 88, 200), (80, 45, 25, 255)),
        ],
        bg=(190, 190, 190, 255),
    )
    tira_png = _salvar_estudio_png(
        tmp_path / "tira_sem_sombra.png",
        (220, 140),
        [((24, 54, 196, 84), (70, 125, 175, 255))],
        bg=(190, 190, 190, 255),
    )

    monkeypatch.setitem(sys.modules, "rembg", _mock_rembg_crop(lambda _x, y: y >= 152))
    res_v = pose_guard.decompor_silhueta_arma(espada_png, tmp_path / "espada_out.png")
    assert res_v["ok"] is True
    assert res_v["bbox_guard_ativado"] is True
    with Image.open(tmp_path / "espada_out.png") as out_v:
        bb_v = _bbox_opaco(out_v)
        assert bb_v is not None and (bb_v[3] - bb_v[1]) >= 140

    monkeypatch.setitem(sys.modules, "rembg", _mock_rembg_crop(lambda x, _y: 88 <= x < 132))
    res_w = pose_guard.decompor_silhueta_arma(tira_png, tmp_path / "tira_out.png")
    assert res_w["ok"] is True
    assert res_w["bbox_guard_ativado"] is True
    with Image.open(tmp_path / "tira_out.png") as out_w:
        bb_w = _bbox_opaco(out_w)
        assert bb_w is not None and (bb_w[2] - bb_w[0]) >= 140


# ------------------------------------------------------------------ Contract B


def _preparar_stubs_i23d(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modelo: str = "triposr"
) -> tuple[Path, list[list[str]]]:
    pg_stub = tmp_path / "pose_guard_stub.py"
    pg_stub.write_text("# stub\n", encoding="utf-8")

    for target_mod in (mesh_mod, mesh_i23d._diag):
        monkeypatch.setattr(target_mod, "modelo_escolhido", lambda: modelo, raising=False)
        monkeypatch.setattr(target_mod, "script_pose_guard", lambda: pg_stub, raising=False)
        monkeypatch.setattr(target_mod, "_python_imagem", lambda: Path(sys.executable), raising=False)

    calls: list[list[str]] = []

    def _fake_subproc_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append([str(c) for c in cmd])
        if "--saida-png" in cmd:
            out_idx = cmd.index("--saida-png") + 1
            out_path = Path(cmd[out_idx])
            _salvar_estudio_png(
                out_path,
                (64, 64),
                [((16, 12, 48, 52), (60, 80, 140, 255))],
                bg=(0, 0, 0, 0),
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(mesh_i23d._diag, "subproc_run", _fake_subproc_run)
    return pg_stub, calls


@pytest.mark.parametrize(("modelo_nome", "delight_ativo"), [("triposr", False), ("trellis", True)])
def test_contract_b1_processar_vistas_reutiliza_input_back_rgba(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modelo_nome: str, delight_ativo: bool
) -> None:
    destino = tmp_path / f"raw_b1_{modelo_nome}"
    destino.mkdir()
    _, subproc_calls = _preparar_stubs_i23d(monkeypatch, tmp_path, modelo=modelo_nome)

    front_png = _salvar_estudio_png(
        destino / "concept_front.png", (64, 64), [((16, 12, 48, 52), (60, 80, 140, 255))]
    )
    back_png = _salvar_estudio_png(
        destino / "concept_back.png", (64, 64), [((16, 12, 48, 52), (160, 70, 55, 255))]
    )
    pre_back_rgba = _salvar_estudio_png(
        destino / "input_back_rgba.png",
        (64, 64),
        [((16, 12, 48, 52), (160, 70, 55, 255))],
        bg=(0, 0, 0, 0),
    )
    dl_stub = tmp_path / "dl_stub.py"
    dl_stub.write_text("# stub\n", encoding="utf-8")

    vistas: dict[str, str] = {"front": str(front_png), "back": str(back_png)}
    modelo: dict[str, Any] = {}
    arquivos: list[Path] = [front_png, back_png]

    mesh_i23d._processar_vistas_i23d(
        vistas, modelo, arquivos, destino, "", delight_ativo, dl_stub, lambda *_a: {}, {}
    )

    assert modelo["vistas_ortograficas"]["back"] == str(pre_back_rgba)
    assert vistas["back"] == str(pre_back_rgba)
    assert pre_back_rgba in arquivos
    assert subproc_calls == []


@pytest.mark.parametrize("modo_pre_back", ["ausente", "opaco_rgba", "opaco_rgb"])
def test_contract_b2_processar_vistas_fallback_pose_guard_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modo_pre_back: str
) -> None:
    destino = tmp_path / f"raw_b2_{modo_pre_back}"
    destino.mkdir()
    pg_stub, subproc_calls = _preparar_stubs_i23d(monkeypatch, tmp_path)

    front_png = _salvar_estudio_png(
        destino / "concept_front.png", (64, 64), [((16, 12, 48, 52), (60, 80, 140, 255))]
    )
    back_png = _salvar_estudio_png(
        destino / "concept_back.png", (64, 64), [((16, 12, 48, 52), (160, 70, 55, 255))]
    )
    pre_back = destino / "input_back_rgba.png"
    if modo_pre_back == "opaco_rgba":
        _salvar_estudio_png(pre_back, (64, 64), [((16, 12, 48, 52), (160, 70, 55, 255))], mode="RGBA")
    elif modo_pre_back == "opaco_rgb":
        _salvar_estudio_png(pre_back, (64, 64), [((16, 12, 48, 52), (160, 70, 55, 255))], mode="RGB")

    vistas: dict[str, str] = {"front": str(front_png), "back": str(back_png)}
    modelo: dict[str, Any] = {}
    arquivos: list[Path] = [front_png, back_png]

    mesh_i23d._processar_vistas_i23d(
        vistas, modelo, arquivos, destino, "", False, destino / "dl_ausente.py", lambda *_a: {}, {}
    )

    assert len(subproc_calls) == 1
    cmd = subproc_calls[0]
    expected_rgba = destino / "concept_back_rgba.png"
    assert str(pg_stub) in cmd
    assert "--acao" in cmd and cmd[cmd.index("--acao") + 1] == "decompor"
    assert "--imagem" in cmd and cmd[cmd.index("--imagem") + 1] == str(back_png)
    assert "--saida-png" in cmd and cmd[cmd.index("--saida-png") + 1] == str(expected_rgba)
    assert modelo["vistas_ortograficas"]["back"] == str(expected_rgba)
    assert expected_rgba in arquivos
    assert pre_back not in arquivos


# ------------------------------------------------------------------ Contract C


_BLENDER_BACK_ALPHA_SCRIPT = """
import json, sys, bpy, bmesh
from array import array
from pathlib import Path

cfg = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
sys.path.insert(0, cfg["blender_dir"])
import bake_pbr_nativo_back as bnb_back
import postprocess


def _preparar_cena_cubo_bc(nome_prefix: str, path_bc: str, px: int = 128):
    postprocess.limpar_cena()
    bpy.ops.mesh.primitive_cube_add(size=1.6)
    obj = bpy.context.active_object
    obj.name = f"{nome_prefix}_mesh"

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.normal_update()
    uv_lay = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        ny = f.normal.y
        for lp in f.loops:
            co = lp.vert.co
            tx = max(0.0, min(1.0, (co.x + 0.8) / 1.6))
            tz = max(0.0, min(1.0, (co.z + 0.8) / 1.6))
            if ny > 0.5:
                lp[uv_lay].uv = (0.08 + tx * 0.34, 0.15 + tz * 0.70)
            elif ny < -0.5:
                lp[uv_lay].uv = (0.58 + tx * 0.34, 0.15 + tz * 0.70)
            else:
                lp[uv_lay].uv = (0.08 + tx * 0.84, 0.02 + tz * 0.08)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()

    img_bc = bpy.data.images.new(f"{nome_prefix}_bc", width=px, height=px, alpha=False)
    img_bc.colorspace_settings.name = "sRGB"
    img_bc.pixels.foreach_set(array("f", [40.0 / 255.0, 90.0 / 255.0, 210.0 / 255.0, 1.0] * (px * px)))
    img_bc.filepath_raw = path_bc
    img_bc.file_format = "PNG"
    img_bc.save()
    return obj, img_bc


out = {}

# Case C1a: RGBA totalmente opaco (alpha=255)
obj_c1a, img_c1a = _preparar_cena_cubo_bc("c1a", cfg["c1a_bc"])
px_antes_a = list(img_c1a.pixels)
bytes_antes_a = Path(cfg["c1a_bc"]).read_bytes()
res_c1a = bnb_back.aplicar_vista_traseira_pbr_nativo(
    bpy.context.scene, obj_c1a, img_c1a, cfg["c1a_bc"], 128, "c1a", cfg["back_opaque_rgba"]
)
px_depois_a = list(img_c1a.pixels)
bytes_depois_a = Path(cfg["c1a_bc"]).read_bytes()
out["c1a"] = {
    "res": res_c1a,
    "mem_diff": max(abs(a - b) for a, b in zip(px_antes_a, px_depois_a)),
    "disk_unchanged": bytes_antes_a == bytes_depois_a,
}

# Case C1b: RGB sem canal alpha
obj_c1b, img_c1b = _preparar_cena_cubo_bc("c1b", cfg["c1b_bc"])
px_antes_b = list(img_c1b.pixels)
bytes_antes_b = Path(cfg["c1b_bc"]).read_bytes()
res_c1b = bnb_back.aplicar_vista_traseira_pbr_nativo(
    bpy.context.scene, obj_c1b, img_c1b, cfg["c1b_bc"], 128, "c1b", cfg["back_opaque_rgb"]
)
px_depois_b = list(img_c1b.pixels)
bytes_depois_b = Path(cfg["c1b_bc"]).read_bytes()
out["c1b"] = {
    "res": res_c1b,
    "mem_diff": max(abs(a - b) for a, b in zip(px_antes_b, px_depois_b)),
    "disk_unchanged": bytes_antes_b == bytes_depois_b,
}

# Case C2: Cutout RGBA valido (alpha=0 fundo, alpha=255 sujeito)
obj_c2, img_c2 = _preparar_cena_cubo_bc("c2", cfg["c2_bc"])
bytes_antes_c2 = Path(cfg["c2_bc"]).read_bytes()
res_c2 = bnb_back.aplicar_vista_traseira_pbr_nativo(
    bpy.context.scene, obj_c2, img_c2, cfg["c2_bc"], 128, "c2", cfg["back_cutout_rgba"]
)
bytes_depois_c2 = Path(cfg["c2_bc"]).read_bytes()
out["c2"] = {"res": res_c2, "disk_changed": bytes_antes_c2 != bytes_depois_c2}

Path(cfg["out_json"]).write_text(json.dumps(out), encoding="utf-8")
"""


@pytest.fixture(scope="module")
def _blender_back_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    blender = _exigir_blender()
    work_dir = tmp_path_factory.mktemp("cutout_back_alpha_blender")

    back_opaque_rgba = _salvar_estudio_png(
        work_dir / "back_opaque_rgba.png",
        (128, 128),
        [((16, 16, 112, 112), (215, 65, 45, 255))],
        bg=(190, 190, 190, 255),
        mode="RGBA",
    )
    back_opaque_rgb = _salvar_estudio_png(
        work_dir / "back_opaque_rgb.png",
        (128, 128),
        [((16, 16, 112, 112), (215, 65, 45, 255))],
        bg=(190, 190, 190, 255),
        mode="RGB",
    )
    back_cutout_rgba = _salvar_estudio_png(
        work_dir / "back_cutout_rgba.png",
        (128, 128),
        [((16, 16, 112, 112), (215, 65, 45, 255))],
        bg=(0, 0, 0, 0),
        mode="RGBA",
    )

    c1a_bc = work_dir / "c1a_baseColor.png"
    c1b_bc = work_dir / "c1b_baseColor.png"
    c2_bc = work_dir / "c2_baseColor.png"
    out_json = work_dir / "blender_back_report.json"
    cfg_path = work_dir / "cfg.json"
    script_path = work_dir / "run_back_alpha.py"

    cfg_path.write_text(
        json.dumps(
            {
                "blender_dir": str(BLENDER_DIR),
                "c1a_bc": str(c1a_bc),
                "c1b_bc": str(c1b_bc),
                "c2_bc": str(c2_bc),
                "back_opaque_rgba": str(back_opaque_rgba),
                "back_opaque_rgb": str(back_opaque_rgb),
                "back_cutout_rgba": str(back_cutout_rgba),
                "out_json": str(out_json),
            }
        ),
        encoding="utf-8",
    )
    script_path.write_text(_BLENDER_BACK_ALPHA_SCRIPT, encoding="utf-8")

    proc = subprocess.run(
        [
            blender,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            str(cfg_path),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, f"Blender falhou ({proc.returncode}):\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    report = json.loads(out_json.read_text(encoding="utf-8"))
    report["c2_bc"] = c2_bc
    return report


@pytest.mark.blender
def test_contract_c1_blender_rejeita_back_opaca_sem_alterar_basecolor(
    _blender_back_bundle: dict[str, Any],
) -> None:
    for chave in ("c1a", "c1b"):
        caso = _blender_back_bundle[chave]
        assert caso["res"] == {"vista_back_aplicada": False, "motivo": "sem_alpha_cutout"}
        assert caso["mem_diff"] == 0.0
        assert caso["disk_unchanged"] is True


@pytest.mark.blender
def test_contract_c2_blender_aceita_back_cutout_e_preserva_frente(
    _blender_back_bundle: dict[str, Any],
) -> None:
    assert _blender_back_bundle["c2"]["disk_changed"] is True
    res = _blender_back_bundle["c2"]["res"]
    assert res["vista_back_aplicada"] is True
    assert int(res["pixels_mesclados"]) > 0

    path_bc: Path = _blender_back_bundle["c2_bc"]
    assert path_bc.is_file()
    with Image.open(path_bc) as im_bc:
        rgb = im_bc.convert("RGB")
        w, h = rgb.size

        # Regiao UV frontal (+Y): u in [0.18, 0.32], v in [0.35, 0.65] -> intacta em azul (40, 90, 210)
        front_deltas = []
        for y in range(int(h * 0.35), int(h * 0.65)):
            for x in range(int(w * 0.18), int(w * 0.32)):
                r, g, b = rgb.getpixel((x, y))
                front_deltas.append(max(abs(r - 40), abs(g - 90), abs(b - 210)))
        assert max(front_deltas) < 5, f"Pixels frontais alterados: max_delta={max(front_deltas)}"

        # Regiao UV traseira (-Y): u in [0.68, 0.82], v in [0.35, 0.65] -> atualizada para vermelho/ambar
        back_rb_diffs = []
        for y in range(int(h * 0.35), int(h * 0.65)):
            for x in range(int(w * 0.68), int(w * 0.82)):
                r, _g, b = rgb.getpixel((x, y))
                back_rb_diffs.append(r - b)
        assert (sum(back_rb_diffs) / float(len(back_rb_diffs))) > 20.0
