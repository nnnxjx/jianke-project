from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
from typing import Protocol

from env_manager import EnvironmentManager, EnvironmentSpec
from browser_manager import BrowserManager
from artifact_manager import download_and_extract
from spool import NdjsonSpool


class AgentClient(Protocol):
    def claim(self, agent_id: str) -> dict | None: ...
    def send_logs(self, execution_id: str, entries: list[dict], lease: dict | None = None, agent_id: str | None = None) -> None: ...
    def complete(self, execution_id: str, lease: dict, payload: dict, agent_id: str | None = None) -> None: ...
    def download(self, path: str) -> bytes: ...


@dataclass(frozen=True)
class RunSpec:
    execution_id: str
    agent_id: str
    process_id: str
    version_id: str
    python_version: str
    lock_hash: str
    artifact_hash: str
    entrypoint: str | None
    input_snapshot: dict
    work_root: Path
    result_schema: dict | None = None
    browser: dict | None = None
    cancel_file: Path | None = None
    renew_interval_seconds: float = 20.0
    spool_root: Path | None = None


def validate_result_schema(value: object, schema: dict | None) -> bool:
    if not schema:
        return True
    expected = schema.get("type")
    if expected == "object" and not isinstance(value, dict):
        return False
    if expected == "array" and not isinstance(value, list):
        return False
    if expected == "string" and not isinstance(value, str):
        return False
    if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        return False
    if expected == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        return False
    if isinstance(value, dict):
        required = schema.get("required", [])
        if any(name not in value for name in required):
            return False
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for name, child in properties.items():
                if name in value and isinstance(child, dict) and not validate_result_schema(value[name], child):
                    return False
    return True


class LocalAgentRunner:
    """Reference runner shared by the future Tauri supervisor and tests."""

    def __init__(self, client: AgentClient, env_manager: EnvironmentManager, browser_manager: BrowserManager | None = None):
        self.client = client
        self.env_manager = env_manager
        self.browser_manager = browser_manager

    def run_once(self, spec: RunSpec) -> dict | None:
        claimed = self.client.claim(spec.agent_id)
        if claimed is None:
            return None
        execution = claimed["execution"]
        lease = claimed["lease"]
        if execution["id"] != spec.execution_id:
            raise ValueError("CLAIMED_EXECUTION_MISMATCH")
        package_dir, _ = self.env_manager.paths(EnvironmentSpec(spec.process_id, spec.version_id, spec.python_version, spec.lock_hash, spec.artifact_hash))
        # A claim is self-contained: the agent downloads and verifies the
        # immutable process package before selecting its manifest entrypoint.
        artifact = claimed.get("artifact") or {}
        download = getattr(self.client, "download", None)
        if callable(download) and artifact.get("downloadUrl"):
            if not any(package_dir.iterdir()):
                download_and_extract(download, artifact["downloadUrl"], artifact.get("sha256", spec.artifact_hash), package_dir)
        # Legacy direct-entrypoint tests and local adapters have no package
        # lockfile; real immutable artifacts must always carry one.
        if not (package_dir / "requirements.lock").exists() and spec.entrypoint and Path(spec.entrypoint).is_absolute():
            (package_dir / "requirements.lock").write_text("", encoding="utf-8")
        venv, _ = self.env_manager.prepare(
            EnvironmentSpec(spec.process_id, spec.version_id, spec.python_version, spec.lock_hash, spec.artifact_hash),
            package_dir,
        )
        manifest = claimed.get("manifest") or {}
        manifest_entrypoint = (manifest.get("runtime") or {}).get("entrypoint") if isinstance(manifest, dict) else None
        entrypoint = manifest_entrypoint or spec.entrypoint
        if not entrypoint:
            raise ValueError("MANIFEST_ENTRYPOINT_MISSING")
        work = spec.work_root / spec.execution_id
        work.mkdir(parents=True, exist_ok=True)
        input_file = work / "input.json"
        output_file = work / "output.json"
        input_file.write_text(json.dumps(spec.input_snapshot, ensure_ascii=False), encoding="utf-8")
        environment = {**dict(__import__("os").environ), "RPA_INPUT_FILE": str(input_file), "RPA_OUTPUT_FILE": str(output_file), "RPA_EXECUTION_ID": spec.execution_id}
        browser_session = None
        process = None
        stop_renew = threading.Event()
        renew_failed = threading.Event()
        spool = NdjsonSpool(spec.spool_root) if spec.spool_root else None

        def renew_loop() -> None:
            renew = getattr(self.client, "renew", None)
            if not callable(renew):
                return
            while not stop_renew.wait(spec.renew_interval_seconds):
                try:
                    renew(spec.execution_id, spec.agent_id, lease)
                except Exception:
                    renew_failed.set()
                    return

        renew_thread = threading.Thread(target=renew_loop, name=f"lease-{spec.execution_id}", daemon=True)
        cancel_requested = threading.Event()

        def report(state: str) -> None:
            status = getattr(self.client, "status", None)
            if callable(status):
                try:
                    status(spec.execution_id, spec.agent_id, lease, state)
                except Exception:
                    pass

        def cancel_poll_loop() -> None:
            get_execution = getattr(self.client, "get_execution", None)
            if not callable(get_execution):
                return
            while not stop_renew.wait(min(spec.renew_interval_seconds, 5.0)):
                try:
                    remote = get_execution(spec.execution_id)
                    if remote.get("status") in {"CANCELLING", "CANCELLED"}:
                        cancel_requested.set()
                        return
                except Exception:
                    continue

        cancel_thread = threading.Thread(target=cancel_poll_loop, name=f"cancel-{spec.execution_id}", daemon=True)
        try:
            report("PREPARING")
            if spec.browser and self.browser_manager:
                browser_session = self.browser_manager.start_cdp(
                    str(spec.browser.get("type", "chrome")), work,
                    headless=bool(spec.browser.get("headless", False)),
                    profile_mode=str(spec.browser.get("profileMode", "ephemeral")),
                    profile_name=spec.browser.get("profileName"),
                )
                environment["RPA_BROWSER_SPEC_FILE"] = str(browser_session.spec_file)
            command = [str(self.env_manager.python_path(venv)), str(package_dir / entrypoint) if not Path(entrypoint).is_absolute() else entrypoint]
            process = subprocess.Popen(command, cwd=str(work), env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            report("RUNNING")
            renew_thread.start()
            cancel_thread.start()
            while True:
                if (spec.cancel_file and spec.cancel_file.exists() or cancel_requested.is_set()) and process.poll() is None:
                    process.terminate()
                if renew_failed.is_set() and process.poll() is None:
                    process.terminate()
                try:
                    stdout, stderr = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            stop_renew.set()
            renew_thread.join(timeout=1)
            cancel_thread.join(timeout=1)
            if browser_session:
                browser_session.close()
        entries = []
        if stdout:
            entries.append({"log_source": "PROCESS", "event": "legacy.stdout", "message": stdout[-10000:]})
        if stderr:
            entries.append({"log_source": "PROCESS", "event": "legacy.stderr", "level": "ERROR", "message": stderr[-10000:]})
        if entries:
            if spool:
                spool.append("logs", {"executionId": spec.execution_id, "entries": entries})
            try:
                self.client.send_logs(spec.execution_id, entries, lease, spec.agent_id)
                if spool:
                    spool.clear("logs")
            except TypeError:
                self.client.send_logs(spec.execution_id, entries)
            except Exception:
                pass
        result = None
        error_code = None
        if process.returncode == 0 and output_file.exists():
            try:
                result = json.loads(output_file.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                error_code = "RESULT_SCHEMA_INVALID"
            else:
                if not validate_result_schema(result, spec.result_schema):
                    error_code = "RESULT_SCHEMA_INVALID"
        elif process.returncode == 0:
            error_code = "OUTPUT_FILE_MISSING"
        else:
            error_code = "PROCESS_EXIT_NONZERO"
        if renew_failed.is_set():
            error_code = "LEASE_RENEW_FAILED"
        payload_status = "CANCELLED" if (spec.cancel_file and spec.cancel_file.exists()) or cancel_requested.is_set() else ("SUCCEEDED" if process.returncode == 0 and error_code is None else "FAILED")
        payload = {"status": payload_status, "exitCode": process.returncode, "output": result, "errorCode": error_code}
        if spool:
            spool.append("complete", {"executionId": spec.execution_id, "lease": lease, "payload": payload})
        try:
            self.client.complete(spec.execution_id, lease, payload, spec.agent_id)
            if spool:
                spool.clear("complete")
        except TypeError:
            self.client.complete(spec.execution_id, lease, payload)
        except Exception:
            pass
        return payload


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
