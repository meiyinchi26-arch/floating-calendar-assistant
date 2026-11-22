"""User preferences persisted as JSON (%APPDATA%/FloatingCalendarAssistant/settings.json)."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import config

log = logging.getLogger(__name__)


def settings_path() -> Path:
    return config.app_data_dir() / "settings.json"


@dataclass
class Settings:
    hotkey: str = config.DEFAULT_HOTKEY
    timezone: str = config.DEFAULT_TIMEZONE
    default_duration_minutes: int = config.DEFAULT_DURATION_MINUTES
    reminder_minutes: int = config.DEFAULT_REMINDER_MINUTES
    calendar_id: str = "primary"   # last calendar chosen in the picker
    default_color_id: str = ""    # Google event colorId; "" = calendar default
    suggest_guests_from_calendar: bool = True   # read guests of recent events to improve suggestions

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        """Load settings, falling back to defaults on any problem."""
        path = path or settings_path()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Could not read settings (%s); using defaults", exc)
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: Path | None = None) -> None:
        path = path or settings_path()
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


MIN_DURATION, MAX_DURATION = 5, 24 * 60
MAX_REMINDER = 40320   # Google Calendar's limit (4 weeks)


def validate_settings(hotkey: str, timezone: str, duration: int, reminder: int) -> dict[str, str]:
    """Return {field: message} for every invalid value (empty dict = all good)."""
    from zoneinfo import ZoneInfo

    errors: dict[str, str] = {}
    try:
        from desktop.hotkey import HotkeyError, parse_hotkey
        parse_hotkey(hotkey)
    except HotkeyError as exc:
        errors["hotkey"] = str(exc)
    try:
        ZoneInfo(timezone.strip())
    except Exception:  # noqa: BLE001 - ZoneInfoNotFoundError, ValueError, OSError
        errors["timezone"] = f"Unknown time zone {timezone!r} (example: Asia/Taipei)."
    if not MIN_DURATION <= duration <= MAX_DURATION:
        errors["duration"] = f"Duration must be {MIN_DURATION}-{MAX_DURATION} minutes."
    if not 0 <= reminder <= MAX_REMINDER:
        errors["reminder"] = f"Reminder must be 0-{MAX_REMINDER} minutes."
    return errors
