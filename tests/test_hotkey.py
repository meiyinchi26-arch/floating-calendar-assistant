import pytest

pytest.importorskip("PySide6")
from desktop.hotkey import HotkeyError, MOD_CONTROL, MOD_SHIFT, parse_hotkey  # noqa: E402


def test_parse_default_hotkey():
    spec = parse_hotkey("Ctrl+Shift+Space")
    assert spec.modifiers == MOD_CONTROL | MOD_SHIFT and spec.vk == 0x20


def test_parse_letter_and_function_keys():
    assert parse_hotkey("ctrl+alt+k").vk == ord("K")
    assert parse_hotkey("Ctrl+F5").vk == 0x74


@pytest.mark.parametrize("bad", ["Space", "Ctrl+", "Foo+Space", "Ctrl+Shift+Banana"])
def test_parse_rejects_invalid(bad):
    with pytest.raises(HotkeyError):
        parse_hotkey(bad)
