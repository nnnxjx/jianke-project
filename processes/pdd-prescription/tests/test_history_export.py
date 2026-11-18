import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "pdd_prescription" / "history_export_once.py"
spec = importlib.util.spec_from_file_location("history_export_once", MODULE_PATH)
MODULE = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(MODULE)


def test_read_config_expands_download_path_and_injects_password(tmp_path, monkeypatch):
    config_path = tmp_path / "input.json"
    config_path.write_text(
        json.dumps({
            "download_folder": "%USERPROFILE%/Downloads/pdd",
            "accounts": [{"username": "seller", "shopName": "shop"}],
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("USERPROFILE", "C:/Users/current")
    monkeypatch.setenv("PDD_PRESCRIPTION_PASSWORD", "secret")

    result = MODULE.read_config(str(config_path))

    assert result["download_folder"] == "C:/Users/current/Downloads/pdd"
    assert result["accounts"][0]["password"] == "secret"
    assert "password" not in json.loads(config_path.read_text(encoding="utf-8"))["accounts"][0]


def test_read_config_supports_account_specific_password(tmp_path, monkeypatch):
    config_path = tmp_path / "input.json"
    config_path.write_text(
        json.dumps({"accounts": [{"username": "seller"}]}),
        encoding="utf-8",
    )
    monkeypatch.delenv("PDD_PRESCRIPTION_PASSWORD", raising=False)
    monkeypatch.setenv("PDD_PRESCRIPTION_PASSWORD_1", "account-secret")

    assert MODULE.read_config(str(config_path))["accounts"][0]["password"] == "account-secret"


def test_read_config_requires_credentials(tmp_path, monkeypatch):
    config_path = tmp_path / "input.json"
    config_path.write_text(
        json.dumps({"accounts": [{"username": "seller"}]}),
        encoding="utf-8",
    )
    monkeypatch.delenv("PDD_PRESCRIPTION_PASSWORD", raising=False)
    monkeypatch.delenv("PDD_PRESCRIPTION_PASSWORD_1", raising=False)

    try:
        MODULE.read_config(str(config_path))
    except ValueError as exc:
        assert "PDD_PRESCRIPTION_PASSWORD_1" in str(exc)
    else:
        raise AssertionError("Expected missing password to be rejected")
