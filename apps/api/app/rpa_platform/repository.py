from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from time import monotonic
from uuid import uuid4

from sqlalchemy import Engine, and_, delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from .schema import agent_bind_code, agent_device, audit_event, execution_artifact, execution_log, process, process_version, scheduler_lock, task_execution, task_plan, task_input_file
from .scheduling import next_cron_fire_utc
from .logs import normalize_entry, LEVELS
from .output_policy import result_enabled
from .parameters import validate_parameter_schema, validate_parameters
from .input_files import REFERENCE_PREFIX, excel_fields
from .shop_directory import ShopDirectoryError
from .shop_routing import assert_binding, retry_transaction, validate_directory_identity

SHOP_CLAIM_FAILURES = {
    'SHOP_VALIDATION_FAILED': '店铺任务领取校验失败',
    'SHOP_NOT_FOUND': '店铺已不在目录中',
    'SHOP_PLATFORM_MISMATCH': '店铺所属平台已变化',
    'SHOP_DIRECTORY_IDENTITY_CHANGED': '店铺名称已变化',
    'SHOP_BINDING_REVISION_CHANGED': '店铺绑定或浏览器 Profile 快照已失效',
    'SHOP_AGENT_UNAVAILABLE': '店铺绑定的机器人不可用',
}

AGENT_HEARTBEAT_INTERVAL_SECONDS = 5
AGENT_HEARTBEAT_TIMEOUT_SECONDS = 30


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    # ULID-compatible length for MVP IDs; ordering is not relied upon by storage.
    return uuid4().hex.upper()[:26]


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProcessRecord:
    id: str
    code: str
    name: str
    enabled: bool


@dataclass(frozen=True)
class VersionRecord:
    id: str
    process_id: str
    version: str
    status: str
    artifact_sha256: str


class RpaPlatformRepository:
    """Persistence primitives for the process/plan MVP.

    The repository deliberately keeps relationships as application-level IDs;
    the database schema does not create physical foreign keys.
    """

    def __init__(self, engine: Engine):
        self.engine = engine
        self._shop_retry_at = 0.0

    def create_process(self, *, code: str, name: str, created_by: str, description: str = "", owner: str = "") -> ProcessRecord:
        if not code.strip() or not name.strip() or not created_by.strip():
            raise ValueError("code, name and created_by are required")
        now = utc_now(); process_id = new_id()
        with self.engine.begin() as conn:
            try:
                conn.execute(insert(process).values(id=process_id, code=code.strip(), name=name.strip(), description=description, owner=owner, enabled=True, created_at=now, updated_at=now))
            except IntegrityError as exc:
                raise ValueError("PROCESS_CODE_ALREADY_EXISTS") from exc
            self._audit(conn, "PROCESS_CREATED", "PROCESS", process_id, created_by, None, {"code": code.strip(), "name": name.strip()})
        return ProcessRecord(process_id, code.strip(), name.strip(), True)

    def delete_process_if_empty(self, process_id: str) -> None:
        """Compensate a failed first-version publish before the process is visible."""
        with self.engine.begin() as conn:
            if conn.execute(select(process_version.c.id).where(process_version.c.process_id == process_id)).first() is None:
                conn.execute(process.delete().where(process.c.id == process_id))

    def list_processes(self):
        with self.engine.connect() as conn:
            rows = conn.execute(select(process).order_by(process.c.created_at.desc())).mappings().all()
            result = []
            for row in rows:
                versions = conn.execute(
                    select(process_version)
                    .where(process_version.c.process_id == row["id"])
                    .order_by(process_version.c.published_sequence.desc())
                ).mappings().all()
                latest = versions[0] if versions else None
                result.append({
                    **dict(row),
                    "enabled": any(version["status"] == "PUBLISHED" for version in versions),
                    "version_count": len(versions),
                    "version_list": "/".join(version["version"] for version in reversed(versions)),
                    "latest_version": latest["version"] if latest else None,
                    "latest_version_status": latest["status"] if latest else None,
                    "latest_published_at": latest["published_at"] if latest else None,
                })
            return result

    def list_versions(self, process_id: str):
        with self.engine.connect() as conn:
            return conn.execute(
                select(process_version)
                .where(process_version.c.process_id == process_id)
                .order_by(process_version.c.published_sequence.desc())
            ).mappings().all()

    def retire_version(self, version_id: str, actor: str):
        return self.set_version_status(version_id, "RETIRED", actor)

    def set_version_status(self, version_id: str, status: str, actor: str):
        if status not in {"PUBLISHED", "RETIRED"}:
            raise ValueError("INVALID_PROCESS_VERSION_STATUS")
        with self.engine.begin() as conn:
            row = conn.execute(select(process_version).where(process_version.c.id == version_id)).mappings().first()
            if row is None:
                raise ValueError("PROCESS_VERSION_NOT_FOUND")
            if row["status"] == status:
                return row
            now = utc_now()
            conn.execute(update(process_version).where(process_version.c.id == version_id).values(status=status, retired_at=now if status == "RETIRED" else None))
            published = conn.execute(select(process_version.c.id).where(process_version.c.process_id == row["process_id"], process_version.c.status == "PUBLISHED")).first() is not None
            conn.execute(update(process).where(process.c.id == row["process_id"]).values(enabled=published, updated_at=now))
            self._audit(conn, "PROCESS_VERSION_PUBLISHED" if status == "PUBLISHED" else "PROCESS_VERSION_RETIRED", "PROCESS_VERSION", version_id, actor, {"status": row["status"]}, {"status": status})
            return conn.execute(select(process_version).where(process_version.c.id == version_id)).mappings().one()

    def update_process(self, process_id: str, *, name: str, description: str, owner: str, actor: str):
        if not name.strip():
            raise ValueError("PROCESS_NAME_REQUIRED")
        with self.engine.begin() as conn:
            row = conn.execute(select(process).where(process.c.id == process_id)).mappings().first()
            if row is None:
                raise ValueError("PROCESS_NOT_FOUND")
            now = utc_now()
            conn.execute(update(process).where(process.c.id == process_id).values(name=name.strip(), description=description, owner=owner, updated_at=now))
            self._audit(conn, "PROCESS_UPDATED", "PROCESS", process_id, actor, {"name": row["name"], "description": row["description"], "owner": row["owner"]}, {"name": name.strip(), "description": description, "owner": owner})
            return conn.execute(select(process).where(process.c.id == process_id)).mappings().one()

    def delete_version(self, version_id: str, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(process_version).where(process_version.c.id == version_id)).mappings().first()
            if row is None:
                raise ValueError("PROCESS_VERSION_NOT_FOUND")
            process_id = row["process_id"]
            conn.execute(delete(process_version).where(process_version.c.id == version_id))
            remaining = conn.execute(select(process_version).where(process_version.c.process_id == process_id)).mappings().all()
            now = utc_now()
            if not remaining:
                conn.execute(delete(process).where(process.c.id == process_id))
                self._audit(conn, "PROCESS_DELETED", "PROCESS", process_id, actor, {"reason": "LAST_VERSION_DELETED"}, None)
                return row, True
            enabled = any(item["status"] == "PUBLISHED" for item in remaining)
            conn.execute(update(process).where(process.c.id == process_id).values(enabled=enabled, updated_at=now))
            self._audit(conn, "PROCESS_VERSION_DELETED", "PROCESS_VERSION", version_id, actor, {"process_id": process_id, "version": row["version"]}, None)
            return row, False

    def delete_process(self, process_id: str, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(process).where(process.c.id == process_id)).mappings().first()
            if row is None:
                raise ValueError("PROCESS_NOT_FOUND")
            versions = conn.execute(select(process_version).where(process_version.c.process_id == process_id)).mappings().all()
            conn.execute(delete(process_version).where(process_version.c.process_id == process_id))
            conn.execute(delete(process).where(process.c.id == process_id))
            self._audit(conn, "PROCESS_DELETED", "PROCESS", process_id, actor, {"code": row["code"], "version_count": len(versions)}, None)
            return versions

    def list_task_plans(self):
        with self.engine.connect() as conn:
            return conn.execute(
                select(task_plan, process_version.c.version.label("process_version"))
                .join(process_version, task_plan.c.process_version_id == process_version.c.id)
                .order_by(task_plan.c.created_at.desc())
            ).mappings().all()

    def list_executions(self, *, agent_id: str | None = None, limit: int | None = None):
        with self.engine.connect() as conn:
            query = select(task_execution).select_from(
                task_execution.outerjoin(task_plan, task_execution.c.plan_id == task_plan.c.id)
            ).order_by(task_execution.c.created_at.desc())
            if agent_id is not None:
                query = query.where(or_(
                    task_execution.c.agent_id == agent_id,
                    task_plan.c.agent_id == agent_id,
                ))
            if limit is not None:
                query = query.limit(limit)
            return conn.execute(query).mappings().all()

    def get_execution(self, execution_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()

    def list_execution_artifacts(self, execution_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(execution_artifact).where(execution_artifact.c.execution_id == execution_id).order_by(execution_artifact.c.created_at)).mappings().all()

    def register_execution_artifact(self, *, execution_id: str, agent_id: str, token: str, generation: int, artifact_type: str, file_name: str, object_key: str, content_sha256: str, size_bytes: int, content_type: str):
        now = utc_now()
        with self.engine.begin() as conn:
            self._assert_lease(conn, execution_id, agent_id, token, generation)
            artifact_id = new_id()
            object_key_hash = sha256(object_key)
            conn.execute(insert(execution_artifact).values(id=artifact_id, execution_id=execution_id, type=artifact_type, file_name=file_name, object_key=object_key, object_key_hash=object_key_hash, sha256=content_sha256, size_bytes=size_bytes, content_type=content_type or "application/octet-stream", created_at=now))
            return conn.execute(select(execution_artifact).where(execution_artifact.c.id == artifact_id)).mappings().one()

    def list_agents(self):
        cutoff = utc_now() - timedelta(seconds=AGENT_HEARTBEAT_TIMEOUT_SECONDS)
        with self.engine.connect() as conn:
            rows = conn.execute(select(agent_device).where(agent_device.c.deleted_at.is_(None)).order_by(agent_device.c.created_at.desc())).mappings().all()
            return [dict(row, status=("OFFLINE" if row["status"] == "ONLINE" and
                    (row["last_seen_at"] is None or row["last_seen_at"] <= cutoff) else row["status"])) for row in rows]

    def recover_expired_leases(self, now: datetime | None = None) -> int:
        now = now or utc_now()
        cutoff = now - timedelta(seconds=AGENT_HEARTBEAT_TIMEOUT_SECONDS)
        recovered = 0
        with self.engine.begin() as conn:
            stale_agents = conn.execute(select(agent_device.c.id).where(
                agent_device.c.status == "ONLINE",
                (agent_device.c.last_seen_at.is_(None)) | (agent_device.c.last_seen_at <= cutoff),
            )).scalars().all()
            if stale_agents:
                conn.execute(update(agent_device).where(agent_device.c.id.in_(stale_agents),
                    agent_device.c.status == "ONLINE",
                    (agent_device.c.last_seen_at.is_(None)) | (agent_device.c.last_seen_at <= cutoff),
                ).values(status="OFFLINE", updated_at=now))
            expired = conn.execute(select(task_execution).where(
                task_execution.c.status.in_(("QUEUED", "RUNNING")),
                ((task_execution.c.lease_until.is_not(None) & (task_execution.c.lease_until <= now)) |
                 (task_execution.c.agent_id.in_(stale_agents) if stale_agents else False)),
            ).order_by(task_execution.c.created_at).with_for_update()).mappings().all()
            for row in expired:
                eligibility = (task_execution.c.lease_until <= now) | (
                    task_execution.c.agent_id.in_(stale_agents) if stale_agents else False)
                if row["status"] == "QUEUED" and row["started_at"] is None and row["lease_token_hash"] is None:
                    requeue = row["cancel_requested_at"] is None
                    result = conn.execute(update(task_execution).where(
                        task_execution.c.id == row["id"], task_execution.c.status == "QUEUED",
                        task_execution.c.started_at.is_(None), task_execution.c.lease_generation == row["lease_generation"],
                        eligibility,
                    ).values(status="QUEUED" if requeue else "CANCELLED", agent_id=None if requeue else row["agent_id"],
                        lease_token_hash=None, lease_until=None, finished_at=None if requeue else now))
                    event, message = ("execution.lease_expired_requeued", "未开始的执行租约或 Agent 心跳过期，任务已返回队列") if requeue else ("execution.cancelled", "取消中的任务租约过期，任务已取消")
                else:
                    cancelled = row["cancel_requested_at"] is not None
                    values = ({"status": "CANCELLED", "finished_at": now} if cancelled else
                              {"status": "FAILED", "error_code": "AGENT_LEASE_EXPIRED",
                               "error_message": "Agent 执行租约过期，执行结果未知", "finished_at": now})
                    result = conn.execute(update(task_execution).where(
                        task_execution.c.id == row["id"],
                        task_execution.c.status.in_(("QUEUED", "RUNNING")),
                        task_execution.c.lease_token_hash.is_not(None),
                        task_execution.c.lease_generation == row["lease_generation"], eligibility,
                    ).values(**values, lease_token_hash=None, lease_until=None))
                    event, message = "execution.lease_expired_failed", "运行中的 Agent 租约过期，标记为失败且不自动重跑"
                if result.rowcount == 1:
                    self._platform_log(conn, row["id"], event, message, level="WARNING", fields={"agentId": row["agent_id"], "previousStatus": row["status"]})
                    recovered += 1
        return recovered

    def heartbeat_agent(self, agent_id: str, token: str, *, capabilities: dict | None = None, browsers: dict | None = None):
        now = utc_now()
        with self.engine.begin() as conn:
            values = {"last_seen_at": now, "updated_at": now, "status": "ONLINE"}
            if capabilities is not None:
                values["capabilities_json"] = capabilities
            if browsers is not None:
                values["browsers_json"] = browsers
            result = conn.execute(update(agent_device).where(
                agent_device.c.id == agent_id, agent_device.c.token_hash == sha256(token),
                agent_device.c.status != "REVOKED",
            ).values(**values))
            if result.rowcount != 1:
                raise ValueError("AGENT_TOKEN_INVALID")
        return now

    @staticmethod
    def _lock_agent(conn, agent_id):
        match = agent_device.c.id == agent_id
        if conn.dialect.name == "sqlite":
            conn.execute(update(agent_device).where(match).values(updated_at=agent_device.c.updated_at))
        return conn.execute(select(agent_device).where(match).with_for_update()).mappings().first()

    def set_agent_receive(self, agent_id: str, enabled: bool, actor: str | None = None):
        with self.engine.begin() as conn:
            agent = self._lock_agent(conn, agent_id)
            if agent is None or agent["status"] == "REVOKED":
                raise ValueError("AGENT_NOT_FOUND")
            if agent["receive_enabled"] == enabled:
                return
            conn.execute(update(agent_device).where(agent_device.c.id == agent_id)
                         .values(receive_enabled=enabled, updated_at=utc_now()))
            action = "AGENT_RECEIVE_RESUMED" if enabled else "AGENT_RECEIVE_PAUSED"
            self._audit(conn, action, "AGENT_DEVICE", agent_id, actor,
                        {"receiveEnabled": bool(agent["receive_enabled"])}, {"receiveEnabled": enabled})

    @retry_transaction
    def revoke_agent(self, agent_id: str, actor: str | None = None):
        with self.engine.begin() as conn:
            agent = self._lock_agent(conn, agent_id)
            if agent is None or agent["deleted_at"] is not None:
                raise ValueError("AGENT_NOT_FOUND")
            if agent["status"] == "REVOKED":
                return
            running = conn.execute(select(task_execution.c.id).where(
                task_execution.c.agent_id == agent_id, task_execution.c.status == "RUNNING",
            ).limit(1).with_for_update()).first()
            if running is not None:
                raise ValueError("AGENT_HAS_RUNNING_EXECUTIONS")
            conn.execute(update(agent_device).where(agent_device.c.id == agent_id)
                         .values(status="REVOKED", receive_enabled=False, token_hash=None, updated_at=utc_now()))
            conn.execute(update(task_execution).where(
                task_execution.c.agent_id == agent_id,
                task_execution.c.status.in_(("SUCCEEDED", "FAILED", "CANCELLED")),
                task_execution.c.lease_token_hash.is_not(None),
            ).values(lease_token_hash=None))
            self._audit(conn, "AGENT_UNBOUND", "AGENT_DEVICE", agent_id, actor,
                        {"status": agent["status"]}, {"status": "REVOKED"})

    @staticmethod
    def _expire_rebind_codes(conn, agent_id, now):
        conn.execute(update(agent_bind_code).where(
            agent_bind_code.c.target_agent_id == agent_id, agent_bind_code.c.used_at.is_(None),
            agent_bind_code.c.expires_at > now,
        ).values(expires_at=now))

    @retry_transaction
    def delete_agent(self, agent_id: str, actor: str):
        with self.engine.begin() as conn:
            agent = self._lock_agent(conn, agent_id)
            if agent is None:
                raise ValueError("AGENT_NOT_FOUND")
            if agent["deleted_at"] is not None:
                return
            if agent["status"] != "REVOKED":
                raise ValueError("AGENT_NOT_UNBOUND")
            active_plan = conn.execute(select(task_plan.c.id).where(
                task_plan.c.agent_id == agent_id, task_plan.c.enabled.is_(True),
                task_plan.c.next_fire_at.is_not(None),
            ).limit(1).with_for_update()).first()
            active_execution = conn.execute(select(task_execution.c.id)
                .outerjoin(task_plan, task_plan.c.id == task_execution.c.plan_id).where(
                    task_execution.c.status.in_(("PENDING_ASSIGNMENT", "QUEUED", "RUNNING")),
                    or_(task_execution.c.agent_id == agent_id,
                        and_(task_execution.c.agent_id.is_(None), task_plan.c.agent_id == agent_id)),
                ).limit(1).with_for_update()).first()
            if active_plan is not None or active_execution is not None:
                raise ValueError("AGENT_HAS_ACTIVE_WORK")
            now = utc_now()
            conn.execute(update(agent_device).where(agent_device.c.id == agent_id)
                         .values(deleted_at=now, fingerprint_hash=None, updated_at=now))
            self._expire_rebind_codes(conn, agent_id, now)
            self._audit(conn, "AGENT_DELETED", "AGENT_DEVICE", agent_id, actor, None, {"deleted": True})

    def publish_version(self, *, process_id: str, version: str, artifact_key: str, artifact_sha256: str, artifact_size: int, manifest: dict, parameter_schema: dict, created_by: str, result_schema: dict | None = None) -> VersionRecord:
        validate_parameter_schema(parameter_schema)
        if not version.strip() or not created_by.strip():
            raise ValueError("version and created_by are required")
        if result_enabled(manifest):
            if result_schema is None:
                raise ValueError('RESULT_SCHEMA_REQUIRED')
            if not isinstance(result_schema, dict):
                raise ValueError('RESULT_SCHEMA_INVALID')
        else:
            result_schema = None
        with self.engine.begin() as conn:
            if conn.execute(select(process.c.id).where(process.c.id == process_id)).first() is None:
                raise ValueError("PROCESS_NOT_FOUND")
            max_seq = conn.execute(select(process_version.c.published_sequence).order_by(process_version.c.published_sequence.desc())).scalar() or 0
            version_id = new_id(); now = utc_now()
            try:
                conn.execute(insert(process_version).values(id=version_id, process_id=process_id, version=version.strip(), published_sequence=max_seq + 1, status="PUBLISHED", artifact_key=artifact_key, artifact_sha256=artifact_sha256, artifact_size=artifact_size, manifest_json=manifest, parameter_schema_json=parameter_schema, result_schema_json=result_schema, published_at=now, created_by=created_by.strip()))
            except IntegrityError as exc:
                raise ValueError("VERSION_ALREADY_EXISTS") from exc
            self._audit(conn, "PROCESS_VERSION_PUBLISHED", "PROCESS_VERSION", version_id, created_by, None, {"process_id": process_id, "version": version.strip(), "artifact_sha256": artifact_sha256})
            conn.execute(update(process).where(process.c.id == process_id).values(enabled=True, updated_at=now))
        return VersionRecord(version_id, process_id, version.strip(), "PUBLISHED", artifact_sha256)

    def set_process_enabled(self, process_id: str, enabled: bool, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(process).where(process.c.id == process_id)).mappings().first()
            if row is None: raise ValueError("PROCESS_NOT_FOUND")
            conn.execute(update(process).where(process.c.id == process_id).values(enabled=enabled, updated_at=utc_now()))
            self._audit(conn, "PROCESS_ENABLED" if enabled else "PROCESS_DISABLED", "PROCESS", process_id, actor, {"enabled": bool(row["enabled"])}, {"enabled": enabled})

    @retry_transaction
    def set_plan_enabled(self, plan_id: str, enabled: bool, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().first()
            if row is None: raise ValueError("TASK_PLAN_NOT_FOUND")
            if row["trigger_type"] == "IMMEDIATE":
                raise ValueError("TASK_PLAN_NOT_SCHEDULABLE")
            if row["trigger_type"] == "SCHEDULED" and row["last_fire_at"] is not None:
                raise ValueError("TASK_PLAN_ALREADY_TRIGGERED")
            if enabled and row["agent_id"]:
                agent = self._lock_agent(conn, row["agent_id"])
                if agent is not None and agent["deleted_at"] is not None:
                    raise ValueError("AGENT_NOT_FOUND")
            conn.execute(update(task_plan).where(task_plan.c.id == plan_id).values(enabled=enabled, updated_at=utc_now()))
            self._audit(conn, "TASK_PLAN_RESUMED" if enabled else "TASK_PLAN_PAUSED", "TASK_PLAN", plan_id, actor, {"enabled": bool(row["enabled"])}, {"enabled": enabled})

    def cancel_execution(self, execution_id: str, actor: str):
        with self.engine.begin() as conn:
            self._lock_log_stream(conn, execution_id)
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
            if row is None: raise ValueError("EXECUTION_NOT_FOUND")
            if row["status"] in {"SUCCEEDED", "FAILED", "CANCELLED"}: return row["status"]
            new_status = "CANCELLED" if row["status"] in {"PENDING_ASSIGNMENT", "QUEUED"} and row["lease_token_hash"] is None else row["status"]
            values = {"cancel_requested_at": utc_now()}
            if new_status == "CANCELLED": values["status"] = "CANCELLED"; values["finished_at"] = utc_now()
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(**values))
            self._audit(conn, "EXECUTION_CANCEL_REQUESTED", "TASK_EXECUTION", execution_id, actor, {"status": row["status"]}, {"cancel_requested_at": True})
            self._platform_log(conn, execution_id, 'execution.cancel_requested', new_status)
            return new_status

    def execution_cancel_requested(self, execution_id: str, agent_id: str, token: str, generation: int) -> bool:
        with self.engine.connect() as conn:
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
            now = utc_now()
            if row is None:
                raise ValueError('EXECUTION_NOT_FOUND')
            if row['agent_id'] != agent_id or row['lease_token_hash'] != sha256(token) or row['lease_generation'] != generation or row['lease_until'] is None or row['lease_until'] <= now:
                raise ValueError('LEASE_INVALID')
            return row['cancel_requested_at'] is not None

    def execution_input_file_for_lease(self, execution_id: str, agent_id: str, token: str, generation: int, file_id: str):
        with self.engine.begin() as conn:
            execution = self._assert_lease(conn, execution_id, agent_id, token, generation)
            version = conn.execute(select(process_version).where(process_version.c.id == execution['process_version_id'])).mappings().one()
            rows = self._input_files(conn, version, execution['input_snapshot_json'])
            file_row = next((item for item in rows if item['id'] == file_id), None)
            if file_row is None:
                raise ValueError('INPUT_FILE_NOT_REFERENCED')
            return file_row

    def latest_published_version(self, process_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(process_version).where(process_version.c.process_id == process_id, process_version.c.status == "PUBLISHED").order_by(process_version.c.published_sequence.desc())).mappings().first()

    @retry_transaction
    def create_task_plan(self, *, process_id: str, agent_id: str, name: str, trigger_type: str, created_by: str, process_version_id: str | None = None, expected_version_id: str | None = None, cron_expression: str | None = None, scheduled_at: datetime | None = None, parameters: dict | None = None, browser: dict | None = None, origin_type: str | None = None):
        if trigger_type not in {"IMMEDIATE", "SCHEDULED", "CRON"}:
            raise ValueError("INVALID_TRIGGER_TYPE")
        if (trigger_type == "CRON") != bool(cron_expression):
            raise ValueError("CRON_EXPRESSION_REQUIRED_OR_FORBIDDEN")
        plan_id = new_id(); now = utc_now()
        if trigger_type == "SCHEDULED":
            if scheduled_at is None or scheduled_at.tzinfo is None:
                raise ValueError("SCHEDULED_TIME_INVALID")
            scheduled_at = scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
            if scheduled_at <= now:
                raise ValueError("SCHEDULED_TIME_INVALID")
        elif scheduled_at is not None:
            raise ValueError("SCHEDULED_TIME_FORBIDDEN")
        next_fire_at = next_cron_fire_utc(cron_expression, now) if trigger_type == "CRON" else scheduled_at
        with self.engine.begin() as conn:
            if process_version_id is None:
                latest = conn.execute(select(process_version).where(process_version.c.process_id == process_id, process_version.c.status == "PUBLISHED").order_by(process_version.c.published_sequence.desc())).mappings().first()
                if latest is None:
                    raise ValueError("PUBLISHED_VERSION_NOT_FOUND")
                process_version_id = latest["id"]
            if expected_version_id is not None and expected_version_id != process_version_id:
                raise ValueError("TASK_PLAN_VERSION_CHANGED")
            version = conn.execute(select(process_version).where(process_version.c.id == process_version_id, process_version.c.process_id == process_id, process_version.c.status == "PUBLISHED")).mappings().first()
            if version is None:
                raise ValueError("VERSION_UNAVAILABLE")
            from .shop_routing import canonical_parameters
            parameters = canonical_parameters(self,conn,process_id,version,origin_type,parameters)
            validate_parameters(version["parameter_schema_json"], parameters if parameters is not None else {})
            self._input_files(conn, version, parameters or {}, created_by)
            from .shop_routing import resolve
            routing = resolve(self, conn, process_id, version, origin_type, agent_id, browser, created_by)
            if routing['agent_id'] is None:
                raise ValueError('AGENT_REQUIRED')
            conn.execute(insert(task_plan).values(id=plan_id, process_id=process_id, process_version_id=process_version_id, **routing, name=name.strip(), trigger_type=trigger_type, cron_expression=cron_expression, scheduled_at=scheduled_at, parameters_json=parameters or {}, enabled=True, next_fire_at=next_fire_at, last_fire_at=None, created_by=created_by.strip(), created_at=now, updated_at=now))
            self._audit(conn, "TASK_PLAN_CREATED", "TASK_PLAN", plan_id, created_by, None, {"process_version_id": process_version_id, "trigger_type": trigger_type})
        return plan_id, process_version_id

    @retry_transaction
    def create_immediate_task(self, *, process_id: str, agent_id: str | None, request_id: str,
                              created_by: str, name: str, expected_version_id: str | None = None,
                              parameters: dict | None = None, browser: dict | None = None, origin_type: str | None = None):
        request_hash = sha256(request_id)
        parameters = parameters or {}
        with self.engine.begin() as conn:
            # Serialize same-process creates before the request-id lookup. A
            # locking read sees a concurrent committed winner under REPEATABLE READ.
            conn.execute(select(process.c.id).where(process.c.id == process_id).with_for_update()).first()
            existing = conn.execute(select(task_execution).where(
                task_execution.c.request_id_hash == request_hash
            ).with_for_update()).mappings().first()
            if existing is not None:
                original_plan = conn.execute(select(task_plan).where(task_plan.c.id == existing['plan_id'])).mappings().one()
                if original_plan['routing_policy'] != 'LEGACY':
                    replay_parameters = dict(parameters)
                    shop_snapshot = original_plan['routing_snapshot_json'] or {}
                    original_version = conn.execute(select(process_version).where(process_version.c.id == existing['process_version_id'])).mappings().one()
                    for field in ('shopName','originType'):
                        if field in original_version['parameter_schema_json'].get('properties',{}) and field not in replay_parameters:
                            replay_parameters[field] = shop_snapshot.get(field)
                    if (original_plan['process_id'] != process_id or original_plan['origin_type'] != (origin_type.strip() if origin_type else None)
                            or existing['input_snapshot_json'] != replay_parameters or original_plan['created_by'] != created_by
                            or (expected_version_id and expected_version_id != existing['process_version_id'])
                            or (agent_id and agent_id != original_plan['agent_id'])):
                        raise ValueError('REQUEST_ID_CONFLICT')
                return existing["plan_id"], existing["process_version_id"], existing, False

            process_row = conn.execute(select(process).where(process.c.id == process_id)).mappings().first()
            if process_row is None:
                raise ValueError("PROCESS_NOT_FOUND")
            version = conn.execute(select(process_version).where(
                process_version.c.process_id == process_id,
                process_version.c.status == "PUBLISHED",
            ).order_by(process_version.c.published_sequence.desc())).mappings().first()
            if version is None or not process_row["enabled"]:
                raise ValueError("PUBLISHED_VERSION_NOT_FOUND")
            if expected_version_id is not None and expected_version_id != version["id"]:
                raise ValueError("TASK_PLAN_VERSION_CHANGED")
            if agent_id is not None:
                agent = conn.execute(select(agent_device.c.status).where(
                    agent_device.c.id == agent_id
                )).first()
                if agent is None or agent[0] == "REVOKED":
                    raise ValueError("AGENT_NOT_FOUND")
            from .shop_routing import canonical_parameters
            parameters = canonical_parameters(self,conn,process_id,version,origin_type,parameters)
            validate_parameters(version["parameter_schema_json"], parameters)
            self._input_files(conn, version, parameters, created_by)
            from .shop_routing import resolve
            routing = resolve(self, conn, process_id, version, origin_type, agent_id, browser, created_by)
            agent_id = routing['agent_id']

            now = utc_now()
            plan_id = new_id()
            execution_id = new_id()
            conn.execute(insert(task_plan).values(
                id=plan_id, process_id=process_id, process_version_id=version["id"],
                **routing, name=name.strip(), trigger_type="IMMEDIATE",
                cron_expression=None, scheduled_at=None, parameters_json=parameters,
                enabled=True, next_fire_at=None, last_fire_at=None,
                created_by=created_by.strip(), created_at=now, updated_at=now,
            ))
            from .shop_routing import execution_snapshot
            saved_plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().one()
            snapshot = execution_snapshot(conn, saved_plan)
            conn.execute(insert(task_execution).values(
                **snapshot, id=execution_id, plan_id=plan_id, request_id=request_id,
                request_id_hash=request_hash, scheduled_fire_time=None,
                process_version_id=version["id"], artifact_sha256=version["artifact_sha256"],
                status="QUEUED" if agent_id else "PENDING_ASSIGNMENT", attempt=1, lease_generation=0,
                input_snapshot_json=parameters, created_at=now,
            ))
            self._audit(conn, "TASK_PLAN_CREATED", "TASK_PLAN", plan_id, created_by,
                        None, {"process_version_id": version["id"], "trigger_type": "IMMEDIATE"})
            self._audit(conn, "TASK_EXECUTION_CREATED", "TASK_EXECUTION", execution_id,
                        created_by, None, {"plan_id": plan_id, "process_version_id": version["id"]})
            initial_status = "QUEUED" if agent_id else "PENDING_ASSIGNMENT"
            self._platform_log(conn, execution_id, "execution.created", initial_status)
            execution = conn.execute(select(task_execution).where(
                task_execution.c.id == execution_id
            )).mappings().one()
            return plan_id, version["id"], execution, True

    def assign_pending_executions(self, now: datetime | None = None) -> int:
        now = now or utc_now()
        cutoff = now - timedelta(seconds=AGENT_HEARTBEAT_TIMEOUT_SECONDS)
        assigned = 0
        with self.engine.begin() as conn:
            pending = conn.execute(select(task_execution).where(
                task_execution.c.status == "PENDING_ASSIGNMENT",
                task_execution.c.cancel_requested_at.is_(None),
            ).order_by(task_execution.c.created_at, task_execution.c.id).with_for_update()).mappings().all()
            for execution in pending:
                candidates = conn.execute(select(agent_device).where(
                    agent_device.c.status == "ONLINE",
                    agent_device.c.last_seen_at > cutoff,
                    agent_device.c.receive_enabled == True,  # noqa: E712
                    agent_device.c.token_hash.is_not(None),
                ).order_by(agent_device.c.id).with_for_update()).mappings().all()
                loads = []
                for candidate in candidates:
                    statuses = conn.execute(select(task_execution.c.status).select_from(
                        task_execution.outerjoin(task_plan, task_execution.c.plan_id == task_plan.c.id)
                    ).where(
                        or_(task_execution.c.agent_id == candidate["id"],
                            and_(task_execution.c.agent_id.is_(None), task_plan.c.agent_id == candidate["id"])),
                        task_execution.c.status.in_(("QUEUED", "RUNNING")),
                    )).scalars().all()
                    if "RUNNING" not in statuses:
                        loads.append((len(statuses), candidate["id"]))
                if not loads:
                    continue
                _, agent_id = min(loads)
                result = conn.execute(update(task_execution).where(
                    task_execution.c.id == execution["id"],
                    task_execution.c.status == "PENDING_ASSIGNMENT",
                ).values(agent_id=agent_id, status="QUEUED"))
                if result.rowcount != 1:
                    continue
                if execution["plan_id"]:
                    conn.execute(update(task_plan).where(
                        task_plan.c.id == execution["plan_id"], task_plan.c.agent_id.is_(None),
                    ).values(agent_id=agent_id, updated_at=now))
                self._platform_log(conn, execution["id"], "execution.assigned", "任务已分配 Agent", fields={"agentId": agent_id})
                assigned += 1
        return assigned

    def get_agent_name(self, agent_id: str | None) -> str | None:
        if not agent_id:
            return None
        with self.engine.connect() as conn:
            return conn.execute(select(agent_device.c.name).where(agent_device.c.id == agent_id)).scalar_one_or_none()

    def register_input_file(self, *, file_id, version_id, parameter_name, file_name, object_key, digest, size, content_type, actor):
        with self.engine.begin() as conn:
            conn.execute(insert(task_input_file).values(id=file_id, process_version_id=version_id, parameter_name=parameter_name, file_name=file_name, object_key=object_key, sha256=digest, size_bytes=size, content_type=content_type, created_by=actor, created_at=utc_now()))
            self._audit(conn, 'INPUT_FILE_UPLOADED', 'TASK_INPUT_FILE', file_id, actor, None, {'fileName': file_name, 'sizeBytes': size})

    def get_input_file(self, file_id):
        with self.engine.connect() as conn:
            return conn.execute(select(task_input_file).where(task_input_file.c.id == file_id)).mappings().first()

    def _input_files(self, conn, version, parameters, actor=None):
        result = []
        allowed = excel_fields(version['parameter_schema_json'])
        for name, value in parameters.items():
            if not isinstance(value, str) or not value.startswith(REFERENCE_PREFIX):
                continue
            if name not in allowed:
                raise ValueError('INPUT_FILE_PARAMETER_INVALID')
            row = conn.execute(select(task_input_file).where(task_input_file.c.id == value[len(REFERENCE_PREFIX):]).with_for_update()).mappings().first()
            if row is None:
                raise ValueError('INPUT_FILE_NOT_FOUND')
            if row['process_version_id'] != version['id'] or row['parameter_name'] != name:
                raise ValueError('INPUT_FILE_BINDING_INVALID')
            if actor is not None and row['created_by'] != actor:
                raise ValueError('INPUT_FILE_OWNER_MISMATCH')
            result.append(row)
        return result

    def execution_input_files(self, execution_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().one()
            version = conn.execute(select(process_version).where(process_version.c.id == row['process_version_id'])).mappings().one()
            return self._input_files(conn, version, row['input_snapshot_json'])

    def input_file_for_lease(self, execution_id, file_id, agent_id, token, generation):
        with self.engine.begin() as conn:
            execution = self._assert_lease(conn, execution_id, agent_id, token, generation)
            if execution['status'] not in {'PENDING_ASSIGNMENT', 'QUEUED', 'RUNNING'}:
                raise ValueError('LEASE_INVALID')
            version = conn.execute(select(process_version).where(process_version.c.id == execution['process_version_id'])).mappings().one()
            rows = self._input_files(conn, version, execution['input_snapshot_json'])
            row = next((item for item in rows if item['id'] == file_id), None)
            if row is None:
                raise ValueError('INPUT_FILE_NOT_REFERENCED')
            return row

    def delete_input_file(self, file_id, actor):
        with self.engine.begin() as conn:
            row = conn.execute(select(task_input_file).where(task_input_file.c.id == file_id).with_for_update()).mappings().first()
            if row is None:
                raise ValueError('INPUT_FILE_NOT_FOUND')
            if row['created_by'] != actor:
                raise ValueError('INPUT_FILE_OWNER_MISMATCH')
            ref = REFERENCE_PREFIX + file_id
            plans = conn.execute(select(task_plan.c.parameters_json)).scalars().all()
            executions = conn.execute(select(task_execution.c.input_snapshot_json)).scalars().all()
            if any(ref in values.values() for values in plans + executions):
                raise ValueError('INPUT_FILE_IN_USE')
            conn.execute(delete(task_input_file).where(task_input_file.c.id == file_id))
            self._audit(conn, 'INPUT_FILE_DELETED', 'TASK_INPUT_FILE', file_id, actor, {'fileName': row['file_name']}, None)
            return row

    def get_task_plan(self, plan_id: str):
        with self.engine.connect() as conn:
            return conn.execute(
                select(task_plan, process_version.c.version.label("process_version"))
                .join(process_version, task_plan.c.process_version_id == process_version.c.id)
                .where(task_plan.c.id == plan_id)
            ).mappings().first()

    def get_version(self, version_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(process_version).where(process_version.c.id == version_id)).mappings().first()

    def active_execution_for_plan(self, plan_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(task_execution).where(task_execution.c.plan_id == plan_id, task_execution.c.status.in_(("PENDING_ASSIGNMENT", "QUEUED", "RUNNING"))).limit(1)).mappings().first()

    def list_due_plans(self, now: datetime | None = None):
        now = now or utc_now()
        with self.engine.connect() as conn:
            return conn.execute(select(task_plan).where(task_plan.c.enabled == True, task_plan.c.trigger_type.in_(["CRON", "SCHEDULED"]), task_plan.c.next_fire_at <= now).order_by(task_plan.c.next_fire_at)).mappings().all()  # noqa: E712

    def fire_scheduled_plan(self, plan_id: str, now: datetime) -> bool:
        # Lock and consume the one-time schedule in the same transaction as its execution.
        with self.engine.begin() as conn:
            plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id, task_plan.c.enabled == True, task_plan.c.trigger_type == "SCHEDULED", task_plan.c.next_fire_at <= now).with_for_update()).mappings().first()
            if plan is None:
                return False
            version = conn.execute(select(process_version).where(process_version.c.id == plan["process_version_id"], process_version.c.status == "PUBLISHED")).mappings().first()
            if version is None:
                return False
            request_id = f"scheduled:{plan_id}:{plan['scheduled_at'].isoformat()}"
            execution_id = new_id()
            from .shop_routing import execution_snapshot
            plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().first() if plan_id else None
            if plan and plan['routing_policy']=='SHOP_AFFINITY':
                from .shop_routing import validate_directory_identity
                validate_directory_identity(self,plan['routing_snapshot_json'])
            snapshot = execution_snapshot(conn, plan) if plan else {}
            conn.execute(insert(task_execution).values(**snapshot, id=execution_id, plan_id=plan_id, request_id=request_id, request_id_hash=sha256(request_id), scheduled_fire_time=plan["scheduled_at"], process_version_id=version["id"], artifact_sha256=version["artifact_sha256"], status="QUEUED", attempt=1, lease_generation=0, input_snapshot_json=plan["parameters_json"], created_at=now))
            self._platform_log(conn, execution_id, "execution.created", "QUEUED")
            conn.execute(update(task_plan).where(task_plan.c.id == plan_id).values(enabled=False, next_fire_at=None, last_fire_at=now, updated_at=now))
            return True

    def advance_plan(self, plan_id: str, next_fire_at: datetime, fired_at: datetime | None = None) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(task_plan).where(task_plan.c.id == plan_id).values(next_fire_at=next_fire_at, last_fire_at=fired_at or utc_now(), updated_at=utc_now()))

    def try_acquire_scheduler_leader(self, owner_id: str, lease_seconds: int = 30) -> bool:
        now = utc_now(); until = now + timedelta(seconds=lease_seconds)
        try:
            with self.engine.begin() as conn:
                row = conn.execute(select(scheduler_lock).where(scheduler_lock.c.lock_name == "cron")).mappings().first()
                if row is None:
                    conn.execute(insert(scheduler_lock).values(lock_name="cron", owner_id=owner_id, lease_until=until, updated_at=now))
                    return True
                if row["owner_id"] == owner_id or row["lease_until"] <= now:
                    result = conn.execute(update(scheduler_lock).where(scheduler_lock.c.lock_name == "cron", ((scheduler_lock.c.owner_id == owner_id) | (scheduler_lock.c.lease_until <= now))).values(owner_id=owner_id, lease_until=until, updated_at=now))
                    return result.rowcount == 1
                return False
        except IntegrityError as exc:
            # The outer transaction has rolled back before treating a competing
            # first insert as a normal lost election.
            args = getattr(exc.orig, "args", ())
            if args and args[0] == 1062:
                return False
            raise

    def renew_scheduler_leader(self, owner_id: str, lease_seconds: int = 30) -> bool:
        """仅延长当前仍有效的领导租约；过期后必须重新竞选。"""
        now = utc_now()
        # 每次独立开启事务/连接，不复用 tick 正在处理计划的连接。
        with self.engine.begin() as conn:
            result = conn.execute(update(scheduler_lock).where(
                scheduler_lock.c.lock_name == "cron",
                scheduler_lock.c.owner_id == owner_id,
                scheduler_lock.c.lease_until > now,
            ).values(lease_until=now + timedelta(seconds=lease_seconds), updated_at=now))
            # owner 和有效期在同一条 UPDATE 中校验，避免先查后写的竞争窗口。
            return result.rowcount == 1

    def create_execution(self, *, plan_id: str | None, request_id: str, process_version_id: str, artifact_sha256: str, input_snapshot: dict, scheduled_fire_time: datetime | None = None, actor_id: str | None = None):
        request_hash = sha256(request_id); now = utc_now()
        with self.engine.begin() as conn:
            existing = conn.execute(select(task_execution).where(task_execution.c.request_id_hash == request_hash)).mappings().first()
            if existing:
                return existing, False
            execution_id = new_id()
            from .shop_routing import execution_snapshot
            plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().first() if plan_id else None
            if plan and plan['routing_policy']=='SHOP_AFFINITY':
                from .shop_routing import validate_directory_identity
                validate_directory_identity(self,plan['routing_snapshot_json'])
            snapshot = execution_snapshot(conn, plan) if plan else {}
            conn.execute(insert(task_execution).values(**snapshot, id=execution_id, plan_id=plan_id, request_id=request_id, request_id_hash=request_hash, scheduled_fire_time=scheduled_fire_time, process_version_id=process_version_id, artifact_sha256=artifact_sha256, status="QUEUED", attempt=1, lease_generation=0, input_snapshot_json=input_snapshot, created_at=now))
            self._platform_log(conn, execution_id, 'execution.created', 'QUEUED')
            if actor_id:
                self._audit(conn, "TASK_PLAN_TRIGGERED", "TASK_EXECUTION", execution_id, actor_id, None, {"plan_id": plan_id})
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().one()
            return row, True

    def append_logs(self, execution_id: str, entries: list[dict], *, agent_id: str | None = None, token: str | None = None, generation: int | None = None) -> int:
        if not entries:
            return 0
        now = utc_now()
        with self.engine.begin() as conn:
            self._lock_log_stream(conn, execution_id)
            if agent_id is not None and token is not None and generation is not None:
                self._assert_log_writer(conn, execution_id, agent_id, token, generation)
            current = conn.execute(select(execution_log.c.seq).where(execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq.desc())).scalar() or 0
            accepted = 0
            for entry in entries:
                value = normalize_entry(entry)
                if value['event_id'] is not None:
                    prior = conn.execute(select(execution_log.c.payload_hash).where(execution_log.c.execution_id == execution_id, execution_log.c.event_id == value['event_id'])).first()
                    if prior:
                        if prior[0] != value['payload_hash']:
                            raise ValueError('LOG_EVENT_CONFLICT')
                        continue
                current += 1
                conn.execute(insert(execution_log).values(**{**value, 'event_time': value['event_time'] or now}, execution_id=execution_id, seq=current, ingested_at=now))
                accepted += 1
        return accepted

    @staticmethod
    def _lock_log_stream(conn, execution_id):
        # An actual row write serializes SQLite writers as well as MySQL writers.
        conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(lease_generation=task_execution.c.lease_generation))
        if conn.execute(select(task_execution.c.id).where(task_execution.c.id == execution_id).with_for_update()).first() is None:
            raise ValueError('EXECUTION_NOT_FOUND')

    def _platform_log(self, conn, execution_id, event, message, *, level='INFO', fields=None):
        self._lock_log_stream(conn, execution_id)
        current = conn.execute(select(execution_log.c.seq).where(execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq.desc())).scalar() or 0
        now = utc_now()
        conn.execute(insert(execution_log).values(execution_id=execution_id, seq=current + 1, event_id=new_id(), log_source='PLATFORM', event_time=now, ingested_at=now, level=level, event=event, message=message, step=None, fields_json=fields or {}))

    def _assert_log_writer(self, conn, execution_id, agent_id, token, generation):
        row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
        device = conn.execute(select(agent_device.c.status).where(agent_device.c.id == agent_id)).first()
        if device is None or device[0] == 'REVOKED' or row is None or row['agent_id'] != agent_id or row['lease_token_hash'] != sha256(token) or row['lease_generation'] != generation:
            raise ValueError('LEASE_INVALID')
        if row['status'] in {'SUCCEEDED', 'FAILED', 'CANCELLED'}:
            if row['finished_at'] is None or utc_now() > row['finished_at'] + timedelta(hours=24):
                raise ValueError('LOG_REPLAY_EXPIRED')
        else:
            self._assert_lease(conn, execution_id, agent_id, token, generation)

    def list_logs(self, execution_id: str, *, after_seq: int = 0, log_source: str | None = None, limit: int = 100, level: str | None = None, keyword: str | None = None, event: str | None = None, from_time: datetime | None = None, to_time: datetime | None = None):
        if after_seq < 0 or not 1 <= limit <= 501:
            raise ValueError('LOG_QUERY_INVALID')
        with self.engine.connect() as conn:
            if conn.execute(select(task_execution.c.id).where(task_execution.c.id == execution_id)).first() is None:
                raise ValueError('EXECUTION_NOT_FOUND')
            query = select(execution_log).where(execution_log.c.execution_id == execution_id, execution_log.c.seq > after_seq)
            if log_source:
                if log_source not in {"PLATFORM", "PROCESS"}: raise ValueError("INVALID_LOG_SOURCE")
                query = query.where(execution_log.c.log_source == log_source)
            if level:
                if level not in LEVELS: raise ValueError('INVALID_LOG_LEVEL')
                query = query.where(execution_log.c.level == level)
            if keyword:
                query = query.where(execution_log.c.message.contains(keyword, autoescape=True))
            if event:
                query = query.where(execution_log.c.event == event)
            if from_time: query = query.where(execution_log.c.event_time >= from_time)
            if to_time: query = query.where(execution_log.c.event_time <= to_time)
            return conn.execute(query.order_by(execution_log.c.seq).limit(limit)).mappings().all()

    def create_bind_code(self, username: str, ttl_seconds: int = 600, *, target_agent_id: str | None = None):
        code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:12].upper()
        now = utc_now()
        record_id = new_id()
        expires = now + timedelta(seconds=ttl_seconds)
        with self.engine.begin() as conn:
            if target_agent_id is not None:
                agent = self._lock_agent(conn, target_agent_id)
                if agent is None or agent["deleted_at"] is not None:
                    raise ValueError("AGENT_NOT_FOUND")
                if agent["status"] != "REVOKED":
                    raise ValueError("AGENT_NOT_UNBOUND")
            conn.execute(insert(agent_bind_code).values(
                id=record_id, code_hash=sha256(code), created_by=username, created_at=now,
                expires_at=expires, target_agent_id=target_agent_id,
            ))
            self._audit(conn, "AGENT_BIND_CODE_CREATED", "AGENT_BIND_CODE", record_id, username, None,
                        {"expires_at": expires.isoformat(), "targetAgentId": target_agent_id})
        return record_id, code, expires

    def bind_agent(self, *, code: str, name: str, fingerprint: str, agent_version: str = "", capabilities: dict | None = None, browsers: dict | None = None):
        token = "agt_" + secrets.token_urlsafe(32)
        try:
            with self.engine.begin() as conn:
                code_hash = sha256(code)
                bind = conn.execute(select(agent_bind_code).where(
                    agent_bind_code.c.code_hash == code_hash,
                )).mappings().first()
                if bind is None or bind["used_at"] is not None:
                    raise ValueError("BIND_CODE_INVALID")

                target = bind["target_agent_id"]
                agent_id = target or new_id()
                if target is not None:
                    agent = self._lock_agent(conn, target)
                    if agent is None or agent["status"] != "REVOKED" or agent["deleted_at"] is not None:
                        raise ValueError("BIND_CODE_INVALID")
                    name = agent["name"]

                now = utc_now()
                consumed = conn.execute(update(agent_bind_code).where(
                    agent_bind_code.c.id == bind["id"], agent_bind_code.c.used_at.is_(None),
                    agent_bind_code.c.expires_at > now,
                ).values(used_at=now, used_agent_id=agent_id))
                if consumed.rowcount != 1:
                    raise ValueError("BIND_CODE_INVALID")

                values = dict(name=name, fingerprint=fingerprint, fingerprint_hash=sha256(fingerprint),
                              agent_version=agent_version, capabilities_json=capabilities or {},
                              browsers_json=browsers or {}, interactive_session=True,
                              token_hash=sha256(token), updated_at=now)
                if target is not None:
                    conn.execute(update(agent_device).where(agent_device.c.id == agent_id)
                                 .values(**values, status="OFFLINE", receive_enabled=False, last_seen_at=None))
                    self._expire_rebind_codes(conn, agent_id, now)
                else:
                    conn.execute(insert(agent_device).values(
                        **values, id=agent_id, status="ONLINE", receive_enabled=True,
                        os="windows", arch="x64", last_seen_at=now, created_at=now,
                    ))
                self._audit(conn, "AGENT_REBOUND" if target else "AGENT_BOUND", "AGENT_DEVICE",
                            agent_id, bind["created_by"], None, {"name": name})
        except IntegrityError:
            with self.engine.connect() as conn:
                conflicting_id = conn.execute(select(agent_device.c.id).where(
                    agent_device.c.fingerprint_hash == sha256(fingerprint),
                )).scalar_one_or_none()
            if conflicting_id is not None and conflicting_id != agent_id:
                raise ValueError("AGENT_FINGERPRINT_CONFLICT") from None
            raise
        return agent_id, token

    def _shop_claim_ready(self, conn, candidate):
        """在领取事务内校验单条候选。返回 False 时继续扫描队列。"""
        # 目录故障影响所有店铺，退避期间仍可领取普通任务。
        if monotonic() < self._shop_retry_at:
            return False
        try:
            validate_directory_identity(self, candidate['routing_snapshot_json'])
            assert_binding(conn, candidate)
        except ShopDirectoryError:
            self._shop_retry_at = monotonic() + AGENT_HEARTBEAT_INTERVAL_SECONDS
            return False
        except ValueError as exc:
            code = str(exc)
            # 迁移中的绑定可恢复，保留排队状态。
            if code == 'SHOP_BINDING_MIGRATING':
                return False
            if code not in SHOP_CLAIM_FAILURES:
                # 未登记的异常文本可能包含内部信息，统一使用公开错误码。
                code = 'SHOP_VALIDATION_FAILED'
            message = SHOP_CLAIM_FAILURES[code]
            # 避免覆盖并发取消或领取，只有成功变更状态才写失败日志。
            result = conn.execute(update(task_execution).where(
                task_execution.c.id == candidate['id'],
                task_execution.c.status == 'QUEUED',
                task_execution.c.cancel_requested_at.is_(None),
            ).values(status='FAILED', error_code=code, error_message=message, finished_at=utc_now()))
            if result.rowcount == 1:
                self._platform_log(conn, candidate['id'], 'execution.shop_validation_failed',
                                   message, level='ERROR', fields={'errorCode': code})
            return False
        return True

    @retry_transaction
    def claim_execution(self, *, agent_id: str, lease_seconds: int = 60):
        now = utc_now()
        self.recover_expired_leases(now)
        heartbeat_cutoff = now - timedelta(seconds=AGENT_HEARTBEAT_TIMEOUT_SECONDS)
        with self.engine.begin() as conn:
            agent = self._lock_agent(conn, agent_id)
            if (agent is None or agent["status"] != "ONLINE" or not agent["receive_enabled"]
                    or not agent["token_hash"] or agent["last_seen_at"] is None
                    or agent["last_seen_at"] <= heartbeat_cutoff):
                raise ValueError("AGENT_NOT_READY")
            queued = conn.execute(
                select(task_execution)
                .where(task_execution.c.status == "QUEUED")
                .order_by(task_execution.c.created_at)
            ).mappings().all()
            row = None
            for candidate in queued:
                if candidate["cancel_requested_at"] is not None:
                    continue
                if candidate["agent_id"] is not None and candidate["agent_id"] != agent_id:
                    continue
                if candidate['routing_policy'] == 'SHOP_AFFINITY':
                    if candidate['agent_id'] != agent_id or not self._shop_claim_ready(conn, candidate):
                        continue
                if candidate["plan_id"] is None:
                    row = candidate
                    break
                plan = conn.execute(select(task_plan).where(task_plan.c.id == candidate["plan_id"])).mappings().first()
                if plan is None:
                    continue
                bound_agent = conn.execute(select(agent_device.c.id).where(agent_device.c.id == plan["agent_id"])).first()
                # Enforce fixed-agent routing once the bound device exists;
                # retain compatibility for plans created with legacy placeholder IDs.
                if bound_agent is None or plan["agent_id"] == agent_id:
                    row = candidate
                    break
            if row is None:
                return None
            token = secrets.token_urlsafe(32)
            generation = int(row["lease_generation"]) + 1
            until = now + timedelta(seconds=lease_seconds)
            result = conn.execute(
                update(task_execution).where(task_execution.c.id == row["id"], task_execution.c.status == "QUEUED")
                .values(status="RUNNING", agent_id=agent_id, lease_token_hash=sha256(token), lease_generation=generation, lease_until=until, started_at=now)
            )
            if result.rowcount != 1:
                return None
            updated = conn.execute(select(task_execution).where(task_execution.c.id == row["id"])).mappings().one()
            self._platform_log(conn, updated['id'], 'execution.claimed', 'execution claimed', fields={'agentId': agent_id})
            self._platform_log(conn, updated['id'], 'execution.running', 'Agent 已领取执行，开始本机准备与运行', fields={'agentId': agent_id})
            return updated, token

    def renew_lease(self, *, execution_id: str, agent_id: str, token: str, generation: int, lease_seconds: int = 60):
        now = utc_now(); until = now + timedelta(seconds=lease_seconds)
        with self.engine.begin() as conn:
            result = conn.execute(update(task_execution).where(
                task_execution.c.id == execution_id,
                task_execution.c.agent_id == agent_id,
                task_execution.c.lease_token_hash == sha256(token),
                task_execution.c.lease_generation == generation,
                task_execution.c.lease_until > now,
                task_execution.c.status.in_(("QUEUED", "RUNNING")),
            ).values(lease_until=until))
            if result.rowcount != 1:
                raise ValueError("LEASE_INVALID")
            return {"executionId": execution_id, "generation": generation, "until": until.isoformat()}

    def _assert_lease(self, conn, execution_id: str, agent_id: str, token: str, generation: int):
        row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
        now = utc_now()
        if row is None or row["agent_id"] != agent_id or row["lease_token_hash"] != sha256(token) or row["lease_generation"] != generation or row["lease_until"] is None or row["lease_until"] <= now:
            raise ValueError("LEASE_INVALID")
        return row

    def update_execution_status(self, *, execution_id: str, agent_id: str, token: str, generation: int, status: str, error_code: str | None = None, error_message: str | None = None):
        allowed = {"RUNNING"}
        if status not in allowed:
            raise ValueError("INVALID_EXECUTION_STATUS")
        with self.engine.begin() as conn:
            self._lock_log_stream(conn, execution_id)
            current = self._assert_lease(conn, execution_id, agent_id, token, generation)
            if current["status"] == "RUNNING":
                return "RUNNING"
            if current["status"] != "RUNNING":
                raise ValueError("EXECUTION_ALREADY_FINISHED")
            values = {"status": status}
            if error_code is not None: values["error_code"] = error_code
            if error_message is not None: values["error_message"] = error_message[:2000]
            values["started_at"] = current["started_at"] or utc_now()
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(**values))
            self._platform_log(conn, execution_id, 'execution.' + status.lower(), status)
        return status

    def complete_execution(self, *, execution_id: str, agent_id: str, token: str, generation: int, status: str, exit_code: int, output: dict | None = None, error_code: str | None = None, error_message: str | None = None):
        if status not in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            raise ValueError("INVALID_FINAL_STATUS")
        # Agent contract/infra failures may override a zero process exit.
        if status == "SUCCEEDED" and exit_code != 0:
            status = "FAILED"
            error_code = error_code or "PROCESS_EXIT_NONZERO"
        with self.engine.begin() as conn:
            self._lock_log_stream(conn, execution_id)
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
            if row is None:
                raise ValueError('EXECUTION_NOT_FOUND')
            version = conn.execute(select(process_version.c.manifest_json).where(process_version.c.id == row['process_version_id'])).first()
            output_enabled = result_enabled(version[0]) if version else False
            stored_output = output if output_enabled else None
            if row['status'] in {'SUCCEEDED', 'FAILED', 'CANCELLED'}:
                device = conn.execute(select(agent_device.c.status).where(agent_device.c.id == agent_id)).first()
                if device is None or device[0] == 'REVOKED' or row['agent_id'] != agent_id or row['lease_token_hash'] != sha256(token) or row['lease_generation'] != generation:
                    raise ValueError('LEASE_INVALID')
                same_result = row['status'] == status and row['exit_code'] == exit_code and row['output_snapshot_json'] == stored_output and row['error_code'] == error_code and row['error_message'] == (error_message[:2000] if error_message else None)
                if not same_result:
                    raise ValueError('COMPLETION_CONFLICT')
                return status
            row = self._assert_lease(conn, execution_id, agent_id, token, generation)
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(status=status, exit_code=exit_code, output_snapshot_json=stored_output, error_code=error_code, error_message=error_message[:2000] if error_message else None, finished_at=utc_now(), lease_until=None))
            self._platform_log(conn, execution_id, 'execution.completed', status, level='INFO' if status in {'SUCCEEDED', 'CANCELLED'} else 'ERROR', fields={'exitCode': exit_code})
        return status

    @staticmethod
    def _audit(conn, action: str, resource_type: str, resource_id: str, actor_id: str | None, before: dict | None, after: dict | None) -> None:
        conn.execute(insert(audit_event).values(id=new_id(), actor_type="USER" if actor_id else "SYSTEM", actor_id=actor_id, action=action, resource_type=resource_type, resource_id=resource_id, before_json=before, after_json=after, created_at=utc_now()))
