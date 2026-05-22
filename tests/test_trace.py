"""Tests for the tracer."""

from __future__ import annotations

import json
from pathlib import Path

from resilient_agent.trace import Tracer


def test_emit_appends_event():
    t = Tracer()
    t.emit("hello", url="https://x")
    events = t.events()
    assert len(events) == 1
    assert events[0].kind == "hello"
    assert events[0].payload == {"url": "https://x"}


def test_summary_counts_kinds():
    t = Tracer()
    t.emit("retry", code=429)
    t.emit("retry", code=503)
    t.emit("breaker_opened")
    assert t.summary() == {"retry": 2, "breaker_opened": 1}


def test_writes_jsonl_to_disk(tmp_path: Path):
    path = tmp_path / "trace.jsonl"
    t = Tracer(path=path)
    t.emit("a", x=1)
    t.emit("b", y="z")
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    a, b = (json.loads(line) for line in lines)
    assert a["kind"] == "a"
    assert a["payload"] == {"x": 1}
    assert b["kind"] == "b"
    assert b["payload"] == {"y": "z"}


def test_truncates_file_on_construction(tmp_path: Path):
    path = tmp_path / "trace.jsonl"
    path.write_text("old\n", encoding="utf-8")
    Tracer(path=path)
    assert path.read_text(encoding="utf-8") == ""


def test_events_filterable_by_kind():
    t = Tracer()
    t.emit("retry")
    t.emit("breaker_opened")
    t.emit("retry")
    assert t.count("retry") == 2
    assert t.count("breaker_opened") == 1
    assert len(t.events("retry")) == 2
