import datetime as dt
import json

import httplib2
import pytest
from googleapiclient.errors import HttpError

from core.models.calendar_event import CalendarEvent
from core.services.calendar_service import (
    CalendarAuthError, CalendarError, CalendarService, build_event_body, make_event_id,
)

D, T = dt.date, dt.time


def ev(**kw):
    base = dict(title="WSP Meeting", date=D(2026, 11, 20), start_time=T(15), end_time=T(16),
                location="Taipei", description="Discuss ITS", reminder_minutes=10)
    base.update(kw)
    return CalendarEvent(**base)


def http_error(status, reason=""):
    content = json.dumps({"error": {"errors": [{"reason": reason}]}}).encode()
    return HttpError(httplib2.Response({"status": status}), content)


class Req:
    def __init__(self, owner, kind, kwargs):
        self.owner, self.kind, self.kwargs = owner, kind, kwargs

    def execute(self):
        return self.owner.run(self.kind, self.kwargs)


class FakeApi:
    """Mimics service.events().insert(...).execute() with scripted outcomes."""

    def __init__(self, insert_outcomes=(), list_pages=(), get_result=None):
        self.insert_outcomes, self.list_pages = list(insert_outcomes), list(list_pages)
        self.get_result, self.calls = get_result, []
        self.created: dict[str, dict] = {}

    def events(self):
        return self

    def calendarList(self):
        return self

    def insert(self, **kw):
        return Req(self, "insert", kw)

    def get(self, **kw):
        return Req(self, "get", kw)

    def list(self, **kw):
        return Req(self, "list", kw)

    def run(self, kind, kw):
        self.calls.append((kind, kw))
        if kind == "insert":
            out = self.insert_outcomes.pop(0)
            if isinstance(out, Exception):
                raise out
            self.created[kw["body"]["id"]] = kw["body"]
            return out
        if kind == "get":
            return self.get_result or {"id": "x", "htmlLink": "https://cal/x"}
        return self.list_pages.pop(0)


def svc(api, attempts=3):
    sleeps = []
    s = CalendarService(lambda: api, sleep=sleeps.append, max_attempts=attempts)
    s.sleeps = sleeps
    return s


# ---- request body ----------------------------------------------------------------------
def test_timed_event_body():
    body = build_event_body(ev(attendees=["a@b.com"]))
    assert body["summary"] == "WSP Meeting" and body["location"] == "Taipei" and body["description"] == "Discuss ITS"
    assert body["start"] == {"dateTime": "2026-11-20T15:00:00", "timeZone": "Asia/Taipei"}
    assert body["end"] == {"dateTime": "2026-11-20T16:00:00", "timeZone": "Asia/Taipei"}
    assert body["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 10}]}
    assert body["attendees"] == [{"email": "a@b.com"}]


def test_all_day_event_uses_exclusive_end_date():
    body = build_event_body(ev(is_all_day=True, start_time=None, end_time=None))
    assert body["start"] == {"date": "2026-11-20"} and body["end"] == {"date": "2026-11-21"}


def test_missing_end_uses_default_duration_even_across_midnight():
    body = build_event_body(ev(start_time=T(23, 30), end_time=None), default_duration_minutes=60)
    assert body["end"]["dateTime"] == "2026-11-21T00:30:00"


def test_optional_fields_omitted_and_reminder_clamped():
    body = build_event_body(ev(location="", description="", reminder_minutes=999999))
    assert "location" not in body and "description" not in body and "attendees" not in body
    assert body["reminders"]["overrides"][0]["minutes"] == 40320


@pytest.mark.parametrize("kw", [dict(title=" "), dict(date=None), dict(start_time=None), dict(end_time=T(14))])
def test_invalid_events_are_rejected_before_any_request(kw):
    with pytest.raises(CalendarError):
        build_event_body(ev(**kw))


# ---- duplicate-proof ids -----------------------------------------------------------------
def test_event_id_is_stable_valid_and_content_sensitive():
    a = make_event_id(ev(), "primary", "n1")
    assert a == make_event_id(ev(), "primary", "n1")
    assert a != make_event_id(ev(title="Other"), "primary", "n1")
    assert a != make_event_id(ev(), "primary", "n2") and a != make_event_id(ev(), "work@x.com", "n1")
    assert 5 <= len(a) <= 1024 and set(a) <= set("0123456789abcdefghijklmnopqrstuv")


# ---- create_event --------------------------------------------------------------------------
def test_create_event_sends_id_and_send_updates():
    api = FakeApi([{"id": "abc", "htmlLink": "https://cal/abc"}])
    result = svc(api).create_event(ev(attendees=["a@b.com"]), "cal1", nonce="n")
    kind, kw = api.calls[0]
    assert kind == "insert" and kw["calendarId"] == "cal1" and kw["sendUpdates"] == "all"
    assert kw["body"]["id"] == make_event_id(ev(attendees=["a@b.com"]), "cal1", "n")
    assert (result.event_id, result.html_link, result.already_existed) == ("abc", "https://cal/abc", False)


def test_invitations_off_or_no_guests_send_no_email():
    api = FakeApi([{"id": "1"}, {"id": "2"}])
    s = svc(api)
    s.create_event(ev(attendees=["a@b.com"], send_invitations=False), nonce="n")
    s.create_event(ev(), nonce="n")
    assert [c[1]["sendUpdates"] for c in api.calls] == ["none", "none"]


def test_timeout_then_retry_reuses_same_id_and_succeeds():
    api = FakeApi([TimeoutError(), {"id": "abc", "htmlLink": "l"}])
    s = svc(api)
    result = s.create_event(ev(), nonce="n")
    ids = {c[1]["body"]["id"] for c in api.calls if c[0] == "insert"}
    assert len(ids) == 1 and result.event_id == "abc" and s.sleeps == [1]


def test_409_means_first_attempt_succeeded_so_no_second_event():
    api = FakeApi([http_error(409, "duplicate")], get_result={"id": "e1", "htmlLink": "https://cal/e1"})
    result = svc(api).create_event(ev(), nonce="n")
    assert result.already_existed and result.html_link == "https://cal/e1"
    assert [c[0] for c in api.calls] == ["insert", "get"]


def test_same_content_resubmitted_after_success_is_idempotent():
    first = FakeApi([{"id": "e1", "htmlLink": "l"}])
    s = svc(first)
    s.create_event(ev(), nonce="n")
    sent_id = first.calls[0][1]["body"]["id"]
    second = FakeApi([http_error(409)])
    s2 = svc(second)
    assert s2.create_event(ev(), nonce="n").already_existed
    assert second.calls[0][1]["body"]["id"] == sent_id


def test_transient_errors_give_up_after_max_attempts():
    api = FakeApi([http_error(503), http_error(503), http_error(503)])
    s = svc(api)
    with pytest.raises(CalendarError, match="503"):
        s.create_event(ev(), nonce="n")
    assert len(api.calls) == 3 and s.sleeps == [1, 2]


def test_rate_limit_403_is_retried_then_reported():
    api = FakeApi([http_error(403, "rateLimitExceeded"), {"id": "ok"}])
    assert svc(api).create_event(ev(), nonce="n").event_id == "ok"


@pytest.mark.parametrize("status,reason,exc_type,match", [
    (401, "authError", CalendarAuthError, "sign in again"),
    (403, "insufficientPermissions", CalendarAuthError, "permission"),
    (403, "accessNotConfigured", CalendarError, "not enabled"),
    (403, "forbidden", CalendarError, "no permission"),
    (404, "notFound", CalendarError, "not found"),
    (400, "invalid", CalendarError, "rejected the event"),
])
def test_http_errors_are_translated_and_not_retried(status, reason, exc_type, match):
    api = FakeApi([http_error(status, reason)])
    with pytest.raises(exc_type, match=match):
        svc(api).create_event(ev(), nonce="n")
    assert len(api.calls) == 1


def test_network_failure_message():
    api = FakeApi([OSError("down")] * 3)
    with pytest.raises(CalendarError, match="network"):
        svc(api).create_event(ev(), nonce="n")


def test_invalid_timezone_fails_before_request():
    api = FakeApi([{"id": "x"}])
    with pytest.raises(Exception):
        svc(api).create_event(ev(), nonce="n", timezone="Mars/Base")
    assert api.calls == []


# ---- list_calendars -------------------------------------------------------------------------
def test_list_calendars_pages_and_sorts_primary_first():
    api = FakeApi(list_pages=[
        {"items": [{"id": "z@x", "summary": "Zeta"}, {"id": "me@x", "summary": "me@x", "primary": True}],
         "nextPageToken": "t"},
        {"items": [{"id": "a@x", "summary": "Alpha", "summaryOverride": "My Alpha"}]},
    ])
    cals = svc(api).list_calendars()
    assert [(c.id, c.name, c.primary) for c in cals] == [("me@x", "me@x", True), ("a@x", "My Alpha", False), ("z@x", "Zeta", False)]
    assert api.calls[0][1]["minAccessRole"] == "writer"


def test_list_calendars_translates_errors():
    api = FakeApi()
    api.list_pages = []
    api.run = lambda kind, kw: (_ for _ in ()).throw(http_error(401))
    with pytest.raises(CalendarAuthError):
        svc(api).list_calendars()


# ---- recent attendees (guest suggestions) ------------------------------------------------
def test_recent_attendees_counts_per_event_and_skips_non_people():
    api = FakeApi(list_pages=[{"items": [
        {"attendees": [{"email": "Amy@X.com", "displayName": "Amy Lin"}, {"email": "me@x.com", "self": True},
                       {"email": "room@resource.calendar.google.com", "resource": True},
                       {"email": "team@group.calendar.google.com"}]},
        {"attendees": [{"email": "amy@x.com"}, {"email": "amy@x.com"}, {"email": "bob@y.com"}]},
        {},
    ]}])
    result = svc(api).recent_attendees("primary")
    assert result == [("amy@x.com", "Amy Lin", 2), ("bob@y.com", "", 1)]
    kw = api.calls[0][1]
    assert kw["singleEvents"] is True and "attendees" in kw["fields"] and kw["calendarId"] == "primary"


def test_recent_attendees_follows_pages_up_to_the_cap():
    page = lambda n, token=None: {"items": [{"attendees": [{"email": "a@x.com"}]}] * n, **({"nextPageToken": token} if token else {})}
    api = FakeApi(list_pages=[page(250, "t"), page(150, "t2"), page(250)])  # API honours maxResults
    result = svc(api).recent_attendees(max_events=400)
    assert len(api.calls) == 2 and api.calls[1][1]["maxResults"] == 150
    assert result == [("a@x.com", "", 400)]


def test_an_empty_page_is_not_the_end():
    """Google may send a page without events although more follow."""
    pages = [{"items": [], "nextPageToken": "t"}, {"items": [{"attendees": [{"email": "a@x.com"}]}]}]
    assert svc(FakeApi(list_pages=pages)).recent_attendees() == [("a@x.com", "", 1)]
    day = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    assert len(svc(FakeApi(list_pages=pages)).events_between("primary", day, day, "items")) == 1


def test_endless_empty_pages_stop():
    api = FakeApi(list_pages=[{"items": [], "nextPageToken": "t"}] * 100)
    assert svc(api).recent_attendees() == [] and len(api.calls) == 20


def test_recent_attendees_errors_are_translated():
    api = FakeApi()
    api.run = lambda kind, kw: (_ for _ in ()).throw(http_error(401))
    with pytest.raises(CalendarAuthError):
        svc(api).recent_attendees()


def test_color_id_in_body_only_when_set():
    from core.services.calendar_service import build_event_body
    import datetime as dt
    from core.models.calendar_event import CalendarEvent
    ev = CalendarEvent(title="x", date=dt.date(2026, 11, 26), start_time=dt.time(15, 0))
    assert "colorId" not in build_event_body(ev)
    ev.color_id = "11"
    assert build_event_body(ev)["colorId"] == "11"


def test_bundled_discovery_document_builds_a_working_client_offline():
    from google.oauth2.credentials import Credentials
    from core.services.calendar_service import _bundled_discovery_document, build_google_service
    import json
    doc = json.loads(_bundled_discovery_document())
    assert doc["name"] == "calendar" and doc["version"] == "v3"
    svc = build_google_service(Credentials(token="x"))
    req = svc.events().insert(calendarId="primary", body={"summary": "t"}, sendUpdates="none")
    assert req.method == "POST" and "/calendars/primary/events" in req.uri
    assert svc.calendarList().list() is not None
    assert svc.events().list(calendarId="primary") is not None
    assert svc.events().get(calendarId="primary", eventId="abc") is not None


# ---- several events at once ------------------------------------------------------------
def ok(i):
    return {"id": f"id{i}", "htmlLink": f"https://cal/{i}"}


def test_batch_creates_each_event_with_its_own_data():
    api = FakeApi(insert_outcomes=[ok(1), ok(2)])
    results = svc(api).create_events([(0, ev(title="A", location="62500")), (1, ev(title="B", start_time=T(10), end_time=None, location=""))],
                                     "primary", nonce="n")
    assert [r.created.html_link for r in results] == ["https://cal/1", "https://cal/2"]
    bodies = [kw["body"] for _, kw in api.calls]
    assert [b["summary"] for b in bodies] == ["A", "B"]
    assert bodies[0]["location"] == "62500" and "location" not in bodies[1]
    assert bodies[1]["start"]["dateTime"] == "2026-11-20T10:00:00"
    assert len({b["id"] for b in bodies}) == 2


def test_one_failure_does_not_stop_or_undo_the_others():
    api = FakeApi(insert_outcomes=[ok(1), http_error(400, "invalid"), ok(3)])
    seen = []
    results = svc(api).create_events([(0, ev(title="A")), (1, ev(title="B")), (2, ev(title="C"))], "primary",
                                     nonce="n", on_result=seen.append)
    assert [bool(r.created) for r in results] == [True, False, True]
    assert results[1].error and not results[1].needs_signin
    assert len(seen) == 3                                   # progress was reported per event


def test_rejected_sign_in_stops_and_marks_the_rest_not_attempted():
    api = FakeApi(insert_outcomes=[ok(1), http_error(401, "authError")])
    results = svc(api).create_events([(0, ev(title="A")), (1, ev(title="B")), (2, ev(title="C"))], "primary", nonce="n")
    assert results[0].created and results[1].needs_signin and results[2].needs_signin
    assert results[1].attempted and not results[2].attempted


def test_retry_after_partial_failure_does_not_duplicate():
    first = FakeApi(insert_outcomes=[ok(1), http_error(400, "invalid")])
    items = [(0, ev(title="A")), (1, ev(title="B"))]
    svc(first).create_events(items, "primary", nonce="n")
    first_id = next(iter(first.created))
    # retry of the whole batch: the already-created event answers 409 -> reported as existing, not duplicated
    retry = FakeApi(insert_outcomes=[http_error(409, "duplicate"), ok(2)], get_result={"id": first_id, "htmlLink": "https://cal/1"})
    results = svc(retry).create_events(items, "primary", nonce="n")
    assert results[0].created.already_existed and not results[1].created.already_existed
    assert retry.calls[0][1]["body"]["id"] == first_id       # same id as the first attempt


def test_identical_events_get_different_ids_but_stay_stable():
    a, b = ev(title="Same"), ev(title="Same")
    assert make_event_id(a, "primary", "n:0") != make_event_id(b, "primary", "n:1")
    assert make_event_id(a, "primary", "n:0") == make_event_id(ev(title="Same"), "primary", "n:0")
    c = ev(title="Same")
    c.source_text = "where it came from"
    assert make_event_id(c, "primary", "n:0") == make_event_id(a, "primary", "n:0")
