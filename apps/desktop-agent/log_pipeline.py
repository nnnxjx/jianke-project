"""Normalize child output. Transport identity is assigned once, before persistence."""
from datetime import datetime, timezone
import json
from uuid import uuid4


def normalize_line(line: str, channel: str) -> list[dict]:
    line = line.rstrip('\r\n')
    data = None
    try:
        candidate = json.loads(line)
        if isinstance(candidate, dict) and isinstance(candidate.get('message'), str) and isinstance(candidate.get('event'), str):
            data = candidate
    except (ValueError, TypeError):
        pass
    fields = dict(data.get('fields') or {}) if data and isinstance(data.get('fields', {}), dict) else {}
    if data:
        for key in ('component', 'error'):
            if key in data:
                fields[key] = data[key]
    fields['channel'] = channel
    message = data['message'] if data else line
    level = str(data.get('level', 'INFO')).upper() if data else 'INFO'
    level = {'WARN': 'WARNING', 'FATAL': 'CRITICAL'}.get(level, level)
    if level not in {'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'}:
        level = 'INFO'
    timestamp = (data.get('eventTime') or data.get('timestamp')) if data else None
    try:
        parsed = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError()
        timestamp = parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, AttributeError):
        timestamp = datetime.now(timezone.utc).isoformat()
    # Keep the entire line by splitting rather than silently retaining its tail.
    chunks = [message[i:i + 16000] for i in range(0, len(message), 16000)] or ['']
    return [{'eventId': uuid4().hex, 'logSource': 'PROCESS', 'eventTime': timestamp,
             'level': level, 'event': str(data['event'])[:128] if data else 'legacy.' + channel,
             'step': str(data['step'])[:128] if data and data.get('step') is not None else None,
             'message': chunk, 'fields': fields} for chunk in chunks]


def append_output_line(entries: list[dict], line: str, channel: str) -> None:
    rows = normalize_line(line, channel)
    if (len(rows) == 1 and rows[0]['event'] == 'legacy.' + channel and entries
            and entries[-1]['event'] == rows[0]['event']
            and len(entries[-1]['message']) + len(rows[0]['message']) + 1 < 16000):
        entries[-1]['message'] += '\n' + rows[0]['message']
        return
    entries.extend(rows)
