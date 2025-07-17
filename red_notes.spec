# -*- mode: python ; coding: utf-8 -*-

_version = '1.0.0'
a = Analysis(
    ['src\\rednote_sale\\main.py'],
    pathex=['./src'],
    binaries=[],
    datas=[
        ('resources/chromedriver.exe', 'resources'),
        ('resources/icon', 'resources/icon'),
        ('resources/stealth.min.js', 'resources')
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'rednote_sale-' + _version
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
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='./resources/icon/rednote.ico'
)
