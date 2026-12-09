import importlib.util
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from common.utils import moli


def load_main():
    spec = importlib.util.spec_from_file_location("pdd_moli_main", ROOT / "src/main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_explicit_binary_does_not_fall_back(monkeypatch, tmp_path):
    monkeypatch.setenv("MOLI_BINARY", str(tmp_path / "missing.exe"))
    with pytest.raises(RuntimeError, match="MOLI_BINARY"):
        moli.resolve_binary()


def test_missing_cookie_fails_before_start(monkeypatch, tmp_path):
    monkeypatch.setattr(moli, "resolve_binary", lambda: "moli.exe")
    monkeypatch.setenv("MOLI_COOKIE_FILE", str(tmp_path / "missing.cookies"))
    popen = Mock()
    monkeypatch.setattr(moli.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError, match="MOLI_COOKIE_FILE"):
        moli.MoliService().start()
    popen.assert_not_called()


@pytest.mark.parametrize("early_exit", [False, True])
def test_unready_service_is_cleaned_up(monkeypatch, tmp_path, early_exit):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MOLI_COOKIE_FILE", raising=False)
    monkeypatch.delenv("MOLI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(moli, "resolve_binary", lambda: "moli.exe")
    process = Mock()
    process.poll.return_value = 1 if early_exit else None
    monkeypatch.setattr(moli.subprocess, "Popen", Mock(return_value=process))
    connection = Mock()
    connection.request.side_effect = OSError("not ready")
    monkeypatch.setattr(moli.http.client, "HTTPConnection", Mock(return_value=connection))
    service = moli.MoliService(startup_timeout=0.01)
    with pytest.raises(RuntimeError):
        service.start()
    assert service.log_file is None
    if not early_exit:
        process.terminate.assert_called_once()
        process.wait.assert_called_once()


def test_remote_session_failure_stops_owned_service(monkeypatch):
    service = Mock()
    service.start.return_value = "http://127.0.0.1:9222"
    monkeypatch.setattr(moli.WebDriver, "__init__", Mock(side_effect=RuntimeError("session failure")))
    with pytest.raises(RuntimeError, match="session failure"):
        moli.MoliDriver(service)
    service.close.assert_called_once()


def test_quit_failure_still_cleans_service_and_is_idempotent(monkeypatch):
    driver = object.__new__(moli.MoliDriver)
    driver._closed = False
    driver.session_id = "session"
    driver.moli_service = Mock()
    monkeypatch.setattr(moli.WebDriver, "quit", Mock(side_effect=OSError("disconnected")))
    with pytest.raises(OSError):
        driver.quit()
    driver.quit()
    driver.moli_service.close.assert_called_once()


def test_stubborn_service_is_killed():
    service = moli.MoliService()
    service.process = Mock()
    service.process.poll.return_value = None
    service.process.wait.side_effect = [subprocess.TimeoutExpired("moli", 5), None]
    service.close()
    service.process.kill.assert_called_once()


def test_flow_uses_moli_factory(monkeypatch):
    main = load_main()
    browser = Mock()
    factory = Mock(return_value=browser)
    monkeypatch.setattr(main, "create_moli_browser", factory)
    flow = main.PddSale(Path("products.xlsx"))
    assert flow.browser is browser
    factory.assert_called_once_with()


def test_pdd_flow_reads_current_shop_account_and_checks_active_merchant(monkeypatch):
    main = load_main()
    from rpa_sdk.shop import ShopAccount

    account = ShopAccount(
        origin_type='003', shop_name='拼多多测试店', platform='pdd',
        login_method='PASSWORD', login_account='test-account', password='private-password',
    )
    flow = object.__new__(main.PddSale)
    monkeypatch.setattr(main, 'current_account', lambda *, required: account)
    flow.current_shop_account = flow.read_current_shop_account()
    assert flow.current_shop_account is account
    flow.validate_current_shop('拼多多测试店')
    with pytest.raises(RuntimeError, match='当前店铺与登录配置不一致'):
        flow.validate_current_shop('其他店铺')
    account = account.__class__(
        origin_type='003', shop_name='拼多多测试店', platform='jd',
        login_method='PASSWORD', login_account='test-account', password='private-password',
    )
    flow.current_shop_account = account
    with pytest.raises(RuntimeError, match='当前店铺平台与拼多多流程不一致'):
        flow.validate_current_shop('拼多多测试店')


def test_pdd_flow_reads_shop_account_from_agent_lease_file(tmp_path, monkeypatch):
    main = load_main()
    spec = tmp_path / 'browser.json'
    login = tmp_path / 'login.json'
    spec.write_text(__import__('json').dumps({
        'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
        'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
        'serviceScope': 'https://rpa.test', 'shopName': '拼多多测试店', 'platform': 'pdd',
    }), encoding='utf-8')
    login.write_text(__import__('json').dumps({
        'configured': True, 'originType': '003', 'loginMethod': 'PASSWORD',
        'loginAccount': 'merchant-test', 'password': 'must-not-be-logged',
        'loginPhone': '', 'otpChannelId': None,
    }), encoding='utf-8')
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(spec))
    monkeypatch.setenv('RPA_SHOP_LOGIN_FILE', str(login))
    flow = object.__new__(main.PddSale)
    account = flow.read_current_shop_account()
    flow.current_shop_account = account
    assert account.origin_type == '003'
    assert account.shop_name == '拼多多测试店'
    assert account.login_account == 'merchant-test'
    assert account.password == 'must-not-be-logged'
    assert 'must-not-be-logged' not in repr(account)
    assert not login.exists()
    flow.validate_current_shop(' 拼多多测试店 ')


@pytest.mark.parametrize("url,links,ready", [
    ("https://mms.pinduoduo.com/login", [Mock()], False),
    ("https://mms.pinduoduo.com/home", [], False),
    ("https://mms.pinduoduo.com/home", [Mock()], True),
    ("https://example.com/home", [Mock()], False),
])
def test_login_requires_merchant_route_and_navigation(monkeypatch, url, links, ready):
    main = load_main()
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.support.ui import WebDriverWait

    flow = object.__new__(main.PddSale)
    flow.browser = Mock(current_url=url)
    flow.browser.find_elements.return_value = links
    flow.wait_login_seconds = 30

    def immediate_wait(_self, condition):
        if not condition(flow.browser):
            raise TimeoutException()
        return True

    monkeypatch.setattr(WebDriverWait, "until", immediate_wait)
    assert flow.wait_for_login() is ready


@pytest.mark.parametrize("input_exists", [True, False])
def test_preview_upload_uses_file_input(monkeypatch, tmp_path, input_exists):
    main = load_main()
    from pdd_sale import base_flow

    monkeypatch.setattr(base_flow.time, "sleep", lambda _seconds: None)
    flow = object.__new__(main.PddSale)
    flow.browser = Mock()
    flow.driver = Mock()
    flow.driver.doesWebElementExist.return_value = True
    flow.firstimage = str(tmp_path / "first.jpg")
    flow.error_message = ""
    flow.safe_click = Mock(return_value=True)
    upload = Mock()
    flow.wait_for_element = Mock(side_effect=[Mock(), upload if input_exists else None])
    assert flow.set_preview_image(1) is input_exists
    if input_exists:
        upload.send_keys.assert_called_once_with(str(Path(flow.firstimage).resolve()))
    else:
        assert flow.error_message == "预览图上传控件未找到"
    assert not any("选择图片" in str(call) for call in flow.safe_click.call_args_list)
