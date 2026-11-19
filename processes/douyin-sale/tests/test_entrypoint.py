import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import main as entry


def test_main_uses_input_json_and_writes_both_excels(tmp_path, monkeypatch):
    source = tmp_path / "douyin.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"excelPath": str(source), "workDir": str(tmp_path / "work")}),
        encoding="utf-8",
    )
    events = []

    class FakeBot:
        def __init__(self, excel_file, wait_login_seconds, result_excel=None):
            events.append((Path(excel_file), wait_login_seconds,
                           Path(result_excel) if result_excel else None))
            self.browser = None

        def start(self):
            events.append("start")

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 0
    assert events == [(source, 300, tmp_path / "work" / "douyin-result.xlsx"), "start"]


def test_main_reports_missing_credentials_without_starting_browser(tmp_path, monkeypatch, capsys):
    source = tmp_path / "douyin.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")

    class FakeBot:
        browser = None

        def __init__(self, excel_file, wait_login_seconds, result_excel=None):
            pass

        def start(self):
            raise RuntimeError("须通过运行环境配置控价服务账号")

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    assert entry.main(["--input", str(input_path)]) == 1
    assert "须通过运行环境配置控价服务账号" in capsys.readouterr().err
