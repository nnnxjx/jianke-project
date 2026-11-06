import pytest
import subprocess
import sys

from agent_service import AgentServicePaths, InstanceAlreadyRunning, SingleInstanceLock


def test_service_paths_create_separate_persistent_runtime_directories(tmp_path):
    paths = AgentServicePaths.from_root(tmp_path / 'agent-data')
    paths.ensure()
    assert paths.root.is_dir()
    assert paths.config.is_dir()
    assert paths.logs.is_dir()
    assert paths.spool.is_dir()
    assert paths.journal.is_dir()
    assert paths.work.is_dir()
    assert paths.packages.is_dir()
    assert paths.envs.is_dir()


def test_only_one_service_instance_can_hold_the_lock(tmp_path):
    path = tmp_path / 'agent.lock'
    first = SingleInstanceLock(path)
    second = SingleInstanceLock(path)
    first.acquire()
    try:
        with pytest.raises(InstanceAlreadyRunning):
            second.acquire()
    finally:
        first.release()
    second.acquire()
    second.release()


def test_instance_lock_is_exclusive_across_processes_and_released_on_exit(tmp_path):
    path = tmp_path / 'agent.lock'
    code = "from agent_service import SingleInstanceLock; import sys; lock=SingleInstanceLock(sys.argv[1]); lock.acquire(); print('acquired'); lock.release()"
    lock = SingleInstanceLock(path)
    lock.acquire()
    try:
        denied = subprocess.run([sys.executable, '-c', code, str(path)], capture_output=True, text=True)
        assert denied.returncode != 0
        assert 'AGENT_ALREADY_RUNNING' in denied.stderr
    finally:
        lock.release()
    acquired = subprocess.run([sys.executable, '-c', code, str(path)], capture_output=True, text=True)
    assert acquired.returncode == 0
    assert acquired.stdout.strip() == 'acquired'
