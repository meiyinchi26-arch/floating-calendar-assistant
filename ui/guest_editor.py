"""Guest input: one entry box plus a list of the guests added so far (avatar + e-mail + remove button).

The list grows downwards as guests are added and turns into a scrolling list after MAX_VISIBLE_ROWS.
Avatars are initials on a colored circle: real profile photos would need an extra Google permission
(the People API) that this app deliberately does not ask for.
"""
from __future__ import annotations

import hashlib

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from core.services.contact_parser import parse_guest_list

MAX_VISIBLE_ROWS = 4
ROW_HEIGHT = 34
AVATAR_SIZE = 26
_SEPARATORS = ",;、 \t"
_PALETTE = ("#0f6cbd", "#2e7d32", "#8e24aa", "#d84315", "#00838f", "#6d4c41", "#c2185b", "#455a64")


def avatar_pixmap(email: str, size: int = AVATAR_SIZE, ratio: float = 2.0) -> QPixmap:
    """A round avatar: the first letter of the address on a color chosen from the address."""
    color = QColor(_PALETTE[int(hashlib.sha1(email.lower().encode()).hexdigest(), 16) % len(_PALETTE)])
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.setDevicePixelRatio(ratio)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(QRectF(0, 0, size, size))
    p.setPen(QColor("white"))
    font = QFont("Segoe UI", 1)
    font.setPixelSize(int(size * 0.5))
    font.setWeight(QFont.DemiBold)
    p.setFont(font)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (email[:1] or "?").upper())
    p.end()
    return px


class _GuestRow(QWidget):
    removed = Signal(str)

    def __init__(self, email: str) -> None:
        super().__init__()
        self.email = email
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(8)
        avatar = QLabel()
        avatar.setPixmap(avatar_pixmap(email))
        avatar.setFixedSize(AVATAR_SIZE, AVATAR_SIZE)
        label = QLabel(email)
        label.setToolTip(email)
        label.setTextInteractionFlags(Qt.NoTextInteraction)
        remove = QToolButton()
        remove.setText("✕")
        remove.setCursor(Qt.PointingHandCursor)
        remove.setToolTip("Remove this guest")
        remove.setStyleSheet("QToolButton{border:none;color:#656d76;padding:2px 6px;border-radius:4px;}"
                             "QToolButton:hover{background:#e3e5e8;color:#1f2328;}")
        remove.clicked.connect(lambda: self.removed.emit(self.email))
        layout.addWidget(avatar)
        layout.addWidget(label, 1)
        layout.addWidget(remove)
        self.setFixedHeight(ROW_HEIGHT)


class GuestEditor(QWidget):
    """Behaves like the old one-line field for the rest of the app: text() / setText() / textChanged."""

    textChanged = Signal()      # any change: a guest added or removed, or the entry edited
    textEdited = Signal(str)    # the entry was typed into (used for suggestions)

    def __init__(self) -> None:
        super().__init__()
        self._emails: list[str] = []
        self.entry = QLineEdit(placeholderText="Type an e-mail, then Enter or comma")
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea{background:transparent;} QScrollArea>QWidget>QWidget{background:transparent;}")
        self._rows_box = QWidget()
        self._rows = QVBoxLayout(self._rows_box)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self._rows.addStretch(1)
        self._scroll.setWidget(self._rows_box)
        self._scroll.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.entry)
        layout.addWidget(self._scroll)

        self.entry.textEdited.connect(self._on_entry_edited)
        self.entry.textChanged.connect(lambda _t: self.textChanged.emit())
        self.entry.returnPressed.connect(self.commit)
        self.entry.editingFinished.connect(self.commit)

    # -- the interface the rest of the app uses ---------------------------------
    def emails(self) -> list[str]:
        return list(self._emails)

    def text(self) -> str:
        pending = self.entry.text().strip()
        return ", ".join(self._emails + ([pending] if pending else []))

    def setText(self, text: str) -> None:  # noqa: N802
        valid, invalid = parse_guest_list(text)
        self._set_emails(valid, emit=False)
        self.entry.blockSignals(True)
        self.entry.setText(", ".join(invalid))
        self.entry.blockSignals(False)
        self.textChanged.emit()

    def cursorPosition(self) -> int:  # noqa: N802
        return self.entry.cursorPosition()

    def setCursorPosition(self, pos: int) -> None:  # noqa: N802
        self.entry.setCursorPosition(pos)

    def commit(self) -> None:
        """Move the valid addresses typed in the entry into the list; keep whatever is not an address."""
        typed = self.entry.text()
        if not typed.strip():
            return
        valid, invalid = parse_guest_list(typed)
        if not valid:
            return
        known = {e.lower() for e in self._emails}
        self._set_emails(self._emails + [e for e in valid if e.lower() not in known], emit=False)
        self.entry.setText(", ".join(invalid))     # always a change (a valid address left it), so textChanged is emitted

    def set_flag(self, name: str, value: bool) -> None:
        """Highlight (invalid / ambiguous / defaulted) is drawn on the entry box."""
        self.entry.setProperty(name, value)
        self.entry.style().unpolish(self.entry)
        self.entry.style().polish(self.entry)

    # -- internals ----------------------------------------------------------------
    def _on_entry_edited(self, text: str) -> None:
        self.textEdited.emit(text)
        if text and text[-1] in _SEPARATORS:
            self.commit()

    def _remove(self, email: str) -> None:
        self._set_emails([e for e in self._emails if e != email], emit=True)

    def _set_emails(self, emails: list[str], emit: bool) -> None:
        self._emails = list(emails)
        while self._rows.count() > 1:
            item = self._rows.takeAt(0)
            if item.widget():
                item.widget().hide()               # hide now, or the old row is still painted until it is deleted
                item.widget().deleteLater()
        for i, email in enumerate(self._emails):
            row = _GuestRow(email)
            row.removed.connect(self._remove)
            self._rows.insertWidget(i, row)
        shown = min(len(self._emails), MAX_VISIBLE_ROWS)
        self._rows_box.setMinimumHeight(len(self._emails) * ROW_HEIGHT)   # so the extra rows scroll instead of squeezing
        self._scroll.setVisible(bool(self._emails))
        self._scroll.setFixedHeight(shown * ROW_HEIGHT + 4)     # grows with each guest, then scrolls
        if emit:
            self.textChanged.emit()
