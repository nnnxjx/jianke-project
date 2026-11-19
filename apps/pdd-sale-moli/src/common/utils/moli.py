"""Local Moli WebDriver lifecycle; no Chromium or driver download dependency."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time

from selenium.webdriver.common.options import ArgOptions
from selenium.webdriver.remote.file_detector import UselessFileDetector
from selenium.webdriver.remote.webdriver import WebDriver


def resolve_binary() -> str:
    configured = os.environ.get("MOLI_BINARY")
    if configured:
        candidate = Path(configured).expanduser().resolve()
        if not candidate.is_file():
            raise RuntimeError("MOLI_BINARY 未指向有效的 Moli 可执行文件")
        return str(candidate)
    found = shutil.which("moli")
    if found:
        return found
    bundled = list((Path(__file__).resolve().parents[3] / ".runtime" / "moli").rglob("moli.exe"))
    if len(bundled) == 1:
        return str(bundled[0])
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidate = Path(local) / "Moli" / "bin" / "moli.exe"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError("未找到 Moli，请执行 install-moli.ps1 或设置 MOLI_BINARY")


class MoliService:
    def __init__(self, startup_timeout: float = 30):
        self.startup_timeout = startup_timeout
        self.process = None
        self.log_file = None
        self.endpoint = ""

    def start(self) -> str:
        binary = resolve_binary()
        # No configured profile means an isolated execution; persistence is opt-in.
        profile = os.environ.get("MOLI_PROFILE_DIR")
        cookie = os.environ.get("MOLI_COOKIE_FILE")
        if cookie and not Path(cookie).expanduser().is_file():
            raise RuntimeError("MOLI_COOKIE_FILE 未指向存在的 Cookie 文件")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        command = [binary, "serve", "--host", "127.0.0.1", "--port", str(port),
                   "--layout", "--image", "--font", "--log-level", "warn"]
        if profile:
            directory = Path(profile).expanduser().resolve()
            directory.mkdir(parents=True, exist_ok=True)
            command += ["--profile-dir", str(directory)]
        if cookie:
            command += ["--cookie", str(Path(cookie).expanduser().resolve())]
        self.endpoint = f"http://127.0.0.1:{port}"
        self.log_file = open("moli-server.log", "ab")
        try:
            self.process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=self.log_file, stderr=self.log_file,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + self.startup_timeout
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError("Moli 启动后退出，详情见 moli-server.log")
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
                try:
                    connection.request("GET", "/status")
                    response = connection.getresponse()
                    body = response.read()
                    if response.status == 200 and json.loads(body).get("value", {}).get("ready") is True:
                        print(f"Moli 已就绪: {self.endpoint}（可通过 DevTools 连接完成登录）", flush=True)
                        return self.endpoint
                except (OSError, http.client.HTTPException, ValueError):
                    pass
                finally:
                    connection.close()
                time.sleep(0.1)
            raise RuntimeError("等待 Moli 就绪超时，详情见 moli-server.log")
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        finally:
            if self.log_file is not None:
                self.log_file.close()
                self.log_file = None


class MoliDriver(WebDriver):
    def __init__(self, service: MoliService):
        self.moli_service = service
        self._closed = False
        try:
            endpoint = service.start()
            options = ArgOptions()
            options.set_capability("browserName", "moli")
            super().__init__(command_executor=endpoint, options=options,
                             file_detector=UselessFileDetector())
        except BaseException:
            service.close()
            raise

    def quit(self):
        if self._closed:
            return
        self._closed = True
        try:
            if getattr(self, "session_id", None):
                super().quit()
        finally:
            self.moli_service.close()


def create_moli_browser() -> MoliDriver:
    return MoliDriver(MoliService())
