from agent_supervisor import AgentSupervisor, SupervisorConfig
from agent_runtime import LocalAgentRunner
from spool import DurableLogQueue
import threading
import time
import hashlib
import io
from pathlib import Path
import sys
from zipfile import ZipFile


class FakeCenter:
    def __init__(self):
        self.calls = []
        self.pending = []

    def heartbeat(self, agent_id, token, **kwargs):
        self.calls.append(('heartbeat', agent_id))
        return {'status': 'ONLINE'}

    def claim(self, agent_id):
        self.calls.append(('claim', agent_id))
        return self.pending.pop(0) if self.pending else None


class FakeRunner:
    def __init__(self): self.runs = []
    def run_claimed(self, claim, spec):
        self.runs.append(spec)
        return {'status': 'SUCCEEDED'}


class BlockingRunner(FakeRunner):
    def __init__(self):
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def run_claimed(self, claim, spec):
        self.runs.append(spec)
        self.started.set()
        self.release.wait(3)
        return {'status': 'SUCCEEDED'}


def test_supervisor_heartbeats_claims_and_runs_one_center_task_per_cycle():
    center = FakeCenter()
    runner = FakeRunner()
    center.pending = [{'execution': {'id': 'e1'}, 'lease': {'token': 'l', 'generation': 1}, 'artifact': {'sha256': 'a' * 64}, 'manifest': {'code': 'flow', 'version': '1.0', 'runtime': {'python': '3.12', 'entrypoint': 'main.py', 'lockfile': 'requirements.lock'}}, 'parameters': {'x': 1}, 'browser': {'type': 'chrome'}}]
    supervisor = AgentSupervisor(center, runner, SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center.test'))
    result = supervisor.run_cycle()
    assert [call[0] for call in center.calls] == ['heartbeat', 'claim']
    assert result['status'] == 'RUNNING'
    assert runner.runs[0].execution_id == 'e1'
    assert runner.runs[0].process_id == 'flow'
    assert runner.runs[0].version_id == '1.0'
    assert runner.runs[0].input_snapshot == {'x': 1}


def test_supervisor_keeps_heartbeating_during_a_long_execution_without_reclaiming():
    center = FakeCenter()
    runner = BlockingRunner()
    center.pending = [{'execution': {'id': 'e1'}, 'lease': {'token': 'l', 'generation': 1}, 'artifact': {'sha256': 'a' * 64}, 'manifest': {'code': 'flow', 'version': '1.0', 'runtime': {'python': '3.12', 'entrypoint': 'main.py'}}, 'parameters': {}, 'browser': {}}]
    supervisor = AgentSupervisor(center, runner, SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center.test'))
    assert supervisor.run_cycle()['status'] == 'RUNNING'
    assert runner.started.wait(1)
    assert supervisor.run_cycle()['status'] == 'BUSY'
    assert [call[0] for call in center.calls] == ['heartbeat', 'claim', 'heartbeat']
    runner.release.set()
    deadline = time.monotonic() + 2
    while supervisor.status['executionStatus'] != 'IDLE' and time.monotonic() < deadline:
        time.sleep(0.01)
    assert supervisor.status['executionStatus'] == 'IDLE'


def test_supervisor_honors_pause_and_busy_state_without_claiming():
    center = FakeCenter()
    runner = FakeRunner()
    supervisor = AgentSupervisor(center, runner, SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center.test'))
    supervisor.set_receive_enabled(False)
    assert supervisor.run_cycle()['status'] == 'PAUSED'
    supervisor.set_receive_enabled(True)
    supervisor.set_execution_status('RUNNING')
    assert supervisor.run_cycle()['status'] == 'BUSY'
    assert center.calls == [('heartbeat', 'a1'), ('heartbeat', 'a1')]


def test_heartbeat_failure_marks_offline_and_next_success_recovers_status():
    center = FakeCenter()
    runner = FakeRunner()
    supervisor = AgentSupervisor(center, runner, SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center.test'))
    original = center.heartbeat
    center.heartbeat = lambda *args, **kwargs: (_ for _ in ()).throw(OSError('offline'))
    try:
        supervisor.run_cycle()
    except OSError:
        pass
    assert supervisor.status['agentStatus'] == 'OFFLINE'
    center.heartbeat = original
    assert supervisor.run_cycle()['status'] == 'IDLE'
    assert supervisor.status['agentStatus'] == 'ONLINE'


def test_supervisor_does_not_claim_when_interactive_desktop_session_is_missing():
    center = FakeCenter()
    supervisor = AgentSupervisor(center, FakeRunner(), SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center.test', interactive_session=False))
    assert supervisor.run_cycle()['status'] == 'SESSION_UNAVAILABLE'
    assert center.calls == [('heartbeat', 'a1')]


def test_invalid_claim_response_is_failed_and_diagnostic_survives_next_heartbeat():
    class Center(FakeCenter):
        def __init__(self):
            super().__init__()
            self.completed = []
            self.pending = [{'execution': {'id': 'exec-invalid'}, 'lease': {'token': 'lease', 'generation': 1}}]

        def complete(self, execution_id, lease, payload, agent_id):
            self.completed.append((execution_id, payload, agent_id))

    center = Center()
    supervisor = AgentSupervisor(center, FakeRunner(), SupervisorConfig(agent_id='a1', token='token', base_url='https://center'))
    result = supervisor.run_cycle()
    assert result['status'] == 'FAILED'
    assert result['errorCode'] == 'CLAIM_ARTIFACT_HASH_MISSING'
    assert center.completed[0][0] == 'exec-invalid'
    assert center.completed[0][1]['status'] == 'FAILED'
    assert supervisor.status['executionStatus'] == 'IDLE'
    assert supervisor.status['lastError'] == 'CLAIM_ARTIFACT_HASH_MISSING'
    assert supervisor.run_cycle()['status'] == 'IDLE'
    assert supervisor.status['lastError'] == 'CLAIM_ARTIFACT_HASH_MISSING'


def test_claimed_package_runs_and_returns_structured_logs_and_result(tmp_path):
    archive = io.BytesIO()
    with ZipFile(archive, 'w') as package:
        package.writestr('rpa.yaml', 'code: smoke\nversion: 1.0.0\nruntime:\n  python: "3.12"\n  entrypoint: src/main.py\n  lockfile: requirements.lock\n')
        package.writestr('requirements.lock', '')
        package.writestr('src/main.py', "import json,os; print('child-started', flush=True); json.dump({'ok': json.load(open(os.environ['RPA_INPUT_FILE']))['value']}, open(os.environ['RPA_OUTPUT_FILE'],'w'))")
    artifact = archive.getvalue()
    artifact_hash = hashlib.sha256(artifact).hexdigest()

    class Center(FakeCenter):
        def __init__(self):
            super().__init__()
            self.completed = []
            self.logs = []
            self.pending = [{
                'execution': {'id': 'exec-1', 'inputSnapshot': {'value': 7}},
                'lease': {'token': 'lease', 'generation': 1},
                'artifact': {'downloadUrl': '/artifact.zip', 'sha256': artifact_hash},
                'manifest': {'code': 'smoke', 'version': '1.0.0', 'runtime': {'python': '3.12', 'entrypoint': 'src/main.py', 'lockfile': 'requirements.lock'}},
                'parameters': {'value': 7},
                'resultEnabled': True,
                'resultSchema': {'type': 'object', 'required': ['ok']},
                'browser': {},
            }]

        def download(self, path): return artifact
        def send_logs(self, execution_id, entries, lease, agent_id):
            self.logs.extend(entries)
            return {'acknowledgedEventIds': [entry['eventId'] for entry in entries]}
        def status(self, *args, **kwargs): return {}
        def complete(self, execution_id, lease, payload, agent_id): self.completed.append(payload)

    class Environment:
        def __init__(self): self.root = tmp_path / 'env'
        def paths(self, spec):
            package = self.root / spec.process_id / spec.version_id / 'package'
            return package, self.root / spec.process_id / spec.version_id / 'venv'
        def prepare(self, spec, package): return self.root / 'venv', True
        def python_path(self, venv): return Path(sys.executable)

    center = Center()
    config = SupervisorConfig(agent_id='a1', token='machine', base_url='https://center', work_root=tmp_path / 'work', spool_root=tmp_path / 'spool')
    supervisor = AgentSupervisor(center, LocalAgentRunner(center, Environment()), config)
    assert supervisor.run_cycle()['status'] == 'RUNNING'
    deadline = time.monotonic() + 5
    while supervisor.status['executionStatus'] != 'IDLE' and time.monotonic() < deadline:
        time.sleep(0.02)
    assert supervisor.status['executionStatus'] == 'IDLE'
    assert center.completed[0]['status'] == 'SUCCEEDED'
    assert center.completed[0]['output'] == {'ok': 7}
    assert any(log['message'] == 'child-started' and log['logSource'] == 'PROCESS' for log in center.logs)


def test_startup_cycle_replays_unacknowledged_logs_and_completion_before_claim(tmp_path):
    queue = DurableLogQueue(tmp_path / 'spool' / 'logs.sqlite3')
    lease = {'token': 'original-lease', 'generation': 4}
    queue.register_lease('old-execution', 'a1', lease)
    queue.append('old-execution', {'eventId': 'old-log', 'logSource': 'PROCESS', 'message': 'after restart'})
    queue.save_completion('old-execution', 'a1', lease, {'status': 'SUCCEEDED', 'exitCode': 0, 'output': {'ok': True}})

    class RecoveryCenter(FakeCenter):
        def __init__(self):
            super().__init__()
            self.replayed_logs = []
            self.replayed_results = []
        def send_logs(self, execution_id, entries, replay_lease, agent_id):
            self.replayed_logs.append((execution_id, replay_lease, agent_id, entries))
            return {'acknowledgedEventIds': [entry['eventId'] for entry in entries]}
        def complete(self, execution_id, replay_lease, payload, agent_id):
            self.replayed_results.append((execution_id, replay_lease, agent_id, payload))

    center = RecoveryCenter()
    config = SupervisorConfig(agent_id='a1', token='machine-token', base_url='https://center', spool_root=tmp_path / 'spool')
    supervisor = AgentSupervisor(center, FakeRunner(), config)
    assert supervisor.run_cycle()['status'] == 'IDLE'
    assert center.replayed_logs[0] == ('old-execution', lease, 'a1', [{'eventId': 'old-log', 'logSource': 'PROCESS', 'message': 'after restart'}])
    assert center.replayed_results[0][0:3] == ('old-execution', lease, 'a1')
    assert center.replayed_results[0][3]['output'] == {'ok': True}
    assert queue.pending_executions() == []
    assert queue.pending_completions() == []
