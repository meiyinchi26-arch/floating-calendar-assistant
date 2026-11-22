"""Floating-window placement and focus handling."""
from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)
_IS_WINDOWS = sys.platform == "win32"


class WindowManager:
    """Remembers the previously active window and shows the widget near the cursor."""

    def __init__(self) -> None:
        self._previous_hwnd = 0

    def remember_foreground(self, exclude: int = 0) -> int:
        """Record the active window. Call BEFORE showing our own window."""
        if not _IS_WINDOWS:
            return 0
        hwnd = int(ctypes.windll.user32.GetForegroundWindow())
        if hwnd and hwnd != exclude:
            self._previous_hwnd = hwnd
        return self._previous_hwnd

    def restore_previous_focus(self) -> None:
        if _IS_WINDOWS and self._previous_hwnd:
            user32 = ctypes.windll.user32
            if user32.IsWindow(self._previous_hwnd):
                user32.SetForegroundWindow(self._previous_hwnd)

    def show_near_cursor(self, widget: QWidget) -> None:
        """Show the widget next to the mouse pointer, clamped to the screen."""
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if hasattr(widget, 'apply_default_size'):
            widget.apply_default_size(area)
        else:
            widget.adjustSize()
        x = min(max(pos.x() + 12, area.left()), area.right() - widget.width())
        y = min(max(pos.y() + 12, area.top()), area.bottom() - widget.height())
        widget.move(x, y)
        widget.show()
        widget.raise_()
        widget.activateWindow()

    def keep_on_screen(self, widget: QWidget) -> None:
        """Nudge the widget back inside the screen after it has grown."""
        screen = QGuiApplication.screenAt(widget.frameGeometry().center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = min(max(widget.x(), area.left()), max(area.left(), area.right() - widget.width()))
        y = min(max(widget.y(), area.top()), max(area.top(), area.bottom() - widget.height()))
        if (x, y) != (widget.x(), widget.y()):
            widget.move(x, y)

    def hide(self, widget: QWidget) -> None:
        widget.hide()
