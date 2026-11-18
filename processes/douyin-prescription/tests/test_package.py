from __future__ import annotations

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_manifest_and_input_example_are_valid() -> None:
    manifest = (ROOT / "rpa.yaml").read_text(encoding="utf-8")
    example = json.loads((ROOT / "input.example.json").read_text(encoding="utf-8"))

    assert "code: douyin-prescription" in manifest
    assert "entrypoint: src/main.py" in manifest
    assert "lockfile: requirements.lock" in manifest
    assert example["accounts"][0]["email"]
    assert "password" not in example["accounts"][0]


def test_package_contains_entrypoint_and_browser_resource(tmp_path: Path) -> None:
    import runpy

    runpy.run_path(str(ROOT / "build_package.py"), run_name="__main__")
    package = ROOT / "package.zip"
    try:
        with zipfile.ZipFile(package) as archive:
            names = set(archive.namelist())
        assert "src/main.py" in names
        assert "resources/stealth.min.js" in names
        assert "input.example.json" in names
        assert ".env.local" not in names
        assert "input.local.json" not in names
    finally:
        package.unlink(missing_ok=True)
