from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


def _prefix(value: str) -> str:
    value = (value or "").strip().strip("/")
    return f"{value}/" if value else ""


@dataclass(frozen=True)
class CosObjectKeyBuilder:
    artifact_prefix: str = "artifacts/"
    execution_prefix: str = "executions/"

    def artifact_key(self, *, process_id: str, version: str, sha256: str, filename: str = "package.zip", upload_id: str | None = None) -> str:
        directory = f"{_prefix(self.artifact_prefix)}{process_id}/{version}/{sha256}/"
        return f"{directory}{upload_id}/{filename}" if upload_id else f"{directory}{filename}"

    def execution_key(self, *, execution_id: str, artifact_type: str, filename: str) -> str:
        return f"{_prefix(self.execution_prefix)}{execution_id}/{artifact_type}/{filename}"

    def desktop_agent_prefix(self) -> str:
        return f"{_prefix(self.artifact_prefix)}desktop-agent/"

    def desktop_agent_package_key(self, *, version: str, sha256: str, filename: str) -> str:
        name = Path(filename.replace("\\", "/")).name
        return f"{self.desktop_agent_prefix()}{version}/{sha256}/{name}"

    def desktop_agent_latest_key(self) -> str:
        return f"{self.desktop_agent_prefix()}latest.json"

    def android_otp_prefix(self) -> str:
        return f"{_prefix(self.artifact_prefix)}android-otp/"

    def android_otp_package_key(self, *, version: str, sha256: str, filename: str) -> str:
        name = Path(filename.replace("\\", "/")).name
        return f"{self.android_otp_prefix()}{version}/{sha256}/{name}"

    def android_otp_latest_key(self) -> str:
        return f"{self.android_otp_prefix()}latest.json"


class ObjectStorage:
    """Small storage boundary; local filesystem is used for MVP tests/dev."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or ".rpa-objects")

    def put(self, key: str, content: bytes) -> str:
        target = self.root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return key

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def delete(self, key: str) -> None:
        target = self.root / key
        if target.exists():
            target.unlink()


class CosObjectStorage:
    """Tencent COS adapter. The SDK is imported lazily so local tests stay filesystem-only."""

    def __init__(self, *, secret_id: str, secret_key: str, region: str, bucket: str, endpoint: str | None = None):
        try:
            from qcloud_cos import CosConfig, CosS3Client
        except ImportError as exc:  # pragma: no cover - exercised only in deployed COS runtime
            raise RuntimeError("COS_SDK_NOT_INSTALLED") from exc
        self.bucket = bucket
        config_args = _cos_endpoint_config(endpoint, bucket)
        config = CosConfig(
            Region=region,
            SecretId=secret_id,
            SecretKey=secret_key,
            **config_args,
        )
        self.client = CosS3Client(config)

    def put(self, key: str, content: bytes) -> str:
        self.client.put_object(Bucket=self.bucket, Body=content, Key=key)
        return key

    def get(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        return response['Body'].get_raw_stream().read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


def _cos_endpoint_config(endpoint: str | None, bucket: str) -> dict[str, str]:
    """Map a Nacos COS endpoint URL to the qcloud SDK endpoint fields."""
    value = (endpoint or "").strip().rstrip("/")
    if not value:
        return {}
    parsed = urlsplit(value if "://" in value else f"https://{value}")
    if not parsed.hostname:
        raise ValueError("COS_ENDPOINT_INVALID")
    hostname = parsed.hostname.lower()
    is_bucket_domain = hostname.startswith(f"{bucket.lower()}.")
    is_cos_service_domain = hostname.startswith("cos.") and hostname.endswith((".myqcloud.com", ".tencentcos.cn"))
    endpoint_field = "Endpoint" if is_cos_service_domain and not is_bucket_domain else "Domain"
    result = {endpoint_field: parsed.netloc}
    if parsed.scheme:
        result["Scheme"] = parsed.scheme
    return result
