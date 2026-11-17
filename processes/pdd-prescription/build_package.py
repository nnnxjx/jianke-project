from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "package.zip"
EXCLUDED_PARTS = {".venv", "__pycache__", ".pytest_cache", ".git"}
EXCLUDED_NAMES = {"package.zip", ".env.local", "input.local.json"}


def main() -> None:
    files = [
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and not EXCLUDED_PARTS.intersection(path.relative_to(ROOT).parts)
        and path.name not in EXCLUDED_NAMES
        and path.suffix != ".pyc"
    ]
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(ROOT))
    print(f"Built {OUTPUT} ({len(files)} files)")


if __name__ == "__main__":
    main()
