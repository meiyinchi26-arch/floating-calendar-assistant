"""Events already in the calendars that overlap the new ones (core/services/conflicts.py, core/api.conflicts)."""
import datetime as dt
import json
from zoneinfo import ZoneInfo

import pytest

from core import api
from core.models.calendar_event import CalendarEvent
from core.services import calendar_service, google_rest
from core.services.conflicts import Clash, find, read_item, span
from tests.shared.fake_google import FakeGoogle

TZ = ZoneInfo("Asia/Taipei")
D, T = dt.date, dt.time


def at(day, hour, minute=0):
    return dt.datetime(2099, 11, day, hour, minute, tzinfo=TZ)


def ev(day=20, start=T(14), end=T(15), **kw):
    return CalendarEvent(title=kw.pop("title", "新活動"), date=D(2099, 11, day), start_time=start, end_time=end, **kw)


def busy(title, start, end, **kw):
    return {"summary": title, "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}, **kw}


def test_overlap_counts_touching_does_not():
    existing = [Clash("週會", at(20, 14, 30), at(20, 15, 30), calendar="Work"),
                Clash("午餐", at(20, 12), at(20, 14), calendar="Work"),          # ends as the new one starts
                Clash("晚會", at(20, 15), at(20, 16), calendar="Work")]          # starts as the new one ends
    assert [c.title for c in find([(0, ev())], existing, TZ)[0]] == ["週會"]


def test_all_day_events_and_drafts_count_for_the_whole_day():
    holiday = Clash("國慶日", at(20, 0), at(21, 0), all_day=True, calendar="Holidays")
    assert find([(0, ev())], [holiday], TZ)[0] == [holiday]
    trip = CalendarEvent(title="出差", date=D(2099, 11, 19), end_date=D(2099, 11, 21), is_all_day=True)
    assert [c.title for c in find([(0, trip)], [Clash("x", at(21, 23), at(22, 1), calendar="W")], TZ)[0]] == ["x"]


def test_two_new_events_that_clash_are_pointed_out():
    found = find([(0, ev(title="A")), (1, ev(start=T(14, 30), end=T(16), title="B")), (2, ev(start=T(16), end=T(17)))],
                 [], TZ)
    assert [(c.title, c.same_text) for c in found[0]] == [("B", True)] and [c.title for c in found[1]] == ["A"]
    assert 2 not in found


def test_a_draft_without_a_time_is_left_out():
    assert span(CalendarEvent(title="x"), TZ) is None
    assert span(ev(start=None, end=None), TZ) is None
    assert span(ev(end=None), TZ, 30) == (at(20, 14), at(20, 14, 30))
    assert find([(0, CalendarEvent(title="x"))], [Clash("y", at(20, 0), at(21, 0))], TZ) == {}


def test_what_does_not_count():
    assert read_item(busy("取消", at(20, 14), at(20, 15), status="cancelled"), "W", TZ) is None
    assert read_item(busy("在家工作", at(20, 9), at(20, 18), eventType="workingLocation"), "W", TZ) is None
    declined = busy("婉拒", at(20, 14), at(20, 15), attendees=[{"self": True, "responseStatus": "declined"}])
    assert read_item(declined, "W", TZ) is None
    free = busy("有空也算", at(20, 14), at(20, 15), transparency="transparent")
    assert read_item(free, "W", TZ).title == "有空也算"
    private = {"start": {"dateTime": "2099-11-20T06:00:00Z"}, "end": {"dateTime": "2099-11-20T07:00:00Z"}}
    assert read_item(private, "W", TZ).title == "" and read_item(private, "W", TZ).start == at(20, 14)


def test_when_is_short():
    assert Clash("x", at(20, 14), at(20, 15)).when(TZ) == "11/20 14:00–15:00"
    assert Clash("x", at(20, 22), at(21, 2)).when(TZ) == "11/20 22:00 – 11/21 02:00"
    assert Clash("x", at(20, 0), at(21, 0), all_day=True).when(TZ) == "11/20"
    assert Clash("x", at(20, 0), at(23, 0), all_day=True).when(TZ) == "11/20–11/22"


@pytest.fixture
def google(monkeypatch):
    server = FakeGoogle()
    monkeypatch.setattr(google_rest, "BASE_URL", server.url)
    monkeypatch.setattr(calendar_service.time, "sleep", lambda s: None)
    yield server
    server.stop()


def drafts(*events):
    return json.dumps([{"key": i, "draft": e.to_dict()} for i, e in enumerate(events)])


def test_reads_every_calendar_the_user_can_see(google):
    google.existing = {
        "me@example.com": [busy("看牙醫", at(20, 13, 30), at(20, 14, 30))],
        "team@group.calendar.google.com": [busy("團隊週會", at(20, 14, 45), at(20, 16))],      # read-only calendar
        "work@group.calendar.google.com": [busy("別天", at(21, 14), at(21, 15))],
    }
    result = json.loads(api.conflicts("good-token", drafts(ev(), ev(day=22, start=T(9), end=T(10))), "Asia/Taipei"))
    assert result["error"] == "" and result["unchecked"] == []
    assert [(c["title"], c["calendar"], c["when"]) for c in result["conflicts"]["0"]] == [
        ("看牙醫", "me@example.com", "11/20 13:30–14:30"), ("團隊週會", "Team", "11/20 14:45–16:00")]
    assert "1" not in result["conflicts"]
    lists = [q for m, p, q in google.requests if p.endswith("/events")]
    assert len(lists) == 3 and all(q["singleEvents"] == "true" for q in lists)
    assert lists[0]["timeMin"].startswith("2099-11-20T14:00") and lists[0]["timeMax"].startswith("2099-11-22T10:00")


def test_an_unreadable_calendar_is_named_and_the_others_still_checked(google):
    google.unreadable = {"team@group.calendar.google.com"}
    google.existing = {"me@example.com": [busy("看牙醫", at(20, 13, 30), at(20, 14, 30))]}
    result = json.loads(api.conflicts("good-token", drafts(ev()), "Asia/Taipei"))
    assert result["unchecked"] == ["Team"] and [c["title"] for c in result["conflicts"]["0"]] == ["看牙醫"]


def test_rejected_sign_in(google):
    result = json.loads(api.conflicts("bad-token", drafts(ev()), "Asia/Taipei"))
    assert result["needs_signin"] and result["conflicts"] == {}


def test_nothing_is_asked_while_no_draft_has_a_time(google):
    result = json.loads(api.conflicts("good-token", drafts(CalendarEvent(title="x")), "Asia/Taipei"))
    assert result["conflicts"] == {} and google.requests == []


def test_the_calendar_picker_still_lists_only_writable_calendars(google):
    assert [c["name"] for c in json.loads(api.list_calendars("good-token"))["calendars"]] == ["me@example.com", "Work"]


def test_the_setting_is_kept(tmp_path):
    path = str(tmp_path / "settings.json")
    assert json.loads(api.load_settings(path))["check_conflicts"] is True
    api.save_settings(path, json.dumps({"check_conflicts": False}))
    assert json.loads(api.load_settings(path))["check_conflicts"] is False
