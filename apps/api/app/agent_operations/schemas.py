from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

TOKEN_PATTERN = r"^[A-Za-z0-9._:-]+$"
Id64 = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=TOKEN_PATTERN)]
Id128 = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=TOKEN_PATTERN)]
RpaId = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{26}$")]
RecordId = Annotated[str, StringConstraints(pattern=r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")]
Timestamp = Annotated[str, StringConstraints(max_length=32)]
Count = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]
OperationType = Literal[
    "PLATFORM_QUERY", "SHOP_QUERY", "PRODUCT_QUERY", "PRODUCT_PUBLISH",
    "PRODUCT_UNPUBLISH", "PRODUCT_REPRICE", "PRICE_COMPARE",
    "OPERATION_STATUS_QUERY", "OTHER",
]
OperationStatus = Literal[
    "UNKNOWN", "STARTED", "PRECHECK_PASSED", "CONFIRMED", "SUBMISSION_UNCERTAIN",
    "RPA_ACCEPTED", "REJECTED", "CANCELLED", "SUCCEEDED", "FAILED",
]
EventType = Literal[
    "TOOL_STARTED", "PRECHECK_RESULT", "USER_DECISION", "SUBMISSION_RESULT",
    "RPA_EXECUTION_LINKED", "OPERATION_RESULT", "RPA_STATUS_OBSERVED",
]
RpaStatus = Literal["PENDING_ASSIGNMENT", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TargetSummary(ClosedModel):
    platform: Id64 | None = None
    channelCode: Id64 | None = None
    itemCount: Count | None = None


class OperationRef(ClosedModel):
    operationKey: Id64
    operationId: Id64 | None = None
    traceId: Id64 | None = None
    agentSource: Id64 | None = None
    clientInstanceId: Id128 | None = None
    toolName: Id64
    operationType: OperationType
    targetSummary: TargetSummary | None = None


class EventPayload(ClosedModel):
    rpaStatus: RpaStatus | None = None
    itemCount: Count | None = None
    succeededCount: Count | None = None
    failedCount: Count | None = None


class LinkEvidence(ClosedModel):
    kind: Literal["VALIDATED_CREATE_RECEIPT"]
    taskPlanId: RpaId
    processVersionId: RpaId


def parse_stamp(value: str) -> datetime:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value):
        raise ValueError("RFC 3339 timezone required")
    result = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    if result.year < 1000:
        raise ValueError("Timestamp is out of database range")
    return result


def utc_json(value: datetime) -> str:
    return value.isoformat(timespec="microseconds") + "Z"


class OperationEventIn(ClosedModel):
    eventId: Id64
    eventSeq: Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]
    eventType: EventType
    eventStatus: OperationStatus | None = None
    occurredAt: Timestamp
    summary: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None
    payload: EventPayload | None = None
    errorCode: Id64 | None = None
    executionId: RpaId | None = None
    linkEvidence: LinkEvidence | None = None
    operation: OperationRef

    @field_validator("occurredAt")
    @classmethod
    def normalize_time(cls, value: str) -> str:
        try:
            return utc_json(parse_stamp(value))
        except OverflowError as exc:
            raise ValueError("Timestamp is out of range") from exc


class BatchEnvelope(ClosedModel):
    events: Annotated[list[object], Field(min_length=1, max_length=100)]
