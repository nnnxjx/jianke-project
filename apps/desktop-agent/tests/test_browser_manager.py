from pathlib import Path

from browser_manager import BrowserInstallation, BrowserManager, discover_browsers


class FakeProcess:
    def __init__(self, command, **kwargs):
        self.command = command
        self.kwargs = kwargs
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.returncode = -9


def test_browser_discovery_and_cdp_spec(tmp_path: Path):
    exe = tmp_path / "chrome.exe"
    exe.write_text("browser")
    manager = BrowserManager(lambda: [BrowserInstallation("chrome", exe, "151.0")], FakeProcess)
    session = manager.start_cdp("chrome", tmp_path / "work", headless=True)
    assert session.cdp_endpoint.startswith("127.0.0.1:")
    assert session.spec_file.exists()
    assert "cdpEndpoint" in session.spec_file.read_text(encoding="utf-8")
    assert "--headless=new" in session.process.command
    session.close()


def test_discovery_ignores_missing_paths(tmp_path: Path):
    assert discover_browsers({"chrome": [tmp_path / "missing.exe"]}) == []
