from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hmac import compare_digest
from ipaddress import ip_address

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from sqlalchemy import delete, event as sqlalchemy_event, func, insert, select
from sqlalchemy.exc import OperationalError

from app.agent_operations.gateway_identity import GatewayPrincipal, gateway_write_principal
from app.agent_operations.schema import event, metadata, operation
from app.config import Settings
from app.main import create_app
from app.otp.repository import OtpRepository
from app.rpa_platform.schema import metadata as rpa_metadata, process, process_version, task_execution
from app.server import build_server

ROOT = "/svc/agent-operations"
BATCH = ROOT + "/events/batch"
PROCESS = "P" * 26
VERSION = "V" * 26
PLAN = "A" * 26
EXECUTIONS = ("R" * 26, "S" * 26)
OWNER = GatewayPrincipal(write_source="java-mcp", link_process_ids=frozenset({PROCESS}))
OTHER = GatewayPrincipal(write_source="other")


@pytest.fixture
def setup(repository, monkeypatch, tmp_path):
    engine = repository.engine
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path / "objects"))
    metadata.create_all(engine)
    rpa_metadata.create_all(engine)
    repository.runtime_settings = Settings.from_mapping({
        "storage": {"provider": "local"},
        "agent_log": {"read_enabled": True},
    })
    app = create_app(repository)
    with TestClient(app) as client:
        yield client, app, engine


def principal(app, value=OWNER):
    app.dependency_overrides[gateway_write_principal] = lambda: value


def item(seq=1, *, key="op-1", event_id=None, event_type="TOOL_STARTED", status="STARTED", **fields):
    return {
        "eventId": event_id or f"{key}-{seq}", "eventSeq": seq,
        "eventType": event_type, "eventStatus": status, "occurredAt": "2025-01-01T08:00:00+08:00",
        "operation": {"operationKey": key, "toolName": "product-publish",
                      "operationType": "PRODUCT_PUBLISH", "agentSource": "workbuddy"},
        **fields,
    }


def link(seq, execution_id, *, plan=PLAN):
    value = item(seq, event_type="RPA_EXECUTION_LINKED", status="RPA_ACCEPTED", executionId=execution_id,
                 linkEvidence={"kind": "VALIDATED_CREATE_RECEIPT", "taskPlanId": plan, "processVersionId": VERSION})
    value["operation"]["operationId"] = "op_excel_business"
    return value


def post(client, *items):
    response = client.post(BATCH, json={"events": list(items)})
    assert response.status_code == 200, response.text
    return response.json()


def seed_executions(engine):
    now = datetime(2025, 1, 1)
    with engine.begin() as conn:
        conn.execute(insert(process).values(id=PROCESS, code="fixture-process", name="Fixture",
                                           created_at=now, updated_at=now))
        conn.execute(insert(process_version).values(
            id=VERSION, process_id=PROCESS, version="1", published_sequence=1, status="PUBLISHED",
            artifact_key="fake.zip", artifact_sha256="a" * 64, artifact_size=1,
            manifest_json={}, parameter_schema_json={}, created_by="fixture", published_at=now,
        ))
        conn.execute(insert(task_execution), [
            dict(id=execution_id, plan_id=PLAN, request_id=execution_id, request_id_hash=execution_id,
                 process_version_id=VERSION, artifact_sha256="a" * 64,
                 status="SUCCEEDED", input_snapshot_json={}, created_at=now)
            for execution_id in EXECUTIONS
        ])


@pytest.mark.parametrize("disabled_config", [{}, {"read_enabled": False}])
def test_default_deny_and_read_write_permissions(setup, disabled_config):
    client, app, engine = setup
    forged = {"Authorization": "Basic ZmFrZTpmYWtl", "X-Authenticated-Service": "java-mcp",
              "X-Forwarded-User": "java-mcp", "X-Forwarded-For": "192.0.2.1"}
    assert client.post(BATCH, headers=forged, json={"events": [item()]}).status_code == 401
    principal(app, GatewayPrincipal())
    assert client.post(BATCH, json={"events": [item()]}).status_code == 403
    principal(app)
    record_id = post(client, item())["items"][0]["operationRecordId"]
    app.dependency_overrides.clear()

    repository = OtpRepository(engine)
    repository.runtime_settings = Settings.from_mapping({"agent_log": disabled_config})
    with TestClient(create_app(repository)) as disabled:
        for path in (ROOT, f"{ROOT}/{record_id}"):
            response = disabled.get(path, headers=forged)
            assert response.status_code == 403
            assert response.json() == {"code": "AGENT_LOG_READ_FORBIDDEN"}
    assert [row["id"] for row in client.get(ROOT).json()["items"]] == [record_id]
    assert client.get(f"{ROOT}/{record_id}").status_code == 200


def test_gateway_basic_for_all_routes_keeps_server_data_scope(setup):
    _, _, engine = setup
    repository = OtpRepository(engine)
    payload = {"events": [item()]}
    repository.runtime_settings = Settings.from_mapping({
        "storage": {"provider": "local"},
        "agent_log": {
            "read_enabled": True,
            "gateway_write": {"source_system": "java-mcp", "trusted_peer_ips": ["192.0.2.20"],
                              "post_enabled": True},
        },
    })
    app = create_app(repository)
    assert build_server(app).config.proxy_headers is False
    forged = {"X-Forwarded-For": "192.0.2.20", "Forwarded": "for=192.0.2.20",
              "X-Authenticated-Service": "other", "X-Source-System": "other"}
    basic = "Basic " + b64encode(b"fixture-user:local-only").decode("ascii")
    forwarding_results = []
    external_root = "/rpaPlatform/agent-operations"
    external_batch = external_root + "/events/batch"
    fake_gateway = FastAPI()

    @fake_gateway.post(external_batch)
    @fake_gateway.get(external_root)
    @fake_gateway.get(external_root + "/{record_id}")
    async def forward(request: Request):
        if not compare_digest(request.headers.get("authorization", "").encode("utf-8"), basic.encode("ascii")):
            return Response(status_code=401, headers={"WWW-Authenticate": "Basic"})
        forwarded_headers = dict(forged)
        if "content-type" in request.headers:
            forwarded_headers["Content-Type"] = request.headers["content-type"]
        path = ROOT + request.url.path.removeprefix(external_root)
        reply = backend.request(request.method, path, content=await request.body(),
                                params=request.query_params.multi_items(), headers=forwarded_headers)
        forwarding_results.append(reply.status_code)
        return Response(reply.content, status_code=reply.status_code, media_type="application/json")

    with TestClient(app, client=("192.0.2.21", 12345)) as backend, TestClient(fake_gateway) as external:
        assert external.post(external_batch, json=payload, headers=forged).status_code == 401
        assert external.post(external_batch, json=payload, auth=("wrong-user", "wrong")).status_code == 401
        assert external.get(external_root, headers=forged).status_code == 401
        assert external.get(external_root, auth=("wrong-user", "wrong")).status_code == 401
        assert forwarding_results == []
        credentials = {"Authorization": basic}
        injection = external.post(external_batch, headers=credentials, json={"events": [item(sourceSystem="other")]})
        assert injection.json()["items"][0]["code"] == "EVENT_INVALID"
        accepted = external.post(external_batch, headers=credentials, json=payload)
        assert accepted.status_code == 200
        assert accepted.json()["items"][0]["result"] == "ACCEPTED"
        record_id = accepted.json()["items"][0]["operationRecordId"]
        duplicate = external.post(external_batch, headers=credentials, json=payload)
        assert duplicate.json()["items"][0]["result"] == "DUPLICATE"
        assert duplicate.json()["items"][0]["eventRecordId"] == accepted.json()["items"][0]["eventRecordId"]
        detail_path = f"{external_root}/{record_id}"
        assert external.get(detail_path, headers=forged).status_code == 401
        assert [row["id"] for row in external.get(external_root, headers=credentials).json()["items"]] == [record_id]
        no_matches = external.get(external_root, params={"sourceSystem": "other"}, headers=credentials)
        assert no_matches.status_code == 200
        assert no_matches.json()["items"] == []
        detail = external.get(detail_path, headers=credentials).json()["operation"]
        assert detail["sourceSystem"] == "java-mcp"
        assert detail["sourceIp"] is None
        assert forwarding_results == [200] * 6
    with engine.connect() as conn:
        stored_ip, origin = conn.execute(select(operation.c.source_ip, operation.c.source_ip_origin)).one()
        assert conn.execute(select(func.count()).select_from(event)).scalar_one() == 1
    assert (stored_ip, origin) == (ip_address("192.0.2.21").packed, "tcp-peer")


def test_gateway_basic_post_can_be_enabled_without_read_or_raw_peer_metadata(setup):
    _, _, engine = setup
    repository = OtpRepository(engine)
    repository.runtime_settings = Settings.from_mapping({"agent_log": {
        "gateway_write": {"source_system": "java-mcp", "post_enabled": True},
    }})
    app = create_app(repository)
    with TestClient(app) as client:
        assert post(client, item())["items"][0]["result"] == "ACCEPTED"
        assert client.get(ROOT).status_code == 403
    with engine.connect() as conn:
        assert conn.execute(select(operation.c.source_ip, operation.c.source_ip_origin)).one() == (None, None)


def test_read_enabled_lists_paginates_and_reads_details_across_sources(setup):
    _, _, engine = setup
    repository = OtpRepository(engine)
    repository.runtime_settings = Settings.from_mapping({"agent_log": {"read_enabled": True}})
    app = create_app(repository)
    with TestClient(app) as client:
        assert client.get(ROOT).json()["items"] == []
        assert client.post(BATCH, json={"events": [item()]}).status_code == 401
        principal(app)
        first = post(client, item(key="first"))["items"][0]["operationRecordId"]
        principal(app, GatewayPrincipal(write_source="future-source"))
        second = post(client, item(key="future"))["items"][0]["operationRecordId"]
        rows = client.get(ROOT).json()["items"]
        assert {(row["id"], row["sourceSystem"]) for row in rows} == {
            (first, "java-mcp"), (second, "future-source"),
        }
        page = client.get(ROOT, params={"limit": 1}).json()
        assert page["hasMore"]
        next_page = client.get(ROOT, params={"limit": 1, "cursor": page["nextCursor"]}).json()
        assert not next_page["hasMore"]
        assert {row["id"] for row in page["items"] + next_page["items"]} == {first, second}
        assert [row["id"] for row in client.get(ROOT, params={"sourceSystem": "future-source"}).json()["items"]] == [second]
        assert client.get(f"{ROOT}/{first}").json()["operation"]["sourceSystem"] == "java-mcp"
        assert client.get(f"{ROOT}/{second}").json()["operation"]["sourceSystem"] == "future-source"
        app.dependency_overrides.clear()
        assert client.post(BATCH, json={"events": [item(key="third")]}).status_code == 401


def test_all_process_links_require_existing_process_and_matching_evidence(setup):
    client, app, engine = setup
    seed_executions(engine)
    principal(app, GatewayPrincipal(write_source="java-mcp", link_all_processes=True))
    assert post(client, link(1, EXECUTIONS[0], plan="B" * 26))["items"][0]["code"] == "EXECUTION_LINK_UNVERIFIED"
    assert post(client, link(1, EXECUTIONS[0]))["items"][0]["result"] == "ACCEPTED"
    with engine.begin() as conn:
        conn.execute(delete(process).where(process.c.id == PROCESS))
    assert post(client, link(2, EXECUTIONS[1]))["items"][0]["code"] == "EXECUTION_LINK_UNVERIFIED"


def test_batches_deduplicate_canonical_values_with_source_namespacing(setup):
    client, app, engine = setup
    principal(app)
    started = item()
    later = item(2, event_type="PRECHECK_RESULT", status="PRECHECK_PASSED")
    first = post(client, started, later)
    assert first["accepted"] == 2
    operation_id = first["items"][0]["operationRecordId"]
    result = post(client, {**started, "occurredAt": "2025-01-01T00:00:00Z", "summary": None},
                  {**started, "summary": "different"}, {**later, "eventId": "sequence-conflict"},
                  {**started, "operation": {**started["operation"], "operationKey": "ghost"}})
    assert [(row["result"], row["code"]) for row in result["items"]] == [
        ("DUPLICATE", None), ("REJECTED", "EVENT_ID_CONFLICT"), ("REJECTED", "EVENT_SEQ_CONFLICT"),
        ("REJECTED", "EVENT_ID_CONFLICT"),
    ]
    detail = client.get(f"{ROOT}/{operation_id}").json()
    assert detail["operation"]["startedAt"] == "2025-01-01T00:00:00.000000Z"
    assert detail["operation"]["operationId"] is None
    assert detail["operation"]["sourceIp"] is None
    assert len(detail["events"]["items"]) == 2

    principal(app, OTHER)
    second = post(client, started)
    assert second["accepted"] == 1
    other_id = second["items"][0]["operationRecordId"]
    assert other_id != operation_id
    headers = {"X-Authenticated-Service": "other", "X-Forwarded-User": "other"}
    assert client.get(f"{ROOT}/{other_id}", headers=headers).json()["operation"]["sourceSystem"] == "other"
    assert [row["id"] for row in client.get(ROOT, params={"sourceSystem": "other"}, headers=headers).json()["items"]] == [other_id]
    assert {row["id"] for row in client.get(ROOT, headers=headers).json()["items"]} == {operation_id, other_id}
    assert [row["id"] for row in client.get(ROOT, params={"sourceSystem": "java-mcp"}).json()["items"]] == [operation_id]
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(operation)).scalar_one() == 2


def test_out_of_order_status_respects_sequence_and_terminal(setup):
    client, app, _ = setup
    principal(app)
    end = item(5, event_type="OPERATION_RESULT", status="SUCCEEDED", occurredAt="2025-01-03T00:00:00Z")
    record = post(client, end)["items"][0]["operationRecordId"]
    result = post(client, item(2, event_type="USER_DECISION", status="CONFIRMED"), item(),
                  item(4, event_type="SUBMISSION_RESULT", status="SUBMISSION_UNCERTAIN", errorCode="UNKNOWN"),
                  item(6, event_type="PRECHECK_RESULT", status="PRECHECK_PASSED"),
                  item(3, event_type="OPERATION_RESULT", status="FAILED", errorCode="ERROR"))
    assert (result["accepted"], result["rejected"]) == (3, 2)
    assert {entry["code"] for entry in result["items"] if entry["result"] == "REJECTED"} == {"OPERATION_STATE_CONFLICT"}
    detail = client.get(f"{ROOT}/{record}").json()
    assert detail["operation"]["status"] == "SUCCEEDED"
    assert detail["operation"]["lastStatusSeq"] == 5
    assert detail["operation"]["finishedAt"] == "2025-01-03T00:00:00.000000Z"
    assert [row["eventSeq"] for row in detail["events"]["items"]] == [1, 2, 4, 5]


def test_uncertain_then_verified_links_and_separate_cursors(setup):
    client, app, engine = setup
    principal(app)
    seed_executions(engine)
    unknown = item(2, event_type="SUBMISSION_RESULT", status="SUBMISSION_UNCERTAIN", errorCode="RPA_SUBMISSION_UNCERTAIN")
    row_id = post(client, unknown)["items"][0]["operationRecordId"]
    assert client.get(f"{ROOT}/{row_id}").json()["executions"]["items"] == []
    observed = item(5, event_type="RPA_STATUS_OBSERVED", status=None, executionId=EXECUTIONS[0],
                    payload={"rpaStatus": "SUCCEEDED"})
    result = post(client, link(3, "Z" * 26), link(3, EXECUTIONS[0], plan="Z" * 26), observed)
    assert [row["code"] for row in result["items"]] == [
        "RPA_EXECUTION_NOT_FOUND", "EXECUTION_LINK_UNVERIFIED", "EXECUTION_LINK_PENDING",
    ]
    assert result["items"][-1]["retryable"]
    principal(app, GatewayPrincipal(write_source="java-mcp"))
    assert post(client, link(3, EXECUTIONS[0]))["items"][0]["code"] == "EXECUTION_LINK_UNVERIFIED"
    principal(app)
    assert post(client, link(4, EXECUTIONS[1]), link(3, EXECUTIONS[0]), observed)["accepted"] == 3
    assert post(client, link(6, EXECUTIONS[0]))["accepted"] == 1
    first = client.get(f"{ROOT}/{row_id}", params={"eventLimit": 1, "executionLimit": 1}).json()
    assert first["operation"]["status"] == "RPA_ACCEPTED"
    assert first["operation"]["operationId"] == "op_excel_business"
    assert first["executions"]["items"][0]["executionId"] == EXECUTIONS[0]
    second = client.get(f"{ROOT}/{row_id}", params={
        "eventLimit": 1, "executionLimit": 1, "eventCursor": first["events"]["nextCursor"],
        "executionCursor": first["executions"]["nextCursor"],
    }).json()
    assert second["executions"]["items"][0]["executionId"] == EXECUTIONS[1]
    assert not second["executions"]["hasMore"]
    assert second["events"]["items"][0]["linkEvidence"] == link(3, EXECUTIONS[0])["linkEvidence"]
    assert second["executions"]["items"][0]["logs"]["platformApiPath"].endswith("/logs")


def test_limits_sensitive_fields_and_keeps_audit_ip_private(setup):
    client, app, engine = setup
    principal(app, GatewayPrincipal(write_source="java-mcp", source_ip=ip_address("192.0.2.2"),
                                    source_ip_origin="gateway-peer"))
    assert client.post(BATCH, json={"events": [item()] * 101}).status_code == 422
    assert client.post(BATCH, content=b"x" * (256 * 1024 + 1), headers={"Content-Type": "application/json"}).status_code == 413
    assert client.post(BATCH, content=b'{"events":[],"events":[]}', headers={"Content-Type": "application/json"}).status_code == 400
    value = post(client, item(), item(2, payload={"password": "fixture"}),
                 item(3, summary="token=fixture"), item(4, sourceSystem="forged"), item(5, payload={"unexpected": "x" * 9000}))
    assert [row["code"] for row in value["items"]] == [
        None, "SENSITIVE_EVENT_FIELD", "SENSITIVE_EVENT_FIELD", "EVENT_INVALID", "AGENT_LOG_EVENT_TOO_LARGE",
    ]
    record = value["items"][0]["operationRecordId"]
    with engine.connect() as conn:
        stored_ip, origin = conn.execute(
            select(operation.c.source_ip, operation.c.source_ip_origin).where(operation.c.id == record)
        ).one()
    assert ip_address(stored_ip) == ip_address("192.0.2.2")
    assert origin == "gateway-peer"
    detail = client.get(f"{ROOT}/{record}").json()["operation"]
    assert detail["sourceIp"] is None
    assert detail["sourceIpOrigin"] is None


def test_list_filters_use_case_sensitive_operation_ids_and_bound_cursor(setup):
    client, app, _ = setup
    principal(app)
    events = [item(key=key) for key in ["alpha", "beta", "gamma"]]
    for value in events:
        value["operation"]["operationId"] = "OpBusiness" if value is not events[2] else "opbusiness"
        value["operation"]["clientInstanceId"] = "instance-a"
    assert post(client, *events)["accepted"] == 3
    query = {"operationId": "OpBusiness", "limit": 1, "toolName": "product-publish", "status": "STARTED",
             "agentSource": "workbuddy", "clientInstanceId": "instance-a", "operationType": "PRODUCT_PUBLISH"}
    first = client.get(ROOT, params=query).json()
    assert first["hasMore"]
    second = client.get(ROOT, params={**query, "cursor": first["nextCursor"]}).json()
    assert not second["hasMore"]
    assert {first["items"][0]["operationKey"], second["items"][0]["operationKey"]} == {"alpha", "beta"}
    assert client.get(ROOT, params={**query, "cursor": first["nextCursor"], "operationId": "opbusiness"}).status_code == 400
    assert client.get(ROOT, params={"fromTime": "2024-01-01T00:00:00Z", "toTime": "2024-01-02T00:00:00Z"}).json()["items"] == []


def test_concurrent_duplicate_commits_only_once(setup):
    client, app, engine = setup
    principal(app)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: post(client, item())["items"][0]["result"], range(12)))
    assert results.count("ACCEPTED") == 1
    assert results.count("DUPLICATE") == 11
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(event)).scalar_one() == 1


def test_failure_after_event_insert_rolls_back_both_tables(setup):
    client, app, engine = setup
    principal(app)

    def fail_update(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("UPDATE agent_operation SET"):
            raise OperationalError("injected", None, RuntimeError("fixture"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_update)
    try:
        assert client.post(BATCH, json={"events": [item()]}).status_code == 503
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_update)
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(operation)).scalar_one() == 0
        assert conn.execute(select(func.count()).select_from(event)).scalar_one() == 0
    assert post(client, item())["accepted"] == 1
