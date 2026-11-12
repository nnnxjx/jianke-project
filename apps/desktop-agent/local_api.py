"""Loopback-only health and read-only runtime status API."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


LOCAL_API_HOST = "127.0.0.1"
LOCAL_API_PORT = 8765


class BindRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(min_length=1, max_length=256)


def create_local_app(status_provider: Callable[[], dict] | None = None, bind_handler: Callable[[dict], dict] | None = None) -> FastAPI:
    app = FastAPI(title="RPA Local Execution Service", docs_url=None, redoc_url=None, openapi_url=None)
    provider = status_provider or (lambda: {"agentStatus": "UNBOUND", "executionStatus": "IDLE", "agentId": None})

    @app.get("/health")
    def health() -> dict:
        state = provider()
        return {"status": "ok", "agentStatus": state.get("agentStatus", "UNKNOWN"), "executionStatus": state.get("executionStatus", "UNKNOWN")}

    @app.get("/status")
    def status() -> dict:
        return provider()

    @app.post("/bind")
    def bind(request: BindRequest) -> dict:
        if bind_handler is None:
            raise HTTPException(status_code=503, detail={"code": "AGENT_BINDING_NOT_CONFIGURED"})
        try:
            return bind_handler(request.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc

    return app


def serve_local_api(status_provider: Callable[[], dict] | None = None) -> None:
    import uvicorn

    uvicorn.run(create_local_app(status_provider), host=LOCAL_API_HOST, port=LOCAL_API_PORT, log_level="info")
