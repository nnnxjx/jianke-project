"""Prepare directory inputs as temporary, reproducible process ZIP packages."""
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


MAX_PACKAGE_BYTES = 200 * 1024 * 1024
MAX_PACKAGE_FILES = 2000
EXCLUDED_DIRECTORIES = frozenset({
    '.git', '.hg', '.svn', '.venv', 'venv', '__pycache__', '.pytest_cache',
    '.mypy_cache', '.ruff_cache', '.tox', '.nox', 'node_modules', 'build',
    'dist', '.idea', '.vscode',
})


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _directory_files(root: Path):
    count = 0

    def traversal_error(error):
        raise error

    for directory, subdirectories, filenames in os.walk(root, topdown=True, followlinks=False, onerror=traversal_error):
        current = Path(directory)
        subdirectories[:] = sorted(name for name in subdirectories if name not in EXCLUDED_DIRECTORIES)
        for name in subdirectories:
            if _is_link(current / name):
                raise ValueError(f'流程目录不允许包含符号链接或目录联接：{(current / name).relative_to(root)}')
        for name in sorted(filenames):
            path = current / name
            if name in EXCLUDED_DIRECTORIES or name.endswith(('.pyc', '.pyo')) or name in {'.env', '.DS_Store', 'Thumbs.db'} or name.startswith('.env.'):
                continue
            if current == root and path.suffix.lower() == '.zip':
                continue
            if _is_link(path):
                raise ValueError(f'流程目录不允许包含符号链接或目录联接：{path.relative_to(root)}')
            if not path.is_file():
                raise ValueError(f'流程目录包含非普通文件：{path.relative_to(root)}')
            count += 1
            if count > MAX_PACKAGE_FILES:
                raise ValueError(f'流程包文件数超过 {MAX_PACKAGE_FILES}')
            yield path


@contextmanager
def prepared_package(source: Path):
    """Yield a ZIP path for both input forms; own only the temporary directory."""
    source = Path(source)
    if not source.is_dir():
        if not source.is_file():
            raise ValueError(f'流程目录或 ZIP 不存在：{source}')
        yield source
        return
    if _is_link(source):
        raise ValueError('流程根目录不允许是符号链接或目录联接')
    source = source.resolve()
    if not (source / 'rpa.yaml').is_file():
        raise ValueError('流程目录根部缺少 rpa.yaml')
    with TemporaryDirectory(prefix='rpa-process-') as temporary:
        archive_path = Path(temporary) / 'process.zip'
        with ZipFile(archive_path, 'w', compression=ZIP_DEFLATED) as archive:
            for path in _directory_files(source):
                # Stable metadata/order makes validate and create hash the same bytes.
                info = ZipInfo(path.relative_to(source).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                with path.open('rb') as reader, archive.open(info, 'w') as writer:
                    while chunk := reader.read(1024 * 1024):
                        writer.write(chunk)
                        if archive.fp.tell() > MAX_PACKAGE_BYTES:
                            raise ValueError('流程 ZIP 超过 200 MiB')
        if archive_path.stat().st_size > MAX_PACKAGE_BYTES:
            raise ValueError('流程 ZIP 超过 200 MiB')
        yield archive_path
