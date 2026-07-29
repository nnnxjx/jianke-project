# -*- mode: python ; coding: utf-8 -*-

_version = '1.6.1.1'
a = Analysis(
    ['src\\kuaishou_sale\\main_selenium.py'],
    pathex=['./src'],
    binaries=[],
    datas=[('resources', 'resources')],
    hiddenimports=['dotenv'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', '_pytest', 'pygments', 'IPython', 'jinja2'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'kuaishou-selenium-' + _version
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [('v', None, 'OPTION')],
    name=name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='./resources/icon/ks.ico'
)
