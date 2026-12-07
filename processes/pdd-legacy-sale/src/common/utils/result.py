"""结果实时落盘：每处理完一行立即原子写 JSON，中断也保留已完成结果。"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return path


class ResultWriter:
    """与 jd-health-create-dpage 结果契约对齐的轻量落盘器。"""

    def __init__(self, output, execution_id=None):
        self.output = Path(output)
        self.execution_id = execution_id or os.getenv("RPA_EXECUTION_ID") or "local-" + uuid.uuid4().hex
        self.items = []
        self.error_code = None

    def record(self, product_id, row, status, error_code=None, message=None, duration_ms=0):
        self.items.append({
            "productId": str(product_id or ""),
            "row": int(row),
            "status": status,
            "errorCode": error_code,
            "message": message,
            "normalizedSpec": None,
            "screenshot": None,
            "durationMs": int(duration_ms or 0),
        })
        return self.flush()

    def flush(self, error=None):
        if error:
            self.error_code = error
        failed = bool(self.error_code) or any(item["status"] == "FAILED" for item in self.items)
        result = {
            "status": "FAILED" if failed else "SUCCEEDED",
            "items": self.items,
            "errorCode": self.error_code or ("PROCESS_FAILED" if failed else None),
            "logOutput": "console",
            "executionId": self.execution_id,
        }
        atomic_json(self.output, result)
        return result
