# -*- mode: python ; coding: utf-8 -*-
"""拼多多药品旧流程迁移版（Selenium 版）单文件 EXE 打包配置。

打包命令（在流程目录）：
    uv run --project . --with pyinstaller==6.19.0 python -m PyInstaller pdd-legacy-sale.spec --noconfirm --clean

产物：
    dist\\pdd-legacy-sale-0.1.0.exe

说明：
  - 入口使用流程包 src/main.py，而不是旧仓库 src/pdd_sale/main.py。
  - 因此 EXE 仍兼容 --input / RPA_INPUT_FILE。
  - stealth.min.js 与 chromedriver 从仓库根 resources/ 打包，图标复用 resources/icon/pdd.ico。
  - 平台发布仍然使用 package.zip；这个 EXE 只用于本地或独立分发。
"""
import glob as _glob
import os as _os

from PyInstaller.utils.hooks import collect_all

_root = _os.path.abspath(SPECPATH)
_src = _os.path.join(_root, "src")
_repo_root = _os.path.abspath(_os.path.join(_root, "..", ".."))
_resources = _os.path.join(_repo_root, "resources")
_icon = _os.path.join(_resources, "icon", "pdd.ico")
_version = "1.2.3"

_datas, _binaries, _hidden = [], [], []

for _package in (
    "undetected_chromedriver",
    "webdriver_manager",
    "selenium",
):
    try:
        _package_datas, _package_binaries, _package_hidden = collect_all(_package)
        _datas.extend(_package_datas)
        _binaries.extend(_package_binaries)
        _hidden.extend(_package_hidden)
    except Exception:
        pass

# driver.py 通过 base.get_resource_path('./resources/stealth.min.js') 读取
_stealth = _os.path.join(_resources, "stealth.min.js")
if _os.path.isfile(_stealth):
    _datas.append((_stealth, "resources"))

# driver.py 先找 resources/chromedriver<major>.exe，找不到再联网下载；这里把仓库根的驱动全部带上
for _pattern in ("chromedriver*.exe", "msedgedriver*.exe"):
    for _driver in _glob.glob(_os.path.join(_resources, _pattern)):
        _datas.append((_driver, "resources"))

_hidden.extend(
    [
        # 流程自身模块
        "common",
        "common.service",
        "common.service.banned_channel",
        "common.service.price_precheck",
        "common.service.service",
        "common.utils",
        "common.utils.base",
        "common.utils.driver",
        "pdd_sale",
        "pdd_sale.base_flow",
        "pdd_sale.legacy_main",
        # Selenium / driver
        "selenium",
        "selenium.webdriver.chrome.service",
        "webdriver_manager.chrome",
        "webdriver_manager.core.os_manager",
        "undetected_chromedriver",
        # 业务依赖
        "pandas",
        "openpyxl",
        "requests",
        "bs4",
        "pyautogui",
        "pyperclip",
    ]
)

a = Analysis(
    [_os.path.join(_src, "main.py")],
    pathex=[_src],
    binaries=_binaries,
    datas=_datas,
    hiddenimports=_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="pdd-legacy-sale-" + _version,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_icon,
)
