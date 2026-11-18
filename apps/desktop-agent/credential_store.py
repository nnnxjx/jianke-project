"""Per-user protected persistence for the machine's center-platform token."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import ctypes
import json
import os
from pathlib import Path
import tempfile
from typing import Protocol


class DataProtector(Protocol):
    def protect(self, raw: bytes) -> bytes: ...
    def unprotect(self, raw: bytes) -> bytes: ...


class WindowsDpapiProtector:
    """Protect data for the current Windows user using DPAPI."""

    def __init__(self):
        if os.name != 'nt':
            raise RuntimeError('CREDENTIAL_PROTECTION_UNAVAILABLE')

    class _Blob(ctypes.Structure):
        _fields_ = [('cbData', ctypes.c_ulong), ('pbData', ctypes.POINTER(ctypes.c_byte))]

    def _transform(self, raw: bytes, *, encrypt: bool) -> bytes:
        buffer = ctypes.create_string_buffer(raw)
        source = self._Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
        target = self._Blob()
        crypt = ctypes.windll.crypt32
        if encrypt:
            ok = crypt.CryptProtectData(ctypes.byref(source), 'RPA Agent credentials', None, None, None, 1, ctypes.byref(target))
        else:
            ok = crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
        if not ok:
            raise OSError(ctypes.get_last_error(), 'DPAPI credential operation failed')
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(target.pbData)

    def protect(self, raw: bytes) -> bytes:
        return self._transform(raw, encrypt=True)

    def unprotect(self, raw: bytes) -> bytes:
        return self._transform(raw, encrypt=False)


@dataclass(frozen=True)
class AgentCredentials:
    base_url: str
    agent_id: str
    token: str
    name: str
    fingerprint: str


class CredentialStore:
    def __init__(self, path: str | Path, protector: DataProtector | None = None):
        self.path = Path(path)
        self.protector = protector or WindowsDpapiProtector()

    def save(self, credentials: AgentCredentials) -> None:
        raw = json.dumps(asdict(credentials), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        protected = self.protector.protect(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix='.credentials-', delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(protected)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            if os.name != 'nt':
                self.path.chmod(0o600)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

    def load(self) -> AgentCredentials | None:
        if not self.path.exists():
            return None
        try:
            raw = self.protector.unprotect(self.path.read_bytes())
            data = json.loads(raw.decode('utf-8'))
            return AgentCredentials(**data)
        except Exception as exc:
            raise RuntimeError('CREDENTIAL_STORE_INVALID') from exc

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
