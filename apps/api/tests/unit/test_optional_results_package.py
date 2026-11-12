import io
import json
from zipfile import ZipFile

import pytest
import yaml

from app.rpa_platform.package import validate_package


def package(outputs='absent', schema=None):
    manifest = {'code':'optional-demo','version':'1.0.0',
                'runtime':{'entrypoint':'src/main.py','lockfile':'requirements.lock'}}
    if outputs != 'absent':
        manifest['outputs'] = outputs
    out = io.BytesIO()
    with ZipFile(out,'w') as z:
        z.writestr('rpa.yaml',yaml.safe_dump(manifest))
        z.writestr('src/main.py',"print('done')")
        z.writestr('requirements.lock','')
        if schema is not None:
            z.writestr('schemas/result.json',schema)
    return out.getvalue()


@pytest.mark.parametrize('outputs',['absent',{}, {'enabled':False}, {'resultSchema':'schemas/result.json'}])
def test_package_without_enabled_results_does_not_require_schema(outputs):
    assert validate_package(package(outputs)).result_schema is None


def test_package_exposes_explicit_result_enabled_switch():
    assert validate_package(package({'enabled':True}, json.dumps({'type':'object'}))).manifest['outputs']['enabled'] is True


def test_disabled_results_ignore_invalid_leftover_schema():
    assert validate_package(package({'enabled':False},'not json')).result_schema is None


def test_enabled_results_require_and_return_schema():
    with pytest.raises(ValueError,match='RESULT_SCHEMA_REQUIRED'):
        validate_package(package({'enabled':True}))
    schema={'type':'object'}
    assert validate_package(package({'enabled':True},json.dumps(schema))).result_schema == schema


@pytest.mark.parametrize('outputs',[None,[],True, {'enabled':'false'}, {'enabled':1}, {'enabled':None}])
def test_invalid_outputs_configuration_is_rejected(outputs):
    with pytest.raises(ValueError,match='OUTPUTS_CONFIG_INVALID'):
        validate_package(package(outputs))
