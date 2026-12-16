"""Vram estimador. """

from __future__ import annotations

import http.server
import json
import struct
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from forge3d import doctor
from tests.test_p0_p1_skills_qc import (
    RAIZ,
    _build_gguf_v3,
    _build_safetensors,
)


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
