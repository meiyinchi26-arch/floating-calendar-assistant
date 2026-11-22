"""Logic tests for selection capture (run anywhere; Win32 is faked)."""
from __future__ import annotations

from desktop.clipboard import CaptureStatus, ClipboardError, SelectionCapturer

CF_TEXT = 13


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeBackend:
    def __init__(self, contents=None, fail_snapshot=False) -> None:
        self.contents = dict(contents or {})
        self.seq = 1
        self.fail_snapshot = fail_snapshot

    def sequence_number(self) -> int:
        return self.seq

    def snapshot(self):
        if self.fail_snapshot:
            raise ClipboardError("locked")
        return dict(self.contents)

    def restore(self, snapshot) -> None:
        self.contents = dict(snapshot)
        self.seq += 1

    def clear(self) -> None:
        self.contents = {}
        self.seq += 1

    def read_text(self):
        return self.contents.get(CF_TEXT)

    def app_copies(self, text: str) -> None:
        self.contents = {CF_TEXT: text}
        self.seq += 1


class FakeKeys:
    def __init__(self, backend: FakeBackend, selection, released: bool = True) -> None:
        self.backend, self.selection, self.released, self.sent = backend, selection, released, 0

    def wait_for_modifiers_release(self) -> bool:
        return self.released

    def send_copy(self) -> None:
        self.sent += 1
        if self.selection is not None:
            self.backend.app_copies(self.selection)


def make(backend, keys):
    clock = FakeClock()
    return SelectionCapturer(backend, keys, sleep=clock.sleep, clock=clock.time)


def test_returns_selection_and_restores_original_clipboard():
    backend = FakeBackend({CF_TEXT: "my original", 49999: b"\x01\x02"})
    result = make(backend, FakeKeys(backend, "  Meet WSP Nov 20 3PM  ")).capture()
    assert result.ok and result.text == "Meet WSP Nov 20 3PM"
    assert backend.contents == {CF_TEXT: "my original", 49999: b"\x01\x02"}


def test_empty_original_clipboard_is_cleared_afterwards():
    backend = FakeBackend()
    result = make(backend, FakeKeys(backend, "hello")).capture()
    assert result.ok and backend.contents == {}


def test_no_selection_leaves_clipboard_untouched():
    backend = FakeBackend({CF_TEXT: "keep me"})
    seq = backend.seq
    result = make(backend, FakeKeys(backend, None)).capture()
    assert result.status is CaptureStatus.NO_SELECTION
    assert backend.contents == {CF_TEXT: "keep me"} and backend.seq == seq


def test_stale_clipboard_text_is_never_returned():
    backend = FakeBackend({CF_TEXT: "stale text"})
    result = make(backend, FakeKeys(backend, None)).capture()
    assert result.text == "" and not result.ok


def test_keys_still_held_aborts_without_sending_copy():
    backend = FakeBackend({CF_TEXT: "x"})
    keys = FakeKeys(backend, "sel", released=False)
    result = make(backend, keys).capture()
    assert result.status is CaptureStatus.KEYS_HELD and keys.sent == 0


def test_whitespace_only_selection_is_rejected_and_clipboard_restored():
    backend = FakeBackend({CF_TEXT: "orig"})
    result = make(backend, FakeKeys(backend, "   \n ")).capture()
    assert result.status is CaptureStatus.NO_SELECTION
    assert backend.contents == {CF_TEXT: "orig"}


def test_locked_clipboard_reports_busy():
    backend = FakeBackend(fail_snapshot=True)
    result = make(backend, FakeKeys(backend, "x")).capture()
    assert result.status is CaptureStatus.CLIPBOARD_BUSY
