from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import queue
import time
from typing import Protocol

from env_manager import EnvironmentManager, EnvironmentSpec
from browser_manager import BrowserManager
from artifact_manager import download_and_extract
from spool import DurableLogQueue
from log_pipeline import append_output_line
from input_file_manager import materialize_input_files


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
    result_enabled: bool = False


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
    if expected == "boolean" and not isinstance(value, bool):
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
    """Single-execution runtime invoked by the future UI-less local service."""

    def __init__(self, client: AgentClient, env_manager: EnvironmentManager, browser_manager: BrowserManager | None = None):
        self.client = client
        self.env_manager = env_manager
        self.browser_manager = browser_manager

    def run_once(self, spec: RunSpec) -> dict | None:
        claimed = self.client.claim(spec.agent_id)
        if claimed is None:
            return None
        return self.run_claimed(claimed, spec)

    def run_claimed(self, claimed: dict, spec: RunSpec) -> dict:
        execution = claimed["execution"]
        lease = claimed["lease"]
        if execution["id"] != spec.execution_id:
            raise ValueError("CLAIMED_EXECUTION_MISMATCH")
        log_root = Path(spec.spool_root) if spec.spool_root else spec.work_root / '.spool'
        log_queue = DurableLogQueue(log_root / 'logs.sqlite3')
        log_queue.register_lease(spec.execution_id, spec.agent_id, lease)
        try:
            environment_spec = EnvironmentSpec(spec.process_id, spec.version_id, spec.python_version, spec.lock_hash, spec.artifact_hash)
            package_dir, _ = self.env_manager.paths(environment_spec)
            package_dir.mkdir(parents=True, exist_ok=True)
            artifact = claimed.get("artifact") or {}
            download = getattr(self.client, "download", None)
            if callable(download) and artifact.get("downloadUrl") and not any(package_dir.iterdir()):
                download_and_extract(download, artifact["downloadUrl"], artifact.get("sha256", spec.artifact_hash), package_dir)
            if not (package_dir / "requirements.lock").exists() and spec.entrypoint and Path(spec.entrypoint).is_absolute():
                (package_dir / "requirements.lock").write_text("", encoding="utf-8")
            venv, _ = self.env_manager.prepare(environment_spec, package_dir)
            manifest = claimed.get("manifest") or {}
            manifest_entrypoint = (manifest.get("runtime") or {}).get("entrypoint") if isinstance(manifest, dict) else None
            entrypoint = manifest_entrypoint or spec.entrypoint
            if not entrypoint:
                raise ValueError("MANIFEST_ENTRYPOINT_MISSING")
            work = spec.work_root / spec.execution_id
            work.mkdir(parents=True, exist_ok=True)
            input_file = work / "input.json"
            output_file = work / "output.json"
        except Exception as exc:
            raw_code = str(exc)
            error_code = raw_code if raw_code and raw_code.replace('_', '').isalnum() and raw_code.upper() == raw_code else 'AGENT_PREPARATION_FAILED'
            event = {'eventId': uuid4().hex, 'eventTime': datetime.now(timezone.utc).isoformat(),
                     'logSource': 'PLATFORM', 'level': 'ERROR', 'event': 'environment.prepare_failed',
                     'message': '流程包下载或运行环境准备失败', 'fields': {'errorCode': error_code}}
            try:
                log_queue.append(spec.execution_id, event)
            except Exception:
                pass
            try:
                queued = log_queue.pending(spec.execution_id, 100)
                if queued:
                    try:
                        response = self.client.send_logs(spec.execution_id, queued, lease, spec.agent_id)
                    except TypeError:
                        response = self.client.send_logs(spec.execution_id, queued)
                    acknowledged = response.get('acknowledgedEventIds') if isinstance(response, dict) else [item['eventId'] for item in queued]
                    log_queue.acknowledge(spec.execution_id, acknowledged or [])
            except Exception:
                pass
            payload = {'status': 'FAILED', 'exitCode': -1, 'output': None,
                       'errorCode': error_code, 'errorMessage': raw_code[:2000]}
            return self._finish_execution(log_queue, spec, lease, payload)
        environment = {**dict(__import__("os").environ), "RPA_INPUT_FILE": str(input_file), "RPA_OUTPUT_FILE": str(output_file), "RPA_EXECUTION_ID": spec.execution_id, "RPA_EXECUTION_SOURCE": "platform", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        browser_session = None
        process = None
        stop_renew = threading.Event()
        renew_failed = threading.Event()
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

        check_cancel = getattr(self.client, "cancel_requested", None)

        def cancel_poll_loop() -> None:
            while not stop_renew.wait(min(spec.renew_interval_seconds, 5.0)):
                try:
                    if callable(check_cancel):
                        requested = check_cancel(spec.execution_id, spec.agent_id, lease)
                    else:
                        get_execution = getattr(self.client, 'get_execution', None)
                        requested = callable(get_execution) and get_execution(spec.execution_id).get('cancelRequested', False)
                    if requested:
                        cancel_requested.set()
                        return
                except Exception:
                    continue

        cancel_thread = threading.Thread(target=cancel_poll_loop, name=f"cancel-{spec.execution_id}", daemon=True)
        try:
            renew_thread.start()
            cancel_thread.start()
            try:
                parameters = materialize_input_files(self.client, claimed, spec, work)
                input_file.write_text(json.dumps(parameters, ensure_ascii=False), encoding='utf-8')
            except Exception as exc:
                code = str(exc) if str(exc).startswith('INPUT_FILE_') else 'INPUT_FILE_PREPARE_FAILED'
                log_queue.append(spec.execution_id, {'eventId': uuid4().hex, 'eventTime': datetime.now(timezone.utc).isoformat(), 'logSource': 'PLATFORM', 'level': 'ERROR', 'event': 'input_file.prepare_failed', 'message': '输入文件准备失败', 'fields': {'errorCode': code}})
                try:
                    queued = log_queue.pending(spec.execution_id)
                    acknowledged = self.client.send_logs(spec.execution_id, queued, lease, spec.agent_id)
                    log_queue.acknowledge(spec.execution_id, acknowledged.get('acknowledgedEventIds', []) if isinstance(acknowledged, dict) else [item['eventId'] for item in queued])
                except Exception:
                    pass
                try:
                    self.client.complete(spec.execution_id, lease,
                        {'status': 'FAILED', 'exitCode': -1, 'output': None, 'errorCode': code}, spec.agent_id)
                except TypeError:
                    self.client.complete(spec.execution_id, lease,
                        {'status': 'FAILED', 'exitCode': -1, 'output': None, 'errorCode': code})
                return {'status': 'FAILED', 'exitCode': -1, 'output': None, 'errorCode': code}
            if cancel_requested.is_set():
                payload = {'status': 'CANCELLED', 'exitCode': -1, 'output': None, 'errorCode': None}
                return self._finish_execution(log_queue, spec, lease, payload)
            if spec.browser and self.browser_manager:
                browser_session = self.browser_manager.start_cdp(
                    str(spec.browser.get("type", "chrome")), work,
                    headless=bool(spec.browser.get("headless", False)),
                    profile_mode=str(spec.browser.get("profileMode", "ephemeral")),
                    profile_name=spec.browser.get("profileName"),
                )
                environment["RPA_BROWSER_SPEC_FILE"] = str(browser_session.spec_file)
            if callable(check_cancel):
                try:
                    cancel_requested.set() if check_cancel(spec.execution_id, spec.agent_id, lease) else None
                except Exception:
                    pass
            if cancel_requested.is_set():
                payload = {'status': 'CANCELLED', 'exitCode': -1, 'output': None, 'errorCode': None}
                return self._finish_execution(log_queue, spec, lease, payload)
            if callable(check_cancel):
                try:
                    if check_cancel(spec.execution_id, spec.agent_id, lease):
                        payload = {'status': 'CANCELLED', 'exitCode': -1, 'output': None, 'errorCode': None}
                        return self._finish_execution(log_queue, spec, lease, payload)
                except Exception:
                    pass
            command = [str(self.env_manager.python_path(venv)), '-u', str(package_dir / entrypoint) if not Path(entrypoint).is_absolute() else entrypoint]
            environment['PYTHONUNBUFFERED'] = '1'
            process = subprocess.Popen(command, cwd=str(work), env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', bufsize=1)
            report("RUNNING")
            output_queue: queue.Queue = queue.Queue()
            def drain(stream, channel):
                try:
                    for line in iter(stream.readline, ''):
                        output_queue.put((channel, line))
                finally:
                    output_queue.put((channel, None))
            readers = [threading.Thread(target=drain, args=(process.stdout, 'stdout'), daemon=True), threading.Thread(target=drain, args=(process.stderr, 'stderr'), daemon=True)]
            for reader in readers: reader.start()
            ended_streams = set()
            pending = []
            log_error = None
            last_send = time.monotonic()
            def flush_logs():
                nonlocal pending, last_send, log_error
                if pending:
                    try:
                        for entry in pending:
                            log_queue.append(spec.execution_id, entry)
                    except Exception as exc:
                        log_error = str(exc) if str(exc).startswith('LOG_SPOOL_') else 'LOG_SPOOL_WRITE_FAILED'
                        pending = []
                        raise
                    pending = []
                queued = log_queue.pending(spec.execution_id, 100)
                if queued:
                    try:
                        result = self.client.send_logs(spec.execution_id, queued, lease, spec.agent_id)
                    except TypeError:
                        self.client.send_logs(spec.execution_id, queued)
                        result = None
                    acknowledged = result.get('acknowledgedEventIds') if isinstance(result, dict) else [item['eventId'] for item in queued]
                    log_queue.acknowledge(spec.execution_id, acknowledged or [])
                last_send = time.monotonic()
            while True:
                if (spec.cancel_file and spec.cancel_file.exists() or cancel_requested.is_set()) and process.poll() is None:
                    process.terminate()
                if log_error and process.poll() is None:
                    process.terminate()
                if renew_failed.is_set() and process.poll() is None:
                    process.terminate()
                try:
                    channel, line = output_queue.get(timeout=0.1)
                    if line is None:
                        ended_streams.add(channel)
                    elif not log_error:
                        append_output_line(pending, line, channel)
                except queue.Empty:
                    pass
                if len(pending) >= 25 or time.monotonic() - last_send >= 0.5:
                    try: flush_logs()
                    except Exception: pass
                if process.poll() is not None and len(ended_streams) == 2 and output_queue.empty():
                    if pending:
                        try: flush_logs()
                        except Exception: pass
                    for reader in readers: reader.join(timeout=1)
                    break
        except Exception as exc:
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=5)
                except Exception:
                    try: process.kill()
                    except Exception: pass
            raw_code = str(exc)
            error_code = raw_code if raw_code and raw_code.replace('_', '').isalnum() and raw_code.upper() == raw_code else 'AGENT_EXECUTION_START_FAILED'
            try:
                log_queue.append(spec.execution_id, {'eventId': uuid4().hex, 'eventTime': datetime.now(timezone.utc).isoformat(),
                    'logSource': 'PLATFORM', 'level': 'ERROR', 'event': 'execution.agent_failed',
                    'message': 'Agent 准备或启动流程失败', 'fields': {'errorCode': error_code}})
            except Exception:
                pass
            return self._finish_execution(log_queue, spec, lease,
                {'status': 'FAILED', 'exitCode': -1, 'output': None, 'errorCode': error_code, 'errorMessage': raw_code[:2000]})
        finally:
            stop_renew.set()
            if renew_thread.ident is not None:
                renew_thread.join(timeout=1)
            if cancel_thread.ident is not None:
                cancel_thread.join(timeout=1)
            if browser_session:
                browser_session.close()
        try:
            remaining = log_queue.pending(spec.execution_id)
            if remaining:
                try:
                    result = self.client.send_logs(spec.execution_id, remaining, lease, spec.agent_id)
                except TypeError:
                    self.client.send_logs(spec.execution_id, remaining)
                    result = None
                acknowledged = result.get('acknowledgedEventIds') if isinstance(result, dict) else [item['eventId'] for item in remaining]
                log_queue.acknowledge(spec.execution_id, acknowledged or [])
        except Exception:
            pass
        result = None
        error_code = log_error if 'log_error' in locals() else None
        result_invalid = False
        if spec.result_enabled and output_file.exists():
            try:
                def reject_nonfinite(value):
                    raise ValueError('non-finite JSON value')
                result = json.loads(output_file.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
            except (OSError, UnicodeDecodeError, ValueError):
                result_invalid = True
            else:
                if not isinstance(result, dict) or not validate_result_schema(result, spec.result_schema):
                    result_invalid = True
                    result = None
        elif spec.result_enabled and process.returncode == 0:
            error_code = error_code or "OUTPUT_FILE_MISSING"
        cancelled = (spec.cancel_file and spec.cancel_file.exists()) or cancel_requested.is_set()
        if cancelled:
            payload_status = "CANCELLED"
            result = None
        elif renew_failed.is_set():
            payload_status = "FAILED"
            error_code = "LEASE_RENEW_FAILED"
            result = None
        elif log_error:
            payload_status = "FAILED"
            error_code = log_error
            result = None
        elif process.returncode != 0:
            payload_status = "FAILED"
            error_code = "PROCESS_EXIT_NONZERO"
            if result_invalid:
                result = None
        elif result_invalid:
            payload_status = "FAILED"
            error_code = "RESULT_SCHEMA_INVALID"
        elif error_code:
            payload_status = "FAILED"
        else:
            payload_status = "SUCCEEDED"
        payload = {"status": payload_status, "exitCode": process.returncode, "output": result, "errorCode": error_code}
        return self._finish_execution(log_queue, spec, lease, payload)

    def _finish_execution(self, log_queue, spec, lease, payload):
        log_queue.save_completion(spec.execution_id, spec.agent_id, lease, payload)
        try:
            self.client.complete(spec.execution_id, lease, payload, spec.agent_id)
            log_queue.acknowledge_completion(spec.execution_id)
        except TypeError:
            self.client.complete(spec.execution_id, lease, payload)
            log_queue.acknowledge_completion(spec.execution_id)
        except Exception:
            pass
        return payload


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
