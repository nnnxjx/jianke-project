import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.config import Settings
from app.main import create_app
from app.otp.repository import OtpRepository


@pytest.fixture
def upstream():
    state = {"calls": [], "status": 200, "payload": {"success": True, "data": [{
        "platform": "tmall", "platformName": "天猫", "items": [
            {"originType": "003", "shopName": "测试店", "channelCode": "external-code"},
            {"originType": "010", "shopName": "另一家店", "channelCode": ""},
        ],
    }]}}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["calls"].append(dict(self.headers))
            self.send_response(state["status"])
            if state["status"] == 302:
                self.send_header("Location", "/redirected")
            self.end_headers()
            self.wfile.write(json.dumps(state["payload"]).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield state, f"http://127.0.0.1:{server.server_port}/listShops"
    server.shutdown()
    server.server_close()
    thread.join()


def configured_client(tmp_path, url, **overrides):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'shops.sqlite3'}")
    repository = OtpRepository(engine)
    repository.runtime_settings = Settings(
        shop_directory_enabled=True, shop_directory_url=url,
        shop_directory_username="test-user", shop_directory_password="test-secret",
        **overrides,
    )
    return TestClient(create_app(repository))


def test_shop_directory_flattens_groups_preserves_identity_and_filters(tmp_path, upstream):
    state, url = upstream
    client = configured_client(tmp_path, url)
    response = client.get('/api/v1/shops', params={"platform": "tmall", "keyword": "003"})
    assert response.status_code == 200
    assert response.json()["items"] == [{
        "originType": "003", "shopName": "测试店", "channelCode": "external-code",
        "platform": "tmall", "platformName": "天猫",
    }]
    assert response.json()["fetchedAt"].endswith('Z')
    assert response.json()["expiresAt"].endswith('Z')
    assert state["calls"][0]["Authorization"].startswith('Basic ')
    assert client.get('/api/v1/shops').status_code == 200
    assert len(state["calls"]) == 1


@pytest.mark.parametrize("payload", [
    {"success": False, "data": []},
    {"success": True, "data": [{"platform": "tmall", "platformName": "天猫", "items": [
        {"originType": "003", "shopName": "A"}, {"originType": "003", "shopName": "B"},
    ]}]},
    {"success": True, "data": [{"platform": "tmall", "platformName": "天猫", "items": [
        {"originType": 3, "shopName": "A"},
    ]}]},
    {"success": True, "data": [{"platform": "tmall", "platformName": "天猫", "items": [
        {"originType": "", "shopName": "A"},
    ]}]},
    {"success": True, "data": "invalid"},
])
def test_invalid_catalogue_is_rejected_without_leaking_upstream(tmp_path, upstream, payload):
    state, url = upstream
    state["payload"] = {**payload, "secret": "upstream-secret-never-returned"}
    response = configured_client(tmp_path, url).get('/api/v1/shops')
    assert response.status_code == 503
    assert response.json() == {"code": "SHOP_DIRECTORY_UNAVAILABLE"}


def test_expired_catalogue_failure_does_not_return_stale_data_and_recovers(tmp_path, upstream, monkeypatch):
    # Patch only the catalogue clock, not the global clock used by network code.
    from app.rpa_platform import shop_directory
    clock = [0.0]
    monkeypatch.setattr(shop_directory, "monotonic", lambda: clock[0])
    state, url = upstream
    client = configured_client(tmp_path, url, shop_directory_cache_ttl_seconds=1)
    assert len(client.get('/api/v1/shops').json()["items"]) == 2
    state["status"] = 500
    clock[0] = 2
    assert client.get('/api/v1/shops').status_code == 503
    state["status"] = 200
    state["payload"] = {"success": True, "data": []}
    assert client.get('/api/v1/shops').json()["items"] == []


def test_redirect_does_not_forward_basic_credentials(tmp_path, upstream):
    state, url = upstream
    state["status"] = 302
    assert configured_client(tmp_path, url).get('/api/v1/shops').status_code == 503
    assert len(state["calls"]) == 1


def test_unconfigured_catalogue_is_explicitly_unavailable(client):
    response = client.get('/api/v1/shops')
    assert response.status_code == 503
    assert response.json() == {"code": "SHOP_DIRECTORY_NOT_CONFIGURED"}


def test_catalogue_reads_nacos_yaml_and_hides_credentials():
    from app.nacos import load_settings_from_content
    settings = load_settings_from_content('''
shop_directory:
  enabled: true
  url: http://shops.test/listShops
  username: test-user
  password: test-secret
  timeout_seconds: 3
  cache_ttl_seconds: 5
''')
    assert settings.shop_directory_enabled is True
    assert settings.shop_directory_url == "http://shops.test/listShops"
    assert settings.shop_directory_timeout_seconds == 3
    assert settings.shop_directory_cache_ttl_seconds == 5
    assert "test-secret" not in repr(settings)
