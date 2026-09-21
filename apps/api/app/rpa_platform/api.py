from __future__ import annotations

from fastapi import FastAPI, File, Form, Header, UploadFile, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .repository import RpaPlatformRepository
from .package import validate_package
from .storage import CosObjectKeyBuilder, ObjectStorage
import hashlib


class ProcessCreateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)
    owner: str = Field(default="", max_length=128)


class ProcessUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)
    owner: str = Field(default="", max_length=128)


class VersionPublishRequest(BaseModel):
    version: str = Field(min_length=1, max_length=32)
    artifactKey: str = Field(min_length=1, max_length=500)
    artifactSha256: str = Field(min_length=64, max_length=64)
    artifactSize: int = Field(gt=0)
    manifest: dict
    parameterSchema: dict
    resultSchema: dict | None = None


class VersionStatusRequest(BaseModel):
    status: str


class TaskPlanCreateRequest(BaseModel):
    processId: str
    processVersionId: str | None = None
    agentId: str
    name: str = Field(min_length=1, max_length=128)
    triggerType: str
    cronExpression: str | None = None
    parameters: dict = Field(default_factory=dict)
    browser: dict = Field(default_factory=dict)


class ClaimRequest(BaseModel):
    agentId: str


class LeaseRenewRequest(BaseModel):
    agentId: str
    leaseToken: str
    leaseGeneration: int


class ExecutionStatusRequest(LeaseRenewRequest):
    status: str
    errorCode: str | None = None
    errorMessage: str | None = None


class ExecutionCompleteRequest(LeaseRenewRequest):
    status: str
    exitCode: int
    output: dict | None = None
    errorCode: str | None = None
    errorMessage: str | None = None


class LogBatchRequest(LeaseRenewRequest):
    entries: list[dict]


class AgentBindRequest(BaseModel):
    code: str
    name: str
    fingerprint: str
    agentVersion: str = ""
    capabilities: dict = Field(default_factory=dict)
    browsers: dict = Field(default_factory=dict)


class HeartbeatRequest(BaseModel):
    token: str
    capabilities: dict | None = None
    browsers: dict | None = None


def _error(code: str, http_status: int) -> JSONResponse:
    return JSONResponse(status_code=http_status, content={"code": code})


def _username(value: str | None) -> str:
    if value is None or not value.strip():
        raise ValueError("USERNAME_REQUIRED")
    return value.strip()


def _delete_storage_quietly(storage: ObjectStorage, key: str | None) -> None:
    if not key:
        return
    try:
        storage.delete(key)
    except Exception:
        # Cleanup must not mask the original publish failure or prevent the
        # database-side empty-process rollback.
        pass


def _plan_response(row) -> dict:
    return {
        "id": row["id"],
        "processId": row["process_id"],
        "processVersionId": row["process_version_id"],
        "agentId": row["agent_id"],
        "name": row["name"],
        "triggerType": row["trigger_type"],
        "cronExpression": row["cron_expression"],
        "parameters": row["parameters_json"],
        "browser": row["browser_json"],
        "enabled": bool(row["enabled"]),
        "createdBy": row["created_by"],
    }


def _version_response(row) -> dict:
    return {
        "id": row["id"],
        "processId": row["process_id"],
        "version": row["version"],
        "status": row["status"],
        "artifactKey": row["artifact_key"],
        "artifactSha256": row["artifact_sha256"],
        "artifactSize": row["artifact_size"],
        "manifest": row["manifest_json"],
        "parameterSchema": row["parameter_schema_json"],
        "resultSchema": row["result_schema_json"],
        "publishedAt": row["published_at"].isoformat() if row["published_at"] else None,
        "createdBy": row["created_by"],
    }


def _process_response(row) -> dict:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row.get("description", ""),
        "owner": row.get("owner", ""),
        "enabled": bool(row["enabled"]),
        "versionCount": row.get("version_count", 0),
        "versionList": row.get("version_list", ""),
        "latestVersion": row.get("latest_version"),
        "latestVersionStatus": row.get("latest_version_status"),
        "latestPublishedAt": row["latest_published_at"].isoformat() if row.get("latest_published_at") else None,
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


def _execution_response(row) -> dict:
    if row is None:
        return {}
    return {
        "id": row["id"],
        "planId": row["plan_id"],
        "requestId": row["request_id"],
        "processVersionId": row["process_version_id"],
        "artifactSha256": row["artifact_sha256"],
        "agentId": row["agent_id"],
        "status": row["status"],
        "attempt": row["attempt"],
        "exitCode": row["exit_code"],
        "errorCode": row["error_code"],
        "errorMessage": row["error_message"],
        "inputSnapshot": row["input_snapshot_json"],
        "outputSnapshot": row["output_snapshot_json"],
        "scheduledFireTime": row["scheduled_fire_time"].isoformat() if row["scheduled_fire_time"] else None,
        "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
        "startedAt": row["started_at"].isoformat() if row["started_at"] else None,
        "finishedAt": row["finished_at"].isoformat() if row["finished_at"] else None,
    }


def register_rpa_routes(app: FastAPI, repository: RpaPlatformRepository, *, storage: ObjectStorage | None = None, key_builder: CosObjectKeyBuilder | None = None) -> None:
    storage = storage or ObjectStorage()
    key_builder = key_builder or CosObjectKeyBuilder()
    @app.get("/api/v1/processes")
    def list_processes():
        return {"items": [_process_response(row) for row in repository.list_processes()]}

    @app.get("/api/v1/processes/{process_id}")
    def get_process(process_id: str):
        row = next((item for item in repository.list_processes() if item["id"] == process_id), None)
        if row is None:
            return _error("PROCESS_NOT_FOUND", 404)
        return {**_process_response(row), "versions": [_version_response(v) for v in repository.list_versions(process_id)]}

    @app.post("/api/v1/processes", status_code=status.HTTP_201_CREATED)
    def create_process(request: ProcessCreateRequest, x_username: str | None = Header(default=None)):
        # A process without an initial published version is not a valid MVP
        # resource. Keep the old route only to return an actionable migration
        # error for clients that still call it.
        return _error("PACKAGE_REQUIRED", 422)

    @app.post("/api/v1/processes/package/inspect")
    async def inspect_process_package(package: UploadFile = File(...)):
        try:
            validated = validate_package(await package.read())
            manifest = validated.manifest
            return {
                "code": manifest["code"],
                "version": manifest["version"],
                "name": manifest.get("name", manifest["code"]),
                "description": manifest.get("description", ""),
                "owner": manifest.get("owner", ""),
                "manifest": manifest,
                "parameterSchema": validated.parameter_schema,
                "resultSchema": validated.result_schema,
                "artifactSha256": validated.sha256,
                "artifactSize": validated.size,
            }
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.post("/api/v1/processes/with-version", status_code=status.HTTP_201_CREATED)
    async def create_process_with_version(
        code: str | None = Form(None),
        name: str | None = Form(None),
        version: str | None = Form(None),
        description: str = Form(""),
        owner: str = Form(""),
        package: UploadFile = File(...),
        x_username: str | None = Header(default=None),
    ):
        process_id = None
        key = None
        published_record = None
        try:
            actor = _username(x_username)
            content = await package.read()
            package_info = validate_package(content)
            manifest = package_info.manifest
            manifest_code = str(manifest["code"]).strip()
            manifest_version = str(manifest["version"]).strip()
            if code and code.strip() != manifest_code:
                raise ValueError("MANIFEST_IDENTITY_MISMATCH")
            if version and version.strip() != manifest_version:
                raise ValueError("MANIFEST_IDENTITY_MISMATCH")
            for field in ("name", "description", "owner"):
                submitted = locals()[field]
                if submitted is not None and field in manifest and str(submitted).strip() != str(manifest[field] or "").strip():
                    raise ValueError("MANIFEST_METADATA_MISMATCH")
            # The package manifest is authoritative at onboarding time.  The
            # multipart fields remain only as backwards-compatible fallbacks
            # for manifests that do not carry optional display metadata.
            resolved_name = str(manifest.get("name") or name or manifest_code).strip()
            resolved_description = str((manifest["description"] if "description" in manifest else description) or "").strip()
            resolved_owner = str((manifest["owner"] if "owner" in manifest else owner) or "").strip()
            record = repository.create_process(code=manifest_code, name=resolved_name, description=resolved_description, owner=resolved_owner, created_by=actor)
            process_id = record.id
            validated = validate_package(content, expected_code=record.code, expected_version=manifest_version)
            key = key_builder.artifact_key(process_id=process_id, version=manifest_version, sha256=validated.sha256)
            storage.put(key, content)
            try:
                published_record = repository.publish_version(
                    process_id=process_id, version=manifest_version, artifact_key=key,
                    artifact_sha256=validated.sha256, artifact_size=validated.size,
                    manifest=validated.manifest, parameter_schema=validated.parameter_schema,
                    result_schema=validated.result_schema, created_by=actor,
                )
            except Exception:
                _delete_storage_quietly(storage, key)
                repository.delete_process_if_empty(process_id)
                raise
            return {"process": _process_response(next(row for row in repository.list_processes() if row["id"] == process_id)), "version": _version_response(repository.get_version(published_record.id))}
        except ValueError as exc:
            if process_id is not None and published_record is None:
                _delete_storage_quietly(storage, key)
                repository.delete_process_if_empty(process_id)
            return _error(str(exc), 422)
        except Exception:
            if process_id is not None and published_record is None:
                _delete_storage_quietly(storage, key)
                repository.delete_process_if_empty(process_id)
            return _error("PROCESS_CREATE_FAILED", 500)

    @app.post("/api/v1/processes/{process_id}/versions", status_code=status.HTTP_201_CREATED)
    def publish_version(process_id: str, request: VersionPublishRequest, x_username: str | None = Header(default=None)):
        try:
            record = repository.publish_version(
                process_id=process_id,
                version=request.version,
                artifact_key=request.artifactKey,
                artifact_sha256=request.artifactSha256,
                artifact_size=request.artifactSize,
                manifest=request.manifest,
                parameter_schema=request.parameterSchema,
                result_schema=request.resultSchema,
                created_by=_username(x_username),
            )
            return {"id": record.id, "processId": record.process_id, "version": record.version, "status": record.status, "artifactSha256": record.artifact_sha256}
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.post("/api/v1/processes/{process_id}/versions/upload", status_code=status.HTTP_201_CREATED)
    async def upload_version_package(
        process_id: str,
        version: str,
        package: UploadFile = File(...),
        x_username: str | None = Header(default=None),
    ):
        try:
            actor = _username(x_username)
            content = await package.read()
            process_row = next((row for row in repository.list_processes() if row["id"] == process_id), None)
            if process_row is None:
                return _error("PROCESS_NOT_FOUND", 404)
            validated = validate_package(content, expected_code=process_row["code"], expected_version=version)
            key = key_builder.artifact_key(process_id=process_id, version=version, sha256=validated.sha256)
            storage.put(key, content)
            try:
                record = repository.publish_version(
                    process_id=process_id,
                    version=version,
                    artifact_key=key,
                    artifact_sha256=validated.sha256,
                    artifact_size=validated.size,
                    manifest=validated.manifest,
                    parameter_schema=validated.parameter_schema,
                    result_schema=validated.result_schema,
                    created_by=actor,
                )
            except Exception:
                try:
                    storage.delete(key)
                finally:
                    raise
            return _version_response(repository.get_version(record.id))
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.get("/api/v1/processes/{process_id}/versions")
    def list_process_versions(process_id: str):
        return {"items": [_version_response(row) for row in repository.list_versions(process_id)]}

    @app.patch("/api/v1/processes/{process_id}")
    def update_process(process_id: str, request: ProcessUpdateRequest, x_username: str | None = Header(default=None)):
        try:
            return _process_response(repository.update_process(process_id, name=request.name, description=request.description, owner=request.owner, actor=_username(x_username)))
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "PROCESS_NOT_FOUND" else 422)

    @app.delete("/api/v1/processes/{process_id}")
    def delete_process(process_id: str, x_username: str | None = Header(default=None)):
        try:
            versions = repository.delete_process(process_id, _username(x_username))
            for version in versions:
                try:
                    storage.delete(version["artifact_key"])
                except (FileNotFoundError, OSError):
                    pass
            return {"id": process_id, "deleted": True}
        except ValueError as exc:
            return _error(str(exc), 404)

    @app.get("/api/v1/process-versions/{version_id}")
    def get_process_version(version_id: str):
        row = repository.get_version(version_id)
        if row is None:
            return _error("PROCESS_VERSION_NOT_FOUND", 404)
        return _version_response(row)

    @app.get("/api/v1/process-versions/{version_id}/artifact")
    def download_process_artifact(version_id: str):
        row = repository.get_version(version_id)
        if row is None:
            return _error("PROCESS_VERSION_NOT_FOUND", 404)
        try:
            content = storage.get(row["artifact_key"])
        except (FileNotFoundError, OSError):
            return _error("ARTIFACT_NOT_FOUND", 404)
        return Response(
            content=content,
            media_type="application/zip",
            headers={"X-Artifact-SHA256": row["artifact_sha256"], "Content-Disposition": f'attachment; filename="{version_id}.zip"'},
        )

    @app.post("/api/v1/process-versions/{version_id}/retire")
    def retire_process_version(version_id: str, x_username: str | None = Header(default=None)):
        try:
            return _version_response(repository.retire_version(version_id, _username(x_username)))
        except ValueError as exc:
            return _error(str(exc), 404)

    @app.patch("/api/v1/process-versions/{version_id}/status")
    def update_process_version_status(version_id: str, request: VersionStatusRequest, x_username: str | None = Header(default=None)):
        try:
            return _version_response(repository.set_version_status(version_id, request.status, _username(x_username)))
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "PROCESS_VERSION_NOT_FOUND" else 422)

    @app.delete("/api/v1/process-versions/{version_id}")
    def delete_process_version(version_id: str, x_username: str | None = Header(default=None)):
        try:
            row, process_deleted = repository.delete_version(version_id, _username(x_username))
            try:
                storage.delete(row["artifact_key"])
            except (FileNotFoundError, OSError):
                pass
            return {"id": version_id, "deleted": True, "processDeleted": process_deleted}
        except ValueError as exc:
            return _error(str(exc), 404)

    @app.post("/api/v1/task-plans", status_code=status.HTTP_201_CREATED)
    def create_task_plan(request: TaskPlanCreateRequest, x_username: str | None = Header(default=None), x_request_id: str | None = Header(default=None)):
        try:
            plan_id, _ = repository.create_task_plan(
                process_id=request.processId,
                process_version_id=request.processVersionId,
                agent_id=request.agentId,
                name=request.name,
                trigger_type=request.triggerType,
                cron_expression=request.cronExpression,
                parameters=request.parameters,
                browser=request.browser,
                created_by=_username(x_username),
            )
            response = _plan_response(repository.get_task_plan(plan_id))
            if request.triggerType == "IMMEDIATE":
                version = repository.get_version(response["processVersionId"])
                execution, _ = repository.create_execution(plan_id=plan_id, request_id=x_request_id or f"plan:{plan_id}:immediate", process_version_id=version["id"], artifact_sha256=version["artifact_sha256"], input_snapshot=request.parameters, actor_id=_username(x_username))
                response["executionId"] = execution["id"]
            return response
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.get("/api/v1/task-plans/{plan_id}")
    def get_task_plan(plan_id: str):
        row = repository.get_task_plan(plan_id)
        if row is None:
            return _error("TASK_PLAN_NOT_FOUND", 404)
        return _plan_response(row)

    @app.post("/api/v1/task-plans/{plan_id}/pause")
    def pause_plan(plan_id: str, x_username: str | None = Header(default=None)):
        try: repository.set_plan_enabled(plan_id, False, _username(x_username)); return {"id": plan_id, "enabled": False}
        except ValueError as exc: return _error(str(exc), 404)

    @app.post("/api/v1/task-plans/{plan_id}/resume")
    def resume_plan(plan_id: str, x_username: str | None = Header(default=None)):
        try: repository.set_plan_enabled(plan_id, True, _username(x_username)); return {"id": plan_id, "enabled": True}
        except ValueError as exc: return _error(str(exc), 404)

    @app.get("/api/v1/task-plans")
    def list_task_plans():
        return {"items": [_plan_response(row) for row in repository.list_task_plans()]}

    @app.get("/api/v1/executions")
    def list_executions():
        return {"items": [_execution_response(row) for row in repository.list_executions()]}

    @app.get("/api/v1/executions/{execution_id}")
    def get_execution(execution_id: str):
        row = repository.get_execution(execution_id)
        if row is None:
            return _error("EXECUTION_NOT_FOUND", 404)
        return _execution_response(row)

    @app.get("/api/v1/executions/{execution_id}/artifacts")
    def list_execution_artifacts(execution_id: str):
        if repository.get_execution(execution_id) is None:
            return _error("EXECUTION_NOT_FOUND", 404)
        return {"items": [{"id": row["id"], "executionId": row["execution_id"], "type": row["type"], "fileName": row["file_name"], "sha256": row["sha256"], "sizeBytes": row["size_bytes"], "contentType": row["content_type"], "createdAt": row["created_at"].isoformat(), "downloadUrl": f"/api/v1/executions/{execution_id}/artifacts/{row['id']}"} for row in repository.list_execution_artifacts(execution_id)]}

    @app.get("/api/v1/executions/{execution_id}/artifacts/{artifact_id}")
    def download_execution_artifact(execution_id: str, artifact_id: str):
        rows = [row for row in repository.list_execution_artifacts(execution_id) if row["id"] == artifact_id]
        if not rows:
            return _error("EXECUTION_ARTIFACT_NOT_FOUND", 404)
        row = rows[0]
        try:
            content = storage.get(row["object_key"])
        except (FileNotFoundError, OSError):
            return _error("EXECUTION_ARTIFACT_OBJECT_NOT_FOUND", 404)
        return Response(content=content, media_type=row["content_type"], headers={"X-Artifact-SHA256": row["sha256"], "Content-Disposition": f'attachment; filename="{row["file_name"]}"'})

    @app.post("/api/v1/executions/{execution_id}/artifacts", status_code=status.HTTP_201_CREATED)
    async def upload_execution_artifact(execution_id: str, agentId: str = Form(...), leaseToken: str = Form(...), leaseGeneration: int = Form(...), artifactType: str = Form(...), file: UploadFile = File(...)):
        content = await file.read()
        digest = hashlib.sha256(content).hexdigest()
        object_key = key_builder.execution_key(execution_id=execution_id, artifact_type=artifactType, filename=file.filename or "artifact.bin")
        storage.put(object_key, content)
        try:
            row = repository.register_execution_artifact(execution_id=execution_id, agent_id=agentId, token=leaseToken, generation=leaseGeneration, artifact_type=artifactType, file_name=file.filename or "artifact.bin", object_key=object_key, content_sha256=digest, size_bytes=len(content), content_type=file.content_type or "application/octet-stream")
        except ValueError as exc:
            storage.delete(object_key)
            return _error(str(exc), 409)
        except Exception:
            storage.delete(object_key)
            return _error("ARTIFACT_REGISTRATION_FAILED", 500)
        return {"id": row["id"], "executionId": execution_id, "type": row["type"], "fileName": row["file_name"], "sha256": row["sha256"], "sizeBytes": row["size_bytes"]}

    @app.post("/api/v1/executions/claim")
    def claim_execution(request: ClaimRequest):
        try:
            claimed = repository.claim_execution(agent_id=request.agentId)
        except ValueError as exc:
            return _error(str(exc), 409)
        if claimed is None:
            return {"execution": None}
        row, token = claimed
        version = repository.get_version(row["process_version_id"])
        plan = repository.get_task_plan(row["plan_id"]) if row["plan_id"] else None
        return {
            "execution": {
                "id": row["id"], "planId": row["plan_id"], "processVersionId": row["process_version_id"],
                "status": row["status"], "inputSnapshot": row["input_snapshot_json"],
            },
            "lease": {"token": token, "generation": row["lease_generation"], "until": row["lease_until"].isoformat()},
            "artifact": {"downloadUrl": f"/api/v1/process-versions/{row['process_version_id']}/artifact", "sha256": version["artifact_sha256"] if version else row["artifact_sha256"]},
            "manifest": version["manifest_json"] if version else {},
            "browser": plan["browser_json"] if plan else {},
            "parameters": row["input_snapshot_json"],
        }

    @app.post("/api/v1/executions/{execution_id}/lease/renew")
    def renew_lease(execution_id: str, request: LeaseRenewRequest):
        try:
            return repository.renew_lease(execution_id=execution_id, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration)
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/status")
    def update_status(execution_id: str, request: ExecutionStatusRequest):
        try:
            repository.update_execution_status(execution_id=execution_id, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration, status=request.status, error_code=request.errorCode, error_message=request.errorMessage)
            return {"executionId": execution_id, "status": request.status}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/logs:batch")
    def append_logs(execution_id: str, request: LogBatchRequest):
        try:
            return {"executionId": execution_id, "accepted": repository.append_logs(execution_id, request.entries, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration)}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/complete")
    def complete_execution(execution_id: str, request: ExecutionCompleteRequest):
        try:
            repository.complete_execution(execution_id=execution_id, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration, status=request.status, exit_code=request.exitCode, output=request.output, error_code=request.errorCode, error_message=request.errorMessage)
            return {"executionId": execution_id, "status": request.status}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/cancel")
    def cancel_execution(execution_id: str, x_username: str | None = Header(default=None)):
        try: return {"executionId": execution_id, "status": repository.cancel_execution(execution_id, _username(x_username))}
        except ValueError as exc: return _error(str(exc), 404)

    @app.get("/api/v1/executions/{execution_id}/logs")
    def list_logs(execution_id: str, afterSeq: int = 0, logSource: str | None = None):
        try:
            return {"items": [dict(row) for row in repository.list_logs(execution_id, after_seq=afterSeq, log_source=logSource)]}
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.post("/api/v1/agents/bind-codes", status_code=status.HTTP_201_CREATED)
    def create_bind_code(x_username: str | None = Header(default=None)):
        try:
            record_id, code, expires = repository.create_bind_code(_username(x_username))
            return {"id": record_id, "code": code, "expiresAt": expires.isoformat()}
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.post("/api/v1/agents/bind/complete", status_code=status.HTTP_201_CREATED)
    def bind_agent(request: AgentBindRequest):
        try:
            agent_id, token = repository.bind_agent(code=request.code, name=request.name, fingerprint=request.fingerprint, agent_version=request.agentVersion, capabilities=request.capabilities, browsers=request.browsers)
            return {"agentId": agent_id, "token": token}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.get("/api/v1/agents")
    def list_agents():
        return {"items": [dict(row) for row in repository.list_agents()]}

    @app.post("/api/v1/agents/{agent_id}/heartbeat")
    def heartbeat(agent_id: str, request: HeartbeatRequest):
        try:
            repository.heartbeat_agent(agent_id, request.token, capabilities=request.capabilities, browsers=request.browsers)
            return {"agentId": agent_id, "status": "ONLINE"}
        except ValueError as exc:
            return _error(str(exc), 401)

    @app.post("/api/v1/agents/{agent_id}/pause-receive")
    def pause_receive(agent_id: str):
        try: repository.set_agent_receive(agent_id, False); return {"agentId": agent_id, "receiveEnabled": False}
        except ValueError as exc: return _error(str(exc), 404)

    @app.post("/api/v1/agents/{agent_id}/resume-receive")
    def resume_receive(agent_id: str):
        try: repository.set_agent_receive(agent_id, True); return {"agentId": agent_id, "receiveEnabled": True}
        except ValueError as exc: return _error(str(exc), 404)

    @app.post("/api/v1/agents/{agent_id}/revoke")
    def revoke_agent(agent_id: str):
        try: repository.revoke_agent(agent_id); return {"agentId": agent_id, "status": "REVOKED"}
        except ValueError as exc: return _error(str(exc), 404)
