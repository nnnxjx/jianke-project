import pytest

from spool import DurableLogQueue


def test_queue_survives_reopen_and_only_explicit_acknowledgments_remove_events(tmp_path):
    path = tmp_path / 'logs.sqlite3'
    queue = DurableLogQueue(path)
    queue.append('e1', {'eventId': 'a', 'message': 'first'})
    queue.append('e1', {'eventId': 'b', 'message': 'second'})
    queue.append('e2', {'eventId': 'c', 'message': 'other task'})
    queue = DurableLogQueue(path)
    assert [r['eventId'] for r in queue.pending('e1')] == ['a', 'b']
    queue.acknowledge('e1', ['a'])
    assert queue.pending('e1') == [{'eventId': 'b', 'message': 'second'}]
    assert queue.pending('e2')[0]['eventId'] == 'c'
    queue.append('e1', {'eventId': 'b', 'message': 'second'})
    assert len(queue.pending('e1')) == 1
    assert set(queue.executions()) == {'e1', 'e2'}


def test_capacity_is_explicit_and_pending_events_are_retained(tmp_path):
    queue = DurableLogQueue(tmp_path / 'logs.sqlite3', max_bytes=100)
    queue.append('e', {'eventId': 'a', 'message': 'kept'})
    with pytest.raises(RuntimeError, match='LOG_SPOOL_FULL'):
        queue.append('e', {'eventId': 'b', 'message': 'x' * 200})
    assert queue.pending('e')[0]['message'] == 'kept'


def test_corrupt_storage_is_reported_not_reset(tmp_path):
    path = tmp_path / 'logs.sqlite3'
    path.write_bytes(b'corrupted database')
    with pytest.raises(RuntimeError, match='LOG_SPOOL_CORRUPT'):
        DurableLogQueue(path)


def test_pending_logs_keep_the_original_machine_and_execution_lease(tmp_path):
    queue = DurableLogQueue(tmp_path / 'logs.sqlite3')
    queue.register_lease('e-1', 'agent-1', {'token': 'lease-token', 'generation': 7})
    queue.append('e-1', {'eventId': 'event-1', 'message': 'buffered'})
    pending = queue.pending_executions()[0]
    assert pending == {'executionId': 'e-1', 'agentId': 'agent-1', 'lease': {'token': 'lease-token', 'generation': 7}, 'entries': [{'eventId': 'event-1', 'message': 'buffered'}]}
    queue.acknowledge('e-1', ['event-1'])
    assert queue.pending_executions() == []


def test_pending_completion_is_separate_and_survives_reopen(tmp_path):
    path = tmp_path / 'logs.sqlite3'
    queue = DurableLogQueue(path)
    queue.save_completion('e-2', 'agent-2', {'token': 'l2', 'generation': 3}, {'status': 'SUCCEEDED', 'exitCode': 0, 'output': {'ok': True}})
    queue = DurableLogQueue(path)
    assert queue.pending_completions() == [{'executionId': 'e-2', 'agentId': 'agent-2', 'lease': {'token': 'l2', 'generation': 3}, 'payload': {'status': 'SUCCEEDED', 'exitCode': 0, 'output': {'ok': True}}}]
    queue.acknowledge_completion('e-2')
    assert queue.pending_completions() == []
