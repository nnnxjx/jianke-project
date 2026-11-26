from __future__ import annotations

from datetime import datetime

from sqlalchemy import Engine, and_, insert, or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError, OperationalError

from ..rpa_platform.schema import process, process_version, task_execution
from .gateway_identity import GatewayPrincipal
from .schema import event, operation
from .schemas import OperationEventIn, parse_stamp
from .service import EventRejected, TERMINAL, event_hash, may_follow, new_ulid

METADATA = {
    "operation_id": "operationId", "trace_id": "traceId", "agent_source": "agentSource",
    "client_instance_id": "clientInstanceId", "tool_name": "toolName",
    "operation_type": "operationType", "target_summary": "targetSummary",
}


class AgentOperationRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def append(self, principal: GatewayPrincipal, item: OperationEventIn, received_at: datetime):
        digest = event_hash(item)
        for _ in range(3):
            try:
                with self.engine.begin() as conn:
                    return self._append(conn, principal, item, received_at, digest)
            except IntegrityError as exc:
                code = getattr(exc.orig, "sqlite_errorname", "")
                args = getattr(exc.orig, "args", ())
                if code not in {"SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY"} and args[:1] != (1062,):
                    raise
            except OperationalError as exc:
                code = getattr(exc.orig, "sqlite_errorcode", 0) or 0
                args = getattr(exc.orig, "args", ())
                if (code & 255) not in {5, 6} and args[:1] not in {(1205,), (1213,)}:
                    raise
        raise EventRejected("EVENT_WRITE_RETRY", retryable=True)

    @staticmethod
    def _lock_operation(conn, principal, item, received_at):
        source = principal.write_source
        ref = item.operation
        key_filter = (operation.c.source_system == source, operation.c.operation_key == ref.operationKey)
        values = dict(id=new_ulid(), source_system=source, operation_key=ref.operationKey,
                      tool_name=ref.toolName, operation_type=ref.operationType,
                      created_at=received_at, updated_at=received_at)
        # 只记录首次入库时的对端，后续上报不覆盖已有地址或历史空值。
        if principal.source_ip is not None and principal.source_ip_origin:
            values.update(source_ip=principal.source_ip.packed, source_ip_origin=principal.source_ip_origin)
        if conn.dialect.name == "sqlite":
            statement = sqlite_insert(operation).values(**values).on_conflict_do_nothing(
                index_elements=[operation.c.source_system, operation.c.operation_key]
            )
        else:
            statement = mysql_insert(operation).values(**values).on_duplicate_key_update(id=operation.c.id)
        conn.execute(statement)
        return conn.execute(select(operation).where(*key_filter).with_for_update()).mappings().one()

    def _append(self, conn, principal, item, received_at, digest):
        row = self._lock_operation(conn, principal, item, received_at)
        source, operation_id = row["source_system"], row["id"]
        duplicate = conn.execute(select(event).where(
            event.c.source_system == source, event.c.event_id == item.eventId
        )).mappings().first()
        if duplicate:
            if duplicate["payload_hash"] != digest or duplicate["agent_operation_id"] != operation_id:
                raise EventRejected("EVENT_ID_CONFLICT")
            return "DUPLICATE", operation_id, duplicate["id"]

        operation_events = event.c.agent_operation_id == operation_id
        if conn.execute(select(event.c.id).where(operation_events, event.c.event_seq == item.eventSeq)).first():
            raise EventRejected("EVENT_SEQ_CONFLICT")
        values = {}
        ref = item.operation.model_dump(mode="json", exclude_none=True)
        for column, field in METADATA.items():
            incoming = ref.get(field)
            if incoming is None:
                continue
            if row[column] is None:
                values[column] = incoming
            elif row[column] != incoming:
                raise EventRejected("OPERATION_METADATA_CONFLICT")
        self._check_execution(conn, principal, item, operation_events)

        occurred = parse_stamp(item.occurredAt)
        status = item.eventStatus
        if status is not None:
            previous = self._check_state(conn, operation_events, item.eventSeq, status)
            if item.eventSeq > row["last_status_seq"]:
                values.update(status=status, last_status_seq=item.eventSeq)
            if status in TERMINAL and previous not in TERMINAL:
                values["finished_at"] = occurred
        if item.eventType == "TOOL_STARTED" and (row["started_at"] is None or occurred < row["started_at"]):
            values["started_at"] = occurred

        record_id = new_ulid()
        conn.execute(insert(event).values(
            id=record_id, agent_operation_id=operation_id, source_system=source, event_id=item.eventId,
            event_seq=item.eventSeq, event_type=item.eventType, event_status=status, payload_hash=digest,
            summary=item.summary, payload_json=item.payload.model_dump(exclude_none=True) if item.payload else None,
            error_code=item.errorCode, execution_id=item.executionId,
            link_evidence_json=item.linkEvidence.model_dump() if item.linkEvidence else None,
            occurred_at=occurred, received_at=received_at,
        ))
        conn.execute(update(operation).where(operation.c.id == operation_id).values(
            **values, updated_at=max(row["updated_at"], received_at)
        ))
        return "ACCEPTED", operation_id, record_id

    @staticmethod
    def _check_state(conn, operation_events, seq, status):
        states = select(event.c.event_status).where(operation_events, event.c.event_status.is_not(None))
        previous = conn.execute(states.where(event.c.event_seq < seq).order_by(event.c.event_seq.desc()).limit(1)).scalar()
        following = conn.execute(states.where(event.c.event_seq > seq).order_by(event.c.event_seq).limit(1)).scalar()
        if (previous and not may_follow(previous, status)) or (following and not may_follow(status, following)):
            raise EventRejected("OPERATION_STATE_CONFLICT")
        return previous

    @staticmethod
    def _check_execution(conn, principal, item, operation_events):
        if item.eventType == "RPA_STATUS_OBSERVED":
            existing = conn.execute(select(event.c.id).where(
                operation_events, event.c.execution_id == item.executionId,
                event.c.event_type == "RPA_EXECUTION_LINKED", event.c.event_seq < item.eventSeq,
            ).limit(1)).first()
            if not existing:
                raise EventRejected("EXECUTION_LINK_PENDING", retryable=True)
        if item.eventType == "RPA_EXECUTION_LINKED":
            evidence = item.linkEvidence
            execution_process = task_execution.outerjoin(
                process_version, task_execution.c.process_version_id == process_version.c.id
            ).outerjoin(process, process_version.c.process_id == process.c.id)
            row = conn.execute(select(
                task_execution.c.id, task_execution.c.plan_id, task_execution.c.process_version_id,
                process.c.id.label("process_id"),
            ).select_from(execution_process).where(task_execution.c.id == item.executionId)).mappings().first()
            if not row or row["id"] != item.executionId:
                raise EventRejected("RPA_EXECUTION_NOT_FOUND")
            process_id = row["process_id"]
            authorized_process = process_id and (principal.link_all_processes or process_id in principal.link_process_ids)
            if (not authorized_process or row["plan_id"] != evidence.taskPlanId
                    or row["process_version_id"] != evidence.processVersionId):
                raise EventRejected("EXECUTION_LINK_UNVERIFIED")

    def list(self, sources, filters, start, end, position, limit):
        query = select(operation).where(operation.c.created_at >= start, operation.c.created_at < end)
        if sources is not None:
            query = query.where(operation.c.source_system.in_(sources))
        for field, value in filters.items():
            query = query.where(operation.c[field] == value)
        if position is not None:
            stamp, record_id = position
            query = query.where(or_(operation.c.created_at < stamp, and_(
                operation.c.created_at == stamp, operation.c.id < record_id
            )))
        with self.engine.connect() as conn:
            return conn.execute(query.order_by(operation.c.created_at.desc(), operation.c.id.desc()).limit(limit)).mappings().all()

    def detail(self, sources, record_id, event_after, event_limit, execution_after, execution_limit):
        with self.engine.connect() as conn:
            query = select(operation).where(operation.c.id == record_id)
            if sources is not None:
                query = query.where(operation.c.source_system.in_(sources))
            row = conn.execute(query).mappings().first()
            if row is None:
                return None
            rows = conn.execute(select(event).where(
                event.c.agent_operation_id == record_id, event.c.event_seq > event_after
            ).order_by(event.c.event_seq).limit(event_limit)).mappings().all()
            executions = select(event.c.execution_id).distinct().where(
                event.c.agent_operation_id == record_id, event.c.event_type == "RPA_EXECUTION_LINKED",
                event.c.execution_id.is_not(None),
            )
            if execution_after:
                executions = executions.where(event.c.execution_id > execution_after)
            ids = conn.execute(executions.order_by(event.c.execution_id).limit(execution_limit)).scalars().all()
            return row, rows, ids
