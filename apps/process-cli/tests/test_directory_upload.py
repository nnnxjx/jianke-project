from email.parser import BytesParser
from email.policy import default
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from zipfile import ZipFile

import pytest

from rpa_process_cli.__main__ import cmd_create, read_package

def make_process(root):
    root.mkdir()
    (root / 'src').mkdir()
    (root / 'schemas').mkdir()
    (root / 'resources').mkdir()
    (root / 'rpa.yaml').write_text('code: folder-demo\nversion: 1.0.0\nname: 目录流程\nruntime:\n  python: "3.12"\n  entrypoint: src/main.py\n  lockfile: requirements.lock\noutputs:\n  enabled: true\n  resultSchema: schemas/result.json\n', encoding='utf-8')
    (root / 'src/main.py').write_text("print('你好')", encoding='utf-8')
    (root / 'schemas/result.json').write_text('{"type":"object"}', encoding='utf-8')
    (root / 'requirements.lock').write_text('', encoding='utf-8')
    (root / 'resources/说明.txt').write_text('资源', encoding='utf-8')
    return root


def launch(*args, cwd):
    launcher = Path(__file__).resolve().parents[1] / 'rpa-process.py'
    env = {k: v for k, v in os.environ.items() if k not in {'PYTHONPATH', 'PYTHONHOME'}}
    return subprocess.run([sys.executable, str(launcher), *map(str, args)], cwd=cwd,
                          env={**env, 'PYTHONIOENCODING': 'utf-8'}, capture_output=True,
                          text=True, encoding='utf-8', timeout=20)


@pytest.mark.parametrize('command', ['create', 'publish'])
@pytest.mark.parametrize('username', ['alice', '陶森'])
def test_create_directory_uploads_valid_zip_with_manifest_at_root(tmp_path, command, username):
    folder = make_process(tmp_path / '项目目录')
    captured = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            content = self.rfile.read(int(self.headers['Content-Length']))
            message = BytesParser(policy=default).parsebytes(
                ('Content-Type: ' + self.headers['Content-Type'] + '\r\nMIME-Version: 1.0\r\n\r\n').encode() + content)
            from urllib.parse import parse_qs, urlsplit
            parsed = urlsplit(self.path)
            captured['path'] = parsed.path
            captured['username'] = parse_qs(parsed.query).get('username', [None])[0]
            captured['fields'] = {}
            for part in message.iter_parts():
                name = part.get_param('name', header='content-disposition')
                if name == 'package':
                    captured['zip'] = part.get_payload(decode=True)
                    captured['filename'] = part.get_filename()
                else:
                    captured['fields'][name] = part.get_payload(decode=True).decode('utf-8')
            self.send_response(201)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"process":{"code":"folder-demo"}}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = launch(command, '--api', f'http://127.0.0.1:{server.server_port}',
                        '--package', folder, '--username', username, cwd=tmp_path)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert result.returncode == 0, result.stderr
    assert captured['path'] == '/api/v1/processes/with-version'
    assert captured['username'] == username
    assert captured['fields']['code'] == 'folder-demo'
    assert captured['fields']['name'] == '目录流程'
    assert captured['filename'].endswith('.zip')
    with ZipFile(io.BytesIO(captured['zip'])) as archive:
        assert set(archive.namelist()) == {'rpa.yaml', 'requirements.lock', 'schemas/result.json', 'src/main.py', 'resources/说明.txt'}
        assert archive.read('resources/说明.txt').decode('utf-8') == '资源'
    payload = json.loads(result.stdout)
    assert payload['localArtifactSha256'] == hashlib.sha256(captured['zip']).hexdigest()
    assert payload['localArtifactSize'] == len(captured['zip'])
    validation = launch('validate', folder, cwd=tmp_path)
    assert validation.returncode == 0, validation.stderr
    assert json.loads(validation.stdout)['sha256'] == payload['localArtifactSha256']
    assert not list(folder.glob('*.zip'))


@pytest.mark.parametrize('upload_outcome', ['success', 'api-error', 'network-error'])
def test_directory_upload_excludes_generated_files_and_cleans_temporary_zip_on_all_outcomes(tmp_path, monkeypatch, upload_outcome):
    from argparse import Namespace
    import requests

    folder = make_process(tmp_path / 'flow')
    for name in ['.git', '.venv', 'venv', '__pycache__', '.pytest_cache', 'dist', 'build', 'node_modules']:
        (folder / name).mkdir()
        (folder / name / 'generated.txt').write_text('excluded', encoding='utf-8')
    for name in ['.env', '.env.local', 'module.pyc', 'package.zip']:
        (folder / name).write_text('keep-original', encoding='utf-8')
    (folder / 'resources/embedded.zip').write_bytes(b'business resource archive')
    seen = {}

    class Response:
        ok = upload_outcome == 'success'
        status_code = 500
        def json(self):
            return {'process': {'code': 'folder-demo'}} if self.ok else {'code': 'UPLOAD_FAILED'}

    def receive(url, *, params, data, files, timeout):
        _, stream, mime = files['package']
        seen['path'] = Path(stream.name)
        seen['params'] = params
        assert seen['path'].is_file()
        assert mime == 'application/zip'
        with ZipFile(io.BytesIO(stream.read())) as archive:
            assert set(archive.namelist()) == {'rpa.yaml', 'requirements.lock', 'schemas/result.json', 'src/main.py', 'resources/说明.txt', 'resources/embedded.zip'}
        if upload_outcome == 'network-error':
            raise requests.ConnectionError('test network outage')
        return Response()

    monkeypatch.setattr('rpa_process_cli.__main__.requests.post', receive)
    args = Namespace(package=folder, api='http://api', username='alice', timeout=3)
    if upload_outcome == 'success':
        assert cmd_create(args) == 0
    else:
        with pytest.raises((SystemExit, requests.ConnectionError)):
            cmd_create(args)
    assert not seen['path'].exists()
    assert seen['params'] == {'username': 'alice'}
    assert not seen['path'].parent.exists()
    assert (folder / 'package.zip').read_text(encoding='utf-8') == 'keep-original'


def test_invalid_directory_fails_before_upload_and_preserves_source(tmp_path, monkeypatch):
    from argparse import Namespace
    folder = make_process(tmp_path / 'bad-flow')
    (folder / 'schemas/result.json').unlink()
    def unexpected_upload(*args, **kwargs):
        pytest.fail('an invalid package must not be submitted')
    monkeypatch.setattr('rpa_process_cli.__main__.requests.post', unexpected_upload)
    with pytest.raises(ValueError, match='结果 Schema: schemas/result.json'):
        cmd_create(Namespace(package=folder, api='http://api', username='alice', timeout=3))
    assert (folder / 'rpa.yaml').exists()
    assert not list(folder.glob('*.zip'))


def test_directory_validation_ignores_mtime_and_reports_missing_manifest(tmp_path):
    folder = make_process(tmp_path / 'flow')
    first = read_package(folder)
    os.utime(folder / 'src/main.py', (1000000000, 1000000000))
    assert read_package(folder) == first
    (folder / 'rpa.yaml').unlink()
    with pytest.raises(ValueError, match='根部缺少 rpa.yaml'):
        read_package(folder)


@pytest.mark.parametrize('link_kind', ['file', 'directory'])
def test_directory_does_not_follow_links_outside_source(tmp_path, link_kind):
    folder = make_process(tmp_path / 'flow')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret.txt').write_text('outside-source', encoding='utf-8')
    link = folder / 'resources' / 'linked'
    target = outside if link_kind == 'directory' else outside / 'secret.txt'
    try:
        link.symlink_to(target, target_is_directory=link_kind == 'directory')
    except OSError:
        pytest.skip('symlink creation requires Windows developer mode or privilege')
    with pytest.raises(ValueError, match='符号链接或目录联接'):
        read_package(folder)


@pytest.mark.skipif(os.name != 'nt', reason='Windows directory junction behavior')
def test_directory_rejects_windows_junction(tmp_path):
    import _winapi
    folder = make_process(tmp_path / 'flow')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'external.txt').write_text('external', encoding='utf-8')
    _winapi.CreateJunction(str(outside), str(folder / 'resources' / 'junction'))
    with pytest.raises(ValueError, match='目录联接'):
        read_package(folder)


@pytest.mark.parametrize(('missing_path', 'role'), [
    ('src/main.py', '入口'),
    ('requirements.lock', 'lock 文件'),
    ('schemas/result.json', '结果 Schema'),
])
def test_validation_names_the_actual_missing_contract_file(tmp_path, missing_path, role):
    folder = make_process(tmp_path / 'flow')
    (folder / missing_path).unlink()
    result = launch('validate', folder, cwd=tmp_path)
    assert result.returncode == 2
    assert f'{role}: {missing_path}' in result.stderr


def test_pdd_source_directory_has_a_valid_publishable_result_contract():
    project = Path(__file__).resolve().parents[3] / 'processes/pdd-non-drug-sale'
    manifest, digest, size = read_package(project)
    assert manifest['code'] == 'pdd-non-drug-sale'
    assert len(digest) == 64 and size > 0
    schema_path = project / manifest['outputs']['resultSchema']
    schema = json.loads(schema_path.read_text(encoding='utf-8'))
    assert set(schema['required']) == {'status', 'items', 'errorCode', 'logOutput', 'executionId'}
    assert schema['properties']['logOutput']['const'] == 'console'
    item = schema['properties']['items']['items']
    assert item['properties']['uploadStatus']['enum'] == ['PENDING', 'SUCCEEDED', 'FAILED', 'SKIPPED', 'NOT_ATTEMPTED']


def test_directory_without_result_schema_validates_when_output_collection_is_not_enabled(tmp_path):
    folder = make_process(tmp_path / 'log-only')
    (folder / 'rpa.yaml').write_text('code: log-only\nversion: 1.0.0\nruntime:\n  python: "3.12"\n  entrypoint: src/main.py\n  lockfile: requirements.lock\n', encoding='utf-8')
    (folder / 'schemas/result.json').unlink()
    checked = launch('validate', folder, cwd=tmp_path)
    assert checked.returncode == 0, checked.stderr
    report = json.loads(checked.stdout)
    assert report['resultEnabled'] is False
    assert report['resultSchema'] is None


@pytest.mark.parametrize('username', ['', '   '])
def test_empty_username_is_rejected_before_network_request(tmp_path, username):
    folder = make_process(tmp_path / 'flow')
    result = launch('create', '--api', 'http://127.0.0.1:1', '--package', folder,
                    '--username', username, cwd=tmp_path)
    assert result.returncode == 2
    assert '用户名不能为空' in result.stderr
    assert 'Connection' not in result.stderr
