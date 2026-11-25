from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_manifest_and_runtime_files_exist():
    assert (ROOT / "rpa.yaml").is_file()
    assert (ROOT / "requirements.lock").is_file()
    assert (ROOT / "uv.lock").is_file()
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.11.9"
    assert (ROOT / "run-local.ps1").is_file()
    assert (ROOT / "build_package.py").is_file()
    assert (ROOT / "schemas" / "result.json").is_file()
    assert (ROOT / "src" / "main.py").is_file()


def test_package_contains_runtime_contract_but_not_user_data():
    import importlib.util
    from zipfile import ZipFile

    spec = importlib.util.spec_from_file_location("pdd_legacy_build", ROOT / "build_package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    package = module.build_package()
    try:
        with ZipFile(package) as archive:
            names = set(archive.namelist())
        assert "rpa.yaml" in names
        assert "src/main.py" in names
        assert "run-local.ps1" in names
        assert "requirements.lock" in names
        assert "schemas/result.json" in names
        assert not any(name.lower().endswith((".xlsx", ".xls")) for name in names)
        assert not any("__pycache__" in name or name.endswith(".pyc") for name in names)
    finally:
        package.unlink(missing_ok=True)


def test_legacy_source_is_not_packaged_or_imported():
    entrypoint = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
    assert "e:/py-rpa/src" not in entrypoint.lower()
    assert "src.pdd_sale" not in entrypoint


def test_credentials_are_not_embedded_in_runtime_package():
    banned = (ROOT / "src" / "common" / "service" / "banned_channel.py").read_text(encoding="utf-8")
    price = (ROOT / "src" / "common" / "service" / "price_precheck.py").read_text(encoding="utf-8")
    service = (ROOT / "src" / "common" / "service" / "service.py").read_text(encoding="utf-8")
    assert "JKapp.123" not in service
    assert "f9b2b1dcd9c928de" not in service
    assert "PDD_PRICE_PRECHECK_PASSWORD" in price
