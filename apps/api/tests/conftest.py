from collections.abc import Iterator
import os

# Unit tests use isolated SQLite fixtures; production defaults to Nacos.
os.environ.setdefault("RPA_CONFIG_SOURCE", "env")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.main import create_app
from app.otp.repository import OtpRepository
from app.otp.schema import metadata


@pytest.fixture
def repository(tmp_path) -> Iterator[OtpRepository]:
    database_path = tmp_path / "rpa-platform-test.sqlite3"
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    metadata.create_all(engine)
    try:
        yield OtpRepository(engine)
    finally:
        engine.dispose()


@pytest.fixture
def client(repository: OtpRepository) -> TestClient:
    return TestClient(create_app(repository))
