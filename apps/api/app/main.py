from __future__ import annotations

from datetime import datetime
import asyncio
import os

from fastapi import FastAPI, Header, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from scalar_fastapi import get_scalar_api_reference

from .access_keys import AccessKeyAuthenticationError, AccessKeyNotFoundError, DeviceAuthenticationError
from .agent_operations.api import register_agent_operation_routes
from .agent_operations.repository import AgentOperationRepository
from .otp.domain import ChannelBusyError, IdempotencyConflictError, PhoneBusyError, SessionExpiredError
from .db import repository_from_env
from .otp.repository import OtpRepository, QueueNameConflictError
from .rpa_platform.api import register_rpa_routes
from .rpa_platform.repository import RpaPlatformRepository
from .rpa_platform.scheduler import Scheduler, new_scheduler_owner_id
from .rpa_platform.storage import CosObjectKeyBuilder, CosObjectStorage, ObjectStorage


class ChannelCreateRequest(BaseModel):
    phoneNumber: str
    queueId: str
    senderPattern: str
    keywordPatterns: list[str] = Field(min_length=1)
    ttlSeconds: int = Field(gt=0)
    codeRegex: str | None = None


class ChannelUpdateRequest(BaseModel):
    """Partial update: omitted fields keep the stored channel value."""

    senderPattern: str | None = None
    keywordPatterns: list[str] | None = Field(default=None, min_length=1)
    ttlSeconds: int | None = Field(default=None, gt=0)
    codeRegex: str | None = None


class SessionCreateRequest(BaseModel):
    channelId: str
    executionId: str
    timeoutSeconds: int = Field(gt=0, le=600)
    requestId: str | None = Field(default=None, max_length=64)


class MessageCreateRequest(BaseModel):
    idempotencyKey: str
    channelId: str
    sender: str
    body: str


class QueueCreateRequest(BaseModel):
    queueName: str = Field(min_length=1, max_length=128)
    consumeOrder: str = "FIFO"
    remark: str = Field(default="", max_length=500)
    messageTtlMinutes: int = Field(default=5, gt=0, le=10080)


class AccessKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    remark: str = Field(default="", max_length=500)


class AccessKeyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    remark: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


class DeviceBindRequest(BaseModel):
    accessKey: str = Field(min_length=1, max_length=64)
    secretKey: str = Field(min_length=1, max_length=128)
    deviceName: str = Field(min_length=1, max_length=128)


def create_app(repository: OtpRepository, *, rpa_repository: RpaPlatformRepository | None = None) -> FastAPI:
    app = FastAPI(title="RPA Platform API", version="0.1.0")
    app.state.otp_repository = repository
    app.state.rpa_repository = rpa_repository or RpaPlatformRepository(repository.engine)
    runtime_config = getattr(repository, "runtime_settings", None)
    from .config import Settings
    from .rpa_platform.shop_directory import ShopDirectoryClient, register_shop_directory_routes
    register_shop_directory_routes(app, ShopDirectoryClient(runtime_config or Settings.from_env()))
    if runtime_config is not None:
        key_builder = CosObjectKeyBuilder(runtime_config.storage_artifact_prefix, runtime_config.storage_execution_prefix)
    else:
        key_builder = CosObjectKeyBuilder(os.getenv("RPA_STORAGE_ARTIFACT_PREFIX", "artifacts/"), os.getenv("RPA_STORAGE_EXECUTION_PREFIX", "executions/"))
    if runtime_config is not None and runtime_config.storage_provider.lower() == "cos":
        try:
            storage = CosObjectStorage(secret_id=runtime_config.storage_secret_id, secret_key=runtime_config.storage_secret_key, region=runtime_config.storage_region, bucket=runtime_config.storage_bucket, endpoint=runtime_config.storage_endpoint)
        except RuntimeError:
            # Local storage is an explicit test-only escape hatch.  Production
            # and normal development environments must fail fast when COS is
            # configured but its SDK/credentials are unavailable.
            # In-process SQLite applications are the unit-test harness and may
            # use the deterministic filesystem adapter; deployed MySQL/COS
            # instances still fail fast unless explicitly opted in.
            sqlite_harness = str(getattr(getattr(rpa_repository or repository, "engine", None), "url", "")).startswith("sqlite")
            mock_config = (runtime_config.storage_secret_id or "").startswith("MOCK_")
            if os.getenv("RPA_ALLOW_LOCAL_STORAGE", "0").lower() not in {"1", "true", "yes"} and not sqlite_harness and not mock_config:
                raise
            storage = ObjectStorage(os.getenv("RPA_OBJECT_STORAGE_ROOT", ".rpa-objects"))
    else:
        storage = ObjectStorage(os.getenv("RPA_OBJECT_STORAGE_ROOT", ".rpa-objects"))
    register_rpa_routes(app, app.state.rpa_repository, storage=storage, key_builder=key_builder)
    from .rpa_platform.shop_routing import register_routes as register_shop_routes
    app.state.rpa_repository.shop_directory = lambda: app.state.shop_directory
    register_shop_routes(app, app.state.rpa_repository)
    from .rpa_platform.shop_login import register_routes as register_shop_login_routes
    register_shop_login_routes(app, app.state.rpa_repository)
    from .rpa_platform.shop_migrations_api import register_routes as register_shop_migrations
    register_shop_migrations(app, app.state.rpa_repository)
    register_agent_operation_routes(app, AgentOperationRepository(repository.engine))
    scheduler_enabled = runtime_config.scheduler_enabled if runtime_config is not None else os.getenv("RPA_SCHEDULER_ENABLED", "0") == "1"
    scheduler_poll_seconds = runtime_config.scheduler_poll_seconds if runtime_config is not None else int(os.getenv("RPA_SCHEDULER_POLL_SECONDS", "10"))
    if scheduler_enabled:
        scheduler = Scheduler(app.state.rpa_repository)

        async def scheduler_loop() -> None:
            owner_id = new_scheduler_owner_id()
            while True:
                try:
                    if app.state.rpa_repository.try_acquire_scheduler_leader(owner_id):
                        scheduler.tick()
                except Exception:
                    # API health must not be taken down by a single scheduler tick.
                    pass
                await asyncio.sleep(float(scheduler_poll_seconds))

        @app.on_event("startup")
        async def start_scheduler() -> None:
            app.state.scheduler_task = asyncio.create_task(scheduler_loop())

        @app.on_event("shutdown")
        async def stop_scheduler() -> None:
            task = getattr(app.state, "scheduler_task", None)
            if task:
                task.cancel()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/scalar", include_in_schema=False)
    def scalar_api_reference():
        return get_scalar_api_reference(
            openapi_url=app.openapi_url,
            title=f"{app.title} API Reference",
        )

    def error(code: str, http_status: int) -> JSONResponse:
        return JSONResponse(status_code=http_status, content={"code": code})

    def queue_response(queue) -> dict:
        pending, consumed = repository.queue_counts(queue.queue_id)
        return {
            "queueId": queue.queue_id,
            "queueName": queue.name,
            "pendingCount": pending,
            "consumedCount": consumed,
            "consumeOrder": queue.consume_order,
            "remark": queue.remark,
            "messageTtlMinutes": queue.message_ttl_minutes,
            "status": "ACTIVE",
            "createdAt": queue.created_at.isoformat() if queue.created_at else None,
        }

    def message_response(message) -> dict:
        return {
            "messageId": message.message_id,
            "channelId": message.channel_id,
            "status": message.status,
            "enqueuedAt": message.created_at.isoformat() if message.created_at else None,
            "expiresAt": message.expires_at.isoformat() if message.expires_at else None,
            "consumedAt": message.consumed_at.isoformat() if message.consumed_at else None,
            "consumer": message.consumer,
            "sender": message.sender,
            "content": message.body,
        }

    def access_key_response(record, *, secret_key: str | None = None) -> dict:
        device_count = sum(device.access_key_id == record.credential_id for device in repository.list_devices())
        result = {
            "credentialId": record.credential_id,
            "name": record.name,
            "accessKey": record.access_key,
            "remark": record.remark,
            "enabled": record.enabled,
            "deviceCount": device_count,
            "createdAt": record.created_at.isoformat(),
            "updatedAt": record.updated_at.isoformat(),
            "lastUsedAt": record.last_used_at.isoformat() if record.last_used_at else None,
        }
        if secret_key is not None:
            result["secretKey"] = secret_key
        return result

    def device_response(device) -> dict:
        return {
            "deviceId": device.device_id,
            "deviceName": device.name,
            "accessKeyId": device.access_key_id,
            "status": device.status,
            "createdAt": device.created_at.isoformat(),
            "lastSeenAt": device.last_seen_at.isoformat() if device.last_seen_at else None,
        }

    def authenticate_device(authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            raise DeviceAuthenticationError("DEVICE_TOKEN_INVALID")
        return repository.authenticate_device(authorization.removeprefix("Bearer ").strip())

    def channel_response(channel) -> dict:
        return {
            "channelId": channel.channel_id,
            "phoneNumber": channel.phone_number,
            "queueId": channel.queue_id,
            "senderPattern": channel.config.sender_pattern,
            "keywordPatterns": list(channel.config.keyword_patterns),
            "codeRegex": channel.config.code_regex,
            "ttlSeconds": channel.config.ttl_seconds,
            "matchMode": channel.config.match_mode,
            "deviceId": channel.device_id,
        }

    @app.get("/api/v1/access-keys")
    def list_access_keys() -> dict:
        return {"items": [access_key_response(item) for item in repository.list_access_keys()]}

    @app.post("/api/v1/access-keys", status_code=status.HTTP_201_CREATED)
    def create_access_key(request: AccessKeyCreateRequest) -> dict:
        try:
            record, secret_key = repository.create_access_key(name=request.name, remark=request.remark)
        except ValueError as exc:
            return error(str(exc), 422)
        return access_key_response(record, secret_key=secret_key)

    @app.patch("/api/v1/access-keys/{credential_id}")
    def update_access_key(credential_id: str, request: AccessKeyUpdateRequest) -> dict:
        try:
            record = repository.get_access_key(credential_id)
            if request.name is not None or request.remark is not None:
                record = repository.update_access_key(
                    credential_id,
                    name=request.name if request.name is not None else record.name,
                    remark=request.remark if request.remark is not None else record.remark,
                )
            if request.enabled is not None:
                record = repository.set_access_key_enabled(credential_id, request.enabled)
            return access_key_response(record)
        except AccessKeyNotFoundError as exc:
            return error(str(exc.args[0]), 404)
        except ValueError as exc:
            return error(str(exc), 422)

    @app.post("/api/v1/access-keys/{credential_id}/rotate")
    def rotate_access_key(credential_id: str) -> dict:
        try:
            record, secret_key = repository.rotate_access_key(credential_id)
            return access_key_response(record, secret_key=secret_key)
        except AccessKeyNotFoundError as exc:
            return error(str(exc.args[0]), 404)

    @app.get("/api/v1/otp/devices")
    def list_devices() -> dict:
        return {"items": [device_response(item) for item in repository.list_devices()]}

    @app.patch("/api/v1/otp/devices/{device_id}")
    def update_device_status(device_id: str, enabled: bool) -> dict:
        try:
            return device_response(repository.set_device_status(device_id, "ACTIVE" if enabled else "REVOKED"))
        except KeyError as exc:
            return error(str(exc.args[0]), 404)

    @app.post("/api/v1/otp/devices/bind", status_code=status.HTTP_201_CREATED)
    def bind_device(request: DeviceBindRequest) -> dict:
        try:
            device, token = repository.bind_device(name=request.deviceName, access_key=request.accessKey, secret_key=request.secretKey)
        except AccessKeyAuthenticationError as exc:
            return error(str(exc), 401)
        except ValueError as exc:
            return error(str(exc), 422)
        result = device_response(device)
        result["deviceToken"] = token
        return result

    @app.get("/api/v1/otp/device/queues")
    def list_device_queues(authorization: str | None = Header(default=None)) -> dict:
        try:
            authenticate_device(authorization)
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        return {"items": [queue_response(queue) for queue in repository.list_queues()]}

    @app.post("/api/v1/otp/device/channels", status_code=status.HTTP_201_CREATED)
    def create_device_channel(request: ChannelCreateRequest, authorization: str | None = Header(default=None)) -> dict:
        try:
            device = authenticate_device(authorization)
            channel = repository.create_channel(
                phone_number=request.phoneNumber,
                queue_id=request.queueId,
                sender_pattern=request.senderPattern,
                keyword_patterns=tuple(request.keywordPatterns),
                ttl_seconds=request.ttlSeconds,
                code_regex=request.codeRegex,
                device_id=device.device_id,
                require_existing_queue=True,
            )
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except ValueError as exc:
            return error(str(exc), 422)
        return {"channelId": channel.channel_id, "matchMode": channel.config.match_mode}

    @app.get("/api/v1/otp/device/channels")
    def list_device_channels(authorization: str | None = Header(default=None)) -> dict:
        try:
            device = authenticate_device(authorization)
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        return {"items": [channel_response(item) for item in repository.list_channels(device_id=device.device_id)]}

    @app.get("/api/v1/otp/device/channels/{channel_id}")
    def get_device_channel(channel_id: str, authorization: str | None = Header(default=None)) -> dict:
        try:
            device = authenticate_device(authorization)
            channel = repository._channel(channel_id)
            if channel.device_id != device.device_id:
                return error("DEVICE_CHANNEL_FORBIDDEN", 403)
            return channel_response(channel)
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)

    @app.patch("/api/v1/otp/device/channels/{channel_id}")
    def update_device_channel(channel_id: str, request: ChannelUpdateRequest, authorization: str | None = Header(default=None)) -> dict:
        try:
            device = authenticate_device(authorization)
            channel = repository._channel(channel_id)
            if channel.device_id != device.device_id:
                return error("DEVICE_CHANNEL_FORBIDDEN", 403)
            provided = request.model_fields_set
            updated = repository.update_channel(
                channel_id,
                sender_pattern=(request.senderPattern or "") if "senderPattern" in provided else channel.config.sender_pattern,
                keyword_patterns=tuple(request.keywordPatterns or ()) if "keywordPatterns" in provided else channel.config.keyword_patterns,
                code_regex=request.codeRegex if "codeRegex" in provided else channel.config.code_regex,
                ttl_seconds=request.ttlSeconds if request.ttlSeconds is not None else channel.config.ttl_seconds,
            )
            return channel_response(updated)
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except ValueError as exc:
            return error(str(exc), 422)

    @app.post("/api/v1/otp/device/channels/{channel_id}/retire")
    def retire_device_channel(channel_id: str, authorization: str | None = Header(default=None)) -> dict:
        try:
            device = authenticate_device(authorization)
            channel = repository._channel(channel_id)
            if channel.device_id != device.device_id:
                return error("DEVICE_CHANNEL_FORBIDDEN", 403)
            repository.retire_channel(channel_id)
            return {"channelId": channel_id, "status": "RETIRED"}
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)

    @app.post("/api/v1/otp/device/messages")
    def ingest_device_message(request: MessageCreateRequest, authorization: str | None = Header(default=None)) -> JSONResponse:
        try:
            device = authenticate_device(authorization)
            message, duplicate = repository.ingest(
                device_id=device.device_id,
                idempotency_key=request.idempotencyKey,
                channel_id=request.channelId,
                sender=request.sender,
                body=request.body,
            )
        except DeviceAuthenticationError as exc:
            return error(str(exc), 401)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except PermissionError as exc:
            return error(str(exc), 403)
        except IdempotencyConflictError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 422)
        return JSONResponse(status_code=200 if duplicate else 201, content={"messageId": message.message_id})

    @app.get("/api/v1/otp/queues")
    def list_queues(keyword: str = "") -> dict:
        return {"items": [queue_response(queue) for queue in repository.list_queues(keyword=keyword)]}

    @app.post("/api/v1/otp/queues", status_code=status.HTTP_201_CREATED)
    def create_queue(request: QueueCreateRequest) -> dict:
        try:
            queue = repository.create_queue(
                name=request.queueName,
                consume_order=request.consumeOrder,
                remark=request.remark,
                message_ttl_minutes=request.messageTtlMinutes,
            )
        except QueueNameConflictError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 422)
        return queue_response(queue)

    @app.patch("/api/v1/otp/queues/{queue_id}")
    def update_queue(queue_id: str, request: QueueCreateRequest) -> dict:
        try:
            queue = repository.update_queue(queue_id, name=request.queueName, consume_order=request.consumeOrder, remark=request.remark, message_ttl_minutes=request.messageTtlMinutes)
            return queue_response(queue)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except QueueNameConflictError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 422)

    @app.delete("/api/v1/otp/queues/{queue_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_queue(queue_id: str):
        try:
            repository.delete_queue(queue_id)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except RuntimeError as exc:
            return error(str(exc), 409)
        return None

    @app.get("/api/v1/otp/queues/{queue_id}")
    def get_queue(queue_id: str) -> dict:
        try:
            return queue_response(repository.get_queue(queue_id))
        except KeyError as exc:
            return error(str(exc.args[0]), 404)

    @app.get("/api/v1/otp/queues/{queue_id}/messages")
    def list_queue_messages(queue_id: str, page: int = 1, pageSize: int = 20) -> dict:
        if page < 1 or pageSize < 1 or pageSize > 100:
            return error("INVALID_PAGINATION", 422)
        try:
            items, total = repository.list_queue_messages(queue_id, page=page, page_size=pageSize)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        return {"items": [message_response(item) for item in items], "page": page, "pageSize": pageSize, "total": total}

    @app.post("/api/v1/otp/queues/{queue_id}/messages/reset")
    def reset_queue_messages(queue_id: str) -> dict:
        """把该队列下所有 AVAILABLE 消息重置为 CONSUMED（仅调试/运营清场用）。

        只影响 AVAILABLE：EXPIRED 与 CONSUMED 不变，也不删除任何数据。
        """
        try:
            reset_count = repository.reset_queue_available_messages(queue_id)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        return {"queueId": queue_id, "resetCount": reset_count}

    @app.get("/api/v1/otp/queues/{queue_id}/channels")
    def list_queue_channels(queue_id: str) -> dict:
        """Channels bound to a queue, for Web queue-detail diagnostics."""
        try:
            repository.get_queue(queue_id)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        return {"items": [channel_response(item) for item in repository.list_channels(queue_id=queue_id)]}

    @app.post("/api/v1/otp/channels", status_code=status.HTTP_201_CREATED)
    def create_channel(request: ChannelCreateRequest) -> dict[str, str]:
        try:
            channel = repository.create_channel(
                phone_number=request.phoneNumber,
                queue_id=request.queueId,
                sender_pattern=request.senderPattern,
                keyword_patterns=tuple(request.keywordPatterns),
                ttl_seconds=request.ttlSeconds,
                code_regex=request.codeRegex,
            )
        except ValueError as exc:
            return error(str(exc), 422)
        return {"channelId": channel.channel_id, "matchMode": channel.config.match_mode}

    @app.post("/api/v1/otp/sessions", status_code=status.HTTP_201_CREATED)
    def create_session(request: SessionCreateRequest) -> dict[str, str]:
        try:
            session = repository.open_session(
                request.channelId, request.executionId,
                timeout_seconds=request.timeoutSeconds, request_id=request.requestId,
            )
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except PhoneBusyError as exc:
            return error(str(exc), 409)
        except ChannelBusyError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 422)
        except RuntimeError as exc:
            return error(str(exc), 410)
        return {"sessionId": session.session_id, "channelId": session.channel_id}

    @app.delete("/api/v1/otp/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
    def close_session(session_id: str) -> Response:
        repository.close_session(session_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/api/v1/otp/devices/{device_id}/messages")
    def ingest_message(device_id: str, request: MessageCreateRequest) -> JSONResponse:
        try:
            message, duplicate = repository.ingest(
                device_id=device_id,
                idempotency_key=request.idempotencyKey,
                channel_id=request.channelId,
                sender=request.sender,
                body=request.body,
            )
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except IdempotencyConflictError as exc:
            return error(str(exc), 409)
        except ValueError as exc:
            return error(str(exc), 422)
        except RuntimeError as exc:
            return error(str(exc), 410)
        return JSONResponse(
            status_code=200 if duplicate else 201,
            content={"messageId": message.message_id},
        )

    @app.get("/api/v1/otp/sessions/{session_id}/code")
    def wait_code(session_id: str) -> dict[str, str]:
        try:
            message, code = repository.wait_code(session_id)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except LookupError as exc:
            return error(str(exc), 408)
        except SessionExpiredError as exc:
            return error(str(exc), 410)
        except RuntimeError as exc:
            return error(str(exc), 410)
        return {"messageId": message.message_id, "content": message.body, "sender": message.sender}

    @app.post("/api/v1/otp/messages/{message_id}/consume")
    def consume_message(message_id: str) -> dict[str, str]:
        try:
            message = repository.consume(message_id)
        except KeyError as exc:
            return error(str(exc.args[0]), 404)
        except RuntimeError as exc:
            return error(str(exc), 410 if str(exc) == "OTP_EXPIRED" else 409)
        return {"messageId": message.message_id, "content": message.body, "sender": message.sender}

    return app


app = create_app(repository_from_env())
