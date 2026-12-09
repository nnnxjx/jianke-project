from app.config import Settings
from app.db import runtime_settings
from app.nacos import NacosBootstrapSettings, build_config_url, load_settings_from_content


def test_nacos_bootstrap_settings_read_environment(monkeypatch) -> None:
    monkeypatch.setenv("NACOS_SERVER_ADDRESSES", "http://nacos:8848")
    monkeypatch.setenv("NACOS_NAMESPACE", "namespace-1")
    monkeypatch.setenv("NACOS_GROUP", "rpa")
    monkeypatch.setenv("NACOS_DATA_ID", "rpa-platform-api")
    monkeypatch.setenv("NACOS_USERNAME", "nacos-user")
    monkeypatch.setenv("NACOS_PASSWORD", "nacos-password")

    bootstrap = NacosBootstrapSettings.from_env()

    assert bootstrap.server_addresses == "http://nacos:8848"
    assert bootstrap.namespace == "namespace-1"
    assert bootstrap.group == "rpa"
    assert bootstrap.data_id == "rpa-platform-api"
    assert bootstrap.username == "nacos-user"
    assert bootstrap.password == "nacos-password"


def test_nacos_config_url_uses_tenant() -> None:
    bootstrap = NacosBootstrapSettings(
        server_addresses="http://nacos:8848/",
        namespace="namespace-1",
        group="rpa",
        data_id="rpa-platform-api",
    )

    url = build_config_url(bootstrap)

    assert url == (
        "http://nacos:8848/nacos/v1/cs/configs?"
        "dataId=rpa-platform-api&group=rpa&tenant=namespace-1"
    )


def test_load_settings_from_nacos_yaml() -> None:
    settings = load_settings_from_content(
        """
database:
  host: mysql
  port: 3306
  name: rpa_platform
  username: rpa_user
  password: nacos-secret
  pool_size: 8
  max_overflow: 12
  pool_recycle_seconds: 900
storage:
  provider: cos
  region: ap-guangzhou
  bucket: rpa-platform-mock
  endpoint: https://cos.ap-guangzhou.myqcloud.com
  artifact_prefix: artifacts/
  execution_prefix: executions/
  signed_url_expire_seconds: 900
  secret_id: MOCK_SECRET_ID
  secret_key: MOCK_SECRET_KEY
scheduler:
  enabled: false
  poll_seconds: 10
  lease_seconds: 30
"""
    )

    assert isinstance(settings, Settings)
    assert settings.database_url == (
        "mysql+pymysql://rpa_user:nacos-secret@mysql:3306/"
        "rpa_platform?charset=utf8mb4"
    )
    assert settings.pool_size == 8
    assert settings.max_overflow == 12
    assert settings.pool_recycle_seconds == 900
    assert settings.storage_provider == "cos"
    assert settings.storage_bucket == "rpa-platform-mock"
    assert settings.storage_endpoint.endswith("myqcloud.com")
    assert settings.scheduler_enabled is False


def test_shop_credentials_only_loads_encryption_key_not_password_values() -> None:
    settings = load_settings_from_content("""
shop_directory:
  enabled: true
  url: https://shops.example/list
  username: directory-user
  password: directory-password
shop_credentials:
  encryption_key: ZmVybmV0LWtleS1maXh0dXJl
  values:
    legacy-shop: legacy-password
""")
    assert settings.shop_credential_encryption_key == 'ZmVybmV0LWtleS1maXh0dXJl'
    assert not hasattr(settings, 'shop_credential_values')
    assert 'legacy-password' not in repr(settings)


def test_runtime_settings_uses_nacos_when_selected(monkeypatch) -> None:
    expected = Settings(mysql_host="mysql-from-nacos")

    class FakeClient:
        def __init__(self, bootstrap) -> None:
            self.bootstrap = bootstrap

        def fetch_settings(self) -> Settings:
            return expected

    monkeypatch.setenv("RPA_CONFIG_SOURCE", "nacos")
    monkeypatch.setattr("app.db.NacosSettingsClient", FakeClient)

    assert runtime_settings() is expected


def test_runtime_settings_defaults_to_nacos(monkeypatch) -> None:
    expected = Settings(mysql_host="default-nacos-host")

    class FakeClient:
        def __init__(self, bootstrap) -> None:
            self.bootstrap = bootstrap

        def fetch_settings(self) -> Settings:
            return expected

    monkeypatch.delenv("RPA_CONFIG_SOURCE", raising=False)
    monkeypatch.setattr("app.db.NacosSettingsClient", FakeClient)
    assert runtime_settings() is expected
