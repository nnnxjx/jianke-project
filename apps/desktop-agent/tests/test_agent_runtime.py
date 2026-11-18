import json
import io
from pathlib import Path
from zipfile import ZipFile
import pytest
import sys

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
            "resultEnabled": True,
        }

    def download(self, path):
        assert path == "/artifact.zip"
        return self.content


def test_runner_passes_input_and_collects_output(tmp_path: Path):
    script = tmp_path / "main.py"
    script.write_text("import json, os; data=json.load(open(os.environ['RPA_INPUT_FILE'])); json.dump({'ok': data['value'] + 1}, open(os.environ['RPA_OUTPUT_FILE'], 'w')); print('done')", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {"value": 2}, tmp_path / "work", result_enabled=True))
    assert result["status"] == "SUCCEEDED"
    assert result["output"] == {"ok": 3}
    assert client.logs[0]["logSource"] == "PROCESS"
    assert client.completed[0]["exitCode"] == 0
    assert client.states[:1] == ["RUNNING"]


def test_runner_downloads_claimed_package_and_uses_manifest_entrypoint(tmp_path: Path):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("src/main.py", "import json, os; json.dump({'ok': True}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))")
        archive.writestr("requirements.lock", "")
    client = DownloadingClient(stream.getvalue())
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "unused", None, {}, tmp_path / "work", result_enabled=True))
    assert result["status"] == "SUCCEEDED"
    assert result["output"] == {"ok": True}


def test_environment_prepare_failure_is_completed_failed_with_platform_log(tmp_path):
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('requirements.lock', '')
        archive.writestr('src/main.py', 'print("must not start")')

    class BrokenEnvironment:
        def paths(self, spec):
            base = tmp_path / 'runtime' / spec.process_id / spec.version_id
            return base / 'package', base / 'venv'
        def prepare(self, spec, package_dir):
            raise RuntimeError('UV_PYTHON_NOT_FOUND')
        def python_path(self, venv):
            raise AssertionError('python path must not be requested')

    client = DownloadingClient(stream.getvalue())
    runner = LocalAgentRunner(client, BrokenEnvironment())
    result = runner.run_once(RunSpec('exec-1', 'agent-1', 'smoke', '1.0.0', '3.12', 'lock', 'artifact', 'src/main.py', {}, tmp_path / 'work', spool_root=tmp_path / 'spool'))
    assert result['status'] == 'FAILED'
    assert result['errorCode'] == 'UV_PYTHON_NOT_FOUND'
    assert client.completed[-1]['status'] == 'FAILED'
    assert any(item['logSource'] == 'PLATFORM' and item['event'] == 'environment.prepare_failed' for item in client.logs)


def test_runner_rejects_result_that_does_not_match_schema(tmp_path: Path):
    script = tmp_path / "main.py"
    script.write_text("import json, os; json.dump({'ok': 'wrong'}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {}, tmp_path / "work", {"type": "object", "properties": {"ok": {"type": "integer"}}}, result_enabled=True))
    assert result["status"] == "FAILED"
    assert result["errorCode"] == "RESULT_SCHEMA_INVALID"


def test_process_exit_code_controls_status_when_result_collection_is_disabled(tmp_path: Path):
    script = tmp_path / "main.py"
    script.write_text("print('completed')", encoding='utf-8')
    client = FakeClient()
    result = LocalAgentRunner(client, EnvironmentManager(tmp_path / 'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work'))
    assert result['status'] == 'SUCCEEDED'
    assert result['output'] is None
    assert result['errorCode'] is None


class DirectPythonEnvironment:
    """Use a real child process without installing another interpreter per case."""
    def __init__(self, root):
        self.root = root
    def paths(self, spec):
        package = self.root / 'package'
        package.mkdir(parents=True, exist_ok=True)
        (package / 'requirements.lock').write_text('', encoding='utf-8')
        return package, self.root / 'venv'
    def prepare(self, spec, package):
        return self.root / 'venv', True
    def python_path(self, venv):
        return Path(sys.executable)


@pytest.mark.parametrize(('enabled','exit_code','content','expected_status','expected_error','expected_output'), [
    (False, 0, 'not-json', 'SUCCEEDED', None, None),
    (False, 4, '{"ok":true}', 'FAILED', 'PROCESS_EXIT_NONZERO', None),
    (True, 0, 'not-json', 'FAILED', 'RESULT_SCHEMA_INVALID', None),
    (True, 0, '{"ok":NaN}', 'FAILED', 'RESULT_SCHEMA_INVALID', None),
    (True, 0, '[]', 'FAILED', 'RESULT_SCHEMA_INVALID', None),
    (True, 0, '{"ok":"wrong"}', 'FAILED', 'RESULT_SCHEMA_INVALID', None),
    (True, 0, '{"ok":true}', 'SUCCEEDED', None, {'ok': True}),
    (True, 4, '{"ok":true}', 'FAILED', 'PROCESS_EXIT_NONZERO', {'ok': True}),
    (True, 4, 'not-json', 'FAILED', 'PROCESS_EXIT_NONZERO', None),
])
def test_result_collection_switch_with_real_process(tmp_path, enabled, exit_code, content, expected_status, expected_error, expected_output):
    script=tmp_path/'main.py'
    script.write_text(
        "import os,sys\nfrom pathlib import Path\nprint('always-collect-logs',flush=True)\n"
        f"Path(os.environ['RPA_OUTPUT_FILE']).write_text({content!r},encoding='utf-8')\n"
        f"raise SystemExit({exit_code})\n", encoding='utf-8')
    client=FakeClient()
    result=LocalAgentRunner(client,DirectPythonEnvironment(tmp_path/'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',
                {'type':'object','required':['ok'],'properties':{'ok':{'type':'boolean'}}},
                result_enabled=enabled))
    assert result['status']==expected_status
    assert result['errorCode']==expected_error
    assert result['output']==expected_output
    assert any(row['message']=='always-collect-logs' for row in client.logs)


def test_nonzero_exit_remains_failed_and_preserves_valid_optional_result(tmp_path: Path):
    script = tmp_path / 'main.py'
    script.write_text("import json,os,sys; json.dump({'ok':True},open(os.environ['RPA_OUTPUT_FILE'],'w')); raise SystemExit(7)", encoding='utf-8')
    client = FakeClient()
    result = LocalAgentRunner(client, EnvironmentManager(tmp_path/'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',
                {'type':'object','required':['ok']},result_enabled=True))
    assert result['status']=='FAILED'
    assert result['errorCode']=='PROCESS_EXIT_NONZERO'
    assert result['output']=={'ok':True}


def test_success_with_enabled_results_and_missing_file_fails(tmp_path: Path):
    script=tmp_path/'main.py'
    script.write_text("print('no output')",encoding='utf-8')
    result=LocalAgentRunner(FakeClient(),EnvironmentManager(tmp_path/'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',
                {'type':'object'},result_enabled=True))
    assert result['status']=='FAILED'
    assert result['errorCode']=='OUTPUT_FILE_MISSING'


@pytest.mark.parametrize('enabled',[False,True])
def test_cancel_and_lease_failure_override_process_exit_and_optional_output(tmp_path,enabled):
    script=tmp_path/'main.py'
    script.write_text("import time; print('running',flush=True); time.sleep(2)",encoding='utf-8')
    cancelled=tmp_path/'cancel'
    cancelled.touch()
    spec=RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'cancel-work',
                 {'type':'object'},cancel_file=cancelled,result_enabled=enabled)
    result=LocalAgentRunner(FakeClient(),DirectPythonEnvironment(tmp_path/'env')).run_once(spec)
    assert result['status']=='CANCELLED'
    assert result['output'] is None

    class LeaseFailureClient(FakeClient):
        def renew(self,*args):
            raise OSError('renew unavailable')

    spec=RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'lost-work',
                 {'type':'object'},renew_interval_seconds=0.01,result_enabled=enabled)
    result=LocalAgentRunner(LeaseFailureClient(),DirectPythonEnvironment(tmp_path/'env')).run_once(spec)
    assert result['status']=='FAILED'
    assert result['errorCode']=='LEASE_RENEW_FAILED'
    assert result['output'] is None


def test_runner_writes_browser_spec_environment(tmp_path: Path):
    from browser_manager import BrowserInstallation, BrowserManager

    browser = tmp_path / "chrome.exe"
    browser.write_text("browser", encoding="utf-8")
    script = tmp_path / "main.py"
    script.write_text("import json, os; json.dump({'browser': os.environ['RPA_BROWSER_SPEC_FILE']}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))", encoding="utf-8")
    client = FakeClient()
    runner = LocalAgentRunner(client, EnvironmentManager(tmp_path / "env"), BrowserManager(lambda: [BrowserInstallation("chrome", browser)], lambda *args, **kwargs: __import__('subprocess').Popen([__import__('sys').executable, '-c', 'pass'])))
    result = runner.run_once(RunSpec("exec-1", "agent-1", "p", "v", "3.12", "l", "a", str(script), {}, tmp_path / "work", {"type": "object"}, {"type": "chrome", "headless": True}, result_enabled=True))
    assert result["status"] == "SUCCEEDED"
    assert result["output"]["browser"].endswith("browser-spec.json")


def test_browser_start_failure_is_reported_as_failed_after_claim(tmp_path):
    class BrokenBrowserManager:
        def start_cdp(self, *args, **kwargs):
            raise RuntimeError('BROWSER_START_FAILED')

    script = tmp_path / 'main.py'
    script.write_text("print('must not start')", encoding='utf-8')
    client = FakeClient()
    runner = LocalAgentRunner(client, DirectPythonEnvironment(tmp_path / 'env'), BrokenBrowserManager())
    result = runner.run_once(RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',browser={'type':'chrome'}))
    assert result['status'] == 'FAILED'
    assert result['errorCode'] == 'BROWSER_START_FAILED'
    assert client.completed[-1]['status'] == 'FAILED'


def test_platform_execution_source_is_passed_to_the_child_process(tmp_path):
    script = tmp_path / 'main.py'
    script.write_text("import json,os; json.dump({'source': os.environ['RPA_EXECUTION_SOURCE']}, open(os.environ['RPA_OUTPUT_FILE'], 'w'))", encoding='utf-8')
    client = FakeClient()
    result = LocalAgentRunner(client, DirectPythonEnvironment(tmp_path / 'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',
                {'type':'object','required':['source'],'properties':{'source':{'type':'string'}}},result_enabled=True))
    assert result['status'] == 'SUCCEEDED'
    assert result['output'] == {'source': 'platform'}


def test_process_stdout_uses_utf8_so_chinese_logs_are_not_replaced(tmp_path):
    script = tmp_path / 'main.py'
    script.write_text(
        "import json,os,sys; "
        "print('中文日志：开始处理商品',flush=True); "
        "json.dump({'encoding':sys.stdout.encoding,'utf8':os.environ.get('PYTHONUTF8'),"
        "'ioEncoding':os.environ.get('PYTHONIOENCODING')},open(os.environ['RPA_OUTPUT_FILE'],'w'))",
        encoding='utf-8')
    client = FakeClient()
    result = LocalAgentRunner(client, DirectPythonEnvironment(tmp_path / 'env')).run_once(
        RunSpec('exec-1','agent-1','p','v','3.12','l','a',str(script),{},tmp_path/'work',
                {'type':'object','required':['encoding','utf8','ioEncoding']},result_enabled=True))
    assert result['status'] == 'SUCCEEDED'
    assert result['output']['encoding'].lower().replace('-', '') == 'utf8'
    assert result['output']['utf8'] == '1'
    assert result['output']['ioEncoding'].lower().replace('-', '').startswith('utf8')
    assert any('中文日志：开始处理商品' in item['message'] for item in client.logs)
    assert all('\ufffd' not in item['message'] for item in client.logs)


def test_runner_uploads_process_logs_while_child_is_still_running(tmp_path):
    import sys
    import time

    class ImmediateEnvironment:
        def paths(self, spec):
            package = tmp_path / 'package'; package.mkdir(exist_ok=True)
            (package / 'requirements.lock').write_text('', encoding='utf-8')
            return package, tmp_path / 'venv'

        def prepare(self, spec, package): return tmp_path / 'venv', True
        def python_path(self, venv): return Path(sys.executable)

    class StreamingClient(FakeClient):
        done = False
        failed_once = False
        def send_logs(self, execution_id, entries, *args):
            assert not self.done, 'logs must arrive before the process exits'
            if not self.failed_once:
                self.failed_once = True
                raise OSError('temporary network outage')
            self.logs.extend(entries)

    script = tmp_path / 'main.py'
    script.write_text("import time; print('started', flush=True); time.sleep(0.8); print('finished', flush=True)", encoding='utf-8')
    client = StreamingClient()
    result = LocalAgentRunner(client, ImmediateEnvironment()).run_once(RunSpec('exec-1', 'agent-1', 'p', 'v', '3.12', 'l', 'a', str(script), {}, tmp_path / 'work', spool_root=tmp_path / 'spool'))
    client.done = True
    assert result['status'] == 'SUCCEEDED'
    assert result['output'] is None
    assert any(row['message'] == 'started' for row in client.logs)
    assert client.failed_once
