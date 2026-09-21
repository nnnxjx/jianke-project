from __future__ import annotations

import os

from sqlalchemy import create_engine

from .config import Settings
from .nacos import NacosSettingsClient, NacosBootstrapSettings
from .otp.repository import OtpRepository
from .otp.schema import metadata


def repository_from_env() -> OtpRepository:
    settings = runtime_settings()
    engine = create_engine(
        os.getenv("RPA_DATABASE_URL", settings.database_url),
        pool_pre_ping=True,
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
        pool_recycle=settings.pool_recycle_seconds,
    )
    if os.getenv("RPA_AUTO_CREATE_SCHEMA", "0") == "1":
        metadata.create_all(engine)
    repository = OtpRepository(engine)
    repository.runtime_settings = settings
    return repository


def runtime_settings() -> Settings:
    # Nacos is the canonical runtime source for the platform.  Keep the
    # explicit env mode only for isolated unit tests and local fixtures.
    source = os.getenv("RPA_CONFIG_SOURCE", "nacos").lower()
    if source == "nacos":
        return NacosSettingsClient(
            NacosBootstrapSettings.from_env_or_defaults()
        ).fetch_settings()
    if source not in {"env", "test"}:
        raise RuntimeError(f"UNSUPPORTED_CONFIG_SOURCE:{source}")
    return Settings.from_env()
