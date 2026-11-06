from __future__ import annotations

import json
import sqlite3
from pathlib import Path


class NdjsonSpool:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def append(self, stream: str, payload: dict) -> Path:
        path = self.root / f"{stream}.ndjson"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        return path

    def read(self, stream: str) -> list[dict]:
        path = self.root / f"{stream}.ndjson"
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def clear(self, stream: str) -> None:
        path = self.root / f"{stream}.ndjson"
        if path.exists():
            path.unlink()


class DurableLogQueue:
    """Transactional local outbox, independent of the platform's MySQL store."""

    def __init__(self, path: str | Path, max_bytes: int = 64 * 1024 * 1024):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        try:
            with self._connect() as conn:
                conn.execute('PRAGMA journal_mode=WAL')
                conn.execute('CREATE TABLE IF NOT EXISTS logs (ordinal INTEGER PRIMARY KEY AUTOINCREMENT, execution_id TEXT NOT NULL, event_id TEXT NOT NULL, payload TEXT NOT NULL, size INTEGER NOT NULL, UNIQUE(execution_id,event_id))')
                conn.execute('CREATE TABLE IF NOT EXISTS execution_leases (execution_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, lease_json TEXT NOT NULL)')
                conn.execute('CREATE TABLE IF NOT EXISTS completions (execution_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, lease_json TEXT NOT NULL, payload_json TEXT NOT NULL)')
        except sqlite3.DatabaseError as exc:
            raise RuntimeError('LOG_SPOOL_CORRUPT') from exc

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute('PRAGMA synchronous=FULL')
        return conn

    def append(self, execution_id: str, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        size = len(raw.encode('utf-8'))
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT payload FROM logs WHERE execution_id=? AND event_id=?', (execution_id, payload['eventId'])).fetchone()
            if existing:
                if existing[0] != raw:
                    raise ValueError('LOG_EVENT_CONFLICT')
                return
            used = conn.execute('SELECT COALESCE(SUM(size),0) FROM logs').fetchone()[0]
            if used + size > self.max_bytes:
                raise RuntimeError('LOG_SPOOL_FULL')
            conn.execute('INSERT INTO logs(execution_id,event_id,payload,size) VALUES (?,?,?,?)', (execution_id, payload['eventId'], raw, size))

    def register_lease(self, execution_id: str, agent_id: str, lease: dict) -> None:
        raw = json.dumps(lease, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        with self._connect() as conn:
            prior = conn.execute('SELECT agent_id,lease_json FROM execution_leases WHERE execution_id=?', (execution_id,)).fetchone()
            if prior and (prior[0] != agent_id or prior[1] != raw):
                raise ValueError('LOG_LEASE_CONFLICT')
            conn.execute('INSERT OR IGNORE INTO execution_leases(execution_id,agent_id,lease_json) VALUES (?,?,?)', (execution_id, agent_id, raw))

    def pending_executions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute('SELECT l.execution_id,e.agent_id,e.lease_json FROM logs l JOIN execution_leases e USING(execution_id) GROUP BY l.execution_id,e.agent_id,e.lease_json ORDER BY MIN(l.ordinal)').fetchall()
        return [{'executionId': row[0], 'agentId': row[1], 'lease': json.loads(row[2]), 'entries': self.pending(row[0])} for row in rows]

    def pending(self, execution_id: str, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute('SELECT payload FROM logs WHERE execution_id=? ORDER BY ordinal LIMIT ?', (execution_id, limit)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def acknowledge(self, execution_id: str, event_ids: list[str]) -> None:
        with self._connect() as conn:
            conn.executemany('DELETE FROM logs WHERE execution_id=? AND event_id=?', [(execution_id, value) for value in event_ids])
            if conn.execute('SELECT 1 FROM logs WHERE execution_id=? LIMIT 1', (execution_id,)).fetchone() is None and conn.execute('SELECT 1 FROM completions WHERE execution_id=?', (execution_id,)).fetchone() is None:
                conn.execute('DELETE FROM execution_leases WHERE execution_id=?', (execution_id,))

    def save_completion(self, execution_id: str, agent_id: str, lease: dict, payload: dict) -> None:
        self.register_lease(execution_id, agent_id, lease)
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        with self._connect() as conn:
            prior = conn.execute('SELECT payload_json FROM completions WHERE execution_id=?', (execution_id,)).fetchone()
            if prior and prior[0] != raw:
                raise ValueError('EXECUTION_COMPLETION_CONFLICT')
            conn.execute('INSERT OR IGNORE INTO completions(execution_id,agent_id,lease_json,payload_json) VALUES (?,?,?,?)', (execution_id, agent_id, json.dumps(lease, ensure_ascii=False, sort_keys=True, separators=(',', ':')), raw))

    def pending_completions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute('SELECT execution_id,agent_id,lease_json,payload_json FROM completions ORDER BY rowid').fetchall()
        return [{'executionId': row[0], 'agentId': row[1], 'lease': json.loads(row[2]), 'payload': json.loads(row[3])} for row in rows]

    def acknowledge_completion(self, execution_id: str) -> None:
        with self._connect() as conn:
            conn.execute('DELETE FROM completions WHERE execution_id=?', (execution_id,))
            if conn.execute('SELECT 1 FROM logs WHERE execution_id=? LIMIT 1', (execution_id,)).fetchone() is None:
                conn.execute('DELETE FROM execution_leases WHERE execution_id=?', (execution_id,))

    def executions(self) -> list[str]:
        with self._connect() as conn:
            return [row[0] for row in conn.execute('SELECT DISTINCT execution_id FROM logs')]
