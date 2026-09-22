"""Source-tree launcher for the rpa-process CLI.

Usage: python scripts/rpa-process.py validate ./process.zip
After installing apps/process-cli, use the shorter `rpa-process` command.
"""

from pathlib import Path
import sys


CLI_SRC = Path(__file__).resolve().parents[1] / "apps" / "process-cli" / "src"
sys.path.insert(0, str(CLI_SRC))

from rpa_process_cli.__main__ import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
