import json

from log_pipeline import append_output_line, normalize_line


def test_script_output_is_always_process_and_preserves_sdk_context():
    raw = json.dumps({'schema_version': 1, 'timestamp': '2026-10-30T01:00:00+00:00', 'logSource': 'PLATFORM', 'category': 'SYSTEM', 'component': 'browser', 'level': 'WARNING', 'event': 'page.open', 'message': '中文', 'step': 'login', 'fields': {'skuCode': '001'}, 'error': {'type': 'ValueError'}})
    rows = normalize_line(raw, 'stdout')
    assert rows[0]['logSource'] == 'PROCESS'
    assert rows[0]['level'] == 'WARNING'
    assert rows[0]['fields']['skuCode'] == '001'
    assert rows[0]['fields']['component'] == 'browser'
    assert rows[0]['fields']['error']['type'] == 'ValueError'
    assert 'category' not in rows[0]


def test_plain_stderr_is_not_automatically_error_and_long_lines_are_not_lost():
    rows = normalize_line('中' * 17000, 'stderr')
    assert ''.join(row['message'] for row in rows) == '中' * 17000
    assert all(len(row['message']) <= 16000 for row in rows)
    assert all(row['event'] == 'legacy.stderr' and row['level'] == 'INFO' for row in rows)
    assert len({row['eventId'] for row in rows}) == len(rows)
    assert normalize_line('{not json}', 'stdout')[0]['message'] == '{not json}'


def test_consecutive_plain_stack_lines_are_one_multiline_log_entry():
    entries = []
    append_output_line(entries, 'Traceback (most recent call last):\n', 'stderr')
    append_output_line(entries, '  File "worker.py", line 12\n', 'stderr')
    append_output_line(entries, 'ValueError: failed\n', 'stderr')

    assert len(entries) == 1
    assert entries[0]['message'] == 'Traceback (most recent call last):\n  File "worker.py", line 12\nValueError: failed'
