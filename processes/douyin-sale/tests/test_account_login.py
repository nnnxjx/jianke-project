from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from douyin_sale import account_login as login


def element(text=""):
    return Mock(text=text, is_displayed=Mock(return_value=True),
                is_enabled=Mock(return_value=True))


@pytest.mark.parametrize("outcome,expected", [
    ("home", None),
    ("picked", None),
    ("wrong_shop", "SHOP_MISMATCH"),
    ("rejected", "LOGIN_CREDENTIALS_REJECTED"),
    ("challenge", "LOGIN_TIMEOUT"),
    ("untrusted", "LOGIN_FORM_UNAVAILABLE"),
])
def test_account_login(outcome, expected, monkeypatch):
    class ImmediateWait:
        def __init__(self, browser, timeout, **kwargs):
            self.browser = browser

        def until(self, ready):
            for _ in range(5):
                if ready(self.browser):
                    return
            raise login.TimeoutException()

    monkeypatch.setattr(login, "WebDriverWait", ImmediateWait)
    browser = Mock(current_url="https://fxg.jinritemai.com/login/common")
    fields = {login.EMAIL: [element()], login.PASSWORD: [element()], "submit": [element()]}
    if outcome == "home":
        fields["home"] = [element()]
    if outcome == "untrusted":
        browser.current_url = "https://fxg.jinritemai.com.example.invalid/login/common"
    browser.find_elements.side_effect = lambda by, selector: fields.get(selector, [])
    submit = fields["submit"][0]

    def after_submit():
        if outcome == "rejected":
            fields["[role='alert'], [class*='error'], [class*='Error']"] = [element("密码错误")]
        if outcome in {"picked", "wrong_shop"}:
            card = element()
            card.find_elements.return_value = [element("目标店铺" if outcome == "picked" else "其他店铺")]
            card.click.side_effect = lambda: fields.update({"home": [element()]})
            fields[login.SHOP_CARD] = [card]

    submit.click.side_effect = after_submit
    account = SimpleNamespace(login_account="fixture@example.invalid", password="fixture-password")
    trace = Mock()

    def run():
        login.ensure_account_login(
            browser, account, target_shop="目标店铺", timeout=0.6,
            home_xpath="home", submit_xpath="submit", log=trace,
        )

    if expected:
        with pytest.raises(login.LoginError) as failure:
            run()
        assert failure.value.code == expected
    else:
        run()
    if outcome in {"home", "untrusted"}:
        fields[login.PASSWORD][0].send_keys.assert_not_called()
        submit.click.assert_not_called()
    else:
        fields[login.EMAIL][0].send_keys.assert_called_once_with(account.login_account)
        fields[login.PASSWORD][0].send_keys.assert_called_once_with(account.password)
        submit.click.assert_called_once()
    assert account.password not in str(trace.mock_calls)
