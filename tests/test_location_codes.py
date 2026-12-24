"""Numeric room codes and short locations."""
import datetime as dt

import pytest

from core.services.event_parser import parse_event

T = dt.time

# (text, location, title, start)
CASES = [
    ("在 62500 開會", "62500", "開會", None),
    ("地點：62500", "62500", "", None),
    ("0900 部門會議\n地點：62500", "62500", "部門會議", T(9)),
    ("於 62500 開會", "62500", "開會", None),
    ("在 302 會議室", "302 會議室", "", None),
    ("1030 客戶簡報，在 302 會議室", "302 會議室", "客戶簡報", T(10, 30)),
    ("1300 專案討論，在台北辦公室", "台北辦公室", "專案討論", T(13)),
    ("地點在台北辦公室", "台北辦公室", "", None),
    ("0900 在 62500 開會", "62500", "開會", T(9)),
    ("在 0900 會議室開會", "0900 會議室", "開會", None),
    ("會議室 0900 開會", "會議室 0900", "開會", None),
    ("會議室 62500", "會議室 62500", "", None),
    ("Meeting at Room 62500", "Room 62500", "Meeting", None),
    ("Location: Conference Room 302", "Conference Room 302", "", None),
    ("Room 302 standup tomorrow 3pm", "Room 302", "Standup", T(15)),
]


@pytest.mark.parametrize("text,location,title,start", CASES)
def test_numeric_and_short_locations(text, location, title, start, now):
    event = parse_event(text, now)
    assert event.location == location
    assert event.start_time == start
    if title:
        assert event.title == title


def test_a_time_is_never_taken_as_a_location(now):
    event = parse_event("明天 10:30 在 12點 前到", now)
    assert event.location == ""


def test_five_digit_number_without_cue_is_not_a_location(now):
    assert parse_event("明天下午3點開會 62500", now).location == ""


@pytest.mark.parametrize("text, location, title", [
    ("明天下午3點 專案會議, 交管系62406", "交管系62406", "專案會議"),
    ("明天下午3點 專案會議 交管系 62406", "交管系 62406", "專案會議"),
    ("明天下午3點在交管系62406開會", "交管系62406", "開會"),
    ("明天下午3點開會在交管系62406教室", "交管系62406教室", "開會"),
    ("明天下午3點到管理學院62406開會", "管理學院62406", "開會"),
    ("明天下午3點 專案會議, 資工系4203", "資工系4203", "專案會議"),
    ("明天下午3點 專案會議, 資訊大樓B102", "資訊大樓B102", "專案會議"),
])
def test_a_department_or_building_with_a_room_number(text, location, title, now):
    event = parse_event(text, now)
    assert (event.location, event.title, event.start_time) == (location, title, T(15))


@pytest.mark.parametrize("text", [
    "明天下午3點 交管系 120人 說明會", "明天下午3點 交管系115學年說明會", "明天醫院 0900 回診", "明天下午3點 交管系開會",
])
def test_other_numbers_after_a_department_are_not_rooms(text, now):
    assert parse_event(text, now).location == ""
