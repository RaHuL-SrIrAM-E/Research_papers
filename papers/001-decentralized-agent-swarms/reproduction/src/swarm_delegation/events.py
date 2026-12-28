"""Structured JSONL event log."""

import json
import time
from pathlib import Path
from typing import Any


class EventLog:
    def __init__(self, path: Path | None = None, *, secrets: tuple[str, ...] = ()):
        self.path, self.secrets = path, tuple(s for s in secrets if s)
        self.events: list[dict[str, Any]] = []
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, kind: str, **data: Any) -> dict[str, Any]:
        event = {"seq": len(self.events), "time": time.time(), "kind": kind, **data}
        line = json.dumps(event, default=str)
        for secret in self.secrets:
            line = line.replace(secret, "***")
        event = json.loads(line)
        self.events.append(event)
        if self.path:
            with self.path.open("a") as f:
                f.write(line + "\n")
        return event

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["kind"] == kind]
