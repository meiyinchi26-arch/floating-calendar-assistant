"""Events over several days: "12/20-12/22", "12/20 09:00 到 12/22 17:00"."""
import datetime as dt

import pytest

from core.models.calendar_event import CalendarEvent
from core.services.calendar_service import build_event_body
from core.services.event_parser import parse_event
from core.services.event_validator import apply_defaults, validate
from core.services.timeline_parser import parse_events

NOW = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
D = dt.date


@pytest.mark.parametrize("text, first, last, title", [
    ("12/20-12/22 台北出差", D(2026, 12, 20), D(2026, 12, 22), "台北出差"),
    ("12/20 至 12/22 員工旅遊", D(2026, 12, 20), D(2026, 12, 22), "員工旅遊"),
    ("12月20日到12月22日 研討會", D(2026, 12, 20), D(2026, 12, 22), "研討會"),
    ("12月20日至22日 會議", D(2026, 12, 20), D(2026, 12, 22), "會議"),
    ("12/20-25 出差", D(2026, 12, 20), D(2026, 12, 25), "出差"),
    ("2026/12/20~2026/12/22 年終盤點", D(2026, 12, 20), D(2026, 12, 22), "年終盤點"),
    ("12/30-1/2 跨年旅行", D(2026, 12, 30), D(2027, 1, 2), "跨年旅行"),
    ("2026/12/30-2027/1/2 旅行", D(2026, 12, 30), D(2027, 1, 2), "旅行"),
    ("12/19(六)-12/21(一) 墾丁三天兩夜", D(2026, 12, 19), D(2026, 12, 21), "墾丁三天兩夜"),
    ("下週三到週五 出差", D(2026, 12, 16), D(2026, 12, 18), "出差"),
    ("明天到後天 出差", D(2026, 12, 11), D(2026, 12, 12), "出差"),
    ("Dec 30 - Jan 2 trip", D(2026, 12, 30), D(2027, 1, 2), "Trip"),
])
def test_a_date_range_is_one_all_day_event(text, first, last, title):
    event = parse_event(text, NOW)
    assert (event.date, event.end_date, event.title, event.is_all_day) == (first, last, title, True)
    assert not event.ambiguous_fields and validate(apply_defaults(event, 60, 10), NOW.date()).is_valid


def test_times_on_both_days():
    event, = parse_events("12/20 09:00 到 12/22 17:00 研習營", NOW)
    assert (event.date, event.start_time, event.end_date, event.end_time) == \
        (D(2026, 12, 20), dt.time(9), D(2026, 12, 22), dt.time(17))
    body = build_event_body(apply_defaults(event, 60, 10))
    assert body["start"]["dateTime"] == "2026-12-20T09:00:00" and body["end"]["dateTime"] == "2026-12-22T17:00:00"


def test_a_start_time_only_needs_an_end_time():
    event = apply_defaults(parse_event("12/20 09:00 - 12/22 出差", NOW), 60, 10)
    assert event.end_time is None and "end_time" not in event.defaulted_fields     # 60 minutes would end on day one
    assert "end time" in validate(event, NOW.date()).missing_essential


def test_daily_times_are_not_guessed():
    event = parse_event("12/20-12/22 09:00-17:00 研習", NOW)
    assert event.is_all_day and event.end_date == D(2026, 12, 22) and "date" in event.ambiguous_fields
    assert any("every day" in w for w in event.warnings)


@pytest.mark.parametrize("text", ["12/22-12/20 錯誤", "12/20-32 錯", "12/20 9-11 開會", "12/20 10:00-12:00 會議"])
def test_not_a_range(text):
    assert parse_event(text, NOW).end_date is None


def test_all_day_body_ends_after_the_last_day():
    event = CalendarEvent(title="出差", date=D(2026, 12, 20), end_date=D(2026, 12, 22), is_all_day=True)
    body = build_event_body(event)
    assert body["start"] == {"date": "2026-12-20"} and body["end"] == {"date": "2026-12-23"}


def test_validation_of_the_end():
    base = dict(title="x", date=D(2026, 12, 20), start_time=dt.time(9), end_time=dt.time(8))
    assert validate(CalendarEvent(**base, end_date=D(2026, 12, 21)), NOW.date()).is_valid   # 8:00 on the next day
    assert "end_time" in validate(CalendarEvent(**base), NOW.date()).invalid_fields
    before = validate(CalendarEvent(**base, end_date=D(2026, 12, 19)), NOW.date())
    assert not before.is_valid and "end_date" in before.invalid_fields


def test_survives_json():
    event = parse_event("12/20-12/22 台北出差", NOW)
    assert CalendarEvent.from_dict(event.to_dict()) == event


def test_windows_form(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.event_preview import EventPreview
    QApplication.instance() or QApplication([])
    form = EventPreview()
    form.set_event(apply_defaults(parse_event("12/20-12/22 台北出差", NOW), 60, 10))
    assert form.end_date.text() == "2026-12-22"
    assert form.read_event()[0].end_date == D(2026, 12, 22)

    form.set_event(apply_defaults(parse_event("12/20 下午3點 開會", NOW), 60, 10))
    assert form.end_date.text() == "" and form.end.text() == "16:00"
    form.end_date.setText("2026-12-21")                      # the default end time no longer fits
    assert form.end.text() == ""
    form.end.setText("10:00")
    event, bad = form.read_event()
    assert not bad and validate(event, NOW.date()).is_valid
    form.end_date.setText("2026-13-01")
    assert "end_date" in form.read_event()[1]
