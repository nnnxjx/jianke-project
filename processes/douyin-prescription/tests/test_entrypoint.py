from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[1] / "src" / "main.py"
spec = importlib.util.spec_from_file_location("douyin_prescription_entrypoint", ENTRYPOINT)
assert spec and spec.loader
entrypoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entrypoint)


def test_load_input_injects_password_from_environment(tmp_path: Path, monkeypatch) -> None:
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"accounts": [{"email": "seller@example.com", "password": "stale"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DOUYIN_PRESCRIPTION_PASSWORD", "secret-from-env")
    monkeypatch.setenv("DOUYIN_PRESCRIPTION_SERVICE_URL", "https://service.example")

    config = entrypoint.load_input(input_path)

    assert config["accounts"][0]["password"] == "secret-from-env"
    assert config["serviceUrl"] == "https://service.example"


def test_load_input_rejects_missing_accounts(tmp_path: Path) -> None:
    input_path = tmp_path / "input.json"
    input_path.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="accounts"):
        entrypoint.load_input(input_path)


def test_default_input_path_is_local_file(monkeypatch) -> None:
    monkeypatch.delenv("RPA_INPUT_FILE", raising=False)
    monkeypatch.setenv("DOUYIN_PRESCRIPTION_PASSWORD", "local-secret")
    monkeypatch.setattr("sys.argv", [str(ENTRYPOINT)])
    monkeypatch.setattr(entrypoint.Path, "is_file", lambda self: True)
    monkeypatch.setattr(entrypoint, "load_input", lambda path: {"accounts": []})
    monkeypatch.setattr(entrypoint, "run_accounts", lambda config: [])

    assert entrypoint.main() == 0


def test_load_local_environment_reads_env_file(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env.local"
    env_file.write_text("DOUYIN_PRESCRIPTION_PASSWORD=local-secret\n", encoding="utf-8")
    monkeypatch.setattr(entrypoint, "ROOT", tmp_path)
    monkeypatch.delenv("DOUYIN_PRESCRIPTION_PASSWORD", raising=False)

    entrypoint.load_local_environment()

    assert entrypoint.os.environ["DOUYIN_PRESCRIPTION_PASSWORD"] == "local-secret"


def test_main_fails_before_browser_when_password_missing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("DOUYIN_PRESCRIPTION_PASSWORD", raising=False)
    monkeypatch.setattr(entrypoint, "ROOT", tmp_path)
    (tmp_path / "input.local.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("sys.argv", [str(ENTRYPOINT)])
    monkeypatch.setattr(entrypoint, "load_input", lambda path: {"accounts": [{"email": "seller@example.com"}]})
    monkeypatch.setattr(
        entrypoint,
        "run_accounts",
        lambda config: pytest.fail("run_accounts should not run without password"),
    )

    assert entrypoint.main() == 1
