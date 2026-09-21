import json

from agent_client import AgentHttpClient, AgentHttpConfig


class Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.payload).encode()


def test_client_claim_and_renew_build_json_requests():
    seen = []
    def opener(request, timeout):
        seen.append((request.method, request.full_url, json.loads(request.data)))
        return Response({"execution": {"id": "e1"}, "lease": {"token": "t", "generation": 1}})
    client = AgentHttpClient(AgentHttpConfig("https://rpa.test"), opener)
    assert client.claim("a1")["execution"]["id"] == "e1"
    assert client.renew("e1", "a1", {"token": "t", "generation": 1})["lease"]["generation"] == 1
    assert seen[0][0] == "POST"
    assert seen[0][2] == {"agentId": "a1"}


def test_upload_artifact_builds_multipart_request(tmp_path):
    seen = []
    file_path = tmp_path / "trace.txt"
    file_path.write_text("hello", encoding="utf-8")

    def opener(request, timeout):
        seen.append((request.method, request.full_url, request.headers, request.data))
        return Response({"id": "artifact-1"})

    client = AgentHttpClient(AgentHttpConfig("https://rpa.test"), opener)
    result = client.upload_artifact("e1", "a1", {"token": "t", "generation": 2}, "TRACE", str(file_path))
    assert result["id"] == "artifact-1"
    method, url, headers, body = seen[0]
    assert method == "POST"
    assert url.endswith("/api/v1/executions/e1/artifacts")
    assert "multipart/form-data; boundary=" in headers["Content-type"]
    assert b'name="artifactType"' in body and b"TRACE" in body
    assert b'filename="trace.txt"' in body and b"hello" in body
