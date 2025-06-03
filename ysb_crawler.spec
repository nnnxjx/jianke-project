# -*- mode: python ; coding: utf-8 -*-
import os
import glob
# Miniforge 路径
miniforge_path = 'D:\\ProgramData\\miniforge3'

# 自动收集 OpenCV DLL
def collect_opencv_binaries():
    binaries = []
    # OpenCV 主 DLL
    opencv_dlls = glob.glob(os.path.join(miniforge_path, 'Library', 'bin', 'opencv_*.dll'))
    for dll in opencv_dlls:
        binaries.append((dll, '.'))
    return binaries

_version = '1.0.1'
a = Analysis(
    ['src\\ysb_crawler\\main.py'],
    pathex=['./src'],
   binaries=collect_opencv_binaries(),
    datas=[
        ('resources', 'resources'),
        # 添加关键 OpenCV 配置文件
        (os.path.join(miniforge_path, 'Lib', 'site-packages', 'cv2', 'config*.py'), 'cv2'),
        (os.path.join(miniforge_path, 'Lib', 'site-packages', 'cv2', 'load_config_*.py'), 'cv2'),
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
name = 'ysb_crawler-' + _version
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
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='./resources/icon/ysb.ico'
)
