"""Finite analysis states and a local event trail for each attempt."""
from datetime import datetime, timezone
import json
import time


class Attempt:
    transitions = {
        "CAPTURED": {"QUALITY_CHECK"},
        "QUALITY_CHECK": {"RETAKE_REQUIRED", "EVIDENCE_READY"},
        "EVIDENCE_READY": {"EVALUATING"},
        "EVALUATING": {"VALIDATING", "DEGRADED", "CANCELLED"},
        "VALIDATING": {"REPORTED", "DEGRADED", "CANCELLED"},
        "REPORTED": {"ARCHIVED"},
        "DEGRADED": {"ARCHIVED"},
        "RETAKE_REQUIRED": set(),
        "CANCELLED": {"ARCHIVED"},
        "ARCHIVED": set(),
    }

    def __init__(self, folder):
        self.path = folder / "events.jsonl"
        self.attempt_id = folder.name
        self.state = "CAPTURED"
        self.started = time.monotonic()
        self._record()

    def _record(self):
        event = {
            "attempt_id": self.attempt_id,
            "state": self.state,
            "utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_ms": round((time.monotonic() - self.started) * 1000),
        }
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def advance(self, target):
        if target not in self.transitions[self.state]:
            raise ValueError(f"Invalid transition: {self.state} → {target}")
        self.state = target
        self._record()
