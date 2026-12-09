# -*- mode: python ; coding: utf-8 -*-
"""京东药品普通发品 Windows 单文件 EXE。"""

import json
import runpy
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from PyInstaller.utils.hooks import collect_all


root = Path(SPECPATH)
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
builder = runpy.run_path(str(root / "build_package.py"))
defaults = builder["read_precheck_defaults"](builder["PRECHECK_SOURCE"])
datas, binaries, hiddenimports = collect_all("DrissionPage")

with TemporaryDirectory(prefix="precheck-", dir=workpath) as temporary:
    defaults_file = Path(temporary) / "_precheck_defaults.json"
    defaults_file.write_text(json.dumps(defaults), encoding="utf-8")
    a = Analysis(
        [str(root / "operator/start.py")],
        pathex=[str(root / "src")],
        binaries=binaries,
        datas=[*datas, (str(defaults_file), "modules"), (str(root / "operator/input.json"), "operator")],
        hiddenimports=[*hiddenimports, "psutil"],
    )
    pyz = PYZ(a.pure)
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas,
        name=f"jd-drug-sale-{version}",
        console=True,
        upx=False,
        icon=str(root.parents[1] / "resources/icon/jd.ico"),
    )
