import datetime as dt

from core.models.calendar_event import CalendarEvent
from core.services.event_validator import apply_defaults, validate

TODAY = dt.date(2026, 11, 18)


def ev(**kw):
    base = dict(title="WSP Meeting", date=dt.date(2026, 11, 20), start_time=dt.time(15, 0),
                confidence=0.95)
    base.update(kw)
    return CalendarEvent(**base)


def test_defaults_fill_end_time_and_reminder_and_are_marked():
    e = apply_defaults(ev(), 60, 10)
    assert e.end_time == dt.time(16, 0) and e.reminder_minutes == 10
    assert e.defaulted_fields == {"end_time", "reminder"}


def test_stated_end_time_is_not_marked_default():
    e = apply_defaults(ev(end_time=dt.time(17, 0)), 60, 10)
    assert e.end_time == dt.time(17, 0) and "end_time" not in e.defaulted_fields


def test_default_crossing_midnight_leaves_end_missing():
    e = apply_defaults(ev(start_time=dt.time(23, 30)), 60, 10)
    assert e.end_time is None
    r = validate(e, TODAY)
    assert r.is_valid and "end time" in r.missing_optional


def test_complete_event_is_valid():
    r = validate(apply_defaults(ev(location="Taipei"), 60, 10), TODAY)
    assert r.is_valid and not r.errors and not r.warnings


def test_missing_essentials_block_confirmation():
    r = validate(CalendarEvent(), TODAY)
    assert not r.is_valid
    assert set(r.missing_essential) == {"title", "date", "start time"}
    assert {"title", "date", "start_time"} <= r.invalid_fields


def test_end_before_start_is_error():
    r = validate(ev(end_time=dt.time(14, 0)), TODAY)
    assert not r.is_valid and "end_time" in r.invalid_fields


def test_all_day_needs_no_times():
    r = validate(ev(start_time=None, is_all_day=True), TODAY)
    assert r.is_valid


def test_past_date_and_low_confidence_warn_but_allow():
    r = validate(ev(date=dt.date(2026, 11, 1), confidence=0.3, end_time=dt.time(16, 0)), TODAY)
    assert r.is_valid and len(r.warnings) == 2


def test_format_errors_block_and_highlight():
    r = validate(ev(date=None), TODAY, format_errors=["date"])
    assert not r.is_valid and r.errors == ["Invalid date format"] and r.missing_essential == []


def test_ambiguous_fields_block_until_acknowledged():
    e = apply_defaults(ev(ambiguous_fields={"date", "start_time"}), 60, 10)
    r = validate(e, TODAY)
    assert not r.is_valid and r.needs_confirmation == ["date", "start time"]
    assert validate(e, TODAY, acknowledged=True).is_valid


def test_unambiguous_event_needs_no_acknowledgement():
    assert validate(apply_defaults(ev(), 60, 10), TODAY).needs_confirmation == []


def test_ambiguity_does_not_hide_missing_information():
    r = validate(CalendarEvent(ambiguous_fields={"date"}), TODAY, acknowledged=True)
    assert not r.is_valid and "title" in r.missing_essential


def test_invalid_guest_format_blocks_confirmation():
    r = validate(apply_defaults(ev(), 60, 10), TODAY, format_errors=["attendees"])
    assert not r.is_valid and r.errors == ["Invalid guests format"] and "attendees" in r.invalid_fields


def test_auto_detected_guests_need_acknowledgement():
    e = apply_defaults(ev(attendees=["a@b.com"], ambiguous_fields={"attendees"}), 60, 10)
    assert validate(e, TODAY).needs_confirmation == ["guests"]
    assert validate(e, TODAY, acknowledged=True).is_valid
