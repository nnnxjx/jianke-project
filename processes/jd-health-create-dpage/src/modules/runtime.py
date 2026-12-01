"""MVP 运行时适配；不依赖平台 API 或 Agent 内部代码。"""
import hashlib
import json
import os
from pathlib import Path
from rpa_sdk import log
from rpa_sdk.log import redact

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
        self.checkpoints = self.work / "checkpoints.json"
        self.lock = self.work / ".run.lock"

    def __enter__(self):
        try:
            with self.lock.open("x", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except FileExistsError as exc:
            raise FlowError("WORKDIR_BUSY", "工作目录正在使用或存在待核对的中断锁") from exc
        return self

    def __exit__(self, *args):
        self.lock.unlink(missing_ok=True)

    def log(self, event, message, step, level="INFO", **fields):
        self.logger.emit(level, event, message, step=step, **fields)

    def key(self, product):
        # Product ID is deliberately independent of changed prices: never republish
        # an already submitted item merely because the input sheet was updated.
        return hashlib.sha256(product["productId"].encode()).hexdigest()

    def checkpoint(self, product, status=None, **fields):
        data = json.loads(self.checkpoints.read_text(encoding="utf-8")) if self.checkpoints.exists() else {}
        key = self.key(product)
        if status is not None:
            data[key] = {"productId": product["productId"], "status": status, **fields}
            atomic_json(self.checkpoints, data)
        return data.get(key)

    def complete(self, items, error=None, context=None):
        failed = bool(error) or any(x["status"] == "FAILED" for x in items)
        result = {"status": "FAILED" if failed else "SUCCEEDED", "items": items,
                  "errorCode": error or ("PROCESS_FAILED" if failed else None), "logOutput": "console", "executionId": self.execution_id}
        # 店铺会话信息只在确实取到时写入，避免覆盖成空串
        for key, value in (context or {}).items():
            if value is not None:
                result[key] = value
        atomic_json(self.output, result)
        return result
