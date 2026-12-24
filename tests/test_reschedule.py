"""Notices that something was moved: the new time is the event's, the old one is kept in ``moved_from``."""
import datetime as dt

import pytest

from core.services.timeline_parser import parse_events

NOW = dt.datetime(2026, 12, 24, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
D, T = dt.date, dt.time
OLD, NEW = (D(2026, 12, 29), T(14)), (D(2026, 12, 30), T(10))


def one(text):
    events = parse_events(text, NOW)
    assert len(events) == 1, [(e.title, e.date, e.start_time) for e in events]
    return events[0]


@pytest.mark.parametrize("text", [
    "管理會議由12/29 14:00改到12/30 10:00",
    "管理會議由 12/29(二) 14:00 改至 12/30(三) 10:00",
    "原訂12/29 14:00管理會議，改至12/30 10:00",
    "原定於12/29下午2點的管理會議，延期至12/30上午10點",
    "管理會議(原12/29 14:00)改期至12/30 10:00",
    "管理會議時間由12/29 14:00變更為12/30 10:00",
    "管理會議改期\n原時間：12/29 14:00\n新時間：12/30 10:00",
    "【管理會議異動通知】\n原訂時間：115/12/29 14:00\n更改後時間：115/12/30 10:00",
    "會議名稱：管理會議\n原會議時間：12/29 14:00\n會議時間：12/30 10:00",
])
def test_old_and_new_time(text):
    event = one(text)
    assert (event.title, (event.date, event.start_time), event.moved_from) == ("管理會議", NEW, OLD)
    assert event.end_date is None and not event.ambiguous_fields


def test_english():
    event = one("The budget review has been moved from Dec 29 2pm to Dec 30 10am in Room 302")
    assert ((event.date, event.start_time), event.moved_from, event.location) == (NEW, OLD, "Room 302")
    assert "budget review" in event.title and "moved" not in event.title


@pytest.mark.parametrize("text, title", [
    ("管理會議改期至12/30 10:00", "管理會議"), ("管理會議延期到12/30 10:00", "管理會議"),
    ("管理會議時間改為12/30 10:00", "管理會議"), ("【管理會議改期通知】會議日期：115/12/30 10:00", "管理會議"),
    ("【會議異動】管理會議 12/30 10:00", "管理會議"),
])
def test_only_the_new_time(text, title):
    event = one(text)
    assert (event.title, (event.date, event.start_time), event.moved_from) == (title, NEW, None)


@pytest.mark.parametrize("text, when, end, old", [
    ("管理會議由12/29 14:00改到15:30", (D(2026, 12, 29), T(15, 30)), None, OLD),               # another time that day
    ("管理會議由12/29 14:00-16:00改到12/30", (D(2026, 12, 30), T(14)), T(16), OLD),            # another day, same time
    ("管理會議由12/20 14:00改到12/30 10:00", NEW, None, (D(2026, 12, 20), T(14))),             # the old day is over
    ("管理會議由12/30改到1/5 14:00", (D(2027, 1, 5), T(14)), None, (D(2026, 12, 30), None)),
])
def test_what_is_not_repeated_stays(text, when, end, old):
    event = one(text)
    assert ((event.date, event.start_time), event.end_time, event.moved_from) == (when, end, old)


@pytest.mark.parametrize("text, title, when", [
    ("12/30 10:00 討論延期", "討論延期", NEW),
    ("12/30 10:00 組織調整說明會", "組織調整說明會", NEW),
    ("12/30 10:00 管理會議，地點改為 302 會議室", "管理會議", NEW),
    ("12/30 10:00 寄出會議變更通知", "寄出會議變更通知", NEW),
])
def test_other_changes_are_not_moves(text, title, when):
    event = one(text)
    assert (event.title, (event.date, event.start_time), event.moved_from) == (title, when, None)


def test_a_range_is_still_a_range():
    event = one("出差 12/29 14:00 到 12/30 10:00")
    assert (event.date, event.end_date, event.moved_from) == (D(2026, 12, 29), D(2026, 12, 30), None)


def test_several_moves_in_one_text():
    events = parse_events("管理會議由12/29 14:00改到12/30 10:00\n系務會議由12/29 16:00改到12/31 09:00", NOW)
    assert [(e.title, e.date, e.start_time, e.moved_from) for e in events] == [
        ("管理會議", *NEW, OLD), ("系務會議", D(2026, 12, 31), T(9), (D(2026, 12, 29), T(16)))]


def test_moved_from_is_not_sent_or_stored():
    event = one("管理會議由12/29 14:00改到12/30 10:00")
    assert "moved_from" not in event.to_dict()
    assert type(event).from_dict({**event.to_dict(), "moved_from": "x"}).moved_from is None
