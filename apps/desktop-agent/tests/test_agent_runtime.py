import json
import io
from pathlib import Path
from zipfile import ZipFile

from agent_runtime import LocalAgentRunner, RunSpec
from env_manager import EnvironmentManager


class FakeClient:
    def __init__(self):
        self.logs = []
        self.completed = []
        self.states = []

    def claim(self, agent_id):
        return {"execution": {"id": "exec-1"}, "lease": {"token": "t", "generation": 1}}

    def send_logs(self, execution_id, entries):
        self.logs.extend(entries)

    def complete(self, execution_id, lease, payload):
        self.completed.append(payload)

    def status(self, execution_id, agent_id, lease, state):
        self.states.append(state)

    def get_execution(self, execution_id):
        return {"status": "RUNNING"}


class DownloadingClient(FakeClient):
    def __init__(self, content: bytes):
        super().__init__()
        self.content = content

    def claim(self, agent_id):
        import hashlib
        return {
            "execution": {"id": "exec-1"},
            "lease": {"token": "t", "generation": 1},
            "artifact": {"downloadUrl": "/artifact.zip", "sha256": hashlib.sha256(self.content).hexdigest()},
            "manifest": {"runtime": {"entrypoint": "src/main.py"}},
        }

    def download(self, path):
        assert path == "/artifact.zip"
        return self.content


def test_runner_passes_input_and_collects_output(tmp_path: Path):
    script = tmp_path / "main.py"
    script.write_text("import json, os; data=json.load(open(os.environ['RPA_INPUT_FILE'])); json.dump({'ok': data['value'] + 1}, open(os.environ['RPA_OUTPUT_FILE'], 'w')); print('done')", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {"value": 2}, tmp_path / "work"))
    assert result["status"] == "SUCCEEDED"
    assert result["output"] == {"ok": 3}
    assert client.logs[0]["log_source"] == "PROCESS"
    assert client.completed[0]["exitCode"] == 0
    assert client.states[:2] == ["PREPARING", "RUNNING"]


def test_runner_downloads_claimed_package_and_uses_manifest_entrypoint(tmp_path: Path):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("src/main.py", "import json, os; json.dump({'ok': True}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))")
        archive.writestr("requirements.lock", "")
    client = DownloadingClient(stream.getvalue())
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "unused", None, {}, tmp_path / "work"))
    assert result["status"] == "SUCCEEDED"
    assert result["output"] == {"ok": True}


def test_runner_rejects_result_that_does_not_match_schema(tmp_path: Path):
    script = tmp_path / "main.py"
    script.write_text("import json, os; json.dump({'ok': 'wrong'}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {}, tmp_path / "work", {"type": "object", "properties": {"ok": {"type": "integer"}}}))
    assert result["status"] == "FAILED"
    assert result["errorCode"] == "RESULT_SCHEMA_INVALID"


def test_runner_writes_browser_spec_environment(tmp_path: Path):
    from browser_manager import BrowserInstallation, BrowserManager

    browser = tmp_path / "chrome.exe"
    browser.write_text("browser", encoding="utf-8")
    script = tmp_path / "main.py"
    script.write_text("import json, os; json.dump({'browser': os.environ['RPA_BROWSER_SPEC_FILE']}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"), BrowserManager(lambda: [BrowserInstallation("chrome", browser)], lambda *args, **kwargs: __import__('subprocess').Popen([__import__('sys').executable, '-c', 'pass'])))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {}, tmp_path / "work", {"type": "object"}, {"type": "chrome", "headless": True}))
    assert result["status"] == "SUCCEEDED"
    assert result["output"]["browser"].endswith("browser-spec.json")
