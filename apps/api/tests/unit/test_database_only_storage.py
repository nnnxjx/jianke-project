import inspect
from pathlib import Path

from app.main import app, create_app
from app.otp.repository import OtpRepository


def test_application_entrypoint_uses_database_repository() -> None:
    assert isinstance(app.state.otp_repository, OtpRepository)


def test_application_factory_requires_repository() -> None:
    repository_parameter = inspect.signature(create_app).parameters["repository"]
    assert repository_parameter.default is inspect.Signature.empty


def test_legacy_store_module_is_absent() -> None:
    otp_package = Path(__file__).parents[2] / "app" / "otp"
    assert not (otp_package / "store.py").exists()
