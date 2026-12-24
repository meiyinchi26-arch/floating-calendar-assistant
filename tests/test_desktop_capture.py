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


def test_room_code_in_the_middle_of_a_timed_line_is_not_a_second_meeting(now):
    event, = parse_capture("12月24日(四)14:00在會議室 1030 召開專案會議", now)
    assert (event.title, event.location, event.start_time) == ("專案會議", "會議室 1030", dt.time(14))


def test_noon_in_the_middle_of_an_agenda(now):
    events = parse_capture("下週三\n10:00 安全會議\n中午聚餐\n14:00 簡報", now)
    assert [e.start_time for e in events] == [dt.time(10), dt.time(12), dt.time(14)]
    assert events[1].title == "聚餐" and events[1].date == dt.date(2026, 11, 25)


def test_explicit_next_day_beats_duration_and_clock_order(now):
    for text in ("明天 23:15 - 次日 09:00 系統維護", "明天晚上十一點到隔天早上九點值班",
                 "明天 08:00 至翌日 09:00 訓練"):
        event, = parse_capture(text, now)
        assert event.end_date == dt.date(2026, 11, 20) and event.end_time == dt.time(9)
        assert "end_time" not in event.defaulted_fields
