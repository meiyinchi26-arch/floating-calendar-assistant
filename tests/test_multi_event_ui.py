"""Offscreen tests: the multi-event window and the whole capture -> preview -> create flow (Windows parts faked)."""
import datetime as dt
import os
import time
from types import SimpleNamespace as NS

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.models.calendar_event import CalendarEvent  # noqa: E402
from core.services.event_validator import apply_defaults, validate  # noqa: E402
from core.services.timeline_parser import parse_events  # noqa: E402
from ui.floating_widget import FloatingWidget  # noqa: E402
from ui.styles import make_app_icon  # noqa: E402

D, T = dt.date, dt.time
TEXT = "2026-11-20\n0900 會議開始\n1000 去拿便當\n1200 會議結束\n\n在 62500"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def pump(app, until, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def refresh(w, now):
    """What the controller does after every edit."""
    results = {}
    for key, event, bad, ack in w.read_events():
        results[key] = validate(event, now.date(), bad, ack)
    w.show_validations(results)
    return results


@pytest.fixture
def widget(app, now):
    w = FloatingWidget(make_app_icon())
    w.edited.connect(lambda: refresh(w, now))
    w.show()
    w.begin_parsing(TEXT)
    events = [apply_defaults(e, 60, 10) for e in parse_events(TEXT, now)]
    w.show_events(events)
    refresh(w, now)
    yield w
    w.hide()


# ---- the window -----------------------------------------------------------------------
def test_events_are_listed_and_the_first_one_is_editable(widget):
    assert widget.event_count() == 2 and widget._multi.isVisible()
    assert widget._list.count() == 2
    assert "會議" in widget._list.item(0).text() and "拿便當" in widget._list.item(1).text()
    assert widget.preview.title.text() == "會議" and widget.preview.location.text() == "62500"
    assert not widget._source_label.isVisibleTo(widget)             # the "From the text" line was removed from the UI


def test_inferred_location_must_be_acknowledged_before_confirm(widget):
    assert not widget._confirm.isEnabled()                           # location was inferred: tick the box
    widget.preview.ack.setChecked(True)
    assert widget._confirm.isEnabled() and widget._confirm.text() == "Create 2 events"


def test_each_event_is_edited_independently(widget):
    widget.preview.title.setText("部門會議")
    widget._list.setCurrentRow(1)
    assert widget.preview.title.text() == "拿便當"
    widget.preview.start.setText("10:15")
    widget._list.setCurrentRow(0)
    assert widget.preview.title.text() == "部門會議"
    events = {k: e for k, e, _, _ in widget.read_events()}
    assert events[0].title == "部門會議" and events[1].start_time == T(10, 15)
    assert events[0].start_time == T(9)


def test_acknowledgement_is_per_event(widget):
    widget.preview.ack.setChecked(True)            # event 1 checked
    widget._list.setCurrentRow(1)
    assert not widget.preview.ack.isChecked() or "location" not in widget.preview._ambiguous
    widget._list.setCurrentRow(0)
    assert widget.preview.ack.isChecked()


def test_unticked_event_is_skipped(widget):
    widget.preview.ack.setChecked(True)
    widget._list.item(1).setCheckState(Qt.Unchecked)
    assert [k for k, *_ in widget.read_events()] == [0]
    assert widget._confirm.isEnabled()


def test_removing_an_event_and_removing_all(widget):
    widget._list.setCurrentRow(1)
    widget._remove_current()
    assert widget.event_count() == 1 and not widget._multi.isVisible()
    assert [k for k, *_ in widget.read_events()] == [0]
    widget._remove_current()
    assert widget.event_count() == 0 and not widget._confirm.isEnabled()


def test_invalid_event_blocks_the_whole_batch_and_is_named(widget):
    widget.preview.ack.setChecked(True)
    widget._list.setCurrentRow(1)
    widget.preview.date.setText("")                # event 2 loses its date
    assert not widget._confirm.isEnabled()
    assert "event 2" in widget._status.text() and "date" in widget._status.text()
    assert widget._list.item(1).text().startswith("✗")


def test_copy_guests_and_color_to_all_requires_a_recheck(widget):
    widget.preview.guests.setText("amy@example.com")
    widget.preview.color.setCurrentIndex(widget.preview.color.findData("11"))
    widget._copy_to_all()
    other = widget._slots[1].event
    assert other.attendees == ["amy@example.com"] and other.color_id == "11"
    assert "attendees" in other.ambiguous_fields and not widget._slots[1].ack


def test_partial_success_keeps_failed_events_editable_and_retryable(widget):
    widget.preview.ack.setChecked(True)
    widget.show_creating()
    assert not widget._confirm.isEnabled() and not widget.preview.isEnabled()
    widget.show_create_results([(0, "created", "", "https://cal/1"), (1, "failed", "Quota exceeded", "")])
    assert widget._list.item(0).text().startswith("✔") and "Quota exceeded" in widget._list.item(1).text()
    assert "1 created, 1 not created" in widget._status.text()
    assert widget._confirm.text() == "Create remaining (1)"
    assert [k for k, *_ in widget.read_events()] == [1]          # only the failed one is sent again
    widget._list.setCurrentRow(0)
    assert not widget.preview.isEnabled()                         # a created event can no longer be edited
    widget._list.setCurrentRow(1)
    assert widget.preview.isEnabled()


def test_all_created_shows_summary_and_link(widget):
    widget.show_creating()
    widget.show_create_results([(0, "created", "", "https://cal/1"), (1, "created", "", "https://cal/2")])
    assert "2 events added" in widget._status.text()
    assert widget._open_link.isVisible() and widget._cancel.text() == "Close"
    assert widget._confirm.text() == "Done" and not widget._confirm.isEnabled()


def test_single_event_keeps_the_simple_window(app, now):
    w = FloatingWidget(make_app_icon())
    w.edited.connect(lambda: refresh(w, now))
    w.show()
    w.begin_parsing("x")
    w.show_events([apply_defaults(parse_events("2026-11-20 下午三點開會", now)[0], 60, 10)])
    refresh(w, now)
    assert not w._multi.isVisible() and w._confirm.text() == "Confirm" and w._confirm.isEnabled()
    w.hide()


# ---- the whole flow, Windows parts replaced ----------------------------------------------
class FakeApi:
    def __init__(self, fail_titles=()):
        self.inserted, self.fail_titles = [], set(fail_titles)

    def events(self):
        return self

    def insert(self, **kw):
        outer = self

        class Req:
            def execute(self_inner):
                from googleapiclient.errors import HttpError
                import httplib2
                body = kw["body"]
                if body["summary"] in outer.fail_titles:
                    raise HttpError(httplib2.Response({"status": 400}), b'{"error": {"errors": [{"reason": "invalid"}]}}')
                outer.inserted.append(body)
                return {"id": body["id"], "htmlLink": "https://cal/" + body["id"][:6]}
        return Req()


@pytest.fixture
def controller(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import desktop.clipboard as clip
    import desktop.window_manager as wm

    class Dummy:
        def __init__(self, *a, **k):
            pass

    class FakeWindows:
        def remember_foreground(self, **k): pass
        def show_near_cursor(self, w): w.show()
        def keep_on_screen(self, w): pass
        def restore_previous_focus(self): pass

    monkeypatch.setattr(clip, "Win32ClipboardBackend", Dummy)
    monkeypatch.setattr(clip, "Win32KeySender", Dummy)
    monkeypatch.setattr(wm, "WindowManager", FakeWindows)
    from app_controller import build_controller_class
    from core.services.calendar_service import CalendarService
    from desktop.settings import Settings

    Controller = build_controller_class()
    c = Controller(app, Settings())
    api = FakeApi()
    c.api = api
    c.calendar = CalendarService(lambda: api, sleep=lambda s: None)
    c._signed_in, c._calendars = True, [NS(id="primary", name="me", primary=True)]
    c.widget.set_calendars(c._calendars, "primary")
    yield c
    # Delete the Qt objects in a defined order while the application still exists (otherwise they are
    # destroyed at interpreter exit in arbitrary order, which can corrupt the heap).
    import gc
    c.widget.hide()
    c.tray.hide()
    for obj in (c.tray, c._menu, c.widget, c.hotkeys, c):
        obj.deleteLater()
    app.sendPostedEvents(None, 0)
    app.processEvents()
    del c
    gc.collect()


def capture(controller, app, text):
    from desktop.clipboard import CaptureResult, CaptureStatus
    controller._on_capture_done(CaptureResult(CaptureStatus.OK, text=text))
    assert pump(app, lambda: controller.widget.event_count() > 0)


def test_flow_creates_every_ticked_event_once(controller, app):
    capture(controller, app, TEXT)
    assert controller.widget.event_count() == 2
    controller.widget.preview.ack.setChecked(True)
    controller._on_confirm()
    assert pump(app, lambda: "added" in controller.widget._status.text())
    bodies = controller.api.inserted
    assert [b["summary"] for b in bodies] == ["會議", "拿便當"]
    assert bodies[0]["location"] == "62500" and "location" not in bodies[1]
    assert bodies[0]["end"]["dateTime"].endswith("12:00:00") and bodies[1]["end"]["dateTime"].endswith("11:00:00")
    assert "2 events added" in controller.widget._status.text()


def test_flow_confirm_validates_once(controller, app, monkeypatch):
    capture(controller, app, "2026-11-20\n0900 部門會議\n1300 專案討論")
    rounds, show = [], controller.widget.show_validations
    monkeypatch.setattr(controller.widget, "show_validations", lambda results: (rounds.append(results), show(results)))
    controller._on_confirm()
    assert len(rounds) == 1
    assert pump(app, lambda: not controller._creating) and len(controller.api.inserted) == 2


@pytest.mark.parametrize("title, created", [("週會", ["週會"]), ("", [])])
def test_flow_edits_during_the_sign_in_count(controller, app, monkeypatch, title, created):
    capture(controller, app, "2026-11-20 下午三點開會")
    controller._signed_in = False
    monkeypatch.setattr(controller, "_on_connect", lambda: setattr(controller, "_google_busy", True))
    monkeypatch.setattr(controller, "_refresh_google", lambda: None)
    monkeypatch.setattr(controller, "_bind_account", lambda: None)      # keep the fake calendar
    controller._on_confirm()
    assert controller._create_after_signin and not controller.api.inserted
    controller.widget.preview.title.setText(title)
    controller._on_signin_done("", "me@example.com")
    assert pump(app, lambda: not controller._creating)
    assert [body["summary"] for body in controller.api.inserted] == created


def test_flow_partial_failure_then_retry_sends_only_the_rest(controller, app):
    capture(controller, app, "2026-11-20\n0900 部門會議\n1030 客戶簡報\n1300 專案討論")
    controller.api.fail_titles = {"客戶簡報"}
    controller._on_confirm()
    assert pump(app, lambda: "not created" in controller.widget._status.text())
    assert [b["summary"] for b in controller.api.inserted] == ["部門會議", "專案討論"]
    assert controller.widget._confirm.text() == "Create remaining (1)" and controller.widget._confirm.isEnabled()
    controller.api.fail_titles = set()
    controller._on_confirm()
    assert pump(app, lambda: "3 events added" in controller.widget._status.text())
    assert [b["summary"] for b in controller.api.inserted] == ["部門會議", "專案討論", "客戶簡報"]


def test_flow_single_event_behaves_as_before(controller, app):
    capture(controller, app, "2026-11-20 下午三點開會")
    assert controller.widget.event_count() == 1 and not controller.widget._multi.isVisible()
    controller._on_confirm()
    assert pump(app, lambda: "added" in controller.widget._status.text())
    assert len(controller.api.inserted) == 1


def test_flow_unreadable_text_gives_an_empty_editable_form(controller, app):
    capture(controller, app, "hello there")
    assert controller.widget.event_count() == 1 and not controller.widget._confirm.isEnabled()


def test_flow_guests_of_created_events_are_remembered(controller, app):
    capture(controller, app, "2026-11-20\n0900 部門會議 amy@example.com\n1030 客戶簡報")
    controller.widget.preview.ack.setChecked(True)
    controller._on_confirm()
    assert pump(app, lambda: "added" in controller.widget._status.text())
    assert any(s.email == "amy@example.com" for s in controller.guest_book.suggest("amy"))


def test_height_follows_event_count_capped_at_screen_and_all_edges_resize(app):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    now = dt.datetime(2026, 11, 22, 12, 0)

    def lines(n):
        return "\n".join(f"12/5\n{9 + i % 8:02d}:00 Event {i}" for i in range(n))

    w = FloatingWidget(make_app_icon())
    area = QGuiApplication.primaryScreen().availableGeometry()
    w.apply_default_size(area)
    w.show()
    heights = {}
    for n in (1, 3, 40):
        w.show_events([apply_defaults(e, 60, 10) for e in parse_events(lines(n), now)])
        heights[n] = w.height()
    assert heights[3] >= heights[1] and heights[40] > heights[1]   # more events -> taller (the form sets the minimum)
    assert heights[40] <= area.height()             # ...but never taller than the screen
    for n in (1, 3):
        w.show_events([apply_defaults(e, 60, 10) for e in parse_events(lines(n), now)])
        assert w.height() >= w.width() * 1.2 - 1          # always a narrow, portrait rectangle (when the screen allows)
    assert w._confirm.isVisibleTo(w) and w.preview.details.isVisibleTo(w)
    w.resize(700, 500)
    W, H = w.width(), w.height()
    for pos in [(2, 2), (W - 2, 2), (2, H - 2), (W - 2, H - 2), (W // 2, 2), (W // 2, H - 2), (2, H // 2), (W - 2, H // 2),
                (20, 20), (W - 20, H - 20)]:        # also just inside the visible card edge (16px shadow margin)
        assert w._edges_at(QPoint(*pos)), pos
    assert not w._edges_at(QPoint(W // 2, H // 2))
    w.deleteLater()
    app.processEvents()


class CalendarsApi:
    """calendarList.list and events.list only: one read-only calendar with one meeting in it."""

    def __init__(self):
        self.listed = []

    def calendarList(self):
        return self

    def events(self):
        return self

    def list(self, **kw):
        if "calendarId" not in kw:
            if kw.get("minAccessRole") == "writer":
                return NS(execute=lambda: {"items": []})
            return NS(execute=lambda: {"items": [{"id": "w", "summary": "Work", "accessRole": "reader"}]})
        self.listed.append(kw)
        return NS(execute=lambda: {"items": [{"summary": "週會", "start": {"dateTime": "2026-11-20T09:30:00+08:00"},
                                              "end": {"dateTime": "2026-11-20T10:30:00+08:00"}}]})


def test_flow_points_out_events_at_the_same_time(controller, app):
    from core.services.calendar_service import CalendarService
    api = CalendarsApi()
    controller.conflict_service = lambda: CalendarService(lambda: api, sleep=lambda s: None)
    capture(controller, app, "2026-11-20\n0900 部門會議\n1300 專案討論")
    w = controller.widget
    assert pump(app, lambda: w.conflicts_of(0))
    assert w.conflicts_of(0) == ["“週會” (Work, 11/20 09:30–10:30)"] and w.conflicts_of(1) == []
    assert "At the same time: “週會”" in w._conflict_label.text() and w._conflict_label.isVisible()
    assert "⚠ overlap" in w._list.item(0).text() and "overlap" not in w._list.item(1).text()
    w._list.setCurrentRow(1)
    assert not w._conflict_label.isVisible()
    calls = len(api.listed)
    w._list.setCurrentRow(0)                       # nothing changed: Google is not asked again
    pump(app, lambda: False, timeout=1.0)
    assert len(api.listed) == calls
    w.preview.start.setText("11:00")          # moved away from the meeting
    assert pump(app, lambda: not w.conflicts_of(0))
    assert len(api.listed) == calls + 1


def test_flow_conflicts_are_not_checked_when_switched_off(controller, app):
    from core.services.calendar_service import CalendarService
    api = CalendarsApi()
    controller.conflict_service = lambda: CalendarService(lambda: api, sleep=lambda s: None)
    controller._settings.check_conflicts = False
    capture(controller, app, "2026-11-20\n0900 部門會議\n1300 專案討論")
    pump(app, lambda: False, timeout=1.2)
    assert api.listed == [] and controller.widget.conflicts_of(0) == []


def test_map_button_opens_the_place_in_google_maps(widget):
    opened = []
    widget.open_link_requested.connect(opened.append)
    assert widget.preview.location.text() == "62500" and widget.preview.map_button.isEnabled()
    widget.preview.map_button.click()
    assert opened == ["https://www.google.com/maps/search/?api=1&query=62500"]
    widget._list.setCurrentRow(1)                     # no location
    assert not widget.preview.map_button.isEnabled()
    widget.preview.location.setText("台北 101")
    assert widget.preview.map_button.isEnabled()


def test_flow_says_why_the_form_is_empty(controller, app):
    capture(controller, app, "12/30 14:00 會議取消")
    note = controller.widget.preview.note
    assert "No event was recognized" in note.text() and "會議取消" in note.text() and note.isVisibleTo(controller.widget)


# ---- several Google accounts --------------------------------------------------------------------
A, B = "me@example.com", "work@example.org"


@pytest.fixture
def two_accounts(controller, monkeypatch):
    """Both signed in, each with a calendar of its own; ``apis`` shows what was sent with which one."""
    from core.services.calendar_service import CalendarService
    c = controller
    c.apis = {A: FakeApi(), B: FakeApi()}

    def bind():
        c._account_no += 1
        api = c.apis[c.accounts.current]
        c.google = NS(is_signed_in=lambda: True, has_client_secret=lambda: True)
        c.calendar = CalendarService(lambda: api, sleep=lambda s: None)
        c.calendar.list_calendars = lambda email=c.accounts.current: [NS(id=email, name="Main", primary=True),
                                                                      NS(id="x-" + email, name="Extra", primary=False)]
        c.calendar.recent_attendees = lambda *a, **k: []
        c.guest_book = c.accounts.guest_book()
    monkeypatch.setattr(c, "_bind_account", bind)
    c._settings.check_conflicts = c._settings.find_similar = False
    for email in (B, A):
        c.accounts.add(email)
    c._use_account()
    c._refresh_google()
    return c


def ready(app, c):
    assert pump(app, lambda: c._signed_in and not c._google_busy and c._calendars)


def test_events_go_to_the_account_that_is_shown(two_accounts, app):
    c = two_accounts
    ready(app, c)
    capture(c, app, "2026-11-20 下午三點開會")
    box = c.widget._account_box
    assert box.isVisible() and box.currentText() == A and A in c.widget._google_status.text()
    assert [box.itemText(i) for i in range(box.count())] == [B, A, "Add another account…"]
    c.widget._on_account_activated(box.findData(B))
    ready(app, c)
    assert box.currentText() == B and c.widget.calendar_id() == B
    c._on_confirm()
    assert pump(app, lambda: "added" in c.widget._status.text())
    assert len(c.apis[B].inserted) == 1 and not c.apis[A].inserted


def test_each_account_opens_with_its_own_last_calendar(two_accounts, app):
    c = two_accounts
    ready(app, c)
    c._on_calendar_changed("x-" + A)
    c._on_account_changed(B)
    ready(app, c)
    assert c.widget.calendar_id() == B
    c._on_account_changed(A)
    ready(app, c)
    assert c.widget.calendar_id() == "x-" + A


def test_a_late_answer_for_the_previous_account_is_dropped(two_accounts, app):
    c = two_accounts
    ready(app, c)
    before = c._account_no
    c._on_account_changed(B)
    c._on_google_ready(before, True, [NS(id="wrong", name="wrong", primary=True)], "")
    assert c._calendars == []
    ready(app, c)
    assert c.widget.calendar_id() == B


def test_a_choice_to_move_an_event_does_not_survive_a_switch(two_accounts, app):
    from core.services.similar import Match
    c = two_accounts
    ready(app, c)
    capture(c, app, "2026-11-20 下午三點開會")
    slot = c.widget._slots[0]
    slot.similar = [(NS(id="e1", editable=True, minutes=60, guests=0, recurring=False, event_id="e1",
                        calendar_id="c", etag=""), "old")]
    slot.move = slot.similar[0][0]
    assert c.widget.updates() and Match
    c._on_account_changed(B)
    assert not c.widget.updates() and c.widget.similar_to(0) == []


@pytest.mark.parametrize("agree", [True, False])
def test_invitations_ask_which_address_they_come_from(two_accounts, app, monkeypatch, agree):
    c, asked = two_accounts, []
    ready(app, c)
    monkeypatch.setattr(c, "_ask", lambda question, detail: (asked.append((question, detail)), agree)[1])
    capture(c, app, "2026-11-20 下午三點開會 amy@example.com")
    c.widget.preview.ack.setChecked(True)
    c._on_confirm()
    assert asked == [(f"Send the invitation as {A}?", "amy@example.com")]
    assert c._creating is agree
    assert pump(app, lambda: not c._creating) and len(c.apis[A].inserted) == agree


def test_the_account_cannot_change_while_events_are_sent(two_accounts, app):
    c = two_accounts
    ready(app, c)
    c._creating = True
    c._on_account_changed(B)
    c._on_sign_out(A)
    c._on_add_account()
    c._creating = False
    assert c.accounts.current == A and c.accounts.emails == [B, A] and not c._signing_in


def test_a_failed_sign_in_leaves_the_current_account_connected(two_accounts, app):
    c = two_accounts
    ready(app, c)
    c._google_busy = c._signing_in = True
    c._on_signin_done("cancelled", "")
    assert c._signed_in and c.accounts.current == A and not c._signing_in


def test_events_confirmed_for_one_account_are_not_sent_with_another(two_accounts, app):
    c = two_accounts
    ready(app, c)
    capture(c, app, "2026-11-20 下午三點開會")
    c._create_after_signin = True
    c._on_signin_done("", B)                     # chose another account in the browser
    ready(app, c)
    assert c.accounts.current == B and not c._creating
    assert not c.apis[A].inserted and not c.apis[B].inserted


def test_signing_out_of_the_current_account_goes_on_with_the_other(two_accounts, app, monkeypatch):
    c, out = two_accounts, []
    ready(app, c)
    monkeypatch.setattr(c.accounts, "auth", lambda email: NS(sign_out=lambda: out.append(email)))
    c._on_sign_out(A)
    ready(app, c)
    assert pump(app, lambda: out == [A]) and c.accounts.emails == [B] and c.widget.calendar_id() == B
    assert [a.text() for a in c._sign_out_menu.actions()] == [B]


def test_saving_the_settings_window_keeps_an_account_added_meanwhile(two_accounts):
    from desktop.settings import Settings
    c = two_accounts
    c.autostart = NS(is_enabled=lambda: False)
    c.apply_settings(Settings(), False)          # opened before there was any account
    assert c._settings.accounts == [B, A] and c._settings.account == A


def test_the_old_sign_in_is_named_and_goes_on(controller, app, monkeypatch):
    c = controller
    monkeypatch.setattr(c, "_refresh_google", lambda: None)
    c._on_old_signin_named(c._account_no, A)
    assert c.accounts.emails == [A] and c._settings.account == A and c.widget._account_box.currentText() == A
