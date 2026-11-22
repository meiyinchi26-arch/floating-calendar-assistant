"""Global hotkey registration via the Win32 RegisterHotKey API."""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
MOD_NOREPEAT = 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODIFIERS = {
    "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
    "shift": MOD_SHIFT, "alt": MOD_ALT, "win": MOD_WIN, "meta": MOD_WIN,
}
_NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B}


class HotkeyError(Exception):
    """Invalid hotkey definition."""


class HotkeyRegistrationError(HotkeyError):
    """The OS refused the registration (e.g. conflict with another app)."""


@dataclass(frozen=True)
class HotkeySpec:
    modifiers: int
    vk: int


def parse_hotkey(text: str) -> HotkeySpec:
    """Parse e.g. 'Ctrl+Shift+Space' into Win32 modifier flags and a virtual key."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if len(parts) < 2:
        raise HotkeyError(f"Hotkey needs at least one modifier and a key: {text!r}")
    *mods, key = parts
    modifiers = 0
    for mod in mods:
        if mod not in _MODIFIERS:
            raise HotkeyError(f"Unknown modifier {mod!r} in {text!r}")
        modifiers |= _MODIFIERS[mod]
    if key in _NAMED_KEYS:
        vk = _NAMED_KEYS[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise HotkeyError(f"Unsupported key {key!r} in {text!r}")
    return HotkeySpec(modifiers, vk)


class _HotkeyFilter(QAbstractNativeEventFilter):
    """Receives WM_HOTKEY messages from the Qt event loop."""

    def __init__(self, hotkey_id: int, callback: Callable[[], None]) -> None:
        super().__init__()
        self._id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (Qt API)
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self._id:
                self._callback()
                return True, 0
        return False, 0


class HotkeyManager(QObject):
    """Registers one global hotkey and emits ``triggered`` when pressed."""

    triggered = Signal()

    def __init__(self, parent: QObject | None = None, hotkey_id: int = 0xCA1) -> None:
        super().__init__(parent)
        self._id = hotkey_id
        self._filter: _HotkeyFilter | None = None
        self._registered = False

    def register(self, hotkey: str) -> None:
        """Register the hotkey; raises HotkeyRegistrationError on failure."""
        if self._registered:
            self.unregister()
        spec = parse_hotkey(hotkey)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        ok = user32.RegisterHotKey(None, self._id, spec.modifiers | MOD_NOREPEAT, spec.vk)
        if not ok:
            code = ctypes.get_last_error()
            if code == ERROR_HOTKEY_ALREADY_REGISTERED:
                raise HotkeyRegistrationError(
                    f"{hotkey} is already used by another application."
                )
            raise HotkeyRegistrationError(f"RegisterHotKey failed (error {code}).")
        self._filter = _HotkeyFilter(self._id, self.triggered.emit)
        QCoreApplication.instance().installNativeEventFilter(self._filter)
        self._registered = True
        log.info("Registered global hotkey %s", hotkey)

    def unregister(self) -> None:
        """Release the hotkey (safe to call repeatedly)."""
        if not self._registered:
            return
        ctypes.WinDLL("user32", use_last_error=True).UnregisterHotKey(None, self._id)
        app = QCoreApplication.instance()
        if app is not None and self._filter is not None:
            app.removeNativeEventFilter(self._filter)
        self._filter = None
        self._registered = False
        log.info("Unregistered global hotkey")
