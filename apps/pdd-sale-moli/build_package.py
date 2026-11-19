from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "package.zip"
INCLUDE_FILES = (
    ".python-version",
    ".gitignore",
    "README.md",
    "input.example.json",
    "pyproject.toml",
    "requirements.lock",
    "rpa.yaml",
    "run-local.ps1",
    "uv.lock",
    "build_package.py",
    "install-moli.ps1",
    "smoke_browser.py",
)
INCLUDE_DIRS = ("src", "tests")


def package_files():
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.is_file():
            yield path
    for directory in INCLUDE_DIRS:
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix == ".py":
                yield path


def build_package():
    files = sorted(package_files())
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    return OUTPUT


if __name__ == "__main__":
    print(build_package())
