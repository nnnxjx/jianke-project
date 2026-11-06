from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile


@dataclass(frozen=True)
class EnvironmentSpec:
    process_id: str
    version_id: str
    python_version: str
    lock_hash: str
    artifact_hash: str


class EnvironmentManager:
    """Reference behavior for the Tauri agent's version-isolated venv manager."""

    def __init__(self, root: str | Path, uv: str | Path = "uv", runner=subprocess.run) -> None:
        self.root = Path(root)
        self.uv = str(uv)
        self.runner = runner

    def paths(self, spec: EnvironmentSpec) -> tuple[Path, Path]:
        base = self.root / "processes" / spec.process_id / spec.version_id
        return base / "package", base / "venv"

    def prepare(self, spec: EnvironmentSpec, package_dir: str | Path | None = None) -> tuple[Path, bool]:
        package, venv = self.paths(spec)
        state_path = venv.parent / "state.json"
        if state_path.exists() and venv.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            reusable = state.get("lockHash") == spec.lock_hash and state.get("artifactHash") == spec.artifact_hash
            if reusable:
                return venv, True
        package.mkdir(parents=True, exist_ok=True)
        lockfile = Path(package_dir or package) / "requirements.lock"
        if not lockfile.is_file():
            raise RuntimeError("ENVIRONMENT_LOCKFILE_MISSING")
        staging = venv.parent / (".venv.tmp-" + next(tempfile._get_candidate_names()))
        try:
            self.runner([self.uv, "venv", "--python", spec.python_version, str(staging)], check=True, capture_output=True, text=True)
            python = staging / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            self.runner(
                [self.uv, "pip", "sync", "--allow-empty-requirements", "--python", str(python), str(lockfile)],
                check=True,
                capture_output=True,
                text=True,
                cwd=str(lockfile.parent),
            )
            if venv.exists():
                shutil.rmtree(venv)
            staging.replace(venv)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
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

    @staticmethod
    def python_path(venv: str | Path) -> Path:
        path = Path(venv)
        return path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
