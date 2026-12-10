"""Windows 单文件入口，提供双击启动的本地参数。"""

import os
import sys
from pathlib import Path

from main import main as run_flow


def run():
    args = sys.argv[1:]
    explicit_input = any(arg == "--input" or arg.startswith("--input=") for arg in args)
    if explicit_input or os.getenv("RPA_INPUT_FILE") or "-h" in args or "--help" in args:
        return run_flow(args)

    if getattr(sys, "frozen", False):
        directory = Path(sys.executable).resolve().parent
        template = Path(sys._MEIPASS) / "operator/input.json"
    else:
        directory = Path.cwd()
        template = Path(__file__).with_name("input.json")

    config = directory / "input.json"
    try:
        if not config.exists():
            with config.open("xb") as file:
                file.write(template.read_bytes())
    except FileExistsError:
        pass

    os.chdir(directory)
    for name in ("RPA_EXECUTION_SOURCE", "RPA_BROWSER_SPEC_FILE", "RPA_OUTPUT_FILE",
                 "JD_LOGIN_ACCOUNT", "JD_LOGIN_PASSWORD"):
        os.environ.pop(name, None)
    exit_code = run_flow(["--input", str(config), *args], operator_mode=True)
    if not args and sys.stdin.isatty():
        input("按回车键关闭窗口…")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(run())
