"""Application-wide constants and paths."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Floating Calendar Assistant"
APP_ID = "FloatingCalendarAssistant"
DEFAULT_HOTKEY = "Ctrl+Shift+Space"
DEFAULT_TIMEZONE = "Asia/Taipei"
DEFAULT_DURATION_MINUTES = 60
DEFAULT_REMINDER_MINUTES = 10
# Minimum scopes: create events (+ guests) and list calendars for the picker. Nothing else.
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
)
CLIENT_SECRET_FILENAME = "credentials.json"   # the OAuth desktop client file, placed in app_data_dir()
OAUTH_TIMEOUT_SECONDS = 180
MAX_EVENTS_PER_CAPTURE = 30  # one pasted message never creates more than this many events
MAX_SELECTION_CHARS = 4000  # longer selections are truncated before parsing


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
