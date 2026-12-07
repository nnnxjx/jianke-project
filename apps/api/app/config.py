from __future__ import annotations

from dataclasses import dataclass, field
import os
from urllib.parse import quote_plus


@dataclass(frozen=True)
class Settings:
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_database: str = "rpa_platform"
    mysql_user: str = "rpa"
    mysql_password: str = ""
    pool_size: int = 5
    max_overflow: int = 10
    pool_recycle_seconds: int = 1800
    storage_provider: str = "cos"
    storage_region: str = "ap-guangzhou"
    storage_bucket: str = "rpa-platform-mock"
    storage_endpoint: str = "https://cos.ap-guangzhou.myqcloud.com"
    storage_artifact_prefix: str = "artifacts/"
    storage_execution_prefix: str = "executions/"
    storage_signed_url_expire_seconds: int = 900
    storage_secret_id: str = "MOCK_SECRET_ID"
    storage_secret_key: str = "MOCK_SECRET_KEY"
    scheduler_enabled: bool = False
    scheduler_poll_seconds: int = 10
    scheduler_lease_seconds: int = 30
    shop_directory_enabled: bool = False
    shop_directory_url: str = ""
    shop_directory_username: str = field(default="", repr=False)
    shop_directory_password: str = field(default="", repr=False)
    shop_directory_timeout_seconds: float = 10
    shop_directory_cache_ttl_seconds: float = 60
    shop_credential_encryption_key: str = field(default='', repr=False)
    shop_credential_values: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            mysql_host=os.getenv("RPA_MYSQL_HOST", cls.mysql_host),
            mysql_port=int(os.getenv("RPA_MYSQL_PORT", str(cls.mysql_port))),
            mysql_database=os.getenv("RPA_MYSQL_DATABASE", cls.mysql_database),
            mysql_user=os.getenv("RPA_MYSQL_USER", cls.mysql_user),
            mysql_password=os.getenv("RPA_MYSQL_PASSWORD", cls.mysql_password),
            pool_size=int(os.getenv("RPA_DB_POOL_SIZE", str(cls.pool_size))),
            max_overflow=int(os.getenv("RPA_DB_MAX_OVERFLOW", str(cls.max_overflow))),
            pool_recycle_seconds=int(
                os.getenv("RPA_DB_POOL_RECYCLE_SECONDS", str(cls.pool_recycle_seconds))
            ),
            storage_provider=os.getenv("RPA_STORAGE_PROVIDER", cls.storage_provider),
            storage_region=os.getenv("RPA_STORAGE_REGION", cls.storage_region),
            storage_bucket=os.getenv("RPA_STORAGE_BUCKET", cls.storage_bucket),
            storage_endpoint=os.getenv("RPA_STORAGE_ENDPOINT", cls.storage_endpoint),
            storage_artifact_prefix=os.getenv("RPA_STORAGE_ARTIFACT_PREFIX", cls.storage_artifact_prefix),
            storage_execution_prefix=os.getenv("RPA_STORAGE_EXECUTION_PREFIX", cls.storage_execution_prefix),
            storage_signed_url_expire_seconds=int(os.getenv("RPA_STORAGE_SIGNED_URL_EXPIRE_SECONDS", str(cls.storage_signed_url_expire_seconds))),
            storage_secret_id=os.getenv("RPA_STORAGE_SECRET_ID", cls.storage_secret_id),
            storage_secret_key=os.getenv("RPA_STORAGE_SECRET_KEY", cls.storage_secret_key),
            scheduler_enabled=os.getenv("RPA_SCHEDULER_ENABLED", "0").lower() in {"1", "true", "yes"},
            scheduler_poll_seconds=int(os.getenv("RPA_SCHEDULER_POLL_SECONDS", str(cls.scheduler_poll_seconds))),
            scheduler_lease_seconds=int(os.getenv("RPA_SCHEDULER_LEASE_SECONDS", str(cls.scheduler_lease_seconds))),
            shop_directory_enabled=os.getenv("RPA_SHOP_DIRECTORY_ENABLED", "0").lower() in {"1", "true", "yes"},
            shop_directory_url=os.getenv("RPA_SHOP_DIRECTORY_URL", ""),
            shop_directory_username=os.getenv("RPA_SHOP_DIRECTORY_USERNAME", ""),
            shop_directory_password=os.getenv("RPA_SHOP_DIRECTORY_PASSWORD", ""),
            shop_directory_timeout_seconds=float(os.getenv("RPA_SHOP_DIRECTORY_TIMEOUT_SECONDS", "10")),
            shop_directory_cache_ttl_seconds=float(os.getenv("RPA_SHOP_DIRECTORY_CACHE_TTL_SECONDS", "60")),
            shop_credential_encryption_key=os.getenv('RPA_SHOP_CREDENTIAL_ENCRYPTION_KEY', ''),
        )

    @classmethod
    def from_mapping(cls, data: dict[str, object]) -> "Settings":
        database = data.get("database", data)
        if not isinstance(database, dict):
            raise ValueError("Nacos database configuration must be a mapping")
        shops = data.get("shop_directory", {})
        if not isinstance(shops, dict):
            raise ValueError("Nacos shop_directory configuration must be a mapping")
        enabled = shops.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("shop_directory.enabled must be a boolean")
        return cls(
            mysql_host=str(database.get("host", cls.mysql_host)),
            mysql_port=int(database.get("port", cls.mysql_port)),
            mysql_database=str(database.get("name", cls.mysql_database)),
            mysql_user=str(database.get("username", cls.mysql_user)),
            mysql_password=str(database.get("password", cls.mysql_password)),
            pool_size=int(database.get("pool_size", cls.pool_size)),
            max_overflow=int(database.get("max_overflow", cls.max_overflow)),
            pool_recycle_seconds=int(
                database.get("pool_recycle_seconds", cls.pool_recycle_seconds)
            ),
            storage_provider=str(data.get("storage", {}).get("provider", cls.storage_provider)) if isinstance(data.get("storage", {}), dict) else cls.storage_provider,
            storage_region=str(data.get("storage", {}).get("region", cls.storage_region)) if isinstance(data.get("storage", {}), dict) else cls.storage_region,
            storage_bucket=str(data.get("storage", {}).get("bucket", cls.storage_bucket)) if isinstance(data.get("storage", {}), dict) else cls.storage_bucket,
            storage_endpoint=str(data.get("storage", {}).get("endpoint", cls.storage_endpoint)) if isinstance(data.get("storage", {}), dict) else cls.storage_endpoint,
            storage_artifact_prefix=str(data.get("storage", {}).get("artifact_prefix", cls.storage_artifact_prefix)) if isinstance(data.get("storage", {}), dict) else cls.storage_artifact_prefix,
            storage_execution_prefix=str(data.get("storage", {}).get("execution_prefix", cls.storage_execution_prefix)) if isinstance(data.get("storage", {}), dict) else cls.storage_execution_prefix,
            storage_signed_url_expire_seconds=int(data.get("storage", {}).get("signed_url_expire_seconds", cls.storage_signed_url_expire_seconds)) if isinstance(data.get("storage", {}), dict) else cls.storage_signed_url_expire_seconds,
            storage_secret_id=str(data.get("storage", {}).get("secret_id", cls.storage_secret_id)) if isinstance(data.get("storage", {}), dict) else cls.storage_secret_id,
            storage_secret_key=str(data.get("storage", {}).get("secret_key", cls.storage_secret_key)) if isinstance(data.get("storage", {}), dict) else cls.storage_secret_key,
            scheduler_enabled=bool(data.get("scheduler", {}).get("enabled", cls.scheduler_enabled)) if isinstance(data.get("scheduler", {}), dict) else cls.scheduler_enabled,
            scheduler_poll_seconds=int(data.get("scheduler", {}).get("poll_seconds", cls.scheduler_poll_seconds)) if isinstance(data.get("scheduler", {}), dict) else cls.scheduler_poll_seconds,
            scheduler_lease_seconds=int(data.get("scheduler", {}).get("lease_seconds", cls.scheduler_lease_seconds)) if isinstance(data.get("scheduler", {}), dict) else cls.scheduler_lease_seconds,
            shop_directory_enabled=enabled,
            shop_directory_url=str(shops.get("url", "")),
            shop_directory_username=str(shops.get("username", "")),
            shop_directory_password=str(shops.get("password", "")),
            shop_directory_timeout_seconds=float(shops.get("timeout_seconds", 10)),
            shop_directory_cache_ttl_seconds=float(shops.get("cache_ttl_seconds", 60)),
            shop_credential_encryption_key=str(data.get('shop_credentials', {}).get('encryption_key', '')),
            shop_credential_values=dict(data.get('shop_credentials', {}).get('values', {})),
        )

    @property
    def database_url(self) -> str:
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return f"mysql+pymysql://{user}:{password}@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
