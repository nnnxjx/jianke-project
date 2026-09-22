from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def safe_extract(content: bytes, destination: str | Path) -> Path:
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with __import__("io").BytesIO(content) as stream, ZipFile(stream) as archive:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("PACKAGE_PATH_INVALID")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("PACKAGE_SYMLINK_FORBIDDEN")
        archive.extractall(destination)
    return destination


def download_and_extract(download, path: str, expected_sha256: str, destination: str | Path) -> Path:
    content = download(path)
    actual = sha256_bytes(content)
    if actual != expected_sha256:
        raise ValueError("ARTIFACT_SHA256_MISMATCH")
    return safe_extract(content, destination)
