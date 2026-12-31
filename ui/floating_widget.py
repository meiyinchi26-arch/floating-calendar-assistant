"""The floating assistant window: selected text, parse status, editable event, Google status, confirm/cancel."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QKeyEvent
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import config
from core.models.calendar_event import CalendarEvent
from core.services.calendar_service import Update
from core.services.event_validator import ValidationResult
from core.services.similar import Match
from ui.event_preview import EventPreview
from ui.styles import STYLESHEET, DropDown


class AppState(Enum):
    IDLE = "Idle"
    CAPTURING = "Capturing text…"
    PARSING = "Parsing…"
    READY = "Ready for review"
    MISSING_INFO = "Missing information"
    CREATING = "Creating event…"
    UPDATING = "Updating event…"
    SUCCESS = "Event created"
    UPDATED = "Event updated"
    ERROR = "Error"


_STATE_COLORS = {
    AppState.IDLE: "#9aa1a9", AppState.CAPTURING: "#0f6cbd", AppState.PARSING: "#0f6cbd",
    AppState.READY: "#2e7d32", AppState.MISSING_INFO: "#c77700", AppState.CREATING: "#0f6cbd",
    AppState.UPDATING: "#0f6cbd", AppState.UPDATED: "#2e7d32", AppState.SUCCESS: "#2e7d32", AppState.ERROR: "#c62828",
}


_DONE = ("created", "exists", "updated")


@dataclass
class _Slot:
    """One parsed event in the window: its latest edited values and where it stands."""
    key: int                      # stable id (also used for duplicate protection when creating)
    event: CalendarEvent
    source: str = ""
    bad: list[str] = field(default_factory=list)
    ack: bool = False
    included: bool = True
    status: str = ""              # "" | "created" | "exists" | "updated" | "failed" | "skipped"
    message: str = ""
    link: str = ""
    result: Optional[ValidationResult] = None
    conflicts: list[str] = field(default_factory=list)   # what is already at the same time, as shown
    conflict_ids: list[str] = field(default_factory=list)   # their event ids
    similar: list[tuple[Match, str]] = field(default_factory=list)   # events it may be a new time for, with their text
    move: Optional[Match] = None  # the one the user chose to move; None = create a new event
    notify: bool = False          # e-mail the guests of the moved event

    @property
    def done(self) -> bool:
        return self.status in _DONE

    @property
    def pending(self) -> bool:
        return self.included and not self.done

    @property
    def clashes(self) -> list[str]:
        """The conflicts, without the event that is about to be moved away."""
        if self.move is None or len(self.conflict_ids) != len(self.conflicts):
            return self.conflicts
        return [text for text, event_id in zip(self.conflicts, self.conflict_ids) if event_id != self.move.event_id]


_SHADOW_MARGIN = 16   # transparent margin around the card (room for the drop shadow)
_RESIZE_ZONE = _SHADOW_MARGIN + 6   # resize border: the shadow margin plus 6px inside the card edge
DEFAULT_WIDTH = 600
MIN_ASPECT = 1.2   # the window stays a portrait rectangle: at least 1.2x as tall as it is wide


class FloatingWidget(QWidget):
    """Frameless, always-on-top, draggable assistant window."""

    dismissed = Signal()
    edited = Signal()
    confirm_requested = Signal()
    connect_requested = Signal()
    calendar_changed = Signal(str)
    account_changed = Signal(str)
    add_account_requested = Signal()
    open_link_requested = Signal(str)

    def __init__(self, icon: QIcon) -> None:
        super().__init__()
        self.setWindowTitle(config.APP_NAME)
        self.setWindowIcon(icon)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(STYLESHEET)
        self.setMinimumSize(520, 380)   # (width, height) lower bounds; the default is portrait, see MIN_ASPECT
        self._area: QRect | None = None
        self._guest_rows = 0
        self.setMouseTracking(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(_SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN)  # room for the drop shadow
        self._card = QFrame(objectName="card")
        shadow = QGraphicsDropShadowEffect(self, blurRadius=28, xOffset=0, yOffset=6)
        shadow.setColor(QColor(0, 0, 0, 60))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)
        self._card.setMouseTracking(True)
        self._card.installEventFilter(self)   # the card covers the window, so its edge band is the resize border too

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        icon_label = QLabel()
        icon_label.setPixmap(icon.pixmap(20, 20))
        header.addWidget(icon_label)
        header.addWidget(QLabel(config.APP_NAME, objectName="title"))
        header.addStretch()
        close_btn = QPushButton("✕", objectName="close")
        close_btn.clicked.connect(self.dismiss)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Two columns: left = what was captured and what was found (selected text, event list, notes),
        # right = the fields that go into Google Calendar for the selected event.
        columns = QHBoxLayout()
        columns.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(6)
        self._left = left
        self._columns = columns
        right = QVBoxLayout()
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        layout.addLayout(columns, 1)

        left.addWidget(QLabel("Selected text", objectName="sectionLabel"))
        self._text = QPlainTextEdit(readOnly=True)
        self._text.setMinimumHeight(84)
        left.addWidget(self._text, 1)

        # Several events: a list (tick = create, untick = skip) next to the editor of the selected one.
        self._multi = QWidget()
        multi = QVBoxLayout(self._multi)
        multi.setContentsMargins(0, 0, 0, 0)
        multi.setSpacing(4)
        multi.addWidget(QLabel("Events found (tick the ones to create)", objectName="sectionLabel"))
        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._on_row_changed)
        self._list.itemChanged.connect(self._on_item_changed)
        multi.addWidget(self._list, 1)
        tools = QHBoxLayout()
        self._remove_btn = QPushButton("Remove event")
        self._remove_btn.clicked.connect(self._remove_current)
        self._copy_btn = QPushButton("Copy guests && color")
        self._copy_btn.clicked.connect(self._copy_to_all)
        self._copy_btn.setToolTip("Give the other events the guests and color of the event on screen")
        for b in (self._remove_btn, self._copy_btn):
            b.setStyleSheet("padding: 5px 10px;")
        tools.addWidget(self._remove_btn)
        tools.addWidget(self._copy_btn)
        tools.addStretch()
        multi.addLayout(tools)
        self._multi.hide()
        left.addWidget(self._multi, 4)

        self.preview = EventPreview()
        self.preview.changed.connect(self._on_preview_changed)
        self.preview.open_map_requested.connect(self.open_link_requested)
        self.preview.hide()
        self.preview.details.hide()
        self._source_label = QLabel(objectName="note")
        self._source_label.setWordWrap(True)
        self._source_label.hide()
        left.addWidget(self.preview.details)

        form_scroll = QScrollArea()
        form_scroll.setWidgetResizable(True)
        form_scroll.setFrameShape(QFrame.NoFrame)
        form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form_scroll.setStyleSheet("QScrollArea{background:transparent;} QScrollArea>QWidget>QWidget{background:transparent;}")
        form_scroll.setWidget(self.preview)
        right.addWidget(form_scroll, 1)
        # "I've checked the highlighted values" belongs to the fields it confirms, so it sits under them.
        self._ack_box = QWidget()
        ack_l = QVBoxLayout(self._ack_box)
        ack_l.setContentsMargins(0, 0, 0, 0)
        ack_l.addWidget(self.preview.ack)
        self._ack_box.hide()
        right.addWidget(self._ack_box)
        self._conflict_label = QLabel(objectName="conflict")
        self._conflict_label.setWordWrap(True)
        self._conflict_label.hide()
        right.addWidget(self._conflict_label)
        self._unchecked: list[str] = []
        self._similar_box = QFrame(objectName="similar")
        similar = QVBoxLayout(self._similar_box)
        similar.setContentsMargins(8, 6, 8, 6)
        similar.setSpacing(4)
        self._similar_label = QLabel()
        self._similar_label.setWordWrap(True)
        similar.addWidget(self._similar_label)
        self._similar_options = QVBoxLayout()
        self._similar_options.setSpacing(4)
        similar.addLayout(self._similar_options)
        self._similar_group: Optional[QButtonGroup] = None
        self._similar_note = QLabel()
        self._similar_note.setWordWrap(True)
        similar.addWidget(self._similar_note)
        self._notify_box = QCheckBox()
        self._notify_box.toggled.connect(self._on_notify_toggled)
        similar.addWidget(self._notify_box)
        self._similar_box.hide()
        right.addWidget(self._similar_box)

        google_row = QHBoxLayout()
        self._google_dot = QLabel("●")
        self._google_status = QLabel("Google Calendar: checking…", objectName="sectionLabel")
        self._account_label = QLabel("Account", objectName="sectionLabel")
        self._account_box = DropDown()
        self._account_box.setCursor(Qt.PointingHandCursor)
        self._account_box.setToolTip("The Google account the events are added with; its guests see this address")
        self._account_box.activated.connect(self._on_account_activated)
        self._account = ""
        self._google_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # a long address must not widen the window
        self._calendar_label = QLabel("Calendar", objectName="sectionLabel")
        self._calendar_label.setVisible(False)
        self._calendar_box = DropDown()
        self._calendar_box.setCursor(Qt.PointingHandCursor)
        self._calendar_box.setToolTip("The Google calendar the events are added to")
        self._calendar_box.setVisible(False)
        self._calendar_box.activated.connect(self._on_calendar_activated)
        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setVisible(False)
        self._connect_btn.clicked.connect(self.connect_requested)
        google_row.addWidget(self._google_dot)
        google_row.addWidget(self._google_status, 1)
        google_row.addWidget(self._connect_btn)
        layout.addLayout(google_row)
        target_row = QHBoxLayout()
        for label, box in ((self._account_label, self._account_box), (self._calendar_label, self._calendar_box)):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)     # long names must not widen the window
            box.setMinimumContentsLength(12)
            target_row.addWidget(label)
            target_row.addWidget(box, 1)
        layout.addLayout(target_row)
        self.set_accounts([], "")

        status_row = QHBoxLayout()
        self._dot = QLabel("●")
        self._status = QLabel(objectName="statusText")
        self._status.setWordWrap(True)
        status_row.addWidget(self._dot)
        status_row.addWidget(self._status, 1)
        layout.addLayout(status_row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self._open_link = QPushButton("Open in Google Calendar")
        self._open_link.hide()
        self._open_link.clicked.connect(lambda: self.open_link_requested.emit(self._link))
        self._cancel = QPushButton("Cancel")
        self._cancel.clicked.connect(self.dismiss)
        self._confirm = QPushButton("Confirm", objectName="primary")
        self._confirm.setEnabled(False)
        self._confirm.clicked.connect(self.confirm_requested)
        for b in (self._open_link, self._cancel, self._confirm):
            buttons.addWidget(b)
        layout.addLayout(buttons)

        self._drag_offset: QPoint | None = None
        self._locked = False   # True while creating / after success: Confirm stays disabled
        self._link = ""
        self._last_valid = False
        self._default_duration = 60
        self._slots: list[_Slot] = []
        self._current = -1
        self._loading = False
        self.set_state(AppState.IDLE)

    # -- public API ---------------------------------------------------------
    def set_state(self, state: AppState, detail: str = "") -> None:
        self._dot.setStyleSheet(f"color: {_STATE_COLORS[state]};")
        self._status.setText(f"{state.value} — {detail}" if detail else state.value)

    def set_default_duration(self, minutes: int) -> None:
        self._default_duration = minutes
        moving = 0 <= self._current < len(self._slots) and self._slots[self._current].move is not None
        self.preview.set_default_duration(self._duration(self._slots[self._current]) if moving else minutes)

    def set_guest_provider(self, provider) -> None:
        self.preview.set_guest_provider(provider)

    def begin_parsing(self, text: str) -> None:
        """Show the captured text and wait for the local parser."""
        self._text.setPlainText(text)
        self._unlock()
        self._clear_slots()
        self._show_preview(False)
        self._confirm.setEnabled(False)
        self.set_state(AppState.PARSING, "reading the text locally")
        self._fit()

    # -- events (one or many) ---------------------------------------------------
    def show_event(self, event: CalendarEvent) -> None:
        self.show_events([event])

    def show_events(self, events: list[CalendarEvent]) -> None:
        self._clear_slots()
        self._slots = [_Slot(i, e, source=e.source_text) for i, e in enumerate(events)]
        self._rebuild_list()
        self._multi.setVisible(len(self._slots) > 1)
        self._show_preview(bool(self._slots))
        if self._slots:
            self._select(0)
        self._confirm.setText(self._confirm_text())
        self._fit()

    def _show_preview(self, visible: bool) -> None:
        self.preview.setVisible(visible)
        self.preview.details.setVisible(visible)
        self._ack_box.setVisible(visible)

    def apply_default_size(self, area: QRect) -> None:
        """Default size: a portrait-ish rectangle whose height follows the content, never taller than the screen."""
        self._area = area
        self.resize(min(DEFAULT_WIDTH, area.width()), self.height())
        self._fit()

    def _fit(self, grow_only: bool = False) -> None:
        """Set the height to what the current content needs (more events = taller), capped at the screen height."""
        area = self._area
        if area is None:
            screen = self.screen()
            area = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        rows = len(self._slots) if len(self._slots) > 1 else 0
        self._list.setMinimumHeight(min(rows, 12) * 28 + 8 if rows else 0)
        self.preview.updateGeometry()
        if self.preview.layout() is not None:
            self.preview.layout().invalidate()
            self.preview.layout().activate()
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        chrome = self.height() - self._columns.geometry().height()          # header, status rows, buttons, margins
        left_w = max(self._left.geometry().width(), 200)
        det = self.preview.details
        det_h = det.layout().minimumHeightForWidth(left_w) if det.isVisibleTo(self) else 0
        multi_h = (16 + min(rows, 12) * 28 + 8 + 34 + 12) if rows else 0
        left_need = 20 + self._text.minimumHeight() + multi_h + max(det_h, 0) + 30
        right_need = (self.preview.sizeHint().height() + 8 + self._ack_box.sizeHint().height()) if self.preview.isVisibleTo(self) else 0
        if self._similar_box.isVisibleTo(self):
            right_need += self._similar_box.layout().totalHeightForWidth(left_w) + 12
        self._list.setMinimumHeight(0)
        need = max(chrome + max(left_need, right_need) + 12, int(self.width() * MIN_ASPECT))
        target = max(self.minimumHeight(), min(need, area.height()))
        self.resize(self.width(), max(target, self.height()) if grow_only else target)

    def event_count(self) -> int:
        return len(self._slots)

    def read_event(self) -> tuple[CalendarEvent, list[str]]:
        """The event being edited (single-event compatibility)."""
        self._store_current()
        if 0 <= self._current < len(self._slots):
            slot = self._slots[self._current]
            return slot.event, slot.bad
        return self.preview.read_event()

    def read_events(self) -> list[tuple[int, CalendarEvent, list[str], bool]]:
        """(key, event, unparsable field keys, acknowledged) of every event still to be created."""
        self._store_current()
        return [(s.key, s.event, s.bad, s.ack) for s in self._slots if s.pending]

    def is_acknowledged(self) -> bool:
        return self.preview.is_acknowledged()

    # -- slot bookkeeping ---------------------------------------------------------
    def _clear_slots(self) -> None:
        self._slots, self._current = [], -1
        self._loading = True
        self._list.clear()
        self._loading = False
        self._multi.hide()
        self._source_label.hide()
        self._unchecked = []
        self._conflict_label.hide()
        self._similar_box.hide()

    def _store_current(self) -> None:
        if not (0 <= self._current < len(self._slots)) or self._loading:
            return
        slot = self._slots[self._current]
        if slot.done:
            return
        event, bad = self.preview.read_event()
        event.source_text = slot.source
        slot.event, slot.bad, slot.ack = event, bad, self.preview.is_acknowledged()

    def _select(self, row: int) -> None:
        self._loading = True
        self._list.setCurrentRow(row)
        self._loading = False
        self._current = row
        self._load(row)

    def _load(self, row: int) -> None:
        slot = self._slots[row]
        self._loading = True
        self.preview.set_moving(slot.move is not None, self._duration(slot))
        self.preview.set_event(slot.event)
        self.preview.set_acknowledged(slot.ack)
        self._loading = False
        self.preview.setEnabled(not self._locked and not slot.done)
        self._remove_btn.setEnabled(not slot.done and not self._locked)
        self._copy_btn.setEnabled(not self._locked)
        self._show_conflicts()
        self._show_similar()

    def _rebuild_list(self) -> None:
        self._loading = True
        self._list.clear()
        for slot in self._slots:
            item = QListWidgetItem(self._label(slot))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if slot.included else Qt.Unchecked)
            self._list.addItem(item)
        self._loading = False

    def _refresh_labels(self) -> None:
        self._loading = True
        for row, slot in enumerate(self._slots):
            item = self._list.item(row)
            if item is not None:
                item.setText(self._label(slot))
                item.setCheckState(Qt.Checked if slot.included else Qt.Unchecked)
        self._loading = False

    @staticmethod
    def _label(slot: _Slot) -> str:
        e = slot.event
        date = e.date.strftime("%m/%d") if e.date else "--/--"
        if e.several_days:
            date += "–" + e.end_date.strftime("%m/%d")
        if e.is_all_day:
            when = "all day"
        else:
            when = e.start_time.strftime("%H:%M") if e.start_time else "--:--"
            if e.end_time and e.start_time:
                when += "–" + e.end_time.strftime("%H:%M")
        if slot.status in _DONE:
            icon = "✔"
        elif slot.status in ("failed", "skipped"):
            icon = "✗"
        elif slot.result is None:
            icon = "•"
        elif slot.result.errors or slot.result.missing_essential:
            icon = "✗"
        elif slot.result.needs_confirmation:
            icon = "⚠"
        else:
            icon = "✓"
        text = f"{icon}  {date}  {when}  {e.title or '(no title)'}"
        if slot.pending and slot.clashes:
            text += "  ⚠ overlap"
        if slot.pending and slot.move is not None:
            text += "  ↻ moves the existing one"
        elif slot.pending and slot.similar:
            text += "  ↻ similar event"
        if slot.status == "failed" and slot.message:
            text += f"   — failed: {slot.message}"
        elif slot.status == "skipped":
            text += "   — not sent"
        elif slot.status == "exists":
            text += "   — already existed"
        elif slot.status == "updated":
            text += "   — existing event moved"
        return text

    def _on_row_changed(self, row: int) -> None:
        if self._loading or not (0 <= row < len(self._slots)):
            return
        self._store_current()
        self._current = row
        self._load(row)
        self.edited.emit()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        row = self._list.row(item)
        if 0 <= row < len(self._slots):
            self._slots[row].included = item.checkState() == Qt.Checked
            self.edited.emit()

    def _on_preview_changed(self) -> None:
        if self._loading:
            return
        self._store_current()
        self._refresh_labels()
        rows = len(self.preview.guests.emails())
        if rows != self._guest_rows:                # the guest list grew or shrank: make room, never shrink the window
            self._guest_rows = rows
            self._fit(grow_only=True)
        self.edited.emit()

    def _remove_current(self) -> None:
        if not (0 <= self._current < len(self._slots)) or self._locked:
            return
        del self._slots[self._current]
        self._rebuild_list()
        self._multi.setVisible(len(self._slots) > 1)
        if self._slots:
            self._select(min(self._current, len(self._slots) - 1))
        else:
            self._current = -1
            self._show_preview(False)
            self._source_label.hide()
        self._fit()
        self.edited.emit()

    def _copy_to_all(self) -> None:
        """Give every other pending event the guests and color of the one on screen (to be re-checked)."""
        self._store_current()
        if not (0 <= self._current < len(self._slots)):
            return
        source = self._slots[self._current].event
        for i, slot in enumerate(self._slots):
            if i == self._current or slot.done:
                continue
            slot.event.attendees = list(source.attendees)
            slot.event.send_invitations = source.send_invitations
            slot.event.color_id = source.color_id
            if source.attendees:
                slot.event.ambiguous_fields.add("attendees")     # copied guests must be checked on that event
                slot.ack = False
        self._refresh_labels()
        self.edited.emit()

    # -- validation ---------------------------------------------------------------
    def show_validation(self, result: ValidationResult) -> None:
        """Single-event compatibility: validate the event on screen."""
        if 0 <= self._current < len(self._slots):
            self.show_validations({self._slots[self._current].key: result})
        else:
            self.show_validations({})

    def show_validations(self, results: dict[int, ValidationResult]) -> None:
        """Reflect validation of every pending event: highlights, labels, status line, Confirm."""
        for slot in self._slots:
            slot.result = results.get(slot.key, slot.result)
        if 0 <= self._current < len(self._slots):
            current = self._slots[self._current]
            if current.result is not None and not current.done:
                self.preview.set_highlights(current.result.invalid_fields)
        pending = [s for s in self._slots if s.pending]
        self._refresh_labels()
        all_valid = bool(pending) and all(s.result is not None and s.result.is_valid for s in pending)
        self._last_valid = all_valid
        self._confirm.setEnabled(all_valid and not self._locked)
        self._confirm.setText(self._confirm_text())
        if self._locked:   # creating / created: keep that status line
            return
        if not self._slots:
            self.set_state(AppState.MISSING_INFO, "no events left")
            return
        if not pending:
            self.set_state(AppState.MISSING_INFO, "no event is ticked; tick at least one to create")
            return
        problems, confirms, warnings = [], [], []
        many = len(self._slots) > 1
        for slot in pending:
            r = slot.result
            if r is None:
                continue
            prefix = f"event {slot.key + 1}: " if many else ""
            bits = r.errors + ([f"please fill in: {', '.join(r.missing_essential)}"] if r.missing_essential else [])
            if bits:
                problems.append(prefix + "; ".join(bits))
            elif r.needs_confirmation:
                confirms.append((f"event {slot.key + 1}: " if many else "") + ", ".join(r.needs_confirmation))
            warnings.extend(r.warnings if not many else [])
        if problems:
            self.set_state(AppState.MISSING_INFO, " | ".join(problems))
        elif confirms:
            if many:
                self.set_state(AppState.READY, "please check the highlighted values and tick the box")
            else:
                self.set_state(AppState.READY, f"please check the highlighted {confirms[0]} and tick the box")
        elif many:
            self.set_state(AppState.READY, f"{len(pending)} events ready to create" if not any(s.move for s in pending)
                           else f"{len(pending)} events ready")
        else:
            self.set_state(AppState.READY, "; ".join(warnings) or "review and confirm")

    # -- conflicts ----------------------------------------------------------------------
    def set_conflicts(self, found: dict[int, list[str]], unchecked: list[str],
                      event_ids: Optional[dict[int, list[str]]] = None) -> None:
        """What is already in the calendars (or in this text) at the same time as each event, already worded."""
        for slot in self._slots:
            slot.conflicts = list(found.get(slot.key, []))
            slot.conflict_ids = list((event_ids or {}).get(slot.key, []))
        self._unchecked = list(unchecked)
        self._refresh_labels()
        self._show_conflicts()

    def conflicts_of(self, key: int) -> list[str]:
        return next((s.conflicts for s in self._slots if s.key == key), [])

    def _show_conflicts(self) -> None:
        slot = self._slots[self._current] if 0 <= self._current < len(self._slots) else None
        lines = slot.clashes if slot is not None and slot.pending else []
        text = ""
        if lines:
            shown = lines[:3] + ([f"and {len(lines) - 3} more"] if len(lines) > 3 else [])
            text = "⚠ At the same time: " + "; ".join(shown)
        if self._unchecked and slot is not None and slot.pending:
            text += ("\n" if text else "") + "Could not check: " + ", ".join(self._unchecked)
        self._conflict_label.setText(text)
        self._conflict_label.setVisible(bool(text))

    # -- events with a similar name: move one of them instead of creating another ---------------
    def set_similar(self, found: dict[int, list[tuple[Match, str]]]) -> None:
        """Events each draft may be a new time for, with their text. A choice already made is kept."""
        for slot in self._slots:
            if slot.done:
                continue
            before = slot.similar
            slot.similar = list(found.get(slot.key, []))
            if slot.move is not None:
                now = next((m for m, _ in slot.similar if m.id == slot.move.id), None)
                if now is None:
                    slot.similar.insert(0, next(s for s in before if s[0].id == slot.move.id))
                elif now.editable:
                    slot.move = now
                else:
                    slot.move, slot.notify = None, False
        if 0 <= self._current < len(self._slots):
            slot = self._slots[self._current]
            self.preview.set_moving(slot.move is not None, self._duration(slot))
        self._refresh_labels()
        self._confirm.setText(self._confirm_text())
        self._show_conflicts()
        self._show_similar()
        self._fit(grow_only=True)

    def similar_to(self, key: int) -> list[str]:
        return next(([text for _, text in s.similar] for s in self._slots if s.key == key), [])

    def updates(self) -> dict[int, Update]:
        """The pending events that move an existing one."""
        return {s.key: Update(s.move.calendar_id, s.move.event_id, s.move.etag, s.notify, s.move.minutes)
                for s in self._slots if s.pending and s.move is not None}

    def _duration(self, slot: _Slot) -> int:
        """A moved event keeps its length unless the text gives an end time."""
        return (slot.move.minutes if slot.move is not None else None) or self._default_duration

    def _show_similar(self) -> None:
        slot = self._slots[self._current] if 0 <= self._current < len(self._slots) else None
        while self._similar_options.count():
            old = self._similar_options.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        if self._similar_group is not None:
            self._similar_group.deleteLater()
            self._similar_group = None
        if slot is None or not slot.pending or not slot.similar:
            self._similar_box.hide()
            return
        movable = [(m, text) for m, text in slot.similar if m.editable]
        others = [text for m, text in slot.similar if not m.editable]
        lines = ["A similar event is already in your calendar. Was it moved?"] if movable else []
        lines += [f"{text} looks similar, but someone else organizes it: only they can move it." for text in others]
        self._similar_label.setText("\n".join(lines))
        if movable:
            taken = {s.move.id for s in self._slots if s is not slot and s.move is not None}
            self._similar_group = QButtonGroup(self)
            self._add_option("Create a new event", None, slot)
            for match, text in movable:
                used = match.id in taken
                self._add_option(f"Move {text}" + ("\nonly this one of the series" if match.recurring else "")
                                 + ("\nalready chosen for another event" if used else ""), match, slot, not used)
        self._similar_box.setEnabled(not self._locked)
        self._show_move_details(slot)
        self._similar_box.show()

    def _add_option(self, text: str, match: Optional[Match], slot: _Slot, enabled: bool = True) -> None:
        # Qt does not wrap the text of a radio button: the time goes on a line of its own.
        button = QRadioButton(text.replace(" (", "\n(", 1).replace("&", "&&"))
        button.setToolTip(text)
        button.setEnabled(enabled)
        button.setChecked(match.id == slot.move.id if match is not None and slot.move is not None else match is slot.move)
        button.toggled.connect(lambda on: self._choose(slot, match) if on else None)
        self._similar_group.addButton(button)
        self._similar_options.addWidget(button)

    def _show_move_details(self, slot: _Slot) -> None:
        moving = slot.move is not None
        self._similar_note.setText("Only its time changes, and its location if one is filled in above.")
        self._similar_note.setVisible(moving)
        guests = slot.move.guests if moving else 0
        self._notify_box.blockSignals(True)
        self._notify_box.setText(f"E-mail its {guests} guest{'s' if guests != 1 else ''} about the change")
        self._notify_box.setChecked(slot.notify)
        self._notify_box.blockSignals(False)
        self._notify_box.setVisible(guests > 0)

    def _choose(self, slot: _Slot, match: Optional[Match]) -> None:
        if self._locked or slot.done:
            return
        slot.move, slot.notify = match, False
        self.preview.set_moving(match is not None, self._duration(slot))
        self.preview.refresh_default_end()
        self._store_current()
        self._refresh_labels()
        self._show_conflicts()
        self._show_move_details(slot)
        self._fit(grow_only=True)
        self.edited.emit()

    def _on_notify_toggled(self, on: bool) -> None:
        if 0 <= self._current < len(self._slots):
            self._slots[self._current].notify = on

    def _confirm_text(self) -> str:
        pending = [s for s in self._slots if s.pending]
        moves = len([s for s in pending if s.move is not None])
        if len(self._slots) <= 1:
            return "Update event" if moves else "Confirm"
        if not pending and any(s.done for s in self._slots):
            return "Done"
        if any(s.done or s.status in ("failed", "skipped") for s in self._slots):
            return f"{'Send' if moves else 'Create'} remaining ({len(pending)})"
        if moves:
            return f"Create {len(pending) - moves}, update {moves}" if moves < len(pending) else f"Update {moves} events"
        return f"Create {len(pending)} events"

    def show_parse_error(self, message: str) -> None:
        """Parsing failed unexpectedly: the form stays editable so the user can enter the event manually."""
        self.set_state(AppState.ERROR, message)

    def show_error(self, message: str) -> None:
        """Capture failed: no text to work with."""
        self._unlock()
        self._clear_slots()
        self._text.clear()
        self._show_preview(False)
        self._confirm.setEnabled(False)
        self.set_state(AppState.ERROR, message)

    # -- Google Calendar status / results ---------------------------------------
    def _on_calendar_activated(self, index: int) -> None:
        calendar_id = self._calendar_box.itemData(index)
        if calendar_id:
            self.calendar_changed.emit(calendar_id)

    def _on_account_activated(self, index: int) -> None:
        email = self._account_box.itemData(index)
        self._account_box.setCurrentIndex(max(self._account_box.findData(self._account), 0))   # until it is really changed
        if not email:
            self.add_account_requested.emit()
        elif email != self._account:
            self.account_changed.emit(email)

    def set_accounts(self, emails: list[str], current: str) -> None:
        self._account = current
        self._account_box.blockSignals(True)
        self._account_box.clear()
        for email in emails:
            self._account_box.addItem(email, email)
        self._account_box.addItem("Add another account…", "")
        self._account_box.setCurrentIndex(max(self._account_box.findData(current), 0) if current else 0)
        self._account_box.blockSignals(False)
        self._account_label.setVisible(bool(emails))
        self._account_box.setVisible(bool(emails))

    def forget_calendar_matches(self) -> None:
        """What was found in the calendars of one account, and a choice to move such an event, is wrong for another."""
        for slot in self._slots:
            if not slot.done:
                slot.similar, slot.move, slot.notify = [], None, False
        self.set_similar({})
        self.set_conflicts({}, [])

    def calendar_id(self) -> str:
        return self._calendar_box.currentData() or "primary"

    def set_google_status(self, state: str, text: str) -> None:
        """state: 'ok' (connected), 'off' (needs sign-in), 'busy' (working), 'error'."""
        color = {"ok": "#2e7d32", "off": "#c77700", "busy": "#0f6cbd", "error": "#c62828"}[state]
        self._google_dot.setStyleSheet(f"color: {color};")
        self._google_status.setText(text)
        self._google_status.setToolTip(text)
        self._connect_btn.setVisible(state in ("off", "error"))
        self._show_calendar(state == "ok" and self._calendar_box.count() > 0)

    def set_calendars(self, calendars, selected_id: str) -> None:
        """calendars: iterable of objects with .id, .name and .primary."""
        self._calendar_box.blockSignals(True)
        self._calendar_box.clear()
        for cal in calendars:
            self._calendar_box.addItem(cal.name, cal.id)
        index = self._calendar_box.findData(selected_id)
        if index < 0:   # saved calendar is gone: fall back to the primary one
            index = next((i for i, c in enumerate(calendars) if c.primary), 0)
        self._calendar_box.setCurrentIndex(max(index, 0))
        self._calendar_box.blockSignals(False)
        self._show_calendar(self._calendar_box.count() > 0)

    def _show_calendar(self, visible: bool) -> None:
        self._calendar_label.setVisible(visible)
        self._calendar_box.setVisible(visible)

    def show_creating(self) -> None:
        self._locked = True
        self._confirm.setEnabled(False)
        self.preview.setEnabled(False)
        self._list.setEnabled(False)
        self._remove_btn.setEnabled(False)
        self._copy_btn.setEnabled(False)
        self._similar_box.setEnabled(False)
        self._account_box.setEnabled(False)
        pending = [s for s in self._slots if s.pending]
        count = len(pending)
        self.set_state(AppState.UPDATING if pending and all(s.move for s in pending) else AppState.CREATING, "sending to Google Calendar" if count <= 1
                       else f"sending {count} events to Google Calendar")

    def show_create_progress(self, done: int, total: int) -> None:
        if self._locked and total > 1:
            self.set_state(AppState.CREATING, f"{done} of {total} events sent")

    def show_create_results(self, results: list[tuple[int, str, str, str]]) -> None:
        """results: (key, status, message, link) with status created / exists / failed / skipped."""
        self._account_box.setEnabled(True)
        by_key = {s.key: s for s in self._slots}
        for key, status, message, link in results:
            slot = by_key.get(key)
            if slot is not None:
                slot.status, slot.message, slot.link = status, message, link
        self._refresh_labels()
        failed = [s for s in self._slots if s.status in ("failed", "skipped") and s.included]
        created = [s for s in self._slots if s.done]
        if not failed:
            links = [s.link for s in created if s.link]
            self._locked = True
            self._list.setEnabled(True)
            self.preview.setEnabled(False)
            self._remove_btn.setEnabled(False)
            self._copy_btn.setEnabled(False)
            self._link = links[0] if links else ""
            self._open_link.setVisible(bool(self._link))
            self._cancel.setText("Close")
            existing = [s for s in created if s.status == "exists"]
            moved = [s for s in created if s.status == "updated"]
            if len(created) == 1 and moved:
                text = "the existing event was moved; no second one was created"
            elif moved:
                text = f"{len(created) - len(moved)} events added, {len(moved)} existing moved in your Google Calendar"
            elif len(created) == 1:
                text = ("this event already existed; no duplicate was created" if existing
                        else "added to your Google Calendar")
            else:
                text = f"{len(created)} events added to your Google Calendar" + (
                    f" ({len(existing)} already existed; not duplicated)" if existing else "")
            self.set_state(AppState.UPDATED if moved and len(moved) == len(created) else AppState.SUCCESS, text)
            self._confirm.setText(self._confirm_text())
            self._confirm.setEnabled(False)
        else:
            self._unlock()
            self._list.setEnabled(True)
            self._confirm.setText(self._confirm_text())
            self._confirm.setEnabled(self._last_valid)
            first = next((s.message for s in failed if s.message), "")
            word = "done" if any(s.move for s in self._slots) else "created"
            self.set_state(AppState.ERROR, f"{len(created)} {word}, {len(failed)} not {word}"
                           + (f": {first}" if first else "") + ". Press the button to retry the rest.")
        if 0 <= self._current < len(self._slots):
            self._load(self._current)

    def show_success(self, link: str, already_existed: bool = False) -> None:
        """Single-event compatibility."""
        self._store_current()
        status = "exists" if already_existed else "created"
        self.show_create_results([(s.key, status, "", link) for s in self._slots if s.pending])

    def show_create_error(self, message: str) -> None:
        """Creation failed: the form stays editable and Confirm can be pressed again (retry-safe)."""
        self._unlock()
        self._list.setEnabled(True)
        self._confirm.setEnabled(self._last_valid)
        self.set_state(AppState.ERROR, message)
        if 0 <= self._current < len(self._slots):
            self._load(self._current)

    def set_status_detail(self, state: AppState, detail: str) -> None:
        self.set_state(state, detail)

    def _unlock(self) -> None:
        self._locked = False
        self._account_box.setEnabled(True)
        self.preview.setEnabled(True)
        self._list.setEnabled(True)
        self._open_link.hide()
        self._link = ""
        self._cancel.setText("Cancel")

    def dismiss(self) -> None:
        self.hide()
        self._text.clear()
        self.dismissed.emit()

    # -- events -------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, obj, event):  # noqa: N802
        """Resize from the card's own edge band (events over the card never reach the window itself)."""
        if obj is self._card and event.type() in (QEvent.MouseMove, QEvent.MouseButtonPress):
            pos = self._card.mapTo(self, event.position().toPoint())
            edges = self._edges_at(pos)
            if event.type() == QEvent.MouseMove and not event.buttons():
                self.setCursor(QCursor(self._cursor_for(edges)))
            elif event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton and edges:
                handle = self.windowHandle()
                if handle is not None:
                    handle.startSystemResize(edges)
                    return True
        return super().eventFilter(obj, event)

    def _edges_at(self, pos: QPoint):
        """Which borders (as Qt.Edges) the point is on; the transparent shadow margin is the grab area."""
        e = Qt.Edges()
        if pos.x() < _RESIZE_ZONE:
            e |= Qt.LeftEdge
        if pos.x() >= self.width() - _RESIZE_ZONE:
            e |= Qt.RightEdge
        if pos.y() < _RESIZE_ZONE:
            e |= Qt.TopEdge
        if pos.y() >= self.height() - _RESIZE_ZONE:
            e |= Qt.BottomEdge
        return e

    @staticmethod
    def _cursor_for(edges) -> Qt.CursorShape:
        left, right = bool(edges & Qt.LeftEdge), bool(edges & Qt.RightEdge)
        top, bottom = bool(edges & Qt.TopEdge), bool(edges & Qt.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.SizeBDiagCursor
        if left or right:
            return Qt.SizeHorCursor
        if top or bottom:
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        edges = self._edges_at(event.position().toPoint())
        handle = self.windowHandle()
        if edges and handle is not None:
            handle.startSystemResize(edges)       # native resize from any edge or corner
            return
        self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        elif not event.buttons():
            self.setCursor(QCursor(self._cursor_for(self._edges_at(event.position().toPoint()))))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None

    def closeEvent(self, event) -> None:  # noqa: N802
        event.ignore()
        self.dismiss()
