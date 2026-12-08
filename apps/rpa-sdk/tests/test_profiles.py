import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SPEC = {
    'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
    'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
    'serviceScope': 'https://center.test',
}


def test_independent_consumers_share_directory_and_keep_data(tmp_path):
    from rpa_sdk import profiles
    with profiles.session(SPEC, root=tmp_path) as first:
        (first.path / 'login-test-marker').write_text('kept')
        original = first.path
    with profiles.session(SPEC, root=tmp_path) as second:
        assert second.path == original
        assert (second.path / 'login-test-marker').read_text() == 'kept'
    other = {**SPEC, 'profileId': '01KBBBBBBB0000000000000000', 'originType': '004'}
    with profiles.session(other, root=tmp_path) as third:
        assert third.path != original
        assert not (third.path / 'login-test-marker').exists()


def test_real_process_cannot_use_an_occupied_profile(tmp_path):
    from rpa_sdk import profiles
    program = """import json,sys
from rpa_sdk import profiles
try:
    with profiles.session(json.loads(sys.argv[1]),root=sys.argv[2]): pass
except profiles.ProfileError as e:
    print(e.code)
    sys.exit(7)
"""
    with profiles.session(SPEC, root=tmp_path):
        run = subprocess.run([sys.executable, '-c', program, json.dumps(SPEC), str(tmp_path)],
                             capture_output=True, text=True, timeout=15)
    assert run.returncode == 7
    assert run.stdout.strip() == 'BROWSER_PROFILE_BUSY'


def test_legacy_directory_can_be_registered_without_copy_or_loss(tmp_path):
    from rpa_sdk import profiles
    old = tmp_path / 'old-browser-data'
    old.mkdir()
    (old / 'marker').write_text('existing')
    profiles.register_existing(SPEC, old, root=tmp_path / 'registry')
    with profiles.session(SPEC, root=tmp_path / 'registry') as profile:
        assert profile.path == old.resolve()
        assert (profile.path / 'marker').read_text() == 'existing'
    with pytest.raises(profiles.ProfileError, match='PROFILE_DIRECTORY_CONFLICT'):
        profiles.register_existing({**SPEC, 'originType': 'another', 'profileId': '01KBBBBBBB0000000000000000'}, old,
                                   root=tmp_path / 'registry')


@pytest.mark.parametrize('bad', [
    {'profileId': '../escape'}, {'generation': 0}, {'generation': True},
    {'browserType': 'edge'}, {'originType': ''}, {'serviceScope': 'file:///local'},
    {'environmentRevision': -1},
])
def test_invalid_profile_context_does_not_create_directory(tmp_path, bad):
    from rpa_sdk import profiles
    with pytest.raises(profiles.ProfileError):
        with profiles.session({**SPEC, **bad}, root=tmp_path / 'not-created'):
            pass
    assert not (tmp_path / 'not-created').exists()


def test_profile_identity_cannot_be_reassigned(tmp_path):
    from rpa_sdk import profiles
    with profiles.session(SPEC, root=tmp_path):
        pass
    with pytest.raises(profiles.ProfileError, match='PROFILE_IDENTITY_CONFLICT'):
        with profiles.session({**SPEC, 'originType': 'another'}, root=tmp_path):
            pass


def test_managed_browser_does_not_allow_flow_to_override_directory(tmp_path, monkeypatch):
    from rpa_sdk import browser
    spec = tmp_path / 'browser.json'
    spec.write_text(json.dumps(SPEC))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(spec))
    with pytest.raises(RuntimeError, match='PROFILE_CONTEXT_OVERRIDE'):
        with browser.open({'profileDir': str(tmp_path / 'other')}):
            pass


def test_selenium_adapter_holds_profile_until_driver_quits(tmp_path, monkeypatch):
    from rpa_sdk import profiles
    spec=tmp_path/'spec.json';spec.write_text(json.dumps(SPEC))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(spec))
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    class Driver:
        def quit(self):
            self.closed=True
    driver=profiles.start_selenium(lambda path: Driver())
    with pytest.raises(profiles.ProfileError,match='BROWSER_PROFILE_BUSY'):
        with profiles.session(SPEC):pass
    driver.quit()
    assert driver.closed
    with profiles.session(SPEC):pass


def test_login_context_applies_current_shop_and_removes_ephemeral_file(tmp_path,monkeypatch):
    from rpa_sdk import profiles
    spec=tmp_path/'spec.json';spec.write_text(json.dumps({**SPEC,'shopName':'Expected shop','platform':'jd'}))
    login=tmp_path/'login.json';login.write_text(json.dumps({'configured':True,'originType':'003','loginMethod':'PASSWORD','loginAccount':'account',
        'password':'temporary-secret','loginPhone':'13800138000','otpChannelId':'channel-test'}))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(spec));monkeypatch.setenv('RPA_SHOP_LOGIN_FILE',str(login))
    monkeypatch.setenv('JD_OTP_CHANNEL_ID','')
    values=profiles.apply_login_config({'excelPath':'input.xlsx'})
    assert values['shopName']=='Expected shop' and values['loginPassword']=='temporary-secret'
    assert values['originType']=='003'
    assert not login.exists()
    assert os.environ['JD_OTP_CHANNEL_ID']=='channel-test'


def test_shop_sdk_reads_current_lease_account_once_and_hides_secrets(tmp_path,monkeypatch):
    from rpa_sdk.shop import current_account
    spec=tmp_path/'spec.json';spec.write_text(json.dumps({**SPEC,'shopName':'当前拼多多店','platform':'pdd'}))
    login=tmp_path/'login.json';login.write_text(json.dumps({'configured':True,'originType':'003',
        'loginMethod':'PASSWORD','loginAccount':'pdd-account','password':'never-print-this','loginPhone':''}))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(spec));monkeypatch.setenv('RPA_SHOP_LOGIN_FILE',str(login))
    account=current_account()
    assert (account.origin_type,account.shop_name,account.platform)==('003','当前拼多多店','pdd')
    assert account.login_method=='PASSWORD' and account.login_account=='pdd-account'
    assert account.password=='never-print-this'
    assert 'never-print-this' not in repr(account) and 'pdd-account' not in repr(account)
    assert not login.exists()
