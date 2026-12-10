"""Texts laid out as fields ("場次名稱" on one line, its value on the next)."""
import datetime as dt

import pytest

from core.services.timeline_parser import parse_events

NOW = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
D, T = dt.date, dt.time


def one(text):
    events = parse_events(text, NOW)
    assert len(events) == 1, [e.title for e in events]
    return events[0]


def test_the_name_under_its_label_is_the_title():
    event = one("場次名稱\n2027 Chosen Festival\n\n場次日期\n2027-01-16 10:00 ~2027-01-17 22:00")
    assert event.title == "2027 Chosen Festival"                       # "2027" is not 20:27
    assert (event.date, event.start_time, event.end_date, event.end_time) == (D(2027, 1, 16), T(10), D(2027, 1, 17), T(22))
    assert not event.warnings and not event.ambiguous_fields


@pytest.mark.parametrize("text, title, location", [
    ("活動名稱：年終尾牙\n活動時間：2026/12/20 18:00\n活動地點：君悅酒店", "年終尾牙", "君悅酒店"),
    ("會議主題\n專案進度檢討\n\n會議時間\n12/20 14:00-15:00\n\n會議地點\n302 會議室", "專案進度檢討", "302 會議室"),
    ("Event name\nTech Summit 2027\n\nDate\n2027-01-16 10:00 ~ 2027-01-17 22:00\n\nVenue\nNangang Exhibition Center",
     "Tech Summit 2027", "Nangang Exhibition Center"),
    ("課程名稱：Python 入門\n上課時間：12/20 09:00-12:00", "Python 入門", ""),
])
def test_label_and_value(text, title, location):
    event = one(text)
    assert (event.title, event.location) == (title, location) and event.date and event.start_time


def test_date_and_time_in_separate_fields_and_other_fields_kept():
    event = one("演出名稱\n五月天演唱會\n演出日期\n2027/3/5\n演出時間\n19:30\n主辦單位\n相信音樂")
    assert (event.title, event.date, event.start_time) == ("五月天演唱會", D(2027, 3, 5), T(19, 30))
    assert event.description == "主辦單位: 相信音樂"


def test_several_records():
    events = parse_events("場次名稱\nA 場\n場次日期\n2027-01-16 10:00\n\n場次名稱\nB 場\n場次日期\n2027-01-17 14:00", NOW)
    assert [(e.title, e.date, e.start_time) for e in events] == [("A 場", D(2027, 1, 16), T(10)), ("B 場", D(2027, 1, 17), T(14))]


@pytest.mark.parametrize("text", ["名稱\n2027 Chosen Festival", "活動時間：明天下午三點", "地點\n302 會議室\n明天下午三點開會"])
def test_not_enough_for_a_form(text):
    """A name and a date or time are both needed; otherwise the other rules read the text."""
    from core.services.form_parser import parse_form
    assert parse_form(text, NOW) is None


@pytest.mark.parametrize("text, title, date", [
    ("時間：12/20 9:00 開會", "開會", D(2026, 12, 20)),               # a date right after the label's colon
    ("活動時間：2026/12/20 18:00 尾牙", "尾牙", D(2026, 12, 20)),
])
def test_label_on_the_same_line_as_the_event(text, title, date):
    event = one(text)
    assert (event.title, event.date) == (title, date)
