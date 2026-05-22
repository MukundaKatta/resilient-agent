"""Append-only audit trail for an agent run.

Mirrors agenttrace. Writes JSONL so it can be tailed live during a demo and
diffed across runs. Optional in-memory buffer for tests.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TraceEvent:
    """One audit event. The kind decides downstream interpretation."""

    ts: float
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Tracer:
    """Append-only tracer. Thread-safe.

    If path is set, each event is also flushed to disk. The in-memory list is
    always kept so tests and reporters can inspect the run without re-reading
    the file.
    """

    path: Path | str | None = None
    _events: list[TraceEvent] = field(default_factory=list, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _clock: Any = field(default=time.time, init=False)

    def __post_init__(self) -> None:
        if self.path is not None:
            self.path = Path(self.path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Truncate on construction so each run is its own file.
            self.path.write_text("", encoding="utf-8")

    def emit(self, kind: str, **payload: Any) -> TraceEvent:
        event = TraceEvent(ts=self._clock(), kind=kind, payload=payload)
        with self._lock:
            self._events.append(event)
            if self.path is not None:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event.to_dict(), default=str))
                    fh.write("\n")
        return event

    def events(self, kind: str | None = None) -> list[TraceEvent]:
        with self._lock:
            if kind is None:
                return list(self._events)
            return [e for e in self._events if e.kind == kind]

    def count(self, kind: str) -> int:
        return len(self.events(kind))

    def summary(self) -> dict[str, int]:
        with self._lock:
            counts: dict[str, int] = {}
            for event in self._events:
                counts[event.kind] = counts.get(event.kind, 0) + 1
            return counts
