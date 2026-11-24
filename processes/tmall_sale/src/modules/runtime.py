"""Write the process result for the local runner or platform Agent."""

import json
import os
from pathlib import Path
from uuid import uuid4


class Runtime:
    def __init__(self, work, output=None):
        self.work = Path(work).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.output = Path(output or os.getenv("RPA_OUTPUT_FILE") or self.work / "result.json")
        self.execution_id = os.getenv("RPA_EXECUTION_ID") or f"local-{uuid4().hex}"

    def complete(self, items, error=None):
        failed = bool(error) or any(item["status"] in {"FAILED", "SUBMIT_UNKNOWN"} for item in items)
        result = {
            "status": "FAILED" if failed else "SUCCEEDED",
            "items": items,
            "errorCode": error or ("PROCESS_FAILED" if failed else None),
            "logOutput": "console",
            "executionId": self.execution_id,
        }
        self.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.output.with_name(f".{self.output.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.output)
        finally:
            temporary.unlink(missing_ok=True)
        return result
