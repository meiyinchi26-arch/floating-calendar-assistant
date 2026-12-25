"""Offline reader for complete VEVENT blocks copied from an invitation."""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from core.models.calendar_event import CalendarEvent
from core.services import event_parser, form_parser


def _stamp(params: str, value: str, zone: Optional[dt.tzinfo]) -> tuple[dt.date, Optional[dt.time]]:
    """Project a UTC stamp into the supplied reference zone, never the host default."""
    if params == "VALUE=DATE" and re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value, "%Y%m%d").date(), None
    utc = value.endswith("Z")
    if utc:
        if zone is None or "TZID=" in params:
            raise ValueError("Missing or conflicting time zone")
        value = value[:-1]
    if (not set(params.split(";")) <= {"", "TZID=ASIA/TAIPEI", "VALUE=DATE-TIME"}
            or not re.fullmatch(r"\d{8}T\d{4}00", value)):
        raise ValueError("Unsupported calendar time")
    stamp = dt.datetime.strptime(value, "%Y%m%dT%H%M%S")
    if utc:
        stamp = stamp.replace(tzinfo=dt.timezone.utc).astimezone(zone)
    return stamp.date(), stamp.time()


_DURATION = re.compile(
    r"\+?P(?:(?P<weeks>\d{1,6})W|(?:(?P<days>\d{1,7})D)?"
    r"(?:T(?=\d)(?:(?P<hours>\d{1,8})H)?(?:(?P<minutes>\d{1,9})M)?(?:0+S)?)?)")


def _length(value: str, all_day: bool) -> dt.timedelta:
    """Accept only positive whole-minute lengths, or whole days for date-only events."""
    match = _DURATION.fullmatch(value)
    if not match or (all_day and "T" in value):
        raise ValueError("Unsupported calendar duration")
    duration = dt.timedelta(**{unit: int(n) for unit, n in match.groupdict().items() if n})
    if not duration:
        raise ValueError("Empty event duration")
    return duration


def _unescape(text: str) -> str:
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], text)


def _attendee(line: str) -> Optional[tuple[str, str]]:
    """Read parameters outside quoted names, including names with ':' or ';'."""
    quoted = False
    start = 0
    params = set()
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif not quoted and char in ";:":
            name, _, value = line[start:i].partition("=")
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            params.add((name.upper(), value.upper()))
            start = i + 1
            if char == ":":
                break
    else:
        return None
    uri = line[start:].strip()
    if not uri.lower().startswith("mailto:"):
        return None
    # Room and resource addresses must never become human invitees.
    excluded = {("CUTYPE", "ROOM"), ("CUTYPE", "RESOURCE"),
                ("ROLE", "NON-PARTICIPANT"), ("PARTSTAT", "DECLINED")}
    return ("absent" if params & excluded else "guests", uri[7:].partition("?")[0])


def _event(lines: list[str], zone: Optional[dt.tzinfo]) -> Optional[CalendarEvent]:
    fields = {}
    guests = []
    for line in lines:
        key, colon, value = line.partition(":")
        if not colon:
            continue
        name, _, params = key.upper().partition(";")
        if name == "ATTENDEE":
            if guest := _attendee(line):
                guests.append(guest)
        elif name in {"SUMMARY", "LOCATION", "DESCRIPTION", "STATUS", "DTSTART", "DTEND", "DURATION"}:
            if name in fields:
                return None
            fields[name] = params, value.strip()
        elif name in {"RRULE", "RECURRENCE-ID"}:
            return None  # no silent fallback to a one-hour single occurrence
    if (not fields.get("SUMMARY", ("", ""))[1] or "DTSTART" not in fields
            or fields.get("STATUS", ("", ""))[1].upper() == "CANCELLED"):
        return None
    try:
        day, start = _stamp(*fields["DTSTART"], zone)
        last = end = None
        if "DURATION" in fields:
            if "DTEND" in fields:
                return None
            length = _length(fields["DURATION"][1], start is None)
            if start is None:
                last = day + (length - dt.timedelta(days=1))
            else:
                finish = dt.datetime.combine(day, start) + length
                last, end = finish.date(), finish.time()
        elif "DTEND" in fields:
            last, end = _stamp(*fields["DTEND"], zone)
            if (start is None) != (end is None) or last < day:
                return None
            if last == day and (not end or end <= start):
                return None
            if start is None:
                last -= dt.timedelta(days=1)  # DTEND on a DATE is exclusive
    except (ValueError, OverflowError):
        return None
    event = CalendarEvent(
        title=_unescape(fields["SUMMARY"][1]),
        date=day, start_time=start, end_time=end, is_all_day=start is None,
        end_date=last if last != day else None,
        location=_unescape(fields.get("LOCATION", ("", ""))[1]),
        description=_unescape(fields.get("DESCRIPTION", ("", ""))[1]),
    )
    form_parser.add_guests(event, guests)
    return event_parser.finalize(event)


def read_events(text: str, zone: Optional[dt.tzinfo] = None) -> Optional[list[CalendarEvent]]:
    """Return None for ordinary prose. Nested alarm properties never supply event data."""
    if "BEGIN:VEVENT" not in text.upper():
        return None
    lines = re.sub(r"\r?\n[ \t]", "", text.strip()).splitlines()
    if len(lines) > 1 and re.fullmatch(r"(?:加入行事曆|加入日曆|add to calendar) *[:：]?", lines[0], re.I):
        lines = lines[1:]
    if lines[0].upper() not in {"BEGIN:VCALENDAR", "BEGIN:VEVENT"}:
        return None
    events = []
    current = None
    depth = 0
    for line in lines:
        key = line.strip().upper()
        if current is None:
            if key == "METHOD:CANCEL":
                return []
            if key == "BEGIN:VEVENT":
                current = []
        elif key == "END:VEVENT" and not depth:
            if event := _event(current, zone):
                events.append(event)
            current = None
        elif key.startswith("BEGIN:"):
            depth += 1
        elif depth and key.startswith("END:"):
            depth -= 1
        elif not depth:
            current.append(line)
    return events
