from __future__ import annotations

import json
import logging
import re
from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from datetime import timedelta
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .gateway_identity import GatewayPrincipal, gateway_principal
from .repository import AgentOperationRepository
from .schemas import BatchEnvelope, Id64, Id128, OperationStatus, OperationType, RecordId, Timestamp, parse_stamp, utc_json
from .service import MAX_BODY, canonical, ingest_batch, utc_now

logger = logging.getLogger(__name__)
WriteIdentity = Annotated[GatewayPrincipal | None, Depends(gateway_principal)]
Cursor = Annotated[str, Field(min_length=1, max_length=512)]


class ListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fromTime: Timestamp | None = None
    toTime: Timestamp | None = None
    sourceSystem: Id64 | None = None
    agentSource: Id64 | None = None
    clientInstanceId: Id128 | None = None
    operationId: Id64 | None = None
    toolName: Id64 | None = None
    operationType: OperationType | None = None
    status: OperationStatus | None = None
    cursor: Cursor | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class DetailQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eventCursor: Cursor | None = None
    eventLimit: Annotated[int, Field(ge=1, le=100)] = 30
    executionCursor: Cursor | None = None
    executionLimit: Annotated[int, Field(ge=1, le=100)] = 30


LIST_FIELDS = {
    "sourceSystem": "source_system", "agentSource": "agent_source",
    "clientInstanceId": "client_instance_id", "operationId": "operation_id", "toolName": "tool_name",
    "operationType": "operation_type", "status": "status",
}
OPERATION_FIELDS = {
    "sourceSystem": "source_system", "operationKey": "operation_key", "operationId": "operation_id",
    "traceId": "trace_id", "agentSource": "agent_source", "clientInstanceId": "client_instance_id",
    "toolName": "tool_name", "operationType": "operation_type", "targetSummary": "target_summary", "status": "status",
}
EVENT_FIELDS = {
    "eventId": "event_id", "eventSeq": "event_seq", "eventType": "event_type", "eventStatus": "event_status",
    "summary": "summary", "payload": "payload_json", "errorCode": "error_code", "executionId": "execution_id",
    "linkEvidence": "link_evidence_json",
}


def error(code: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code})


def parse_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("invalid JSON number")


def operation_response(row, *, detail=False):
    result = {"id": row["id"], **{key: row[col] for key, col in OPERATION_FIELDS.items()}}
    for key, col in (("startedAt", "started_at"), ("finishedAt", "finished_at"),
                     ("createdAt", "created_at"), ("updatedAt", "updated_at")):
        result[key] = utc_json(row[col]) if row[col] is not None else None
    if not detail:
        del result["traceId"]
    else:
        result["lastStatusSeq"] = row["last_status_seq"]
        result["sourceIp"] = None
        result["sourceIpOrigin"] = None
    return result


def event_response(row):
    return {
        **{key: row[col] for key, col in EVENT_FIELDS.items()},
        "occurredAt": utc_json(row["occurred_at"]), "receivedAt": utc_json(row["received_at"]),
    }


def cursor_scope(*parts):
    return sha256(canonical(parts)).hexdigest()


def encode_cursor(scope, position):
    return urlsafe_b64encode(canonical([scope, position])).decode("ascii").rstrip("=")


def decode_cursor(token: str, scope: str):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", token):
            raise ValueError("invalid cursor encoding")
        actual_scope, position = json.loads(b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True))
        if scope != actual_scope:
            raise ValueError("cursor scope mismatch")
        return position
    except (ValueError, TypeError, Base64Error, RecursionError) as exc:
        raise ValueError("invalid cursor") from exc


def window(query, decoded, now):
    if decoded is not None:
        if not isinstance(decoded, list) or len(decoded) != 4 or any(not isinstance(x, str) for x in decoded):
            raise ValueError("bad cursor position")
        start, end = parse_stamp(decoded[0]), parse_stamp(decoded[1])
        position = parse_stamp(decoded[2]), decoded[3]
        if not start <= position[0] < end or not re.fullmatch(r"[0-7][0-9A-HJKMNP-TV-Z]{25}", position[1]):
            raise ValueError("bad cursor position")
    else:
        end, start, position = now, now - timedelta(days=7), None
    if bool(query.fromTime) != bool(query.toTime):
        raise ValueError("missing time bound")
    if query.fromTime:
        given_start, given_end = parse_stamp(query.fromTime), parse_stamp(query.toTime)
        if decoded is not None and (start, end) != (given_start, given_end):
            raise ValueError("cursor time range mismatch")
        start, end = given_start, given_end
    if not start < end or end - start > timedelta(days=31):
        raise ValueError("invalid time range")
    return start, end, position


def register_agent_operation_routes(
    app: FastAPI, repository: AgentOperationRepository, *, shared_read_sources: frozenset[str],
    shared_read_all_sources: bool = False,
) -> None:
    router = APIRouter(prefix="/svc/agent-operations", tags=["agent-operations"])
    # 仅显式全来源模式可跳过 SQL 的来源过滤，分页游标随读取策略绑定。
    read_sources = None if shared_read_all_sources else shared_read_sources
    read_scope = "all-sources" if shared_read_all_sources else sorted(shared_read_sources)

    @router.post("/events/batch", openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": BatchEnvelope.model_json_schema()}}
    }})
    async def batch(request: Request, principal: WriteIdentity):
        if principal is None:
            return error("AGENT_LOG_AUTH_REQUIRED", 401)
        if not principal.write_source:
            return error("AGENT_LOG_WRITE_FORBIDDEN", 403)
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return error("AGENT_LOG_CONTENT_TYPE_INVALID", 415)
        if request.headers.get("content-encoding", "identity").lower() != "identity":
            return error("AGENT_LOG_CONTENT_TYPE_INVALID", 415)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                return error("AGENT_LOG_BATCH_TOO_LARGE", 413)
            body.extend(chunk)
        received_at = utc_now()
        try:
            parsed = json.loads(body.decode("utf-8"), object_pairs_hook=parse_object, parse_constant=invalid_constant)
        except (ValueError, RecursionError):
            return error("AGENT_LOG_INVALID_JSON", 400)
        try:
            data = BatchEnvelope.model_validate(parsed)
        except ValidationError:
            return error("AGENT_LOG_BATCH_INVALID", 422)
        try:
            return await run_in_threadpool(ingest_batch, repository, principal, data.events, received_at)
        except SQLAlchemyError:
            logger.warning("Agent operation batch storage unavailable")
            return error("AGENT_LOG_STORAGE_UNAVAILABLE", 503)

    @router.get("")
    def list_operations(query: Annotated[ListQuery, Query()], principal: WriteIdentity):
        if read_sources is not None and not read_sources:
            return error("AGENT_LOG_READ_FORBIDDEN", 403)
        if principal is None:
            return error("AGENT_LOG_AUTH_REQUIRED", 401)
        if read_sources is not None and query.sourceSystem and query.sourceSystem not in read_sources:
            return error("AGENT_LOG_READ_FORBIDDEN", 403)
        filters = {column: getattr(query, field) for field, column in LIST_FIELDS.items() if getattr(query, field) is not None}
        scope = cursor_scope("list", read_scope, filters, query.fromTime, query.toTime)
        try:
            decoded = decode_cursor(query.cursor, scope) if query.cursor else None
            if query.cursor and decoded is None:
                raise ValueError("missing cursor position")
            start, end, position = window(query, decoded, utc_now())
        except (ValueError, OverflowError):
            return error("AGENT_LOG_CURSOR_INVALID" if query.cursor else "AGENT_LOG_TIME_RANGE_INVALID", 400)
        try:
            rows = repository.list(read_sources, filters, start, end, position, query.limit + 1)
        except SQLAlchemyError:
            logger.warning("Agent operation list storage unavailable")
            return error("AGENT_LOG_STORAGE_UNAVAILABLE", 503)
        items = rows[:query.limit]
        more = len(rows) > query.limit
        return {
            "items": [operation_response(row) for row in items],
            "hasMore": more,
            "nextCursor": encode_cursor(scope, [
                utc_json(start), utc_json(end), utc_json(items[-1]["created_at"]), items[-1]["id"]
            ]) if more else None,
        }

    @router.get("/{id}")
    def get_operation(id: RecordId, query: Annotated[DetailQuery, Query()], principal: WriteIdentity):
        if read_sources is not None and not read_sources:
            return error("AGENT_LOG_READ_FORBIDDEN", 403)
        if principal is None:
            return error("AGENT_LOG_AUTH_REQUIRED", 401)
        event_scope = cursor_scope("event", id, read_scope)
        execution_scope = cursor_scope("execution", id, read_scope)
        try:
            event_after = decode_cursor(query.eventCursor, event_scope) if query.eventCursor else 0
            execution_after = decode_cursor(query.executionCursor, execution_scope) if query.executionCursor else ""
            if type(event_after) is not int or not 0 <= event_after <= 2**53 - 1:
                raise ValueError("invalid event position")
            if not isinstance(execution_after, str) or (execution_after and not re.fullmatch(r"[A-Z0-9]{26}", execution_after)):
                raise ValueError("invalid execution position")
        except ValueError:
            return error("AGENT_LOG_CURSOR_INVALID", 400)
        try:
            detail = repository.detail(read_sources, id, event_after, query.eventLimit + 1,
                                       execution_after, query.executionLimit + 1)
        except SQLAlchemyError:
            logger.warning("Agent operation detail storage unavailable")
            return error("AGENT_LOG_STORAGE_UNAVAILABLE", 503)
        if detail is None:
            return error("AGENT_OPERATION_NOT_FOUND", 404)
        row, events, ids = detail
        event_more, execution_more = len(events) > query.eventLimit, len(ids) > query.executionLimit
        events, ids = events[:query.eventLimit], ids[:query.executionLimit]
        return {
            "operation": operation_response(row, detail=True),
            "events": {
                "items": [event_response(item) for item in events], "hasMore": event_more,
                "nextCursor": encode_cursor(event_scope, events[-1]["event_seq"]) if event_more else None,
            },
            "executions": {
                "items": [{
                    "executionId": execution_id,
                    "logs": {
                        "method": "GET", "platformApiPath": f"/api/v1/executions/{execution_id}/logs",
                        "cursorParameter": "afterSeq", "limitParameter": "limit",
                    },
                } for execution_id in ids],
                "hasMore": execution_more,
                "nextCursor": encode_cursor(execution_scope, ids[-1]) if execution_more else None,
            },
        }

    app.include_router(router)
