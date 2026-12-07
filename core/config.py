"""Constants shared by every platform."""
from __future__ import annotations

DEFAULT_TIMEZONE = "Asia/Taipei"
DEFAULT_DURATION_MINUTES = 60
DEFAULT_REMINDER_MINUTES = 10
# Minimum scopes: create events (+ guests) and list calendars for the picker. Nothing else.
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
)
MAX_EVENTS_PER_CAPTURE = 30  # one pasted message never creates more than this many events
MAX_SELECTION_CHARS = 4000  # longer selections are truncated before parsing
