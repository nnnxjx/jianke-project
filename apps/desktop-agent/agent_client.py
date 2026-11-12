from __future__ import annotations

import json
import mimetypes
import uuid
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class AgentHttpConfig:
    base_url: str
    token: str | None = None
    timeout_seconds: float = 30.0


class AgentHttpClient:
    """Small stdlib HTTPS client used by the supervisor; all writes stay JSON and idempotent."""

    def __init__(self, config: AgentHttpConfig, opener=urlopen):
        self.config = config
        self.opener = opener

    def _request(self, method: str, path: str, payload: dict | None = None, *, raw: bool = False):
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.config.token:
            headers["Authorization"] = f"Bearer {self.config.token}"
        request = Request(self.config.base_url.rstrip("/") + path, data=body, headers=headers, method=method)
        try:
            with self.opener(request, timeout=self.config.timeout_seconds) as response:
                content = response.read()
        except HTTPError as exc:
            raise RuntimeError(f"HTTP_{exc.code}") from exc
        if raw:
            return content
        return json.loads(content.decode("utf-8")) if content else {}

    def claim(self, agent_id: str) -> dict | None:
        payload = self._request("POST", "/api/v1/executions/claim", {"agentId": agent_id})
        return None if payload.get("execution") is None else payload

    def heartbeat(self, agent_id: str, token: str, *, capabilities: dict | None = None, browsers: dict | None = None) -> dict:
        return self._request("POST", f"/api/v1/agents/{agent_id}/heartbeat", {"token": token, "capabilities": capabilities, "browsers": browsers})

    def bind(self, *, code: str, name: str, fingerprint: str, agent_version: str = "", capabilities: dict | None = None, browsers: dict | None = None) -> dict:
        return self._request("POST", "/api/v1/agents/bind/complete", {
            "code": code,
            "name": name,
            "fingerprint": fingerprint,
            "agentVersion": agent_version,
            "capabilities": capabilities or {},
            "browsers": browsers or {},
        })

    def renew(self, execution_id: str, agent_id: str, lease: dict) -> dict:
        return self._request("POST", f"/api/v1/executions/{execution_id}/lease/renew", {"agentId": agent_id, "leaseToken": lease["token"], "leaseGeneration": lease["generation"]})

    def status(self, execution_id: str, agent_id: str, lease: dict, state: str, *, error_code: str | None = None, error_message: str | None = None) -> dict:
        return self._request("POST", f"/api/v1/executions/{execution_id}/status", {"agentId": agent_id, "leaseToken": lease["token"], "leaseGeneration": lease["generation"], "status": state, "errorCode": error_code, "errorMessage": error_message})

    def get_execution(self, execution_id: str) -> dict:
        return self._request("GET", f"/api/v1/executions/{execution_id}")

    def cancel_requested(self, execution_id: str, agent_id: str, lease: dict) -> bool:
        execution = self.get_execution(execution_id)
        return bool(execution.get('cancelRequested'))

    def send_logs(self, execution_id: str, entries: list[dict], lease: dict, agent_id: str) -> dict:
        return self._request("POST", f"/api/v1/executions/{execution_id}/logs:batch", {"agentId": agent_id, "leaseToken": lease["token"], "leaseGeneration": lease["generation"], "entries": entries})

    def complete(self, execution_id: str, lease: dict, payload: dict, agent_id: str) -> dict:
        return self._request("POST", f"/api/v1/executions/{execution_id}/complete", {"agentId": agent_id, "leaseToken": lease["token"], "leaseGeneration": lease["generation"], "exitCode": payload.get("exitCode", 1), **payload})

    def download(self, path: str) -> bytes:
        return self._request("GET", path, raw=True)

    def download_input_file(self, execution_id: str, file_id: str, agent_id: str, lease: dict) -> bytes:
        return self._request('POST', f'/api/v1/executions/{execution_id}/input-files/{file_id}/download',
                             {'agentId': agent_id, 'leaseToken': lease['token'], 'leaseGeneration': lease['generation']}, raw=True)

    def upload_artifact(
        self,
        execution_id: str,
        agent_id: str,
        lease: dict,
        artifact_type: str,
        file_path: str,
    ) -> dict:
        """Upload one execution artifact using the API's multipart contract."""
        path = __import__("pathlib").Path(file_path)
        content = path.read_bytes()
        boundary = f"----rpa-{uuid.uuid4().hex}"
        fields = {
            "agentId": agent_id,
            "leaseToken": lease["token"],
            "leaseGeneration": str(lease["generation"]),
            "artifactType": artifact_type,
        }
        chunks: list[bytes] = []
        for name, value in fields.items():
            chunks += [f"--{boundary}\r\n".encode(), f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(), str(value).encode(), b"\r\n"]
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks += [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            content,
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        request = Request(
            self.config.base_url.rstrip("/") + f"/api/v1/executions/{execution_id}/artifacts",
            data=b"".join(chunks),
            headers={
                "Accept": "application/json",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                **({"Authorization": f"Bearer {self.config.token}"} if self.config.token else {}),
            },
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.config.timeout_seconds) as response:
                body = response.read()
        except HTTPError as exc:
            raise RuntimeError(f"HTTP_{exc.code}") from exc
        return json.loads(body.decode("utf-8")) if body else {}
