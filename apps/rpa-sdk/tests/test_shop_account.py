import json
import os
from dataclasses import FrozenInstanceError

import pytest

from rpa_sdk import shop
from rpa_sdk.shop import ShopAccountError


def test_reads_lease_scoped_current_shop_account_once_and_redacts_repr(tmp_path, monkeypatch):
    spec = tmp_path / 'browser.json'
    login = tmp_path / 'login.json'
    spec.write_text(json.dumps({
        'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
        'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
        'serviceScope': 'https://rpa.test', 'shopName': '测试拼多多店', 'platform': 'pdd',
    }), encoding='utf-8')
    login.write_text(json.dumps({
        'configured': True, 'originType': '003', 'loginMethod': 'PASSWORD',
        'loginAccount': 'pdd-account', 'password': 'never-print-this-secret',
        'loginPhone': '', 'otpChannelId': None,
    }), encoding='utf-8')
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(spec))
    monkeypatch.setenv('RPA_SHOP_LOGIN_FILE', str(login))

    account = shop.current_account()

    assert account.platform == 'pdd'
    assert account.origin_type == '003'
    assert account.shop_name == '测试拼多多店'
    assert account.login_method == 'PASSWORD'
    assert account.login_account == 'pdd-account'
    assert account.password == 'never-print-this-secret'
    assert 'never-print-this-secret' not in repr(account)
    assert not login.exists()
    with pytest.raises(FrozenInstanceError):
        account.login_account = 'changed'


def test_missing_optional_shop_context_returns_none_and_required_fails(monkeypatch):
    monkeypatch.delenv('RPA_BROWSER_SPEC_FILE', raising=False)
    monkeypatch.delenv('RPA_SHOP_LOGIN_FILE', raising=False)
    assert shop.current_account(required=False) is None
    with pytest.raises(ShopAccountError, match='SHOP_CONTEXT_REQUIRED'):
        shop.current_account()


def test_invalid_or_wrong_shop_context_is_removed_without_exposing_secrets(tmp_path, monkeypatch):
    spec = tmp_path / 'browser.json'
    login = tmp_path / 'login.json'
    spec.write_text(json.dumps({
        'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
        'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
        'serviceScope': 'https://rpa.test', 'shopName': '测试拼多多店', 'platform': 'pdd',
    }), encoding='utf-8')
    login.write_text(json.dumps({'configured': True, 'originType': '010', 'password': 'secret'}), encoding='utf-8')
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(spec))
    monkeypatch.setenv('RPA_SHOP_LOGIN_FILE', str(login))
    with pytest.raises(ShopAccountError, match='SHOP_LOGIN_CONTEXT_INVALID') as error:
        shop.current_account()
    assert 'secret' not in str(error.value)
    assert not login.exists()


def test_unconfigured_context_file_is_consumed_as_no_account(tmp_path, monkeypatch):
    spec = tmp_path / 'browser.json'
    login = tmp_path / 'login.json'
    spec.write_text(json.dumps({
        'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
        'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
        'serviceScope': 'https://rpa.test', 'shopName': '测试拼多多店', 'platform': 'pdd',
    }), encoding='utf-8')
    login.write_text(json.dumps({'configured': False, 'originType': '003'}), encoding='utf-8')
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(spec))
    monkeypatch.setenv('RPA_SHOP_LOGIN_FILE', str(login))
    assert shop.current_account(required=False) is None
    assert not login.exists()
