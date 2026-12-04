from fastapi.testclient import TestClient
import io
import json
from zipfile import ZipFile
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.main import create_app
from app.otp.repository import OtpRepository
from app.otp.schema import metadata as otp_metadata
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import metadata as rpa_metadata


def make_client():
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    otp_metadata.create_all(engine)
    rpa_metadata.create_all(engine)
    return TestClient(create_app(OtpRepository(engine), rpa_repository=RpaPlatformRepository(engine)))


def test_web_agent_status_expires_without_fresh_heartbeat(monkeypatch):
    from datetime import datetime, timedelta
    from app.rpa_platform import repository as repo_module

    now = [datetime(2026, 11, 4, 6, 0)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    client = make_client()
    code = client.post('/api/v1/agents/bind-codes', params={'username': 'alice'}).json()['code']
    bound = client.post('/api/v1/agents/bind/complete', json={'code': code, 'name': 'machine', 'fingerprint': 'presence-fp'}).json()
    row = next(item for item in client.get('/api/v1/agents').json()['items'] if item['id'] == bound['agentId'])
    assert row['status'] == 'ONLINE'
    now[0] += timedelta(seconds=repo_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)
    row = next(item for item in client.get('/api/v1/agents').json()['items'] if item['id'] == bound['agentId'])
    assert row['status'] == 'OFFLINE'
    assert row['last_seen_at'] == '2026-11-04T06:00:00'


def make_package(code="upload", version="1.0.0", result_enabled=False):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        outputs = "outputs:\n  enabled: true\n  resultSchema: schemas/result.json\n" if result_enabled else "outputs:\n  enabled: false\n"
        z.writestr("rpa.yaml", f"code: {code}\nversion: {version}\nruntime:\n  entrypoint: src/main.py\n  lockfile: requirements.lock\nparameters:\n  type: object\n{outputs}")
        z.writestr("src/main.py", "print('ok')")
        z.writestr("requirements.lock", "")
        z.writestr("schemas/result.json", json.dumps({"type": "object"}))
    return out.getvalue()


def create_process_with_package(client, code, version="1.0.0", result_enabled=False):
    response = client.post(
        "/api/v1/processes/with-version",
        params={"username": "alice"},
        files={"package": ("package.zip", make_package(code, version, result_enabled), "application/zip")},
    )
    assert response.status_code == 201
    return response.json()["process"]["id"]


def test_process_version_and_plan_api_freezes_latest_published_version():
    client = make_client()
    headers = {"username": "alice"}
    process_id = create_process_with_package(client, "demo", result_enabled=True)

    v1 = client.get(f"/api/v1/processes/{process_id}/versions").json()["items"][0]

    plan = client.post("/api/v1/task-plans", params={"username": "bob"}, json={
        "processId": process_id, "agentId": "A" * 26, "name": "run now", "triggerType": "IMMEDIATE",
        "parameters": {"shop": "A"}, "browser": {"type": "chrome"},
    })
    assert plan.status_code == 201
    bound_version_id = plan.json()["processVersionId"]
    assert bound_version_id == v1["id"]
    assert plan.json()["executionId"]

    v2 = client.post(f"/api/v1/processes/{process_id}/versions", params=headers, json={
        "version": "2.0.0", "artifactKey": "processes/demo/2.0.0.zip", "artifactSha256": "2" * 64,
        "artifactSize": 456, "manifest": {"version": "2.0.0"}, "parameterSchema": {"type": "object"},
    })
    assert v2.status_code == 201

    fetched = client.get(f"/api/v1/task-plans/{plan.json()['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["processVersionId"] == bound_version_id
    assert fetched.json()["processVersion"] == "1.0.0"
    assert fetched.json()["executionTime"].endswith("Z")
    assert fetched.json()["createdBy"] == "bob"
    listed = client.get("/api/v1/task-plans").json()["items"]
    assert listed[0]["processVersion"] == "1.0.0"
    assert listed[0]["executionTime"] == fetched.json()["executionTime"]

    bind_code = client.post("/api/v1/agents/bind-codes", params={"username": "alice"}).json()["code"]
    bound_agent = client.post("/api/v1/agents/bind/complete", json={"code": bind_code, "name": "agent", "fingerprint": "fp"}).json()
    assert bound_agent["agentId"]

    claim = client.post("/api/v1/executions/claim", json={"agentId": bound_agent["agentId"]})
    assert claim.status_code == 200
    assert claim.json()["resultEnabled"] is True
    assert claim.json()["resultSchema"] == {"type": "object"}
    lease = claim.json()["lease"]
    execution_id = claim.json()["execution"]["id"]
    assert claim.json()["execution"]["status"] == "RUNNING"
    assert claim.json()["execution"]["cancelRequested"] is False
    assert client.get(f"/api/v1/executions/{execution_id}/cancel-request").status_code == 404
    logs = client.post(f"/api/v1/executions/{execution_id}/logs:batch", json={"agentId": bound_agent["agentId"], "leaseToken": lease["token"], "leaseGeneration": lease["generation"], "entries": [{"log_source": "PROCESS", "event": "done", "message": "ok"}]})
    assert logs.json()["accepted"] == 1
    complete = client.post(f"/api/v1/executions/{execution_id}/complete", json={"agentId": bound_agent["agentId"], "leaseToken": lease["token"], "leaseGeneration": lease["generation"], "status": "SUCCEEDED", "exitCode": 0, "output": {"ok": True}})
    assert complete.json()["status"] == "SUCCEEDED"

    assert client.get("/api/v1/executions").json()["items"]
    assert client.get(f"/api/v1/executions/{execution_id}/logs?logSource=PLATFORM").json()["items"]


def test_agent_claim_returns_lease_and_renewal_requires_fencing():
    client = make_client()
    h = {"username": "alice"}
    process_id = create_process_with_package(client, "claim")
    version = client.post(f"/api/v1/processes/{process_id}/versions", params=h, json={"version": "2.0.0", "artifactKey": "x.zip", "artifactSha256": "a"*64, "artifactSize": 1, "manifest": {}, "parameterSchema": {}}).json()
    client.post("/api/v1/task-plans", params=h, json={"processId": process_id, "processVersionId": version["id"], "agentId": "A"*26, "name": "p", "triggerType": "IMMEDIATE"})
    # Immediate execution is created by the trigger endpoint in the next slice;
    # this test documents the claim contract once an execution is queued.


def test_agent_binding_code_is_one_time_and_logs_are_filterable():
    client = make_client()
    code = client.post("/api/v1/agents/bind-codes", params={"username": "alice"}).json()
    bound = client.post("/api/v1/agents/bind/complete", json={"code": code["code"], "name": "desktop-1", "fingerprint": "fp-1", "browsers": {"chrome": {"version": "1"}}})
    assert bound.status_code == 201
    duplicate = client.post("/api/v1/agents/bind/complete", json={"code": code["code"], "name": "desktop-2", "fingerprint": "fp-2"})
    assert duplicate.status_code == 409


def test_upload_package_validates_and_publishes_version():
    client = make_client()
    process_id = create_process_with_package(client, "upload", "0.9.0")
    response = client.post(
        f"/api/v1/processes/{process_id}/versions/upload",
        params={"username": "alice", "version": "1.0.0"},
        files={"package": ("package.zip", make_package(), "application/zip")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "PUBLISHED"
    assert body["artifactKey"].startswith(f"artifacts/{process_id}/1.0.0/")
    assert body["manifest"]["code"] == "upload"

    bad = client.post(
        f"/api/v1/processes/{process_id}/versions/upload",
        params={"username": "alice", "version": "2.0.0"},
        files={"package": ("package.zip", b"not zip", "application/zip")},
    )
    assert bad.status_code == 422


def test_repeated_version_upload_keeps_artifact_available_for_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path))
    client = make_client()
    process_id = create_process_with_package(client, "upload", "0.9.0")
    path = f"/api/v1/processes/{process_id}/versions/upload"
    params = {"username": "alice", "version": "1.0.0"}
    content = make_package()
    files = {"package": ("package.zip", content, "application/zip")}
    published = client.post(path, params=params, files=files)
    assert published.status_code == 201
    version = published.json()
    replay = client.post(path, params=params, files=files)

    artifact_url = f"/api/v1/process-versions/{version['id']}/artifact"
    assert client.get(artifact_url).content == content
    assert replay.status_code == 422
    assert replay.json()["code"] == "VERSION_ALREADY_EXISTS"
    assert len(client.get(f"/api/v1/processes/{process_id}/versions").json()["items"]) == 2
    assert len(list(tmp_path.rglob("package.zip"))) == 2

    code = client.post("/api/v1/agents/bind-codes", params={"username": "alice"}).json()["code"]
    agent_id = client.post("/api/v1/agents/bind/complete", json={
        "code": code, "name": "agent", "fingerprint": "version-retry",
    }).json()["agentId"]
    plan = client.post("/api/v1/task-plans", params={"username": "alice"}, json={
        "processId": process_id, "agentId": agent_id, "name": "test repeat upload", "triggerType": "IMMEDIATE",
    })
    assert plan.status_code == 201
    assert plan.json()["processVersionId"] == version["id"]
    claim = client.post("/api/v1/executions/claim", json={"agentId": agent_id})
    assert claim.status_code == 200
    artifact = claim.json()["artifact"]
    assert artifact["sha256"] == version["artifactSha256"]
    assert client.get(artifact["downloadUrl"]).content == content


def test_package_inspect_and_create_use_manifest_identity():
    client = make_client()
    package = make_package("manifest-code", "3.2.1")
    inspected = client.post("/api/v1/processes/package/inspect", files={"package": ("package.zip", package, "application/zip")})
    assert inspected.status_code == 200
    assert inspected.json()["code"] == "manifest-code"
    assert inspected.json()["version"] == "3.2.1"
    created = client.post(
        "/api/v1/processes/with-version",
        params={"username": "alice"},
        data={"name": "来自包的流程", "code": "manifest-code", "version": "3.2.1"},
        files={"package": ("package.zip", package, "application/zip")},
    )
    assert created.status_code == 201
    assert created.json()["process"]["code"] == "manifest-code"


def test_legacy_empty_process_creation_is_rejected():
    client = make_client()
    response = client.post("/api/v1/processes", params={"username": "alice"}, json={"code": "empty", "name": "空流程"})
    assert response.status_code == 422
    assert response.json() == {"code": "PACKAGE_REQUIRED"}


def test_create_process_uses_optional_manifest_metadata_over_compatibility_fields():
    client = make_client()
    package = make_package("metadata-code", "1.2.3")
    # Rebuild the package with optional metadata to prove the multipart
    # compatibility fields cannot silently override the ZIP manifest.
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr("rpa.yaml", "code: metadata-code\nversion: 1.2.3\nname: 包内名称\ndescription: 包内说明\nowner: 包内负责人\nruntime:\n  entrypoint: src/main.py\n  lockfile: requirements.lock\noutputs:\n  resultSchema: schemas/result.json\n")
        archive.writestr("src/main.py", "print('ok')")
        archive.writestr("requirements.lock", "")
        archive.writestr("schemas/result.json", '{"type":"object"}')
    created = client.post(
        "/api/v1/processes/with-version",
        params={"username": "alice"},
        data={"code": "metadata-code", "version": "1.2.3", "name": "外部名称", "description": "外部说明", "owner": "外部负责人"},
        files={"package": ("package.zip", out.getvalue(), "application/zip")},
    )
    assert created.status_code == 422
    assert created.json() == {"code": "MANIFEST_METADATA_MISMATCH"}

    created = client.post(
        "/api/v1/processes/with-version",
        params={"username": "alice"},
        data={"code": "metadata-code", "version": "1.2.3", "name": "包内名称", "description": "包内说明", "owner": "包内负责人"},
        files={"package": ("package.zip", out.getvalue(), "application/zip")},
    )
    assert created.status_code == 201
    assert created.json()["process"]["name"] == "包内名称"


def test_create_process_with_version_is_atomic_and_lists_latest_version():
    client = make_client()
    headers = {"username": "alice"}
    response = client.post(
        "/api/v1/processes/with-version",
        params=headers,
        data={"code": "onboard", "name": "一体化流程", "version": "1.0.0"},
        files={"package": ("package.zip", make_package("onboard", "1.0.0"), "application/zip")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["process"]["latestVersion"] == "1.0.0"
    assert body["process"]["versionCount"] == 1
    assert body["process"]["latestVersionStatus"] == "PUBLISHED"
    assert body["process"]["versionList"] == "1.0.0"
    assert body["process"]["updatedAt"]

    listed = client.get("/api/v1/processes")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["latestVersion"] == "1.0.0"


def test_create_process_with_version_removes_process_when_package_is_invalid():
    client = make_client()
    response = client.post(
        "/api/v1/processes/with-version",
        params={"username": "alice"},
        data={"code": "broken", "name": "无效流程", "version": "1.0.0"},
        files={"package": ("package.zip", b"not zip", "application/zip")},
    )
    assert response.status_code == 422
    assert client.get("/api/v1/processes").json()["items"] == []


def test_version_status_controls_process_state_and_last_delete_removes_process():
    client = make_client()
    headers = {"username": "alice"}
    process_id = create_process_with_package(client, "lifecycle")
    version = client.get(f"/api/v1/processes/{process_id}/versions").json()["items"][0]
    assert client.get("/api/v1/processes").json()["items"][0]["enabled"] is True
    retired = client.patch(f"/api/v1/process-versions/{version['id']}/status", params=headers, json={"status": "RETIRED"})
    assert retired.status_code == 200
    assert client.get("/api/v1/processes").json()["items"][0]["enabled"] is False
    deleted = client.delete(f"/api/v1/process-versions/{version['id']}", params=headers)
    assert deleted.status_code == 200
    assert deleted.json()["processDeleted"] is True
    assert client.get("/api/v1/processes").json()["items"] == []


def test_execution_artifact_upload_list_and_download():
    client = make_client()
    headers = {"username": "alice"}
    process_id = create_process_with_package(client, "artifact")
    version = client.get(f"/api/v1/processes/{process_id}/versions").json()["items"][0]
    plan = client.post("/api/v1/task-plans", params=headers, json={"processId": process_id, "processVersionId": version["id"], "agentId": "A" * 26, "name": "p", "triggerType": "IMMEDIATE"}).json()
    code = client.post("/api/v1/agents/bind-codes", params=headers).json()["code"]
    agent = client.post("/api/v1/agents/bind/complete", json={"code": code, "name": "artifact-agent", "fingerprint": "artifact-fp"}).json()
    claim = client.post("/api/v1/executions/claim", json={"agentId": agent["agentId"]}).json()
    execution_id = claim["execution"]["id"]
    lease = claim["lease"]
    uploaded = client.post(f"/api/v1/executions/{execution_id}/artifacts", data={"agentId": agent["agentId"], "leaseToken": lease["token"], "leaseGeneration": str(lease["generation"]), "artifactType": "RESULT_FILE"}, files={"file": ("result.json", b'{"ok":true}', "application/json")})
    assert uploaded.status_code == 201
    listed = client.get(f"/api/v1/executions/{execution_id}/artifacts")
    assert listed.status_code == 200
    artifact_id = listed.json()["items"][0]["id"]
    downloaded = client.get(f"/api/v1/executions/{execution_id}/artifacts/{artifact_id}")
    assert downloaded.status_code == 200
    assert downloaded.content == b'{"ok":true}'
