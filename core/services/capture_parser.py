"""Windows selection parsing. Keep raw timeline candidates separate from desktop drafts."""
from __future__ import annotations

import datetime as dt

from core.models.calendar_event import CalendarEvent
from core.services.timeline_parser import parse_events


def parse_capture(text: str, now: dt.datetime, duration_minutes: int = 60,
                  warnings: list[str] | None = None) -> list[CalendarEvent]:
    """Read a selection before the controller applies its settings and validates the drafts."""
    return parse_events(text, now)

