from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import main as entrypoint


def test_load_input_uses_environment_service_url(tmp_path: Path, monkeypatch) -> None:
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"accounts": [{"username": "merchant"}]}), encoding="utf-8"
    )
    monkeypatch.setenv("TMALL_PRESCRIPTION_SERVICE_URL", "https://rpa.example.test")

    result = entrypoint.load_input(input_path)

    assert result["serviceUrl"] == "https://rpa.example.test"
    assert result["accounts"] == [{"username": "merchant"}]


def test_load_input_rejects_invalid_accounts(tmp_path: Path) -> None:
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"accounts": []}), encoding="utf-8")

    try:
        entrypoint.load_input(input_path)
    except ValueError as exc:
        assert "accounts" in str(exc)
    else:
        raise AssertionError("empty account list should fail")
