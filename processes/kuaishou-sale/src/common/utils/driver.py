import os
import sys
import logging
import subprocess
import tempfile
import time
from pathlib import Path

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.edge.service import Service as EdgeService
from webdriver_manager.chrome import ChromeDriverManager
from webdriver_manager.core.os_manager import OperationSystemManager
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
)
import shutil
import re
import platform
import requests
import zipfile
import io
import struct
from datetime import datetime


LOGGER = logging.getLogger("douyin_prescription.browser")


def _no_window_subprocess_kwargs():
    if sys.platform.startswith("win"):
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _repair_chromium_preferences(userdata_path):
    """Keep UC's preference merge from failing on a truncated profile file."""
    preferences_path = os.path.join(userdata_path, "Default", "Preferences")
    if not os.path.isfile(preferences_path):
        return
    try:
        preferences_size = os.path.getsize(preferences_path)
    except OSError:
        preferences_size = 0
    if preferences_size > 64 * 1024 * 1024:
        LOGGER.warning(
            "Chromium Preferences is abnormally large (%.1f MB); backing it up and rebuilding",
            preferences_size / (1024 * 1024),
        )
        _backup_and_reset_preferences(preferences_path)
        return
    try:
        with open(preferences_path, encoding="latin1") as file:
            import json

            json.load(file)
        return
    except (OSError, UnicodeDecodeError, ValueError):
        pass

    _backup_and_reset_preferences(preferences_path)


def _backup_and_reset_preferences(preferences_path):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{preferences_path}.corrupt-{timestamp}"
    try:
        shutil.copy2(preferences_path, backup_path)
        with open(preferences_path, "w", encoding="latin1") as file:
            file.write("{}")
    except OSError as exc:
        raise RuntimeError(
            f"Chromium Preferences 文件损坏且无法修复: {preferences_path}"
        ) from exc


def _clear_rebuildable_chromium_caches(userdata_path, profile_size):
    """Drop only caches when a persistent profile has grown abnormally large."""
    if profile_size < 1024 * 1024 * 1024:
        return
    cache_paths = (
        os.path.join(userdata_path, "Default", "Cache"),
        os.path.join(userdata_path, "Default", "Code Cache"),
        os.path.join(userdata_path, "Default", "GPUCache"),
        os.path.join(userdata_path, "Default", "DawnCache"),
        os.path.join(userdata_path, "Default", "GrShaderCache"),
        os.path.join(userdata_path, "Default", "Service Worker", "CacheStorage"),
        os.path.join(userdata_path, "Default", "Service Worker", "ScriptCache"),
    )
    for path in cache_paths:
        if not os.path.isdir(path):
            continue
        try:
            shutil.rmtree(path)
            os.makedirs(path, exist_ok=True)
            LOGGER.warning("cleared rebuildable Chromium cache: %s", path)
        except OSError as exc:
            LOGGER.warning("could not clear Chromium cache %s: %s", path, exc)


def _profile_usage(userdata_path):
    """Return profile size and the largest top-level entries for diagnostics."""
    if not os.path.isdir(userdata_path):
        return 0, []
    total = 0
    entries = []
    started = time.monotonic()
    timed_out = False
    try:
        for entry in os.scandir(userdata_path):
            if time.monotonic() - started > 2.0:
                timed_out = True
                break
            size = 0
            if entry.is_file(follow_symlinks=False):
                size = entry.stat(follow_symlinks=False).st_size
            elif entry.is_dir(follow_symlinks=False):
                for root, _dirs, files in os.walk(entry.path):
                    for name in files:
                        if time.monotonic() - started > 2.0:
                            timed_out = True
                            break
                        try:
                            size += os.path.getsize(os.path.join(root, name))
                        except OSError:
                            continue
                    if timed_out:
                        break
            total += size
            entries.append((size, entry.name))
            if timed_out:
                break
    except OSError as exc:
        LOGGER.warning("could not inspect Chromium profile size: %s", exc)
    if timed_out:
        LOGGER.warning("Chromium profile size inspection timed out after 2s; size is partial")
    return total, sorted(entries, reverse=True)[:5]


def _chromium_profile_in_use(userdata_path):
    """Return True/False when a Chrome process references this profile.

    A None result means process inspection was unavailable; lock files are
    left untouched in that case because removing a live profile lock is unsafe.
    """
    if not sys.platform.startswith("win"):
        return None
    command = (
        "Get-CimInstance Win32_Process -Filter \"Name = 'chrome.exe'\" "
        "| Select-Object -ExpandProperty CommandLine"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=8,
            **_no_window_subprocess_kwargs(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        LOGGER.warning("could not inspect Chromium processes: %s", exc)
        return None
    if result.returncode != 0:
        LOGGER.warning("Chromium process inspection failed: %s", result.stderr.strip())
        return None
    profile = os.path.normcase(os.path.normpath(userdata_path)).rstrip("\\/")
    for command_line in result.stdout.splitlines():
        match = re.search(
            r'--user-data-dir(?:=|\s+)(?:"([^"]+)"|(\S+))',
            command_line,
            flags=re.IGNORECASE,
        )
        candidate = (match.group(1) or match.group(2)).rstrip("\\/") if match else ""
        if candidate and os.path.normcase(os.path.normpath(candidate)) == profile:
            return True
    return False


def _prepare_chromium_profile(userdata_path):
    """Diagnose and repair stale profile locks without deleting login data."""
    total, largest = _profile_usage(userdata_path)
    LOGGER.info(
        "chromium profile usage: %.1f MB; largest=%s",
        total / (1024 * 1024),
        ", ".join(f"{name}={size / (1024 * 1024):.1f}MB" for size, name in largest)
        or "none",
    )
    lock_paths = [
        os.path.join(userdata_path, name)
        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket")
        if os.path.lexists(os.path.join(userdata_path, name))
    ]
    can_clear_caches = not lock_paths
    if lock_paths:
        in_use = _chromium_profile_in_use(userdata_path)
        LOGGER.info(
            "chromium profile lock check: files=%s in_use=%s",
            [os.path.basename(path) for path in lock_paths],
            in_use,
        )
        if in_use is True:
            raise RuntimeError(
                f"Chromium 正在使用用户目录，无法启动自动化浏览器: {userdata_path}"
            )
        if in_use is False:
            can_clear_caches = True
            for path in lock_paths:
                try:
                    os.remove(path)
                    LOGGER.warning("removed stale Chromium profile lock: %s", path)
                except OSError as exc:
                    LOGGER.warning("could not remove stale profile lock %s: %s", path, exc)
    if can_clear_caches:
        _clear_rebuildable_chromium_caches(userdata_path, total)
    _repair_chromium_preferences(userdata_path)


def _get_resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = Path(__file__).resolve().parents[3]
    full_path = os.path.join(base_path, *relative_path.split("/"))
    if not os.path.exists(full_path):
        raise FileNotFoundError(f"Resource not found: {full_path}")
    return full_path


class _BaseResourceProxy:
    def get_resource_path(self, relative_path):
        return _get_resource_path(relative_path)


base = _BaseResourceProxy()


def _guess_major_from_install_dir(exe_path):
    install_dir = os.path.dirname(exe_path)
    if not os.path.isdir(install_dir):
        return None
    versions = []
    for entry in os.listdir(install_dir):
        entry_path = os.path.join(install_dir, entry)
        if not os.path.isdir(entry_path):
            continue
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", entry):
            versions.append(tuple(int(part) for part in entry.split(".")))
    if not versions:
        return None
    latest = max(versions)
    return str(latest[0])


def _get_browser_major_version(exe_path):
    try:
        return _get_browser_full_version(exe_path).split(".", 1)[0]
    except RuntimeError:
        major = _guess_major_from_install_dir(exe_path)
        if major:
            return major
    raise RuntimeError(f"无法获取浏览器版本: {exe_path}")


def _get_browser_full_version(exe_path):
    try:
        import win32api

        info = win32api.GetFileVersionInfo(exe_path, "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        version = f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version):
            LOGGER.info("Chrome version read via Win32: %s", version)
            return version
    except Exception as exc:
        LOGGER.debug("Win32 Chrome version lookup unavailable: %s", exc)
    LOGGER.info("reading Chrome version via PowerShell: %s", exe_path)
    try:
        output = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-Item '{exe_path}').VersionInfo.ProductVersion",
            ],
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            **_no_window_subprocess_kwargs(),
        ).strip()
    except Exception as e:
        raise RuntimeError(f"无法获取浏览器完整版本: {exe_path}") from e
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", output):
        return output
    raise RuntimeError(f"无法获取浏览器完整版本: {exe_path}")


def _get_drivers_dir():
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "drivers")
    return os.path.join(os.getcwd(), "drivers")


def _resolve_windows_os_type():
    machine = platform.machine().lower()
    if machine.endswith("64"):
        return "win64", "x64"
    return "win32", "x86"


def _read_windows_binary_arch(exe_path):
    try:
        with open(exe_path, "rb") as f:
            if f.read(2) != b"MZ":
                return None
            f.seek(0x3C)
            pe_offset = struct.unpack("<I", f.read(4))[0]
            f.seek(pe_offset)
            if f.read(4) != b"PE\x00\x00":
                return None
            machine = struct.unpack("<H", f.read(2))[0]
    except OSError:
        return None
    return {
        0x14C: "x86",
        0x8664: "x64",
        0xAA64: "arm64",
    }.get(machine)


def _assert_driver_arch(driver_path, expected_arch):
    if not expected_arch:
        return
    actual_arch = _read_windows_binary_arch(driver_path)
    if actual_arch and actual_arch != expected_arch:
        raise RuntimeError(
            f"下载的驱动位数不匹配，期望 {expected_arch}，实际 {actual_arch}: {driver_path}"
        )


def _version_tuple(version):
    return tuple(int(part) for part in str(version).split(".") if part.isdigit())


def _pick_cft_version(versions, major, browser_version=None):
    if browser_version:
        version_parts = str(browser_version).split(".")
        if len(version_parts) >= 3:
            version_prefix = ".".join(version_parts[:3]) + "."
        else:
            version_prefix = f"{major}."
    else:
        version_prefix = f"{major}."

    candidates = [
        v for v in versions if str(v.get("version", "")).startswith(version_prefix)
    ]
    if not candidates:
        raise RuntimeError(
            f"未找到 Chrome {browser_version or major} 对应的 chromedriver 版本"
        )
    return max(candidates, key=lambda item: _version_tuple(item.get("version", "0")))


def _pick_cft_download_url(versions, major, os_type, browser_version=None):
    latest = _pick_cft_version(
        versions, major=major, browser_version=browser_version
    )
    downloads = latest.get("downloads", {}).get("chromedriver", [])
    for item in downloads:
        if item.get("platform") == os_type and item.get("url"):
            return item["url"]
    raise RuntimeError(f"未找到平台 {os_type} 的 chromedriver 下载地址")


def _build_cft_direct_download_url(version, os_type):
    return (
        f"https://storage.googleapis.com/chrome-for-testing-public/{version}/"
        f"{os_type}/chromedriver-{os_type}.zip"
    )


def _build_cft_npmmirror_download_url(version, os_type):
    return (
        "https://registry.npmmirror.com/-/binary/chrome-for-testing/"
        f"{version}/{os_type}/chromedriver-{os_type}.zip"
    )


def _download_file_with_powershell(url, target_path):
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    command = (
        "$ProgressPreference='SilentlyContinue'; "
        f"Invoke-WebRequest -Uri '{url}' -OutFile '{target_path}' -UseBasicParsing"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        check=True,
        capture_output=True,
        text=True,
        timeout=180,
        **_no_window_subprocess_kwargs(),
    )
    return target_path


def _download_archive(url, target_path):
    try:
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "wb") as f:
            f.write(resp.content)
        return target_path
    except Exception:
        return _download_file_with_powershell(url, target_path)


def _extract_driver_from_zip(archive_path, executable_name, target_path):
    with zipfile.ZipFile(archive_path) as zf:
        member = next(
            (
                name
                for name in zf.namelist()
                if name.lower().endswith(executable_name.lower())
            ),
            None,
        )
        if not member:
            raise RuntimeError(f"下载包中未找到 {executable_name}")
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with zf.open(member) as src, open(target_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    return target_path


def _download_chromedriver_from_cft(
    major, os_type, target_path, browser_version=None
):
    meta_resp = requests.get(
        "https://googlechromelabs.github.io/chrome-for-testing/known-good-versions-with-downloads.json",
        timeout=30,
    )
    meta_resp.raise_for_status()
    versions = meta_resp.json().get("versions", [])
    selected_version = _pick_cft_version(
        versions, major=major, browser_version=browser_version
    )
    if browser_version:
        download_url = _pick_cft_download_url(
            versions,
            major=major,
            os_type=os_type,
            browser_version=browser_version,
        )
    else:
        download_url = _pick_cft_download_url(
            versions, major=major, os_type=os_type
        )
    direct_version = str(selected_version.get("version", ""))
    candidate_urls = [download_url]
    if direct_version:
        candidate_urls = [
            _build_cft_npmmirror_download_url(direct_version, os_type),
            _build_cft_direct_download_url(direct_version, os_type),
            download_url,
        ]

    errors = []
    archive_path = None
    for candidate_url in candidate_urls:
        archive_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                archive_path = tmp.name
            _download_archive(candidate_url, archive_path)
            return _extract_driver_from_zip(
                archive_path, "chromedriver.exe", target_path
            )
        except Exception as e:
            errors.append(f"{candidate_url}: {e}")
        finally:
            if archive_path and os.path.exists(archive_path):
                try:
                    os.remove(archive_path)
                except OSError:
                    pass
    if errors:
        raise RuntimeError("; ".join(errors))
    raise RuntimeError("未找到可用的 chromedriver 下载源")


def _download_edgedriver_from_official_source(version, arch, target_path):
    archive_name = "edgedriver_win64.zip" if arch == "x64" else "edgedriver_win32.zip"
    errors = []
    for host in ("msedgedriver.microsoft.com", "msedgedriver.azureedge.net"):
        download_url = f"https://{host}/{version}/{archive_name}"
        archive_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                archive_path = tmp.name
            _download_archive(download_url, archive_path)
            return _extract_driver_from_zip(
                archive_path, "msedgedriver.exe", target_path
            )
        except Exception as e:
            errors.append(f"{host}: {e}")
        finally:
            if archive_path and os.path.exists(archive_path):
                try:
                    os.remove(archive_path)
                except OSError:
                    pass
    if errors:
        raise RuntimeError("; ".join(errors))
    raise RuntimeError("未找到可用的 msedgedriver 下载源")


def _get_chromedriver_path(browser_exe_path):
    LOGGER.info("resolving chromedriver: browser=%s frozen=%s", browser_exe_path, getattr(sys, "frozen", False))
    major = _get_browser_major_version(browser_exe_path)
    LOGGER.info("Chrome major=%s", major)
    driver_name = f"chromedriver{major}.exe"
    try:
        path = base.get_resource_path(f"./resources/{driver_name}")
        LOGGER.info("using bundled chromedriver=%s", path)
        return path
    except FileNotFoundError:
        pass
    browser_version = None
    if os.path.isfile(browser_exe_path):
        try:
            browser_version = _get_browser_full_version(browser_exe_path)
        except RuntimeError:
            LOGGER.warning("full Chrome version unavailable; continuing with major=%s", major)
    if browser_version and browser_version.split(".", 1)[0] != major:
        browser_version = None
    if browser_version:
        LOGGER.info("Chrome version=%s major=%s", browser_version, major)
    drivers_dir = _get_drivers_dir()
    local_path = os.path.join(drivers_dir, driver_name)
    os_type = None
    expected_arch = None
    if sys.platform.startswith("win"):
        os_type, expected_arch = _resolve_windows_os_type()
    if os.path.exists(local_path):
        try:
            _assert_driver_arch(local_path, expected_arch)
            LOGGER.info("using local chromedriver=%s", local_path)
            return local_path
        except RuntimeError as exc:
            LOGGER.warning("local chromedriver rejected: %s (%s)", local_path, exc)
            try:
                os.remove(local_path)
            except OSError:
                pass
    if os_type:
        try:
            download_kwargs = {
                "major": major,
                "os_type": os_type,
                "target_path": local_path,
            }
            if browser_version:
                download_kwargs["browser_version"] = browser_version
            downloaded_path = _download_chromedriver_from_cft(**download_kwargs)
            _assert_driver_arch(downloaded_path, expected_arch)
            LOGGER.info("using CfT chromedriver=%s", downloaded_path)
            return downloaded_path
        except Exception as cft_err:
            LOGGER.exception("CfT chromedriver download failed")
            cft_error = cft_err
    else:
        cft_error = None
    try:
        manager_kwargs = {"driver_version": major}
        if os_type:
            manager_kwargs["os_system_manager"] = OperationSystemManager(
                os_type=os_type
            )
        downloaded = ChromeDriverManager(**manager_kwargs).install()
        _assert_driver_arch(downloaded, expected_arch)
        os.makedirs(drivers_dir, exist_ok=True)
        shutil.copy2(downloaded, local_path)
        LOGGER.info("using webdriver-manager chromedriver=%s", local_path)
        return local_path
    except Exception as e:
        LOGGER.exception("webdriver-manager chromedriver download failed")
        if os_type and cft_error is not None:
            raise RuntimeError(
                f"chromedriver v{major} 下载失败: {e}; CfT回退失败: {cft_error}"
            )
        raise RuntimeError(f"chromedriver v{major} 下载失败: {e}")


def _get_edgedriver_path(browser_exe_path):
    major = _get_browser_major_version(browser_exe_path)
    driver_name = f"msedgedriver{major}.exe"
    try:
        return base.get_resource_path(f"./resources/{driver_name}")
    except FileNotFoundError:
        pass
    drivers_dir = _get_drivers_dir()
    local_path = os.path.join(drivers_dir, driver_name)
    expected_arch = None
    if sys.platform.startswith("win"):
        _, expected_arch = _resolve_windows_os_type()
    if os.path.exists(local_path):
        try:
            _assert_driver_arch(local_path, expected_arch)
            return local_path
        except RuntimeError:
            try:
                os.remove(local_path)
            except OSError:
                pass
    try:
        version = _get_browser_full_version(browser_exe_path)
        downloaded_path = _download_edgedriver_from_official_source(
            version=version,
            arch=expected_arch or "x86",
            target_path=local_path,
        )
        _assert_driver_arch(downloaded_path, expected_arch)
        return downloaded_path
    except Exception as e:
        raise RuntimeError(f"msedgedriver v{major} 下载失败: {e}")


def detection(userdatapath, download_dir=None):
    local_appdata = os.environ.get("LOCALAPPDATA")
    local_program_files = os.environ.get("PROGRAMFILES")
    chrome_path = os.path.join(
        local_program_files, "Google", "Chrome", "Application", "chrome.exe"
    )
    if not os.path.exists(chrome_path):
        raise FileNotFoundError("请安装chrome浏览器")
    userdatapath = userdatapath if userdatapath else "UserDataRPA"

    userdata_path = os.path.join(local_appdata, "Google", "Chrome", userdatapath)
    chrome_option = webdriver.ChromeOptions()
    chrome_option.binary_location = chrome_path  # 指定Chrome浏览器的路径
    chrome_option.add_argument("start-maximized")
    chrome_option.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
    chrome_option.add_argument(
        "--disable-blink-features=AutomationControlled"
    )  # 禁用Blink相关的自动化标志
    chrome_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_option.add_experimental_option("useAutomationExtension", False)
    prefs = {"profile.default_content_setting_values.automatic_downloads": 1}
    if download_dir:
        os.makedirs(download_dir, exist_ok=True)
        prefs.update(
            {
                "download.default_directory": os.path.abspath(download_dir),
                "download.prompt_for_download": False,
                "download.directory_upgrade": True,
            }
        )
    chrome_option.add_experimental_option("prefs", prefs)
    service = ChromeService(executable_path=_get_chromedriver_path(chrome_path))
    browser = webdriver.Chrome(options=chrome_option, service=service)
    stealthpath = base.get_resource_path("./resources/stealth.min.js")
    with open(stealthpath, "r", encoding="utf-8") as f:
        js_code = f.read()
    # 防止selenium被认出来,隐藏其特征
    browser.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument", {"source": js_code}
    )
    #   browser.maximize_window()
    return browser


def edge_detection(userdatapath):
    local_appdata = os.environ.get("LOCALAPPDATA")
    local_program_files = os.environ.get("PROGRAMFILES(X86)", "")
    edge_path = os.path.join(
        local_program_files, "Microsoft", "Edge", "Application", "msedge.exe"
    )
    if not os.path.exists(edge_path):
        raise FileNotFoundError("请安装edge浏览器")
    # userdatapath = userdatapath if userdatapath else 'UserDataRPA'
    edge_option = webdriver.EdgeOptions()
    edge_option.binary_location = edge_path  # 指定Edge浏览器的路径
    edge_option.add_argument("start-maximized")
    # edge_option.add_argument("--user-data-dir=" + userdatapath)  # 指定用户数据目录
    edge_option.add_argument(
        "--disable-blink-features=AutomationControlled"
    )  # 禁用Blink相关的自动化标志
    edge_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    edge_option.add_experimental_option("useAutomationExtension", False)
    service = EdgeService(executable_path=_get_edgedriver_path(edge_path))
    browser = webdriver.Edge(options=edge_option, service=service)
    return browser


def undriver_detection(
    userdata=None,
    *,
    allow_third_party_cookies=False,
    restore_session=False,
    cookie_site_exceptions=(),
):
    LOGGER.info(
        "browser startup begin: userdata=%r allow_third_party_cookies=%s restore_session=%s",
        userdata,
        allow_third_party_cookies,
        restore_session,
    )
    try:
        import undetected_chromedriver as uc
    except ModuleNotFoundError as e:
        LOGGER.exception("undetected-chromedriver import failed")
        raise RuntimeError(
            "当前 Python 环境无法加载 undetected-chromedriver。"
            "如果要使用 undriver_detection，请改用 Python 3.11 或安装兼容版本依赖。"
        ) from e

    chrome_option = uc.ChromeOptions()
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        LOGGER.error("LOCALAPPDATA is empty")
        raise RuntimeError("云电脑缺少 LOCALAPPDATA 环境变量")
    chromium_path = os.path.join(local_appdata, "Chromium", "Application", "chrome.exe")
    LOGGER.info("chromium path=%s exists=%s", chromium_path, os.path.exists(chromium_path))
    if not os.path.exists(chromium_path):
        raise FileNotFoundError("未安装sincerely，请先安装sincerely")
    # Pass the directory explicitly so UC treats it as persistent and does not
    # create/remove a temporary profile during shutdown.
    # ``userdata`` 可以是目录名（沿用 %LOCALAPPDATA%\Chromium\<name>），
    # 也可以是绝对路径（多店铺按店铺隔离缓存时使用）。
    if userdata and os.path.isabs(str(userdata)):
        userdata_path = str(userdata)
    else:
        userdata_name = userdata or "User Data"
        userdata_path = os.path.join(local_appdata, "Chromium", userdata_name)
    os.makedirs(userdata_path, exist_ok=True)
    LOGGER.info(
        "chromium profile=%s exists=%s",
        userdata_path,
        os.path.exists(userdata_path),
    )
    _prepare_chromium_profile(userdata_path)
    # chrome_option.add_argument("start-maximized")
    chrome_option.binary_location = chromium_path  # 指定Chrome浏览器的路径
    chrome_option.add_argument("--profile-directory=Default")
    chrome_option.add_argument("--disable-popup-blocking")
    prefs = {"profile.default_content_setting_values.popups": 1}
    if allow_third_party_cookies:
        prefs.update(
            {
                "profile.default_content_setting_values.cookies": 1,
                "profile.cookie_controls_mode": 0,
                "profile.block_third_party_cookies": False,
            }
        )
    if restore_session:
        prefs["session.restore_on_startup"] = 1
    if cookie_site_exceptions:
        prefs["profile.content_settings.exceptions.cookies"] = {
            pattern: {"setting": 1} for pattern in cookie_site_exceptions
        }
    chrome_option.add_experimental_option("prefs", prefs)
    # chrome_option.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
    # chrome_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    # chrome_option.add_experimental_option('useAutomationExtension', False)

    try:
        driver_path = _get_chromedriver_path(chromium_path)
    except Exception:
        LOGGER.exception("chromedriver resolution failed")
        raise
    LOGGER.info("starting undetected Chrome: driver=%s use_subprocess=True", driver_path)
    startup_started = time.monotonic()
    try:
        browser = uc.Chrome(
            options=chrome_option,
            user_data_dir=userdata_path,
            driver_executable_path=driver_path,
            use_subprocess=True,
        )
        browser.maximize_window()
    except Exception:
        LOGGER.exception(
            "undetected Chrome startup failed after %.1fs",
            time.monotonic() - startup_started,
        )
        raise
    LOGGER.info(
        "browser startup succeeded after %.1fs; session_id=%s",
        time.monotonic() - startup_started,
        getattr(browser, "session_id", None),
    )
    return browser


def sincerely_detection():
    local_appdata = os.environ.get("LOCALAPPDATA")
    chromium_path = os.path.join(local_appdata, "Chromium", "Application", "chrome.exe")
    if not os.path.exists(chromium_path):
        raise FileNotFoundError("未安装sincerely，请先安装sincerely")
    userdata_path = os.path.join(local_appdata, "Chromium", "User Data")
    service = ChromeService(executable_path=_get_chromedriver_path(chromium_path))
    # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
    options = webdriver.ChromeOptions()
    options.binary_location = chromium_path  # 指定Chrome浏览器的路径
    options.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
    options.add_argument("--profile-directory=Default")
    browser = webdriver.Chrome(options=options, service=service)
    browser.maximize_window()
    return browser


class Driver:
    def __init__(self, driver: WebDriver) -> None:
        self.browser = driver

    def isAlertPersent(self):
        try:
            self.browser.switch_to.alert
            return True
        except Exception as e:
            return False

    def find_element(self, xpath):
        try:
            element = WebDriverWait(self.browser, 10).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            return element
        except Exception as e:
            print(e)
            return None

    def closeMoreHandles(self):
        window_handles = self.browser.window_handles
        while len(window_handles) > 1:
            self.browser.switch_to.window(window_handles[-1])
            self.browser.close()
            window_handles = self.browser.window_handles
        self.browser.switch_to.window(window_handles[0])

    def doesWebElementExist(self, xpath: str):
        try:
            self.browser.find_element(By.XPATH, xpath)
            return True
        except Exception as e:
            return False

    def clickBlankArea(self):
        action = ActionChains(self.browser)
        action.move_by_offset(0, 0).click().perform()

    def element_blur(self):
        self.browser.execute_script(
            "arguments[0].blur();", self.browser.switch_to.active_element
        )

    def element_focus(self, element):
        self.browser.execute_script("arguments[0].focus();", element)
        self.browser.execute_script("arguments[0].click();", element)

    def waitThirdplatform(self, keywordinurl, timeout=120):
        while True:
            if keywordinurl in self.browser.current_url:
                return True
            timeout = timeout - 1
            time.sleep(1)
            if timeout < 0:
                return False

    def checkDevTools(self):
        self.browser.execute_script(
            "document.oncontextmenu = function () {return false;};"
        )
        self.browser.execute_script(
            "document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};"
        )

    def deleteEle(self, xpath):
        self.browser.execute_script(
            "var ele = document.evaluate('"
            + xpath
            + "',document).iterateNext();ele.parentNode.removeChild(ele);"
        )

    def not_remember_password(self, xpath):
        self.browser.execute_script(
            'document.evaluate(\'{}\',document).iterateNext().setAttribute("autocomplete", "new-password");'.format(
                xpath
            )
        )

    def coverEle(self, xpath, color="white"):
        js = """
        var coverDiv = document.createElement("div");
        coverDiv.style.position = "absolute";
        coverDiv.style.top = 0;coverDiv.style.left = 0;
        coverDiv.style.width = "100%";
        coverDiv.style.height = "100%";
        coverDiv.style.backgroundColor = "{}";
        coverDiv.style.zIndex = 1000;
        var ele = document.evaluate(\'{}\',document).iterateNext();
        ele.style.position="relative";
        ele.appendChild(coverDiv);
        """.format(color, xpath)
        self.browser.execute_script(js)

    def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def wait_for_clickable(self, xpath, timeout=10):
        """等待元素可点击"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def safe_click(self, xpath, timeout=10):
        """安全点击元素，遇到 stale element 自动按 xpath 重新定位重试。"""
        for _ in range(3):
            element = self.wait_for_element(xpath, timeout)
            if not element:
                return False
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(0.3)  # 等待滚动与可能的重渲染稳定
            try:
                element.click()
                return True
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                # 如果普通点击失败，尝试JS点击
                try:
                    self.browser.execute_script("arguments[0].click();", element)
                    return True
                except StaleElementReferenceException:
                    time.sleep(0.5)
                    continue
                except Exception:
                    return False
        return False

    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本，遇到 stale element 自动重新定位重试。"""
        for _ in range(3):
            element = self.wait_for_element(xpath, timeout)
            if not element:
                return False
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(0.3)
            try:
                if clear:
                    element.clear()
                element.send_keys(text)
                return True
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                return False
        return False

# ---------------------------------------------------------------- 页面缩放
# 快手后台用虚拟列表 + 固定浮层，视口越小渲染出来的行/选项越少。不同机器的分辨率、
# Windows 缩放和浏览器缩放又不一致，所以进入页面后统一把浏览器缩放设为 90%，
# 把 CSS 视口换回来。
#
# 注意：Chrome 的缩放是浏览器级快捷键，WebDriver 注入的按键不会触发（实测无效），
# 只能用 pyautogui 发真实按键；发之前必须把浏览器窗口切到前台，否则会缩放别的程序。
_ZOOM_STEPS = {100: 0, 90: 1, 80: 2, 75: 3, 67: 4}
_CHROME_WINDOW_SUFFIXES = ("Sincerely", "Google Chrome", "Chromium")


def _visible_top_windows():
    """枚举可见顶层窗口，返回 [(hwnd, title)]；仅 Windows 可用。"""
    if not sys.platform.startswith("win"):
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    windows = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        windows.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(_callback, 0)
    return windows


def _focus_chrome_window(browser) -> bool:
    """把当前 Selenium 浏览器窗口切到前台，按“文档标题 + 浏览器后缀”匹配。"""
    if not sys.platform.startswith("win"):
        return False
    import ctypes

    user32 = ctypes.windll.user32
    document_title = (browser.title or "").strip()
    if not document_title:
        return False
    target = None
    for hwnd, title in _visible_top_windows():
        if not any(title.endswith(suffix) for suffix in _CHROME_WINDOW_SUFFIXES):
            continue
        if title == f"{document_title} - Sincerely" or title.startswith(document_title):
            target = hwnd
            break
    if target is None:
        return False
    if user32.GetForegroundWindow() == target:
        return True
    user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    user32.ShowWindow(target, 9)  # SW_RESTORE
    user32.BringWindowToTop(target)
    try:
        user32.SetForegroundWindow(target)
    except Exception:
        pass
    time.sleep(0.3)
    if user32.GetForegroundWindow() == target:
        return True
    # 某些情况下 Windows 前台锁会静默拒绝 SetForegroundWindow，用线程输入附加兜底
    try:
        foreground = user32.GetForegroundWindow()
        foreground_thread = user32.GetWindowThreadProcessId(foreground, None)
        current_thread = ctypes.windll.kernel32.GetCurrentThreadId()
        user32.AttachThreadInput(current_thread, foreground_thread, True)
        user32.SetForegroundWindow(target)
        user32.AttachThreadInput(current_thread, foreground_thread, False)
    except Exception:
        pass
    time.sleep(0.3)
    return user32.GetForegroundWindow() == target


def set_page_zoom(browser, percent: int = 90, log=None) -> bool:
    """把浏览器页面缩放设为指定百分比（100/90/80/75/67），并校验实际生效。

    返回是否成功；失败只记日志、不抛异常，避免影响主流程。
    """
    steps = _ZOOM_STEPS.get(percent)
    if steps is None:
        raise ValueError(f"不支持的缩放比例: {percent}")
    try:
        import pyautogui
    except Exception as exc:  # noqa: BLE001
        if log:
            log(f"页面缩放失败: pyautogui 不可用 ({exc})")
        return False
    pyautogui.FAILSAFE = False
    if not _focus_chrome_window(browser):
        if log:
            log("页面缩放跳过: 浏览器窗口不在前台")
        return False

    def viewport():
        return browser.execute_script(
            "return [window.innerWidth, window.innerHeight, window.devicePixelRatio];"
        )

    try:
        pyautogui.hotkey("ctrl", "0")
        time.sleep(0.5)
        base = viewport()
        for _ in range(steps):
            pyautogui.hotkey("ctrl", "-")
            time.sleep(0.4)
        after = viewport()
    except Exception as exc:  # noqa: BLE001
        if log:
            log(f"页面缩放失败: {exc}")
        return False

    base_dpr = base[2] or 1
    ratio = after[2] / base_dpr if base_dpr else 0
    ok = abs(ratio - percent / 100) <= 0.03
    if log:
        log(
            f"页面缩放 {percent}%: dpr {base[2]:.2f}->{after[2]:.2f}, "
            f"视口 {after[0]}x{after[1]}" + ("" if ok else "（未生效）")
        )
    return ok
