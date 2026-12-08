import importlib.util
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_contract_and_archive():
    manifest = yaml.safe_load((ROOT / "rpa.yaml").read_text(encoding="utf-8"))
    assert manifest["code"] == "pdd-sale-moli"
    assert manifest["outputs"]["enabled"] is False
    assert "browsers" not in manifest
    spec = importlib.util.spec_from_file_location("pdd_moli_build", ROOT / "build_package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    package = module.build_package()
    try:
        with ZipFile(package) as archive:
            names = set(archive.namelist())
            sdk_wheel = archive.read("resources/wheels/rpa_sdk-0.3.0-py3-none-any.whl")
        for required in ("src/main.py", "src/common/utils/moli.py", "rpa.yaml", "requirements.lock",
                         "uv.lock", "install-moli.ps1", "run-local.ps1", "smoke_browser.py", "build_package.py",
                         "resources/wheels/rpa_sdk-0.3.0-py3-none-any.whl"):
            assert required in names
        with ZipFile(BytesIO(sdk_wheel)) as wheel:
            assert "rpa_sdk/shop.py" in wheel.namelist()
        assert not any(".runtime" in name or ".env" in name or "__pycache__" in name for name in names)
        assert not any(name.endswith((".exe", ".xlsx", ".xls")) for name in names)
    finally:
        package.unlink(missing_ok=True)


def test_runtime_excludes_chromium_and_desktop_dependencies():
    dependencies = (ROOT / "requirements.lock").read_text(encoding="utf-8").lower()
    for removed in ("undetected-chromedriver", "webdriver-manager", "pyautogui", "pyperclip"):
        assert removed not in dependencies
    for path in (ROOT / "src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "from src." not in source
        assert "undriver_detection" not in source
        assert "import pyautogui" not in source
