"""Run isolated Profile reuse workflows on an explicitly selected existing Agent.

Never rebinds an Agent, updates Nacos, migrates the center DB, or uses shop cookies.
Reports remain local; created test process/task IDs are kept for UI inspection.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from uuid import uuid4
from zipfile import ZipFile,ZIP_DEFLATED

import requests
import yaml

ROOT=Path(__file__).resolve().parents[3]
FIXTURE=ROOT/'apps/desktop-agent/tests/fixtures/desktop_profile_smoke/main.py'


def prepare(folder):
    folder.mkdir(parents=True,exist_ok=True)
    wheel=ROOT/'outputs/shop-profile-validation/DEV-04/wheels/rpa_sdk-0.3.0-py3-none-any.whl'
    if not wheel.is_file():
        raise RuntimeError('Build SDK0.3.0 wheel before running this verification')
    dest=folder/'resources/wheels'/wheel.name
    dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(wheel,dest)
    (folder/'pyproject.toml').write_text('''[project]
name="desktop-profile-validation"
version="1.0.0"
requires-python=">=3.12,<3.13"
dependencies=["rpa-sdk==0.3.0"]
[tool.uv]
package=false
[tool.uv.sources]
rpa-sdk={path="resources/wheels/rpa_sdk-0.3.0-py3-none-any.whl"}
''',encoding='utf-8')
    for args in (['uv','lock'],['uv','export','--format','requirements-txt','--no-dev','--output-file','requirements.lock']):
        result=subprocess.run(args,cwd=folder,capture_output=True,text=True)
        (folder/('lock-build.txt' if args[1]=='lock' else 'lock-export.txt')).write_text(result.stdout+'\n'+result.stderr,encoding='utf-8')
        if result.returncode:
            raise RuntimeError('TEST_PACKAGE_LOCK_FAILED')
    return dest


def package(folder,wheel,code):
    manifest={'code':code,'version':'1.0.0','name':'桌面验收-Profile复用-'+code[-5:],
        'description':'独立测试目录与本地只读页面，不访问商家后台','owner':'陶森',
        'runtime':{'python':'3.12.4','entrypoint':'src/main.py','lockfile':'requirements.lock'},
        'execution':{'mode':'SERIAL','timeoutSeconds':180,'gracefulShutdownSeconds':10},
        'parameters':{'type':'object','required':['stage','runId','pageUrl','profileId','centerUrl'],
            'properties':{k:{'type':'string'} for k in ('stage','runId','pageUrl','profileId','centerUrl')}},
        'outputs':{'enabled':True,'resultSchema':'schemas/result.json'}}
    path=folder/(code+'.zip')
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        z.writestr('rpa.yaml',yaml.safe_dump(manifest,allow_unicode=True))
        z.writestr('src/main.py',FIXTURE.read_bytes())
        z.writestr('schemas/result.json',json.dumps({'type':'object','required':['passed','stage','profileId','profileDir','machine','executionId'],
            'properties':{'passed':{'type':'boolean'},'profileId':{'type':'string'},'stage':{'type':'string'}}}))
        z.write(folder/'requirements.lock','requirements.lock')
        z.write(wheel,'resources/wheels/'+wheel.name)
    return path


def run(args):
    timestamp=datetime.now(timezone.utc).isoformat()
    run_id=uuid4().hex[:16]
    folder=ROOT/'outputs/desktop-agent-validation'/run_id
    wheel=prepare(folder)
    report={'startedAt':timestamp,'center':args.center.rstrip('/'),'agentId':args.agent_id,'runId':run_id,
            'targetName':args.agent_name,'status':'PREPARING','processes':[],'executions':[]}
    report_path=folder/'result.json'
    def save():report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    save()
    http=requests.Session()
    base=report['center']
    def call(method,path,**kwargs):
        response=http.request(method,base+path,timeout=30,allow_redirects=False,**kwargs)
        if response.status_code>=400:
            try:code=response.json().get('code',str(response.status_code))
            except ValueError:code=str(response.status_code)
            raise RuntimeError('CENTER_API_ERROR '+path+' '+code)
        return response.json()
    selected=[a for a in call('GET','/api/v1/agents')['items'] if a['id']==args.agent_id and a['name']==args.agent_name]
    if len(selected)!=1 or selected[0]['status']!='ONLINE' or not selected[0].get('receive_enabled',True):
        raise RuntimeError('SELECTED_AGENT_NOT_READY')
    active=[e for e in call('GET','/api/v1/executions',params={'agentId':args.agent_id,'limit':100})['items'] if e['status'] in ('RUNNING','QUEUED')]
    if active:
        raise RuntimeError('SELECTED_AGENT_HAS_ACTIVE_TASKS')
    profile_id='01'+uuid4().hex.upper()[:24]  # 26-character Crockford-compatible hex subset.
    page_path='/desktop-profile-test/'+run_id
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path!=page_path:
                self.send_response(404);self.end_headers();return
            self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers()
            self.wfile.write(('<html><head><title>桌面 Agent Profile 验收</title></head><body style="font:24px sans-serif;padding:40px">'
                '<h1>桌面 Agent Profile 验收</h1><p>仅本地只读测试页；不操作任何商家店铺。</p><p>Run: '+run_id+'</p></body></html>').encode())
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        for stage in ('write','read'):
            code='desktop-profile-'+run_id+'-'+stage
            path=package(folder,wheel,code)
            with ZipFile(path) as archive:
                manifest=yaml.safe_load(archive.read('rpa.yaml'))
            with path.open('rb') as stream:
                published=call('POST','/api/v1/processes/with-version',params={'username':args.username},
                    data={k:manifest[k] for k in ('code','name','version','description','owner')},
                    files={'package':(path.name,stream,'application/zip')})
            process_id=published['process']['id'];report['processes'].append({'code':code,'id':process_id,'stage':stage});save()
            parameters={'stage':stage,'runId':run_id,'profileId':profile_id,'centerUrl':base,
                        'pageUrl':f'http://127.0.0.1:{server.server_port}'+page_path}
            task=call('POST','/api/v1/task-plans',params={'username':args.username},headers={'X-Request-Id':'desktop-validation-'+run_id+'-'+stage},json={
                'processId':process_id,'agentId':args.agent_id,'name':'桌面验收-'+run_id+'-'+stage,
                'triggerType':'IMMEDIATE','parameters':parameters,'browser':{}})
            execution_id=task['executionId']
            record={'id':execution_id,'planId':task['id'],'stage':stage};report['executions'].append(record)
            report['status']='RUNNING';save()
            print('EXECUTION_CREATED stage='+stage+' id='+execution_id,flush=True)
            deadline=time.monotonic()+args.timeout;last=None
            while time.monotonic()<deadline:
                state=call('GET','/api/v1/executions/'+execution_id)
                if state['status']!=last:
                    last=state['status'];print('EXECUTION_STATE stage='+stage+' status='+last,flush=True)
                record['status']=last;save()
                if last in ('SUCCEEDED','FAILED','CANCELLED'):
                    break
                time.sleep(5)
            record['detail']=state
            record['logs']=call('GET','/api/v1/executions/'+execution_id+'/logs',params={'limit':500})
            save()
            if state['status']!='SUCCEEDED':
                raise RuntimeError('EXECUTION_NOT_SUCCEEDED '+str(state.get('errorCode')))
            output=state.get('outputSnapshot')
            if not isinstance(output,dict) or not output.get('passed') or output.get('profileId')!=profile_id:
                raise RuntimeError('PROFILE_OUTPUT_NOT_VERIFIED')
            record['output']=output
            if stage=='read' and (not output.get('markerReused') or output['profileDir']!=report['executions'][0]['output']['profileDir']):
                raise RuntimeError('PROFILE_NOT_REUSED')
            save()
        report['status']='PASSED';report['finishedAt']=datetime.now(timezone.utc).isoformat();save()
        print('DESKTOP_AGENT_VALIDATION_PASSED profile_reused=True stage_count=2',flush=True)
    except BaseException as error:
        report['status']='FAILED';report['error']=str(error);save();raise
    finally:
        server.shutdown();server.server_close();thread.join()
        # Preserve these exact test IDs for user inspection, stop future use of
        # the test packages by retiring their versions. No unrelated data cleanup.
        for item in report['processes']:
            try:
                versions=call('GET','/api/v1/processes/'+item['id']+'/versions')['items']
                for version in versions:
                    call('PATCH','/api/v1/process-versions/'+version['id']+'/status',params={'username':args.username},json={'status':'RETIRED'})
                item['retired']=True
            except Exception:item['retired']=False
        save()
        print('REPORT '+str(report_path.resolve()),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--center',required=True)
    parser.add_argument('--agent-id',required=True)
    parser.add_argument('--agent-name',required=True)
    parser.add_argument('--username',required=True)
    parser.add_argument('--timeout',type=int,default=600)
    run(parser.parse_args())
