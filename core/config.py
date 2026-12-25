"""Constants shared by every platform."""
from __future__ import annotations

APP_VERSION = "1.2.1"  # of the Windows and the Android app; a release is the git tag "v" + this (see docs/RELEASE.md)

DEFAULT_TIMEZONE = "Asia/Taipei"
COMMON_TIMEZONES = ("Asia/Taipei", "Asia/Tokyo", "Asia/Hong_Kong", "Asia/Singapore", "UTC",
                    "Europe/London", "Europe/Berlin", "America/New_York", "America/Los_Angeles")
DEFAULT_DURATION_MINUTES = 60
DEFAULT_REMINDER_MINUTES = 10
# Minimum scopes: read, create and move events (+ guests), and list calendars for the picker. Nothing else.
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
)
MAX_EVENTS_PER_CAPTURE = 30  # one pasted message never creates more than this many events
MAX_SELECTION_CHARS = 4000  # longer selections are truncated before parsing
