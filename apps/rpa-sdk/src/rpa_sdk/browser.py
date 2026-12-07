"""Launch an owned local Chromium process with a persistent, exclusive profile."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.request import build_opener, ProxyHandler

import psutil

from . import log

logger = log.get_logger("browser", category="SYSTEM")


class BrowserError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@contextmanager
def _profile_lock(profile):
    profile.mkdir(parents=True, exist_ok=True)
    stream = (profile / ".rpa-profile.lock").open("a+b")
    stream.seek(0, 2)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    acquired = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError as exc:
            raise BrowserError("BROWSER_PROFILE_BUSY", "店铺浏览器目录正在使用") from exc
        yield
    finally:
        if acquired:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_UN)
        stream.close()


def _in_use(profile):
    expected = os.path.normcase(str(profile))
    for proc in psutil.process_iter(["cmdline"]):
        try:
            args = proc.info["cmdline"] or []
            for index, arg in enumerate(args):
                value = arg.split("=", 1)[1] if arg.startswith("--user-data-dir=") else (args[index + 1] if arg == "--user-data-dir" and index + 1 < len(args) else None)
                if value and os.path.normcase(str(Path(value.strip('"')).resolve())) == expected:
                    return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return False


def _executable(config):
    kind = config.get("type", "chrome")
    if kind not in {"chrome", "sincerely"}:
        raise BrowserError("BROWSER_CONFIG_INVALID", "浏览器类型须为 chrome 或 sincerely")
    explicit = config.get("executablePath")
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_file():
            raise BrowserError("BROWSER_NOT_FOUND", "浏览器 executablePath 不存在")
        return str(path)
    candidates = []
    if kind == "chrome":
        for base in (os.getenv("PROGRAMFILES"), os.getenv("PROGRAMFILES(X86)"), os.getenv("LOCALAPPDATA")):
            if base:
                candidates.append(Path(base) / "Google/Chrome/Application/chrome.exe")
        candidates += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
        for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    for path in candidates:
        if path.is_file():
            return str(path)
    raise BrowserError("BROWSER_NOT_FOUND", "未发现浏览器，请配置 executablePath")


def _launch(executable, profile, config):
    # Windows Chromium can start yet silently fail to persist deeper storage paths.
    if os.name == 'nt' and len(str(profile)) > 200:
        raise BrowserError('BROWSER_PROFILE_PATH_TOO_LONG', '浏览器数据目录过长，请登记较短的本机目录')
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = [executable, f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
               f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check"]
    if config.get("headless", False):
        command.append("--headless=new")
    command.append("about:blank")
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return process, port


def _stop(process, *, graceful=False):
    if process.poll() is None:
        if graceful:
            try:
                process.wait(timeout=10)
                return
            except subprocess.TimeoutExpired:
                pass
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _connect(process, port, timeout):
    from DrissionPage import ChromiumOptions, ChromiumPage
    deadline = time.monotonic() + timeout
    opener = build_opener(ProxyHandler({}))
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise BrowserError("BROWSER_START_FAILED", "浏览器提前退出，检查目录占用和启动参数")
        try:
            with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=1) as response:
                version = json.load(response)
                ready = bool(version.get("webSocketDebuggerUrl"))
            if ready:
                options = ChromiumOptions(read_file=False).set_address(f"127.0.0.1:{port}").existing_only()
                # DrissionPage restarts an attached browser if its headless flag
                # differs from the real browser, even with existing_only enabled.
                options.headless("HeadlessChrome" in version.get("User-Agent", ""))
                return ChromiumPage(options)
        except (OSError, ValueError):
            pass
        time.sleep(.1)
    raise BrowserError("BROWSER_START_TIMEOUT", "浏览器调试连接启动超时")


class Session:
    def __init__(self, page, close):
        self.page = page
        self._close = close

    def close(self):
        """Close the owned browser even when keepOpen=True was configured."""
        self._close()


@contextmanager
def open(config=None):
    config = dict(config or {})
    from . import profiles
    spec = profiles.load_platform_spec()
    managed = bool(spec and spec.get('managedProfile') is True)
    if managed:
        if ('profileDir' in config or ('type' in config and config['type'] != spec.get('browserType'))):
            raise profiles.ProfileError('PROFILE_CONTEXT_OVERRIDE')
        config.update(spec)
        config['type'] = spec.get('browserType')
        config.setdefault('keepOpen', False)
        if config['type']=='sincerely' and not config.get('executablePath'):
            config['executablePath']=str(Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'Chromium/Application/chrome.exe')
    if config.get("mode", "launch") != "launch":
        raise BrowserError("BROWSER_CONFIG_INVALID", "当前 SDK 使用本地 launch 模式")
    for key in ("headless", "keepOpen"):
        if key in config and not isinstance(config[key], bool):
            raise BrowserError("BROWSER_CONFIG_INVALID", f"{key} 须为布尔值")
    timeout = config.get("startupTimeoutSeconds", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 120:
        raise BrowserError("BROWSER_CONFIG_INVALID", "启动超时须为 1 至 120 秒")
    profile = Path(config.get("profileDir", ".rpa/browser-profile")).expanduser().resolve()
    executable = _executable(config)
    ownership = profiles.session(spec) if managed else _profile_lock(profile)
    with ownership as resource:
        if managed:
            profile = resource.path
        if _in_use(profile):
            raise BrowserError("BROWSER_PROFILE_BUSY", "请先关闭使用此店铺目录的浏览器窗口，再重新运行")
        process = page = None
        closed = False
        try:
            logger.info("browser.starting", "启动本地浏览器", browserType=config.get("type", "chrome"))
            process, port = _launch(executable, profile, config)
            page = _connect(process, port, timeout)
            logger.info("browser.started", "本地浏览器已就绪")
            def close_owned():
                nonlocal closed
                if closed:
                    return
                closed = True
                try:
                    if page is not None:
                        page.quit(force=False)
                finally:
                    _stop(process, graceful=page is not None)

            yield Session(page, close_owned)
        finally:
            if process is not None:
                if page is not None and config.get("keepOpen", True) and not closed:
                    logger.info("browser.kept_open", "浏览器窗口已保留，下次运行前请关闭窗口")
                else:
                    if not closed:
                        try:
                            if page is not None:
                                page.quit(force=False)
                        finally:
                            _stop(process, graceful=page is not None)
                            closed = True
                    deadline = time.monotonic() + 5
                    while _in_use(profile) and time.monotonic() < deadline:
                        time.sleep(.1)
                    logger.info("browser.closed", "本次启动的浏览器已关闭")
