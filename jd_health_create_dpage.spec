# -*- mode: python ; coding: utf-8 -*-
"""京东「健康极致发品」建品流程（rpa_sdk + DrissionPage 版）打包配置。

打包：
    pyinstaller jd_health_create_dpage.spec --noconfirm --clean
产物：
    dist\\jd-health-create-<version>.exe

与 jd_drug.spec 的三点差异（别照抄老配置）：
  1. rpa_sdk **不是 pip 装的**：环境里那个同名包是另一套 Playwright 体系的 SDK，
     工程用的是仓库自带的 apps\\rpa-sdk\\src（DrissionPage 体系），
     必须显式加进 pathex + hiddenimports，否则打包后 ImportError。
  2. 同目录模块 excel / page / jd_selectors 也要能被找到，所以把它们所在目录
     也放进 pathex。
  3. DrissionPage / psutil 是 rpa_sdk 在**函数内部**延迟导入的，静态分析容易漏，
     显式声明；pandas / openpyxl / requests 同理（控价预检也是动态导入）。
"""
import os as _os
import sys as _sys

# 必须在**有 DrissionPage 的那个环境**里打包（即平时跑流程的 miniforge 环境）。
# 而那个环境里装的 rpa_sdk 是另一套同名的 Playwright SDK，所以这里把仓库版本
# 塞到 sys.path 最前面，保证 PyInstaller 分析时抓到的是正确那份。
_sys.path.insert(0, _os.path.abspath('./apps/rpa-sdk/src'))

from PyInstaller.utils.hooks import collect_all

# DrissionPage 自带少量数据文件（js 注入脚本等），一并带上更稳
_dp_datas, _dp_binaries, _dp_hidden = [], [], []
try:
    _dp_datas, _dp_binaries, _dp_hidden = collect_all('DrissionPage')
except Exception:                                     # 没装也能生成 spec
    pass

_version = '1.0.1'
a = Analysis(
    ['src\\jd_health_create_dpage\\main.py'],
    pathex=[
        './src',
        './src/jd_health_create_dpage',
        './apps/rpa-sdk/src',          # 仓库自带的 rpa_sdk
    ],
    binaries=_dp_binaries,
    datas=[('resources', 'resources')] + _dp_datas,
    hiddenimports=[
        # 仓库自带 SDK（DrissionPage 体系）
        'rpa_sdk', 'rpa_sdk.browser', 'rpa_sdk.log', 'rpa_sdk.otp',
        # rpa_sdk 的运行时依赖
        'DrissionPage', 'psutil',
        # Excel 读写与接口
        'pandas', 'openpyxl', 'requests',
        # 控价预检（main.py 里是 try 动态导入的）
        'common.service.price_precheck', 'common.service.banned_channel',
    ] + _dp_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'jd-health-create-' + _version
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [('v', None, 'OPTION')],
    name=name,
    debug=True,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,                      # 必须保留控制台：日志和进度都靠它
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='./resources/icon/jd.ico',
)
