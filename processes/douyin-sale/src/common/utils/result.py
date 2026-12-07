"""流程可选业务结果的 JSON 写入器。

`main.py` 会把结果写到：

- 平台执行：`RPA_OUTPUT_FILE`（Agent 注入）
- 本地运行：`<workDir>/<excel 名>-result.json`，可用 `--output` 覆盖

只有流程 manifest 显式 `outputs.enabled: true` 时平台才会校验该文件；
未开启时写出来也不影响执行状态（状态仍由退出码决定）。

写入采用“临时文件 + 原子替换”，避免执行中途被读取到半截 JSON。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"


def atomic_write_json(path: Path, value: dict) -> Path:
    """先写 `*.tmp` 再原子替换，保证结果文件不会读到写了一半的内容。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, path)
    return path


class ResultWriter:
    """按商品逐条累积结果，最后一次性落盘。"""

    def __init__(self, path) -> None:
        self.path = Path(path)
        self.output = self.path
        self.context = {}
        self.items: list[dict] = []
        self.skipped = 0

    def set_context(self, **context):
        # Only non-secret execution/shop metadata is accepted by the entrypoint.
        self.context.update({k:v for k,v in context.items() if v is not None})

    def skip(self, count: int = 1) -> None:
        """记录因「结果」列已有值而跳过的行，便于解释“为什么没上架”。"""
        self.skipped += int(count)

    def record(
        self,
        product_id,
        row,
        status,
        error_code=None,
        message=None,
        duration_ms=0,
    ) -> dict:
        entry = {
            "productId": "" if product_id is None else str(product_id),
            "row": int(row),
            "status": str(status),
            "errorCode": error_code or "",
            "message": message or "",
            "durationMs": int(duration_ms or 0),
        }
        self.items.append(entry)
        return entry

    def snapshot(self, error: str | None = None, context: dict | None = None) -> dict:
        succeeded = sum(1 for item in self.items if item["status"] == SUCCEEDED)
        blocked = sum(1 for item in self.items if item["status"] == "BLOCKED")
        failed = sum(1 for item in self.items if item["status"] == FAILED)
        failed_items = [item for item in self.items if item["status"] == FAILED]
        status = FAILED if error or failed_items else SUCCEEDED
        if failed_items:
            error_code = failed_items[0]["errorCode"] or "PROCESS_FAILED"
        else:
            error_code = error or None
        payload = {
            "logOutput": "console",
            "executionId": os.getenv("RPA_EXECUTION_ID") or "local",
            "status": status,
            "errorCode": error_code,
            "message": (
                f"共 {len(self.items)} 条：成功 {succeeded}、失败 {failed}、"
                f"拦截 {blocked}、跳过 {self.skipped}"
            ),
            "data": {
                "total": len(self.items),
                "succeeded": succeeded,
                "failed": failed,
                "blocked": blocked,
                "skipped": self.skipped,
            },
            "items": list(self.items),
        }
        for key, value in {**self.context, **(context or {})}.items():
            if value is not None:
                payload[key] = value
        return payload

    def flush(self, error: str | None = None, context: dict | None = None) -> dict:
        payload = self.snapshot(error=error, context=context)
        atomic_write_json(self.path, payload)
        return payload
