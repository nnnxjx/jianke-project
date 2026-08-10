import os
import sys
import subprocess
import tempfile

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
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
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import shutil
import re
import platform
import requests
import zipfile
import io
import struct


def _get_resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.getcwd()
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
        output = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-Item '{exe_path}').VersionInfo.ProductVersion",
            ],
            stderr=subprocess.STDOUT,
            text=True,
            timeout=15,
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
    major = _get_browser_major_version(browser_exe_path)
    browser_version = None
    if os.path.isfile(browser_exe_path):
        try:
            browser_version = _get_browser_full_version(browser_exe_path)
        except RuntimeError:
            pass
    if browser_version and browser_version.split(".", 1)[0] != major:
        browser_version = None
    if browser_version:
        print(f"Chrome version: {browser_version}")
    driver_name = f"chromedriver{major}.exe"
    try:
        return base.get_resource_path(f"./resources/{driver_name}")
    except FileNotFoundError:
        pass
    drivers_dir = _get_drivers_dir()
    local_path = os.path.join(drivers_dir, driver_name)
    os_type = None
    expected_arch = None
    if sys.platform.startswith("win"):
        os_type, expected_arch = _resolve_windows_os_type()
    if os.path.exists(local_path):
        try:
            _assert_driver_arch(local_path, expected_arch)
            return local_path
        except RuntimeError:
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
            return downloaded_path
        except Exception as cft_err:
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
        return local_path
    except Exception as e:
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


def undriver_detection():
    try:
        import undetected_chromedriver as uc
    except ModuleNotFoundError as e:
        raise RuntimeError(
            "当前 Python 环境无法加载 undetected-chromedriver。"
            "如果要使用 undriver_detection，请改用 Python 3.11 或安装兼容版本依赖。"
        ) from e

    chrome_option = uc.ChromeOptions()
    local_appdata = os.environ.get("LOCALAPPDATA")
    chromium_path = os.path.join(local_appdata, "Chromium", "Application", "chrome.exe")
    if not os.path.exists(chromium_path):
        raise FileNotFoundError("未安装sincerely，请先安装sincerely")
    userdata_path = os.path.join(local_appdata, "Chromium", "User Data")
    # chrome_option.add_argument("start-maximized")
    chrome_option.binary_location = chromium_path  # 指定Chrome浏览器的路径
    chrome_option.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
    chrome_option.add_argument("--profile-directory=Default")
    chrome_option.add_argument("--disable-popup-blocking")
    chrome_option.add_experimental_option(
        "prefs", {"profile.default_content_setting_values.popups": 1}
    )
    # chrome_option.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
    # chrome_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    # chrome_option.add_experimental_option('useAutomationExtension', False)

    browser = uc.Chrome(
        options=chrome_option,
        driver_executable_path=_get_chromedriver_path(chromium_path),
        use_subprocess=True,
    )
    browser.maximize_window()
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
        """安全点击元素"""
        element = self.wait_for_element(xpath, timeout)
        if element:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(1)  # 等待滚动动画完成
            try:
                element.click()
                return True
            except Exception:
                # 如果普通点击失败，尝试JS点击
                self.browser.execute_script("arguments[0].click();", element)
                return True
        return False

    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本"""
        element = self.wait_for_element(xpath, timeout)
        if element:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            if clear:
                element.clear()
            element.send_keys(text)
            return True
        return False
