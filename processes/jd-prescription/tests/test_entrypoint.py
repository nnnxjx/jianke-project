import importlib.util
import json
from pathlib import Path

import pytest
from unittest.mock import Mock


ENTRYPOINT = Path(__file__).resolve().parents[1] / "src" / "main.py"
SPEC = importlib.util.spec_from_file_location("jd_prescription_entrypoint", ENTRYPOINT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_default_input_path_is_package_local_input_file():
    assert MODULE.default_input_path() == ENTRYPOINT.parents[1] / "input.local.json"


def test_main_returns_failure_when_a_shop_fails(tmp_path, monkeypatch):
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"accounts": [{"shopName": "shop", "username": "user"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(MODULE, "load_local_env", lambda: None)
    monkeypatch.setattr(MODULE, "load_input", lambda path: {
        "accounts": [{"shopName": "shop", "username": "user"}]
    })
    monkeypatch.setattr(MODULE, "JdPrescription", Mock(side_effect=RuntimeError("browser denied")))
    monkeypatch.setattr(MODULE.service, "rpawxwebhook", Mock())
    monkeypatch.setattr(MODULE.sys, "argv", [str(ENTRYPOINT), "--input", str(input_path)])

    assert MODULE.main() == 1


def test_load_local_env_sets_values_without_overriding_existing_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env.local"
    env_file.write_text("JD_PRESCRIPTION_PASSWORD=file-secret\nOTHER=value\n", encoding="utf-8")
    monkeypatch.setattr(MODULE, "PACKAGE_ROOT", tmp_path)
    monkeypatch.setenv("OTHER", "existing")
    monkeypatch.delenv("JD_PRESCRIPTION_PASSWORD", raising=False)

    MODULE.load_local_env()

    assert MODULE.os.environ["JD_PRESCRIPTION_PASSWORD"] == "file-secret"
    assert MODULE.os.environ["OTHER"] == "existing"


def test_load_input_injects_password_without_mutating_source(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    payload = {
        "download_folder": "C:/downloads",
        "csv_folder": "C:/csv",
        "accounts": [{"shopName": "shop", "username": "user"}],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", "secret")

    result = MODULE.load_input(path)

    assert result["accounts"][0]["password"] == "secret"
    assert result["download_folder"] == "C:/downloads"
    assert "password" not in json.loads(path.read_text(encoding="utf-8"))["accounts"][0]


def test_load_input_expands_current_user_environment_path(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_text(
        json.dumps({"download_folder": "%USERPROFILE%/Downloads", "accounts": [{"username": "user"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", "secret")
    monkeypatch.setenv("USERPROFILE", "C:/Users/current")

    result = MODULE.load_input(path)

    assert result["download_folder"] == "C:/Users/current/Downloads"


def test_load_input_requires_password(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_text('{"accounts": [{"username": "user"}]}', encoding="utf-8")
    monkeypatch.delenv("JD_PRESCRIPTION_PASSWORD", raising=False)

    with pytest.raises(ValueError, match="JD_PRESCRIPTION_PASSWORD"):
        MODULE.load_input(path)


def test_load_input_requires_account_username(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_text('{"accounts": [{"shopName": "shop"}]}', encoding="utf-8")
    monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", "secret")

    with pytest.raises(ValueError, match=r"accounts\[0\]\.username"):
        MODULE.load_input(path)


@pytest.mark.parametrize("env_password", [None, " fallback "])
def test_load_input_preserves_per_account_passwords(tmp_path, monkeypatch, env_password):
    path = tmp_path / "input.json"
    payload = {"accounts": [
        {"username": "first", "password": " first-secret "},
        {"username": "second", "password": "second-secret"},
    ]}
    path.write_text(json.dumps(payload), encoding="utf-8")
    if env_password is None:
        monkeypatch.delenv("JD_PRESCRIPTION_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", env_password)
    result = MODULE.load_input(path)
    assert [a["password"] for a in result["accounts"]] == ["first-secret", "second-secret"]
    assert json.loads(path.read_text(encoding="utf-8")) == payload


@pytest.mark.parametrize("password", [None, "", "   "])
def test_load_input_empty_account_password_uses_environment(tmp_path, monkeypatch, password):
    path = tmp_path / "input.json"
    path.write_text(json.dumps({"accounts": [
        {"username": "first", "password": "own-secret"},
        {"username": "second", "password": password},
    ]}), encoding="utf-8")
    monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", " fallback ")
    result = MODULE.load_input(path)
    assert [a["password"] for a in result["accounts"]] == ["own-secret", "fallback"]


def test_load_input_missing_password_identifies_account(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_text(json.dumps({"accounts": [
        {"username": "first", "password": "own-secret"},
        {"username": "second", "password": " "},
    ]}), encoding="utf-8")
    monkeypatch.setenv("JD_PRESCRIPTION_PASSWORD", " ")
    with pytest.raises(ValueError, match=r"accounts\[1\] 缺少密码"):
        MODULE.load_input(path)
