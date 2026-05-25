import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from src.common.utils import base


def _lock_path(excel: Path) -> Path:
    return excel.with_suffix(excel.suffix + ".lock")


def test_writeFiles_writes_readable_excel(tmp_path):
    excel = tmp_path / "sample.xlsx"
    df = pd.DataFrame(
        [
            {"商品ID": "1001", "结果": "上传成功"},
            {"商品ID": "1002", "结果": "上传失败"},
        ]
    )

    base.writeFiles(str(excel), df)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["商品ID"]) == ["1001", "1002"]
    assert list(result["结果"]) == ["上传成功", "上传失败"]


def test_writeFiles_times_out_when_lock_file_exists(tmp_path, monkeypatch):
    excel = tmp_path / "locked.xlsx"
    _lock_path(excel).write_text(
        json.dumps(
            {
                "token": "held-lock",
                "pid": 1234,
                "hostname": "test-host",
                "created_at": time.time(),
            }
        ),
        encoding="utf-8",
    )
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with pytest.raises(TimeoutError, match="locked.xlsx.lock"):
        base.writeFiles(str(excel), df)


def test_writeFiles_waits_for_lock_release_and_then_succeeds(tmp_path, monkeypatch):
    excel = tmp_path / "delayed.xlsx"
    lock_path = _lock_path(excel)
    lock_path.write_text(
        json.dumps(
            {
                "token": "held-lock",
                "pid": 1234,
                "hostname": "test-host",
                "created_at": time.time(),
            }
        ),
        encoding="utf-8",
    )
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 1.0, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    def release_lock():
        time.sleep(0.15)
        lock_path.unlink()

    import threading

    thread = threading.Thread(target=release_lock)
    thread.start()
    try:
        base.writeFiles(str(excel), df)
    finally:
        thread.join()

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["上传成功"]


def test_writeFiles_keeps_original_file_when_replace_fails(tmp_path):
    excel = tmp_path / "atomic.xlsx"
    pd.DataFrame([{"结果": "旧值"}]).to_excel(excel, index=False)
    replacement = pd.DataFrame([{"结果": "新值"}])

    with patch("src.common.utils.base.os.replace", side_effect=PermissionError("busy")):
        with pytest.raises(PermissionError):
            base.writeFiles(str(excel), replacement)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["旧值"]


def test_writeFiles_retries_replace_on_transient_permission_error(
    tmp_path, monkeypatch
):
    excel = tmp_path / "replace-retry.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])
    calls = []
    real_replace = base.os.replace

    def flaky_replace(src, dst):
        calls.append((src, dst))
        if len(calls) == 1:
            raise PermissionError("used by another process")
        return real_replace(src, dst)

    monkeypatch.setattr(base, "WRITE_RETRY_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(base, "WRITE_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with patch("src.common.utils.base.os.replace", side_effect=flaky_replace):
        base.writeFiles(str(excel), df)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["上传成功"]
    assert len(calls) == 2


def test_writeFiles_raises_after_exhausting_transient_replace_retries(
    tmp_path, monkeypatch
):
    excel = tmp_path / "replace-timeout.xlsx"
    pd.DataFrame([{"结果": "旧值"}]).to_excel(excel, index=False)
    df = pd.DataFrame([{"结果": "新值"}])

    monkeypatch.setattr(base, "WRITE_RETRY_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(base, "WRITE_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with patch(
        "src.common.utils.base.os.replace",
        side_effect=PermissionError("used by another process"),
    ):
        with pytest.raises(PermissionError):
            base.writeFiles(str(excel), df)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["旧值"]


def test_writeFiles_fails_fast_for_missing_parent_directory(tmp_path):
    excel = tmp_path / "missing" / "parent.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    with pytest.raises(FileNotFoundError):
        base.writeFiles(str(excel), df)


def test_writeFiles_times_out_on_malformed_lock_metadata(tmp_path, monkeypatch):
    excel = tmp_path / "bad-lock.xlsx"
    _lock_path(excel).write_text("{bad-json", encoding="utf-8")
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with pytest.raises(TimeoutError, match="manual cleanup"):
        base.writeFiles(str(excel), df)


def test_release_write_lock_leaves_file_when_token_does_not_match(tmp_path):
    lock_path = tmp_path / "owned.xlsx.lock"
    lock_path.write_text(
        json.dumps(
            {
                "token": "other-token",
                "pid": 1,
                "hostname": "host",
                "created_at": 1,
            }
        ),
        encoding="utf-8",
    )

    base._release_write_lock(lock_path, "my-token")

    assert lock_path.exists()


def test_release_write_lock_leaves_file_when_metadata_is_unreadable(tmp_path):
    lock_path = tmp_path / "broken.xlsx.lock"
    lock_path.write_text("{bad-json", encoding="utf-8")

    base._release_write_lock(lock_path, "my-token")

    assert lock_path.exists()


def test_writeFiles_uses_fresh_temp_path_after_temp_write_failure(
    tmp_path, monkeypatch
):
    excel = tmp_path / "fresh-temp.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])
    seen_paths = []
    real_writer = base.pd.ExcelWriter
    real_to_excel = base.pd.DataFrame.to_excel

    def tracking_writer(path, *args, **kwargs):
        seen_paths.append(str(path))
        return real_writer(path, *args, **kwargs)

    def flaky_to_excel(self, writer, index=False, header=True):
        if len(seen_paths) == 1:
            raise PermissionError("used by another process")
        return real_to_excel(self, writer, index=index, header=header)

    monkeypatch.setattr(base, "WRITE_RETRY_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(base, "WRITE_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with patch("src.common.utils.base.pd.ExcelWriter", side_effect=tracking_writer):
        with patch.object(base.pd.DataFrame, "to_excel", new=flaky_to_excel):
            base.writeFiles(str(excel), df)

    assert len(seen_paths) == 2
    assert seen_paths[0] != seen_paths[1]


def test_writeFiles_cleans_temp_file_when_interrupted_during_write(tmp_path):
    excel = tmp_path / "interrupt.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    def interrupted_write(temp_path, _df):
        temp_path.touch()
        raise KeyboardInterrupt

    with patch(
        "src.common.utils.base._write_dataframe_to_temp_file",
        side_effect=interrupted_write,
    ):
        with pytest.raises(KeyboardInterrupt):
            base.writeFiles(str(excel), df)

    leftover_temp_files = list(tmp_path.glob(".interrupt.*.xlsx"))
    assert leftover_temp_files == []


def test_writeFiles_last_snapshot_wins_for_serial_writes(tmp_path):
    excel = tmp_path / "snapshot.xlsx"
    base_df = pd.DataFrame([{"商品ID": "1001", "结果": ""}])
    base_df.to_excel(excel, index=False)

    df1 = pd.read_excel(excel, dtype=str).fillna("")
    df2 = pd.read_excel(excel, dtype=str).fillna("")
    df1.at[0, "结果"] = "进程A"
    df2.at[0, "结果"] = "进程B"

    base.writeFiles(str(excel), df1)
    base.writeFiles(str(excel), df2)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert result.at[0, "结果"] == "进程B"


def test_writeFiles_does_not_auto_evict_old_lock(tmp_path, monkeypatch):
    excel = tmp_path / "stale-lock.xlsx"
    _lock_path(excel).write_text(
        json.dumps(
            {
                "token": "old-lock",
                "pid": 1,
                "hostname": "host",
                "created_at": time.time() - 3600,
            }
        ),
        encoding="utf-8",
    )
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with pytest.raises(TimeoutError):
        base.writeFiles(str(excel), df)
