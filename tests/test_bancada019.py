"""Casos pendentes são distintos de medições e de artefatos divergentes."""

import json

import pytest


def test_ausente_e_integro(tmp_path):
    from tools.bancada_qualidade import medir

    assert medir(None) == {"estado": "sem fixture"}
    man = tmp_path / "m.json"
    doc = {"qc": {"aprovado": True}, "files": [{"papel": "mesh", "caminho": "../a.glb", "sha256":"x"}]}
    man.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="externo"):
        medir(man)
    doc["files"][0]["caminho"] = "a.glb"
    man.write_text(json.dumps(doc))
    (tmp_path / "a.glb").write_bytes(b"alterado")
    with pytest.raises(ValueError, match="hash"):
        medir(man)
