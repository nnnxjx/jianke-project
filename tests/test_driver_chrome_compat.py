import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.append(str(SRC))

from src.common.utils import driver


def test_get_browser_major_version_prefers_executable_version_over_newer_folder(
    tmp_path, monkeypatch
):
    install_dir = tmp_path / "Application"
    install_dir.mkdir()
    (install_dir / "150.0.7871.127").mkdir()
    (install_dir / "151.0.7922.72").mkdir()
    chrome_exe = install_dir / "chrome.exe"
    chrome_exe.write_bytes(b"")

    monkeypatch.setattr(
        driver,
        "_get_browser_full_version",
        lambda exe_path: "150.0.7871.127",
    )

    assert driver._get_browser_major_version(str(chrome_exe)) == "150"


def test_pick_cft_download_url_prefers_browser_build_branch():
    versions = [
        {
            "version": "150.0.7871.0",
            "downloads": {
                "chromedriver": [
                    {"platform": "win64", "url": "https://example.com/7871.0.zip"}
                ]
            },
        },
        {
            "version": "150.0.7871.124",
            "downloads": {
                "chromedriver": [
                    {
                        "platform": "win64",
                        "url": "https://example.com/7871.124.zip",
                    }
                ]
            },
        },
        {
            "version": "150.0.7880.4",
            "downloads": {
                "chromedriver": [
                    {"platform": "win64", "url": "https://example.com/7880.4.zip"}
                ]
            },
        },
    ]

    url = driver._pick_cft_download_url(
        versions,
        major="150",
        os_type="win64",
        browser_version="150.0.7871.127",
    )

    assert url == "https://example.com/7871.124.zip"


def _fake_zip_reader(monkeypatch):
    class FakeZipFile:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def namelist(self):
            return ["chromedriver-win64/chromedriver.exe"]

        def open(self, member):
            assert member == "chromedriver-win64/chromedriver.exe"

            @contextmanager
            def reader():
                class FakeReader:
                    def __init__(self):
                        self._sent = False

                    def read(self, size=-1):
                        if self._sent:
                            return b""
                        self._sent = True
                        return b"chrome-driver-binary"

                yield FakeReader()

            return reader()

    monkeypatch.setattr(driver.zipfile, "ZipFile", FakeZipFile)


def test_download_chromedriver_from_cft_prefers_direct_public_storage(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    captured = {}

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "versions": [
                    {
                        "version": "148.0.7778.97",
                        "downloads": {
                            "chromedriver": [
                                {
                                    "platform": "win64",
                                    "url": "https://metadata.example/chromedriver-win64.zip",
                                }
                            ]
                        },
                    }
                ]
            }

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):
            return FakeResponse(b'{"versions": []}')
        captured["url"] = url
        return FakeResponse(b"PK\x03\x04")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver, "_pick_cft_download_url", lambda versions, major, os_type: "ignored"
    )
    monkeypatch.setattr(
        driver, "_get_browser_full_version", lambda exe_path: "148.0.7778.97"
    )
    _fake_zip_reader(monkeypatch)

    resolved = driver._download_chromedriver_from_cft(
        major="148", os_type="win64", target_path=str(target)
    )

    assert resolved == str(target)
    assert captured["url"] == (
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip"
    )
    assert target.read_bytes() == b"chrome-driver-binary"


def test_download_chromedriver_from_cft_falls_back_to_storage_after_npmmirror_failure(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    archive_calls = []

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "versions": [
                    {
                        "version": "148.0.7778.97",
                        "downloads": {
                            "chromedriver": [
                                {
                                    "platform": "win64",
                                    "url": "https://metadata.example/chromedriver-win64.zip",
                                }
                            ]
                        },
                    }
                ]
            }

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):
            return FakeResponse(b'{"versions": []}')
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_pick_cft_download_url",
        lambda versions,
        major,
        os_type: "https://metadata.example/chromedriver-win64.zip",
    )
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or (
            Path(target_path).write_bytes(b"PK\x03\x04")
            if "storage.googleapis.com" in url
            else (_ for _ in ()).throw(RuntimeError("powershell blocked"))
        ),
    )
    _fake_zip_reader(monkeypatch)

    resolved = driver._download_chromedriver_from_cft(
        major="148", os_type="win64", target_path=str(target)
    )

    assert resolved == str(target)
    assert archive_calls == [
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
        "https://storage.googleapis.com/chrome-for-testing-public/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
    ]
    assert target.read_bytes() == b"chrome-driver-binary"


def test_download_chromedriver_from_cft_falls_back_to_metadata_url_after_direct_failure(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    archive_calls = []

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "versions": [
                    {
                        "version": "148.0.7778.97",
                        "downloads": {
                            "chromedriver": [
                                {
                                    "platform": "win64",
                                    "url": "https://metadata.example/chromedriver-win64.zip",
                                }
                            ]
                        },
                    }
                ]
            }

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):
            return FakeResponse(b'{"versions": []}')
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_pick_cft_download_url",
        lambda versions,
        major,
        os_type: "https://metadata.example/chromedriver-win64.zip",
    )
    monkeypatch.setattr(
        driver, "_get_browser_full_version", lambda exe_path: "148.0.7778.97"
    )
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or (_ for _ in ()).throw(RuntimeError("powershell blocked")),
    )
    _fake_zip_reader(monkeypatch)

    with pytest.raises(RuntimeError, match="metadata.example"):
        driver._download_chromedriver_from_cft(
            major="148", os_type="win64", target_path=str(target)
        )

    assert archive_calls == [
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
        "https://storage.googleapis.com/chrome-for-testing-public/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
        "https://metadata.example/chromedriver-win64.zip",
    ]


def test_download_chromedriver_from_cft_uses_powershell_recovery_when_requests_fail(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    archive_calls = []

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):

            class FakeResponse:
                def __init__(self, content):
                    self.content = content

                def raise_for_status(self):
                    return None

                def json(self):
                    return {
                        "versions": [
                            {
                                "version": "148.0.7778.97",
                                "downloads": {
                                    "chromedriver": [
                                        {
                                            "platform": "win64",
                                            "url": "https://metadata.example/chromedriver-win64.zip",
                                        }
                                    ]
                                },
                            }
                        ]
                    }

            return FakeResponse(b'{"versions": []}')
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_pick_cft_download_url",
        lambda versions,
        major,
        os_type: "https://metadata.example/chromedriver-win64.zip",
    )
    monkeypatch.setattr(
        driver, "_get_browser_full_version", lambda exe_path: "148.0.7778.97"
    )
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or Path(target_path).write_bytes(b"PK\x03\x04"),
    )
    _fake_zip_reader(monkeypatch)

    resolved = driver._download_chromedriver_from_cft(
        major="148", os_type="win64", target_path=str(target)
    )

    assert resolved == str(target)
    assert archive_calls == [
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip"
    ]


def test_download_chromedriver_from_cft_uses_storage_after_npmmirror_failure_when_powershell_recovers(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    archive_calls = []

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):

            class FakeResponse:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {
                        "versions": [
                            {
                                "version": "148.0.7778.97",
                                "downloads": {
                                    "chromedriver": [
                                        {
                                            "platform": "win64",
                                            "url": "https://metadata.example/chromedriver-win64.zip",
                                        }
                                    ]
                                },
                            }
                        ]
                    }

            return FakeResponse()
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_pick_cft_download_url",
        lambda versions,
        major,
        os_type: "https://metadata.example/chromedriver-win64.zip",
    )
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or (
            Path(target_path).write_bytes(b"PK\x03\x04")
            if "storage.googleapis.com" in url
            else (_ for _ in ()).throw(RuntimeError("powershell blocked"))
        ),
    )
    _fake_zip_reader(monkeypatch)

    resolved = driver._download_chromedriver_from_cft(
        major="148", os_type="win64", target_path=str(target)
    )

    assert resolved == str(target)
    assert archive_calls == [
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
        "https://storage.googleapis.com/chrome-for-testing-public/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
    ]


def test_download_chromedriver_from_cft_uses_npmmirror_after_primary_host_fails(
    tmp_path, monkeypatch
):
    target = tmp_path / "chromedriver.exe"
    archive_calls = []

    def fake_get(url, timeout):
        if url.endswith("known-good-versions-with-downloads.json"):

            class FakeResponse:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {
                        "versions": [
                            {
                                "version": "148.0.7778.97",
                                "downloads": {
                                    "chromedriver": [
                                        {
                                            "platform": "win64",
                                            "url": "https://metadata.example/chromedriver-win64.zip",
                                        }
                                    ]
                                },
                            }
                        ]
                    }

            return FakeResponse()
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_pick_cft_download_url",
        lambda versions,
        major,
        os_type: "https://metadata.example/chromedriver-win64.zip",
    )
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or (
            Path(target_path).write_bytes(b"PK\x03\x04")
            if "registry.npmmirror.com" in url
            else (_ for _ in ()).throw(RuntimeError("powershell blocked"))
        ),
    )
    _fake_zip_reader(monkeypatch)

    resolved = driver._download_chromedriver_from_cft(
        major="148", os_type="win64", target_path=str(target)
    )

    assert resolved == str(target)
    assert archive_calls == [
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/148.0.7778.97/"
        "win64/chromedriver-win64.zip",
    ]


def test_get_chromedriver_path_skips_wdm_binary_with_wrong_architecture(
    tmp_path, monkeypatch
):
    local_path = tmp_path / "drivers" / "chromedriver148.exe"
    downloaded = tmp_path / ".wdm" / "chromedriver-win32" / "chromedriver.exe"
    downloaded.parent.mkdir(parents=True)
    downloaded.write_bytes(b"x86")

    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "148")
    monkeypatch.setattr(driver, "_get_drivers_dir", lambda: str(local_path.parent))
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )
    monkeypatch.setattr(driver, "_resolve_windows_os_type", lambda: ("win64", "x64"))
    monkeypatch.setattr(driver.sys, "platform", "win32")
    monkeypatch.setattr(
        driver,
        "ChromeDriverManager",
        lambda **kwargs: type(
            "FakeManager", (), {"install": lambda self: str(downloaded)}
        )(),
    )

    def fake_assert(path, expected_arch):
        if path == str(downloaded):
            raise RuntimeError("下载的驱动位数不匹配，期望 x64，实际 x86")

    fallback_called = {}

    monkeypatch.setattr(driver, "_assert_driver_arch", fake_assert)
    monkeypatch.setattr(
        driver,
        "_download_chromedriver_from_cft",
        lambda major, os_type, target_path: fallback_called.setdefault(
            "path", str(local_path)
        ),
    )

    resolved = driver._get_chromedriver_path(
        "C:/Program Files/Google/Chrome/Application/chrome.exe"
    )

    assert resolved == str(local_path)
    assert fallback_called["path"] == str(local_path)


def test_get_chromedriver_path_prefers_cft_download_before_webdriver_manager(
    tmp_path, monkeypatch
):
    local_path = tmp_path / "drivers" / "chromedriver148.exe"

    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "148")
    monkeypatch.setattr(driver, "_get_drivers_dir", lambda: str(local_path.parent))
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )
    monkeypatch.setattr(driver, "_resolve_windows_os_type", lambda: ("win64", "x64"))
    monkeypatch.setattr(driver.sys, "platform", "win32")

    calls = []
    manager_calls = []

    monkeypatch.setattr(
        driver,
        "_download_chromedriver_from_cft",
        lambda major, os_type, target_path: calls.append((major, os_type, target_path))
        or str(local_path),
    )
    monkeypatch.setattr(
        driver,
        "ChromeDriverManager",
        lambda **kwargs: manager_calls.append(kwargs)
        or type("FakeManager", (), {"install": lambda self: str(local_path)})(),
    )
    monkeypatch.setattr(driver, "_assert_driver_arch", lambda path, expected_arch: None)

    resolved = driver._get_chromedriver_path(
        "C:/Program Files/Google/Chrome/Application/chrome.exe"
    )

    assert resolved == str(local_path)
    assert calls == [("148", "win64", str(local_path))]
    assert manager_calls == []


def test_get_chromedriver_path_passes_full_browser_version_to_cft(
    tmp_path, monkeypatch
):
    chrome_exe = tmp_path / "Application" / "chrome.exe"
    chrome_exe.parent.mkdir()
    chrome_exe.write_bytes(b"")
    local_path = tmp_path / "drivers" / "chromedriver150.exe"

    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "150")
    monkeypatch.setattr(
        driver,
        "_get_browser_full_version",
        lambda exe_path: "150.0.7871.127",
    )
    monkeypatch.setattr(driver, "_get_drivers_dir", lambda: str(local_path.parent))
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )
    monkeypatch.setattr(driver, "_resolve_windows_os_type", lambda: ("win64", "x64"))
    monkeypatch.setattr(driver.sys, "platform", "win32")
    monkeypatch.setattr(driver, "_assert_driver_arch", lambda path, expected_arch: None)

    calls = []
    monkeypatch.setattr(
        driver,
        "_download_chromedriver_from_cft",
        lambda **kwargs: calls.append(kwargs) or str(local_path),
    )

    resolved = driver._get_chromedriver_path(str(chrome_exe))

    assert resolved == str(local_path)
    assert calls == [
        {
            "major": "150",
            "os_type": "win64",
            "target_path": str(local_path),
            "browser_version": "150.0.7871.127",
        }
    ]


def test_download_archive_falls_back_to_powershell_when_requests_fail(
    tmp_path, monkeypatch
):
    archive = tmp_path / "chromedriver.zip"
    calls = []

    def fake_get(url, timeout):
        calls.append(url)
        raise driver.requests.exceptions.ConnectionError("tls reset")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive.write_bytes(b"PK\x03\x04"),
    )

    driver._download_archive("https://example.com/chromedriver.zip", str(archive))

    assert calls == ["https://example.com/chromedriver.zip"]
    assert archive.read_bytes() == b"PK\x03\x04"
