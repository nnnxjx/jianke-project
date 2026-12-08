from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import argparse
import subprocess


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "package.zip"
SDK_ROOT = ROOT.parents[1] / "apps" / "rpa-sdk"
SDK_WHEEL_DIR = ROOT / "resources" / "wheels"
SDK_WHEEL = SDK_WHEEL_DIR / "rpa_sdk-0.3.0-py3-none-any.whl"


def prepare_sdk(rebuild=False):
    SDK_WHEEL_DIR.mkdir(parents=True, exist_ok=True)
    if rebuild or not SDK_WHEEL.is_file():
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(SDK_WHEEL_DIR), str(SDK_ROOT)], check=True)
        subprocess.run(["uv", "lock", "--refresh-package", "rpa-sdk"], cwd=ROOT, check=True)
    subprocess.run(["uv", "lock", "--check"], cwd=ROOT, check=True)
    requirements = subprocess.run(
        ["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--format", "requirements.txt"],
        cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    (ROOT / "requirements.lock").write_text(requirements.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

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


def build_package(*, rebuild_sdk=False):
    prepare_sdk(rebuild=rebuild_sdk)
    files = sorted(package_files())
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
        if SDK_WHEEL.is_file():
            archive.write(SDK_WHEEL, SDK_WHEEL.relative_to(ROOT).as_posix())
    return OUTPUT


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rebuild-sdk", action="store_true", help="rebuild the pinned RPA SDK wheel from apps/rpa-sdk")
    print(build_package(rebuild_sdk=parser.parse_args().rebuild_sdk))
