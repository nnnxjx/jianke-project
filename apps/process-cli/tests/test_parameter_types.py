import io
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml

from rpa_process_cli.__main__ import read_package


@pytest.mark.parametrize(('field', 'error'), [
    ({'title': '未定义类型'}, 'PARAMETER_TYPE_REQUIRED'),
    ({'type': 'excel'}, 'PARAMETER_SCHEMA_INVALID'),
    ({'type': 'integer', 'format': 'excel'}, 'PARAMETER_SCHEMA_INVALID'),
    ({'type': 'string', 'format': 'excel'}, None),
    ({'type': 'object', 'default': {'properties': 'business data'}}, None),
])
def test_package_parameter_types_follow_the_published_contract(tmp_path, field, error):
    package = tmp_path / 'flow.zip'
    with ZipFile(package, 'w') as z:
        z.writestr('rpa.yaml', yaml.safe_dump({'code': 'typed', 'version': '1.0.0',
            'runtime': {'entrypoint': 'main.py', 'lockfile': 'requirements.lock'},
            'parameters': {'type': 'object', 'properties': {'input': field}}}))
        z.writestr('main.py', 'print("fixture")')
        z.writestr('requirements.lock', '')
    if error:
        with pytest.raises(ValueError, match=error):
            read_package(package)
    else:
        assert read_package(package)[0]['parameters']['properties']['input'] == field
