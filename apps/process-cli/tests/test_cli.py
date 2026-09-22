import io
import json
from zipfile import ZipFile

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

    def fake_post(url, *, data, files, headers, timeout):
        captured.update(url=url, data=data, headers=headers, timeout=timeout)
        return Response()

    monkeypatch.setattr("rpa_process_cli.__main__.requests.post", fake_post)
    args = type("Args", (), {"package": package, "api": "http://api/", "username": "alice", "timeout": 3})()
    assert cmd_create(args) == 0
    assert captured["url"] == "http://api/api/v1/processes/with-version"
    assert captured["data"]["code"] == "demo"
    assert captured["data"]["version"] == "1.0.0"
    assert "--name" not in capsys.readouterr().out
