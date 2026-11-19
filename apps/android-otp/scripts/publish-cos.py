#!/usr/bin/env python3
"""Publish the Android OTP APK to the shared RPA artifact prefix."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import sys


REPO_ROOT = Path(__file__).resolve().parents[3]
API_ROOT = REPO_ROOT / "apps" / "api"
sys.path.insert(0, str(API_ROOT))

from app.nacos import NacosBootstrapSettings, NacosSettingsClient  # noqa: E402
from app.config import Settings  # noqa: E402
from app.rpa_platform.storage import CosObjectKeyBuilder, CosObjectStorage  # noqa: E402


def read_version() -> str:
    build_file = REPO_ROOT / "apps" / "android-otp" / "app" / "build.gradle"
    text = build_file.read_text(encoding="utf-8")
    match = re.search(r"versionName\s+['\"]([^'\"]+)['\"]", text)
    if not match:
        raise ValueError("ANDROID_OTP_VERSION_NOT_FOUND")
    return match.group(1)


def load_settings() -> Settings:
    source = os.getenv("RPA_CONFIG_SOURCE", "nacos").lower()
    if source == "nacos":
        return NacosSettingsClient(NacosBootstrapSettings.from_env_or_defaults()).fetch_settings()
    if source in {"env", "test"}:
        return Settings.from_env()
    raise ValueError(f"UNSUPPORTED_CONFIG_SOURCE:{source}")


def publish(apk: Path, version: str) -> dict:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?", version):
        raise ValueError("ANDROID_OTP_VERSION_INVALID")
    if apk.suffix.lower() != ".apk" or not apk.is_file():
        raise ValueError("ANDROID_OTP_APK_REQUIRED")
    content = apk.read_bytes()
    if not content:
        raise ValueError("ANDROID_OTP_APK_EMPTY")
    settings = load_settings()
    if settings.storage_provider.lower() != "cos":
        raise ValueError("ANDROID_OTP_PUBLISH_REQUIRES_COS")
    if settings.storage_secret_id.startswith("MOCK_") or settings.storage_secret_key.startswith("MOCK_"):
        raise ValueError("ANDROID_OTP_PUBLISH_REQUIRES_REAL_COS_CREDENTIALS")

    storage = CosObjectStorage(
        secret_id=settings.storage_secret_id,
        secret_key=settings.storage_secret_key,
        region=settings.storage_region,
        bucket=settings.storage_bucket,
        endpoint=settings.storage_endpoint,
    )
    keys = CosObjectKeyBuilder(settings.storage_artifact_prefix, settings.storage_execution_prefix)
    digest = hashlib.sha256(content).hexdigest()
    filename = apk.name
    object_key = keys.android_otp_package_key(version=version, sha256=digest, filename=filename)
    storage.put(object_key, content)
    manifest = {
        "version": version,
        "publishedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "package": {
            "fileName": filename,
            "objectKey": object_key,
            "sha256": digest,
            "sizeBytes": len(content),
            "contentType": "application/vnd.android.package-archive",
        },
    }
    manifest_key = keys.android_otp_latest_key()
    storage.put(manifest_key, json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return {
        "version": version,
        "artifactPrefix": keys.android_otp_prefix(),
        "manifestKey": manifest_key,
        "package": {key: value for key, value in manifest["package"].items() if key != "objectKey"},
    }


def main() -> int:
    default_apk = REPO_ROOT / "apps" / "android-otp" / "app" / "build" / "outputs" / "apk" / "debug" / f"jk-message-{read_version()}.apk"
    parser = argparse.ArgumentParser(description="Upload the Android OTP APK to the shared RPA COS artifact prefix")
    parser.add_argument("--apk", type=Path, default=default_apk, help="APK to publish (defaults to the Android debug build output)")
    parser.add_argument("--version", default=read_version(), help="Release version (defaults to app/build.gradle)")
    args = parser.parse_args()
    try:
        result = publish(args.apk, args.version)
    except Exception as exc:
        parser.exit(2, f"Android OTP COS publish failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
