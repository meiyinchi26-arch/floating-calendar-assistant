"""Events already in the user's calendars that overlap the drafts. Read-only: nothing is changed in Google.

Every overlapping event counts, whether it is shown as busy or as free in Google Calendar. Not counted: cancelled
events, invitations the user has declined and "working location" entries (they say where one works, not what).
Other drafts read from the same text count too, so that two new events that clash are pointed out as well.
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from core.models.calendar_event import CalendarEvent

log = logging.getLogger(__name__)

MAX_CALENDARS = 25           # read at most this many calendars per check
MAX_EVENTS_PER_CALENDAR = 500
_FIELDS = "nextPageToken,items(id,status,summary,start,end,eventType,attendees(self,responseStatus))"

Span = tuple[dt.datetime, dt.datetime]


@dataclass(frozen=True)
class Clash:
    """Something that overlaps a draft: an event in a calendar, or another draft (``calendar`` is then "")."""
    title: str
    start: dt.datetime        # aware; for an all-day event the start of its first day
    end: dt.datetime          # exclusive
    all_day: bool = False
    calendar: str = ""
    event_id: str = field(default="", compare=False)

    @property
    def same_text(self) -> bool:
        return not self.calendar

    def when(self, tz: dt.tzinfo) -> str:
        """Short and language-neutral: "12/20 14:00–15:00", "12/20 22:00 – 12/21 02:00", "12/20" or "12/20–12/22"."""
        start, end = self.start.astimezone(tz), self.end.astimezone(tz)
        if self.all_day:
            last = (end - dt.timedelta(days=1)).date()
            return _md(start.date()) + ("" if last <= start.date() else "–" + _md(last))
        if start.date() == end.date():
            return f"{_md(start.date())} {start:%H:%M}–{end:%H:%M}"
        return f"{_md(start.date())} {start:%H:%M} – {_md(end.date())} {end:%H:%M}"

    def to_dict(self, tz: dt.tzinfo) -> dict:
        return {"title": self.title, "calendar": self.calendar, "same_text": self.same_text,
                "all_day": self.all_day, "when": self.when(tz),
                "start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass
class Report:
    clashes: dict[int, list[Clash]] = field(default_factory=dict)   # draft key -> what overlaps it, earliest first
    unchecked: list[str] = field(default_factory=list)              # calendars that could not be read


def _md(day: dt.date) -> str:
    return f"{day.month}/{day.day}"


def span(event: CalendarEvent, tz: dt.tzinfo, default_minutes: int = 60) -> Optional[Span]:
    """When the draft takes place, or None while it has no date (or no start time and is not all-day)."""
    if event.date is None:
        return None
    if event.is_all_day:
        start = dt.datetime.combine(event.date, dt.time(), tz)
        return start, dt.datetime.combine(event.last_date + dt.timedelta(days=1), dt.time(), tz)
    if event.start_time is None:
        return None
    start = dt.datetime.combine(event.date, event.start_time, tz)
    end = dt.datetime.combine(event.last_date, event.end_time, tz) if event.end_time else \
        start + dt.timedelta(minutes=default_minutes)
    return (start, end) if end > start else None


def _overlap(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _moment(value: dict, tz: dt.tzinfo) -> tuple[Optional[dt.datetime], bool]:
    """Google's start or end: ``{"dateTime": ...}`` or, for all-day events, ``{"date": ...}``."""
    try:
        if value.get("dateTime"):
            moment = dt.datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
            return (moment if moment.tzinfo else moment.replace(tzinfo=tz)), False
        if value.get("date"):
            return dt.datetime.combine(dt.date.fromisoformat(value["date"]), dt.time(), tz), True
    except ValueError:
        pass
    return None, False


def read_item(item: dict, calendar: str, tz: dt.tzinfo) -> Optional[Clash]:
    """One events.list item, or None if it does not count (see the module text) or cannot be read."""
    if item.get("status") == "cancelled" or item.get("eventType") == "workingLocation":
        return None
    if any(a.get("self") and a.get("responseStatus") == "declined" for a in item.get("attendees", [])):
        return None
    start, all_day = _moment(item.get("start") or {}, tz)
    end, _ = _moment(item.get("end") or {}, tz)
    if start is None or end is None or end <= start:
        return None
    return Clash((item.get("summary") or "").strip(), start, end, all_day, calendar, item.get("id", ""))


def find(drafts: Iterable[tuple[int, CalendarEvent]], existing: Iterable[Clash], tz: dt.tzinfo,
         default_minutes: int = 60) -> dict[int, list[Clash]]:
    """What overlaps each draft: the ``existing`` events and the other drafts. Drafts without a time are left out."""
    timed = [(key, event, s) for key, event in drafts if (s := span(event, tz, default_minutes))]
    existing = list(existing)
    found: dict[int, list[Clash]] = {}
    for key, event, s in timed:
        hits = [c for c in existing if _overlap(s, (c.start, c.end))]
        hits += [Clash(other.title.strip(), o[0], o[1], other.is_all_day)
                 for k, other, o in timed if k != key and _overlap(s, o)]
        if hits:
            found[key] = sorted(hits, key=lambda c: (c.start, c.end, c.title))
    return found


def window(drafts: Iterable[tuple[int, CalendarEvent]], tz: dt.tzinfo, default_minutes: int = 60) -> Optional[Span]:
    spans = [s for _, event in drafts if (s := span(event, tz, default_minutes))]
    return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None


def check(service, drafts: list[tuple[int, CalendarEvent]], timezone: str, default_minutes: int = 60) -> Report:
    """Read every calendar the user can see over the time the drafts take, and say what overlaps.

    ``service`` is a CalendarService. Raises CalendarAuthError if the sign-in was rejected and CalendarError if the
    list of calendars cannot be read; a calendar whose events cannot be read is only named in ``unchecked``.
    """
    tz = ZoneInfo(timezone)
    report = Report()
    span_all = window(drafts, tz, default_minutes)
    if span_all is None:
        return report
    existing: list[Clash] = []
    calendars = service.list_calendars(min_access_role="reader")
    for calendar in calendars[:MAX_CALENDARS]:
        try:
            items = service.events_between(calendar.id, span_all[0], span_all[1], _FIELDS, MAX_EVENTS_PER_CALENDAR)
        except Exception as exc:  # noqa: BLE001 - one unreadable calendar must not hide the others
            log.info("Could not read calendar for conflicts (%s)", type(exc).__name__)
            report.unchecked.append(calendar.name)
            continue
        existing += [c for item in items if (c := read_item(item, calendar.name, tz))]
    report.unchecked += [c.name for c in calendars[MAX_CALENDARS:]]
    report.clashes = find(drafts, existing, tz, default_minutes)
    return report
