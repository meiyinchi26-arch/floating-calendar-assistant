"""HHMM (four digits, no colon) time recognition. Reference time: Wed 2026-11-18 09:30 Asia/Taipei."""
import datetime as dt

import pytest

from core.services.event_parser import parse_event

T = dt.time

# (text, start, end)  - 10+ HHMM cases from the specification table
HHMM_TIMES = [
    ("0900 開會", T(9), None),
    ("1030 客戶簡報", T(10, 30), None),
    ("1200 午餐", T(12), None),
    ("1330 專案討論", T(13, 30), None),
    ("1530 與主管面談", T(15, 30), None),
    ("1830 聚餐", T(18, 30), None),
    ("2359 系統維護", T(23, 59), None),
    ("0900-1030 部門會議", T(9), T(10, 30)),
    ("0900~1030 部門會議", T(9), T(10, 30)),
    ("0900 至 1200 開會", T(9), T(12)),
    ("09:00 至 12:00 開會", T(9), T(12)),
    ("會議時間 0900", T(9), None),
    ("0900 會議開始", T(9), None),
    ("11/20，0900 開會", T(9), None),
    ("Meeting at 0900", T(9), None),
    ("Standup 0930-1000", T(9, 30), T(10)),
    ("0300 開會", T(3), None),            # leading zero keeps 24-hour meaning: never turned into 15:00
]


@pytest.mark.parametrize("text,start,end", HHMM_TIMES)
def test_hhmm_is_read_as_24_hour_time(text, start, end, now):
    event = parse_event(text, now)
    assert (event.start_time, event.end_time) == (start, end)
    assert "start_time" not in event.ambiguous_fields


# numbers that must NOT become times
NOT_TIMES = [
    "會議室 0900",
    "專案編號 1030",
    "在 1030 會議室開會",
    "在 0900 會議室開會",
    "Room 0900",
    "1500 元",
    "2026年度計畫",
    "1030",                 # no context at all: asked, not guessed
    "電話 0900",
    "訂單 1030 已出貨",
]


@pytest.mark.parametrize("text", NOT_TIMES)
def test_codes_and_quantities_are_not_times(text, now):
    assert parse_event(text, now).start_time is None


@pytest.mark.parametrize("text", ["2460 開會", "2560 開會", "1265 開會", "2400 開會", "0960 開會"])
def test_invalid_hhmm_is_reported_not_converted(text, now):
    event = parse_event(text, now)
    assert event.start_time is None
    assert any("not a valid time" in w for w in event.warnings)


def test_unclear_four_digits_tell_the_user_how_to_fix(now):
    event = parse_event("1030", now)
    assert any("10:30" in w for w in event.warnings)


def test_after_zai_is_a_time_but_flagged(now):
    event = parse_event("在 1030 開會", now)
    assert event.start_time == T(10, 30)
    assert "start_time" in event.ambiguous_fields          # might be a room number: user confirms


def test_end_not_after_start_needs_confirmation(now):
    event = parse_event("1030-0900 開會", now)
    assert event.start_time == T(10, 30) and event.end_time is None
    assert "start_time" in event.ambiguous_fields


def test_existing_colon_and_chinese_formats_still_work(now):
    assert parse_event("15:30 開會", now).start_time == T(15, 30)
    assert parse_event("下午三點十五分開會", now).start_time == T(15, 15)
    assert parse_event("3 PM meeting", now).start_time == T(15)
    assert parse_event("下午兩點到四點 開會", now).end_time == T(16)
    assert parse_event("2026-11-20 0900 開會", now).start_time == T(9)
