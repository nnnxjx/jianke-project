# Excel Safe Write Design

## Context

`src/common/utils/base.py` currently exposes `writeFiles(excel, dfs)`, which rewrites the target Excel file directly with `pandas.ExcelWriter`. `src/kuaishou_sale/main_selenium.py` calls this function after each row is processed, and other sale flows also reuse the same helper.

This direct rewrite approach has two failure modes:

1. Concurrent processes can attempt to write the same Excel file at nearly the same time.
2. If a process exits or fails during the write, the target `.xlsx` can be left partially written and become unreadable.

The user wants the system to wait and retry when the write path is busy, rather than racing for the file and corrupting it.

## Goal

Make `writeFiles()` safe under contention from cooperating writers that use this helper, and resilient to transient Windows file-sharing failures, while keeping the existing call sites unchanged.

## Non-Goals

- Do not redesign business flows to batch writes differently in this change.
- Do not add per-flow custom behavior.
- Do not migrate away from pandas-based Excel output.
- Do not solve cross-process logical merge of stale in-memory DataFrame snapshots in this change.
- Do not implement automatic stale-lock eviction in this change.

## Options Considered

### Option 1: Retry only on direct target writes

Add retries around the existing `ExcelWriter(excel)` logic.

Pros:

- Smallest code diff.

Cons:

- Does not prevent target file corruption if the process dies mid-write.
- Still writes directly to the final file.

### Option 2: Lock file plus atomic replace

Acquire a sibling lock file before writing. Write to a temporary file in the same directory, then replace the target with `os.replace()` after the temporary file is fully closed.

Pros:

- Prevents concurrent writers from overlapping.
- Keeps the original Excel file intact until a full replacement is ready.
- Requires only helper-level changes, so callers stay unchanged.

Cons:

- Slightly more code and cleanup logic.

### Option 3: Buffer all results and write once at the end

Move write frequency control into each business flow.

Pros:

- Lowest write frequency.

Cons:

- Larger behavioral change.
- Risks losing progress if the process exits before the final flush.
- Does not solve shared helper safety for other callers.

## Chosen Approach

Use Option 2: add lock acquisition with retry and atomic file replacement inside `src/common/utils/base.py::writeFiles()`.

This is the smallest change that addresses both contention and corruption risk without changing business flows. The helper will coordinate cooperating writers through a lock file, and separately retry transient OS-level sharing failures that can still happen on Windows even when no helper lock is present.

Because callers pass a full in-memory `DataFrame` snapshot into `writeFiles()`, this design protects file integrity, but it does not guarantee preservation of logically newer row updates from another process that loaded the workbook earlier or later. Preventing those lost updates would require a different caller contract or merge strategy and is intentionally out of scope for this change.

## Design

### API shape

Keep the public helper signature compatible with current callers:

```python
def writeFiles(excel, dfs: pd.DataFrame):
    ...
```

Retry timing can be implemented as internal constants or optional defaulted parameters, but callers should not need to change.

### Guarantees and limits

This design provides two layers of protection:

1. A helper-managed lock file prevents overlapping writes from processes that all use `writeFiles()`.
2. Retry logic around write, replace, and cleanup handles transient Windows sharing violations from external processes such as Excel, antivirus, or file indexing.

This does not provide a universal filesystem lock against arbitrary non-cooperating writers. If another process ignores the helper lock and writes the same file directly, the helper can only retry and fail safely; it cannot force coordination.

### Locking

For an Excel path like `data/kuaishou.xlsx`, derive a sibling lock path:

```text
data/kuaishou.xlsx.lock
```

Lock acquisition behavior:

1. Attempt to create the lock file exclusively.
2. Immediately write lock metadata, flush it, and close the lock file before entering the critical section.
3. If the lock already exists, sleep for a short interval.
4. Retry until the configured timeout is reached.
5. If timeout is reached, raise a clear exception describing the lock wait failure.

The lock file contents are required, not optional. They should contain:

- A unique lock token generated for the current write attempt.
- PID.
- Hostname.
- Lock creation timestamp.

The unique token is the ownership marker used during unlock so a process only removes the lock file it created.

If a waiting process encounters empty, truncated, or malformed lock metadata, it must treat the lock as present but unreadable:

- do not auto-delete it,
- continue waiting until timeout,
- surface a diagnostic that the lock metadata could not be parsed and may require manual cleanup.

### Stale lock policy

This first implementation intentionally does not auto-evict stale lock files.

Reasoning:

- A crashed process can leave a stale lock behind.
- But without a heartbeat or another reliable liveness signal, age-based eviction can incorrectly delete a live writer's lock during a slow Excel write.
- For the current user problem, failing safely is more important than aggressive automatic recovery.

Policy for this change:

1. Waiters may read lock metadata for diagnostics.
2. Waiters do not delete an existing lock file automatically.
3. If lock acquisition exceeds `lock_wait_timeout`, `writeFiles()` raises a clear exception that indicates the lock path and suggests manual cleanup if the lock appears stale.

A later iteration can add heartbeat-based stale-lock recovery if this becomes an operational pain point.

### Safe write path

Once the lock is held:

1. Create a uniquely named temporary file in the same directory as the target Excel file.
2. Write the DataFrame to that temporary file with `pandas.ExcelWriter`.
3. Close the writer fully.
4. Replace the final target with `os.replace(temp, excel)`.

Using the same directory matters because rename/replace semantics are most reliable on the same filesystem and avoids cross-volume edge cases.

The temporary file naming scheme should use a clear prefix tied to the target file, for example `.<name>.<token>.tmp`, so orphan cleanup and operator diagnosis are straightforward.

### Windows sharing retry behavior

Even with a helper lock, Windows can still raise transient `PermissionError` or other sharing-related OS errors when:

- the target file is open in Excel,
- antivirus or indexing holds a handle,
- a previous write just released the file and the OS has not fully settled.

The helper should therefore retry transient failures at these points:

1. Opening/writing the temporary workbook.
2. Replacing the target with `os.replace()`.
3. Best-effort temporary-file cleanup.

Retry behavior should be bounded and use the same short sleep interval model as lock waiting. If retries are exhausted, the helper should raise a clear exception and leave the original target file untouched whenever replacement has not yet happened.

Retry classification must be conservative:

- Retry only errors that are clearly consistent with transient sharing or lock contention.
- Do not retry clearly permanent filesystem/configuration errors such as missing parent directory, invalid path, read-only target location, or access denied due to actual permissions.

If the implementation cannot confidently classify an error as transient contention, it should fail immediately and preserve the original exception context.

If a temp-write or workbook-close attempt fails, the next retry must create a fresh unique temp path rather than reusing the failed temp file.

### Cleanup

Always run cleanup in `finally` blocks:

1. Remove the temporary file if it still exists after a failed write.
2. Remove the lock file when leaving the critical section.

Cleanup should tolerate missing files so a partial cleanup failure does not mask the real write error.

Unlock behavior must validate ownership before deleting the lock file:

1. Re-read the lock file.
2. Delete it only if the stored unique token still matches the current writer.

If ownership does not match, or lock metadata cannot be parsed, the helper should leave the lock in place because ownership cannot be confirmed safely.

If temporary-file deletion fails after repeated cleanup attempts, leaving an orphan `.tmp` file is acceptable. The naming scheme should make these files easy to identify, and later writes should ignore unrelated stale temp files.

### Error handling

Expected error categories:

- Lock timeout because another process keeps the file busy.
- Pandas/OpenPyXL write failure.
- OS-level sharing or replace failure.
- Non-retryable filesystem/configuration failure.

Behavior:

- Preserve the original exception context where possible.
- Surface a readable message for lock timeout.
- Surface a readable message when Windows sharing retries are exhausted.
- Fail fast on non-retryable filesystem/configuration errors.
- Never leave a partially written target file as the success path.

### Compatibility

This helper is reused by at least:

- `src/kuaishou_sale/main_selenium.py`
- `src/douyin_sale/main.py`
- `src/douyin_sale/main_tagui.py`

Because the function signature remains stable, these callers do not need to change.

Callers should still be understood as last-snapshot writers at the workbook level. This design improves safety and coordination, but it does not add per-row merge semantics.

## Testing Strategy

Add focused tests for `src/common/utils/base.py` behavior.

Planned coverage:

1. `writeFiles()` writes successfully and produces a readable Excel file.
2. If the lock file is already held briefly, `writeFiles()` waits and succeeds after the lock is released.
3. If lock wait exceeds timeout, `writeFiles()` raises a clear exception.
4. If a stale lock remains on disk, `writeFiles()` times out with a clear diagnostic instead of deleting it automatically.
5. If the write path raises before replacement, the original target file remains readable.
6. If `os.replace()` raises a transient `PermissionError`, `writeFiles()` retries and succeeds when the error clears.
7. If the writer exhausts retries on a sharing violation, the original target file remains readable and the exception is clear.
8. If temp-write or close retries happen, each retry uses a fresh temp path.
9. Unlock deletes only a lock owned by the current writer token.
10. A multi-process contention test confirms only one writer enters the critical section at a time.
11. A multi-process stale-snapshot test documents current last-snapshot-wins behavior so the limitation is explicit rather than accidental.
12. A slow-writer test confirms a legitimate long write is never treated as stale because no auto-eviction exists.
13. Empty or malformed lock metadata is treated conservatively as an existing lock and times out with a clear diagnostic.
14. Non-retryable filesystem/configuration errors fail immediately rather than entering the sharing-retry loop.

Tests should use temporary directories and real filesystem behavior where practical.

## Implementation Notes

- Prefer standard library primitives first.
- Keep helper additions local to `base.py` unless a tiny private helper improves readability.
- Avoid changing the per-row write behavior in `kuaishou_sale` as part of this fix.

## Risks

- A stale lock file from a crashed process can block later writes until timeout and then require manual cleanup.
- Concurrent processes can still overwrite each other's logical row results if they each write from stale in-memory DataFrame snapshots.

Those risks are acceptable for this change because the priority is to prevent Excel corruption and overlapping writes with the smallest safe helper-level change.

## Rollout

Implement in the shared helper first, then run targeted tests against the helper and existing `kuaishou_sale` tests to confirm no regressions.
