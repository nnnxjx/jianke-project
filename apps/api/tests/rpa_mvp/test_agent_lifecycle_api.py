from test_execution_logs import ready
from test_rpa_api import create_process_with_package, make_client


ACTOR = {"username": "alice"}
AGENTS = "/api/v1/agents"


def make_code(client, target=None):
    response = client.post(f"{AGENTS}/bind-codes", params=ACTOR,
                           json={"targetAgentId": target} if target else None)
    assert response.status_code == 201, response.text
    return response.json()["code"]


def bind(client, code, fingerprint, name="original"):
    return client.post(f"{AGENTS}/bind/complete",
                       json={"code": code, "name": name, "fingerprint": fingerprint})


def test_lifecycle_preserves_then_releases_identity():
    client = make_client()
    original = bind(client, make_code(client), "first").json()
    agent_id = original["agentId"]
    path = f"{AGENTS}/{agent_id}"
    assert client.delete(path, params=ACTOR).json()["code"] == "AGENT_NOT_UNBOUND"
    assert client.post(path + "/unbind").json()["code"] == "USERNAME_REQUIRED"
    assert client.post(path + "/unbind", params=ACTOR).status_code == 200
    assert client.post(path + "/heartbeat", json={"token": original["token"]}).status_code == 401

    first, superseded = make_code(client, agent_id), make_code(client, agent_id)
    rebound = bind(client, first, "second", name="incoming").json()
    assert rebound["agentId"] == agent_id
    assert rebound["name"] == "original"
    assert rebound["token"] != original["token"]
    [row] = client.get(AGENTS).json()["items"]
    assert (row["status"], row["receive_enabled"], row["last_seen_at"]) == ("OFFLINE", False, None)
    assert client.post(path + "/heartbeat", json={"token": original["token"]}).status_code == 401
    assert client.post(path + "/heartbeat", json={"token": rebound["token"]}).status_code == 200
    assert client.get(AGENTS).json()["items"][0]["status"] == "ONLINE"
    assert client.post(path + "/resume-receive", params=ACTOR).status_code == 200

    assert client.post(path + "/unbind", params=ACTOR).status_code == 200
    assert bind(client, superseded, "third").json()["code"] == "BIND_CODE_INVALID"
    outstanding = make_code(client, agent_id)
    assert client.delete(path, params=ACTOR).json() == {"agentId": agent_id, "deleted": True}
    assert client.delete(path, params=ACTOR).status_code == 200
    assert client.get(AGENTS).json()["items"] == []
    assert bind(client, outstanding, "second").json()["code"] == "BIND_CODE_INVALID"
    assert bind(client, make_code(client), "second").json()["agentId"] != agent_id


def test_running_execution_blocks_unbind_and_history_survives_delete():
    client, execution_id, auth = ready()
    path = f"{AGENTS}/{auth['agentId']}"
    assert client.post(path + "/unbind", params=ACTOR).json()["code"] == "AGENT_HAS_RUNNING_EXECUTIONS"
    finished = client.post(f"/api/v1/executions/{execution_id}/complete",
                           json={**auth, "status": "SUCCEEDED", "exitCode": 0})
    assert finished.status_code == 200, finished.text
    assert client.post(path + "/unbind", params=ACTOR).status_code == 200
    assert client.delete(path, params=ACTOR).status_code == 200
    [execution] = client.get("/api/v1/executions", params={"agentId": auth["agentId"]}).json()["items"]
    assert execution["agentName"] == "logs-machine"
    assert execution["status"] == "SUCCEEDED"


def test_pending_work_blocks_delete():
    client = make_client()
    agent = bind(client, make_code(client), "fixed").json()
    agent_id = agent["agentId"]
    path = f"{AGENTS}/{agent_id}"
    process_id = create_process_with_package(client, "fixed")
    plan = {"processId": process_id, "agentId": agent_id, "name": "fixed"}
    scheduled = client.post("/api/v1/task-plans", params=ACTOR,
                            json={**plan, "triggerType": "CRON", "cronExpression": "0 9 * * *"})
    queued = client.post("/api/v1/task-plans", params=ACTOR, json={**plan, "triggerType": "IMMEDIATE"})
    assert scheduled.status_code == 201, scheduled.text
    assert queued.status_code == 201, queued.text
    assert client.post(path + "/unbind", params=ACTOR).status_code == 200
    assert client.delete(path, params=ACTOR).json()["code"] == "AGENT_HAS_ACTIVE_WORK"
    assert client.post(f"/api/v1/task-plans/{scheduled.json()['id']}/pause", params=ACTOR).status_code == 200
    assert client.delete(path, params=ACTOR).json()["code"] == "AGENT_HAS_ACTIVE_WORK"
    assert client.post(f"/api/v1/executions/{queued.json()['executionId']}/cancel", params=ACTOR).status_code == 200
    assert client.delete(path, params=ACTOR).status_code == 200
    assert client.post(f"/api/v1/task-plans/{scheduled.json()['id']}/resume", params=ACTOR).json()["code"] == "AGENT_NOT_FOUND"
