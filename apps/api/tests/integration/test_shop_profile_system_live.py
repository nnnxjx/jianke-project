"""Nacos MySQL/COS + actual HTTP + Python child + Chrome, isolated from business shops.

This verifies the execution protocol, not the installed Tauri host or a merchant login.
"""
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
import uvicorn
import yaml
from fastapi.responses import HTMLResponse

from test_shop_profile_mysql import shop_mysql_engine


WORKFLOW = '''import json,os,sys
from pathlib import Path
from rpa_sdk import browser
with browser.open({'headless':True,'keepOpen':False,'executablePath':os.environ['TEST_CHROME']}) as session:
    session.page.get(os.environ['TEST_PAGE'])
    marker=session.page.run_js("return localStorage.getItem('test-login-marker')")
    if sys.argv[1]=='first':
        assert marker is None
        session.page.run_js("localStorage.setItem('test-login-marker','shop003')")
    else:
        assert marker=='shop003'
print('SHOP_PROFILE_WORKFLOW_OK',flush=True)
'''


@pytest.mark.skipif(os.getenv('RPA_RUN_SHOP_SYSTEM_LIVE')!='1',reason='opt-in isolated Nacos MySQL/COS and local Chrome')
def test_shop_profile_actual_http_cos_process_and_browser(tmp_path,shop_mysql_engine):
    from app.db import runtime_settings
    from app.main import create_app
    from app.otp.repository import OtpRepository
    from app.otp.schema import metadata as otp_metadata
    from app.rpa_platform.schema import metadata
    from app.rpa_platform.repository import RpaPlatformRepository
    from app.rpa_platform.storage import CosObjectStorage

    otp_metadata.create_all(shop_mysql_engine)
    metadata.create_all(shop_mysql_engine)
    cfg=runtime_settings()
    run=uuid4().hex
    class Catalogue(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.end_headers()
            self.wfile.write(json.dumps({'success':True,'data':[{'platform':'tmall','platformName':'Tmall',
                'items':[{'originType':'003','shopName':'Isolated test shop','channelCode':''}]}]}).encode())
        def log_message(self,*args):pass
    catalogue=ThreadingHTTPServer(('127.0.0.1',0),Catalogue)
    catalogue_thread=threading.Thread(target=catalogue.serve_forever,daemon=True);catalogue_thread.start()
    settings=replace(cfg,scheduler_enabled=False,shop_directory_enabled=True,
        shop_directory_url=f'http://127.0.0.1:{catalogue.server_port}/listShops',
        shop_directory_username='test',shop_directory_password='test',
        storage_artifact_prefix=cfg.storage_artifact_prefix.rstrip('/')+'/shop-profile-validation/'+run+'/',
        storage_execution_prefix=cfg.storage_execution_prefix.rstrip('/')+'/shop-profile-validation/'+run+'/')
    otp=OtpRepository(shop_mysql_engine);otp.runtime_settings=settings
    app=create_app(otp,rpa_repository=RpaPlatformRepository(shop_mysql_engine))
    @app.get('/__isolated_profile_test')
    def page():return HTMLResponse('<html><title>isolated profile test</title></html>')
    listener=socket.socket();listener.bind(('127.0.0.1',0))
    port=listener.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',lifespan='off'))
    host=threading.Thread(target=lambda:server.run(sockets=[listener]),daemon=True);host.start()
    deadline=time.monotonic()+15
    while not server.started:
        assert time.monotonic()<deadline,'HTTP test host did not start'
        time.sleep(0.05)
    base=f'http://127.0.0.1:{port}'
    store=CosObjectStorage(secret_id=cfg.storage_secret_id,secret_key=cfg.storage_secret_key,
        region=cfg.storage_region,bucket=cfg.storage_bucket,endpoint=cfg.storage_endpoint)
    keys=[]
    user=Path(os.environ['TEMP'])/('rpa-sys-'+run[:8]);user.mkdir()
    assert user.parent.resolve()==Path(os.environ['TEMP']).resolve()
    try:
        with httpx.Client(base_url=base,timeout=30) as client:
            def bind(name):
                code=client.post('/api/v1/agents/bind-codes',params={'username':'tester'}).json()['code']
                return client.post('/api/v1/agents/bind/complete',json={'code':code,'name':name,'fingerprint':name+run}).json()['agentId']
            agent=bind('agent-a');other=bind('agent-b');processes=[]
            for name in ('first','second'):
                package=io.BytesIO()
                manifest={'code':'isolated-'+name,'version':'1.0.0','runtime':{'python':'3.12','entrypoint':'main.py','lockfile':'requirements.lock'},
                    'parameters':{'type':'object'},'browser':{'managedProfileSupported':True,'supportedTypes':['chrome']},'shopContext':{'platformCode':'tmall'}}
                with ZipFile(package,'w') as archive:
                    archive.writestr('rpa.yaml',yaml.safe_dump(manifest));archive.writestr('requirements.lock','');archive.writestr('main.py',WORKFLOW)
                response=client.post('/api/v1/processes/with-version',params={'username':'tester'},files={'package':('test.zip',package.getvalue(),'application/zip')})
                assert response.status_code==201,response.text
                process_id=response.json()['process']['id'];processes.append(process_id)
                version=client.get(f'/api/v1/processes/{process_id}/versions').json()['items'][0]
                keys.append(version['artifactKey'])
                assert client.patch(f'/api/v1/processes/{process_id}/routing',params={'username':'tester'},json={
                    'policy':'SHOP_AFFINITY','config':{'platform':'tmall','browserType':'chrome'},'expectedRevision':1}).status_code==200
            profile_ids=[]
            for index,process_id in enumerate(processes):
                task=client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003','agentId':agent,'requestId':'isolated-'+str(index)})
                assert task.status_code==201,task.text
                assert client.post('/api/v1/executions/claim',json={'agentId':other}).json()['execution'] is None
                claimed=client.post('/api/v1/executions/claim',json={'agentId':agent}).json()
                execution_id=claimed['execution']['id']
                profile_ids.append(claimed['browser']['profileId'])
                artifact=client.get(claimed['artifact']['downloadUrl'])
                assert artifact.status_code==200
                import hashlib
                assert hashlib.sha256(artifact.content).hexdigest()==claimed['artifact']['sha256']
                work=tmp_path/str(index);work.mkdir()
                with ZipFile(io.BytesIO(artifact.content)) as archive:archive.extractall(work)
                spec=work/'browser.json';spec.write_text(json.dumps({**claimed['browser'],'serviceScope':base}))
                env={**os.environ,'LOCALAPPDATA':str(user),'RPA_BROWSER_SPEC_FILE':str(spec),
                    'PYTHONPATH':str(Path(__file__).resolve().parents[3]/'rpa-sdk/src'),
                    'TEST_CHROME':'C:/Program Files/Google/Chrome/Application/chrome.exe','TEST_PAGE':base+'/__isolated_profile_test'}
                result=subprocess.run([sys.executable,str(work/'main.py'),'first' if index==0 else 'second'],cwd=work,env=env,
                    capture_output=True,text=True,timeout=60)
                assert result.returncode==0,result.stdout+result.stderr
                assert 'SHOP_PROFILE_WORKFLOW_OK' in result.stdout
                lease={'agentId':agent,'leaseToken':claimed['lease']['token'],'leaseGeneration':claimed['lease']['generation']}
                assert client.post(f'/api/v1/executions/{execution_id}/logs:batch',json={**lease,'entries':[{
                    'eventId':'workflow-'+str(index),'logSource':'PROCESS','level':'INFO','message':'SHOP_PROFILE_WORKFLOW_OK','event':'profile.test'}]}).status_code==200
                assert client.post(f'/api/v1/executions/{execution_id}/complete',json={**lease,'status':'SUCCEEDED','exitCode':0}).status_code==200
                assert client.get(f'/api/v1/executions/{execution_id}').json()['status']=='SUCCEEDED'
                assert 'SHOP_PROFILE_WORKFLOW_OK' in client.get(f'/api/v1/executions/{execution_id}/logs').text
            assert profile_ids[0]==profile_ids[1]
            assert len(client.get('/api/v1/shop-agent-bindings').json()['items'])==1
    finally:
        server.should_exit=True;host.join(timeout=15);listener.close()
        catalogue.shutdown();catalogue.server_close();catalogue_thread.join()
        for key in keys:
            assert '/shop-profile-validation/'+run+'/' in key
            store.delete(key)
        # Test profile only; support long Chromium extension paths on Windows.
        import shutil
        cleanup='\\\\?\\'+str(user) if os.name=='nt' else str(user)
        for attempt in range(10):
            try:shutil.rmtree(cleanup);break
            except FileNotFoundError:break
            except OSError:
                if attempt==9:raise
                time.sleep(0.5)
