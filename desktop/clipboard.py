"""Selected-text capture with clipboard preservation.

Flow: snapshot clipboard -> wait for hotkey keys to be released -> send Ctrl+C
-> wait for the clipboard sequence number to change (so stale data is never
read) -> read text -> restore the original clipboard.

The Win32 pieces sit behind small protocols so the logic is testable anywhere.
"""
from __future__ import annotations

import contextlib
import ctypes
import logging
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterator, Optional, Protocol

log = logging.getLogger(__name__)

CF_UNICODETEXT = 13
ClipboardSnapshot = dict  # clipboard format id -> bytes | str


class ClipboardError(Exception):
    """The clipboard could not be opened or accessed."""


class CaptureStatus(Enum):
    OK = "ok"
    NO_SELECTION = "no_selection"
    KEYS_HELD = "keys_held"
    CLIPBOARD_BUSY = "clipboard_busy"
    ERROR = "error"


@dataclass(frozen=True)
class CaptureResult:
    status: CaptureStatus
    text: str = ""
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status is CaptureStatus.OK


class ClipboardBackend(Protocol):
    def sequence_number(self) -> int: ...
    def snapshot(self) -> ClipboardSnapshot: ...
    def restore(self, snapshot: ClipboardSnapshot) -> None: ...
    def clear(self) -> None: ...
    def read_text(self) -> Optional[str]: ...


class KeySender(Protocol):
    def wait_for_modifiers_release(self) -> bool: ...
    def send_copy(self) -> None: ...


class SelectionCapturer:
    """Captures the current selection of the foreground application."""

    def __init__(
        self,
        backend: ClipboardBackend,
        keys: KeySender,
        *,
        copy_timeout: float = 0.8,
        read_timeout: float = 0.4,
        poll_interval: float = 0.02,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend = backend
        self._keys = keys
        self._copy_timeout = copy_timeout
        self._read_timeout = read_timeout
        self._poll = poll_interval
        self._sleep = sleep
        self._clock = clock

    def capture(self) -> CaptureResult:
        """Return the selected text; the original clipboard is always restored."""
        try:
            snapshot = self._backend.snapshot()
        except ClipboardError as exc:
            return CaptureResult(CaptureStatus.CLIPBOARD_BUSY, message=f"Clipboard unavailable: {exc}")

        seq_before = self._backend.sequence_number()
        if not self._keys.wait_for_modifiers_release():
            return CaptureResult(
                CaptureStatus.KEYS_HELD,
                message="Please release the shortcut keys and try again.",
            )
        try:
            self._keys.send_copy()
        except OSError as exc:
            return CaptureResult(CaptureStatus.ERROR, message=f"Could not send Ctrl+C: {exc}")

        if not self._wait_for_change(seq_before):
            # Clipboard untouched: nothing selected, or the app ignores Ctrl+C.
            return CaptureResult(
                CaptureStatus.NO_SELECTION,
                message="No text was copied. Select some text first (the app may not support Ctrl+C).",
            )
        try:
            text = self._read_text_with_retry()
        finally:
            self._restore(snapshot)

        text = (text or "").strip()
        if not text:
            return CaptureResult(CaptureStatus.NO_SELECTION, message="The copied content contained no text.")
        log.info("Captured selection (%d characters)", len(text))  # never log the text itself
        return CaptureResult(CaptureStatus.OK, text=text)

    def _wait_for_change(self, seq_before: int) -> bool:
        deadline = self._clock() + self._copy_timeout
        while True:
            if self._backend.sequence_number() != seq_before:
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(self._poll)

    def _read_text_with_retry(self) -> Optional[str]:
        # Some apps clear and then fill the clipboard, so allow a short settle period.
        deadline = self._clock() + self._read_timeout
        while True:
            try:
                text = self._backend.read_text()
                if text:
                    return text
            except ClipboardError:
                pass
            if self._clock() >= deadline:
                return None
            self._sleep(self._poll)

    def _restore(self, snapshot: ClipboardSnapshot) -> None:
        try:
            if snapshot:
                self._backend.restore(snapshot)
            else:
                self._backend.clear()
        except ClipboardError as exc:
            log.warning("Failed to restore original clipboard: %s", exc)


# --------------------------------------------------------------------------
# Win32 implementations
# --------------------------------------------------------------------------

# GDI-handle formats can't be copied as raw bytes; their DIB/DIBV5 siblings are kept.
_SKIP_FORMATS = {2, 3, 9, 14, 0x80, 0x81, 0x82, 0x83, 0x8E}


class Win32ClipboardBackend:
    """Clipboard access through pywin32."""

    def __init__(self) -> None:
        import pywintypes
        import win32clipboard

        self._cb = win32clipboard
        self._err = pywintypes.error

    def sequence_number(self) -> int:
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())

    @contextlib.contextmanager
    def _open(self, retries: int = 15, delay: float = 0.02) -> Iterator[None]:
        for _ in range(retries):
            try:
                self._cb.OpenClipboard()
                break
            except self._err:
                time.sleep(delay)
        else:
            raise ClipboardError("clipboard is locked by another process")
        try:
            yield
        finally:
            self._cb.CloseClipboard()

    def snapshot(self) -> ClipboardSnapshot:
        snap: ClipboardSnapshot = {}
        with self._open():
            fmt = 0
            while True:
                fmt = self._cb.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                if fmt in _SKIP_FORMATS or 0x300 <= fmt <= 0x3FF:
                    continue
                try:
                    data = self._cb.GetClipboardData(fmt)
                except self._err:
                    continue
                if isinstance(data, (bytes, str)):  # e.g. CF_HDROP (file list) is skipped
                    snap[fmt] = data
        return snap

    def restore(self, snapshot: ClipboardSnapshot) -> None:
        with self._open():
            self._cb.EmptyClipboard()
            for fmt, data in snapshot.items():
                try:
                    self._cb.SetClipboardData(fmt, data)
                except self._err as exc:
                    log.debug("Could not restore clipboard format %s: %s", fmt, exc)

    def clear(self) -> None:
        with self._open():
            self._cb.EmptyClipboard()

    def read_text(self) -> Optional[str]:
        with self._open():
            if self._cb.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return self._cb.GetClipboardData(CF_UNICODETEXT)
        return None


# SendInput structures (pointer-size correct on 32/64-bit)
_ULONG_PTR = ctypes.c_size_t
_DWORD, _WORD, _LONG = ctypes.c_uint32, ctypes.c_uint16, ctypes.c_int32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", _LONG), ("dy", _LONG), ("mouseData", _DWORD),
                ("dwFlags", _DWORD), ("time", _DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", _WORD), ("wScan", _WORD), ("dwFlags", _DWORD),
                ("time", _DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", _DWORD), ("wParamL", _WORD), ("wParamH", _WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", _DWORD), ("u", _INPUTUNION)]


_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_VK_CONTROL, _VK_C = 0x11, 0x43
_WATCHED_KEYS = (0x10, 0x11, 0x12, 0x20, 0x5B, 0x5C)  # Shift, Ctrl, Alt, Space, LWin, RWin


class Win32KeySender:
    """Sends Ctrl+C with SendInput after the user releases the hotkey."""

    def __init__(self, release_timeout: float = 1.5, poll_interval: float = 0.01) -> None:
        self._timeout = release_timeout
        self._poll = poll_interval

    def wait_for_modifiers_release(self) -> bool:
        """Block until the physical hotkey keys are up.

        If Shift were still held, the target app would receive Ctrl+Shift+C
        (e.g. DevTools in Chrome) instead of a plain copy.
        """
        user32 = ctypes.windll.user32
        deadline = time.monotonic() + self._timeout
        while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _WATCHED_KEYS):
            if time.monotonic() >= deadline:
                return False
            time.sleep(self._poll)
        return True

    @staticmethod
    def _key(vk: int, up: bool) -> _INPUT:
        item = _INPUT(type=_INPUT_KEYBOARD)
        item.ki = _KEYBDINPUT(vk, 0, _KEYEVENTF_KEYUP if up else 0, 0, 0)
        return item

    def send_copy(self) -> None:
        events = (_INPUT * 4)(
            self._key(_VK_CONTROL, False), self._key(_VK_C, False),
            self._key(_VK_C, True), self._key(_VK_CONTROL, True),
        )
        sent = ctypes.windll.user32.SendInput(4, events, ctypes.sizeof(_INPUT))
        if sent != 4:
            raise OSError(f"SendInput delivered {sent}/4 events (blocked by a higher-privilege window?)")
