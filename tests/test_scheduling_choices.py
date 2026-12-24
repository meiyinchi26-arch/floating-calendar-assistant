"""Check additional wordings, including confirmed values adjacent to unresolved choices."""
import datetime as dt

import pytest

from core.services.capture_parser import parse_capture
from core.services.event_validator import validate


def test_date_options_leave_the_clock_alone(now):
    event, = parse_capture("12/21 或 12/24 13:00-15:00 設計審查", now)
    assert (event.title, event.date, event.end_date) == ("設計審查", None, None)
    assert (event.start_time, event.end_time) == (dt.time(13), dt.time(15))
    assert event.ambiguous_fields == {"date"}
    assert "2026-12-21" in event.description and "2026-12-24" in event.description
    assert not any("using" in w for w in event.warnings)


@pytest.mark.parametrize("clocks", ["13:00 或 17:00", "上午九點或者下午三點", "十點或十一點或兩點"])
def test_time_options_are_one_incomplete_draft(now, clocks):
    event, = parse_capture(f"後天 {clocks} 皆可 技術討論", now)
    assert (event.title, event.date) == ("技術討論", dt.date(2026, 11, 20))
    assert event.start_time is event.end_time is None and not event.is_all_day
    assert event.ambiguous_fields == {"start_time"} and clocks in event.description
    assert not any("using" in w or "assumed" in w for w in event.warnings)


@pytest.mark.parametrize("separator", ["，", "\n"])
def test_place_options_stay_with_their_meeting(now, separator):
    first, second = parse_capture(
        f"明天 09:00 例會{separator}地點：A 館或 B 館待確認\n明天 14:00 審查", now)
    assert first.location == "" and first.ambiguous_fields == {"location"}
    assert "A 館" in first.description and "B 館" in first.description
    assert not validate(first, now.date()).is_valid
    assert second.title == "審查" and not second.location and not second.description
    assert "location" not in second.ambiguous_fields


def test_topic_with_a_conjunction_is_not_a_clock_choice(now):
    event, = parse_capture("明天 09:00-10:00 自建或採購討論", now)
    assert event.title == "自建或採購討論"
    assert (event.start_time, event.end_time) == (dt.time(9), dt.time(10))


@pytest.mark.parametrize("text", [
    "下週 10:00 開會", "下個月中 09:00 聚餐",
    "下禮拜挑一天討論", "下週簡報", "下個月中討論", "月底前找個時間吃飯", "這幾天找一天 10:00 聚餐",
])
def test_an_unsettled_period_is_not_an_appointment(now, text):
    assert parse_capture(text, now) == []


@pytest.mark.parametrize("text,day", [
    ("月底前繳交報告", dt.date(2026, 11, 30)),
    ("下個月底前完成專案", dt.date(2026, 12, 31)),
])
def test_month_end_deadline_remains_an_all_day_draft(now, text, day):
    event, = parse_capture(text, now)
    assert event.date == day and event.is_all_day
    assert event.start_time is event.end_time is None and "date" in event.ambiguous_fields


def test_exact_day_takes_priority_over_week_only(now):
    event, = parse_capture("下週 11/26 產品簡報", now)
    assert event.title == "產品簡報" and event.date == dt.date(2026, 11, 26)


def test_a_clock_can_anchor_a_month_end_meeting(now):
    event, = parse_capture("月底 10:00 專案會議", now)
    assert (event.date, event.start_time) == (dt.date(2026, 11, 30), dt.time(10))
