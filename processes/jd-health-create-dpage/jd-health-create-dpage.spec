# -*- mode: python ; coding: utf-8 -*-
"""京东「健康极致发品」建品流程（rpa_sdk + DrissionPage 版）单文件 EXE 打包配置。

打包（在流程目录、已装 Python 3.12 + uv 的环境）：
    uv run --locked --no-dev --extra build python -m PyInstaller jd-health-create-dpage.spec --noconfirm --clean


产物：
    dist\\jd-health-create-dpage-0.1.0.exe   （单文件，无 _internal/ 目录）

与仓库根 jd_health_create_dpage.spec 的差异（别照抄旧配置）：
  1. 入口是流程包 src/main.py；业务模块在 src/modules、src/workflows，
     所以 pathex 只需加 src，不需要把 apps/rpa-sdk/src 塞进去。
  2. rpa_sdk 在这里是 pip 安装的 wheel（rpa-sdk==0.2.0），能被 PyInstaller
     正常分析到；但 DrissionPage / psutil 仍是 rpa_sdk 函数内部延迟导入，
     需显式 hiddenimports 兜底。
  3. 流程 resources 下只有构建用 wheel 和文档，没有运行期数据文件，所以
     datas 只保留 DrissionPage 的 collect_all 结果；icon 复用仓库根
     resources/icon/jd.ico。
"""
import os as _os

from PyInstaller.utils.hooks import collect_all

_root = _os.path.abspath(SPECPATH)

_dp_datas, _dp_binaries, _dp_hidden = [], [], []
try:
    _dp_datas, _dp_binaries, _dp_hidden = collect_all('DrissionPage')
except Exception:                                     # 没装也能生成 spec
    pass

_version = '1.1.1'
a = Analysis(
    [_os.path.join(_root, 'src', 'main.py')],
    pathex=[_os.path.join(_root, 'src')],
    binaries=_dp_binaries,
    datas=_dp_datas,
    hiddenimports=[
        # 流程自身模块
        'modules.catalog', 'modules.runtime', 'modules.normalize',
        'modules.precheck', 'modules.selectors', 'modules.accounts',
        'modules.login', 'modules.otp', 'workflows.jd',
        # rpa_sdk（pip wheel 版）
        'rpa_sdk', 'rpa_sdk.browser', 'rpa_sdk.log', 'rpa_sdk.otp',
        # rpa_sdk 运行时延迟依赖
        'DrissionPage', 'psutil',
        # Excel 读写与接口
        'pandas', 'openpyxl', 'requests',
    ] + _dp_hidden,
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
    name='jd-health-create-dpage-' + _version,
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
    icon=_os.path.join(_root, '..', '..', 'resources', 'icon', 'jd.ico'),
)
