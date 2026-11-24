import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import main as entry


def test_main_uses_input_json_and_writes_both_excels(tmp_path, monkeypatch):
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

        def __init__(self, excel, wait_login_seconds, result_excel=None, result_writer=None):
            events.append((Path(excel), wait_login_seconds, Path(result_excel) if result_excel else None))
            self.result_writer = result_writer

        def start(self):
            events.append("start")

    monkeypatch.setattr(entry, "KuaishouSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 0
    assert events[:2] == [(source, 300, tmp_path / "work" / "kuaishou-result.xlsx"), "start"]
    assert events.count("quit") == 1


def test_main_returns_failure_when_bot_reports_error(tmp_path, monkeypatch):
    source = tmp_path / "kuaishou.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")

    class FakeBot:
        error_message = "登录失败"
        browser = None

        def __init__(self, excel, wait_login_seconds, result_excel=None, result_writer=None):
            pass

        def start(self):
            pass

    monkeypatch.setattr(entry, "KuaishouSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 1


def test_main_writes_result_json_to_output_path(tmp_path, monkeypatch):
    source = tmp_path / "kuaishou.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")
    output_path = tmp_path / "custom" / "result.json"

    class FakeBot:
        error_message = ""
        browser = None
        _browser_quit = False

        def __init__(self, excel, wait_login_seconds, result_excel=None, result_writer=None):
            self.result_writer = result_writer

        def start(self):
            self.result_writer.record("870166", 2, "SUCCEEDED", message="上传成功")

    monkeypatch.setattr(entry, "KuaishouSale", FakeBot)
    assert entry.main(["--input", str(input_path), "--output", str(output_path)]) == 0
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["status"] == "SUCCEEDED"
    assert payload["items"][0]["productId"] == "870166"
    assert not output_path.with_suffix(".json.tmp").exists()
