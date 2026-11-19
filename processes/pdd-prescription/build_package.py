from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "package.zip"
EXCLUDED_PARTS = {".venv", "__pycache__", ".pytest_cache", ".git"}
EXCLUDED_NAMES = {"package.zip", ".env.local", "input.local.json"}


def refresh_requirements_lock() -> None:
    """用 uv export 生成平台需要的 pip 格式 lock（含传递依赖），避免误用 uv.lock 的 TOML 格式。"""
    result = subprocess.run(
        ["uv", "export", "--locked", "--no-dev", "--no-emit-project",
         "--format", "requirements.txt"],
        cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8",
    )
    (ROOT / "requirements.lock").write_text(result.stdout, encoding="utf-8")


def main() -> None:
    refresh_requirements_lock()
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
