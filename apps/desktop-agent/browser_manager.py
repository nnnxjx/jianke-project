from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import socket
import subprocess
from typing import Callable


@dataclass(frozen=True)
class BrowserInstallation:
    type: str
    executable_path: Path
    version: str = "unknown"
    protocols: tuple[str, ...] = ("cdp",)


@dataclass
class BrowserSession:
    installation: BrowserInstallation
    process: subprocess.Popen
    cdp_endpoint: str
    profile_directory: Path
    spec_file: Path

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def discover_browsers(search_paths: dict[str, list[str | Path]] | None = None) -> list[BrowserInstallation]:
    paths = search_paths or {
        "chrome": [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"), Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")],
        "sincerely": [Path(r"C:\Program Files\Sincerely\sincerely.exe"), Path(r"C:\Program Files (x86)\Sincerely\sincerely.exe")],
    }
    found: list[BrowserInstallation] = []
    for browser_type, candidates in paths.items():
        for candidate in candidates:
            executable = Path(candidate)
            if executable.exists() and executable.is_file():
                found.append(BrowserInstallation(browser_type, executable))
                break
    return found


class BrowserManager:
    def __init__(self, discover: Callable[[], list[BrowserInstallation]] = discover_browsers, popen=subprocess.Popen):
        self.discover = discover
        self.popen = popen

    def start_cdp(self, browser_type: str, work_directory: str | Path, *, headless: bool = False, profile_mode: str = "ephemeral", profile_name: str | None = None) -> BrowserSession:
        installation = next((item for item in self.discover() if item.type == browser_type), None)
        if installation is None:
            raise ValueError("BROWSER_NOT_FOUND")
        work = Path(work_directory)
        profile = work / "browser-profile" if profile_mode == "ephemeral" else work / "profiles" / (profile_name or browser_type)
        profile.mkdir(parents=True, exist_ok=True)
        port = find_free_port()
        command = [str(installation.executable_path), f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check"]
        if headless:
            command.append("--headless=new")
        process = self.popen(command, cwd=str(work), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        spec_file = work / "browser-spec.json"
        spec_file.write_text(json.dumps({"type": browser_type, "version": installation.version, "cdpEndpoint": f"127.0.0.1:{port}", "profileMode": profile_mode, "profileName": profile_name, "headless": headless}, ensure_ascii=False, indent=2), encoding="utf-8")
        return BrowserSession(installation, process, f"127.0.0.1:{port}", profile, spec_file)
