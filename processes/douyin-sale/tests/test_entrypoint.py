import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import main as entry


def test_managed_password_reaches_bot_without_sms_or_persisted_password(tmp_path, monkeypatch):
    source = tmp_path / "douyin.xlsx"
    source.touch()
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source), "loginPhone": "13800138000"}))
    spec = tmp_path / "browser.json"
    spec.write_text(json.dumps({
        "managedProfile": True, "profileId": "01KAAAAAAA0000000000000000",
        "originType": "003", "shopName": "Target", "platform": "douyin",
        "browserType": "sincerely", "generation": 1, "environmentRevision": 1,
        "serviceScope": "https://center.test",
    }))
    credentials = tmp_path / "shop-login.json"
    credentials.write_text(json.dumps({
        "configured": True, "originType": "003", "loginMethod": "PASSWORD",
        "loginAccount": "fixture@example.invalid", "password": "fixture-password",
    }))
    monkeypatch.setenv("RPA_BROWSER_SPEC_FILE", str(spec))
    monkeypatch.setenv("RPA_SHOP_LOGIN_FILE", str(credentials))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    monkeypatch.chdir(tmp_path)
    observed = {}

    class FakeBot:
        def __init__(self, *args, **kwargs):
            observed.update(kwargs)
            self.error_message = ""

        def start(self):
            pass

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    result_path = tmp_path / "result.json"
    assert entry.main(["--input", str(input_path), "--output", str(result_path)]) == 0
    assert observed["shop_account"].password == "fixture-password"
    assert observed["shop_name"] == "Target"
    assert observed["otp_client"] is None
    assert not credentials.exists()
    assert "fixture-password" not in result_path.read_text(encoding="utf-8")


def test_main_uses_input_json_and_writes_both_excels(tmp_path, monkeypatch):
    source = tmp_path / "douyin.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({
            "excelPath": str(source),
            "workDir": str(tmp_path / "work"),
            "shopName": "方舟药品专营店",
            "loginPhone": "13800138000",
        }),
        encoding="utf-8",
    )
    events = []

    class FakeBot:
        def __init__(self, excel_file, wait_login_seconds, result_excel=None, result_writer=None,
                     shop_name="", login_mobile="", otp_client=None, otp_queue_id="",
                     otp_timeout_seconds=120):
            events.append((Path(excel_file), wait_login_seconds,
                           Path(result_excel) if result_excel else None,
                           result_writer.output if result_writer else None,
                           login_mobile))
            self.browser = None
            self.error_message = ""

        def start(self):
            events.append("start")

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    monkeypatch.delenv("RPA_SERVER_URL", raising=False)
    assert entry.main(["--input", str(input_path)]) == 0
    assert events == [(
        source,
        300,
        tmp_path / "work" / "douyin-result.xlsx",
        tmp_path / "work" / "douyin-result.json",
        "13800138000",
    ), "start"]
    payload = json.loads((tmp_path / "work" / "douyin-result.json").read_text(encoding="utf-8"))
    assert payload["status"] == "SUCCEEDED"
    assert payload["items"] == []
    assert payload["errorCode"] is None
    assert payload["logOutput"] == "console"
    assert "13800138000" not in json.dumps(payload, ensure_ascii=False)


def test_main_writes_result_to_output_arg_and_env(tmp_path, monkeypatch):
    source = tmp_path / "douyin.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")
    explicit = tmp_path / "explicit.json"
    env_output = tmp_path / "from-env.json"

    class FakeBot:
        browser = None

        def __init__(self, excel_file, wait_login_seconds, result_excel=None, result_writer=None,
                     shop_name="", login_mobile="", otp_client=None, otp_queue_id="",
                     otp_timeout_seconds=120):
            self.error_message = ""

        def start(self):
            pass

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    assert entry.main(["--input", str(input_path), "--output", str(explicit)]) == 0
    assert explicit.is_file()

    monkeypatch.setenv("RPA_OUTPUT_FILE", str(env_output))
    assert entry.main(["--input", str(input_path)]) == 0
    assert env_output.is_file()


def test_main_reports_missing_credentials_without_starting_browser(tmp_path, monkeypatch, capsys):
    source = tmp_path / "douyin.xlsx"
    source.write_bytes(b"source")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"excelPath": str(source)}), encoding="utf-8")
    output = tmp_path / "result.json"

    class FakeBot:
        browser = None

        def __init__(self, excel_file, wait_login_seconds, result_excel=None, result_writer=None,
                     shop_name="", login_mobile="", otp_client=None, otp_queue_id="",
                     otp_timeout_seconds=120):
            self.error_message = ""

        def start(self):
            raise RuntimeError("须通过运行环境配置控价服务账号")

    monkeypatch.setattr(entry, "DouyinSale", FakeBot)
    assert entry.main(["--input", str(input_path), "--output", str(output)]) == 1
    assert "须通过运行环境配置控价服务账号" in capsys.readouterr().err
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "FAILED"
    assert payload["errorCode"] == "PROCESS_FAILED"
