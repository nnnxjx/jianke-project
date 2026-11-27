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
    assert settings.agent_log_shared_read_sources == frozenset()


def test_agent_log_shared_sources_load_from_nacos_without_env_override(monkeypatch) -> None:
    monkeypatch.setenv("RPA_AGENT_LOG_SHARED_READ_SOURCES", "fixture-env")
    settings = load_settings_from_content(
        "agent_log:\n  shared_read_sources: [java-mcp, fixture-ops, java-mcp]\n"
    )
    assert settings.agent_log_shared_read_sources == frozenset({"java-mcp", "fixture-ops"})
    assert Settings.from_env().agent_log_shared_read_sources == frozenset({"fixture-env"})


@pytest.mark.parametrize("value", ["'*'", "[\"*\"]", "[42]", "['']", "null"])
def test_invalid_agent_log_shared_sources_reject_configuration(value) -> None:
    with pytest.raises(ValueError, match="agent_log.shared_read_sources"):
        load_settings_from_content("agent_log:\n  shared_read_sources: " + value)


def test_agent_log_write_requires_explicit_valid_gateway_configuration():
    assert Settings.from_mapping({}).agent_log_gateway_write is None
    assert Settings.from_mapping({"agent_log": {"gateway_write": None}}).agent_log_gateway_write is None
    for peers in ([], ["*"], ["0.0.0.0"], ["::"], ["::ffff:0.0.0.0"], ["224.0.0.1"],
                  ["255.255.255.255"], ["fe80::1%fixture"], ["192.0.2.0/24"], [1], "192.0.2.20"):
        with pytest.raises(ValueError, match="agent_log.gateway_write"):
            Settings.from_mapping({"agent_log": {"gateway_write": {
                "source_system": "java-mcp", "trusted_peer_ips": peers,
            }}})
    settings = Settings.from_mapping({"agent_log": {"gateway_write": {
        "source_system": "java-mcp", "trusted_peer_ips": ["192.0.2.20", "2001:db8::20"],
    }}})
    policy = settings.agent_log_gateway_write
    assert policy.source_system == "java-mcp"
    assert {str(ip) for ip in policy.trusted_peer_ips} == {"192.0.2.20", "2001:db8::20"}
    assert not policy.link_process_ids
    assert not policy.link_all_processes


def test_explicit_all_source_and_all_process_settings(monkeypatch):
    assert not Settings.from_mapping({}).agent_log_shared_read_all_sources
    config = load_settings_from_content("""
agent_log:
  shared_read_all_sources: true
  gateway_write:
    source_system: java-mcp-tst
    trusted_peer_ips: [192.0.2.20]
    link_all_processes: true
""")
    assert config.agent_log_shared_read_all_sources
    assert config.agent_log_gateway_write.link_all_processes
    assert not config.agent_log_gateway_write.link_process_ids

    monkeypatch.setenv("RPA_AGENT_LOG_SHARED_READ_ALL_SOURCES", "true")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_LINK_ALL_PROCESSES", "true")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM", "fixture")
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_TRUSTED_PEER_IPS", "192.0.2.20,2001:db8::20")
    assert Settings.from_env().agent_log_shared_read_all_sources
    assert Settings.from_env().agent_log_gateway_write.link_all_processes
    assert len(Settings.from_env().agent_log_gateway_write.trusted_peer_ips) == 2
    monkeypatch.setenv("RPA_AGENT_LOG_GATEWAY_WRITE_TRUSTED_PEER_IPS", "")
    with pytest.raises(ValueError, match="agent_log.gateway_write"):
        Settings.from_env()


@pytest.mark.parametrize("value", [None, "*", "true", 1, []])
def test_all_flags_require_boolean_config_values(value):
    with pytest.raises(ValueError, match="agent_log.shared_read_all_sources"):
        Settings.from_mapping({"agent_log": {"shared_read_all_sources": value}})
    with pytest.raises(ValueError, match="agent_log.gateway_write"):
        Settings.from_mapping({"agent_log": {"gateway_write": {
            "source_system": "fixture", "trusted_peer_ips": ["192.0.2.20"], "link_all_processes": value,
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
