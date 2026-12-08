"""One plain-text entry point for apps that are not written in Python (the Android app): text in, JSON out."""
from __future__ import annotations

import datetime as dt
import json
from typing import Optional

from core import config
from core.services.date_parser import now_in_timezone
from core.services.event_validator import apply_defaults, validate
from core.services.timeline_parser import parse_events


def parse(text: str, now_iso: Optional[str] = None, timezone: str = config.DEFAULT_TIMEZONE,
          duration_minutes: int = config.DEFAULT_DURATION_MINUTES,
          reminder_minutes: int = config.DEFAULT_REMINDER_MINUTES) -> str:
    """Return a JSON list of events: ``CalendarEvent.to_dict()`` plus ``validation``. Blank text gives ``[]``.

    ``now_iso`` fixes the reference time (tests); normally it is the current time in ``timezone``.
    """
    now = dt.datetime.fromisoformat(now_iso) if now_iso else now_in_timezone(timezone)
    result = []
    for event in parse_events(text, now)[:config.MAX_EVENTS_PER_CAPTURE]:
        apply_defaults(event, duration_minutes, reminder_minutes)
        check = validate(event, now.date())
        result.append({**event.to_dict(), "validation": {
            "is_valid": check.is_valid, "errors": check.errors, "warnings": check.warnings,
            "missing": check.missing_essential, "invalid_fields": sorted(check.invalid_fields)}})
    return json.dumps(result, ensure_ascii=False)
