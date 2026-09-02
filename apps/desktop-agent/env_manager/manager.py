from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class EnvironmentSpec:
    process_id: str
    version_id: str
    python_version: str
    lock_hash: str
    artifact_hash: str


class EnvironmentManager:
    """Reference behavior for the Tauri agent's version-isolated venv manager."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def paths(self, spec: EnvironmentSpec) -> tuple[Path, Path]:
        base = self.root / "processes" / spec.process_id / spec.version_id
        return base / "package", base / "venv"

    def prepare(self, spec: EnvironmentSpec) -> tuple[Path, bool]:
        package, venv = self.paths(spec)
        state_path = venv.parent / "state.json"
        if state_path.exists() and venv.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            reusable = state.get("lockHash") == spec.lock_hash and state.get("artifactHash") == spec.artifact_hash
            if reusable:
                return venv, True
        package.mkdir(parents=True, exist_ok=True)
        venv.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(
                {
                    "pythonVersion": spec.python_version,
                    "lockHash": spec.lock_hash,
                    "artifactHash": spec.artifact_hash,
                    "status": "READY",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return venv, False
