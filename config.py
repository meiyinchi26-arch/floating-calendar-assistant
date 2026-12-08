"""Constants and paths of the Windows app. Values shared with other platforms live in core/config.py."""
from __future__ import annotations

import os
from pathlib import Path

from core.config import (  # noqa: F401 - re-exported, so desktop code needs only this module
    APP_VERSION, COMMON_TIMEZONES, DEFAULT_DURATION_MINUTES, DEFAULT_REMINDER_MINUTES, DEFAULT_TIMEZONE, GOOGLE_SCOPES,
    MAX_EVENTS_PER_CAPTURE, MAX_SELECTION_CHARS,
)

APP_NAME = "Floating Calendar Assistant"
APP_ID = "FloatingCalendarAssistant"
DEFAULT_HOTKEY = "Ctrl+Shift+Space"
CLIENT_SECRET_FILENAME = "credentials.json"   # the OAuth desktop client file, placed in app_data_dir()
OAUTH_TIMEOUT_SECONDS = 180


def app_folder() -> Path:
    """The folder of the program itself: next to the .exe when built, the project folder when run from source."""
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def client_secret_candidates() -> list[Path]:
    """Where credentials.json is looked for, in order: the user's data folder, then the program folder."""
    return [app_data_dir() / CLIENT_SECRET_FILENAME, app_folder() / CLIENT_SECRET_FILENAME]


def app_folder() -> Path:
    """The folder of the program itself: next to the .exe when built, the project folder when run from source."""
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def client_secret_candidates() -> list[Path]:
    """Where credentials.json is looked for, in order: the user's data folder, then the program folder."""
    return [app_data_dir() / CLIENT_SECRET_FILENAME, app_folder() / CLIENT_SECRET_FILENAME]


def app_data_dir() -> Path:
    """Return (and create) the per-user data directory under %APPDATA%."""
    base = os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path
