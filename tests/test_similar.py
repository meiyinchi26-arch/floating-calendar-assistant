"""Finding the event a notice gives a new time for, and moving it (core/services/similar.py, update_event)."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from core.models.calendar_event import CalendarEvent
from core.services import google_rest
from core.services.calendar_service import CalendarAuthError, CalendarError, CalendarService, Update
from core.services.similar import find, likeness
from tests.shared.fake_google import FakeGoogle

TZ = ZoneInfo("Asia/Taipei")
NOW = dt.datetime(2026, 12, 24, 9, 0, tzinfo=TZ)
ME, WORK, TEAM = "me@example.com", "work@group.calendar.google.com", "team@group.calendar.google.com"
D, T = dt.date, dt.time


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(google_rest, "BASE_URL", fake.url)
    yield fake
    fake.stop()


def service(token="good-token"):
    return CalendarService(lambda: google_rest.RestClient(token), sleep=lambda s: None)


def draft(title="管理會議", date=D(2026, 12, 30), start=T(10), end=T(12), **kw):
    return CalendarEvent(title=title, date=date, start_time=start, end_time=end, **kw)


def old(google, title="管理會議", day="2026-12-29", start="14:00", end="16:00", calendar=ME, **more):
    return google.add_existing(calendar, title, f"{day}T{start}:00+08:00", f"{day}T{end}:00+08:00", **more)


def ids(google, event):
    return [m.event_id for m in find(service(), [(0, event)], "Asia/Taipei", NOW).get(0, [])]


@pytest.mark.parametrize("a, b", [
    ("管理會議", "管理會議"), ("管理會議", "【管理會議通知】"), ("管理會議改期", "管理會議"), ("系務會議", "第3次系務會議"),
    ("產學合作會議", "產學合作討論會議"), ("Budget Review", "budget review!"), ("會議", "會議"), ("第三次系務會議", "第3次系務會議"),
])
def test_names_that_are_alike(a, b):
    assert likeness(a, b) >= 0.85 and likeness(b, a) >= 0.85


@pytest.mark.parametrize("a, b", [
    ("管理會議", "會議"), ("會議", "系務會議"), ("第3次系務會議", "第4次系務會議"), ("管理會議", "系務會議"), ("管理會議", "管理審查會議"),
    ("meeting", "Budget meeting"), ("", "管理會議"), ("會議", "開會"), ("論文口試 A組", "論文指導 B組"),
])
def test_names_that_are_not(a, b):
    assert likeness(a, b) == 0 and likeness(b, a) == 0


def test_the_old_event_is_found_with_what_the_user_needs_to_know(google):
    event = old(google, attendees=[{"email": ME, "self": True}, {"email": "amy@x.com"}, {"email": "room", "resource": True}])
    old(google, "系務會議")
    [match] = find(service(), [(0, draft()), (1, draft("午餐"))], "Asia/Taipei", NOW)[0]
    assert (match.event_id, match.calendar_id, match.etag, match.guests) == (event["id"], ME, '"1"', 1)
    assert match.editable and not match.recurring and match.event.when(TZ) == "12/29 14:00–16:00"


def test_where_it_is_looked_for(google):
    old(google, day="2026-12-23")                                   # over
    old(google, day="2027-02-10")                                   # too far away
    old(google, calendar=TEAM)                                      # a calendar the user can only read
    assert ids(google, draft()) == []
    next_month = old(google, day="2027-01-05")
    assert ids(google, draft()) == [next_month["id"]]               # not only in the same month


def test_an_event_already_at_the_new_time_needs_no_move(google):
    old(google, day="2026-12-30", start="10:00", end="12:00")
    assert ids(google, draft()) == []
    assert ids(google, draft(end=T(11), defaulted_fields={"end_time"})) == []
    assert ids(google, draft(end=T(11))) != []                      # it ends earlier now


def test_the_time_named_in_the_notice_comes_first(google):
    near, named, over = old(google, day="2026-12-31"), old(google, day="2027-01-08"), old(google, day="2026-12-22")
    assert ids(google, draft()) == [near["id"], named["id"]]
    assert ids(google, draft(moved_from=(D(2027, 1, 8), T(14)))) == [named["id"], near["id"]]
    assert ids(google, draft(moved_from=(D(2026, 12, 22), T(14))))[0] == over["id"]


def test_one_occurrence_of_a_series_and_other_peoples_events(google):
    for day in ("2027-01-12", "2026-12-29", "2027-01-05"):
        old(google, day=day, recurringEventId="weekly")
    [match] = find(service(), [(0, draft())], "Asia/Taipei", NOW)[0]
    assert match.recurring and match.event.start.day == 29
    google.existing.clear()
    old(google, organizer={"email": "boss@x.com"}, attendees=[{"self": True, "responseStatus": "accepted"}])
    assert not find(service(), [(0, draft())], "Asia/Taipei", NOW)[0][0].editable


def test_nothing_to_look_for_asks_nothing(google):
    assert find(service(), [(0, draft(title="")), (1, draft(date=None))], "Asia/Taipei", NOW) == {}
    assert google.requests == []
    google.unreadable = {ME}
    event = old(google, calendar=WORK)
    assert ids(google, draft()) == [event["id"]]                    # one unreadable calendar does not hide the others


# ---- moving it ------------------------------------------------------------------------------
def update(event, **kw):
    return Update(ME, event["id"], event["etag"], **kw)


def test_only_time_and_place_change(google):
    event = old(google, description="議程", location="舊會議室", attendees=[{"email": "amy@x.com"}])
    done = service().update_event(draft("別的名稱", description="新", attendees=["bob@x.com"], color_id="5"), update(event))
    assert done.updated and done.html_link == "https://calendar.example/old"
    assert (event["start"]["dateTime"], event["end"]["dateTime"]) == ("2026-12-30T10:00:00+08:00", "2026-12-30T12:00:00+08:00")
    assert (event["summary"], event["description"], event["location"]) == ("管理會議", "議程", "舊會議室")
    assert event["attendees"] == [{"email": "amy@x.com"}] and "colorId" not in event and google.events == {}
    assert google.requests[-1][2]["sendUpdates"] == "none"


def test_a_new_place_and_telling_the_guests(google):
    event = old(google, location="舊會議室")
    service().update_event(draft(location="交管系62406"), update(event, notify=True))
    assert event["location"] == "交管系62406" and google.requests[-1][2]["sendUpdates"] == "all"


def test_between_timed_and_all_day(google):
    event = old(google)
    service().update_event(CalendarEvent(title="管理會議", date=D(2026, 12, 30), is_all_day=True), update(event))
    assert (event["start"], event["end"]) == ({"date": "2026-12-30"}, {"date": "2026-12-31"})
    service().update_event(draft(), update(event))
    assert "date" not in event["start"] and event["start"]["dateTime"] == "2026-12-30T10:00:00+08:00"


def test_an_event_changed_meanwhile_is_left_alone(google):
    event = old(google)
    seen = update(event)
    event["etag"], event["start"] = '"7"', {"dateTime": "2026-12-29T15:00:00+08:00"}
    with pytest.raises(CalendarError, match="changed in Google Calendar"):
        service().update_event(draft(), seen)
    assert event["start"]["dateTime"] == "2026-12-29T15:00:00+08:00"


def test_a_lost_answer_is_not_an_error(google):
    event = old(google)
    google.drop_answers = 1
    assert service().update_event(draft(), update(event)).updated
    assert event["etag"] == '"2"'                                   # changed once


def test_errors(google):
    with pytest.raises(CalendarError, match="no longer in Google Calendar"):
        service().update_event(draft(), Update(ME, "gone", '"1"'))
    with pytest.raises(CalendarAuthError):
        service("bad").update_event(draft(), update(old(google)))
    with pytest.raises(CalendarError, match="could not be identified"):
        service().update_event(draft(), Update(ME, "x", ""))


def test_new_and_moved_events_in_one_go(google):
    event = old(google)
    results = service().create_events([(0, draft()), (1, draft("午餐"))], ME, nonce="n", updates={0: update(event)})
    assert [r.created.updated for r in results] == [True, False] and google.titles() == ["午餐"]


def test_googles_own_client_takes_the_same_call():
    from google.oauth2.credentials import Credentials
    from core.services.calendar_service import build_google_service
    request = build_google_service(Credentials(token="x")).events().patch(
        calendarId=ME, eventId="e", body={"start": {"date": None}}, sendUpdates="all")
    request.headers["If-Match"] = '"1"'
    assert request.method == "PATCH" and '"date": null' in request.body
