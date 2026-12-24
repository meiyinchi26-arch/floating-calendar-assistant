"""Offscreen UI tests for the Google-related widget states."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.services.event_parser import parse_event  # noqa: E402
from core.services.event_validator import apply_defaults, validate  # noqa: E402
from ui.floating_widget import FloatingWidget  # noqa: E402
from ui.styles import make_app_icon  # noqa: E402

CALS = [NS(id="me@x", name="me@x", primary=True), NS(id="w@x", name="Work", primary=False)]


@pytest.fixture
def widget(now, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    w = FloatingWidget(make_app_icon())
    w.show()
    w.begin_parsing("明天下午三點開會")
    w.show_event(apply_defaults(parse_event("明天下午三點開會", now), 60, 10))
    w.refresh = lambda: _refresh(w, now)
    w.refresh()
    yield w
    w.hide()


def _refresh(w, now):
    ev, bad = w.read_event()
    result = validate(ev, now.date(), bad, w.is_acknowledged())
    w.show_validation(result)
    return ev, result


def test_valid_event_enables_confirm(widget):
    assert widget._confirm.isEnabled()


def test_connect_button_only_when_signed_out(widget):
    widget.set_google_status("off", "not connected")
    assert widget._connect_btn.isVisible() and not widget._calendar_box.isVisible()
    widget.set_calendars(CALS, "primary")
    widget.set_google_status("ok", "connected")
    assert not widget._connect_btn.isVisible() and widget._calendar_box.isVisible()


def test_calendar_selection_and_fallback_to_primary(widget):
    widget.set_calendars(CALS, "w@x")
    assert widget.calendar_id() == "w@x"
    widget.set_calendars(CALS, "deleted@x")
    assert widget.calendar_id() == "me@x"
    got = []
    widget.calendar_changed.connect(got.append)
    widget._on_calendar_activated(1)
    assert got == ["w@x"]


def test_creating_locks_form_and_keeps_status_even_if_revalidated(widget):
    widget.show_creating()
    widget.refresh()
    assert not widget._confirm.isEnabled() and not widget.preview.isEnabled()
    assert "Creating" in widget._status.text()


def test_error_allows_retry(widget):
    widget.show_creating()
    widget.show_create_error("Could not reach Google Calendar.")
    assert widget._confirm.isEnabled() and widget.preview.isEnabled()
    assert "Could not reach" in widget._status.text()


def test_success_state_and_reset_on_next_capture(widget):
    widget.show_creating()
    widget.show_success("https://calendar.google.com/e1")
    widget.refresh()
    assert not widget._confirm.isEnabled() and widget._open_link.isVisible()
    assert widget._cancel.text() == "Close" and "added" in widget._status.text()
    widget.begin_parsing("next")
    assert not widget._open_link.isVisible() and widget._cancel.text() == "Cancel" and widget.preview.isEnabled()


def test_duplicate_message(widget):
    widget.show_success("", already_existed=True)
    assert "no duplicate" in widget._status.text() and not widget._open_link.isVisible()


# ---- guest suggestions ---------------------------------------------------------------------
from core.storage.guest_book import GuestBook  # noqa: E402


@pytest.fixture
def guests(widget, tmp_path):
    book = GuestBook(tmp_path / "gb.json")
    book.merge_calendar([("amy@example.com", "Amy Lin", 5), ("bob@example.com", "Bob Chen", 3),
                         ("amanda@corp.com", "", 1)])
    widget.set_guest_provider(book.suggest)
    return widget


def _type(w, text):
    """Simulate the user typing: text changes, cursor at the end, textEdited fires."""
    ge = w.preview.guests
    ge.entry.setText(text)
    ge.setCursorPosition(len(text))
    ge._on_entry_edited(text)          # what typing does: suggestions, and a separator commits the guest to the list
    return [w.preview._guest_model.item(i).text() for i in range(w.preview._guest_model.rowCount())]


def test_typing_shows_matching_suggestions_with_names(guests):
    assert _type(guests, "am") == ["Amy Lin  <amy@example.com>", "amanda@corp.com"]
    assert _type(guests, "chen") == ["Bob Chen  <bob@example.com>"]
    assert _type(guests, "zzz") == []


def test_only_the_entry_being_typed_is_matched_and_chosen_guests_are_excluded(guests):
    labels = _type(guests, "amy@example.com, ")
    assert labels == ["Bob Chen  <bob@example.com>", "amanda@corp.com"]   # amy already added, empty entry = frequent first
    assert _type(guests, "amy@example.com, b") == ["Bob Chen  <bob@example.com>"]


def test_complete_address_needs_no_popup(guests):
    assert _type(guests, "bob@example.com") == []


def test_accepting_a_suggestion_inserts_only_the_email(guests):
    _type(guests, "amy@example.com, bo")
    guests.preview._accept_suggestion(guests.preview._guest_model.index(0, 0))
    ge = guests.preview.guests
    assert ge.emails() == ["amy@example.com", "bob@example.com"] and ge.entry.text() == ""   # both are now in the list
    ev, bad = guests.read_event()
    assert ev.attendees == ["amy@example.com", "bob@example.com"] and "attendees" not in bad


def test_no_provider_means_no_popup(widget):
    widget.preview.guests.textEdited.emit("am")   # must not raise
    assert widget.preview._guest_model.rowCount() == 0


def test_guest_list_grows_then_scrolls_and_guests_can_be_removed(widget):
    from ui.guest_editor import MAX_VISIBLE_ROWS, ROW_HEIGHT
    ge = widget.preview.guests
    widget.show()
    heights = []
    for i in range(7):
        ge.entry.setText(f"p{i}@example.com,")      # a trailing comma commits the address to the list
        ge._on_entry_edited(ge.entry.text())
        heights.append(ge._scroll.height())
    assert ge.emails() == [f"p{i}@example.com" for i in range(7)]
    assert heights[0] < heights[1] < heights[MAX_VISIBLE_ROWS - 1]       # grows with each guest...
    assert heights[-1] == heights[MAX_VISIBLE_ROWS - 1] == MAX_VISIBLE_ROWS * ROW_HEIGHT + 4   # ...then stays and scrolls
    ge._remove("p0@example.com")
    assert "p0@example.com" not in ge.emails() and len(ge.emails()) == 6
    ge.entry.setText("not an address")                                  # an invalid entry is kept for the user to fix
    ge.commit()
    assert ge.entry.text() == "not an address"
    _ev, bad = widget.read_event()
    assert "attendees" in bad
    assert widget.preview.invite.isEnabled()


def test_adding_guests_is_one_change(widget):
    ge = widget.preview.guests
    ge.entry.setText("a@example.com, not an address")
    changes = []
    ge.textChanged.connect(lambda: changes.append(ge.text()))
    ge.commit()
    assert changes == [ge.text()] and ge.emails() == ["a@example.com"]     # the new list was in place when told


def test_enter_and_duplicates(widget):
    ge = widget.preview.guests
    ge.entry.setText("a@example.com b@example.com A@example.com")
    ge.entry.returnPressed.emit()
    assert ge.emails() == ["a@example.com", "b@example.com"]


def test_extra_guest_rows_scroll_instead_of_being_squeezed(widget):
    from ui.guest_editor import ROW_HEIGHT
    widget.show()
    ge = widget.preview.guests
    ge.setText(", ".join(f"p{i}@example.com" for i in range(8)))
    assert ge._rows_box.minimumHeight() == 8 * ROW_HEIGHT and ge._rows_box.height() >= 8 * ROW_HEIGHT
