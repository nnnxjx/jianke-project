from __future__ import annotations

from fastapi import FastAPI
import uvicorn


def build_server(app: FastAPI, *, host: str = "0.0.0.0", port: int = 8000, log_level: str = "info") -> uvicorn.Server:
    config = uvicorn.Config(app, host=host, port=port, log_level=log_level, access_log=False, proxy_headers=False)
    app.state.agent_log_raw_peer = True
    return uvicorn.Server(config)


if __name__ == "__main__":
    from .main import app

    build_server(app).run()
