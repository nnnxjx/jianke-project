# Excel Safe Write Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `src/common/utils/base.py::writeFiles()` perform lock-based, atomic Excel writes with bounded retry so concurrent or interrupted writes fail safely instead of corrupting `.xlsx` files.

**Architecture:** Keep the production change isolated to `src/common/utils/base.py` and add only small private helpers for lock acquisition, lock metadata parsing, temp-path creation, retry classification, atomic replacement, and safe cleanup. Add a dedicated helper test module that exercises real filesystem behavior with temporary directories, multiprocessing, and tightly scoped fault injection while leaving the sale-flow callers unchanged.

**Tech Stack:** Python, pandas, openpyxl, pytest, multiprocessing, tempfile, pathlib, unittest.mock

---

## File Map

- Modify: `src/common/utils/base.py`
  - Keep `writeFiles(excel, dfs)` as the public entry point.
  - Add private helpers for lock file paths, lock metadata read/write, exclusive lock acquisition, retryable error detection, temp-file naming, atomic replace, and owner-checked unlock.
- Create: `tests/test_base_write_files.py`
  - Add helper-level tests for happy path, lock waiting, lock timeout, malformed lock metadata, transient replace retry, exhausted transient retry, fresh temp-path retry, owner-checked unlock, multi-process serialization, stale-snapshot documentation, and slow-writer no-eviction behavior.

### Task 1: Create The Helper Test Module And Characterize Current Happy-Path Output

**Files:**
- Create: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py` only if the characterization test exposes an existing defect

- [ ] **Step 1: Write the characterization test**

```python
import pandas as pd

from src.common.utils import base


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
```

- [ ] **Step 2: Run the characterization test**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_writes_readable_excel -v`
Expected: PASS. This is a pass-first characterization step for existing behavior.

- [ ] **Step 3: Keep the module focused**

Add only the imports and the single characterization test above. Do not change production code in this step unless the test exposes a real pre-existing defect.

- [ ] **Step 4: Re-run the characterization test**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_writes_readable_excel -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: add base writeFiles readable workbook coverage"
```

### Task 2: Add The First Real Failing Lock-Timeout Test

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing test**

```python
import json
import time

import pandas as pd
import pytest

from src.common.utils import base


def test_writeFiles_times_out_when_lock_file_exists(tmp_path, monkeypatch):
    excel = tmp_path / "locked.xlsx"
    lock_path = excel.with_suffix(excel.suffix + ".lock")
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

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with pytest.raises(TimeoutError, match="locked.xlsx.lock"):
        base.writeFiles(str(excel), df)
```

- [ ] **Step 2: Run test to verify it fails for the right reason**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_times_out_when_lock_file_exists -v`
Expected: FAIL because `writeFiles()` currently ignores the sibling lock file.

- [ ] **Step 3: Implement minimal lock acquisition and timeout**

In `src/common/utils/base.py`, add only the code required to:

- derive `<excel>.lock`
- create the lock file exclusively
- write JSON metadata immediately after lock creation
- retry on existing lock until timeout
- raise `TimeoutError` with the lock path in the message

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "readable_excel or lock_file_exists" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "feat: add lock timeout to excel writes"
```

### Task 3: Add Wait-And-Succeed Lock Retry Behavior

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing test**

```python
import json
import threading
import time

import pandas as pd

from src.common.utils import base


def test_writeFiles_waits_for_lock_release_and_then_succeeds(tmp_path, monkeypatch):
    excel = tmp_path / "delayed.xlsx"
    lock_path = excel.with_suffix(excel.suffix + ".lock")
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

    thread = threading.Thread(target=release_lock)
    thread.start()
    try:
        base.writeFiles(str(excel), df)
    finally:
        thread.join()

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["上传成功"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_waits_for_lock_release_and_then_succeeds -v`
Expected: FAIL until the retry loop actually waits and later acquires the lock.

- [ ] **Step 3: Implement the minimal retry loop refinement**

Adjust lock acquisition so an existing lock file causes sleep-and-retry rather than immediate failure, and a later successful exclusive create proceeds normally.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "lock_file_exists or lock_release" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: cover excel lock wait and retry"
```

### Task 4: Drive Atomic Replacement With A Failing Test

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing test**

```python
import pandas as pd
from unittest.mock import patch

from src.common.utils import base


def test_writeFiles_keeps_original_file_when_replace_fails(tmp_path):
    excel = tmp_path / "atomic.xlsx"
    pd.DataFrame([{"结果": "旧值"}]).to_excel(excel, index=False)
    replacement = pd.DataFrame([{"结果": "新值"}])

    with patch("src.common.utils.base.os.replace", side_effect=PermissionError("busy")):
        with pytest.raises(PermissionError):
            base.writeFiles(str(excel), replacement)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert list(result["结果"]) == ["旧值"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_keeps_original_file_when_replace_fails -v`
Expected: FAIL because the current implementation writes directly to the final workbook.

- [ ] **Step 3: Implement minimal temp-file plus replace logic**

Update `writeFiles()` so it:

- creates a fresh temp file in the target directory
- writes the workbook to the temp path
- closes the writer before swap
- uses `os.replace(temp_path, excel)` as the final step
- deletes leftover temp files on failure

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "readable_excel or replace_fails" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "feat: write excel files through atomic replace"
```

### Task 5: Add Retry Classification For Transient Replace Failures

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd
import pytest
from unittest.mock import patch

from src.common.utils import base


def test_writeFiles_retries_replace_on_transient_permission_error(tmp_path, monkeypatch):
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


def test_writeFiles_fails_fast_for_missing_parent_directory(tmp_path):
    excel = tmp_path / "missing" / "parent.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    with pytest.raises(FileNotFoundError):
        base.writeFiles(str(excel), df)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_base_write_files.py -k "replace_on_transient or missing_parent_directory" -v`
Expected: FAIL because retryable-vs-permanent OS error classification does not exist yet.

- [ ] **Step 3: Implement minimal retry classification**

Add small helpers that:

- classify Windows-style sharing/locking failures as retryable
- fail fast on clearly permanent filesystem/path errors
- apply bounded retry around `os.replace()` only for retryable cases

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "replace_on_transient or missing_parent_directory or replace_fails" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "fix: retry transient excel replace failures"
```

### Task 6: Cover Exhausted Replace Retry Without Corrupting The Target

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing test**

```python
import pandas as pd
import pytest
from unittest.mock import patch

from src.common.utils import base


def test_writeFiles_raises_after_exhausting_transient_replace_retries(tmp_path, monkeypatch):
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_raises_after_exhausting_transient_replace_retries -v`
Expected: FAIL until the bounded retry path is implemented fully.

- [ ] **Step 3: Implement exhausted-retry behavior**

Make the replace retry path stop after the configured attempt budget, preserve the original workbook contents, and re-raise the final transient error with its original context.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "exhausting_transient_replace_retries or replace_on_transient or replace_fails" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: cover exhausted excel replace retries"
```

### Task 7: Add Malformed-Lock And Unlock-Ownership Coverage

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing tests**

```python
from pathlib import Path

import pandas as pd
import pytest

from src.common.utils import base


def test_writeFiles_times_out_on_malformed_lock_metadata(tmp_path, monkeypatch):
    excel = tmp_path / "bad-lock.xlsx"
    Path(str(excel) + ".lock").write_text("{bad-json", encoding="utf-8")
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    with pytest.raises(TimeoutError, match="may require manual cleanup"):
        base.writeFiles(str(excel), df)


def test_release_lock_leaves_file_when_token_does_not_match(tmp_path):
    lock_path = tmp_path / "owned.xlsx.lock"
    lock_path.write_text(
        '{"token": "other-token", "pid": 1, "hostname": "h", "created_at": 1}',
        encoding="utf-8",
    )

    base._release_write_lock(lock_path, "my-token")

    assert lock_path.exists()


def test_release_lock_leaves_file_when_metadata_is_unreadable(tmp_path):
    lock_path = tmp_path / "broken.xlsx.lock"
    lock_path.write_text("{bad-json", encoding="utf-8")

    base._release_write_lock(lock_path, "my-token")

    assert lock_path.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_base_write_files.py -k "malformed_lock_metadata or release_lock_leaves" -v`
Expected: FAIL until malformed-lock handling and owner-checked unlock are explicit.

- [ ] **Step 3: Implement conservative lock parsing and owner-checked unlock**

Add the smallest helper logic needed so that:

- malformed lock metadata is treated as an occupied lock until timeout
- timeout text mentions unreadable lock metadata
- `_release_write_lock(...)` removes the lock only when the stored token matches the current writer token

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "malformed_lock_metadata or release_lock_leaves or lock_release" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "fix: guard excel lock cleanup by token"
```

### Task 8: Prove Fresh Temp Paths On Temp-Write Retry

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing test**

```python
import pandas as pd
from unittest.mock import patch

from src.common.utils import base


def test_writeFiles_uses_fresh_temp_path_after_temp_write_failure(tmp_path, monkeypatch):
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_uses_fresh_temp_path_after_temp_write_failure -v`
Expected: FAIL until each temp-write retry allocates a fresh temp path.

- [ ] **Step 3: Implement fresh-temp retry behavior**

Refine the temp-write branch so any retryable write/close failure discards the current temp path, best-effort cleans it up, and retries with a new unique temp file.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "fresh_temp_path or replace_on_transient" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "fix: regenerate temp excel path on write retry"
```

### Task 9: Cover Workbook-Close Failure And Temp Cleanup Tolerance

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py`

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd
from unittest.mock import patch

from src.common.utils import base


def test_writeFiles_retries_when_writer_close_hits_transient_permission_error(tmp_path, monkeypatch):
    excel = tmp_path / "close-retry.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_RETRY_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(base, "WRITE_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    # Implement with a small wrapper/helper patch so the first close fails,
    # the second attempt succeeds, and the retry uses a fresh temp path.


def test_writeFiles_tolerates_temp_cleanup_failure_after_error(tmp_path):
    excel = tmp_path / "cleanup-tolerance.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    # Implement with fault injection so temp cleanup raises after a failed write,
    # and assert the original error still surfaces without masking.
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_base_write_files.py -k "close_hits_transient or cleanup_failure_after_error" -v`
Expected: FAIL until close-retry and cleanup-tolerance behavior are explicit.

- [ ] **Step 3: Implement close-retry and cleanup tolerance**

Refine the write path so transient writer-close failures enter the same bounded retry flow as temp-write failures, and cleanup failures remain best-effort so they do not hide the primary write error.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "close_hits_transient or cleanup_failure_after_error or fresh_temp_path" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: cover excel close retry and cleanup tolerance"
```

### Task 10: Add Real Multi-Process Serialization Coverage

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py` only if the real contention test exposes a bug

- [ ] **Step 1: Write the failing test**

```python
import multiprocessing
import os
import time

import pandas as pd

from src.common.utils import base


def _tracked_serialized_write(excel_path, row_value, event_path, pause_seconds):
    df = pd.DataFrame([{"结果": row_value}])
    with open(event_path, "a", encoding="utf-8") as handle:
        handle.write(f"before:{row_value}:{os.getpid()}\n")
    base.writeFiles(excel_path, df)
    with open(event_path, "a", encoding="utf-8") as handle:
        handle.write(f"after:{row_value}:{os.getpid()}\n")
    time.sleep(pause_seconds)


def test_writeFiles_serializes_real_concurrent_writers(tmp_path):
    excel = tmp_path / "multiprocess.xlsx"
    events = tmp_path / "events.log"

    p1 = multiprocessing.Process(
        target=_tracked_serialized_write,
        args=(str(excel), "A", str(events), 0.0),
    )
    p2 = multiprocessing.Process(
        target=_tracked_serialized_write,
        args=(str(excel), "B", str(events), 0.0),
    )
    p1.start()
    p2.start()
    p1.join(5)
    p2.join(5)

    assert p1.exitcode == 0
    assert p2.exitcode == 0
    assert excel.exists()
    assert not excel.with_suffix(excel.suffix + ".lock").exists()
    lines = events.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    # If needed, implement this with small helper instrumentation so the event
    # log captures critical-section enter/exit rather than before/after process
    # lifecycle. The assertion should prove the second writer does not enter the
    # critical section until the first writer has released the lock.
```

- [ ] **Step 2: Run test to verify it fails or proves the current gap**

Run: `pytest tests/test_base_write_files.py::test_writeFiles_serializes_real_concurrent_writers -v`
Expected: FAIL on current code or expose flakiness/races that the lock implementation must eliminate. If needed, strengthen this test by instrumenting a private helper such as `_acquire_write_lock(...)` so the event log proves one process enters the critical section only after the other exits.

- [ ] **Step 3: Make the smallest fix needed for stable serialization**

Only refine lock timing or cleanup if the real multi-process test exposes a race not already covered by prior tasks.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "serializes_real_concurrent_writers or lock_release" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: verify real concurrent excel write serialization"
```

### Task 11: Document Current Limits With Stale-Snapshot And Slow-Writer Tests

**Files:**
- Modify: `tests/test_base_write_files.py`
- Modify: `src/common/utils/base.py` only if the tests show behavior different from the approved spec

- [ ] **Step 1: Write the failing or documentary tests**

```python
import json
import multiprocessing
import time

import pandas as pd
import pytest
from unittest.mock import patch

from src.common.utils import base


def _write_snapshot(excel_path, result_value, delay):
    df = pd.read_excel(excel_path, dtype=str).fillna("")
    df.at[0, "结果"] = result_value
    time.sleep(delay)
    base.writeFiles(excel_path, df)


def test_writeFiles_last_snapshot_wins_for_separate_process_snapshots(tmp_path):
    excel = tmp_path / "snapshot.xlsx"
    base_df = pd.DataFrame([{"商品ID": "1001", "结果": ""}])
    base_df.to_excel(excel, index=False)

    p1 = multiprocessing.Process(target=_write_snapshot, args=(str(excel), "进程A", 0.0))
    p2 = multiprocessing.Process(target=_write_snapshot, args=(str(excel), "进程B", 0.2))
    p1.start()
    p2.start()
    p1.join(5)
    p2.join(5)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert p1.exitcode == 0
    assert p2.exitcode == 0
    assert result.at[0, "结果"] == "进程B"


def test_writeFiles_does_not_auto_evict_old_lock(tmp_path, monkeypatch):
    excel = tmp_path / "stale-lock.xlsx"
    lock_path = excel.with_suffix(excel.suffix + ".lock")
    lock_path.write_text(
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


def test_writeFiles_slow_writer_is_not_treated_as_stale(tmp_path, monkeypatch):
    excel = tmp_path / "slow-writer.xlsx"
    df = pd.DataFrame([{"结果": "上传成功"}])

    monkeypatch.setattr(base, "WRITE_LOCK_TIMEOUT_SECONDS", 1.0, raising=False)
    monkeypatch.setattr(base, "WRITE_LOCK_RETRY_INTERVAL_SECONDS", 0.05, raising=False)

    original_replace = base.os.replace

    def slow_replace(src, dst):
        time.sleep(0.25)
        return original_replace(src, dst)

    with patch("src.common.utils.base.os.replace", side_effect=slow_replace):
        base.writeFiles(str(excel), df)

    result = pd.read_excel(excel, dtype=str).fillna("")
    assert result.at[0, "结果"] == "上传成功"
    assert not excel.with_suffix(excel.suffix + ".lock").exists()
```

- [ ] **Step 2: Run tests to verify they capture the approved limits**

Run: `pytest tests/test_base_write_files.py -k "last_snapshot_wins or does_not_auto_evict or slow_writer_is_not_treated_as_stale" -v`
Expected: PASS once the helper behavior and timeout messaging match the approved limits. These are documentary tests for accepted constraints, not requests for new merge semantics.

- [ ] **Step 3: Adjust helper messaging only if needed**

Do not attempt to solve stale-snapshot overwrites or stale-lock eviction. Only refine timeout messaging if needed so the tests document the approved limits clearly.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/test_base_write_files.py -k "last_snapshot_wins or does_not_auto_evict or slow_writer_is_not_treated_as_stale or malformed_lock_metadata" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: document excel write contention limits"
```

### Task 12: Run Full Verification

**Files:**
- Modify: `tests/test_base_write_files.py` only if verification exposes an assertion bug
- Modify: `src/common/utils/base.py` only if verification exposes a real helper bug
- Verify: `tests/test_kuaishou_sale_selenium.py`

- [ ] **Step 1: Run the full helper test module**

Run: `pytest tests/test_base_write_files.py -v`
Expected: PASS.

- [ ] **Step 2: Run the existing source-level kuaishou regression tests**

Run: `pytest tests/test_kuaishou_sale_selenium.py -v`
Expected: PASS.

- [ ] **Step 3: Fix only real regressions**

If either command fails, make the smallest code or assertion change that resolves the verified regression.

- [ ] **Step 4: Re-run both verification commands**

Run: `pytest tests/test_base_write_files.py -v`
Expected: PASS.

Run: `pytest tests/test_kuaishou_sale_selenium.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_write_files.py src/common/utils/base.py
git commit -m "test: verify safe excel write helper behavior"
```
