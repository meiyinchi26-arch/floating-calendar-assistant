"""Offscreen tests: the window offers to move an event with a similar name instead of creating a second one."""
import datetime as dt
import threading

import pytest

pytest.importorskip("PySide6")
from tests.test_multi_event_ui import app, capture, controller, pump  # noqa: E402,F401
from core.services import google_rest  # noqa: E402
from core.services.calendar_service import CalendarService  # noqa: E402
from tests.shared.fake_google import FakeGoogle  # noqa: E402

ME = "me@example.com"
# Far enough from today for the test to work on any day.
OLD = dt.date.today() + dt.timedelta(days=40)
NEW = OLD + dt.timedelta(days=1)
TEXT = f"管理會議由{OLD} 14:00改到{NEW} 10:00"


@pytest.fixture
def google(monkeypatch, controller):  # noqa: F811
    fake = FakeGoogle()
    monkeypatch.setattr(google_rest, "BASE_URL", fake.url)
    make = lambda: CalendarService(lambda: google_rest.RestClient("good-token"), sleep=lambda s: None)  # noqa: E731
    controller.calendar, controller.conflict_service = make(), make
    yield fake
    for thread in threading.enumerate():       # a search still running would ask the next test's server
        if thread.name.endswith("_worker)"):
            thread.join(10)
    fake.stop()


def old(google, title="管理會議", start="14:00", end="16:00", day=OLD, **more):
    return google.add_existing(ME, title, f"{day}T{start}:00+08:00", f"{day}T{end}:00+08:00", **more)


def options(w):
    return w._similar_group.buttons() if w._similar_group else []


def found(controller, app, text=TEXT):  # noqa: F811
    capture(controller, app, text)
    w = controller.widget
    assert pump(app, lambda: w.similar_to(0))
    return w


def test_creating_stays_the_default(controller, app, google):  # noqa: F811
    event = old(google)
    w = found(controller, app)
    assert w._similar_box.isVisible() and [b.isChecked() for b in options(w)] == [True, False]
    assert f"{OLD.month}/{OLD.day} 14:00–16:00" in options(w)[1].text() and w._confirm.text() == "Confirm" and w.updates() == {}
    controller._on_confirm()
    assert pump(app, lambda: "added" in w._status.text())
    assert google.titles() == ["管理會議"] and event["etag"] == '"1"'
    assert not w._similar_box.isVisible()


def test_moving_the_existing_event(controller, app, google):  # noqa: F811
    event = old(google, description="議程", attendees=[{"email": "amy@example.com"}])
    w = found(controller, app)
    assert w.preview.end.text() == "11:00"
    options(w)[1].click()
    assert w._confirm.text() == "Update event" and w.preview.end.text() == "12:00"     # it keeps its two hours
    assert not w.preview.title.isEnabled() and not w.preview.guests.isEnabled() and w.preview.date.isEnabled()
    assert w._notify_box.isVisible() and "1 guest " in w._notify_box.text() and not w._notify_box.isChecked()
    w._notify_box.click()
    assert event["etag"] == '"1"'                                    # nothing is sent before Update is pressed
    controller._on_confirm()
    assert pump(app, lambda: "Event updated" in w._status.text())
    assert event["start"]["dateTime"] == f"{NEW}T10:00:00+08:00" and event["end"]["dateTime"] == f"{NEW}T12:00:00+08:00"
    assert event["description"] == "議程" and google.events == {}
    assert [q["sendUpdates"] for method, _, q in google.requests if method == "PATCH"] == ["all"]


def test_changing_ones_mind(controller, app, google):  # noqa: F811
    old(google)
    w = found(controller, app)
    options(w)[1].click()
    options(w)[0].click()
    assert w.updates() == {} and w._confirm.text() == "Confirm" and w.preview.end.text() == "11:00"
    assert w.preview.title.isEnabled()


def test_the_choice_survives_another_search(controller, app, google):  # noqa: F811
    old(google)
    w = found(controller, app)
    options(w)[1].click()
    searches = controller._similar_id
    w.preview.start.setText("09:00")
    assert w.preview.end.text() == "11:00"
    assert pump(app, lambda: controller._similar_id > searches)
    pump(app, lambda: False, timeout=0.5)
    assert list(w.updates()) == [0] and options(w)[1].isChecked()


def test_the_moved_event_is_not_a_conflict_with_itself(controller, app, google):  # noqa: F811
    old(google)
    w = found(controller, app, f"管理會議改到{OLD} 15:00")
    assert pump(app, lambda: w.conflicts_of(0)) and w._conflict_label.isVisible()
    options(w)[1].click()
    assert not w._conflict_label.isVisible()


def test_two_new_events_cannot_move_the_same_one(controller, app, google):  # noqa: F811
    event = old(google)
    w = found(controller, app, f"{NEW} 10:00 管理會議\n{NEW} 15:00 管理會議")
    options(w)[1].click()
    assert w._confirm.text() == "Create 1, update 1" and "↻ moves" in w._list.item(0).text()
    w._list.setCurrentRow(1)
    assert not options(w)[1].isEnabled() and options(w)[0].isChecked() and w.preview.title.isEnabled()
    controller._on_confirm()
    assert pump(app, lambda: "1 existing moved" in w._status.text())
    assert google.titles() == ["管理會議"] and event["start"]["dateTime"] == f"{NEW}T10:00:00+08:00"


def test_an_event_changed_meanwhile_is_shown_again(controller, app, google):  # noqa: F811
    event = old(google)
    w = found(controller, app)
    options(w)[1].click()
    event["etag"], event["start"] = '"9"', {"dateTime": f"{OLD}T15:00:00+08:00"}
    controller._on_confirm()
    assert pump(app, lambda: "changed in Google Calendar" in w._status.text())
    assert event["start"]["dateTime"] == f"{OLD}T15:00:00+08:00" and google.events == {}
    assert pump(app, lambda: "15:00–16:00" in options(w)[1].text()) and options(w)[1].isChecked()
    controller._on_confirm()                                          # the user has seen the new state
    assert pump(app, lambda: "Event updated" in w._status.text())


def test_the_time_named_in_the_text_comes_first(controller, app, google):  # noqa: F811
    old(google, day=NEW + dt.timedelta(days=1))
    old(google, day=NEW - dt.timedelta(days=9))
    w = found(controller, app, f"管理會議由{NEW - dt.timedelta(days=9)} 14:00改到{NEW} 10:00")
    assert len(w.similar_to(0)) == 2 and f"{(NEW - dt.timedelta(days=9)).day} 14:00" in w.similar_to(0)[0]


def test_new_settings_while_moving_keep_the_length(controller, app, google):  # noqa: F811
    old(google)
    w = found(controller, app)
    options(w)[1].click()
    w.set_default_duration(30)
    w.preview.start.setText("09:00")
    assert w.preview.end.text() == "11:00"


def test_somebody_elses_event_is_only_pointed_out(controller, app, google):  # noqa: F811
    old(google, organizer={"email": "boss@example.com"})
    w = found(controller, app)
    assert w._similar_box.isVisible() and options(w) == [] and "someone else organizes it" in w._similar_label.text()


def test_switched_off(controller, app, google):  # noqa: F811
    old(google)
    controller._settings.find_similar = controller._settings.check_conflicts = False
    capture(controller, app, TEXT)
    pump(app, lambda: False, timeout=1.2)
    assert google.requests == [] and not controller.widget._similar_box.isVisible()
