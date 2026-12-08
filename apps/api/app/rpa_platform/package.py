from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import PurePosixPath
from zipfile import ZipFile, ZipInfo

import yaml

from .output_policy import result_enabled
from .parameters import validate_parameter_schema


MAX_PACKAGE_BYTES = 200 * 1024 * 1024
MAX_FILES = 2000


@dataclass(frozen=True)
class ValidatedPackage:
    content: bytes
    sha256: str
    size: int
    manifest: dict
    parameter_schema: dict
    result_schema: dict | None
    entrypoint: str


def _safe_name(info: ZipInfo) -> str:
    name = info.filename.replace("\\", "/")
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts:
        raise ValueError("PACKAGE_PATH_INVALID")
    if info.is_dir() or name.endswith("/"):
        return name
    # Unix mode bits identify symlinks in ZIP metadata.
    if ((info.external_attr >> 16) & 0o170000) == 0o120000:
        raise ValueError("PACKAGE_SYMLINK_FORBIDDEN")
    return name


def validate_package(raw: bytes, *, expected_code: str | None = None, expected_version: str | None = None) -> ValidatedPackage:
    if not raw or len(raw) > MAX_PACKAGE_BYTES:
        raise ValueError("PACKAGE_SIZE_INVALID")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        archive = ZipFile(io.BytesIO(raw))
        infos = archive.infolist()
        if len(infos) > MAX_FILES:
            raise ValueError("PACKAGE_FILE_COUNT_EXCEEDED")
        names = [_safe_name(info) for info in infos]
        files = {name for name in names if name and not name.endswith("/")}
        if names.count("rpa.yaml") != 1:
            raise ValueError("MANIFEST_REQUIRED")
        manifest = yaml.safe_load(archive.read("rpa.yaml"))
        if not isinstance(manifest, dict):
            raise ValueError("MANIFEST_INVALID")
        if not str(manifest.get("code", "")).strip() or not str(manifest.get("version", "")).strip():
            raise ValueError("MANIFEST_IDENTITY_REQUIRED")
        if expected_code is not None and str(manifest.get("code", "")) != expected_code:
            raise ValueError("MANIFEST_IDENTITY_MISMATCH")
        if expected_version is not None and str(manifest.get("version", "")) != expected_version:
            raise ValueError("MANIFEST_IDENTITY_MISMATCH")
        runtime = manifest.get("runtime")
        if not isinstance(runtime, dict):
            raise ValueError("MANIFEST_RUNTIME_REQUIRED")
        entrypoint = str(runtime.get("entrypoint", ""))
        lockfile = str(runtime.get("lockfile", ""))
        if not entrypoint or entrypoint not in files or not lockfile or lockfile not in files:
            raise ValueError("PACKAGE_RUNTIME_FILE_MISSING")
        result_schema = None
        if result_enabled(manifest):
            outputs = manifest['outputs']
            result_path = str(outputs.get("resultSchema", "schemas/result.json"))
            if result_path not in files:
                raise ValueError("RESULT_SCHEMA_REQUIRED")
            try:
                result_schema = json.loads(archive.read(result_path).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("RESULT_SCHEMA_INVALID") from exc
            if not isinstance(result_schema, dict):
                raise ValueError("RESULT_SCHEMA_INVALID")
        parameters = manifest.get("parameters", {"type": "object"})
        if not isinstance(parameters, dict):
            raise ValueError("PARAMETER_SCHEMA_INVALID")
        validate_parameter_schema(parameters)
        browser = manifest.get('browser', {})
        if not isinstance(browser, dict):
            raise ValueError('MANAGED_PROFILE_MANIFEST_INVALID')
        if 'managedProfileSupported' in browser:
            enabled = browser['managedProfileSupported']
            kinds = browser.get('supportedTypes')
            context = manifest.get('shopContext')
            if (type(enabled) is not bool or (enabled and (
                    not isinstance(kinds, list) or not kinds or any(k not in ('chrome','sincerely') for k in kinds)
                    or not isinstance(context,dict) or not isinstance(context.get('platformCode'),str)
                    or not context['platformCode'].strip() or len(context['platformCode'])>32))):
                raise ValueError('MANAGED_PROFILE_MANIFEST_INVALID')
        return ValidatedPackage(raw, digest, len(raw), manifest, parameters, result_schema, entrypoint)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PACKAGE_ZIP_INVALID") from exc
