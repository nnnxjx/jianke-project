import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_entrypoint_help_loads_its_bundled_runtime():
    completed = subprocess.run(
        [sys.executable, "-B", str(ROOT / "src/main.py"), "--help"],
        cwd=ROOT, capture_output=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    assert b"--excelPath" in completed.stdout


@pytest.mark.parametrize("has_excel", [False, True])
def test_frozen_entrypoint_from_shallow_dist_path(monkeypatch, tmp_path, capsys, has_excel):
    monkeypatch.syspath_prepend(str(ROOT / "src"))
    main = runpy.run_path(str(ROOT / "src/main.py"))["main"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(Path(tmp_path.anchor) / "dist" / "tmall-sale.exe"))
    monkeypatch.delenv("RPA_INPUT_FILE", raising=False)
    monkeypatch.chdir(tmp_path)

    excel = tmp_path / "data" / "tmall.xlsx"
    if has_excel:
        excel.parent.mkdir()
        excel.touch()
    real_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: path == excel and real_is_file(path))
    started = []

    class Listing:
        def __init__(self, excel_path, work_dir, *, login_settings):
            started.append(excel_path)

        def start(self, runtime):
            return []

    monkeypatch.setitem(main.__globals__, "TmallShelve", Listing)
    output = tmp_path / "result.json"
    assert main(["--output", str(output)]) == (0 if has_excel else 1)
    assert started == ([str(excel)] if has_excel else [])
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == ("SUCCEEDED" if has_excel else "FAILED")
    if not has_excel:
        assert "--excelPath" in capsys.readouterr().out


@pytest.mark.parametrize("explicit", [False, True])
def test_result_runtime_writes_and_replaces_platform_result(monkeypatch, tmp_path, explicit):
    monkeypatch.syspath_prepend(str(ROOT / "src"))
    from modules.runtime import Runtime

    platform_output = tmp_path / "platform" / "output.json"
    output = tmp_path / "local" / "output.json" if explicit else platform_output
    monkeypatch.setenv("RPA_OUTPUT_FILE", str(platform_output))
    monkeypatch.setenv("RPA_EXECUTION_ID", "exec-test")
    runtime = Runtime(tmp_path, output=output if explicit else None)
    blocked = {"productId": "1", "row": 1, "status": "BLOCKED", "message": "禁售"}
    assert runtime.complete([blocked])["status"] == "SUCCEEDED"
    failed = {"productId": "2", "row": 2, "status": "FAILED"}
    runtime.complete([blocked, failed])
    assert json.loads(output.read_text(encoding="utf-8")) == {
        "status": "FAILED", "items": [blocked, failed], "errorCode": "PROCESS_FAILED",
        "logOutput": "console", "executionId": "exec-test",
    }
    if explicit:
        assert not platform_output.exists()
    assert runtime.complete([], "PRECHECK_UNAVAILABLE")["errorCode"] == "PRECHECK_UNAVAILABLE"
