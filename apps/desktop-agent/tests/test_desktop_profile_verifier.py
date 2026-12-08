"""Package-only checks: never contacts the center or starts a desktop task."""
import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile

import yaml

ROOT=Path(__file__).resolve().parents[3]


def verifier():
    path=ROOT/'apps/desktop-agent/scripts/verify-desktop-profile.py'
    spec=importlib.util.spec_from_file_location('desktop_profile_verifier',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_desktop_validation_package_has_explicit_schema_and_no_business_actions(tmp_path):
    module=verifier()
    wheels=tmp_path/'resources/wheels';wheels.mkdir(parents=True)
    wheel=wheels/'rpa_sdk-0.3.0-py3-none-any.whl';wheel.write_bytes(b'isolated-placeholder-wheel')
    (tmp_path/'requirements.lock').write_text('./resources/wheels/'+wheel.name)
    path=module.package(tmp_path,wheel,'desktop-profile-package-test')
    with ZipFile(path) as archive:
        manifest=yaml.safe_load(archive.read('rpa.yaml'))
        assert manifest['runtime']['entrypoint']=='src/main.py'
        assert manifest['outputs']['enabled'] is True
        assert set(manifest['parameters']['required'])=={'stage','runId','pageUrl','profileId','centerUrl'}
        assert manifest['execution']['mode']=='SERIAL'
        result=json.loads(archive.read('schemas/result.json'))
        assert 'passed' in result['required'] and 'profileDir' in result['required']
        source=archive.read('src/main.py').decode()
        assert "url.hostname!='127.0.0.1'" in source
        assert "'originType':'desktop-test-'" in source
        assert set(archive.namelist())=={'rpa.yaml','src/main.py','requirements.lock','schemas/result.json',
                                         'resources/wheels/'+wheel.name}
