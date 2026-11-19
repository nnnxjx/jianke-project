from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE_ROOT / "src"))


def load_local_env() -> None:
    env_file = PACKAGE_ROOT / ".env.local"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip("\"'")


def resolve_platform_input() -> None:
    """平台通过 RPA_INPUT_FILE 传参（内容形如 {"input": "<配置路径>"}）；
    解包出真正的配置文件路径，写入 PDD_PRESCRIPTION_CONFIG 供主流程使用。
    本地直跑无该环境变量时不做任何事。
    """
    input_file = os.environ.get("RPA_INPUT_FILE")
    if not input_file or not Path(input_file).is_file():
        return
    try:
        with Path(input_file).open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return
    if isinstance(payload, dict) and isinstance(payload.get("input"), str) and payload["input"].strip():
        config_path = Path(os.path.expandvars(payload["input"].strip()))
        if config_path.is_file():
            os.environ["PDD_PRESCRIPTION_CONFIG"] = str(config_path.resolve())


def main() -> int:
    load_local_env()
    resolve_platform_input()
    from pdd_prescription.history_export_once import main as history_main

    return history_main()


if __name__ == "__main__":
    raise SystemExit(main())
