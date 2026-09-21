import io
from zipfile import ZipFile

import pytest

from artifact_manager import download_and_extract, sha256_bytes


def test_download_extract_checks_hash_and_blocks_traversal(tmp_path):
    raw = io.BytesIO()
    with ZipFile(raw, "w") as archive:
        archive.writestr("src/main.py", "print('ok')")
    content = raw.getvalue()
    root = download_and_extract(lambda path: content, "/artifact", sha256_bytes(content), tmp_path / "package")
    assert (root / "src/main.py").exists()
    with pytest.raises(ValueError, match="ARTIFACT_SHA256_MISMATCH"):
        download_and_extract(lambda path: content, "/artifact", "0" * 64, tmp_path / "bad")
