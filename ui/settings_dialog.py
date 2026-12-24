"""Settings window: hotkey, time zone, defaults, privacy and start-with-Windows."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QKeySequenceEdit, QLabel,
    QSpinBox, QVBoxLayout,
)

import config
from core.models.event_colors import EVENT_COLORS, normalize as normalize_color
from ui.styles import DropDown, color_icon
from core.storage.settings import MAX_DURATION, MAX_REMINDER, MIN_DURATION
from desktop.settings import Settings, validate_settings


@dataclass
class SettingsResult:
    settings: Settings
    start_with_windows: bool


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, start_with_windows: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - Settings")
        self._base = settings
        self.hotkey = QKeySequenceEdit(QKeySequence(settings.hotkey))
        self.hotkey.setMaximumSequenceLength(1)
        self.timezone = DropDown()
        self.timezone.setEditable(True)
        zones = list(config.COMMON_TIMEZONES)
        if settings.timezone not in zones:
            zones.insert(0, settings.timezone)
        self.timezone.addItems(zones)
        self.timezone.setCurrentText(settings.timezone)
        self.duration = QSpinBox()
        self.duration.setRange(MIN_DURATION, MAX_DURATION)
        self.duration.setSuffix(" min")
        self.duration.setValue(settings.default_duration_minutes)
        self.reminder = QSpinBox()
        self.reminder.setRange(0, MAX_REMINDER)
        self.reminder.setSuffix(" min before")
        self.reminder.setValue(settings.reminder_minutes)
        self.color = DropDown()
        for cid, name, swatch in EVENT_COLORS:
            self.color.addItem(color_icon(swatch), name, cid)
        self.color.setCurrentIndex(max(0, self.color.findData(normalize_color(settings.default_color_id))))
        self.suggest = QCheckBox("Suggest guests from my recent calendar events")
        self.suggest.setChecked(settings.suggest_guests_from_calendar)
        self.conflicts = QCheckBox("Point out events in my calendars at the same time")
        self.conflicts.setChecked(settings.check_conflicts)
        self.similar = QCheckBox("Offer to move an event with a similar name")
        self.similar.setChecked(settings.find_similar)
        self.autostart = QCheckBox("Start with Windows")
        self.autostart.setChecked(start_with_windows)
        self.error = QLabel("")
        self.error.setObjectName("hint")
        self.error.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Global hotkey", self.hotkey)
        form.addRow("Time zone", self.timezone)
        form.addRow("Default duration", self.duration)
        form.addRow("Default reminder", self.reminder)
        form.addRow("Default event color", self.color)
        form.addRow("", self.suggest)
        form.addRow("", self.conflicts)
        form.addRow("", self.similar)
        form.addRow("", self.autostart)
        note = QLabel("The default duration is only used when the text gives no end time; "
                      "the preview marks it as a default. Hotkey changes apply immediately.\n"
                      f"Version {config.APP_VERSION}")
        note.setObjectName("note")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.setMinimumWidth(420)
        self._result: SettingsResult | None = None

    def hotkey_text(self) -> str:
        return self.hotkey.keySequence().toString(QKeySequence.PortableText)

    def _on_save(self) -> None:
        tz = self.timezone.currentText().strip()
        errors = validate_settings(self.hotkey_text(), tz, self.duration.value(), self.reminder.value())
        if errors:
            self.error.setText("\n".join(errors.values()))
            return
        s = Settings(**{**self._base.__dict__})
        s.hotkey = self.hotkey_text()
        s.timezone = tz
        s.default_duration_minutes = self.duration.value()
        s.reminder_minutes = self.reminder.value()
        s.default_color_id = self.color.currentData() or ""
        s.suggest_guests_from_calendar = self.suggest.isChecked()
        s.check_conflicts = self.conflicts.isChecked()
        s.find_similar = self.similar.isChecked()
        self._result = SettingsResult(s, self.autostart.isChecked())
        self.accept()

    def result_value(self) -> SettingsResult | None:
        return self._result
