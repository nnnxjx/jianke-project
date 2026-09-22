from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import uuid4

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from .schema import agent_bind_code, agent_device, audit_event, execution_artifact, execution_log, process, process_version, scheduler_lock, task_execution, task_plan
from .scheduling import next_cron_fire_utc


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
            return conn.execute(select(task_plan).order_by(task_plan.c.created_at.desc())).mappings().all()

    def list_executions(self):
        with self.engine.connect() as conn:
            return conn.execute(select(task_execution).order_by(task_execution.c.created_at.desc())).mappings().all()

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
        with self.engine.connect() as conn:
            return conn.execute(select(agent_device).order_by(agent_device.c.created_at.desc())).mappings().all()

    def heartbeat_agent(self, agent_id: str, token: str, *, capabilities: dict | None = None, browsers: dict | None = None):
        now = utc_now()
        with self.engine.begin() as conn:
            row = conn.execute(select(agent_device).where(agent_device.c.id == agent_id, agent_device.c.token_hash == sha256(token), agent_device.c.status != "REVOKED")).mappings().first()
            if row is None: raise ValueError("AGENT_TOKEN_INVALID")
            values = {"last_seen_at": now, "updated_at": now, "status": "ONLINE"}
            if capabilities is not None: values["capabilities_json"] = capabilities
            if browsers is not None: values["browsers_json"] = browsers
            conn.execute(update(agent_device).where(agent_device.c.id == agent_id).values(**values))
        return now

    def set_agent_receive(self, agent_id: str, enabled: bool):
        with self.engine.begin() as conn:
            result = conn.execute(update(agent_device).where(agent_device.c.id == agent_id, agent_device.c.status != "REVOKED").values(receive_enabled=enabled, updated_at=utc_now()))
            if result.rowcount != 1: raise ValueError("AGENT_NOT_FOUND")

    def revoke_agent(self, agent_id: str):
        with self.engine.begin() as conn:
            result = conn.execute(update(agent_device).where(agent_device.c.id == agent_id).values(status="REVOKED", receive_enabled=False, token_hash=None, updated_at=utc_now()))
            if result.rowcount != 1: raise ValueError("AGENT_NOT_FOUND")

    def publish_version(self, *, process_id: str, version: str, artifact_key: str, artifact_sha256: str, artifact_size: int, manifest: dict, parameter_schema: dict, created_by: str, result_schema: dict | None = None) -> VersionRecord:
        if not version.strip() or not created_by.strip():
            raise ValueError("version and created_by are required")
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

    def set_plan_enabled(self, plan_id: str, enabled: bool, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().first()
            if row is None: raise ValueError("TASK_PLAN_NOT_FOUND")
            conn.execute(update(task_plan).where(task_plan.c.id == plan_id).values(enabled=enabled, updated_at=utc_now()))
            self._audit(conn, "TASK_PLAN_RESUMED" if enabled else "TASK_PLAN_PAUSED", "TASK_PLAN", plan_id, actor, {"enabled": bool(row["enabled"])}, {"enabled": enabled})

    def cancel_execution(self, execution_id: str, actor: str):
        with self.engine.begin() as conn:
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().first()
            if row is None: raise ValueError("EXECUTION_NOT_FOUND")
            if row["status"] in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST"}: return row["status"]
            new_status = "CANCELLED" if row["status"] == "QUEUED" else "CANCELLING"
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(status=new_status, cancel_requested_at=utc_now()))
            self._audit(conn, "EXECUTION_CANCEL_REQUESTED", "TASK_EXECUTION", execution_id, actor, {"status": row["status"]}, {"status": new_status})
            return new_status

    def latest_published_version(self, process_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(process_version).where(process_version.c.process_id == process_id, process_version.c.status == "PUBLISHED").order_by(process_version.c.published_sequence.desc())).mappings().first()

    def create_task_plan(self, *, process_id: str, agent_id: str, name: str, trigger_type: str, created_by: str, process_version_id: str | None = None, cron_expression: str | None = None, parameters: dict | None = None, browser: dict | None = None):
        if process_version_id is None:
            latest = self.latest_published_version(process_id)
            if latest is None:
                raise ValueError("PUBLISHED_VERSION_NOT_FOUND")
            process_version_id = latest["id"]
        if trigger_type not in {"IMMEDIATE", "CRON"}:
            raise ValueError("INVALID_TRIGGER_TYPE")
        if (trigger_type == "CRON") != bool(cron_expression):
            raise ValueError("CRON_EXPRESSION_REQUIRED_OR_FORBIDDEN")
        plan_id = new_id(); now = utc_now()
        next_fire_at = next_cron_fire_utc(cron_expression, now) if trigger_type == "CRON" else None
        with self.engine.begin() as conn:
            version = conn.execute(select(process_version).where(process_version.c.id == process_version_id, process_version.c.process_id == process_id, process_version.c.status == "PUBLISHED")).mappings().first()
            if version is None:
                raise ValueError("VERSION_UNAVAILABLE")
            conn.execute(insert(task_plan).values(id=plan_id, process_id=process_id, process_version_id=process_version_id, agent_id=agent_id, name=name.strip(), trigger_type=trigger_type, cron_expression=cron_expression, parameters_json=parameters or {}, browser_json=browser or {}, enabled=True, next_fire_at=next_fire_at, last_fire_at=None, created_by=created_by.strip(), created_at=now, updated_at=now))
            self._audit(conn, "TASK_PLAN_CREATED", "TASK_PLAN", plan_id, created_by, None, {"process_version_id": process_version_id, "trigger_type": trigger_type})
        return plan_id, process_version_id

    def get_task_plan(self, plan_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().first()

    def get_version(self, version_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(process_version).where(process_version.c.id == version_id)).mappings().first()

    def active_execution_for_plan(self, plan_id: str):
        with self.engine.connect() as conn:
            return conn.execute(select(task_execution).where(task_execution.c.plan_id == plan_id, task_execution.c.status.in_(("QUEUED", "LEASED", "PREPARING", "RUNNING", "CANCELLING"))).limit(1)).mappings().first()

    def list_due_plans(self, now: datetime | None = None):
        now = now or utc_now()
        with self.engine.connect() as conn:
            return conn.execute(select(task_plan).where(task_plan.c.enabled == True, task_plan.c.trigger_type == "CRON", task_plan.c.next_fire_at <= now).order_by(task_plan.c.next_fire_at)).mappings().all()  # noqa: E712

    def advance_plan(self, plan_id: str, next_fire_at: datetime, fired_at: datetime | None = None) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(task_plan).where(task_plan.c.id == plan_id).values(next_fire_at=next_fire_at, last_fire_at=fired_at or utc_now(), updated_at=utc_now()))

    def try_acquire_scheduler_leader(self, owner_id: str, lease_seconds: int = 30) -> bool:
        now = utc_now(); until = now + timedelta(seconds=lease_seconds)
        with self.engine.begin() as conn:
            row = conn.execute(select(scheduler_lock).where(scheduler_lock.c.lock_name == "cron")).mappings().first()
            if row is None:
                conn.execute(insert(scheduler_lock).values(lock_name="cron", owner_id=owner_id, lease_until=until, updated_at=now))
                return True
            if row["owner_id"] == owner_id or row["lease_until"] <= now:
                conn.execute(update(scheduler_lock).where(scheduler_lock.c.lock_name == "cron", ((scheduler_lock.c.owner_id == owner_id) | (scheduler_lock.c.lease_until <= now))).values(owner_id=owner_id, lease_until=until, updated_at=now))
                return True
            return False

    def create_execution(self, *, plan_id: str | None, request_id: str, process_version_id: str, artifact_sha256: str, input_snapshot: dict, scheduled_fire_time: datetime | None = None, actor_id: str | None = None):
        request_hash = sha256(request_id); now = utc_now()
        with self.engine.begin() as conn:
            existing = conn.execute(select(task_execution).where(task_execution.c.request_id_hash == request_hash)).mappings().first()
            if existing:
                return existing, False
            execution_id = new_id()
            conn.execute(insert(task_execution).values(id=execution_id, plan_id=plan_id, request_id=request_id, request_id_hash=request_hash, scheduled_fire_time=scheduled_fire_time, process_version_id=process_version_id, artifact_sha256=artifact_sha256, status="QUEUED", attempt=1, lease_generation=0, input_snapshot_json=input_snapshot, created_at=now))
            if actor_id:
                self._audit(conn, "TASK_PLAN_TRIGGERED", "TASK_EXECUTION", execution_id, actor_id, None, {"plan_id": plan_id})
            row = conn.execute(select(task_execution).where(task_execution.c.id == execution_id)).mappings().one()
            return row, True

    def append_logs(self, execution_id: str, entries: list[dict], *, agent_id: str | None = None, token: str | None = None, generation: int | None = None) -> int:
        if not entries:
            return 0
        now = utc_now()
        with self.engine.begin() as conn:
            if agent_id is not None and token is not None and generation is not None:
                self._assert_lease(conn, execution_id, agent_id, token, generation)
            current = conn.execute(select(execution_log.c.seq).where(execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq.desc())).scalar() or 0
            for offset, entry in enumerate(entries, 1):
                source = entry.get("log_source", "PROCESS")
                if source not in {"PLATFORM", "PROCESS"}:
                    raise ValueError("INVALID_LOG_SOURCE")
                conn.execute(insert(execution_log).values(execution_id=execution_id, seq=current + offset, event_time=entry.get("event_time", now), log_source=source, level=entry.get("level", "INFO"), event=entry.get("event", "legacy.stdout"), message=entry.get("message", ""), step=entry.get("step"), fields_json=entry.get("fields", {}), ingested_at=now))
        return len(entries)

    def list_logs(self, execution_id: str, *, after_seq: int = 0, log_source: str | None = None):
        with self.engine.connect() as conn:
            query = select(execution_log).where(execution_log.c.execution_id == execution_id, execution_log.c.seq > after_seq)
            if log_source:
                if log_source not in {"PLATFORM", "PROCESS"}: raise ValueError("INVALID_LOG_SOURCE")
                query = query.where(execution_log.c.log_source == log_source)
            return conn.execute(query.order_by(execution_log.c.seq)).mappings().all()

    def create_bind_code(self, username: str, ttl_seconds: int = 600):
        code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:12].upper()
        now = utc_now(); record_id = new_id()
        with self.engine.begin() as conn:
            conn.execute(insert(agent_bind_code).values(id=record_id, code_hash=sha256(code), created_by=username, created_at=now, expires_at=now + timedelta(seconds=ttl_seconds)))
            self._audit(conn, "AGENT_BIND_CODE_CREATED", "AGENT_BIND_CODE", record_id, username, None, {"expires_at": (now + timedelta(seconds=ttl_seconds)).isoformat()})
        return record_id, code, now + timedelta(seconds=ttl_seconds)

    def bind_agent(self, *, code: str, name: str, fingerprint: str, agent_version: str = "", capabilities: dict | None = None, browsers: dict | None = None):
        now = utc_now(); token = "agt_" + secrets.token_urlsafe(32)
        with self.engine.begin() as conn:
            bind = conn.execute(select(agent_bind_code).where(agent_bind_code.c.code_hash == sha256(code), agent_bind_code.c.used_at.is_(None), agent_bind_code.c.expires_at > now)).mappings().first()
            if bind is None: raise ValueError("BIND_CODE_INVALID")
            agent_id = new_id()
            conn.execute(insert(agent_device).values(id=agent_id, name=name, fingerprint=fingerprint, fingerprint_hash=sha256(fingerprint), agent_version=agent_version, status="ONLINE", receive_enabled=True, os="windows", arch="x64", capabilities_json=capabilities or {}, browsers_json=browsers or {}, interactive_session=True, last_seen_at=now, token_hash=sha256(token), created_at=now, updated_at=now))
            conn.execute(update(agent_bind_code).where(agent_bind_code.c.id == bind["id"]).values(used_at=now, used_agent_id=agent_id))
            self._audit(conn, "AGENT_BOUND", "AGENT_DEVICE", agent_id, None, None, {"name": name})
        return agent_id, token

    def claim_execution(self, *, agent_id: str, lease_seconds: int = 60):
        now = utc_now()
        with self.engine.begin() as conn:
            agent = conn.execute(select(agent_device).where(agent_device.c.id == agent_id, agent_device.c.status == "ONLINE", agent_device.c.receive_enabled == True, agent_device.c.token_hash.is_not(None))).first()  # noqa: E712
            if agent is None:
                raise ValueError("AGENT_NOT_READY")
            queued = conn.execute(
                select(task_execution)
                .where(task_execution.c.status == "QUEUED")
                .order_by(task_execution.c.created_at)
            ).mappings().all()
            row = None
            for candidate in queued:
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
                .values(agent_id=agent_id, status="LEASED", lease_token_hash=sha256(token), lease_generation=generation, lease_until=until)
            )
            if result.rowcount != 1:
                return None
            updated = conn.execute(select(task_execution).where(task_execution.c.id == row["id"])).mappings().one()
            conn.execute(insert(execution_log).values(
                execution_id=updated["id"], seq=1, event_time=now,
                log_source="PLATFORM", level="INFO", event="execution.claimed",
                message="execution claimed", step=None, fields_json={}, ingested_at=now,
            ))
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
                task_execution.c.status.in_(("LEASED", "PREPARING", "RUNNING", "CANCELLING")),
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
        allowed = {"PREPARING", "RUNNING", "CANCELLING", "LOST"}
        if status not in allowed:
            raise ValueError("INVALID_EXECUTION_STATUS")
        with self.engine.begin() as conn:
            self._assert_lease(conn, execution_id, agent_id, token, generation)
            values = {"status": status}
            if error_code is not None: values["error_code"] = error_code
            if error_message is not None: values["error_message"] = error_message[:2000]
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(**values))
        return status

    def complete_execution(self, *, execution_id: str, agent_id: str, token: str, generation: int, status: str, exit_code: int, output: dict | None = None, error_code: str | None = None, error_message: str | None = None):
        if status not in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST"}:
            raise ValueError("INVALID_FINAL_STATUS")
        with self.engine.begin() as conn:
            row = self._assert_lease(conn, execution_id, agent_id, token, generation)
            conn.execute(update(task_execution).where(task_execution.c.id == execution_id).values(status=status, exit_code=exit_code, output_snapshot_json=output, error_code=error_code, error_message=error_message[:2000] if error_message else None, finished_at=utc_now(), lease_until=None))
            conn.execute(insert(execution_log).values(execution_id=execution_id, seq=(conn.execute(select(execution_log.c.seq).where(execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq.desc())).scalar() or 0) + 1, event_time=utc_now(), log_source="PLATFORM", level="INFO" if status == "SUCCEEDED" else "ERROR", event="execution.completed", message=status, step=None, fields_json={"exitCode": exit_code}, ingested_at=utc_now()))
        return status

    @staticmethod
    def _audit(conn, action: str, resource_type: str, resource_id: str, actor_id: str | None, before: dict | None, after: dict | None) -> None:
        conn.execute(insert(audit_event).values(id=new_id(), actor_type="USER" if actor_id else "SYSTEM", actor_id=actor_id, action=action, resource_type=resource_type, resource_id=resource_id, before_json=before, after_json=after, created_at=utc_now()))
