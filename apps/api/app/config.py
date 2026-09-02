from __future__ import annotations

from dataclasses import dataclass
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
        )

    @classmethod
    def from_mapping(cls, data: dict[str, object]) -> "Settings":
        database = data.get("database", data)
        if not isinstance(database, dict):
            raise ValueError("Nacos database configuration must be a mapping")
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
        )

    @property
    def database_url(self) -> str:
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return f"mysql+pymysql://{user}:{password}@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
