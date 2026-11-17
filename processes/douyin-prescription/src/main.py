from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from douyin_prescription.main import DEFAULT_SERVICE_URL, run_accounts  # noqa: E402

LOGGER = logging.getLogger("douyin_prescription.entrypoint")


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

    password = os.environ.get("DOUYIN_PRESCRIPTION_PASSWORD", "")
    for index, account in enumerate(accounts):
        if not isinstance(account, dict):
            raise ValueError(f"accounts[{index}] 必须是对象")
        account["password"] = password
        if not account.get("email"):
            raise ValueError(f"accounts[{index}].email 为必填项")
    payload.setdefault("serviceUrl", os.environ.get("DOUYIN_PRESCRIPTION_SERVICE_URL", DEFAULT_SERVICE_URL))
    return payload


def main() -> int:
    load_local_environment()
    parser = argparse.ArgumentParser(description="抖音处方单独立流程")
    parser.add_argument(
        "--input",
        default=os.environ.get("RPA_INPUT_FILE") or str(ROOT / "input.local.json"),
        help="任务输入 JSON 路径（默认读取流程目录下的 input.local.json）",
    )
    args = parser.parse_args()
    if not Path(args.input).is_file():
        parser.error(
            f"输入 JSON 不存在：{args.input}。请创建 input.local.json，或通过 --input / RPA_INPUT_FILE 指定路径"
        )

    try:
        config = load_input(args.input)
        if not os.environ.get("DOUYIN_PRESCRIPTION_PASSWORD", "").strip():
            raise ValueError(
                "未设置 DOUYIN_PRESCRIPTION_PASSWORD；请在流程目录 .env.local 中配置后重启运行"
            )
        results = run_accounts(config)
    except Exception:
        LOGGER.exception("处方流程启动失败")
        return 1

    failed = [result for result in results if result.get("error")]
    LOGGER.info("处方流程结束: accounts=%d failed=%d", len(results), len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
