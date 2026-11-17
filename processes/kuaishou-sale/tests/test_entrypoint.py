import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import main as entry


def test_main_uses_input_json_and_preserves_source(tmp_path, monkeypatch):
    source = tmp_path / "kuaishou.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"excelPath": str(source), "workDir": str(tmp_path / "work")}),
        encoding="utf-8",
    )
    events = []

    class FakeBrowser:
        def quit(self):
            events.append("quit")

    class FakeBot:
        error_message = ""
        browser = FakeBrowser()
        _browser_quit = False

        def __init__(self, excel, wait_login_seconds):
            events.append((Path(excel), wait_login_seconds))

        def start(self):
            events.append("start")

    monkeypatch.setattr(entry, "KuaishouSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 0
    assert source.read_bytes() == b"source"
    assert events[:2] == [(tmp_path / "work" / "kuaishou-result.xlsx", 300), "start"]
    assert events.count("quit") == 1


def test_main_returns_failure_when_bot_reports_error(tmp_path, monkeypatch):
    source = tmp_path / "kuaishou.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")

    class FakeBot:
        error_message = "登录失败"
        browser = None

        def __init__(self, excel, wait_login_seconds):
            pass

        def start(self):
            pass

    monkeypatch.setattr(entry, "KuaishouSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 1
