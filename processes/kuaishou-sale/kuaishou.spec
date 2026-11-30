# -*- mode: python ; coding: utf-8 -*-
"""快手商品上架独立流程（Selenium 版）单文件 EXE 打包配置。

打包命令（在流程目录）：
    uv run --project . --with pyinstaller==6.19.0 python -m PyInstaller kuaishou.spec --noconfirm --clean

产物：
    dist\\kuaishou-sale-1.6.5.exe

说明：
  - 入口使用流程包 src/main.py，而不是旧仓库 src/kuaishou_sale/main.py。
  - 因此 EXE 仍兼容 --input / RPA_INPUT_FILE。
  - 平台发布仍然使用 package.zip；这个 EXE 只用于本地或独立分发。
"""
import glob as _glob
import os as _os

from PyInstaller.utils.hooks import collect_all

_root = _os.path.abspath(SPECPATH)
_src = _os.path.join(_root, "src")
_icon = _os.path.join(_root, "..", "..", "resources", "icon", "ks.ico")
_version = "1.6.5"

_datas, _binaries, _hidden = [], [], []

# 第三方包中可能有运行时资源或延迟导入，显式收集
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

# stealth.min.js 是反检测脚本，运行时通过 base.get_resource_path('./resources/stealth.min.js') 读取
_stealth = _os.path.join(_root, "resources", "stealth.min.js")
if _os.path.isfile(_stealth):
    _datas.append((_stealth, "resources"))

# 可选：如果把 chromedriver*.exe 放到流程 resources/ 下，会一起打进 EXE。
# driver.py 会先尝试 resources/chromedriver<major>.exe。
for _driver in _glob.glob(_os.path.join(_root, "resources", "chromedriver*.exe")):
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
        "kuaishou_sale",
        "kuaishou_sale.main_selenium",
        "kuaishou_sale.login",
        "kuaishou_sale.shops",
        "kuaishou_sale.shop_switch",
        "kuaishou_sale.session",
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
        "PIL",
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
    name="kuaishou-sale-" + _version,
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
