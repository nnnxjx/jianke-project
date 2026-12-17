"""Local service process primitives shared by the UI-less agent runtime."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Protocol

from credential_store import AgentCredentials, CredentialStore


class InstanceAlreadyRunning(RuntimeError):
    """Raised when another local service process owns the instance lock."""


class BindClient(Protocol):
    def bind(self, **payload) -> dict: ...


def bind_machine(client: BindClient, store: CredentialStore, *, base_url: str, code: str, name: str, fingerprint: str, agent_version: str = "0.1.0", capabilities: dict | None = None, browsers: dict | None = None) -> dict:
    response = client.bind(code=code, name=name, fingerprint=fingerprint, agent_version=agent_version, capabilities=capabilities or {}, browsers=browsers or {})
    agent_id, token = response.get('agentId'), response.get('token')
    if not isinstance(agent_id, str) or not agent_id or not isinstance(token, str) or not token:
        raise RuntimeError('AGENT_BIND_RESPONSE_INVALID')
    server_name = response.get("name")
    bound_name = server_name if isinstance(server_name, str) and server_name else name
    store.save(AgentCredentials(base_url=base_url, agent_id=agent_id, token=token, name=bound_name, fingerprint=fingerprint))
    return {'agentId': agent_id, 'name': bound_name, 'bound': True}


@dataclass(frozen=True)
class AgentServicePaths:
    root: Path

    @classmethod
    def default(cls) -> "AgentServicePaths":
        override = os.environ.get("RPA_AGENT_HOME")
        if override:
            return cls(Path(override).expanduser())
        if os.name == "nt":
            base = os.environ.get("LOCALAPPDATA")
            if not base:
                raise RuntimeError("AGENT_USER_DATA_DIRECTORY_UNAVAILABLE")
            return cls(Path(base) / "RpaAgent")
        return cls(Path.home() / ".rpa-agent")

    @classmethod
    def from_root(cls, root: str | Path) -> "AgentServicePaths":
        return cls(Path(root).expanduser())

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def spool(self) -> Path:
        return self.root / "spool"

    @property
    def journal(self) -> Path:
        return self.root / "journal"

    @property
    def work(self) -> Path:
        return self.root / "work"

    @property
    def packages(self) -> Path:
        return self.root / "packages"

    @property
    def envs(self) -> Path:
        return self.root / "envs"

    @property
    def lock_file(self) -> Path:
        return self.root / "agent.lock"

    def ensure(self) -> None:
        for directory in (self.root, self.config, self.logs, self.spool, self.journal, self.work, self.packages, self.envs):
            directory.mkdir(parents=True, exist_ok=True)


class SingleInstanceLock:
    """Hold an OS file lock for the process lifetime; the file itself may remain."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._handle = None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise InstanceAlreadyRunning("AGENT_ALREADY_RUNNING") from exc
            else:
                import fcntl
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise InstanceAlreadyRunning("AGENT_ALREADY_RUNNING") from exc
        except Exception:
            handle.close()
            raise
        self._handle = handle

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def __enter__(self) -> "SingleInstanceLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.release()
