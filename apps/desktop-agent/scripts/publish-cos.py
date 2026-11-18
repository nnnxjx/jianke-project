#!/usr/bin/env python3
"""Publish the Tauri Windows installers to the shared RPA artifact prefix."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import tomllib


REPO_ROOT = Path(__file__).resolve().parents[3]
API_ROOT = REPO_ROOT / "apps" / "api"
sys.path.insert(0, str(API_ROOT))

from app.nacos import NacosBootstrapSettings, NacosSettingsClient  # noqa: E402
from app.config import Settings  # noqa: E402
from app.rpa_platform.storage import CosObjectKeyBuilder, CosObjectStorage  # noqa: E402


def read_version() -> str:
    cargo = REPO_ROOT / "apps" / "desktop-agent" / "src-tauri" / "Cargo.toml"
    with cargo.open("rb") as stream:
        return tomllib.load(stream)["package"]["version"]


def load_settings() -> Settings:
    source = os.getenv("RPA_CONFIG_SOURCE", "nacos").lower()
    if source == "nacos":
        return NacosSettingsClient(NacosBootstrapSettings.from_env_or_defaults()).fetch_settings()
    if source in {"env", "test"}:
        return Settings.from_env()
    raise ValueError(f"UNSUPPORTED_CONFIG_SOURCE:{source}")


def installer_for(bundle_dir: Path, package_format: str) -> Path:
    folder = bundle_dir / ("nsis" if package_format == "nsis" else "msi")
    suffix = ".exe" if package_format == "nsis" else ".msi"
    candidates = sorted(path for path in folder.glob(f"*{suffix}") if path.is_file())
    if len(candidates) != 1:
        raise ValueError(f"EXPECTED_ONE_{package_format.upper()}_INSTALLER:{folder}")
    return candidates[0]


def publish(bundle_dir: Path, version: str, formats: tuple[str, ...] = ("nsis", "msi")) -> dict:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?", version):
        raise ValueError("DESKTOP_AGENT_VERSION_INVALID")
    if not formats or len(set(formats)) != len(formats) or any(item not in {"nsis", "msi"} for item in formats):
        raise ValueError("DESKTOP_AGENT_FORMATS_INVALID")
    settings = load_settings()
    if settings.storage_provider.lower() != "cos":
        raise ValueError("DESKTOP_AGENT_PUBLISH_REQUIRES_COS")
    if settings.storage_secret_id.startswith("MOCK_") or settings.storage_secret_key.startswith("MOCK_"):
        raise ValueError("DESKTOP_AGENT_PUBLISH_REQUIRES_REAL_COS_CREDENTIALS")

    storage = CosObjectStorage(
        secret_id=settings.storage_secret_id,
        secret_key=settings.storage_secret_key,
        region=settings.storage_region,
        bucket=settings.storage_bucket,
        endpoint=settings.storage_endpoint,
    )
    keys = CosObjectKeyBuilder(settings.storage_artifact_prefix, settings.storage_execution_prefix)
    packages = {}
    for package_format in formats:
        path = installer_for(bundle_dir, package_format)
        content = path.read_bytes()
        if not content:
            raise ValueError(f"DESKTOP_AGENT_PACKAGE_EMPTY:{path.name}")
        digest = hashlib.sha256(content).hexdigest()
        object_key = keys.desktop_agent_package_key(version=version, sha256=digest, filename=path.name)
        storage.put(object_key, content)
        packages[package_format] = {
            "fileName": path.name,
            "objectKey": object_key,
            "sha256": digest,
            "sizeBytes": len(content),
            "contentType": "application/vnd.microsoft.portable-executable" if package_format == "nsis" else "application/x-msi",
        }

    manifest = {
        "version": version,
        "publishedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "packages": packages,
    }
    storage.put(keys.desktop_agent_latest_key(), json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return {
        "version": version,
        "artifactPrefix": keys.desktop_agent_prefix(),
        "manifestKey": keys.desktop_agent_latest_key(),
        "packages": {fmt: {key: value for key, value in item.items() if key != "objectKey"} for fmt, item in packages.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload Tauri NSIS/MSI installers to the shared RPA COS artifact prefix")
    parser.add_argument("--version", default=read_version(), help="Release version (defaults to src-tauri/Cargo.toml)")
    parser.add_argument("--bundle-dir", type=Path, default=REPO_ROOT / "apps" / "desktop-agent" / "src-tauri" / "target" / "release" / "bundle")
    parser.add_argument("--formats", nargs="+", choices=("nsis", "msi"), default=("nsis", "msi"), help="Installer formats to publish (defaults to both)")
    args = parser.parse_args()
    try:
        result = publish(args.bundle_dir, args.version, tuple(args.formats))
    except Exception as exc:
        parser.exit(2, f"Desktop Agent COS publish failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
