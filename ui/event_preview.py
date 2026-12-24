"""Editable event form. Pure UI: parsing/validation happen elsewhere."""
from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox, QCompleter, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from core.models.calendar_event import CalendarEvent
from core.models.event_colors import EVENT_COLORS
from ui.guest_editor import GuestEditor
from ui.styles import DropDown, color_icon
from core.services.contact_parser import insert_guest, parse_guest_list, token_at
from core.services.date_parser import format_date, parse_iso_date
from core.services.maps import maps_url
from core.services.time_parser import default_end_time, format_time, parse_time


class EventPreview(QWidget):
    """Form showing the extracted event; every field is editable."""

    changed = Signal()
    open_map_requested = Signal(str)    # a Google Maps link for the place in the Location field

    def __init__(self) -> None:
        super().__init__()
        self._defaulted: set[str] = set()
        self._ambiguous: set[str] = set()
        self._warnings: list[str] = []
        self._confidence = 0.0
        self._default_duration = 60
        self._moving = False

        self.title = QLineEdit()
        self.date = QLineEdit(placeholderText="YYYY-MM-DD")
        self.end_date = QLineEdit(placeholderText="YYYY-MM-DD (empty = same day)")
        self.start = QLineEdit(placeholderText="HH:MM (24h)")
        self.end = QLineEdit(placeholderText="HH:MM (24h)")
        self.all_day = QCheckBox("All-day event")
        self.location = QLineEdit()
        self.map_button = QPushButton("Map")
        self.map_button.setToolTip("Find this place in Google Maps (opens your browser)")
        self.map_button.setCursor(Qt.PointingHandCursor)
        self.map_button.setStyleSheet("padding: 4px 10px;")
        self.map_button.setEnabled(False)
        self.map_button.clicked.connect(lambda: self.open_map_requested.emit(maps_url(self.location.text())))
        self.location.textChanged.connect(self._update_map_button)
        location_row = QWidget()
        location_layout = QHBoxLayout(location_row)
        location_layout.setContentsMargins(0, 0, 0, 0)
        location_layout.setSpacing(6)
        location_layout.addWidget(self.location, 1)
        location_layout.addWidget(self.map_button)
        self.guests = GuestEditor()
        self.invite = QCheckBox("Email invitations to guests")
        self.invite.setChecked(True)
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(54)
        self.color = DropDown()
        for cid, name, swatch in EVENT_COLORS:
            self.color.addItem(color_icon(swatch), name, cid)
        self.reminder = QSpinBox()
        self.reminder.setRange(0, 40320)
        self.reminder.setSuffix(" min before")

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(6)
        form.addRow("Title", self.title)
        form.addRow("Date", self.date)
        form.addRow("Until", self.end_date)
        form.addRow("Start", self.start)
        form.addRow("End", self.end)
        form.addRow("", self.all_day)
        form.addRow("Location", location_row)
        form.addRow("Guests", self.guests)
        form.addRow("", self.invite)
        form.addRow("Details", self.description)
        form.addRow("Reminder", self.reminder)
        form.addRow("Color", self.color)

        self.hint = QLabel(objectName="hint")
        self.hint.setWordWrap(True)
        self.note = QLabel(objectName="note")
        self.note.setWordWrap(True)
        self.ack = QCheckBox("I've checked the highlighted values")

        # The form is this widget; the explanatory text (warnings, "please check" box) is a separate widget the
        # host window may place elsewhere (the floating window puts it in its left column).
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(form)
        root.addStretch(1)
        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        dl.addWidget(self.hint)
        dl.addWidget(self.note)
        dl.addWidget(self.ack)

        for edit in (self.title, self.date, self.end_date, self.start, self.end, self.location, self.guests):
            edit.textChanged.connect(self._on_edited)
        self.description.textChanged.connect(self._on_edited)
        self.reminder.valueChanged.connect(self._on_edited)
        self.color.currentIndexChanged.connect(self._on_edited)
        self.all_day.toggled.connect(self._on_edited)
        self.invite.toggled.connect(self._on_edited)
        self.ack.toggled.connect(lambda _checked: self.changed.emit())

        # Guest suggestions: a popup that completes only the entry being typed.
        self._guest_provider = None
        self._guest_model = QStandardItemModel(self)
        self._completer = QCompleter(self._guest_model, self)
        self._completer.setWidget(self.guests.entry)    # setWidget (not setCompleter): we insert the text ourselves
        self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completer.activated[QModelIndex].connect(self._accept_suggestion)
        self.guests.textEdited.connect(self._update_suggestions)

    def set_guest_provider(self, provider) -> None:
        """provider(query: str, exclude: set[str]) -> list of objects with .email and .label."""
        self._guest_provider = provider

    def _update_suggestions(self, text: str) -> None:
        if self._guest_provider is None:
            return
        start, end, token = token_at(text, self.guests.cursorPosition())
        others, _ = parse_guest_list(text[:start] + " " + text[end:])
        others = self.guests.emails() + others        # guests already in the list are not suggested again
        suggestions = [] if "@" in token and token.count("@") == 1 and "." in token.split("@")[1] \
            else self._guest_provider(token, {e.lower() for e in others})
        self._guest_model.clear()
        for suggestion in suggestions:
            item = QStandardItem(suggestion.label)
            item.setData(suggestion.email, Qt.UserRole)
            self._guest_model.appendRow(item)
        if suggestions:
            self._completer.complete()
        else:
            self._completer.popup().hide()

    def _accept_suggestion(self, index: QModelIndex) -> None:
        email = index.data(Qt.UserRole)
        if not email:
            return
        text, cursor = insert_guest(self.guests.entry.text(), self.guests.cursorPosition(), email)
        self.guests.entry.setText(text)
        self.guests.setCursorPosition(cursor)
        self.guests.commit()                             # the chosen guest goes straight into the list
        self._completer.popup().hide()

    def set_default_duration(self, minutes: int) -> None:
        """Duration used to suggest an end time when a start time is typed or changed."""
        self._default_duration = minutes

    def set_moving(self, moving: bool, duration: int) -> None:
        """An existing event gets this time and place: its other fields stay as they are, so they cannot be edited."""
        self._moving, self._default_duration = moving, duration
        for widget in (self.title, self.guests, self.description, self.reminder, self.color):
            widget.setEnabled(not moving)
        self._sync_guests()
        self._refresh_hint()

    def refresh_default_end(self) -> None:
        """Apply the default length again, if the end time comes from it."""
        if "end_time" in self._defaulted:
            self._apply_default_end()
            self._refresh_hint()

    def set_event(self, event: CalendarEvent) -> None:
        """Populate the form without emitting ``changed``."""
        self._defaulted = set(event.defaulted_fields)
        self._ambiguous = set(event.ambiguous_fields)
        self._warnings = list(event.warnings)
        self._confidence = event.confidence
        widgets = (self.title, self.date, self.end_date, self.start, self.end, self.location,
                   self.description, self.reminder, self.all_day, self.ack, self.guests, self.invite,
                   self.color)
        for w in widgets:
            w.blockSignals(True)
        self.title.setText(event.title)
        self.date.setText(format_date(event.date))
        self.end_date.setText(format_date(event.end_date) if event.several_days else "")
        self.start.setText(format_time(event.start_time))
        self.end.setText(format_time(event.end_time))
        self.all_day.setChecked(event.is_all_day)
        self.location.setText(event.location)
        self.guests.setText(", ".join(event.attendees))
        self.invite.setChecked(event.send_invitations)
        self.description.setPlainText(event.description)
        self.reminder.setValue(event.reminder_minutes)
        self.color.setCurrentIndex(max(0, self.color.findData(event.color_id)))
        self.ack.setChecked(False)
        for w in widgets:
            w.blockSignals(False)
        self._update_map_button()
        self.note.setText("\n".join(f"• {w}" for w in self._warnings))
        self.note.setVisible(bool(self._warnings))
        self._sync_all_day()
        self._sync_guests()
        self._refresh_hint()

    def _update_map_button(self) -> None:
        self.map_button.setEnabled(bool(self.location.text().strip()))

    def read_event(self) -> tuple[CalendarEvent, list[str]]:
        """Return the edited event plus the keys of fields whose text could not be parsed."""
        bad: list[str] = []
        date_text = self.date.text().strip().replace("/", "-")
        date = parse_iso_date(date_text) if date_text else None
        if date_text and date is None:
            bad.append("date")
        end_text = self.end_date.text().strip().replace("/", "-")
        end_date = parse_iso_date(end_text) if end_text else None
        if end_text and end_date is None:
            bad.append("end_date")
        times = {}
        for key, edit in (("start_time", self.start), ("end_time", self.end)):
            text = edit.text().strip()
            value = parse_time(text) if text else None
            if text and value is None:
                bad.append(key)
            times[key] = value
        guests, bad_guests = parse_guest_list(self.guests.text())
        if bad_guests:
            bad.append("attendees")
        all_day = self.all_day.isChecked()
        event = CalendarEvent(
            title=self.title.text().strip(),
            date=date,
            end_date=end_date,
            start_time=None if all_day else times["start_time"],
            end_time=None if all_day else times["end_time"],
            location=self.location.text().strip(),
            attendees=guests,
            send_invitations=self.invite.isChecked(),
            description=self.description.toPlainText().strip(),
            is_all_day=all_day,
            reminder_minutes=self.reminder.value(),
            color_id=self.color.currentData() or "",
            confidence=self._confidence,
            warnings=list(self._warnings),
            defaulted_fields=set(self._defaulted),
            ambiguous_fields=set(self._ambiguous),
        )
        return event, bad

    def is_acknowledged(self) -> bool:
        return self.ack.isChecked()

    def set_acknowledged(self, value: bool) -> None:
        self.ack.blockSignals(True)
        self.ack.setChecked(value)
        self.ack.blockSignals(False)

    def set_highlights(self, invalid: set[str]) -> None:
        """Red = invalid/missing, solid amber = ambiguous (confirm), dashed amber = app default."""
        mapping = {"title": self.title, "date": self.date, "end_date": self.end_date, "start_time": self.start,
                   "end_time": self.end, "reminder": self.reminder, "attendees": self.guests.entry}
        for key, widget in mapping.items():
            bad = key in invalid
            self._set_prop(widget, "invalid", bad)
            self._set_prop(widget, "ambiguous", key in self._ambiguous and not bad)
            self._set_prop(widget, "defaulted", key in self._defaulted and key not in self._ambiguous and not bad)
        self.ack.setVisible(bool(self._ambiguous))

    # -- internals ----------------------------------------------------------
    def _on_edited(self) -> None:
        sender = self.sender()
        # Editing a field makes it the user's own value: it is no longer a default or ambiguous.
        for widget, key in ((self.end, "end_time"), (self.reminder, "reminder")):
            if sender is widget:
                self._defaulted.discard(key)
        for widget, key in ((self.date, "date"), (self.end_date, "date"), (self.start, "start_time"),
                            (self.end, "end_time")):
            if sender is widget:
                self._ambiguous.discard(key)
        if sender is self.guests:
            self._ambiguous.discard("attendees")
        if sender is self.all_day:
            self._ambiguous.discard("start_time")
        if sender in (self.start, self.all_day, self.date, self.end_date):
            self._apply_default_end()
        self._sync_all_day()
        self._sync_guests()
        self._refresh_hint()
        self.changed.emit()

    def _apply_default_end(self) -> None:
        """Keep the end time following the start while the end is only an app default."""
        start = None if self.all_day.isChecked() else parse_time(self.start.text().strip())
        if start is None or (self.end.text().strip() and "end_time" not in self._defaulted):
            return  # nothing to base a default on, or the user typed their own end time
        if self._several_days():
            if "end_time" in self._defaulted:      # the default length would end on the first day
                self._set_end("")
                self._defaulted.discard("end_time")
            return
        end = default_end_time(start, self._default_duration)
        self._set_end(format_time(end))
        if end:
            self._defaulted.add("end_time")
        else:
            self._defaulted.discard("end_time")

    def _several_days(self) -> bool:
        first = parse_iso_date(self.date.text().strip().replace("/", "-"))
        last = parse_iso_date(self.end_date.text().strip().replace("/", "-"))
        return first is not None and last is not None and last != first

    def _set_end(self, text: str) -> None:
        self.end.blockSignals(True)
        self.end.setText(text)
        self.end.blockSignals(False)

    def _sync_guests(self) -> None:
        self.invite.setEnabled(bool(self.guests.text().strip()) and not self._moving)

    def _sync_all_day(self) -> None:
        enabled = not self.all_day.isChecked()
        self.start.setEnabled(enabled)
        self.end.setEnabled(enabled)

    def _refresh_hint(self) -> None:
        parts = []
        if "end_time" in self._defaulted:
            parts.append("End time was not in the text: " + ("the event keeps its length" if self._moving
                                                             else "default duration applied"))
        if "reminder" in self._defaulted and not self._moving:
            parts.append("default reminder applied")
        self.hint.setText(" · ".join(parts) + ("." if parts else ""))
        self.hint.setVisible(bool(parts))

    @staticmethod
    def _set_prop(widget: QWidget, name: str, value: bool) -> None:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
