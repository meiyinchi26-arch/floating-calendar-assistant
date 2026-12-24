"""Contract for the offline desktop parser, including cases without a draft."""
import datetime as dt

from core.services.capture_parser import parse_capture
from core.services.event_validator import apply_defaults, validate


def test_unmatched_end_warns_without_a_draft(now):
    notices = []
    assert parse_capture("12/18\n17:10 結束", now, warnings=notices) == []
    assert notices and "17:10" in notices[0]


def test_unnamed_end_attaches_to_the_only_open_meeting(now):
    notices = []
    event, = parse_capture("12/18\n13:00 計畫會議開始\n15:20 結束", now, warnings=notices)
    assert not notices and event.end_time == dt.time(15, 20)
    assert "end_time" in event.ambiguous_fields


def test_new_year_and_configurable_default(now):
    event, = parse_capture("12/31 23:50 夜間值班", now, 40)
    assert event.end_date == dt.date(2027, 1, 1) and event.end_time == dt.time(0, 30)
    assert "end_time" in event.defaulted_fields
    assert validate(apply_defaults(event, 40, 10), now.date()).is_valid


def test_overnight_inherits_agenda_date(now):
    _, event = parse_capture("12/31\n20:15 報到\n23:00-02:00 夜間值班", now)
    assert event.end_date == dt.date(2027, 1, 1) and event.end_time == dt.time(2)
    assert "end_time" not in event.defaulted_fields


def test_reversed_daytime_range_is_not_automatic_overnight(now):
    event, = parse_capture("12/31 15:00-13:00 進度會議", now)
    assert event.end_date is None and event.warnings
