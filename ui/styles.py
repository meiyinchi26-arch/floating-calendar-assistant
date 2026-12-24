"""Windows 11-inspired styling."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QComboBox

STYLESHEET = """
#card { background: #fbfbfc; border: 1px solid #e3e5e8; border-radius: 12px; }
QLabel { color: #1f2328; font-family: "Segoe UI Variable", "Segoe UI", sans-serif; font-size: 13px; }
#title { font-size: 14px; font-weight: 600; }
#sectionLabel { color: #656d76; font-size: 11px; }
#statusText { color: #424a53; }
#hint { color: #9a6700; font-size: 11px; }
#conflict { color: #9a6700; background: #fff8e6; border: 1px solid #f0d28a; border-radius: 6px; padding: 5px 8px;
            font-size: 12px; }
#similar { background: #eef6fc; border: 1px solid #b5d6f0; border-radius: 6px; }
#similar QLabel, #similar QRadioButton, #similar QCheckBox { color: #1f2328; font-size: 12px; }
#similar QRadioButton:disabled { color: #9aa1a9; }
#note { color: #656d76; font-size: 11px; }
QPlainTextEdit, QLineEdit, QSpinBox {
    background: #f2f3f5; border: 1px solid #e3e5e8; border-radius: 6px;
    padding: 4px 6px; color: #1f2328; font-size: 13px; }
QComboBox { background: white; border: 1px solid #c9cdd3; border-radius: 6px; padding: 4px 28px 4px 8px;
            color: #1f2328; font-size: 13px; }
QComboBox:hover { border: 1px solid #8c959f; }
QComboBox:focus, QComboBox:on { border: 1px solid #0f6cbd; background: white; }
QComboBox:disabled { color: #9aa1a9; background: #f7f7f8; border-color: #e3e5e8; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView { background: white; color: #1f2328; border: 1px solid #d8dbe0;
            selection-background-color: #e5f1fb; selection-color: #1f2328; outline: 0; }
QPlainTextEdit:focus, QLineEdit:focus, QSpinBox:focus { border: 1px solid #0f6cbd; background: white; }
QPlainTextEdit:disabled, QLineEdit:disabled, QSpinBox:disabled { color: #9aa1a9; background: #f7f7f8; }
*[ambiguous="true"] { border: 1px solid #c77700; background: #fff8e6; }
*[invalid="true"] { border: 1px solid #c62828; background: #fff5f5; }
*[defaulted="true"] { border: 1px dashed #c77700; }
QListView { background: white; border: 1px solid #d8dbe0; border-radius: 6px; padding: 2px;
            color: #1f2328; font-size: 13px; outline: 0; }
QListView::item { padding: 5px 8px; border-radius: 4px; }
QListView::item:selected { background: #e5f1fb; color: #1f2328; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9cdd3; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #a9aeb5; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9cdd3; border-radius: 3px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: #a9aeb5; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QCheckBox { font-size: 13px; color: #1f2328; }
QPushButton { background: #f2f3f5; border: 1px solid #d8dbe0; border-radius: 6px;
              padding: 6px 16px; color: #1f2328; }
QPushButton:hover { background: #e8eaed; }
QPushButton:disabled { color: #9aa1a9; background: #f7f7f8; }
QPushButton#primary { background: #0f6cbd; border-color: #0f6cbd; color: white; }
QPushButton#primary:hover { background: #115ea3; }
QPushButton#primary:disabled { background: #a9c9e8; border-color: #a9c9e8; color: white; }
QPushButton#close { border: none; background: transparent; padding: 2px 8px; color: #656d76; }
QPushButton#close:hover { background: #e8eaed; }
"""


class DropDown(QComboBox):
    """A combo box that shows its arrow: the style sheet above hides Qt's own one."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#424a53" if self.isEnabled() else "#b4b9bf"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 15, self.height() / 2
        p.drawPolyline([QPointF(x - 4.5, y - 2), QPointF(x, y + 2.5), QPointF(x + 4.5, y - 2)])
        p.end()


def make_app_icon() -> QIcon:
    """Draw a simple calendar icon (used until assets/icon.ico is supplied)."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(6, 10, 52, 48), 8, 8)
    p.setBrush(QColor("#0f6cbd"))
    p.drawRoundedRect(QRectF(6, 10, 52, 16), 8, 8)
    p.drawRect(QRectF(6, 18, 52, 8))
    p.setBrush(QColor("#9aa1a9"))
    for col in range(3):
        for row in range(2):
            p.drawRoundedRect(QRectF(14 + col * 13, 33 + row * 11, 8, 7), 2, 2)
    p.end()
    return QIcon(pix)


def color_icon(hex_color: str):
    """Small round swatch for color pickers (empty string = a hollow circle)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    if hex_color:
        p.setBrush(QColor(hex_color))
        p.setPen(Qt.NoPen)
    else:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#9aa0a6"), 1.5))
    p.drawEllipse(QRectF(2, 2, 12, 12))
    p.end()
    return QIcon(pix)
