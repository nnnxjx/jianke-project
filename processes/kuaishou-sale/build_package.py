from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "package.zip"
INCLUDE_FILES = (
    ".python-version",
    "README.md",
    "input.example.json",
    "pyproject.toml",
    "requirements.lock",
    "rpa.yaml",
    "run-local.ps1",
    "shops.example.json",
    "uv.lock",
)
INCLUDE_DIRS = ("src", "tests")
INCLUDE_ASSETS = ("resources/wheels/rpa_sdk-0.3.0-py3-none-any.whl", "resources/stealth.min.js", "schemas/result.json")


def package_files():
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.is_file():
            yield path
    for directory in INCLUDE_DIRS:
        for path in sorted((ROOT / directory).rglob("*.py")):
            if "__pycache__" not in path.parts:
                yield path
    for name in INCLUDE_ASSETS:
        yield ROOT / name


def build_package():
    files = sorted(path for path in package_files() if path.is_file())
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    return OUTPUT


if __name__ == "__main__":
    print(build_package())
