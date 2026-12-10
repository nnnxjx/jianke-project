"""复用京东健康建品的 Agent 浏览器配置和默认登录目录。"""
import json
import os
from pathlib import Path

from .catalog import FlowError


FIXED_PROFILE_DIR = "User Data"


def _find_browser(explicit=None, preferred=None):
    """定位浏览器可执行文件；平台显式指定时按指定类型，不做静默切换。"""
    if preferred not in {None, "chrome", "sincerely"}:
        raise FlowError("BROWSER_CONFIG_INVALID", "浏览器类型须为 chrome 或 sincerely")
    if explicit:
        path = os.path.abspath(os.path.expandvars(explicit))
        if not os.path.isfile(path):
            raise FlowError("BROWSER_NOT_FOUND", f"指定的浏览器不存在：{path}")
        return preferred or "chrome", path
    local = os.environ.get("LOCALAPPDATA") or ""
    sincerely = os.path.join(local, "Chromium", "Application", "chrome.exe")
    chrome_candidates = [
        os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), local)
        if base
    ]
    if preferred == "sincerely":
        if os.path.isfile(sincerely):
            return "sincerely", sincerely
        raise FlowError("BROWSER_NOT_FOUND", "未找到计划指定的 Sincerely Chromium")
    if preferred == "chrome":
        for candidate in chrome_candidates:
            if os.path.isfile(candidate):
                return "chrome", candidate
        raise FlowError("BROWSER_NOT_FOUND", "未找到计划指定的 Google Chrome")
    if os.path.isfile(sincerely):
        return "sincerely", sincerely
    for chrome in chrome_candidates:
        if os.path.isfile(chrome):
            return "chrome", chrome
    return "chrome", None


def _profile_for_shop( platform: str = "jd", browser_type: str = "chrome") -> str:
    """返回固定的登录态目录，忽略 shopName。

    优先用 RPA_PROFILE_DIR 环境变量指定的完整路径；否则在浏览器数据目录下用 FIXED_PROFILE_DIR。
    目录与流程包版本无关，重新发版不会丢失登录态。
    """
    override = os.environ.get("RPA_PROFILE_DIR")
    if override:
        return os.path.abspath(os.path.expandvars(override))
    local = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local")
    root = os.environ.get("RPA_PROFILE_ROOT")
    if not root:
        vendor = "Chromium" if browser_type == "sincerely" else os.path.join("Google", "Chrome")
        root = os.path.join(local, vendor)
    return os.path.join(os.path.expandvars(root), FIXED_PROFILE_DIR)


def operator_profile_dir(directory: Path, browser_type: str) -> str:
    if browser_type == "sincerely":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return str(local / "Chromium" / FIXED_PROFILE_DIR)

    legacy = directory / ".rpa" / "browser-profile"
    previous = directory / "work" / "browser-profile"
    if not (legacy / "Local State").is_file() and (previous / "Local State").is_file():
        return str(previous)
    return str(legacy)


def _browser_config(inputs):
    config = dict(inputs.get("browser") or {})
    spec_path = os.getenv("RPA_BROWSER_SPEC_FILE")
    if spec_path:
        try:
            spec = json.loads(Path(spec_path).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FlowError("BROWSER_CONFIG_INVALID", "平台下发的浏览器配置文件无法读取") from exc
        if not isinstance(spec, dict):
            raise FlowError("BROWSER_CONFIG_INVALID", "平台下发的浏览器配置须为 JSON 对象")
        config.update(spec)
    return config
