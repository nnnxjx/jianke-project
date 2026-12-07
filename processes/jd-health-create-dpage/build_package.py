"""只包含源码和契约，不将 Excel、凭证或运行产物打入流程包。"""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import subprocess
import argparse

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("--rebuild-sdk", action="store_true")
args = parser.parse_args()
wheel_dir = root / "resources/wheels"
wheel_dir.mkdir(parents=True, exist_ok=True)
wheel = wheel_dir / "rpa_sdk-0.3.0-py3-none-any.whl"
if args.rebuild_sdk or not wheel.exists():
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(wheel_dir), str(root.parents[1] / "apps/rpa-sdk")], check=True)
if args.rebuild_sdk:
    subprocess.run(["uv", "lock", "--refresh-package", "rpa-sdk"], cwd=root, check=True)
subprocess.run(["uv", "lock", "--check"], cwd=root, check=True)
requirements = subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--format", "requirements.txt"], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8").stdout
(root / "requirements.lock").write_text(requirements, encoding="utf-8")
with ZipFile(root / "package.zip", "w", ZIP_DEFLATED) as archive:
    for name in ("rpa.yaml", "requirements.lock", "pyproject.toml", "uv.lock", ".python-version", ".gitignore", "README.md", "DESIGN.md", "run-local.ps1", "input.example.json", "shops.example.json"):
        archive.write(root / name, name)
    for folder in ("src", "schemas", "tests"):
        for path in sorted((root / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix in {".py", ".json", ".html"}:
                archive.write(path, path.relative_to(root).as_posix())
    archive.write(wheel, wheel.relative_to(root).as_posix())
print(root / "package.zip")
