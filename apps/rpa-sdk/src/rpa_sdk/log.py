"""Structured, context-aware console logging with no root-logger side effects."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import math
import os
import re
import sys
import threading
import time
import traceback
from uuid import uuid4

_context = ContextVar("rpa_log_context", default={})
_lock = threading.RLock()
_levels = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
_safe_keys = {"errorcode", "productcode", "skucode", "processcode", "statuscode"}
_credentials = re.compile(r"password|passwd|token|cookie|authorization|secret|phone|sms|verificationcode|otpcode", re.I)


def _text(value):
    value = re.sub(r"(?i)\bBearer\s+[\w.\-+/=]+", "Bearer ***", value)
    value = re.sub(r"(?i)((?:password|passwd|token|secret|cookie|authorization|code|phone|sms)\s*[=:]\s*)([^\s,;&]+)", r"\1***", value)
    return re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "***", value)[:2000]


def redact(value, _depth=0):
    if _depth > 6:
        return "<max-depth>"
    if isinstance(value, dict):
        result = {}
        for key, item in list(value.items())[:60]:
            key = str(key)[:100]
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            sensitive = normalized not in _safe_keys and (normalized in {"code", "otp"} or _credentials.search(normalized))
            result[key] = "***" if sensitive else redact(item, _depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value[:60]]
    if isinstance(value, str):
        return _text(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return f"<{type(value).__name__}>"


class _Console(logging.Handler):
    def emit(self, record):
        entry = record.entry
        if _config["format"] == "json":
            line = json.dumps(entry, ensure_ascii=False, allow_nan=False)
        else:
            fields = json.dumps(entry["fields"], ensure_ascii=False)
            error = " " + json.dumps(entry["error"], ensure_ascii=False) if "error" in entry else ""
            line = (f'{entry["timestamp"]} {entry["level"]:<7} {entry["category"]} '
                    f'{entry["component"]} [{entry["execution_id"]} #{entry["seq"]}] '
                    f'{entry["event"]} step={entry["step"] or "-"} {entry["message"]} {fields}{error}')
        stream = _config["stream"] or sys.stdout
        try:
            try:
                stream.write(line + "\n")
            except UnicodeEncodeError:
                encoding = getattr(stream, "encoding", None) or "utf-8"
                stream.write(line.encode(encoding, errors="backslashreplace").decode(encoding) + "\n")
            stream.flush()
        except (OSError, ValueError):
            # A closed pipe must not replace the business exception being logged.
            pass


_backend = logging.Logger("rpa_sdk.console", logging.DEBUG)
_backend.propagate = False
_backend.addHandler(_Console())
_config = {}
_seq = 0


def configure(process_code="local", level="INFO", format="text", *, execution_id=None, attempt=None, stream=None):
    """Call once per execution; existing logger handles pick up the new settings."""
    global _config, _seq
    level = str(level).upper()
    if level not in _levels or format not in {"text", "json"}:
        raise ValueError("LOG_CONFIG_INVALID: level 或 format 非法")
    attempt = int(attempt if attempt is not None else os.getenv("RPA_ATTEMPT", "1"))
    if attempt < 1:
        raise ValueError("LOG_CONFIG_INVALID: attempt 须为正整数")
    with _lock:
        _config = {"process_code": str(process_code), "level": level, "format": format,
                   "execution_id": execution_id or os.getenv("RPA_EXECUTION_ID") or "local-" + uuid4().hex,
                   "attempt": attempt, "stream": stream}
        _seq = 0
    return _config["execution_id"]


def execution_id():
    return _config["execution_id"]


@contextmanager
def context(**fields):
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


class Logger:
    def __init__(self, component, category):
        if category not in {"SYSTEM", "BUSINESS"}:
            raise ValueError("LOG_CONFIG_INVALID: category 须为 SYSTEM 或 BUSINESS")
        self.component, self.category = component, category

    def emit(self, level, event, message, *, step=None, error=None, **fields):
        global _seq
        level = str(level).upper()
        if level not in _levels:
            raise ValueError("LOG_CONFIG_INVALID: level 非法")
        with _lock:
            if _levels[level] < _levels[_config["level"]]:
                return
            _seq += 1
            values = {**_context.get(), **fields}
            active_step = step if step is not None else values.pop("step", None)
            entry = {"schema_version": 1, "timestamp": datetime.now(timezone.utc).isoformat(),
                     "level": level, "category": self.category, "component": _text(self.component),
                     "process_code": _text(_config["process_code"]), "execution_id": _config["execution_id"],
                     "attempt": _config["attempt"], "seq": _seq, "event": _text(event),
                     "message": _text(message), "step": redact(active_step), "fields": redact(values)}
            if error is not None:
                entry["error"] = {"type": type(error).__name__, "frames": [
                    {"file": os.path.basename(f.filename), "function": f.name, "line": f.lineno}
                    for f in traceback.extract_tb(error.__traceback__)[-15:]]}
            record = _backend.makeRecord(_backend.name, _levels[level], "", 0, message, (), None)
            record.entry = entry
            _backend.handle(record)

    def debug(self, event, message, **fields): self.emit("DEBUG", event, message, **fields)
    def info(self, event, message, **fields): self.emit("INFO", event, message, **fields)
    def warning(self, event, message, **fields): self.emit("WARNING", event, message, **fields)
    def error(self, event, message, **fields): self.emit("ERROR", event, message, **fields)

    @contextmanager
    def step(self, name, message, **fields):
        started = time.monotonic()
        with context(step=name, **fields):
            self.info(name + ".started", "开始" + message)
            try:
                yield
            except BaseException as exc:
                self.error(name + ".failed", message + "失败", error=exc,
                           durationMs=round((time.monotonic() - started) * 1000))
                raise
            else:
                self.info(name + ".completed", message + "完成",
                          durationMs=round((time.monotonic() - started) * 1000))


def get_logger(component, category="BUSINESS"):
    return Logger(component, category)


configure()
