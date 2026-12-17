import json
from pathlib import Path
import sys


def test_kuaishou_uses_common_profile_instead_of_phone_directory(tmp_path,monkeypatch):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
    import main
    from rpa_sdk import profiles
    from kuaishou_sale.shops import ShopProfile
    spec={'managedProfile':True,'profileId':'01KAAAAAAA0000000000000000','originType':'003',
          'browserType':'sincerely','generation':1,'environmentRevision':1,'serviceScope':'https://center.test'}
    source=tmp_path/'spec.json';source.write_text(json.dumps(spec))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(source));monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    paths=[]
    class Driver:
        def quit(self):pass
    monkeypatch.setattr(main,'undriver_detection',lambda path:paths.append(path) or Driver())
    monkeypatch.setattr(main,'Driver',lambda browser:browser)
    legacy=ShopProfile(shop_name='Test',phone='13800138000',role='staff',profile_dir=str(tmp_path/'legacy'))
    bot=main.KuaishouSale(tmp_path/'input.xlsx',60,shop_profile=legacy)
    bot.browser.quit()
    assert paths==[str(profiles.describe(spec).path)]
    assert not (tmp_path/'legacy').exists()


def test_managed_credentials_override_task_and_environment(tmp_path, monkeypatch):
    from rpa_sdk import profiles
    from kuaishou_sale.shops import sms_profile

    spec = {"managedProfile": True, "profileId": "01KAAAAAAA0000000000000000",
            "originType": "003", "shopName": "目标店", "platform": "ks",
            "browserType": "sincerely", "generation": 1, "environmentRevision": 1,
            "serviceScope": "https://center.test"}
    source = tmp_path / "spec.json"
    source.write_text(json.dumps(spec))
    login = tmp_path / "shop-login.json"
    login.write_text(json.dumps({"originType": "003", "configured": True,
                                 "loginMethod": "SMS", "loginPhone": "+8613800138000", "otpChannelId": "ks-device",
                                 "password": "test-only-value"}))
    monkeypatch.setenv("RPA_BROWSER_SPEC_FILE", str(source))
    monkeypatch.setenv("RPA_SHOP_LOGIN_FILE", str(login))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    monkeypatch.setenv("KS_LOGIN_PHONE", "13900139000")
    monkeypatch.setenv("KS_OTP_CHANNEL_ID", "env-channel")
    inputs = {"shopName": "其他店", "loginPhone": "13700137000", "otpChannelId": "task"}
    profile = sms_profile(inputs, profiles.managed())
    assert profile.shop_name == "目标店"
    assert profile.profile_dir == str(profiles.describe(spec).path)
    assert (profile.phone, profile.channel_id) == ("13800138000", "ks-device")
    assert "test-only-value" not in repr(profile)
    assert not login.exists()
    login.write_text(json.dumps({"originType": "003", "configured": True, "loginMethod": "MANUAL"}))
    manual = sms_profile(inputs, spec)
    assert not manual.phone and not manual.channel_id
    for account, expected in [("13800138000", "13800138000"), ("员工姓名", "")]:
        login.write_text(json.dumps({"originType": "003", "configured": True,
                                     "loginMethod": "PASSWORD", "loginAccount": account,
                                     "password": "fixture-only", "loginPhone": "13900139000"}))
        interactive = sms_profile(inputs, spec)
        assert interactive.manual_sms and interactive.phone == expected
        assert not interactive.channel_id and not login.exists()
        assert "fixture-only" not in repr(interactive)
    monkeypatch.delenv("RPA_SHOP_LOGIN_FILE")
    assert not sms_profile(inputs, spec).phone


def test_sms_profile_isolates_local_phones():
    from kuaishou_sale.shops import sms_profile
    first = sms_profile({"loginPhone": "13800138000", "otpChannelId": "ks"}, None)
    second = sms_profile({"loginPhone": "13900139000"}, None)
    assert first.profile_dir != second.profile_dir
    assert first.channel_id == "ks"
    assert first.phone not in first.profile_dir and first.phone not in repr(first)
