"""Approved outcomes for the 20 formerly unscored selections, keyed by the original IDs."""
import json
from pathlib import Path

import pytest

from core.services.capture_parser import parse_capture
from core.services.event_validator import apply_defaults, validate
from tests.test_parser_tw import DATA, DURATION, NOW

CASES = {row["id"]: row["text"] for row in DATA["cases"] if row["ambiguity"]}
DECISIONS = json.loads(Path(__file__).with_name("parser_tw_decisions.json").read_text(encoding="utf-8"))


def test_all_prior_ambiguities_have_a_decision():
    assert set(DECISIONS) == set(CASES) == {f"TW{i}" for i in range(351, 371)}
    assert sorted(map(len, DECISIONS.values())) == [0] * 12 + [1] * 8


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_approved_decision(case_id):
    notices = []
    events = parse_capture(CASES[case_id], NOW, DURATION, notices)
    assert not notices
    assert len(events) == len(DECISIONS[case_id])
    for event, expected in zip(events, DECISIONS[case_id]):
        apply_defaults(event, DURATION, 10)
        assert {
            "title": event.title,
            "date": event.date.isoformat() if event.date else None,
            "start": event.start_time.strftime("%H:%M") if event.start_time else None,
            "end": event.end_time.strftime("%H:%M") if event.end_time else None,
            "end_date": event.last_date.isoformat() if event.last_date else None,
            "location": event.location,
            "is_all_day": event.is_all_day,
            "confirm": sorted(event.ambiguous_fields),
            "description": event.description,
        } == expected
        assert ("end_time" in event.defaulted_fields) == bool(expected["start"])
        result = validate(event, NOW.date())
        assert not result.is_valid and result.needs_confirmation
        assert set(result.missing_essential) == {
            name for field, name in (("date", "date"), ("start", "start time")) if not expected[field]
        }
