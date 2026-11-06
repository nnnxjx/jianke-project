import io
import json
from zipfile import ZipFile
import pytest
import yaml
from test_rpa_api import make_client


def build_package(outputs=None, include_outputs=False, schema=None):
    manifest={'code':'result-mode','version':'1.0.0',
              'runtime':{'python':'3.12','entrypoint':'src/main.py','lockfile':'requirements.lock'}}
    if include_outputs: manifest['outputs']=outputs
    buffer=io.BytesIO()
    with ZipFile(buffer,'w') as archive:
        archive.writestr('rpa.yaml',yaml.safe_dump(manifest))
        archive.writestr('src/main.py',"print('logs-only')")
        archive.writestr('requirements.lock','')
        if schema is not None: archive.writestr('schemas/result.json',json.dumps(schema))
    return buffer.getvalue()


@pytest.mark.parametrize('enabled',[False,True])
def test_result_mode_flows_from_upload_to_claim_and_completion_snapshot(enabled):
    client=make_client()
    schema={'type':'object','required':['value']} if enabled else None
    raw=build_package({'enabled':True},True,schema) if enabled else build_package()
    files={'package':('flow.zip',raw,'application/zip')}
    preview=client.post('/api/v1/processes/package/inspect',files=files)
    assert preview.status_code==200
    assert preview.json()['resultEnabled'] is enabled
    assert preview.json()['resultSchema']==schema
    created=client.post('/api/v1/processes/with-version',params={'username':'result-test'},files=files)
    assert created.status_code==201
    version=created.json()['version']
    assert version['resultEnabled'] is enabled
    assert version['resultSchema']==schema
    code=client.post('/api/v1/agents/bind-codes',params={'username':'result-test'}).json()['code']
    bound=client.post('/api/v1/agents/bind/complete',json={'code':code,'name':'result-machine','fingerprint':'result-machine'}).json()
    plan=client.post('/api/v1/task-plans',params={'username':'result-test'},
        json={'processId':created.json()['process']['id'],'agentId':bound['agentId'],
              'name':'result-mode','triggerType':'IMMEDIATE'}).json()
    claim=client.post('/api/v1/executions/claim',json={'agentId':bound['agentId']}).json()
    assert claim['resultEnabled'] is enabled
    assert claim['resultSchema']==schema
    body={'agentId':bound['agentId'],'leaseToken':claim['lease']['token'],
          'leaseGeneration':claim['lease']['generation'],'status':'SUCCEEDED','exitCode':0,
          'output':{'value':42}}
    response=client.post(f"/api/v1/executions/{plan['executionId']}/complete",json=body)
    assert response.status_code==200
    execution=client.get(f"/api/v1/executions/{plan['executionId']}").json()
    assert execution['status']=='SUCCEEDED'
    assert execution['outputSnapshot']==({'value':42} if enabled else None)


def test_bad_outputs_switch_has_stable_api_error_before_creation():
    client=make_client()
    response=client.post('/api/v1/processes/with-version',params={'username':'result-test'},
        files={'package':('flow.zip',build_package({'enabled':'false'},True),'application/zip')})
    assert response.status_code==422
    assert response.json()['code']=='OUTPUTS_CONFIG_INVALID'
    assert client.get('/api/v1/processes').json()['items']==[]
