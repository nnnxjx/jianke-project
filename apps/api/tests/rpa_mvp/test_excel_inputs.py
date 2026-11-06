import io
from pathlib import Path
from zipfile import ZipFile

import pytest

from openpyxl import Workbook
from test_rpa_api import make_client


def excel_bytes():
    book = Workbook()
    book.active.append(['商品名称', '数量'])
    book.active.append(['测试商品', 2])
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def create_excel_flow(client, code='excel-demo', legacy=False):
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as z:
        fmt = '' if legacy else '      format: excel\n'
        z.writestr('rpa.yaml', f'code: {code}\nversion: 1.0.0\nruntime:\n  entrypoint: main.py\n  lockfile: requirements.lock\nparameters:\n  type: object\n  required: [excelPath]\n  properties:\n    excelPath:\n      type: string\n{fmt}')
        z.writestr('main.py', 'print("fixture")')
        z.writestr('requirements.lock', '')
    r = client.post('/api/v1/processes/with-version', params={'username': 'alice'}, files={'package': ('flow.zip', stream.getvalue(), 'application/zip')})
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, flow, content=None, filename='商品.xlsx', username='alice'):
    return client.post('/api/v1/task-input-files', params={'username': username}, data={
        'processId': flow['process']['id'], 'expectedVersionId': flow['version']['id'], 'parameterName': 'excelPath'},
        files={'file': (filename, content if content is not None else excel_bytes(), 'application/octet-stream')})


def test_excel_upload_is_bound_to_plan_and_downloaded_only_by_its_execution_lease(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    flow = create_excel_flow(client)
    content = excel_bytes()
    response = upload(client, flow, content)
    assert response.status_code == 201, response.text
    file = response.json()
    assert file['reference'] == f"rpa-file://{file['id']}"
    assert file['fileName'] == '商品.xlsx'
    code = client.post('/api/v1/agents/bind-codes', params={'username': 'alice'}).json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={'code': code, 'name': 'file-worker', 'fingerprint': 'files'}).json()
    plan = client.post('/api/v1/task-plans', params={'username': 'alice'}, json={
        'processId': flow['process']['id'], 'expectedVersionId': flow['version']['id'], 'agentId': agent['agentId'],
        'name': 'Excel任务', 'triggerType': 'IMMEDIATE', 'parameters': {'excelPath': file['reference']}})
    assert plan.status_code == 201, plan.text
    claim = client.post('/api/v1/executions/claim', json={'agentId': agent['agentId']}).json()
    assert claim['parameters']['excelPath'] == file['reference']
    assert claim['inputFiles'][0]['fileId'] == file['id']
    execution = plan.json()['executionId']
    route = f"/api/v1/executions/{execution}/input-files/{file['id']}/download"
    lease = {'agentId': agent['agentId'], 'leaseToken': claim['lease']['token'], 'leaseGeneration': claim['lease']['generation']}
    assert client.post(route, json={**lease, 'leaseToken': 'wrong'}).status_code == 409
    download = client.post(route, json=lease)
    assert download.status_code == 200
    assert download.content == content
    assert client.get(f"/api/v1/executions/{execution}").json()["status"] == "RUNNING"
    assert client.delete(f"/api/v1/task-input-files/{file['id']}", params={'username': 'alice'}).json()['code'] == 'INPUT_FILE_IN_USE'


@pytest.mark.parametrize(('filename', 'content', 'code'), [
    ('file.txt', b'hello', 'INPUT_FILE_TYPE_INVALID'),
    ('file.xlsx', b'not an Excel', 'INPUT_FILE_CONTENT_INVALID'),
    ('file.xls', b'not an Excel', 'INPUT_FILE_CONTENT_INVALID'),
    ('empty.xlsx', b'', 'INPUT_FILE_SIZE_INVALID'),
    ('large.xlsx', b'x' * (20 * 1024 * 1024 + 1), 'INPUT_FILE_SIZE_INVALID'),
], ids=['extension', 'fake-xlsx', 'fake-xls', 'empty', 'oversize'])
def test_upload_rejects_bad_excel_before_writing_objects(tmp_path, monkeypatch, filename, content, code):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    flow = create_excel_flow(client)
    response = upload(client, flow, content, filename)
    assert response.status_code == 422
    assert response.json()['code'] == code
    if (tmp_path / 'executions').exists():
        assert not list((tmp_path / 'executions').rglob('*.*'))


def test_file_cannot_be_used_for_another_version_or_another_username(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    flow = create_excel_flow(client)
    file = upload(client, flow).json()
    other = create_excel_flow(client, 'another-flow')
    base = {'processId': flow['process']['id'], 'agentId': 'A' * 26, 'name': 'file', 'triggerType': 'IMMEDIATE', 'parameters': {'excelPath': file['reference']}}
    wrong_user = client.post('/api/v1/task-plans', params={'username': 'bob'}, json=base)
    assert wrong_user.json()['code'] == 'INPUT_FILE_OWNER_MISMATCH'
    wrong_version = client.post('/api/v1/task-plans', params={'username': 'alice'}, json={**base, 'processId': other['process']['id']})
    assert wrong_version.json()['code'] == 'INPUT_FILE_BINDING_INVALID'
    assert client.get('/api/v1/task-plans').json()['items'] == []
    assert client.delete(f"/api/v1/task-input-files/{file['id']}", params={'username': 'bob'}).json()['code'] == 'INPUT_FILE_OWNER_MISMATCH'
    assert client.delete(f"/api/v1/task-input-files/{file['id']}", params={'username': 'alice'}).status_code == 200


def test_legacy_excel_path_and_real_xls_upload_are_supported(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    flow = create_excel_flow(client, legacy=True)
    fixture = Path(__file__).resolve().parents[1] / 'fixtures/input-rows.xls'
    response = upload(client, flow, fixture.read_bytes(), '商品.xls')
    assert response.status_code == 201, response.text


@pytest.mark.parametrize(('field', 'code'), [
    ({'title': '缺少类型'}, 'PARAMETER_TYPE_REQUIRED'),
    ({'type': 'excel'}, 'PARAMETER_SCHEMA_INVALID'),
    ({'type': 'integer', 'format': 'excel'}, 'PARAMETER_SCHEMA_INVALID'),
], ids=['missing-type', 'custom-excel-type', 'excel-format-not-string'])
def test_publishing_rejects_untyped_or_invalid_parameter_types(tmp_path, monkeypatch, field, code):
    import yaml
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as z:
        z.writestr('rpa.yaml', yaml.safe_dump({'code': 'typed', 'version': '1.0.0', 'runtime': {
            'entrypoint': 'main.py', 'lockfile': 'requirements.lock'}, 'parameters': {
                'type': 'object', 'properties': {'excelPath': field}}}))
        z.writestr('main.py', 'print("fixture")')
        z.writestr('requirements.lock', '')
    result = client.post('/api/v1/processes/with-version', params={'username': 'alice'}, files={'package': ('flow.zip', stream.getvalue(), 'application/zip')})
    assert result.status_code == 422
    assert result.json()['code'] == code
