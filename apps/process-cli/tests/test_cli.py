import io
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from rpa_process_cli.__main__ import cmd_create, read_package


def make_package(path):
    with ZipFile(path, "w") as archive:
        archive.writestr("rpa.yaml", "code: demo\nversion: 1.0.0\nname: 演示流程\nruntime:\n  entrypoint: src/main.py\n  lockfile: requirements.lock\noutputs:\n  resultSchema: schemas/result.json\n")
        archive.writestr("src/main.py", "print('ok')")
        archive.writestr("requirements.lock", "")
        archive.writestr("schemas/result.json", json.dumps({"type": "object"}))


def test_read_package_extracts_manifest_identity_and_hash(tmp_path):
    package = tmp_path / "demo.zip"
    make_package(package)
    manifest, digest, size = read_package(package)
    assert manifest["code"] == "demo"
    assert manifest["version"] == "1.0.0"
    assert manifest["name"] == "演示流程"
    assert len(digest) == 64
    assert size == package.stat().st_size


def test_create_submits_manifest_metadata_without_override_flags(tmp_path, monkeypatch, capsys):
    package = tmp_path / "demo.zip"
    make_package(package)
    captured = {}

    class Response:
        ok = True

        def json(self):
            return {"process": {"code": "demo"}}

    def fake_post(url, *, params, data, files, timeout):
        captured.update(url=url, params=params, data=data, files=files, timeout=timeout)
        return Response()

    monkeypatch.setattr("rpa_process_cli.__main__.requests.post", fake_post)
    args = type("Args", (), {"package": package, "api": "http://api/", "username": "alice", "timeout": 3})()
    assert cmd_create(args) == 0
    assert captured["url"] == "http://api/api/v1/processes/with-version"
    assert captured["params"] == {"username": "alice"}
    assert captured["data"]["code"] == "demo"
    assert captured["data"]["version"] == "1.0.0"
    assert "--name" not in capsys.readouterr().out


@pytest.mark.parametrize('working_directory', ['repository', 'project', 'external'])
def test_source_launcher_validates_package_without_install_or_pythonpath(tmp_path, working_directory):
    project = Path(__file__).resolve().parents[1]
    package = tmp_path / 'demo.zip'
    make_package(package)
    cwd = {'repository': project.parents[1], 'project': project, 'external': tmp_path}[working_directory]
    environment = {k: v for k, v in os.environ.items() if k not in {'PYTHONPATH', 'PYTHONHOME'}}
    result = subprocess.run([sys.executable, str(project / 'rpa-process.py'), 'validate', str(package)],
                            cwd=cwd, env={**environment, 'PYTHONIOENCODING': 'utf-8'},
                            capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['code'] == 'demo'
    assert payload['version'] == '1.0.0'
    assert payload['name'] == '演示流程'
    assert payload['size'] == package.stat().st_size
