"""Exact, whole-selection scoring. Acceptance failures stay sealed during development."""
from __future__ import annotations

import datetime as dt
import json
import os
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.services.capture_parser import parse_capture
from core.services.event_validator import apply_defaults

DATA = json.loads(Path(__file__).with_name("parser_tw.json").read_text(encoding="utf-8"))
NOW = dt.datetime.fromisoformat(DATA["now"]).astimezone(ZoneInfo(DATA["timezone"]))
DURATION = DATA["duration_minutes"]


def test_fixed_corpus():
    cases = DATA["cases"]
    assert len({r["text"] for r in cases}) == len({r["id"] for r in cases}) == len(cases) == 370
    assert Counter(r["split"] for r in cases) == {"development": 296, "acceptance": 74}
    assert DURATION == 60 and NOW.isoformat() == "2026-11-18T09:30:00+08:00"
    families = {}
    for row in cases:
        assert row["event_count"] == len(row["events"])
        if not row["ambiguity"]:
            assert families.setdefault(row["pattern"], row["split"]) == row["split"]


def evaluate(row):
    notices = []
    events = parse_capture(row["text"], NOW, DURATION, notices)
    diff = {}
    if len(events) != row["event_count"]:
        diff["count"] = [row["event_count"], len(events)]
    if row["orphan_warning"] != bool(notices):
        diff["orphan_warning"] = [row["orphan_warning"], bool(notices)]
    for i, (ev, expected) in enumerate(zip(events, row["events"])):
        apply_defaults(ev, DURATION, 10)
        actual = dict(title=ev.title, date=ev.date.isoformat() if ev.date else None,
                      start=ev.start_time.strftime("%H:%M") if ev.start_time else None,
                      end=ev.end_time.strftime("%H:%M") if ev.end_time else None,
                      end_date=ev.last_date.isoformat() if ev.last_date else None, location=ev.location,
                      confirm_location="location" in ev.ambiguous_fields)
        for field, value in expected.items():
            if actual[field] != value:
                diff[f"{i}.{field}"] = [value, actual[field]]
        if expected["start"] is None and not ev.is_all_day:
            diff[f"{i}.all_day"] = [True, False]
    return diff


@pytest.mark.parametrize("split,target,size", [("development", 95, 280), ("acceptance", 90, 70)])
def test_corpus(split, target, size):
    scored = [r for r in DATA["cases"] if r["split"] == split and not r["ambiguity"]]
    assert len(scored) == size
    errors = []
    for row in scored:
        try:
            diff = evaluate(row)
        except Exception as exc:
            diff = {"exception": type(exc).__name__}
        if diff:
            errors.append((row["id"], row["category"], row["text"], diff))
    passed = size - len(errors)
    summary = f"{split}: {passed}/{size} ({100*passed/size:.2f}%)"
    print(summary)
    if split == "development" or os.getenv("FCA_FINAL_REVIEW") == "1":
        print(Counter(r[1] for r in errors))
        for error in errors:
            print(json.dumps(error, ensure_ascii=False))
    if passed * 100 < target * size:
        pytest.fail(summary, pytrace=False)
