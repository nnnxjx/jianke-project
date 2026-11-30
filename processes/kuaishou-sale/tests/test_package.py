from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_contract_and_selenium_source_exist():
    for name in ("rpa.yaml", "requirements.lock", "uv.lock", "run-local.ps1", "build_package.py"):
        assert (ROOT / name).is_file()
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.11.9"
    assert (ROOT / "src" / "kuaishou_sale" / "main_selenium.py").is_file()
    assert (ROOT / "resources" / "stealth.min.js").is_file()
    assert (ROOT / "schemas" / "result.json").is_file()


def test_package_excludes_user_data_and_old_versioned_driver():
    import importlib.util

    spec = importlib.util.spec_from_file_location("kuaishou_build", ROOT / "build_package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    package = module.build_package()
    try:
        with ZipFile(package) as archive:
            names = set(archive.namelist())
        assert "src/main.py" in names
        assert "src/kuaishou_sale/main_selenium.py" in names
        assert "src/kuaishou_sale/login.py" in names
        assert "src/kuaishou_sale/shops.py" in names
        assert "src/kuaishou_sale/shop_switch.py" in names
        assert "src/kuaishou_sale/session.py" in names
        assert "src/common/utils/driver.py" in names
        assert "src/common/utils/result.py" in names
        assert "resources/stealth.min.js" in names
        assert "schemas/result.json" in names
        assert "run-local.ps1" in names
        assert not any(name.lower().endswith((".xlsx", ".xls", ".exe")) for name in names)
        assert not any("__pycache__" in name or name.endswith(".pyc") for name in names)
    finally:
        package.unlink(missing_ok=True)


def test_no_service_credentials_are_embedded():
    allowed = {
        "src/common/service/banned_channel.py",
        "src/common/service/price_precheck.py",
    }
    for path in (ROOT / "src").rglob("*.py"):
        if path.relative_to(ROOT).as_posix() in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        assert "JKapp.123" not in text
        assert "f9b2b1dcd9c928de" not in text


def test_driver_resource_path_uses_package_root():
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    from common.utils.driver import _get_resource_path

    expected = ROOT / "resources" / "stealth.min.js"
    assert Path(_get_resource_path("./resources/stealth.min.js")) == expected
