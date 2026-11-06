"""Execution log wire contract; no transport-layer redaction."""
from datetime import datetime, timezone
import hashlib
import json

LEVELS = {'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'}

def normalize_entry(entry: dict) -> dict:
    if not isinstance(entry, dict):
        raise ValueError('LOG_ENTRY_INVALID')
    source = entry.get('logSource', entry.get('log_source', 'PROCESS'))
    if source not in {'PROCESS', 'PLATFORM'}:
        raise ValueError('INVALID_LOG_SOURCE')
    level = entry.get('level', 'INFO')
    if level not in LEVELS:
        raise ValueError('INVALID_LOG_LEVEL')
    eid = entry.get('eventId')
    if eid is not None and (not isinstance(eid, str) or not 1 <= len(eid) <= 64):
        raise ValueError('LOG_EVENT_ID_INVALID')
    message, event, step = entry.get('message', ''), entry.get('event', 'legacy.stdout'), entry.get('step')
    if not isinstance(message, str) or len(message) > 16000 or not isinstance(event, str) or not 1 <= len(event) <= 128 or (step is not None and (not isinstance(step, str) or len(step) > 128)):
        raise ValueError('LOG_ENTRY_INVALID')
    fields = entry.get('fields', {})
    try:
        if not isinstance(fields, dict) or len(json.dumps(fields, ensure_ascii=False, allow_nan=False).encode('utf-8')) > 32768:
            raise ValueError('LOG_FIELDS_INVALID')
    except (TypeError, OverflowError):
        raise ValueError('LOG_FIELDS_INVALID')
    when = entry.get('eventTime', entry.get('event_time'))
    if when is not None:
        try:
            when = datetime.fromisoformat(when.replace('Z', '+00:00')) if isinstance(when, str) else when
            if not isinstance(when, datetime) or when.tzinfo is None:
                raise ValueError()
            when = when.astimezone(timezone.utc).replace(tzinfo=None)
        except (ValueError, TypeError, AttributeError):
            raise ValueError('LOG_TIME_INVALID')
    normalized = dict(event_id=eid, log_source=source, level=level, event=event, message=message, step=step, fields_json=fields, event_time=when)
    canonical = {**normalized, 'event_time': when.isoformat() if when else None}
    normalized['payload_hash'] = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
    return normalized

def log_response(row):
    stamp = lambda value: value.isoformat(timespec='microseconds').rstrip('0').rstrip('.') + 'Z' if value else None
    return {'executionId': row['execution_id'], 'eventId': row['event_id'], 'seq': row['seq'],
            'eventTime': stamp(row['event_time']), 'logSource': row['log_source'], 'level': row['level'],
            'event': row['event'], 'message': row['message'], 'step': row['step'], 'fields': row['fields_json'],
            'ingestedAt': stamp(row['ingested_at']),
            'event_time': stamp(row['event_time']), 'log_source': row['log_source']}
