"""Append-only JSONL audit trace.

Every observation, decision, tool call, result, refusal and safety event is
written as one JSON object per line. The file is only ever opened in append
mode and fsync'd after each write, so a crash (or a kill-switch halt) leaves
a consistent, inspectable trail. Nothing in the agent can rewrite or delete
history — there is deliberately no truncate/delete API here.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class AuditLog:
    def __init__(self, path: str, run_id: str):
        self.path = path
        self.run_id = run_id
        self._seq = 0
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # Resume sequence numbering if a trace already exists (append-only).
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        self._seq += 1

    def emit(self, event: str, incident_id: str | None = None, **detail) -> dict:
        """Append one event. Returns the record written."""
        with self._lock:
            self._seq += 1
            record = {
                "seq": self._seq,
                "ts": _now_iso(),
                "run_id": self.run_id,
                "incident_id": incident_id,
                "event": event,
                "detail": detail,
            }
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            return record


def read_trace(path: str) -> list[dict]:
    """Parse a trace file back into records (used by tests and reporting)."""
    records = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records
