import sys
import types
from pathlib import Path
from contextlib import contextmanager

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.append(str(SRC))

from src.common.utils import driver


def test_get_edgedriver_path_prefers_bundled_resource(monkeypatch):
    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "140")
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: "C:/bundle/resources/msedgedriver140.exe"
        if path == "./resources/msedgedriver140.exe"
        else (_ for _ in ()).throw(FileNotFoundError(path)),
    )

    resolved = driver._get_edgedriver_path(
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    )

    assert resolved == "C:/bundle/resources/msedgedriver140.exe"


def test_get_edgedriver_path_prefers_cached_driver_after_resource_miss(
    tmp_path, monkeypatch
):
    cached = tmp_path / "drivers" / "msedgedriver140.exe"
    cached.parent.mkdir()
    cached.write_bytes(b"driver")

    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "140")
    monkeypatch.setattr(driver, "_get_drivers_dir", lambda: str(cached.parent))
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )
    monkeypatch.setattr(driver, "_assert_driver_arch", lambda path, expected: None)

    resolved = driver._get_edgedriver_path(
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    )

    assert resolved == str(cached)


def test_download_edgedriver_from_official_source_uses_version_specific_url(
    tmp_path, monkeypatch
):
    target = tmp_path / "msedgedriver.exe"
    captured = {}

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

    def fake_get(url, timeout):
        captured["url"] = url
        captured["timeout"] = timeout
        return FakeResponse(b"PK\x03\x04")

    class FakeZipFile:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def namelist(self):
            return ["Driver/msedgedriver.exe"]

        def open(self, member):
            assert member == "Driver/msedgedriver.exe"

            @contextmanager
            def reader():
                class FakeReader:
                    def __init__(self):
                        self._sent = False

                    def read(self, size=-1):
                        if self._sent:
                            return b""
                        self._sent = True
                        return b"edge-driver-binary"

                yield FakeReader()

            return reader()

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(driver.zipfile, "ZipFile", FakeZipFile)

    resolved = driver._download_edgedriver_from_official_source(
        version="140.0.3485.54", arch="x64", target_path=str(target)
    )

    assert resolved == str(target)
    assert captured["url"] == (
        "https://msedgedriver.microsoft.com/140.0.3485.54/edgedriver_win64.zip"
    )
    assert target.read_bytes() == b"edge-driver-binary"


def test_download_edgedriver_falls_back_to_azureedge_after_primary_host_fails(
    tmp_path, monkeypatch
):
    target = tmp_path / "msedgedriver.exe"
    archive_calls = []

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

    def fake_get(url, timeout):
        raise driver.requests.exceptions.ConnectionError("dns failed")

    class FakeZipFile:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def namelist(self):
            return ["Driver/msedgedriver.exe"]

        def open(self, member):
            assert member == "Driver/msedgedriver.exe"

            @contextmanager
            def reader():
                class FakeReader:
                    def __init__(self):
                        self._sent = False

                    def read(self, size=-1):
                        if self._sent:
                            return b""
                        self._sent = True
                        return b"edge-driver-binary"

                yield FakeReader()

            return reader()

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or (_ for _ in ()).throw(RuntimeError("powershell blocked")),
    )
    monkeypatch.setattr(driver.zipfile, "ZipFile", FakeZipFile)

    with pytest.raises(RuntimeError, match="azureedge"):
        driver._download_edgedriver_from_official_source(
            version="140.0.3485.54", arch="x64", target_path=str(target)
        )

    assert archive_calls == [
        "https://msedgedriver.microsoft.com/140.0.3485.54/edgedriver_win64.zip",
        "https://msedgedriver.azureedge.net/140.0.3485.54/edgedriver_win64.zip",
    ]


def test_get_edgedriver_path_raises_clear_error_when_download_fails(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(driver, "_get_browser_major_version", lambda exe_path: "140")
    monkeypatch.setattr(driver, "_get_drivers_dir", lambda: str(tmp_path / "drivers"))
    monkeypatch.setattr(
        driver.base,
        "get_resource_path",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )
    monkeypatch.setattr(
        driver,
        "_get_browser_full_version",
        lambda exe_path: "140.0.3485.54",
    )
    monkeypatch.setattr(
        driver,
        "_download_edgedriver_from_official_source",
        lambda version, arch, target_path: (_ for _ in ()).throw(
            RuntimeError("network blocked")
        ),
    )

    with pytest.raises(RuntimeError, match="msedgedriver v140") as exc_info:
        driver._get_edgedriver_path(
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
        )

    assert "network blocked" in str(exc_info.value)


def test_download_edgedriver_uses_powershell_recovery_when_requests_fail(
    tmp_path, monkeypatch
):
    target = tmp_path / "msedgedriver.exe"
    archive_calls = []

    class FakeZipFile:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def namelist(self):
            return ["Driver/msedgedriver.exe"]

        def open(self, member):
            assert member == "Driver/msedgedriver.exe"

            @contextmanager
            def reader():
                class FakeReader:
                    def __init__(self):
                        self._sent = False

                    def read(self, size=-1):
                        if self._sent:
                            return b""
                        self._sent = True
                        return b"edge-driver-binary"

                yield FakeReader()

            return reader()

    def fake_get(url, timeout):
        raise driver.requests.exceptions.ConnectionError("dns failed")

    monkeypatch.setattr(driver.requests, "get", fake_get)
    monkeypatch.setattr(
        driver,
        "_download_file_with_powershell",
        lambda url, target_path: archive_calls.append(url)
        or Path(target_path).write_bytes(b"PK\x03\x04"),
    )
    monkeypatch.setattr(driver.zipfile, "ZipFile", FakeZipFile)

    resolved = driver._download_edgedriver_from_official_source(
        version="140.0.3485.54", arch="x64", target_path=str(target)
    )

    assert resolved == str(target)
    assert archive_calls == [
        "https://msedgedriver.microsoft.com/140.0.3485.54/edgedriver_win64.zip"
    ]
