# -*- mode: python ; coding: utf-8 -*-
"""京东医院店上架 RPA 打包配置（PyInstaller 单文件 EXE，零配置文件）。

打包（必须在本流程的 uv 环境里，rpa_sdk 为 resources/wheels 本地 wheel / DrissionPage 体系）：
    cd processes/jd-hospital-listing
    uv run --locked pyinstaller jd-hospital-listing.spec --noconfirm --clean
产物：dist/jd-hospital-listing-<version>.exe

EXE 零配置文件：浏览器自动探测、excelPath/workDir 默认 EXE 旁。
运行时只需把 jd-hospital-listing.xlsx 放在 EXE 同目录（或用 --excel 指定）。
（可选）--input xxx.json 仍可覆盖内置默认。
"""
import os as _os
import sys as _sys

# 公共检查模块已随流程自带副本放进 src/common，EXE 与平台包都指向它，
# 不再依赖仓库根 ../../src/common，保证流程完全自包含。
_LOCAL_COMMON = _os.path.abspath(_os.path.join('src', 'common'))

_sys.path.insert(0, _os.path.abspath('src'))

from PyInstaller.utils.hooks import collect_all

_dp_datas, _dp_binaries, _dp_hidden = [], [], []
try:
    _dp_datas, _dp_binaries, _dp_hidden = collect_all('DrissionPage')
except Exception:
    pass
_wp_datas, _wp_binaries, _wp_hidden = [], [], []
try:
    _wp_datas, _wp_binaries, _wp_hidden = collect_all('weasyprint')
except Exception:
    pass

_version = '1.0.2'
a = Analysis(
    ['src/main.py'],
    pathex=['src'],
    binaries=_dp_binaries + _wp_binaries,
    # poster_template.html 随包打入 modules/（冻结态 __file__ 在 _MEI/modules，可兜底命中）；
    # 也支持在 EXE 旁放 templates/poster_template.html 覆盖。
    datas=[('resources', 'resources'),
           (_LOCAL_COMMON, 'src/common'),
           ('src/modules/poster_template.html', 'modules')] + _dp_datas + _wp_datas,
    hiddenimports=[
        'rpa_sdk', 'rpa_sdk.browser', 'rpa_sdk.log', 'rpa_sdk.otp',
        'DrissionPage', 'psutil',
        'pandas', 'openpyxl', 'requests',
        'jinja2', 'weasyprint', 'cv2',
        'modules.precheck', 'modules.catalog',
        'modules.image_tool', 'modules.runtime', 'workflows.jd',
        'common', 'common.service', 'common.service.banned_channel',
        'common.service.price_precheck',
    ] + _dp_hidden + _wp_hidden,
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'jd-hospital-listing-' + _version
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    [('v', None, 'OPTION')],
    name=name, debug=True, console=True, upx=True,
)
