"""Testes independentes Onda 2 / Fase 1 MoCap (I7 licenca, solver swing-twist, I6 lock GPU, I1/D33, doctor e MediaPipe real)."""

from __future__ import annotations

import ast, importlib.util, inspect, json, math, multiprocessing as mp_proc, os, subprocess  # noqa: E401
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import jsonschema, pytest  # noqa: E401

from forge3d import config, doctor, locks, motion_clip, paths, providers
from forge3d.canonical import sha256_arquivo
from forge3d.cli.main import main
from forge3d.errors import ForgeError

RAIZ = Path(__file__).resolve().parents[1]
SCHEMAS_DIR, EXEMPLOS_DIR = RAIZ / "schemas", RAIZ / "examples"
EXTRATORES_BLOQUEADOS_CONTRATO: tuple[str, ...] = (
    "rtmw3d", "rtmpose3d", "cocktail14", "human3.6m", "smpl", "smplx", "smpl-x", "gvhmr", "wham",
)


@pytest.fixture(autouse=True)
def _isolar_forge3d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE3D_HOME", str(tmp_path / "forge_home"))
    monkeypatch.setenv("FORGE3D_CONFIG", str(tmp_path / "forge_cfg"))
    config.adicionar(tmp_path)


def _cli(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    try:
        rc = int(main(argv))
    except SystemExit as exc:
        rc = int(exc.code) if isinstance(exc.code, int) else 2
    out, err = capsys.readouterr()
    return rc, out, err


class _PontoMP:
    """Landmark 3D compativel com atributos MediaPipe (.x/.y/.z/.visibility), sequencia (x,y,z) e dict."""

    def __init__(self, x: float, y: float, z: float, visibility: float = 0.99) -> None:
        self.x, self.y, self.z = float(x), float(y), float(z)
        self.visibility = self.presence = float(visibility)

    def __len__(self) -> int: return 3  # noqa: E704
    def __iter__(self): return iter((self.x, self.y, self.z))  # noqa: E704
    def __getitem__(self, item: int | slice | str) -> Any: return getattr(self, item) if isinstance(item, str) else (self.x, self.y, self.z)[item]  # noqa: E704
    def get(self, chave: str, padrao: Any = None) -> Any: return getattr(self, chave, padrao)  # noqa: E704


def _mp(xc: float, yc: float, zc: float) -> _PontoMP:
    return _PontoMP(-xc, -zc, -yc, 0.99)


def _construir_landmarks_33(
    *, abducao_braco_graus: float = 45.0, flexao_cotovelo_graus: float = 0.0, flexao_joelho_graus: float = 0.0
) -> list[_PontoMP]:
    pts: list[_PontoMP] = [_PontoMP(0.0, 0.0, 0.0) for _ in range(33)]
    pts[0], pts[7], pts[8] = _mp(0.0, 0.09, 0.68), _mp(-0.07, 0.0, 0.68), _mp(0.07, 0.0, 0.68)
    pts[9], pts[10] = _mp(-0.03, 0.07, 0.64), _mp(0.03, 0.07, 0.64)
    for idx, xc in ((1, -0.02), (2, -0.035), (3, -0.05), (4, 0.02), (5, 0.035), (6, 0.05)):
        pts[idx] = _mp(xc, 0.07, 0.70)
    rad_abd, rad_elb, rad_kn = map(math.radians, (abducao_braco_graus, flexao_cotovelo_graus, flexao_joelho_graus))
    for sgn, i_sh, i_el, i_wr, i_pk, i_ix, i_th in ((-1.0, 11, 13, 15, 17, 19, 21), (1.0, 12, 14, 16, 18, 20, 22)):
        sh, u_dir = (sgn * 0.18, 0.0, 0.48), (sgn * math.sin(rad_abd), 0.0, -math.cos(rad_abd))
        el = (sh[0] + 0.28 * u_dir[0], 0.0, sh[2] + 0.28 * u_dir[2])
        f_dir = (u_dir[0] * math.cos(rad_elb), math.sin(rad_elb), u_dir[2] * math.cos(rad_elb))
        wr = (el[0] + 0.25 * f_dir[0], el[1] + 0.25 * f_dir[1], el[2] + 0.25 * f_dir[2])
        tip = (wr[0] + 0.09 * f_dir[0], wr[1] + 0.09 * f_dir[1], wr[2] + 0.09 * f_dir[2])
        pts[i_sh], pts[i_el], pts[i_wr] = _mp(*sh), _mp(*el), _mp(*wr)
        pts[i_pk], pts[i_ix] = _mp(tip[0], tip[1] - 0.015, tip[2]), _mp(tip[0], tip[1] + 0.015, tip[2])
        pts[i_th] = _mp(wr[0] + 0.045 * f_dir[0], wr[1] + 0.03, wr[2])
    for sgn, i_hp, i_kn, i_an, i_hl, i_ft in ((-1.0, 23, 25, 27, 29, 31), (1.0, 24, 26, 28, 30, 32)):
        hp, kn = (sgn * 0.10, 0.0, 0.0), (sgn * 0.10, 0.0, -0.42)
        an = (kn[0], 0.42 * math.sin(rad_kn), kn[2] - 0.42 * math.cos(rad_kn))
        pts[i_hp], pts[i_kn], pts[i_an] = _mp(*hp), _mp(*kn), _mp(*an)
        pts[i_hl], pts[i_ft] = _mp(an[0], an[1] - 0.04, an[2] - 0.04), _mp(an[0], an[1] + 0.14, an[2] - 0.04)
    return pts


def _extrair_mapa_rotacoes(retorno: Any) -> dict[str, list[float]]:
    alvo = retorno[0] if isinstance(retorno, tuple) else retorno
    if isinstance(alvo, Mapping) and isinstance(alvo.get("rotacoes_quat_wxyz"), Mapping):
        alvo = alvo["rotacoes_quat_wxyz"]
    assert isinstance(alvo, Mapping), f"retorno inesperado do solver: {type(retorno)!r}"
    return {str(k): [float(c) for c in v] for k, v in alvo.items()}


def _aplicar_quat_vetor(q: Sequence[float], v: Sequence[float]) -> tuple[float, float, float]:
    m = motion_clip.quat_to_mat3(q)
    return tuple(sum(m[r][c] * float(v[c]) for c in range(3)) for r in range(3))  # type: ignore[return-value]


def _angulo_dobradica_assinado(q_raw: Sequence[float], eixo_h: Sequence[float]) -> float:
    w, x, y, z = motion_clip.quat_norm(q_raw)
    if w < 0.0:
        w, x, y, z = -w, -x, -y, -z
    return 2.0 * math.atan2(x * float(eixo_h[0]) + y * float(eixo_h[1]) + z * float(eixo_h[2]), w)


def _clip_sintetico_minimo(origem_sha: str = "a" * 64, device_usado: str = "cpu") -> dict[str, Any]:
    ossos = ["quadril", "perna_e", "canela_e", "perna_d", "canela_d"]
    r0 = {o: [1.0, 0.0, 0.0, 0.0] for o in ossos}
    r1 = {**r0, "perna_e": [0.9914449, 0.1305262, 0.0, 0.0], "canela_e": [0.9659258, -0.258819, 0.0, 0.0]}
    f0 = {"t_s": 0.0, "rotacoes_quat_wxyz": r0, "deslocamento_raiz_m": [0.0, 0.0, 0.0], "confianca": 0.95, "contato_pe": {"e": True, "d": True}}
    f1 = {"t_s": 0.25, "rotacoes_quat_wxyz": r1, "deslocamento_raiz_m": [0.0, 0.0, 0.01], "confianca": 0.95, "contato_pe": {"e": False, "d": True}}
    lic = {"modelo": f"MediaPipe Pose Landmarker (Apache-2.0, {device_usado})", "uso_comercial": True, "notice": "Apache-2.0"}
    return {
        "schema": "forge3d/motion_clip@1", "nome": "clip_spy", "pose_rest_referencia": "apose_45", "fps": 24.0, "duracao_s": 0.25,
        "espaco_coordenadas": {"up": "+Z", "frente": "+Y", "direita": "+X", "mao": "right"}, "loop": False, "in_place": True,
        "ossos_semanticos": ossos, "frames": [f0, f1], "confianca": {"media": 0.95, "minima": 0.90},
        "proveniencia": {"origem_sha256": f"sha256:{origem_sha}", "extrator": "mediapipe_pose_landmarker@1", "licenca": lic},
    }


def _segurar_flock_processo(arq_lock: str, pronto_ev: Any, liberar_ev: Any) -> None:
    import fcntl

    Path(arq_lock).parent.mkdir(parents=True, exist_ok=True)
    with open(arq_lock, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"pid": os.getpid(), "run_id": "holder-externo"}))
        fh.flush()
        pronto_ev.set()
        liberar_ev.wait(timeout=15.0)
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def test_i7_licenca_allowlist_e_recusa_extratores_bloqueados(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from forge3d.providers import mocap

    assert "mediapipe_pose" in providers.LICENCAS
    lic_mp = providers.LICENCAS["mediapipe_pose"]
    assert lic_mp["uso_comercial"] is True and "apache" in (lic_mp["modelo"] + " " + lic_mp["notice"]).lower()
    assert "mediapipe" in mocap.EXTRATORES_SUPORTADOS
    assert mocap.validar_extrator_permitido("mediapipe") == "mediapipe" and mocap.validar_extrator_permitido("  MediaPipe ") == "mediapipe"
    dummy_mp4, out_clip = tmp_path / "amostra.mp4", tmp_path / "bloqueado.motion.json"
    dummy_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
    for ext in EXTRATORES_BLOQUEADOS_CONTRATO:
        for variante in (ext, ext.upper()):
            with pytest.raises(ForgeError) as exc_val:
                mocap.validar_extrator_permitido(variante)
            assert exc_val.value.codigo == "FORGE-E-LICENCA" and exc_val.value.exit_code == 5
        try:
            ok_pf, det_pf = mocap.preflight(ext)
            assert ok_pf is False and det_pf.strip() != ""
        except ForgeError as exc_pf:
            assert exc_pf.codigo == "FORGE-E-LICENCA" and exc_pf.exit_code == 5
        with pytest.raises(ForgeError) as exc_cap:
            mocap.capturar_video(dummy_mp4, out_clip, extrator=ext)
        assert exc_cap.value.codigo == "FORGE-E-LICENCA" and exc_cap.value.exit_code == 5 and not out_clip.exists()
        rc, out, _err = _cli(["capture-anim", str(dummy_mp4), "--extrator", ext, "--out", str(out_clip), "--json"], capsys)
        assert rc == 5, f"CLI capture-anim --extrator {ext} retornou {rc}, esperado 5; stdout={out!r}"
        rel = json.loads(out)
        assert rel["exit"] == 5 and rel["erro"]["codigo"] == "FORGE-E-LICENCA" and not out_clip.exists()
    with pytest.raises(ForgeError) as exc_desc:
        mocap.validar_extrator_permitido("extrator_desconhecido_xyz")
    assert exc_desc.value.codigo == "FORGE-E-SPEC" and exc_desc.value.exit_code == 2
    with pytest.raises(ForgeError) as exc_mnt:
        mocap.capturar_video("/mnt/c/Users/video.mp4", out_clip, extrator="mediapipe")
    assert exc_mnt.value.codigo == "FORGE-E-PATH" and exc_mnt.value.exit_code == 2


def _carregar_modulo_infer() -> Any:
    arq = RAIZ / "tools" / "mocap_extract_infer.py"
    assert arq.is_file(), f"script ausente: {arq}"
    spec_mod = importlib.util.spec_from_file_location("mocap_extract_infer_test", arq)
    assert spec_mod is not None and spec_mod.loader is not None
    mod = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(mod)
    return mod


def _invocar_solver(fn: Any, pontos: list[_PontoMP], pose_rest: str | None = None) -> dict[str, list[float]]:
    params = inspect.signature(fn).parameters
    kw = {k: pose_rest for k in ("pose_rest", "pose_rest_referencia") if pose_rest is not None and k in params}
    return _extrair_mapa_rotacoes(fn(pontos, **kw))


def test_solver_swing_twist_neutro_e_clamps_dobradica() -> None:
    try:
        mod = _carregar_modulo_infer()
    except ModuleNotFoundError as exc:
        if exc.name not in {"numpy", "cv2", "mediapipe"}:
            raise
        from forge3d.providers import mocap

        py_venv = mocap.venv_python()
        assert py_venv is not None and py_venv.is_file(), "venv mocap ausente para testar solver com numpy"
        cmd_py = (
            "import sys; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); "
            "from tests.test_mocap_fase1_capture import _executar_assercoes_solver, _carregar_modulo_infer; "
            "_executar_assercoes_solver(_carregar_modulo_infer())"
        )
        proc = subprocess.run([str(py_venv), "-c", cmd_py], cwd=str(RAIZ), capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"falha solver em venv mocap:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
        return
    _executar_assercoes_solver(mod)


def _executar_assercoes_solver(mod: Any) -> None:
    assert hasattr(mod, "landmarks_para_rotacoes_canonicas"), "helper landmarks_para_rotacoes_canonicas ausente"
    fn = mod.landmarks_para_rotacoes_canonicas
    ossos_obrig = {"quadril", "braco_e", "antebraco_e", "braco_d", "antebraco_d", "perna_e", "canela_e", "perna_d", "canela_d"}
    rot_apose = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=45.0))
    rot_tpose = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=90.0))
    for rot_cand in (rot_apose, rot_tpose):
        assert ossos_obrig.issubset(rot_cand.keys())
        for osso, q in rot_cand.items():
            assert len(q) == 4 and all(math.isfinite(c) for c in q) and abs(math.sqrt(sum(c * c for c in q)) - 1.0) < 1e-4, f"{osso}: {q}"
    for osso_tp in ("quadril", "perna_e", "canela_e", "perna_d", "canela_d"):
        assert motion_clip.quat_angle_rad(rot_apose[osso_tp]) < 0.16 and motion_clip.quat_angle_rad(rot_tpose[osso_tp]) < 0.16
    ang_a = max(motion_clip.quat_angle_rad(rot_apose["braco_e"]), motion_clip.quat_angle_rad(rot_apose["braco_d"]))
    ang_t = max(motion_clip.quat_angle_rad(rot_tpose["braco_e"]), motion_clip.quat_angle_rad(rot_tpose["braco_d"]))
    pose_rest_solver, ang_neutro, ang_oposto, abd_ref, rot_neutra = (
        ("apose_45", ang_a, ang_t, 45.0, rot_apose) if ang_a <= ang_t else ("tpose", ang_t, ang_a, 90.0, rot_tpose)
    )
    assert ang_neutro < 0.16, f"pose neutra ({pose_rest_solver}) longe de identidade: {ang_neutro:.4f} rad"
    assert motion_clip.quat_angle_rad(rot_neutra["antebraco_e"]) < 0.16 and motion_clip.quat_angle_rad(rot_neutra["antebraco_d"]) < 0.16
    sig_params = inspect.signature(fn).parameters
    if "pose_rest" not in sig_params and "pose_rest_referencia" not in sig_params:
        assert 0.50 <= ang_oposto <= 1.05, f"solver nao respondeu a abducao 45->90: {ang_oposto:.4f} rad"
    v_rest_map = motion_clip.vetores_rest_canonicos(pose_rest_solver)
    rot_kn_hiper = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=abd_ref, flexao_joelho_graus=42.0), pose_rest=pose_rest_solver)
    rot_kn_nat = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=abd_ref, flexao_joelho_graus=-48.0), pose_rest=pose_rest_solver)
    for canela in ("canela_e", "canela_d"):
        ang_hiper, v_hiper = _angulo_dobradica_assinado(rot_kn_hiper[canela], (1.0, 0.0, 0.0)), _aplicar_quat_vetor(rot_kn_hiper[canela], v_rest_map[canela])
        assert ang_hiper <= 1e-6 and v_hiper[1] <= 1e-5, f"{canela} hiperestendeu para frente: ang={ang_hiper}, v={v_hiper}"
        ang_nat, v_nat = _angulo_dobradica_assinado(rot_kn_nat[canela], (1.0, 0.0, 0.0)), _aplicar_quat_vetor(rot_kn_nat[canela], v_rest_map[canela])
        assert ang_nat <= -0.45 and v_nat[1] <= -0.40, f"{canela} nao dobrou para tras: ang={ang_nat}, v={v_nat}"
    rot_el_hiper = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=abd_ref, flexao_cotovelo_graus=-42.0), pose_rest=pose_rest_solver)
    rot_el_nat = _invocar_solver(fn, _construir_landmarks_33(abducao_braco_graus=abd_ref, flexao_cotovelo_graus=48.0), pose_rest=pose_rest_solver)
    for antebraco in ("antebraco_e", "antebraco_d"):
        vr = v_rest_map[antebraco]
        hn = math.hypot(-vr[2], vr[0])
        eixo_el = (-vr[2] / hn, 0.0, vr[0] / hn)
        ang_hiper, v_hiper = _angulo_dobradica_assinado(rot_el_hiper[antebraco], eixo_el), _aplicar_quat_vetor(rot_el_hiper[antebraco], vr)
        assert ang_hiper >= -1e-6 and v_hiper[1] >= -1e-5, f"{antebraco} inverteu para tras: ang={ang_hiper}, v={v_hiper}"
        ang_nat, v_nat = _angulo_dobradica_assinado(rot_el_nat[antebraco], eixo_el), _aplicar_quat_vetor(rot_el_nat[antebraco], vr)
        assert ang_nat >= 0.45 and v_nat[1] >= 0.40, f"{antebraco} nao dobrou para frente: ang={ang_nat}, v={v_nat}"


def test_i6_gpu_lock_e_fallback_cpu_provider_mocap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forge3d.providers import mocap

    fake_venv, fake_cache = tmp_path / "fake_mocap_venv", tmp_path / "fake_mocap_cache"
    (fake_venv / "bin").mkdir(parents=True)
    fake_py = fake_venv / "bin" / "python"
    fake_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_py.chmod(0o755)
    fake_cache.mkdir(parents=True)
    (fake_cache / "pose_landmarker_full.task").write_bytes(b"FAKE_TASK_MODEL_BYTES")
    monkeypatch.setenv("FORGE3D_VENV_MOCAP", str(fake_venv))
    monkeypatch.setenv("FORGE3D_CACHE_MOCAP", str(fake_cache))
    video_mp4 = tmp_path / "clip.mp4"
    video_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom_conteudo")
    v_sha = sha256_arquivo(video_mp4).removeprefix("sha256:")
    lock_real = locks.lock_gpu
    estado_spy: dict[str, Any] = {"entradas_lock": 0, "dentro_do_lock": False, "chamadas_subproc": []}

    @contextmanager
    def _spy_lock_gpu(run_id: str, esperar: bool = True, timeout_s: int = 900):
        estado_spy["entradas_lock"] += 1
        with lock_real(run_id, esperar=esperar, timeout_s=timeout_s) as info:
            estado_spy["dentro_do_lock"] = True
            try:
                yield info
            finally:
                estado_spy["dentro_do_lock"] = False

    monkeypatch.setattr(locks, "lock_gpu", _spy_lock_gpu)
    if hasattr(mocap, "lock_gpu"):
        monkeypatch.setattr(mocap, "lock_gpu", _spy_lock_gpu)
    modo_falha = {"falhar_gpu": False, "sempre_falhar": False}

    def _fake_subproc_run(cmd: Sequence[str], *_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd_list = [str(c) for c in cmd]
        job_doc = json.loads(Path(cmd_list[cmd_list.index("--job") + 1]).read_text(encoding="utf-8")) if "--job" in cmd_list else {}
        dev_req = str(job_doc.get("device") or (cmd_list[cmd_list.index("--device") + 1] if "--device" in cmd_list else "auto"))
        estado_spy["chamadas_subproc"].append({"cmd": cmd_list, "device": dev_req, "lock_ativo": estado_spy["dentro_do_lock"]})
        if modo_falha["sempre_falhar"] or (modo_falha["falhar_gpu"] and dev_req == "gpu"):
            return subprocess.CompletedProcess(cmd_list, 1, stdout="", stderr="EGL/GPU delegate initialization failed")
        out_cand = job_doc.get("out") or job_doc.get("saida") or job_doc.get("saida_clip") or (cmd_list[cmd_list.index("--out") + 1] if "--out" in cmd_list else None)
        assert out_cand, f"saida ausente no job/cmd: {job_doc} / {cmd_list}"
        dev_efetivo = "cpu" if dev_req in ("cpu", "auto") else "gpu"
        Path(str(out_cand)).parent.mkdir(parents=True, exist_ok=True)
        Path(str(out_cand)).write_text(json.dumps(_clip_sintetico_minimo(origem_sha=v_sha, device_usado=dev_efetivo)), encoding="utf-8")
        res_cand = job_doc.get("resultado") or job_doc.get("saida_resultado")
        if res_cand:
            Path(str(res_cand)).write_text(json.dumps({"ok": True, "saida": str(out_cand), "device_usado": dev_efetivo, "extrator": "mediapipe_pose_landmarker@1"}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd_list, 0, stdout=json.dumps({"ok": True, "device_usado": dev_efetivo}), stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_subproc_run)
    assert mocap.capturar_video(video_mp4, tmp_path / "out_cpu.motion.json", device="cpu")["ok"] is True
    assert estado_spy["entradas_lock"] == 0 and estado_spy["chamadas_subproc"][0]["lock_ativo"] is False
    estado_spy["chamadas_subproc"].clear()
    assert mocap.capturar_video(video_mp4, tmp_path / "out_gpu.motion.json", device="gpu", esperar_gpu_lock=False)["ok"] is True
    assert estado_spy["entradas_lock"] == 1 and estado_spy["chamadas_subproc"][0]["lock_ativo"] is True and locks.estado()["ocupado"] is False

    ctx_mp = mp_proc.get_context("fork" if "fork" in mp_proc.get_all_start_methods() else "spawn")
    ev_pronto, ev_liberar = ctx_mp.Event(), ctx_mp.Event()
    proc_holder = ctx_mp.Process(target=_segurar_flock_processo, args=(str(locks.caminho_lock()), ev_pronto, ev_liberar))
    proc_holder.start()
    try:
        assert ev_pronto.wait(timeout=5.0), "holder de lock_gpu nao iniciou"
        estado_spy["chamadas_subproc"].clear()
        with pytest.raises(ForgeError) as exc_rec:
            mocap.capturar_video(video_mp4, tmp_path / "gpu_busy.motion.json", device="gpu", esperar_gpu_lock=False)
        assert exc_rec.value.codigo == "FORGE-E-RECURSO" and exc_rec.value.exit_code == 6 and estado_spy["chamadas_subproc"] == []
        assert mocap.capturar_video(video_mp4, tmp_path / "cpu_busy.motion.json", device="cpu")["ok"] is True
        assert mocap.capturar_video(video_mp4, tmp_path / "auto_busy.motion.json", device="auto")["ok"] is True
    finally:
        ev_liberar.set()
        proc_holder.join(timeout=5.0)

    estado_spy["chamadas_subproc"].clear()
    modo_falha["falhar_gpu"] = True
    try:
        res_fb = mocap.capturar_video(video_mp4, tmp_path / "gpu_fb.motion.json", device="gpu", esperar_gpu_lock=False)
        assert res_fb["ok"] is True and res_fb["device_usado"] == "cpu" and estado_spy["chamadas_subproc"][-1]["lock_ativo"] is False
    except ForgeError as exc_gpu_fail:
        assert exc_gpu_fail.exit_code == 5 and exc_gpu_fail.codigo in {"FORGE-E-PROVIDER", "FORGE-E-PROVIDER-RUN"}
    assert locks.estado()["ocupado"] is False
    modo_falha["falhar_gpu"], modo_falha["sempre_falhar"] = False, True
    with pytest.raises(ForgeError) as exc_hard:
        mocap.capturar_video(video_mp4, tmp_path / "gpu_hard_fail.motion.json", device="gpu", esperar_gpu_lock=False)
    assert exc_hard.value.exit_code == 5 and locks.estado()["ocupado"] is False


def test_i1_d33_desacoplamento_estatico_pipeline_nao_importa_mocap() -> None:
    for rel in ("src/forge3d/pipeline.py", "src/forge3d/pipeline_item.py"):
        texto = (RAIZ / rel).read_text(encoding="utf-8")
        for no in ast.walk(ast.parse(texto, filename=rel)):
            if isinstance(no, ast.Import):
                assert not any("mocap" in a.name for a in no.names), f"{rel} importa mocap"
            elif isinstance(no, ast.ImportFrom):
                assert "mocap" not in (no.module or "") and not any("mocap" in a.name for a in no.names), f"{rel} importa mocap"
        assert "mocap_extract_infer" not in texto and "capturar_video" not in texto


@pytest.mark.blender
def test_i1_d33_forge3d_run_lote_16_nunca_invoca_mocap_extractor(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from forge3d.providers import mocap

    def _proibido(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("VIOLACAO I1/D33: forge3d run invocou providers.mocap.capturar_video")

    config.adicionar(Path("~/.local/state/forge3d/saida/lote_16_mocap").expanduser())
    monkeypatch.setattr(mocap, "capturar_video", _proibido)
    run_real, comandos_observados = subprocess.run, []

    def _spy_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        cmd_str = [str(c) for c in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)]
        comandos_observados.append(cmd_str)
        linha = " ".join(cmd_str)
        assert "mocap_extract_infer" not in linha and "venvs/mocap" not in linha, f"VIOLACAO I1/D33: {cmd_str}"
        return run_real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _spy_run)
    rc, out, err = _cli(["run", str(EXEMPLOS_DIR / "lote_16_mocap.yaml"), "--nao-publicar", "--no-cache", "--json"], capsys)
    assert rc == 0, f"forge3d run lote_16_mocap falhou (rc={rc}):\nSTDOUT:{out}\nSTDERR:{err}"
    assert [it.get("estado") for it in json.loads(out).get("itens", [])] == ["aprovado_nao_publicado"]
    assert any("blender" in " ".join(c).lower() for c in comandos_observados)

def test_doctor_json_reporta_conector_mocap_e_schemas_novos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(doctor.post, 'versao', lambda: (5, 2, 5))
    rc, out, _err = _cli(["doctor", "--json"], capsys)
    assert rc == 0
    doc = json.loads(out)
    assert "mocap" in doc["conectores_ia"] and {"ok", "pronto", "status", "detalhe"}.issubset(doc["conectores_ia"]["mocap"].keys())
    assert providers.LICENCAS["mediapipe_pose"]["modelo"] in doc["modelos_aptos"]
    chk_schemas = next(c for c in doc["checks"] if c["nome"] == "schemas")
    assert chk_schemas["ok"] is True
    det_s = chk_schemas["detalhe"]
    assert "@7" in det_s and "@8" in det_s and "motion_clip@1" in det_s, f"detalhe schemas incompleto: {det_s!r}"
    dados_copia = tmp_path / "dados_tamper"
    (dados_copia / "schemas").mkdir(parents=True)
    for arq_s in SCHEMAS_DIR.glob("*.schema.json"):
        (dados_copia / "schemas" / arq_s.name).write_bytes(arq_s.read_bytes())
    monkeypatch.setattr(paths, "raiz_dados", lambda: dados_copia)
    assert doctor._checar_schemas()["ok"] is True
    for alvo_s in ("spec.v7.schema.json", "manifest.v8.schema.json", "motion_clip.v1.schema.json"):
        caminho_s = dados_copia / "schemas" / alvo_s
        backup = caminho_s.read_bytes()
        caminho_s.unlink()
        try:
            chk_f = doctor._checar_schemas()
            assert chk_f["ok"] is False and alvo_s in chk_f["detalhe"]
        finally:
            caminho_s.write_bytes(backup)
    monkeypatch.setattr(paths, "raiz_dados", lambda: RAIZ)
    monkeypatch.setenv("FORGE3D_VENV_MOCAP", str(tmp_path / "venv_ausente"))
    doc_off = doctor.checar()
    assert doc_off["conectores_ia"]["mocap"]["ok"] is False and doc_off["ok"] is True


def _sintetizar_video_humano_mp4(py_mocap: Path, destino_mp4: Path, total_frames: int = 20, fps: float = 24.0) -> None:
    script = """
import math, sys, cv2, numpy as np
out_p, n_frames, fps = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
vw = cv2.VideoWriter(out_p, cv2.VideoWriter_fourcc(*"mp4v"), fps, (512, 512))
assert vw.isOpened(), f"VideoWriter falhou em {out_p}"
for idx in range(n_frames):
    img = np.full((512, 512, 3), (235, 230, 222), dtype=np.uint8)
    cv2.rectangle(img, (0, 430), (512, 512), (175, 180, 185), -1)
    ph = 2.0 * math.pi * (idx / max(1, n_frames))
    cx, hip_y = int(228 + 56 * (idx / max(1, n_frames - 1))), 265 + int(4 * math.sin(2.0 * ph))
    sh_y, head_y, sw = hip_y - 102, hip_y - 154, math.sin(ph)
    cv2.line(img, (cx, sh_y + 5), (cx, head_y + 20), (155, 185, 228), 18, cv2.LINE_AA)
    cv2.fillConvexPoly(img, np.array([[cx - 42, sh_y], [cx + 42, sh_y], [cx + 30, hip_y], [cx - 30, hip_y]], np.int32), (165, 95, 48), cv2.LINE_AA)
    cv2.fillConvexPoly(img, np.array([[cx - 31, hip_y - 6], [cx + 31, hip_y - 6], [cx + 28, hip_y + 24], [cx - 28, hip_y + 24]], np.int32), (62, 52, 46), cv2.LINE_AA)
    for sgn, s_leg in ((-1, sw), (1, -sw)):
        hx, kx, ky, ay = cx + sgn * 18, int(cx + sgn * 18 + 16 * s_leg), hip_y + 78, hip_y + 154
        ax = int(kx + 10 * s_leg)
        cv2.line(img, (hx, hip_y + 12), (kx, ky), (68, 58, 50), 24, cv2.LINE_AA)
        cv2.line(img, (kx, ky), (ax, ay), (155, 185, 228), 18, cv2.LINE_AA)
        cv2.ellipse(img, (ax + sgn * 4, ay + 6), (15, 8), 0, 0, 360, (40, 40, 45), -1, cv2.LINE_AA)
    for sgn, a_ph in ((-1, -sw), (1, sw)):
        sx, ang1 = cx + sgn * 42, math.radians(50.0 + 24.0 * a_ph)
        ex, ey, ang2 = int(sx + sgn * 52 * math.sin(ang1)), int(sh_y + 52 * math.cos(ang1)), ang1 + math.radians(22.0 + 18.0 * max(0.0, a_ph))
        wx, wy = int(ex + sgn * 48 * math.sin(ang2)), int(ey + 48 * math.cos(ang2))
        cv2.line(img, (sx, sh_y + 6), (ex, ey), (165, 95, 48), 20, cv2.LINE_AA)
        cv2.line(img, (ex, ey), (wx, wy), (155, 185, 228), 15, cv2.LINE_AA)
        cv2.circle(img, (wx, wy), 9, (155, 185, 228), -1, cv2.LINE_AA)
    cv2.ellipse(img, (cx, head_y - 6), (25, 28), 0, 0, 360, (38, 45, 58), -1, cv2.LINE_AA)
    for sgn in (-1, 1):
        cv2.circle(img, (cx + sgn * 23, head_y + 2), 5, (150, 180, 224), -1, cv2.LINE_AA)
    cv2.ellipse(img, (cx, head_y + 2), (22, 26), 0, 0, 360, (160, 190, 232), -1, cv2.LINE_AA)
    cv2.ellipse(img, (cx, head_y - 16), (23, 12), 0, 180, 360, (38, 45, 58), -1, cv2.LINE_AA)
    for sgn in (-1, 1):
        ex_f = cx + sgn * 8
        cv2.line(img, (ex_f - 4, head_y - 6), (ex_f + 4, head_y - 6), (40, 45, 55), 2, cv2.LINE_AA)
        cv2.ellipse(img, (ex_f, head_y - 2), (4, 3), 0, 0, 360, (250, 250, 250), -1, cv2.LINE_AA)
        cv2.circle(img, (ex_f, head_y - 2), 2, (30, 30, 35), -1, cv2.LINE_AA)
    cv2.line(img, (cx, head_y - 1), (cx, head_y + 7), (130, 155, 198), 2, cv2.LINE_AA)
    cv2.ellipse(img, (cx, head_y + 13), (6, 3), 0, 0, 180, (95, 105, 175), 2, cv2.LINE_AA)
    vw.write(img)
vw.release()
"""
    proc = subprocess.run([str(py_mocap), "-c", script, str(destino_mp4), str(total_frames), str(fps)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"falha ao sintetizar MP4:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert destino_mp4.is_file() and destino_mp4.stat().st_size > 4096

@pytest.mark.captura
def test_integracao_real_mediapipe_capture_anim_offline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from forge3d.providers import mocap

    py_mocap, arq_modelo = mocap.venv_python(), mocap.modelo_landmarker()
    assert py_mocap is not None and py_mocap.is_file(), f"venv ~/.venvs/mocap nao provisionada ({py_mocap})"
    assert arq_modelo.is_file() and arq_modelo.stat().st_size > 1_000_000, f"pose_landmarker_full.task ausente ({arq_modelo})"
    video_mp4, out_inplace, out_faixa = tmp_path / "humano_sintetico.mp4", tmp_path / "captura_inplace.motion.json", tmp_path / "captura_faixa.motion.json"
    _sintetizar_video_humano_mp4(py_mocap, video_mp4, total_frames=20, fps=24.0)
    sha_esperado = sha256_arquivo(video_mp4).removeprefix("sha256:").lower()

    rc1, out1, err1 = _cli(
        ["capture-anim", str(video_mp4), "--extrator", "mediapipe", "--out", str(out_inplace), "--nome", "walk_mediapipe_cpu", "--in-place", "--device", "cpu", "--json"],
        capsys,
    )
    assert rc1 == 0, f"capture-anim falhou (rc={rc1}):\nSTDOUT:{out1}\nSTDERR:{err1}"
    assert json.loads(out1)["ok"] is True and out_inplace.is_file()
    schema_mc = json.loads((SCHEMAS_DIR / "motion_clip.v1.schema.json").read_text(encoding="utf-8"))
    clip1 = json.loads(out_inplace.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema_mc).validate(clip1)
    motion_clip.carregar_motion_clip(out_inplace)
    assert clip1["schema"] == "forge3d/motion_clip@1" and clip1["nome"] == "walk_mediapipe_cpu"
    assert clip1["in_place"] is True and len(clip1["frames"]) >= 12 and clip1["confianca"]["media"] > 0.3
    prov = clip1["proveniencia"]
    assert prov["extrator"] == "mediapipe_pose_landmarker@1" and prov["licenca"]["uso_comercial"] is True
    assert "apache" in prov["licenca"]["modelo"].lower() and prov["origem_sha256"].removeprefix("sha256:").lower() == sha_esperado

    v_rest_clip = motion_clip.vetores_rest_canonicos(clip1["pose_rest_referencia"], clip1.get("vetores_rest_referencia"))
    for idx_f, fr in enumerate(clip1["frames"]):
        dx, dy, dz = fr["deslocamento_raiz_m"]
        assert abs(dx) == 0.0 and abs(dy) == 0.0 and math.isfinite(dz), f"frame {idx_f} XY nao zerado: {[dx, dy, dz]}"
        assert isinstance(fr.get("contato_pe"), dict) and isinstance(fr["contato_pe"].get("e"), bool) and isinstance(fr["contato_pe"].get("d"), bool)
        for canela in ("canela_e", "canela_d"):
            if canela in fr["rotacoes_quat_wxyz"]:
                assert _angulo_dobradica_assinado(fr["rotacoes_quat_wxyz"][canela], (1.0, 0.0, 0.0)) <= 1e-4
        for antebraco in ("antebraco_e", "antebraco_d"):
            if antebraco in fr["rotacoes_quat_wxyz"]:
                vr = v_rest_clip[antebraco]
                hn = math.hypot(-vr[2], vr[0])
                assert _angulo_dobradica_assinado(fr["rotacoes_quat_wxyz"][antebraco], (-vr[2] / hn, 0.0, vr[0] / hn)) >= -1e-4

    rc2, out2, err2 = _cli(
        ["capture-anim", str(video_mp4), "--extrator", "mediapipe", "--out", str(out_faixa), "--faixa", "0.2,0.7", "--no-in-place", "--device", "cpu", "--json"],
        capsys,
    )
    assert rc2 == 0, f"capture-anim --faixa falhou (rc={rc2}):\nSTDOUT:{out2}\nSTDERR:{err2}"
    clip2 = motion_clip.carregar_motion_clip(out_faixa)
    assert clip2["in_place"] is False and len(clip2["frames"]) < len(clip1["frames"])
    assert clip2["frames"][0]["t_s"] == pytest.approx(0.0, abs=1e-4) and 0.0 < clip2["duracao_s"] <= 0.56
    if "faixa_s" in clip2["proveniencia"]:
        assert clip2["proveniencia"]["faixa_s"] == pytest.approx([0.2, 0.7])
