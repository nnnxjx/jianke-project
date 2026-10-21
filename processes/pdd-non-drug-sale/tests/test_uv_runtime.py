"""Verify the public launch path using a real isolated uv project."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]


def test_running_with_process_interpreter_and_locked_sdk():
    import rpa_sdk
    assert Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    assert Path(rpa_sdk.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    assert sys.prefix != sys.base_prefix
    config = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8").lower()
    assert "include-system-site-packages = false" in config
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["tool"]["uv"]["package"] is False


def test_source_entrypoint_has_sdk_fallback():
    source = (ROOT / "src/main.py").read_text(encoding="utf-8")
    assert "_sdk_source" in source
    assert "apps" in source and "rpa-sdk" in source


@pytest.mark.skipif(os.name != "nt", reason="PowerShell launcher")
def test_launcher_forwards_parameters_from_another_directory(tmp_path):
    if not shutil.which("uv"):
        pytest.skip("uv not installed")
    book = Workbook()
    book.active.append(["ID", "价格"])
    book.active.append(["888120", 10])
    book.save(tmp_path / "input.xlsx")
    input_path = tmp_path / "input with spaces.json"
    output = tmp_path / "output with spaces.json"
    input_path.write_text(json.dumps({"excelPath": "input.xlsx", "mode": "validate", "workDir": "work"}), encoding="utf-8")
    environment = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(tmp_path / "wrong-env"), "VIRTUAL_ENV": str(tmp_path / "wrong-active")}
    environment.pop("PYTHONPATH", None)
    shell = shutil.which("pwsh") or "powershell.exe"
    result = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "run-local.ps1"),
                             "-InputPath", str(input_path), "-OutputPath", str(output)],
                            cwd=tmp_path, env=environment, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["items"][0]["status"] == "VALIDATED"
    assert not (tmp_path / "wrong-env").exists()
    assert not (tmp_path / "wrong-active").exists()
