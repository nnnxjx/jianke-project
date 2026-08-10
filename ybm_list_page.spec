# -*- mode: python ; coding: utf-8 -*-

_version = "1.0.0"
a = Analysis(
    ["src\\ybm_crawler\\list_page_crawler.py"],
    pathex=["./src"],
    binaries=[],
    datas=[("resources", "resources")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    excludes=[],
    noarchive=True,
    optimize=0,
)
pyz = PYZ(a.pure)
name = "ybm_list_page-" + _version
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [("v", None, "OPTION")],
    name=name,
    debug=True,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="./resources/icon/ybm.ico",
)
