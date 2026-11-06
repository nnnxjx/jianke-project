"""Background task coordinator for the UI-less local execution service."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading

from agent_runtime import LocalAgentRunner, RunSpec
from credential_store import AgentCredentials
from spool import DurableLogQueue


@dataclass(frozen=True)
class SupervisorConfig:
    agent_id: str
    token: str
    base_url: str
    name: str = "RPA Agent"
    interactive_session: bool = True
    browsers: dict | None = None
    work_root: Path = Path("work")
    spool_root: Path = Path("spool")

    @classmethod
    def from_credentials(cls, credentials: AgentCredentials, **kwargs):
        return cls(agent_id=credentials.agent_id, token=credentials.token, base_url=credentials.base_url, name=credentials.name, **kwargs)


class AgentSupervisor:
    def __init__(self, center, runner: LocalAgentRunner, config: SupervisorConfig):
        self.center = center
        self.runner = runner
        self.config = config
        self._receive_enabled = True
        self._execution_status = "IDLE"
        self._agent_status = "OFFLINE"
        self._last_error = None
        self._last_result = None
        self._stop = threading.Event()
        self._state_lock = threading.RLock()
        self._cycle_lock = threading.Lock()
        self._worker: threading.Thread | None = None

    @property
    def status(self) -> dict:
        with self._state_lock:
            return {
                "agentStatus": self._agent_status,
                "executionStatus": self._execution_status,
                "agentId": self.config.agent_id,
                "receiveEnabled": self._receive_enabled,
                "lastError": self._last_error,
            }

    def set_receive_enabled(self, enabled: bool) -> None:
        with self._state_lock:
            self._receive_enabled = bool(enabled)

    def set_execution_status(self, status: str) -> None:
        with self._state_lock:
            self._execution_status = status

    def stop(self) -> None:
        self._stop.set()

    def run_cycle(self) -> dict:
        with self._cycle_lock:
            try:
                self.center.heartbeat(
                    self.config.agent_id,
                    self.config.token,
                    capabilities={"interactiveSession": self.config.interactive_session},
                    browsers=self.config.browsers or {},
                )
            except Exception as exc:
                with self._state_lock:
                    self._agent_status = "OFFLINE"
                    self._last_error = str(exc)
                raise
            with self._state_lock:
                self._agent_status = "ONLINE"
            self._replay_pending()
            with self._state_lock:
                if not self._receive_enabled:
                    return {"status": "PAUSED"}
                if not self.config.interactive_session:
                    return {"status": "SESSION_UNAVAILABLE"}
                if self._execution_status != "IDLE":
                    return {"status": "BUSY"}
            claimed = self.center.claim(self.config.agent_id)
            if claimed is None:
                return {"status": "IDLE"}
            try:
                spec = self._run_spec(claimed)
            except Exception as exc:
                execution_id = (claimed.get("execution") or {}).get("id")
                lease = claimed.get("lease")
                error_code = str(exc)
                if not error_code or not error_code.replace("_", "").isalnum() or error_code.upper() != error_code:
                    error_code = "CLAIM_RESPONSE_INVALID"
                with self._state_lock:
                    self._last_error = error_code
                if execution_id and lease:
                    payload = {"status": "FAILED", "exitCode": -1, "output": None,
                               "errorCode": error_code, "errorMessage": str(exc)[:2000]}
                    try:
                        self.center.complete(execution_id, lease, payload, self.config.agent_id)
                    except TypeError:
                        try:
                            self.center.complete(execution_id, lease, payload)
                        except Exception:
                            pass
                    except Exception:
                        pass
                return {"status": "FAILED", "executionId": execution_id, "errorCode": error_code}
            with self._state_lock:
                self._last_error = None
                self._execution_status = "RUNNING"
                self._worker = threading.Thread(target=self._execute_claimed, args=(claimed, spec), name=f"rpa-{spec.execution_id}", daemon=True)
                self._worker.start()
            return {"status": "RUNNING", "executionId": spec.execution_id}

    def _replay_pending(self) -> None:
        queue = DurableLogQueue(self.config.spool_root / 'logs.sqlite3')
        for batch in queue.pending_executions():
            try:
                response = self.center.send_logs(batch['executionId'], batch['entries'], batch['lease'], batch['agentId'])
                accepted = response.get('acknowledgedEventIds', []) if isinstance(response, dict) else []
                queue.acknowledge(batch['executionId'], accepted)
            except Exception as exc:
                with self._state_lock:
                    self._last_error = str(exc)
        for item in queue.pending_completions():
            try:
                self.center.complete(item['executionId'], item['lease'], item['payload'], item['agentId'])
                queue.acknowledge_completion(item['executionId'])
            except Exception as exc:
                with self._state_lock:
                    self._last_error = str(exc)

    def _execute_claimed(self, claim: dict, spec: RunSpec) -> None:
        try:
            result = self.runner.run_claimed(claim, spec)
            with self._state_lock:
                self._last_result = result
                self._last_error = result.get("errorCode") if isinstance(result, dict) and result.get("status") == "FAILED" else None
        except Exception as exc:
            with self._state_lock:
                self._last_error = str(exc)
        finally:
            with self._state_lock:
                self._execution_status = "IDLE"
                self._worker = None

    def _run_spec(self, claim: dict) -> RunSpec:
        execution = claim["execution"]
        manifest = claim.get("manifest") or {}
        runtime = manifest.get("runtime") or {}
        artifact = claim.get("artifact") or {}
        artifact_hash = artifact.get("sha256") or execution.get("artifactSha256")
        if not artifact_hash:
            raise ValueError("CLAIM_ARTIFACT_HASH_MISSING")
        code = manifest.get("code")
        version = manifest.get("version")
        python_version = runtime.get("python")
        entrypoint = runtime.get("entrypoint")
        if not all((code, version, python_version, entrypoint)):
            raise ValueError("CLAIM_MANIFEST_INCOMPLETE")
        parameters = claim.get("parameters", execution.get("inputSnapshot", {}))
        if not isinstance(parameters, dict):
            raise ValueError("CLAIM_PARAMETERS_INVALID")
        return RunSpec(
            execution_id=execution["id"],
            agent_id=self.config.agent_id,
            process_id=str(code),
            version_id=str(version),
            python_version=str(python_version),
            lock_hash=str(runtime.get("lockHash") or artifact_hash),
            artifact_hash=str(artifact_hash),
            entrypoint=str(entrypoint),
            input_snapshot=parameters,
            work_root=self.config.work_root,
            result_schema=claim.get("resultSchema"),
            browser=claim.get("browser") or {},
            spool_root=self.config.spool_root,
            result_enabled=claim.get("resultEnabled", False),
        )

    def run_forever(self, *, poll_seconds: float = 5.0, on_error=None) -> None:
        while not self._stop.is_set():
            try:
                self.run_cycle()
            except Exception as exc:
                if on_error:
                    on_error(exc)
            self._stop.wait(poll_seconds)
