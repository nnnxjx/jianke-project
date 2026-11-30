from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError

from .schemas import OperationEventIn, TOKEN_PATTERN, parse_stamp

MAX_BODY = 256 * 1024
MAX_EVENT = 8 * 1024
TERMINAL = frozenset({"REJECTED", "CANCELLED", "SUCCEEDED", "FAILED"})
PROGRESS = ("STARTED", "PRECHECK_PASSED", "CONFIRMED", "SUBMISSION_UNCERTAIN", "RPA_ACCEPTED")
EVENT_STATUSES = {
    "TOOL_STARTED": {"STARTED"},
    "PRECHECK_RESULT": {"PRECHECK_PASSED", "REJECTED"},
    "USER_DECISION": {"CONFIRMED", "CANCELLED"},
    "SUBMISSION_RESULT": {"SUBMISSION_UNCERTAIN", "REJECTED", "RPA_ACCEPTED"},
    "RPA_EXECUTION_LINKED": {"RPA_ACCEPTED"},
    "OPERATION_RESULT": {"SUCCEEDED", "FAILED", "CANCELLED"},
    "RPA_STATUS_OBSERVED": {None},
}
TOOLS = frozenset({
    "list-platforms", "list-shops", "get-product-price-stock", "product-publish",
    "product-unpublish", "product-reprice", "get-operation-status", "compare-product-prices", "query-order-report",
})
SENSITIVE_KEY = re.compile(r"password|passwd|secret|token|cookie|authorization|credential|prompt|chat|stacktrace|rawbody|rawresponse|excelcontent", re.I)
SENSITIVE_TEXT = re.compile(
    r"\b(?:basic|bearer)\s+[\w+/=.-]+|https?://|rpa-file://|"
    r"(?:password|passwd|secret|token|cookie|authorization|api.?key|密码|令牌|凭据)\s*[:=：]|"
    r"-----BEGIN |\b1[3-9][0-9]{9}\b|Traceback \(most recent call last\)",
    re.I,
)


class EventRejected(Exception):
    def __init__(self, code: str, *, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_ulid() -> str:
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    value = (time.time_ns() // 1_000_000 << 80) | secrets.randbits(80)
    return "".join(alphabet[(value >> shift) & 31] for shift in range(125, -1, -5))


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def event_hash(item: OperationEventIn) -> str:
    return hashlib.sha256(canonical(item.model_dump(mode="json", exclude_none=True))).hexdigest()


def may_follow(before: str, after: str) -> bool:
    if before == after:
        return True
    if before in TERMINAL:
        return False
    if after in TERMINAL:
        if before == "RPA_ACCEPTED" and after == "REJECTED":
            return False
        return True
    return PROGRESS.index(before) < PROGRESS.index(after)


def prepare_event(raw: object, received_at: datetime) -> OperationEventIn:
    try:
        if len(canonical(raw)) > MAX_EVENT:
            raise EventRejected("AGENT_LOG_EVENT_TOO_LARGE")
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise EventRejected("EVENT_INVALID") from exc
    try:
        item = OperationEventIn.model_validate(raw)
    except ValidationError as exc:
        if any(error["type"] == "extra_forbidden" and any(
            isinstance(part, str) and SENSITIVE_KEY.search(part) for part in error["loc"]
        ) for error in exc.errors(include_input=False)):
            raise EventRejected("SENSITIVE_EVENT_FIELD") from exc
        raise EventRejected("EVENT_INVALID") from exc
    if item.summary and (any(ord(char) < 32 for char in item.summary) or SENSITIVE_TEXT.search(item.summary)):
        raise EventRejected("SENSITIVE_EVENT_FIELD")
    if item.operation.toolName not in TOOLS or item.eventStatus not in EVENT_STATUSES[item.eventType]:
        raise EventRejected("EVENT_INVALID")
    if item.eventStatus in {"REJECTED", "FAILED", "SUBMISSION_UNCERTAIN"} and not item.errorCode:
        raise EventRejected("EVENT_INVALID")
    if parse_stamp(item.occurredAt) > received_at + timedelta(minutes=10):
        raise EventRejected("EVENT_TIME_INVALID")
    if item.eventType == "SUBMISSION_RESULT" and item.eventStatus == "RPA_ACCEPTED":
        if not item.operation.operationId:
            raise EventRejected("EVENT_INVALID")
    if item.eventType == "RPA_EXECUTION_LINKED":
        if not item.operation.operationId or not item.executionId or item.linkEvidence is None:
            raise EventRejected("EXECUTION_LINK_UNVERIFIED")
    elif item.eventType == "RPA_STATUS_OBSERVED":
        if not item.executionId or item.linkEvidence or item.payload is None or not item.payload.rpaStatus:
            raise EventRejected("EVENT_INVALID")
    elif item.executionId or item.linkEvidence:
        raise EventRejected("EVENT_INVALID")
    if item.payload and item.payload.rpaStatus and item.eventType != "RPA_STATUS_OBSERVED":
        raise EventRejected("EVENT_INVALID")
    return item


def ingest_batch(repository, source_ip, events: list[object], received_at: datetime) -> dict:
    results = []
    for index, raw in enumerate(events):
        event_id = raw.get("eventId") if isinstance(raw, dict) else None
        if not isinstance(event_id, str) or len(event_id) > 64 or not re.fullmatch(TOKEN_PATTERN, event_id):
            event_id = None
        result = dict(index=index, eventId=event_id, operationRecordId=None, eventRecordId=None,
                      result="REJECTED", code=None, retryable=False)
        try:
            item = prepare_event(raw, received_at)
            outcome, operation_id, record_id = repository.append(source_ip, item, received_at)
            result.update(result=outcome, operationRecordId=operation_id, eventRecordId=record_id)
        except EventRejected as exc:
            result.update(code=exc.code, retryable=exc.retryable)
        results.append(result)
    return {
        "items": results,
        "accepted": sum(row["result"] == "ACCEPTED" for row in results),
        "duplicates": sum(row["result"] == "DUPLICATE" for row in results),
        "rejected": sum(row["result"] == "REJECTED" for row in results),
    }
