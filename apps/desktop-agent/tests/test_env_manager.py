from pathlib import Path

from env_manager import EnvironmentManager, EnvironmentSpec


def fake_uv(command, **kwargs):
    from pathlib import Path
    if "venv" not in command:
        return
    target = Path(command[command.index("venv") + 3])
    target.mkdir(parents=True, exist_ok=True)
    (target / "Scripts").mkdir(exist_ok=True)
    (target / "Scripts/python.exe").write_text("fake", encoding="utf-8")


def make_manager(tmp_path):
    value = EnvironmentManager(tmp_path, runner=fake_uv)
    return value


def prepare(manager, spec):
    package, _ = manager.paths(spec)
    package.mkdir(parents=True, exist_ok=True)
    (package / "requirements.lock").write_text("", encoding="utf-8")
    return manager.prepare(spec)


def spec(version: str, lock: str = "lock-1", artifact: str = "artifact-1"):
    return EnvironmentSpec("tmall-prescription", version, "3.12.4", lock, artifact)


def test_each_process_version_gets_its_own_venv(tmp_path: Path):
    manager = make_manager(tmp_path)

    first, reused_first = prepare(manager, spec("1.0.0"))
    second, reused_second = prepare(manager, spec("1.1.0"))

    assert first != second
    assert first.name == "venv"
    assert second.name == "venv"
    assert reused_first is False
    assert reused_second is False


def test_same_version_reuses_only_matching_hashes(tmp_path: Path):
    manager = make_manager(tmp_path)

    first, reused_first = prepare(manager, spec("1.0.0"))
    again, reused_again = prepare(manager, spec("1.0.0"))
    changed, reused_changed = prepare(manager, spec("1.0.0", lock="lock-2"))

    assert first == again == changed
    assert reused_first is False
    assert reused_again is True
    assert reused_changed is False


def test_lock_sync_runs_from_lockfile_directory_for_relative_wheels(tmp_path: Path):
    calls = []

    def capture(command, **kwargs):
        calls.append((command, kwargs))
        return fake_uv(command, **kwargs)

    manager = EnvironmentManager(tmp_path / 'runtime', runner=capture)
    package, _ = manager.paths(spec('1.0.0'))
    package.mkdir(parents=True)
    lockfile = package / 'requirements.lock'
    lockfile.write_text('./resources/wheels/rpa_sdk-0.2.0-py3-none-any.whl\n', encoding='utf-8')
    resources = package / 'resources' / 'wheels'
    resources.mkdir(parents=True)
    (resources / 'rpa_sdk-0.2.0-py3-none-any.whl').write_bytes(b'wheel')

    manager.prepare(spec('1.0.0'), package)

    sync_call = next((command, kwargs) for command, kwargs in calls if 'sync' in command)
    assert Path(sync_call[1]['cwd']) == package
