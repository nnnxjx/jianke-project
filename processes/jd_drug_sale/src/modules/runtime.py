"""MVP 运行时适配；不依赖平台 API 或 Agent 内部代码。"""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path

import psutil
from rpa_sdk import log

from .accounts import ShopConfigError, profile_lock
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
        with ExitStack() as ownership:
            try:
                ownership.enter_context(profile_lock(str(self.work / ".run-guard")))
            except ShopConfigError as exc:
                raise FlowError("WORKDIR_BUSY", "已有任务正在使用此工作目录") from exc
            self._claim_run_lock()
            self._ownership = ownership.pop_all()
        return self

    def _claim_run_lock(self):
        try:
            owner = self.lock.read_text(encoding="ascii", errors="replace").strip()
        except FileNotFoundError:
            owner = None

        if owner is not None:
            if not owner.isascii() or not owner.isdecimal() or len(owner) > 10:
                raise FlowError("WORKDIR_BUSY", "无法确认工作目录锁的进程，请核对上次运行")
            pid = int(owner)
            if pid <= 0 or pid > 0xFFFFFFFF or psutil.pid_exists(pid):
                raise FlowError("WORKDIR_BUSY", "已有任务正在使用此工作目录")
            try:
                if self.lock.read_text(encoding="ascii", errors="replace").strip() != owner:
                    raise FlowError("WORKDIR_BUSY", "已有任务正在使用此工作目录")
                self.lock.unlink()
            except FileNotFoundError:
                pass

        try:
            with self.lock.open("x", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except FileExistsError as exc:
            raise FlowError("WORKDIR_BUSY", "已有任务正在使用此工作目录") from exc
        if owner is not None:
            self.log("workdir.lock_recovered", "上次运行已退出，已清理残留的工作目录锁", "startup")

    def __exit__(self, *args):
        with self._ownership:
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
