"""Windows settings: the shared preferences plus the hotkey (%APPDATA%/FloatingCalendarAssistant/settings.json)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import config
from core.storage import settings as shared


def settings_path() -> Path:
    return config.app_data_dir() / "settings.json"


@dataclass
class Settings(shared.Settings):
    hotkey: str = config.DEFAULT_HOTKEY
    accounts: list[str] = field(default_factory=list)           # addresses only; see auth/accounts.py
    account: str = ""                                          # the one used last
    calendar_ids: dict[str, str] = field(default_factory=dict)   # the last calendar of each account

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        return super().load(path or settings_path())

    def save(self, path: Path | None = None) -> None:
        super().save(path or settings_path())


def validate_settings(hotkey: str, timezone: str, duration: int, reminder: int) -> dict[str, str]:
    """Return {field: message} for every invalid value (empty dict = all good)."""
    from desktop.hotkey import HotkeyError, parse_hotkey

    errors: dict[str, str] = {}
    try:
        parse_hotkey(hotkey)
    except HotkeyError as exc:
        errors["hotkey"] = str(exc)
    return {**errors, **shared.validate_settings(timezone, duration, reminder)}
