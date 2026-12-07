import io
import json
from zipfile import ZipFile

import pytest

from app.rpa_platform.package import validate_package


def package_bytes(code="demo", version="1.0.0"):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("rpa.yaml", f"code: {code}\nversion: {version}\nruntime:\n  entrypoint: src/main.py\n  lockfile: requirements.lock\nparameters:\n  type: object\noutputs:\n  resultSchema: schemas/result.json\n")
        z.writestr("src/main.py", "print('ok')")
        z.writestr("requirements.lock", "")
        z.writestr("schemas/result.json", json.dumps({"type": "object"}))
    return out.getvalue()


def test_validate_package_extracts_manifest_and_hash():
    result = validate_package(package_bytes(), expected_code="demo", expected_version="1.0.0")
    assert result.manifest["code"] == "demo"
    assert result.entrypoint == "src/main.py"
    assert len(result.sha256) == 64


def test_validate_package_rejects_zip_slip_and_identity_mismatch():
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("../evil", "x")
    with pytest.raises(ValueError, match="PACKAGE_PATH_INVALID"):
        validate_package(out.getvalue(), expected_code="demo", expected_version="1.0.0")
    with pytest.raises(ValueError, match="MANIFEST_IDENTITY_MISMATCH"):
        validate_package(package_bytes(version="2.0.0"), expected_code="demo", expected_version="1.0.0")
def test_managed_profile_capability_rejects_non_boolean_flag():
    import io
    from zipfile import ZipFile
    import pytest
    from app.rpa_platform.package import validate_package
    stream=io.BytesIO()
    with ZipFile(stream,'w') as archive:
        archive.writestr('rpa.yaml','code: invalid-profile\nversion: 1.0.0\nruntime:\n  entrypoint: main.py\n  lockfile: requirements.lock\nbrowser:\n  managedProfileSupported: yes-please\n')
        archive.writestr('main.py','print("ok")');archive.writestr('requirements.lock','')
    with pytest.raises(ValueError,match='MANAGED_PROFILE_MANIFEST_INVALID'):
        validate_package(stream.getvalue())
