# -*- mode: python ; coding: utf-8 -*-
#cd E:\py-rpa
#$base = & .venv\Scripts\python.exe -c "import sys;print(sys.base_prefix)"
#$env:TCL_LIBRARY = "$base\tcl\tcl9.0"
#$env:TK_LIBRARY  = "$base\tcl\tk9.0"
#pyinstaller pdd_sale.spec

_version = '1.2.3'
a = Analysis(
    ['src\\pdd_sale\\main.py'],
    pathex=['./src'],
    binaries=[],
    datas=[
        ('resources/stealth.min.js', 'resources'),
        ('resources/chromedriver134.exe', 'resources'),
        ('resources/chromedriver138.exe', 'resources'),
        ('resources/chromedriver139.exe', 'resources'),
        ('resources/chromedriver141.exe', 'resources'),
        ('resources/chromedriver146.exe', 'resources'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
name = 'pdd-sale' + _version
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
    icon='./resources/icon/pdd.ico'
)
