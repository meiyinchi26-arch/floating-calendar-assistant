"""What the filter for non-events must not lose, and what the window says when nothing is left."""
import datetime as dt

import pytest

from core.services.capture_parser import parse_capture

DAY = dt.date(2026, 12, 30)


@pytest.mark.parametrize("text,title", [
    ("12/30 口試", "口試"), ("12/30 期末考", "期末考"), ("12/30 繳學費", "繳學費"), ("12/30 倒垃圾", "倒垃圾"),
    ("12/30 帶小孩打疫苗", "帶小孩打疫苗"), ("12/30 跨年", "跨年"), ("12/30 中秋烤肉", "中秋烤肉"), ("12/30 好市多採買", "好市多採買"),
])
def test_a_day_with_something_on_it(now, text, title):
    event, = parse_capture(text, now)
    assert (event.title, event.date, event.start_time) == (title, DAY, None)


def test_a_relative_day_counts_too(now):
    event, = parse_capture("明天口試", now)
    assert event.title == "口試" and event.date == dt.date(2026, 11, 19)


@pytest.mark.parametrize("text", ["12/30 天氣很冷", "明天會很忙", "今天好累", "12/30 是假日嗎？", "昨天跨年"])
def test_remarks_about_a_day_are_not_events(now, text):
    assert parse_capture(text, now) == []


def test_only_a_day_and_a_time(now):
    event, = parse_capture("12/30 14:00", now)
    assert (event.title, event.date, event.start_time) == ("", DAY, dt.time(14))


@pytest.mark.parametrize("title", ["取消訂單說明會", "取消會員資格審查會議"])
def test_a_title_about_cancelling_is_kept_to_be_checked(now, title):
    event, = parse_capture(f"12/30 14:00 {title}", now)
    assert event.title == title and event.start_time == dt.time(14)
    assert "title" in event.ambiguous_fields and "cancellation" in event.warnings[-1]


@pytest.mark.parametrize("text", ["12/30 14:00 取消會議", "12/30 14:00 會議取消", "12/30 14:00 的例會已取消了", "12/30 取消管理會議"])
def test_a_cancelled_event_is_left_out(now, text):
    skipped = []
    assert parse_capture(text, now, skipped=skipped) == [] and skipped


@pytest.mark.parametrize("text,title,old", [
    ("會議取消後改為12/30 14:00專案討論", "專案討論", None),
    ("原12/29會議取消，改於12/30 14:00召開管理會議", "管理會議", (dt.date(2026, 12, 29), None)),
    ("管理會議取消，改於12/30 14:00", "管理會議", None),
])
def test_cancelled_and_held_at_another_time(now, text, title, old):
    event, = parse_capture(text, now)
    assert (event.title, event.date, event.start_time, event.moved_from) == (title, DAY, dt.time(14), old)


def test_an_updated_time_is_not_a_timestamp(now):
    event, = parse_capture("更新時間：12/30 14:00 管理會議", now)
    assert (event.title, event.start_time) == ("管理會議", dt.time(14))
    assert parse_capture("更新時間：12/30 14:00", now) == []


def test_before_the_noon_break_is_not_noon(now):
    event, = parse_capture("12/30 中午休息前開會", now)
    assert event.start_time is None


def test_left_out_lines_are_mentioned(now):
    event, = parse_capture("12/30 10:00 管理會議\n12/30 14:00 會議取消", now)
    assert event.title == "管理會議" and "會議取消" in event.warnings[-1]
