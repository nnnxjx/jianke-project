from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rpa_sdk import browser, log


@pytest.fixture
def output():
    stream = StringIO()
    log.configure(process_code="test", format="json", stream=stream)
    yield stream
    log.configure()


def records(output):
    return [json.loads(line) for line in output.getvalue().splitlines()]


def test_context_step_redaction_and_exception(output):
    business = log.get_logger("listing")
    system = log.get_logger("http", "SYSTEM")
    with log.context(productId="888120", skuCode="00001"):
        with business.step("upload", "上传图片"):
            system.info("http.done", "token=private phone=13812345678", errorCode="HTTP_ERROR", access_token="private", credentials={"cookie": "private"}, unsupported=object())
        with pytest.raises(RuntimeError):
            with business.step("submit", "提交商品"):
                raise RuntimeError("password=private")
    business.info("end", "结束")
    values = records(output)
    assert values[1]["logSource"] == "PROCESS"
    assert "category" not in values[1]
    assert values[1]["fields"]["skuCode"] == "00001"
    assert values[1]["fields"]["errorCode"] == "HTTP_ERROR"
    assert values[1]["step"] == "upload"
    assert "private" not in output.getvalue()
    assert values[-2]["error"]["type"] == "RuntimeError"
    assert values[-2]["fields"]["durationMs"] >= 0
    assert values[-1]["fields"] == {}


def test_concurrent_context_and_sequence(output):
    logger = log.get_logger("test")
    def worker(index):
        with log.context(productId=str(index)):
            for _ in range(5):
                logger.info("item", "商品", expected=str(index))
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(20)))
    rows = records(output)
    assert [r["seq"] for r in rows] == list(range(1, 101))
    assert all(r["fields"]["productId"] == r["fields"]["expected"] for r in rows)


def test_configure_is_idempotent_and_levels(output):
    logger = log.get_logger("test")
    for _ in range(3):
        log.configure(format="json", level="WARNING", stream=output)
    logger.info("hidden", "隐藏")
    logger.warning("visible", "显示")
    assert len(records(output)) == 1
    assert records(output)[0]["seq"] == 1


def test_all_sdk_loggers_are_process_logs_in_json_and_text(output):
    for category in (None, "SYSTEM", "BUSINESS"):
        logger = log.get_logger("test") if category is None else log.get_logger("test", category=category)
        logger.info("test.event", "测试")
    assert all(row["logSource"] == "PROCESS" and "category" not in row for row in records(output))
    output.seek(0); output.truncate()
    log.configure(format="text", stream=output)
    log.get_logger("test", "SYSTEM").info("ready", "准备完成")
    assert "PROCESS" in output.getvalue()
    assert "SYSTEM" not in output.getvalue()


def test_closed_stream_does_not_replace_exception():
    stream = StringIO()
    stream.close()
    log.configure(stream=stream)
    try:
        with pytest.raises(ValueError, match="original"):
            with log.get_logger("test").step("test", "测试"):
                raise ValueError("original")
    finally:
        log.configure()


def test_recursive_and_non_json_values(output):
    value = {}
    value["self"] = value
    log.get_logger("test").info("event", "信息", nested=value, price=float("nan"), otpCode="123456")
    data = records(output)[0]["fields"]
    assert data["otpCode"] == "***"
    assert data["price"] == "nan"
    assert "max-depth" in output.getvalue()


@pytest.fixture
def launched(monkeypatch):
    process = Mock()
    process.poll.return_value = None
    page = Mock()
    monkeypatch.setattr(browser, "_executable", lambda c: "chrome")
    monkeypatch.setattr(browser, "_in_use", lambda p: False)
    monkeypatch.setattr(browser, "_launch", lambda *a: (process, 12345))
    monkeypatch.setattr(browser, "_connect", lambda *a: page)
    return process, page


def test_close_owned_browser_on_business_exception(tmp_path, launched):
    process, page = launched
    with pytest.raises(RuntimeError):
        with browser.open({"profileDir": str(tmp_path), "keepOpen": False}) as session:
            assert session.page is page
            raise RuntimeError("failure")
    page.quit.assert_called_once_with(force=False)
    process.wait.assert_called_once_with(timeout=10)
    process.terminate.assert_not_called()


def test_keep_open_and_profile_lock(tmp_path, launched):
    process, page = launched
    with browser.open({"profileDir": str(tmp_path)}) as session:
        with pytest.raises(browser.BrowserError) as error:
            with browser.open({"profileDir": str(tmp_path)}):
                pass
        assert error.value.code == "BROWSER_PROFILE_BUSY"
    page.quit.assert_not_called()
    process.terminate.assert_not_called()


def test_startup_failure_cleans_up_and_releases_lock(tmp_path, launched, monkeypatch):
    process, page = launched
    monkeypatch.setattr(browser, "_connect", Mock(side_effect=RuntimeError("connect failed")))
    with pytest.raises(RuntimeError):
        with browser.open({"profileDir": str(tmp_path)}):
            pass
    process.terminate.assert_called_once()
    with browser._profile_lock(tmp_path):
        pass


def test_existing_profile_process_rejected(tmp_path, launched, monkeypatch):
    monkeypatch.setattr(browser, "_in_use", lambda p: True)
    with pytest.raises(browser.BrowserError) as error:
        with browser.open({"profileDir": str(tmp_path)}):
            pass
    assert error.value.code == "BROWSER_PROFILE_BUSY"


@pytest.mark.parametrize("config", [{"mode": "attach"}, {"keepOpen": "false"}, {"startupTimeoutSeconds": float("nan")}, {"headless": 1}])
def test_invalid_browser_configuration(config):
    with pytest.raises(browser.BrowserError):
        with browser.open(config):
            pass


def test_process_profile_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(browser.psutil, "process_iter", lambda *a: [SimpleNamespace(info={"cmdline": ["chrome", "--user-data-dir=" + str(tmp_path)]})])
    assert browser._in_use(tmp_path.resolve())


def test_missing_explicit_browser_is_not_silently_ignored(tmp_path):
    with pytest.raises(browser.BrowserError) as error:
        browser._executable({"executablePath": str(tmp_path / "missing.exe")})
    assert error.value.code == "BROWSER_NOT_FOUND"


def test_connection_matches_real_headless_mode(monkeypatch):
    import DrissionPage
    from unittest.mock import MagicMock
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({"webSocketDebuggerUrl": "ws://local", "User-Agent": "HeadlessChrome/152"}).encode()
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(browser, "build_opener", lambda *a: opener)
    captured = []
    monkeypatch.setattr(DrissionPage, "ChromiumPage", lambda opts: captured.append(opts) or "page")
    process = Mock()
    process.poll.return_value = None
    assert browser._connect(process, 12345, 3) == "page"
    assert captured[0].is_headless is True
    assert captured[0].is_existing_only is True
