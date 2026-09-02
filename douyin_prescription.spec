# -*- mode: python ; coding: utf-8 -*-

_version = '1.0.0'
a = Analysis(
    ['src\\douyin_prescription\\main.py'],
    pathex=['./src', './apps/rpa-sdk/src'],
    binaries=[],
    datas=[('resources', 'resources')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'douyin_prescription_' + _version
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    # Keep stdout/stderr visible on cloud PCs; file logging is also enabled by
    # the application for unattended runs.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='./resources/icon/dy.ico'
)
