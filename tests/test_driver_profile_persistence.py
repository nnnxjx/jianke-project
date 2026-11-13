from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from src.common.utils import driver as driver_module


def test_undriver_detection_uses_persistent_profile_and_clean_shutdown(
    monkeypatch, tmp_path
) -> None:
    captured = {}

    class FakeOptions:
        def __init__(self) -> None:
            self.arguments = []
            self.binary_location = ""

        def add_argument(self, value: str) -> None:
            self.arguments.append(value)

        def add_experimental_option(self, name: str, value) -> None:
            captured.setdefault("experimental_options", {})[name] = value

    class FakeBrowser:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def maximize_window(self) -> None:
            captured["maximized"] = True

    chromium_path = tmp_path / "Chromium" / "Application" / "chrome.exe"
    chromium_path.parent.mkdir(parents=True)
    chromium_path.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(
        driver_module, "_get_chromedriver_path", lambda _path: "chromedriver.exe"
    )
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        SimpleNamespace(ChromeOptions=FakeOptions, Chrome=FakeBrowser),
    )

    driver_module.undriver_detection("tmall_prescription_default")

    assert captured["user_data_dir"] == str(
        tmp_path / "Chromium" / "tmall_prescription_default"
    )
    assert captured["use_subprocess"] is True
    assert not any(
        argument.startswith("--user-data-dir=")
        for argument in captured["options"].arguments
    )
    assert captured["maximized"] is True


@pytest.mark.parametrize("allow_third_party_cookies", [False, True])
@pytest.mark.parametrize(
    "cookie_site_exceptions",
    [
        (),
        ("https://[*.]taobao.com,https://sell.publish.tmall.com",),
        (
            "https://[*.]taobao.com,https://sell.publish.tmall.com",
            "https://[*.]taobao.com,https://example.com",
        ),
    ],
)
def test_undriver_detection_can_allow_third_party_cookies_and_restore_session(
    monkeypatch, tmp_path, allow_third_party_cookies, cookie_site_exceptions
) -> None:
    captured = {}

    class FakeOptions:
        def __init__(self) -> None:
            self.arguments = []
            self.binary_location = ""

        def add_argument(self, value: str) -> None:
            self.arguments.append(value)

        def add_experimental_option(self, name: str, value) -> None:
            captured[name] = value

    class FakeBrowser:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def maximize_window(self) -> None:
            pass

    chromium_path = tmp_path / "Chromium" / "Application" / "chrome.exe"
    chromium_path.parent.mkdir(parents=True)
    chromium_path.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(
        driver_module, "_get_chromedriver_path", lambda _path: "chromedriver.exe"
    )
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        SimpleNamespace(ChromeOptions=FakeOptions, Chrome=FakeBrowser),
    )

    driver_module.undriver_detection(
        "tmall_prescription_default",
        allow_third_party_cookies=allow_third_party_cookies,
        restore_session=True,
        cookie_site_exceptions=cookie_site_exceptions,
    )

    expected = {
        "profile.default_content_setting_values.popups": 1,
        "session.restore_on_startup": 1,
    }
    if allow_third_party_cookies:
        expected.update({
            "profile.default_content_setting_values.cookies": 1,
            "profile.cookie_controls_mode": 0,
            "profile.block_third_party_cookies": False,
        })
    if cookie_site_exceptions:
        expected["profile.content_settings.exceptions.cookies"] = {
            pattern: {"setting": 1} for pattern in cookie_site_exceptions
        }
    assert captured["prefs"] == expected


def test_repair_chromium_preferences_backs_up_invalid_json(tmp_path) -> None:
    profile = tmp_path / "Chromium" / "User Data"
    default = profile / "Default"
    default.mkdir(parents=True)
    preferences = default / "Preferences"
    preferences.write_text('{"profile":', encoding="latin1")

    driver_module._repair_chromium_preferences(str(profile))

    assert preferences.read_text(encoding="latin1") == "{}"
    backups = list(default.glob("Preferences.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="latin1") == '{"profile":'


def test_repair_chromium_preferences_keeps_valid_json(tmp_path) -> None:
    profile = tmp_path / "Chromium" / "User Data"
    default = profile / "Default"
    default.mkdir(parents=True)
    preferences = default / "Preferences"
    preferences.write_text('{"profile": {}}', encoding="latin1")

    driver_module._repair_chromium_preferences(str(profile))

    assert preferences.read_text(encoding="latin1") == '{"profile": {}}'
    assert not list(default.glob("Preferences.corrupt-*"))


def test_repair_chromium_preferences_rebuilds_abnormally_large_file(tmp_path) -> None:
    profile = tmp_path / "Chromium" / "User Data"
    default = profile / "Default"
    default.mkdir(parents=True)
    preferences = default / "Preferences"
    preferences.write_bytes(b"x" * (64 * 1024 * 1024 + 1))

    driver_module._repair_chromium_preferences(str(profile))

    assert preferences.read_text(encoding="latin1") == "{}"
    assert list(default.glob("Preferences.corrupt-*"))


def test_large_profile_clears_only_rebuildable_caches(tmp_path) -> None:
    profile = tmp_path / "Chromium" / "User Data"
    cache = profile / "Default" / "Cache"
    cache.mkdir(parents=True)
    (cache / "data").write_text("cache", encoding="ascii")
    cookies = profile / "Default" / "Cookies"
    cookies.write_text("login", encoding="ascii")

    driver_module._clear_rebuildable_chromium_caches(
        str(profile), 2 * 1024 * 1024 * 1024
    )

    assert cache.is_dir()
    assert not list(cache.iterdir())
    assert cookies.read_text(encoding="ascii") == "login"


def test_prepare_profile_removes_locks_only_when_no_chromium_process(
    monkeypatch, tmp_path
) -> None:
    profile = tmp_path / "Chromium" / "profile"
    profile.mkdir(parents=True)
    lock = profile / "SingletonLock"
    lock.write_text("stale", encoding="ascii")
    monkeypatch.setattr(driver_module.sys, "platform", "win32")

    class Result:
        returncode = 0
        stdout = '"C:\\Chromium\\Application\\chrome.exe" --user-data-dir="C:\\other"'
        stderr = ""

    monkeypatch.setattr(driver_module.subprocess, "run", lambda *args, **kwargs: Result())
    driver_module._prepare_chromium_profile(str(profile))

    assert not lock.exists()


def test_prepare_profile_rejects_live_profile_lock(monkeypatch, tmp_path) -> None:
    profile = tmp_path / "Chromium" / "profile"
    profile.mkdir(parents=True)
    lock = profile / "SingletonLock"
    lock.write_text("live", encoding="ascii")
    monkeypatch.setattr(driver_module.sys, "platform", "win32")

    class Result:
        returncode = 0
        stdout = f'chrome.exe --user-data-dir="{profile}"'
        stderr = ""

    monkeypatch.setattr(driver_module.subprocess, "run", lambda *args, **kwargs: Result())
    with pytest.raises(RuntimeError, match="正在使用用户目录"):
        driver_module._prepare_chromium_profile(str(profile))
    assert lock.exists()


def test_undriver_detection_logs_driver_resolution_failure(monkeypatch, tmp_path, caplog) -> None:
    class FakeOptions:
        binary_location = ""

        def add_argument(self, _value: str) -> None:
            pass

        def add_experimental_option(self, _name: str, _value) -> None:
            pass

    chromium_path = tmp_path / "Chromium" / "Application" / "chrome.exe"
    chromium_path.parent.mkdir(parents=True)
    chromium_path.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        SimpleNamespace(ChromeOptions=FakeOptions),
    )
    monkeypatch.setattr(
        driver_module,
        "_get_chromedriver_path",
        lambda _path: (_ for _ in ()).throw(RuntimeError("driver mismatch")),
    )

    with caplog.at_level("INFO", logger="douyin_prescription.browser"):
        try:
            driver_module.undriver_detection("diagnostic-profile")
        except RuntimeError:
            pass
        else:
            raise AssertionError("driver resolution failure must be raised")

    assert "chromedriver resolution failed" in caplog.text
    assert "driver mismatch" in caplog.text
