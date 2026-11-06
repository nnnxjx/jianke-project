import json

import pytest
import yaml

from test_directory_upload import make_process, launch


@pytest.mark.parametrize('outputs',['absent',{}, {'enabled':False}, {'resultSchema':'schemas/result.json'}])
def test_cli_accepts_log_only_directory_without_schema(tmp_path,outputs):
    folder=make_process(tmp_path/'flow')
    manifest=yaml.safe_load((folder/'rpa.yaml').read_text(encoding='utf-8'))
    manifest.pop('outputs', None)
    if outputs != 'absent': manifest['outputs']=outputs
    (folder/'rpa.yaml').write_text(yaml.safe_dump(manifest),encoding='utf-8')
    (folder/'schemas/result.json').unlink()
    result=launch('validate',folder,cwd=tmp_path)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['code']=='folder-demo'


def test_cli_enabled_results_require_schema_and_false_ignores_invalid_schema(tmp_path):
    folder=make_process(tmp_path/'flow')
    manifest=yaml.safe_load((folder/'rpa.yaml').read_text(encoding='utf-8'))
    manifest['outputs']={'enabled':True}
    (folder/'rpa.yaml').write_text(yaml.safe_dump(manifest),encoding='utf-8')
    (folder/'schemas/result.json').unlink()
    result=launch('validate',folder,cwd=tmp_path)
    assert result.returncode==2
    assert '结果 Schema: schemas/result.json' in result.stderr
    manifest['outputs']={'enabled':False}
    (folder/'rpa.yaml').write_text(yaml.safe_dump(manifest),encoding='utf-8')
    (folder/'schemas/result.json').write_text('not-json',encoding='utf-8')
    assert launch('validate',folder,cwd=tmp_path).returncode==0


@pytest.mark.parametrize('outputs',[None, [], {'enabled':'false'}, {'enabled':1}])
def test_cli_rejects_invalid_result_switch(tmp_path,outputs):
    folder=make_process(tmp_path/'flow')
    manifest=yaml.safe_load((folder/'rpa.yaml').read_text(encoding='utf-8'))
    manifest['outputs']=outputs
    (folder/'rpa.yaml').write_text(yaml.safe_dump(manifest),encoding='utf-8')
    result=launch('validate',folder,cwd=tmp_path)
    assert result.returncode==2
    assert 'outputs' in result.stderr
    assert 'true' in result.stderr and 'false' in result.stderr
