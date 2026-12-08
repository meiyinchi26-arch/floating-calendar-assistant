"""The calls the Android app makes (core/api.py), against a local stand-in for Google Calendar."""
import json

import pytest

from core import api
from core.models.calendar_event import CalendarEvent
from core.services import calendar_service, google_rest
from tests.shared.fake_google import FakeGoogle

TEXT = "2099-11-20\n0900 部門會議 amy@example.com\n1030 客戶簡報"


@pytest.fixture
def google(monkeypatch):
    server = FakeGoogle()
    monkeypatch.setattr(google_rest, "BASE_URL", server.url)
    monkeypatch.setattr(calendar_service.time, "sleep", lambda s: None)
    yield server
    server.stop()


def drafts(text=TEXT, **changes):
    found = json.loads(api.parse(text))
    return [{"key": i, "draft": {**d, "acknowledged": True, **changes}} for i, d in enumerate(found)]


def create(items, token="good-token", calendar="me@example.com", nonce="n"):
    return json.loads(api.create_events(token, json.dumps(items), calendar, nonce))


def test_event_survives_json():
    for d in json.loads(api.parse(TEXT + "\n12月25日 全天 教育訓練")):
        d.pop("validation")
        assert CalendarEvent.from_dict(d).to_dict() == d


def test_lists_calendars_primary_first(google):
    result = json.loads(api.list_calendars("good-token"))
    assert [c["id"] for c in result["calendars"]] == ["me@example.com", "work@group.calendar.google.com"]
    assert result["calendars"][0]["primary"] and not result["error"]


def test_rejected_token_asks_for_sign_in(google):
    result = json.loads(api.list_calendars("old"))
    assert result["needs_signin"] and result["error"] and not result["calendars"]
    assert [r["status"] for r in create(drafts(), token="old")] == ["failed", "skipped"]
    assert not google.events


def test_creates_events_in_the_chosen_calendar(google):
    results = create(drafts(), calendar="work@group.calendar.google.com")
    assert [r["status"] for r in results] == ["created", "created"]
    assert all(r["link"].startswith("https://calendar.example/") for r in results)
    first, second = google.events.values()
    assert first["summary"] == "部門會議" and first["attendees"] == [{"email": "amy@example.com"}]
    assert first["start"] == {"dateTime": "2099-11-20T09:00:00", "timeZone": "Asia/Taipei"}
    posts = [r for r in google.requests if r[0] == "POST"]
    assert posts[0][1] == "/calendar/v3/calendars/work@group.calendar.google.com/events"
    assert [p[2]["sendUpdates"] for p in posts] == ["all", "none"]      # only the one with a guest sends mail


def test_no_invitation_mail_when_switched_off(google):
    create(drafts(send_invitations=False))
    assert {r[2]["sendUpdates"] for r in google.requests} == {"none"}


def test_lost_answer_does_not_create_the_event_twice(google):
    google.drop_answers = 1
    results = create(drafts("2099-11-20 下午三點開會"))
    assert [r["status"] for r in results] == ["exists"] and len(google.events) == 1


def test_trying_again_after_a_partial_failure(google):
    google.fail_titles = {"客戶簡報"}
    assert [r["status"] for r in create(drafts())] == ["created", "failed"]
    google.fail_titles = set()
    assert [r["status"] for r in create(drafts())] == ["exists", "created"]
    assert google.titles() == ["部門會議", "客戶簡報"]


def test_unreachable_server_is_reported(google):
    google.stop()
    result = create(drafts("2099-11-20 下午三點開會"))[0]
    assert result["status"] == "failed" and "network" in result["error"] and not result["needs_signin"]


def test_nothing_is_sent_while_a_draft_is_not_confirmed(google):
    items = drafts()
    items[0]["draft"]["acknowledged"] = False          # the guest found in the text has to be checked
    with pytest.raises(ValueError):
        create(items)
    assert not google.requests


def test_check_follows_the_edits():
    draft = drafts("2099-11-20 下午三點開會")[0]["draft"]
    assert json.loads(api.check(json.dumps(draft)))["is_valid"]
    for change, field in (({"title": " "}, "title"), ({"date": None}, "date"), ({"start_time": None}, "start_time"),
                          ({"end_time": "14:00"}, "end_time"), ({"guests_text": "amy@"}, "attendees")):
        result = json.loads(api.check(json.dumps({**draft, **change})))
        assert not result["is_valid"] and field in result["invalid_fields"], change
    all_day = {**draft, "is_all_day": True, "start_time": None, "end_time": "14:00"}
    assert json.loads(api.check(json.dumps(all_day)))["is_valid"]


def test_results_are_reported_one_by_one(google):
    seen = []
    items = drafts()
    results = api.create_events("good-token", json.dumps(items), "primary", "n",
                                on_result=lambda r: seen.append((json.loads(r), len(google.events))))
    assert [r for r, _ in seen] == json.loads(results)
    assert [count for _, count in seen] == [1, 2]


def test_settings_are_remembered(tmp_path):
    path = str(tmp_path / "settings.json")
    first = json.loads(api.load_settings(path))
    assert first["calendar_id"] == "primary" and first["timezone"] in first["timezones"]
    api.save_settings(path, json.dumps({"calendar_id": "work"}))
    api.save_settings(path, json.dumps({"reminder_minutes": 30, "timezone": "Asia/Seoul", "default_color_id": "99"}))
    saved = json.loads(api.load_settings(path))
    assert (saved["calendar_id"], saved["reminder_minutes"], saved["default_color_id"]) == ("work", 30, "")
    assert saved["timezones"][0] == "Asia/Seoul"


@pytest.mark.parametrize("changes", [{"reminder_minutes": -1}, {"timezone": "Asia/Nowhere"}, {"save": 1, "nonsense": 2}])
def test_a_bad_setting_changes_nothing(tmp_path, changes):
    path = str(tmp_path / "settings.json")
    before = api.load_settings(path)
    with pytest.raises(ValueError):
        api.save_settings(path, json.dumps({"calendar_id": "work", **changes}))
    assert api.load_settings(path) == before


def test_settings_reach_the_created_event(google):
    found = json.loads(api.parse("2099-11-20 下午三點開會", None, "Asia/Tokyo", 90, 30, "11"))
    results = api.create_events("good-token", json.dumps([{"key": 0, "draft": found[0]}]), "primary", "n", "Asia/Tokyo", 90)
    assert json.loads(results)[0]["status"] == "created"
    body, = google.events.values()
    assert body["start"] == {"dateTime": "2099-11-20T15:00:00", "timeZone": "Asia/Tokyo"}
    assert body["end"]["dateTime"] == "2099-11-20T16:30:00"
    assert body["reminders"]["overrides"] == [{"method": "popup", "minutes": 30}] and body["colorId"] == "11"
