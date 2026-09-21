from __future__ import annotations

import json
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
