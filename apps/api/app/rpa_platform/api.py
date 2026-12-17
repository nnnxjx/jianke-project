from __future__ import annotations

from fastapi import Depends, FastAPI, File, Form, Header, Query, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from datetime import datetime, timezone
import json
from typing import Literal
import re
from pathlib import PurePosixPath
from urllib.parse import quote

from .repository import RpaPlatformRepository, new_id
from .package import validate_package
from .storage import CosObjectKeyBuilder, ObjectStorage
from .logs import log_response, normalize_entry
from .output_policy import result_enabled
from .parameters import ParameterValidationError
from .input_files import MAX_INPUT_FILE_BYTES, REFERENCE_PREFIX, excel_fields, validate_excel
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
    expectedVersionId: str | None = None
    processId: str
    processVersionId: str | None = None
    agentId: str | None = None
    originType: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    triggerType: str
    cronExpression: str | None = None
    scheduledAt: datetime | None = None
    parameters: dict = Field(default_factory=dict)
    browser: dict = Field(default_factory=dict)


class SvcTaskCreateRequest(BaseModel):
    agentId: str | None = None
    originType: str | None = Field(default=None, max_length=128)
    username: str | None = Field(default=None, max_length=128)
    requestId: str | None = Field(default=None, max_length=128)
    expectedVersionId: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=128)
    parameters: dict = Field(default_factory=dict)
    browser: dict = Field(default_factory=dict)


class ClaimRequest(BaseModel):
    agentId: str


class LeaseRenewRequest(BaseModel):
    agentId: str
    leaseToken: str
    leaseGeneration: int


class ExecutionLeaseRequest(LeaseRenewRequest):
    pass


class ExecutionStatusRequest(LeaseRenewRequest):
    status: Literal["RUNNING"] = "RUNNING"
    errorCode: str | None = None
    errorMessage: str | None = None


class ExecutionCompleteRequest(LeaseRenewRequest):
    status: Literal["SUCCEEDED", "FAILED", "CANCELLED"]
    exitCode: int
    output: dict | None = None
    errorCode: str | None = None
    errorMessage: str | None = None


class LogBatchRequest(LeaseRenewRequest):
    entries: list[dict]


class AgentBindCodeRequest(BaseModel):
    targetAgentId: str | None = Field(default=None, min_length=26, max_length=26)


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


class UsernameParameterError(ValueError):
    pass


def _username(username: str | None = Query(default=None)) -> str:
    if username is None or not username.strip():
        raise UsernameParameterError("USERNAME_REQUIRED")
    return username.strip()


def _delete_storage_quietly(storage: ObjectStorage, key: str | None) -> None:
    if not key:
        return
    try:
        storage.delete(key)
    except Exception:
        # Cleanup must not mask the original publish failure or prevent the
        # database-side empty-process rollback.
        pass


def _utc_iso(value):
    if value is None:
        return None
    aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return aware.isoformat().replace("+00:00", "Z")


def _plan_response(row) -> dict:
    return {
        "id": row["id"],
        "processId": row["process_id"],
        "processVersionId": row["process_version_id"],
        "processVersion": row.get("process_version"),
        "executionTime": _utc_iso(row.get("scheduled_at") or row.get("next_fire_at") or row.get("created_at")),
        "agentId": row["agent_id"],
        "name": row["name"],
        "triggerType": row["trigger_type"],
        "cronExpression": row["cron_expression"],
        "scheduledAt": _utc_iso(row.get("scheduled_at")),
        "nextFireAt": _utc_iso(row.get("next_fire_at")),
        "lastFireAt": _utc_iso(row.get("last_fire_at")),
        "parameters": row["parameters_json"],
        "browser": row["browser_json"],
        "enabled": bool(row["enabled"]),
        "createdBy": row["created_by"],
        "originType": row.get("origin_type"), "profileId": row.get("profile_id"),
        "routingPolicy": row.get("routing_policy", "LEGACY"),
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
        "resultSchema": row["result_schema_json"] if result_enabled(row["manifest_json"]) else None,
        "resultEnabled": result_enabled(row["manifest_json"]),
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
        "routingPolicy": row.get("routing_policy", "LEGACY"),
        "latestVersionStatus": row.get("latest_version_status"),
        "latestPublishedAt": row["latest_published_at"].isoformat() if row.get("latest_published_at") else None,
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


def _execution_response(row, agent_name: str | None = None) -> dict:
    if row is None:
        return {}
    return {
        "id": row["id"],
        "planId": row["plan_id"],
        "requestId": row["request_id"],
        "processVersionId": row["process_version_id"],
        "artifactSha256": row["artifact_sha256"],
        "agentId": row["agent_id"],
        "agentName": agent_name,
        "status": row["status"],
        "cancelRequested": row["cancel_requested_at"] is not None,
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

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(request, exc):
        details = []
        for error in exc.errors():
            location = error.get("loc", ())
            path = ".".join(str(part) for part in location[1:]) or "body"
            details.append({"path": path, "message": error.get("msg", "Invalid request"), "type": error.get("type", "value_error")})
        return JSONResponse(status_code=422, content={"code": "REQUEST_VALIDATION_FAILED", "details": details})

    @app.exception_handler(UsernameParameterError)
    async def username_parameter_error(request, exc):
        return _error(str(exc), 422)

    def desktop_agent_release():
        try:
            payload = json.loads(storage.get(key_builder.desktop_agent_latest_key()).decode("utf-8"))
        except FileNotFoundError:
            return None
        except Exception:
            return False
        version = payload.get("version") if isinstance(payload, dict) else None
        if (not isinstance(payload, dict) or not isinstance(version, str)
                or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?", version) is None
                or not isinstance(payload.get("packages"), dict)):
            return False
        allowed_extensions = {"nsis": ".exe", "msi": ".msi"}
        packages = {}
        for package_format in ("nsis", "msi"):
            item = payload["packages"].get(package_format)
            if not isinstance(item, dict):
                continue
            object_key = item.get("objectKey")
            filename = item.get("fileName")
            digest = item.get("sha256")
            size = item.get("sizeBytes")
            safe_name = PurePosixPath(str(filename).replace("\\", "/")).name if isinstance(filename, str) else ""
            if (not isinstance(object_key, str) or ".." in PurePosixPath(object_key).parts or not safe_name
                    or not safe_name.lower().endswith(allowed_extensions[package_format])
                    or not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None
                    or not isinstance(size, int) or size <= 0):
                return False
            if object_key != key_builder.desktop_agent_package_key(version=version, sha256=digest, filename=safe_name):
                return False
            packages[package_format] = {**item, "fileName": safe_name}
        if not packages:
            return False
        return {**payload, "packages": packages}

    def download_release_package(package: dict, *, not_found_code: str, unavailable_code: str,
                                 integrity_code: str, fallback_name: str, content_type: str):
        try:
            content = storage.get(package["objectKey"])
        except FileNotFoundError:
            return _error(not_found_code, 404)
        except Exception:
            return _error(unavailable_code, 502)
        if len(content) != package["sizeBytes"] or hashlib.sha256(content).hexdigest() != package["sha256"]:
            return _error(integrity_code, 500)
        filename = package["fileName"]
        disposition = f"attachment; filename=\"{filename.encode('ascii', 'ignore').decode('ascii') or fallback_name}\"; filename*=UTF-8''{quote(filename)}"
        return Response(content=content, media_type=content_type, headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(content)),
            "ETag": f'"{package["sha256"]}"',
            "Cache-Control": "no-store",
        })

    @app.get("/api/v1/desktop-agent/releases/latest")
    def get_latest_desktop_agent_release():
        release = desktop_agent_release()
        if release is None:
            return _error("DESKTOP_AGENT_RELEASE_NOT_FOUND", 404)
        if release is False:
            return _error("DESKTOP_AGENT_RELEASE_INVALID", 500)
        return {
            "version": release["version"],
            "publishedAt": release.get("publishedAt"),
            "packages": {
                package_format: {
                    "fileName": item["fileName"],
                    "sha256": item["sha256"],
                    "sizeBytes": item["sizeBytes"],
                    "downloadUrl": f"/api/v1/desktop-agent/releases/latest/{package_format}",
                }
                for package_format, item in release["packages"].items()
            },
        }

    @app.get("/api/v1/desktop-agent/releases/latest/{package_format}")
    def download_latest_desktop_agent(package_format: str):
        if package_format not in {"nsis", "msi"}:
            return _error("DESKTOP_AGENT_PACKAGE_FORMAT_INVALID", 422)
        release = desktop_agent_release()
        if release is None:
            return _error("DESKTOP_AGENT_RELEASE_NOT_FOUND", 404)
        if release is False:
            return _error("DESKTOP_AGENT_RELEASE_INVALID", 500)
        package = release["packages"].get(package_format)
        if package is None:
            return _error("DESKTOP_AGENT_PACKAGE_NOT_FOUND", 404)
        content_type = "application/vnd.microsoft.portable-executable" if package_format == "nsis" else "application/x-msi"
        return download_release_package(
            package,
            not_found_code="DESKTOP_AGENT_PACKAGE_NOT_FOUND",
            unavailable_code="DESKTOP_AGENT_PACKAGE_UNAVAILABLE",
            integrity_code="DESKTOP_AGENT_PACKAGE_INTEGRITY_FAILED",
            fallback_name="RpaAgent",
            content_type=content_type,
        )

    def android_otp_release():
        try:
            payload = json.loads(storage.get(key_builder.android_otp_latest_key()).decode("utf-8"))
        except FileNotFoundError:
            return None
        except Exception:
            return False
        version = payload.get("version") if isinstance(payload, dict) else None
        package = payload.get("package") if isinstance(payload, dict) else None
        if (not isinstance(payload, dict) or not isinstance(version, str)
                or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?", version) is None
                or not isinstance(package, dict)):
            return False
        object_key = package.get("objectKey")
        filename = package.get("fileName")
        digest = package.get("sha256")
        size = package.get("sizeBytes")
        safe_name = PurePosixPath(str(filename).replace("\\", "/")).name if isinstance(filename, str) else ""
        if (not isinstance(object_key, str) or ".." in PurePosixPath(object_key).parts or not safe_name
                or not safe_name.lower().endswith(".apk")
                or not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None
                or not isinstance(size, int) or size <= 0
                or object_key != key_builder.android_otp_package_key(version=version, sha256=digest, filename=safe_name)):
            return False
        return {**payload, "package": {**package, "fileName": safe_name}}

    @app.get("/api/v1/android-otp/releases/latest")
    def get_latest_android_otp_release():
        release = android_otp_release()
        if release is None:
            return _error("ANDROID_OTP_RELEASE_NOT_FOUND", 404)
        if release is False:
            return _error("ANDROID_OTP_RELEASE_INVALID", 500)
        package = release["package"]
        return {
            "version": release["version"],
            "publishedAt": release.get("publishedAt"),
            "package": {
                "fileName": package["fileName"],
                "sha256": package["sha256"],
                "sizeBytes": package["sizeBytes"],
                "downloadUrl": "/api/v1/android-otp/releases/latest/apk",
            },
        }

    @app.get("/api/v1/android-otp/releases/latest/apk")
    def download_latest_android_otp_apk():
        release = android_otp_release()
        if release is None:
            return _error("ANDROID_OTP_RELEASE_NOT_FOUND", 404)
        if release is False:
            return _error("ANDROID_OTP_RELEASE_INVALID", 500)
        return download_release_package(
            release["package"],
            not_found_code="ANDROID_OTP_PACKAGE_NOT_FOUND",
            unavailable_code="ANDROID_OTP_PACKAGE_UNAVAILABLE",
            integrity_code="ANDROID_OTP_PACKAGE_INTEGRITY_FAILED",
            fallback_name="android-otp.apk",
            content_type="application/vnd.android.package-archive",
        )

    @app.get("/api/v1/processes")
    def list_processes():
        return {"items": [_process_response(row) for row in repository.list_processes()]}

    @app.get("/svc/processes")
    def svc_list_processes():
        items = []
        for row in repository.list_processes():
            if not row["enabled"]:
                continue
            version = repository.latest_published_version(row["id"])
            if version is None:
                continue
            items.append({
                "id": row["id"], "code": row["code"], "name": row["name"],
                "description": row["description"], "owner": row["owner"],
                "latestVersionId": version["id"], "latestVersion": version["version"],
                "parameterSchema": version["parameter_schema_json"],
                "resultEnabled": result_enabled(version["manifest_json"]),
            })
        return {"items": items}

    @app.post("/svc/processes/{process_id}/tasks", status_code=status.HTTP_201_CREATED)
    def svc_create_task(
        process_id: str,
        request: SvcTaskCreateRequest,
    ):
        process_row = next((row for row in repository.list_processes() if row["id"] == process_id), None)
        if process_row is None:
            return _error("PROCESS_NOT_FOUND", 404)
        if not process_row["enabled"]:
            return _error("PROCESS_DISABLED", 409)
        username = (request.username or "").strip() or "system"
        from zoneinfo import ZoneInfo
        now_bj = datetime.now(ZoneInfo("Asia/Shanghai"))
        generated_name = f"{process_row['name']}-{now_bj:%Y%m%d-%H%M%S}-{new_id()[-6:]}"
        browser = {
            "type": "sincerely", "headless": False,
            "profileMode": "named", "profileName": "default",
            "downloadPolicy": "task_directory",
            **request.browser,
        }
        try:
            plan_id, version_id, execution, _ = repository.create_immediate_task(
                process_id=process_id,
                agent_id=request.agentId,
                origin_type=request.originType,
                request_id=(request.requestId or "").strip() or new_id(),
                created_by=username,
                name=(request.name or "").strip() or generated_name,
                expected_version_id=request.expectedVersionId,
                parameters=request.parameters,
                browser=browser,
            )
            plan = repository.get_task_plan(plan_id)
            return {"processId": process_id, "processVersionId": version_id,
                    "taskPlanId": plan_id, "executionId": execution["id"],
                    "agentId": plan["agent_id"], "taskName": plan["name"],
                    "status": execution["status"]}
        except ParameterValidationError as exc:
            return JSONResponse(status_code=422, content={"code": str(exc), "details": exc.details})
        except ValueError as exc:
            code = str(exc)
            return _error(code, 404 if code in {"AGENT_NOT_FOUND", "PROCESS_NOT_FOUND", "SHOP_NOT_FOUND"} else 409 if code in {"TASK_PLAN_VERSION_CHANGED", "NO_AVAILABLE_AGENT", "SHOP_AGENT_CONFLICT", "SHOP_BINDING_MIGRATING", "SHOP_AGENT_UNAVAILABLE", "SHOP_BINDING_REVISION_CHANGED", "REQUEST_ID_CONFLICT"} else 422)

    @app.get("/api/v1/processes/{process_id}")
    def get_process(process_id: str):
        row = next((item for item in repository.list_processes() if item["id"] == process_id), None)
        if row is None:
            return _error("PROCESS_NOT_FOUND", 404)
        return {**_process_response(row), "versions": [_version_response(v) for v in repository.list_versions(process_id)]}

    @app.post("/api/v1/processes", status_code=status.HTTP_201_CREATED)
    def create_process(request: ProcessCreateRequest):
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
                "resultEnabled": result_enabled(manifest),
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
        x_username: str = Depends(_username),
    ):
        process_id = None
        key = None
        published_record = None
        try:
            actor = x_username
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
    def publish_version(process_id: str, request: VersionPublishRequest, x_username: str = Depends(_username)):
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
                created_by=x_username,
            )
            return {"id": record.id, "processId": record.process_id, "version": record.version, "status": record.status, "artifactSha256": record.artifact_sha256}
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.post("/api/v1/processes/{process_id}/versions/upload", status_code=status.HTTP_201_CREATED)
    async def upload_version_package(
        process_id: str,
        version: str,
        package: UploadFile = File(...),
        x_username: str = Depends(_username),
    ):
        try:
            actor = x_username
            content = await package.read()
            process_row = next((row for row in repository.list_processes() if row["id"] == process_id), None)
            if process_row is None:
                return _error("PROCESS_NOT_FOUND", 404)
            validated = validate_package(content, expected_code=process_row["code"], expected_version=version)

            # Two uploads of identical bytes must not share a cleanup target.
            key = key_builder.artifact_key(
                process_id=process_id, version=version, sha256=validated.sha256, upload_id=new_id(),
            )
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
            except ValueError:
                _delete_storage_quietly(storage, key)
                raise
            return _version_response(repository.get_version(record.id))
        except ValueError as exc:
            return _error(str(exc), 422)

    @app.get("/api/v1/processes/{process_id}/versions")
    def list_process_versions(process_id: str):
        return {"items": [_version_response(row) for row in repository.list_versions(process_id)]}

    @app.patch("/api/v1/processes/{process_id}")
    def update_process(process_id: str, request: ProcessUpdateRequest, x_username: str = Depends(_username)):
        try:
            return _process_response(repository.update_process(process_id, name=request.name, description=request.description, owner=request.owner, actor=x_username))
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "PROCESS_NOT_FOUND" else 422)

    @app.delete("/api/v1/processes/{process_id}")
    def delete_process(process_id: str, x_username: str = Depends(_username)):
        try:
            versions = repository.delete_process(process_id, x_username)
            for version in versions:
                try:
                    storage.delete(version["artifact_key"])
                except (FileNotFoundError, OSError):
                    pass
            return {"id": process_id, "deleted": True}
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "EXECUTION_NOT_FOUND" else 409)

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
    def retire_process_version(version_id: str, x_username: str = Depends(_username)):
        try:
            return _version_response(repository.retire_version(version_id, x_username))
        except ValueError as exc:
            return _error(str(exc), 404)

    @app.patch("/api/v1/process-versions/{version_id}/status")
    def update_process_version_status(version_id: str, request: VersionStatusRequest, x_username: str = Depends(_username)):
        try:
            return _version_response(repository.set_version_status(version_id, request.status, x_username))
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "PROCESS_VERSION_NOT_FOUND" else 422)

    @app.delete("/api/v1/process-versions/{version_id}")
    def delete_process_version(version_id: str, x_username: str = Depends(_username)):
        try:
            row, process_deleted = repository.delete_version(version_id, x_username)
            try:
                storage.delete(row["artifact_key"])
            except (FileNotFoundError, OSError):
                pass
            return {"id": version_id, "deleted": True, "processDeleted": process_deleted}
        except ValueError as exc:
            return _error(str(exc), 404)

    async def save_task_input_file(processId: str, expectedVersionId: str, parameterName: str, file: UploadFile, actor: str):
        key = None
        try:
            version = repository.latest_published_version(processId)
            if version is None:
                raise ValueError('PUBLISHED_VERSION_NOT_FOUND')
            if version['id'] != expectedVersionId:
                raise ValueError('TASK_PLAN_VERSION_CHANGED')
            if parameterName not in excel_fields(version['parameter_schema_json']):
                raise ValueError('INPUT_FILE_PARAMETER_INVALID')
            content = await file.read(MAX_INPUT_FILE_BYTES + 1)
            name, extension, mime = validate_excel(file.filename, content)
            file_id = new_id()
            digest = hashlib.sha256(content).hexdigest()
            key = key_builder.execution_key(execution_id='inputs', artifact_type=file_id, filename='file' + extension)
            storage.put(key, content)
            repository.register_input_file(file_id=file_id, version_id=version['id'], parameter_name=parameterName, file_name=name, object_key=key, digest=digest, size=len(content), content_type=mime, actor=actor)
            return {'id': file_id, 'reference': REFERENCE_PREFIX + file_id, 'fileName': name, 'sha256': digest, 'sizeBytes': len(content), 'contentType': mime}
        except ValueError as exc:
            _delete_storage_quietly(storage, key)
            return _error(str(exc), 409 if str(exc) == 'TASK_PLAN_VERSION_CHANGED' else 422)
        except Exception:
            _delete_storage_quietly(storage, key)
            return _error('INPUT_FILE_UPLOAD_FAILED', 500)

    @app.post('/svc/task-input-files', status_code=201)
    async def svc_upload_task_input_file(
        processId: str = Form(...),
        expectedVersionId: str = Form(...),
        parameterName: str = Form(...),
        file: UploadFile = File(...),
        username: str | None = Form(default=None),
    ):
        actor = (username or '').strip() or 'system'
        return await save_task_input_file(processId, expectedVersionId, parameterName, file, actor)

    @app.post('/api/v1/task-input-files', status_code=201)
    async def upload_task_input_file(processId: str = Form(...), expectedVersionId: str = Form(...), parameterName: str = Form(...), file: UploadFile = File(...), actor: str = Depends(_username)):
        return await save_task_input_file(processId, expectedVersionId, parameterName, file, actor)

    @app.delete('/api/v1/task-input-files/{file_id}')
    def delete_task_input_file(file_id: str, actor: str = Depends(_username)):
        try:
            row = repository.delete_input_file(file_id, actor)
        except ValueError as exc:
            return _error(str(exc), 409)
        _delete_storage_quietly(storage, row['object_key'])
        return {'id': file_id, 'deleted': True}

    @app.post('/api/v1/executions/{execution_id}/input-files/{file_id}/download')
    def download_task_input_file(execution_id: str, file_id: str, request: ExecutionLeaseRequest):
        try:
            row = repository.execution_input_file_for_lease(execution_id, request.agentId, request.leaseToken, request.leaseGeneration, file_id)
            content = storage.get(row['object_key'])
            if len(content) != row['size_bytes'] or hashlib.sha256(content).hexdigest() != row['sha256']:
                raise ValueError('INPUT_FILE_HASH_MISMATCH')
            return Response(content=content, media_type=row['content_type'])
        except ValueError as exc:
            return _error(str(exc), 409)
        except Exception:
            return _error('INPUT_FILE_DOWNLOAD_FAILED', 502)

    @app.post("/api/v1/task-plans", status_code=status.HTTP_201_CREATED)
    def create_task_plan(request: TaskPlanCreateRequest, x_username: str = Depends(_username), x_request_id: str | None = Header(default=None)):
        try:
            from sqlalchemy import select
            from .schema import process as process_table
            with repository.engine.connect() as conn:
                policy = conn.execute(select(process_table.c.routing_policy).where(process_table.c.id == request.processId)).scalar()
            if request.triggerType == 'IMMEDIATE' and policy and policy != 'LEGACY':
                plan_id, _, execution, _ = repository.create_immediate_task(
                    process_id=request.processId, agent_id=request.agentId, origin_type=request.originType,
                    request_id=x_request_id or new_id(), created_by=x_username, name=request.name,
                    expected_version_id=request.expectedVersionId, parameters=request.parameters, browser=request.browser)
                return {**_plan_response(repository.get_task_plan(plan_id)), 'executionId': execution['id']}
            plan_id, _ = repository.create_task_plan(
                process_id=request.processId,
                process_version_id=request.processVersionId,
                expected_version_id=request.expectedVersionId,
                agent_id=request.agentId,
                origin_type=request.originType,
                name=request.name,
                trigger_type=request.triggerType,
                cron_expression=request.cronExpression,
                scheduled_at=request.scheduledAt,
                parameters=request.parameters,
                browser=request.browser,
                created_by=x_username,
            )
            response = _plan_response(repository.get_task_plan(plan_id))
            if request.triggerType == "IMMEDIATE":
                version = repository.get_version(response["processVersionId"])
                execution, _ = repository.create_execution(plan_id=plan_id, request_id=x_request_id or f"plan:{plan_id}:immediate", process_version_id=version["id"], artifact_sha256=version["artifact_sha256"], input_snapshot=request.parameters, actor_id=x_username)
                response["executionId"] = execution["id"]
            return response
        except ParameterValidationError as exc:
            return JSONResponse(status_code=422, content={"code": str(exc), "details": exc.details})
        except ValueError as exc:
            return _error(str(exc), 409 if str(exc) in {"TASK_PLAN_VERSION_CHANGED", "NO_AVAILABLE_AGENT", "SHOP_AGENT_CONFLICT", "SHOP_BINDING_MIGRATING", "SHOP_AGENT_UNAVAILABLE", "SHOP_BINDING_REVISION_CHANGED", "REQUEST_ID_CONFLICT"} else 404 if str(exc) == 'SHOP_NOT_FOUND' else 422)

    @app.get("/api/v1/task-plans/{plan_id}")
    def get_task_plan(plan_id: str):
        row = repository.get_task_plan(plan_id)
        if row is None:
            return _error("TASK_PLAN_NOT_FOUND", 404)
        return _plan_response(row)

    @app.post("/api/v1/task-plans/{plan_id}/pause")
    def pause_plan(plan_id: str, x_username: str = Depends(_username)):
        try: repository.set_plan_enabled(plan_id, False, x_username); return {"id": plan_id, "enabled": False}
        except ValueError as exc: return _error(str(exc), 404 if str(exc) == "TASK_PLAN_NOT_FOUND" else 409)

    @app.post("/api/v1/task-plans/{plan_id}/resume")
    def resume_plan(plan_id: str, x_username: str = Depends(_username)):
        try: repository.set_plan_enabled(plan_id, True, x_username); return {"id": plan_id, "enabled": True}
        except ValueError as exc: return _error(str(exc), 404 if str(exc) == "TASK_PLAN_NOT_FOUND" else 409)

    @app.get("/api/v1/task-plans")
    def list_task_plans():
        return {"items": [_plan_response(row) for row in repository.list_task_plans()]}

    @app.get("/api/v1/executions")
    def list_executions(agentId: str | None = None, limit: int | None = None):
        if limit is not None and not 1 <= limit <= 500:
            return _error("EXECUTION_QUERY_INVALID", 422)
        return {"items": [_execution_response(row, repository.get_agent_name(row["agent_id"])) for row in repository.list_executions(agent_id=agentId, limit=limit)]}

    @app.get("/api/v1/executions/{execution_id}")
    def get_execution(execution_id: str):
        row = repository.get_execution(execution_id)
        if row is None:
            return _error("EXECUTION_NOT_FOUND", 404)
        return _execution_response(row, repository.get_agent_name(row["agent_id"]))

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
        manifest = version["manifest_json"] if version else {}
        results_enabled = result_enabled(manifest)
        return {
            "execution": {
                "id": row["id"], "planId": row["plan_id"], "processVersionId": row["process_version_id"],
                "status": row["status"], "cancelRequested": row["cancel_requested_at"] is not None,
                "inputSnapshot": row["input_snapshot_json"],
            },
            "lease": {"token": token, "generation": row["lease_generation"], "until": row["lease_until"].isoformat()},
            "artifact": {"downloadUrl": f"/api/v1/process-versions/{row['process_version_id']}/artifact", "sha256": version["artifact_sha256"] if version else row["artifact_sha256"]},
            "manifest": manifest,
            "resultEnabled": results_enabled,
            "resultSchema": version["result_schema_json"] if version and results_enabled else None,
            "browser": row.get("browser_snapshot_json") or (plan["browser_json"] if plan else {}),
            "parameters": row["input_snapshot_json"],
            "inputFiles": [{"fileId": item["id"], "parameterName": item["parameter_name"], "fileName": item["file_name"], "sha256": item["sha256"], "sizeBytes": item["size_bytes"]} for item in repository.execution_input_files(row["id"])],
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

    @app.post('/api/v1/executions/{execution_id}/input-preparation-failed')
    def input_preparation_failed(execution_id: str, request: LeaseRenewRequest):
        try:
            repository.complete_execution(execution_id=execution_id, agent_id=request.agentId,
                token=request.leaseToken, generation=request.leaseGeneration, status='FAILED',
                exit_code=-1, error_code='INPUT_PREPARATION_FAILED', error_message='Agent 准备流程输入失败')
            return {'executionId': execution_id, 'status': 'FAILED'}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/logs:batch")
    def append_logs(execution_id: str, request: LogBatchRequest):
        try:
            if len(request.entries) > 100 or len(json.dumps(request.entries, ensure_ascii=False).encode('utf-8')) > 512 * 1024:
                raise ValueError('LOG_BATCH_TOO_LARGE')
            for entry in request.entries:
                normalize_entry(entry)
            accepted = repository.append_logs(execution_id, request.entries, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration)
            return {"executionId": execution_id, "accepted": accepted, "acknowledgedEventIds": [entry['eventId'] for entry in request.entries if entry.get('eventId')]}
        except ValueError as exc:
            code = str(exc)
            return _error(code, 404 if code == 'EXECUTION_NOT_FOUND' else 409 if code in {'LEASE_INVALID', 'LOG_REPLAY_EXPIRED', 'LOG_EVENT_CONFLICT'} else 422)

    @app.post("/api/v1/executions/{execution_id}/complete")
    def complete_execution(execution_id: str, request: ExecutionCompleteRequest):
        try:
            final_status = repository.complete_execution(execution_id=execution_id, agent_id=request.agentId, token=request.leaseToken, generation=request.leaseGeneration, status=request.status, exit_code=request.exitCode, output=request.output, error_code=request.errorCode, error_message=request.errorMessage)
            return {"executionId": execution_id, "status": final_status}
        except ValueError as exc:
            return _error(str(exc), 409)

    @app.post("/api/v1/executions/{execution_id}/cancel")
    def cancel_execution(execution_id: str, x_username: str = Depends(_username)):
        try: return {"executionId": execution_id, "status": repository.cancel_execution(execution_id, x_username)}
        except ValueError as exc: return _error(str(exc), 404)

    @app.get("/api/v1/executions/{execution_id}/logs")
    def list_logs(execution_id: str, afterSeq: int = 0, logSource: str | None = None, limit: int = 100, level: str | None = None, keyword: str | None = None, event: str | None = None, fromTime: str | None = None, toTime: str | None = None):
        try:
            if not 1 <= limit <= 500 or afterSeq < 0 or (keyword and len(keyword) > 200):
                raise ValueError('LOG_QUERY_INVALID')
            def parse_time(value):
                if value is None: return None
                try:
                    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
                    if stamp.tzinfo is None: raise ValueError()
                    return stamp.astimezone(timezone.utc).replace(tzinfo=None)
                except ValueError:
                    raise ValueError('LOG_TIME_INVALID')
            start, end = parse_time(fromTime), parse_time(toTime)
            if start and end and start > end: raise ValueError('LOG_QUERY_INVALID')
            rows = repository.list_logs(execution_id, after_seq=afterSeq, log_source=logSource, limit=limit + 1, level=level, keyword=keyword, event=event, from_time=start, to_time=end)
            return {"items": [log_response(row) for row in rows[:limit]], 'hasMore': len(rows) > limit, 'nextCursor': rows[min(len(rows), limit)-1]['seq'] if rows else afterSeq}
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == 'EXECUTION_NOT_FOUND' else 422)

    @app.post("/api/v1/agents/bind-codes", status_code=status.HTTP_201_CREATED)
    def create_bind_code(request: AgentBindCodeRequest | None = None, x_username: str = Depends(_username)):
        try:
            record_id, code, expires = repository.create_bind_code(x_username, target_agent_id=request.targetAgentId if request else None)
            utc_expiry = expires.replace(tzinfo=timezone.utc) if expires.tzinfo is None else expires.astimezone(timezone.utc)
            return {"id": record_id, "code": code, "expiresAt": utc_expiry.isoformat().replace('+00:00', 'Z')}
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "AGENT_NOT_FOUND" else 409)

    @app.post("/api/v1/agents/bind/complete", status_code=status.HTTP_201_CREATED)
    def bind_agent(request: AgentBindRequest):
        try:
            agent_id, token = repository.bind_agent(code=request.code, name=request.name, fingerprint=request.fingerprint, agent_version=request.agentVersion, capabilities=request.capabilities, browsers=request.browsers)
            return {"agentId": agent_id, "token": token, "name": repository.get_agent_name(agent_id)}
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
    def pause_receive(agent_id: str, username: str = Depends(_username)):
        try: repository.set_agent_receive(agent_id, False, username); return {"agentId": agent_id, "receiveEnabled": False}
        except ValueError as exc: return _error(str(exc), 404)

    @app.post("/api/v1/agents/{agent_id}/resume-receive")
    def resume_receive(agent_id: str, username: str = Depends(_username)):
        try: repository.set_agent_receive(agent_id, True, username); return {"agentId": agent_id, "receiveEnabled": True}
        except ValueError as exc: return _error(str(exc), 404)

    @app.post("/api/v1/agents/{agent_id}/revoke", include_in_schema=False)
    @app.post("/api/v1/agents/{agent_id}/unbind")
    def unbind_agent(agent_id: str, username: str = Depends(_username)):
        try:
            repository.revoke_agent(agent_id, username)
            return {"agentId": agent_id, "status": "REVOKED"}
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "AGENT_NOT_FOUND" else 409)

    @app.delete("/api/v1/agents/{agent_id}")
    def delete_agent(agent_id: str, username: str = Depends(_username)):
        try:
            repository.delete_agent(agent_id, username)
            return {"agentId": agent_id, "deleted": True}
        except ValueError as exc:
            return _error(str(exc), 404 if str(exc) == "AGENT_NOT_FOUND" else 409)
