from pathlib import Path

from env_manager import EnvironmentManager, EnvironmentSpec


def spec(version: str, lock: str = "lock-1", artifact: str = "artifact-1"):
    return EnvironmentSpec("tmall-prescription", version, "3.12.4", lock, artifact)


def test_each_process_version_gets_its_own_venv(tmp_path: Path):
    manager = EnvironmentManager(tmp_path)

    first, reused_first = manager.prepare(spec("1.0.0"))
    second, reused_second = manager.prepare(spec("1.1.0"))

    assert first != second
    assert first.name == "venv"
    assert second.name == "venv"
    assert reused_first is False
    assert reused_second is False


def test_same_version_reuses_only_matching_hashes(tmp_path: Path):
    manager = EnvironmentManager(tmp_path)

    first, reused_first = manager.prepare(spec("1.0.0"))
    again, reused_again = manager.prepare(spec("1.0.0"))
    changed, reused_changed = manager.prepare(spec("1.0.0", lock="lock-2"))

    assert first == again == changed
    assert reused_first is False
    assert reused_again is True
    assert reused_changed is False
