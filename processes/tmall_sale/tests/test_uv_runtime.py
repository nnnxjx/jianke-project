"""校验隔离的 uv 运行时与入口约定（不依赖浏览器）。"""
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_uses_isolated_venv():
    assert Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    assert sys.prefix != sys.base_prefix
    config = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8").lower()
    assert "include-system-site-packages = false" in config
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["tool"]["uv"]["package"] is False


def test_entrypoint_has_no_plaintext_secrets():
    source = (ROOT / "src/main.py").read_text(encoding="utf-8")
    for token in ("JKapp.123", "ofc_app:f9b2b1dcd9c928de", '"mall_app"'):
        assert token not in source, f"发现硬编码凭据片段: {token}"


def test_dependency_manifest_is_application():
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["tool"]["uv"]["package"] is False
    assert manifest["project"]["requires-python"].startswith(">=3.12")
