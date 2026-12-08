import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from desktop.settings import Settings, validate_settings
from ui.settings_dialog import SettingsDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_validate_ok():
    assert validate_settings("Ctrl+Shift+Space", "Asia/Taipei", 60, 10) == {}


@pytest.mark.parametrize("args,field", [
    (("Space", "Asia/Taipei", 60, 10), "hotkey"),
    (("Ctrl+Shift+Space", "Mars/Base", 60, 10), "timezone"),
    (("Ctrl+Shift+Space", "", 60, 10), "timezone"),
    (("Ctrl+Shift+Space", "Asia/Taipei", 1, 10), "duration"),
    (("Ctrl+Shift+Space", "Asia/Taipei", 60, 99999), "reminder"),
])
def test_validate_errors(args, field):
    assert field in validate_settings(*args)


def test_dialog_saves_changes(app):
    d = SettingsDialog(Settings(), start_with_windows=False)
    d.hotkey.setKeySequence(QKeySequence("Ctrl+Alt+K"))
    d.duration.setValue(45)
    d.reminder.setValue(0)
    d.suggest.setChecked(False)
    d.autostart.setChecked(True)
    d.timezone.setCurrentText("Asia/Tokyo")
    d._on_save()
    r = d.result_value()
    assert r is not None and r.start_with_windows
    assert r.settings.hotkey == "Ctrl+Alt+K"
    assert (r.settings.default_duration_minutes, r.settings.reminder_minutes) == (45, 0)
    assert r.settings.timezone == "Asia/Tokyo" and not r.settings.suggest_guests_from_calendar
    assert r.settings.calendar_id == "primary"       # untouched fields survive


def test_dialog_rejects_bad_timezone(app):
    d = SettingsDialog(Settings(), False)
    d.timezone.setCurrentText("Nowhere/City")
    d._on_save()
    assert d.result_value() is None and "time zone" in d.error.text().lower()


def test_dialog_default_roundtrip_is_hotkey_stable(app):
    d = SettingsDialog(Settings(), False)
    assert d.hotkey_text() == "Ctrl+Shift+Space"


def test_color_flows_from_dialog_and_preview(app):
    from core.models.calendar_event import CalendarEvent
    from core.models.event_colors import normalize
    from ui.event_preview import EventPreview
    d = SettingsDialog(Settings(default_color_id="9"), False)
    assert d.color.currentData() == "9"
    d.color.setCurrentIndex(d.color.findData("11"))
    d._on_save()
    assert d.result_value().settings.default_color_id == "11"
    assert normalize("99") == "" and normalize(None) == ""
    p = EventPreview()
    p.set_event(CalendarEvent(title="t", color_id="5"))
    assert p.read_event()[0].color_id == "5"
