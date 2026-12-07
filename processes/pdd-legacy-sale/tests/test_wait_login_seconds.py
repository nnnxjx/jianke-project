import importlib.util
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "src" / "main.py"
spec = importlib.util.spec_from_file_location("pdd_legacy_main", ENTRYPOINT)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


@pytest.mark.parametrize("value", [30, 120, 3600])
def test_wait_login_seconds_is_passed_to_flow(tmp_path, monkeypatch, value):
    source = tmp_path / "products.xlsx"
    source.write_bytes(b"workbook")
    input_json = tmp_path / "input.json"
    input_json.write_text(
        '{"excelPath":' + __import__("json").dumps(str(source)) + ',"waitLoginSeconds":' + str(value) + "}",
        encoding="utf-8",
    )
    created = {}

    class FakeFlow:
        def __init__(self, excel_path, wait_login_seconds, result_excel=None, result_writer=None, login_settings=None):
            created["excel_path"] = excel_path
            created["wait_login_seconds"] = wait_login_seconds
            self.browser = Mock()
            self.error_message = ""

        def start(self):
            return None

    monkeypatch.setattr(module, "PddSale", FakeFlow)
    monkeypatch.setattr(module.os, "chdir", lambda _path: None)

    assert module.main(["--input", str(input_json)]) == 0
    assert created["wait_login_seconds"] == value


def test_wait_login_seconds_defaults_to_120(tmp_path, monkeypatch):
    source = tmp_path / "products.xlsx"
    source.write_bytes(b"workbook")
    input_json = tmp_path / "input.json"
    input_json.write_text('{"excelPath":' + __import__("json").dumps(str(source)) + "}", encoding="utf-8")
    created = {}

    class FakeFlow:
        def __init__(self, excel_path, wait_login_seconds, result_excel=None, result_writer=None, login_settings=None):
            created["wait_login_seconds"] = wait_login_seconds
            self.browser = Mock()
            self.error_message = ""

        def start(self):
            return None

    monkeypatch.setattr(module, "PddSale", FakeFlow)
    monkeypatch.setattr(module.os, "chdir", lambda _path: None)

    assert module.main(["--input", str(input_json)]) == 0
    assert created["wait_login_seconds"] == 120


@pytest.mark.parametrize("value", [29, 3601, 120.5, True, "120"])
def test_invalid_wait_login_seconds_returns_error(tmp_path, monkeypatch, value):
    input_json = tmp_path / "input.json"
    input_json.write_text(
        '{"excelPath":"missing.xlsx","waitLoginSeconds":'
        + __import__("json").dumps(value)
        + "}",
        encoding="utf-8",
    )
    monkeypatch.setattr(module.os, "chdir", lambda _path: None)

    assert module.main(["--input", str(input_json)]) == 1
