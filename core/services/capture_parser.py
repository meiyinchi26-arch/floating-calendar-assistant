"""Turn raw timeline candidates into drafts for a Windows selection."""
from __future__ import annotations

import datetime as dt
import logging

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import timeline_parser

log = logging.getLogger(__name__)


def parse_capture(text: str, now: dt.datetime, duration_minutes: int = 60,
                  warnings: list[str] | None = None) -> list[CalendarEvent]:
    """Read a selection before the controller applies its settings and validates the drafts.

    An unattached boundary is a selection warning even when there are no events to carry it.
    Raw timeline users can still inspect the original unmatched candidates.
    """
    notices = []
    lines = []
    for line in text[:config.MAX_SELECTION_CHARS].splitlines():
        if timeline_parser.is_end_marker(line):
            notices.append("An end marker without a time was skipped.")
        else:
            lines.append(line)

    drafts = []
    for event in timeline_parser.parse_events("\n".join(lines), now):
        # A matched boundary has already been absorbed by its start.
        if timeline_parser.is_end_marker(event.title):
            at = event.start_time.strftime(" at %H:%M") if event.start_time else ""
            notices.append(f"End marker{at} has no matching start. No event was added for it.")
        else:
            drafts.append(event)

    if notices:
        if warnings is not None:
            warnings.extend(notices)
        if drafts:
            drafts[0].warnings.extend(notices)
        else:
            log.warning("Selection contains unmatched end markers only.")
    return drafts

