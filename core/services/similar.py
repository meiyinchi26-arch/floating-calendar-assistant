"""Events already in the user's calendars that a draft may be a new time for: the same name on another day or time.

Only a suggestion: a weekly meeting has the same name every week, so the user decides. Read-only; the change itself is
made by ``CalendarService.update_event``.
"""
from __future__ import annotations

import datetime as dt
import difflib
import logging
import re
from dataclasses import dataclass
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from core.models.calendar_event import CalendarEvent
from core.services import lexicon
from core.services.conflicts import MAX_CALENDARS, MAX_EVENTS_PER_CALENDAR, Clash, read_item, span
from core.services.reschedule import clean_name
from core.services.text_preprocessor import normalize

log = logging.getLogger(__name__)

DAYS_AROUND = 31             # how far from the new day the old one is looked for
MAX_MATCHES = 3              # shown per draft
_SIMILAR = 0.85
_FIELDS = ("nextPageToken,items(id,etag,status,summary,start,end,eventType,recurringEventId,"
           "organizer(self),attendees(self,responseStatus,resource))")
_NOTICE = re.compile(r"(?:開會)?(?:通知[單書]?|公告|通告|邀請函?|提醒)$")
_NUMBER = re.compile(r"\d+|[一二三四五六七八九十]+(?=[次屆期場回季週月])")
_ZH_DIGITS = str.maketrans("一二三四五六七八九", "123456789")


@dataclass(frozen=True)
class Match:
    """An event the draft may replace the time of."""
    event_id: str
    calendar_id: str
    etag: str                 # of the event as it was read: it is changed only if it is still the same
    event: Clash              # its title, time and calendar name
    guests: int = 0           # people invited, without the user
    recurring: bool = False   # one occurrence of a series; only that one would be changed
    editable: bool = True     # the user organizes it

    @property
    def id(self) -> tuple[str, str]:
        return self.calendar_id, self.event_id

    @property
    def minutes(self) -> Optional[int]:
        """Its length; None for an all-day event."""
        return None if self.event.all_day else int((self.event.end - self.event.start).total_seconds() // 60)


def _plain(title: str) -> str:
    """The name without brackets, spaces, punctuation and words such as "通知" or "改期"."""
    name = re.sub(r"[\W_]+", " ", normalize(title).lower()).strip()
    name = clean_name(_NOTICE.sub("", name).strip(), notice=True)
    return name.replace(" ", "")


def _numbers(name: str) -> list[str]:
    return [n.translate(_ZH_DIGITS) for n in _NUMBER.findall(name)]


def likeness(a: str, b: str) -> float:
    """0 (different names) to 1 (the same)."""
    a, b = _plain(a), _plain(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if any(name in lexicon.EVENT_KEYWORDS_ZH or lexicon.EN_KEYWORD_RE.fullmatch(name) for name in (a, b)):
        return 0.0                                       # "會議" alone says nothing about another meeting
    numbers = _numbers(a), _numbers(b)
    if all(numbers) and numbers[0] != numbers[1]:
        return 0.0                                       # "第3次系務會議" and "第4次系務會議"
    short, long_ = sorted((a, b), key=len)
    if len(short) < 4:
        return 0.0
    if short in long_ and len(short) * 2 >= len(long_):
        return 0.9
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return ratio if ratio >= _SIMILAR else 0.0


def _read(item: dict, calendar_id: str, calendar: str, tz: dt.tzinfo) -> Optional[Match]:
    event = read_item(item, calendar, tz)
    if event is None or not item.get("id") or item.get("eventType", "default") != "default":
        return None
    guests = [a for a in item.get("attendees", []) if not a.get("self") and not a.get("resource")]
    return Match(item["id"], calendar_id, item.get("etag", ""), event, len(guests), bool(item.get("recurringEventId")),
                 bool((item.get("organizer") or {}).get("self")))


def _was_at(match: Match, moved_from, tz: dt.tzinfo) -> bool:
    """The event is at the old time the notice names."""
    if not moved_from:
        return False
    start = match.event.start.astimezone(tz)
    day, clock = moved_from
    return (day is None or start.date() == day) and (clock is None or match.event.all_day or start.time() == clock)


def window(event: CalendarEvent, now: dt.datetime) -> Optional[tuple[dt.datetime, dt.datetime]]:
    """Where to look: around the new day, from now on; earlier only if the notice names an old day that is over."""
    if event.date is None or not _plain(event.title):
        return None
    tz, around = now.tzinfo, dt.timedelta(days=DAYS_AROUND)
    day = dt.datetime.combine(event.date, dt.time(), tz)
    low, high = max(now, day - around), day + around + dt.timedelta(days=1)
    if event.moved_from and event.moved_from[0]:
        old = dt.datetime.combine(event.moved_from[0], dt.time(), tz)
        low, high = min(low, old), max(high, old + dt.timedelta(days=1))
    return (low, high) if low < high else None


def choose(event: CalendarEvent, found: Iterable[Match], tz: dt.tzinfo, now: dt.datetime) -> list[Match]:
    """The best matches for one draft: the one at the old time named first, then the likest and nearest."""
    looked_at, new = window(event, now), span(event, tz)
    if looked_at is None:
        return []
    day = dt.datetime.combine(event.date, event.start_time or dt.time(), tz)
    ranked = []
    for match in found:
        like, old = likeness(event.title, match.event.title), match.event
        if not like or old.end <= looked_at[0] or old.start >= looked_at[1]:
            continue
        named = _was_at(match, event.moved_from, tz)
        if old.end <= now and not named:
            continue
        if new and (old.start, old.all_day) == (new[0], event.is_all_day) and (
                old.end == new[1] or "end_time" in event.defaulted_fields or event.end_time is None and not event.is_all_day):
            continue                                     # already at the new time: nothing to move
        ranked.append(((not named, -like, abs(old.start - day)), match))
    ranked.sort(key=lambda r: r[0])
    out, series = [], set()
    for _, match in ranked:
        if match.recurring:                              # of a series only the best occurrence
            key = (match.calendar_id, _plain(match.event.title))
            if key in series:
                continue
            series.add(key)
        out.append(match)
    return out[:MAX_MATCHES]


def find(service, drafts: list[tuple[int, CalendarEvent]], timezone: str, now: Optional[dt.datetime] = None) -> dict[int, list[Match]]:
    """Draft key -> events it may be a new time for. ``service`` is a CalendarService.

    Only calendars the user can write to are read. Raises CalendarError if the list of calendars cannot be read.
    """
    tz = ZoneInfo(timezone)
    now = (now or dt.datetime.now(tz)).astimezone(tz)
    windows = [w for _, event in drafts if (w := window(event, now))]
    if not windows:
        return {}
    low, high = min(w[0] for w in windows), max(w[1] for w in windows)
    found: list[Match] = []
    for calendar in service.list_calendars()[:MAX_CALENDARS]:
        try:
            items = service.events_between(calendar.id, low, high, _FIELDS, MAX_EVENTS_PER_CALENDAR)
        except Exception as exc:  # noqa: BLE001 - one unreadable calendar must not hide the others
            log.info("Could not read calendar for similar events (%s)", type(exc).__name__)
            continue
        found += [m for item in items if (m := _read(item, calendar.id, calendar.name, tz))]
    return {key: matches for key, event in drafts if (matches := choose(event, found, tz, now))}
