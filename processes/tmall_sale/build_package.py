"""只包含源码和契约，不将 Excel、凭证或运行产物打入流程包。"""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import argparse

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.parse_args()

with ZipFile(root / "package.zip", "w", ZIP_DEFLATED) as archive:
    for name in ("rpa.yaml", "requirements.lock", "pyproject.toml", "uv.lock",
                 ".python-version", ".gitignore", "README.md", "DESIGN.md",
                 "run-local.ps1", "input.example.json"):
        path = root / name
        if path.exists():
            archive.write(path, name)
    for folder in ("src", "schemas", "tests", "drivers", "resources"):
        for p in sorted((root / folder).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in {
                ".py", ".json", ".html", ".exe", ".whl",
            }:
                archive.write(p, p.relative_to(root).as_posix())
print(root / "package.zip")
