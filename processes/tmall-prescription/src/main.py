from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import os
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tmall_prescription.main import DEFAULT_SERVICE_URL, run_accounts  # noqa: E402

LOGGER = logging.getLogger("tmall_prescription.entrypoint")


def load_local_environment() -> None:
    env_file = ROOT / ".env.local"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip("\"'")
        if name:
            os.environ.setdefault(name, value)


def load_input(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as input_file:
        payload = json.load(input_file)
    if not isinstance(payload, dict):
        raise ValueError("输入 JSON 根节点必须是对象")
    accounts = payload.get("accounts")
    if not isinstance(accounts, list) or not accounts:
        raise ValueError("accounts 必须是至少包含一个店铺的数组")
    for index, account in enumerate(accounts):
        if not isinstance(account, dict):
            raise ValueError(f"accounts[{index}] 必须是对象")
    payload.setdefault(
        "serviceUrl",
        os.environ.get("TMALL_PRESCRIPTION_SERVICE_URL", DEFAULT_SERVICE_URL),
    )
    return payload


def main() -> int:
    load_local_environment()
    parser = argparse.ArgumentParser(description="天猫处方单独立流程")
    parser.add_argument(
        "--input",
        default=os.environ.get("RPA_INPUT_FILE") or str(ROOT / "input.local.json"),
        help="任务输入 JSON 路径",
    )
    args = parser.parse_args()
    if not Path(args.input).is_file():
        parser.error(
            f"输入 JSON 不存在：{args.input}。请将 input.example.json 复制为 "
            "input.local.json，或通过 --input / RPA_INPUT_FILE 指定路径"
        )
    try:
        config = load_input(args.input)
        results = run_accounts(config)
    except Exception:
        LOGGER.exception("天猫处方流程启动失败")
        return 1
    failed = [result for result in results if result.get("error")]
    LOGGER.info("天猫处方流程结束: accounts=%d failed=%d", len(results), len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
