"""MVP 运行时适配；不依赖平台 API 或 Agent 内部代码。

。
"""
import json
import os
from pathlib import Path

from rpa_sdk import log

from .catalog import FlowError


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class Runtime:
    def __init__(self, work, output=None):
        self.work = Path(work).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.execution_id = log.execution_id()
        self.logger = log.get_logger("listing", category="BUSINESS")
        self.output = Path(output or os.getenv("RPA_OUTPUT_FILE") or self.work / "result.json")
        self.lock = self.work / ".run.lock"

    def __enter__(self):
        try:
            with self.lock.open("x", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except FileExistsError as exc:
            raise FlowError("WORKDIR_BUSY", "工作目录正在使用") from exc
        return self

    def __exit__(self, *args):
        self.lock.unlink(missing_ok=True)

    def log(self, event, message, step, level="INFO", **fields):
        self.logger.emit(level, event, message, step=step, **fields)

    def complete(self, items, error=None):
        failed = bool(error) or any(x["status"] in {"FAILED", "SUBMIT_UNKNOWN"} for x in items)
        result = {"status": "FAILED" if failed else "SUCCEEDED", "items": items,
                  "errorCode": error or ("PROCESS_FAILED" if failed else None),
                  "logOutput": "console", "executionId": self.execution_id}
        atomic_json(self.output, result)
        return result
