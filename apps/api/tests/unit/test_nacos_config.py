import pytest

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
    assert not settings.agent_log_read_enabled


def test_agent_log_read_flag_loads_from_nacos_without_env_override(monkeypatch) -> None:
    monkeypatch.setenv("RPA_AGENT_LOG_READ_ENABLED", "true")
    assert not load_settings_from_content("agent_log:\n  read_enabled: false\n").agent_log_read_enabled
    assert Settings.from_env().agent_log_read_enabled


def test_legacy_peer_list_does_not_enable_agent_log_reads_or_writes():
    assert Settings.from_mapping({}).agent_log_gateway_write is None
    assert Settings.from_mapping({"agent_log": {"gateway_write": None}}).agent_log_gateway_write is None
    settings = Settings.from_mapping({"agent_log": {"gateway_write": {
        "source_system": "java-mcp", "trusted_peer_ips": ["192.0.2.20", "2001:db8::20"],
    }}})
    policy = settings.agent_log_gateway_write
    assert policy.source_system == "java-mcp"
    assert not policy.post_enabled
    assert not settings.agent_log_read_enabled
    assert "trusted_peer_ips" not in policy.model_dump()
    assert not policy.link_process_ids
    assert not policy.link_all_processes


def test_explicit_read_and_all_process_settings(monkeypatch):
    assert not Settings.from_mapping({}).agent_log_read_enabled
    config = load_settings_from_content("""
agent_log:
  read_enabled: true
  gateway_write:
    source_system: java-mcp-tst
    trusted_peer_ips: [192.0.2.20]
    link_all_processes: true
""")
    assert config.agent_log_read_enabled
    assert config.agent_log_gateway_write.link_all_processes
    assert not config.agent_log_gateway_write.link_process_ids

    monkeypatch.setenv("RPA_AGENT_LOG_READ_ENABLED", "true")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_LINK_ALL_PROCESSES", "true")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM", "fixture")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_TRUSTED_PEER_IPS", "192.0.2.20,2001:db8::20")
    assert Settings.from_env().agent_log_read_enabled
    assert Settings.from_env().agent_log_gateway_write.link_all_processes
    assert "trusted_peer_ips" not in Settings.from_env().agent_log_gateway_write.model_dump()


def test_basic_only_post_enable_requires_explicit_boolean_and_fixed_source(monkeypatch):
    config = load_settings_from_content("""
agent_log:
  gateway_write:
    source_system: java-mcp-tst
    post_enabled: true
""")
    assert config.agent_log_gateway_write.post_enabled
    assert not config.agent_log_read_enabled
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_POST_ENABLED", "true")
    monkeypatch.delenv("RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM", raising=False)
    with pytest.raises(ValueError, match="agent_log.gateway_write"):
        Settings.from_env()
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM", "java-mcp-tst")
    assert Settings.from_env().agent_log_gateway_write.post_enabled
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_POST_ENABLED", "unrecognized")
    with pytest.raises(ValueError, match="RPA_AGENT_LOG_GATEWAY_WRITE_POST_ENABLED"):
        Settings.from_env()


@pytest.mark.parametrize("value", [None, "*", "true", 1, []])
def test_all_flags_require_boolean_config_values(value):
    with pytest.raises(ValueError, match="agent_log.read_enabled"):
        Settings.from_mapping({"agent_log": {"read_enabled": value}})
    with pytest.raises(ValueError, match="agent_log.gateway_write"):
        Settings.from_mapping({"agent_log": {"gateway_write": {
            "source_system": "fixture", "trusted_peer_ips": ["192.0.2.20"], "link_all_processes": value,
        }}})
    with pytest.raises(ValueError, match="agent_log.gateway_write"):
        Settings.from_mapping({"agent_log": {"gateway_write": {
            "source_system": "fixture", "post_enabled": value,
        }}})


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
