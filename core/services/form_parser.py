"""Texts laid out as fields: a label, then its value on the same line or the next one.

    場次名稱                       活動名稱：年終尾牙
    2027 Chosen Festival          活動時間：2026/12/20 18:00
                                  活動地點：君悅酒店
    場次日期
    2027-01-16 10:00 ~2027-01-17 22:00

The value under a name label is the title as written: it is not searched for dates or times ("2027" is part of the
name), and the label itself never becomes the title. Several records ("場次名稱" again) give several events.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

from core.models.calendar_event import CalendarEvent
from core.services import event_parser
from core.services.text_preprocessor import normalize

_ZH_PREFIX = r"[\u3400-\u9fff]{0,4}?"
_KINDS = (
    ("title", re.compile(r"^(?:%s(?:名稱|主題|標題|題目|名字|事由)|主旨|(?:event|session|meeting|course|show)?\s*(?:name|title|subject|topic))$" % _ZH_PREFIX, re.I)),
    ("end", re.compile(r"^(?:(?:會議|活動)?(?:結束|截止)(?:日期|時間)|end(?: date| time)?)$", re.I)),
    ("when", re.compile(r"^(?:%s(?:日期|時間|期間|時段)|start(?: date| time)?|date|time|dates|date\s*(?:&|and|/)\s*time|when)$" % _ZH_PREFIX, re.I)),
    ("where", re.compile(r"^(?:%s(?:地點|地址|場地|會場|場館|位置)|venue|location|where|address|place)$" % _ZH_PREFIX, re.I)),
)
_ONE_LINE = re.compile(r"^(?P<label>[^:：]{1,20}?)\s*[:：]\s*(?P<value>.*)$")
_ANY_LABEL = re.compile(r"^[\u3400-\u9fff]{2,8}$|^[A-Za-z][A-Za-z ]{1,24}$")


@dataclass
class _Record:
    title: str = ""
    when: list[str] = field(default_factory=list)
    until: list[str] = field(default_factory=list)
    where: str = ""
    other: list[str] = field(default_factory=list)   # other "label: value" lines, kept as the description


def _kind(label: str) -> Optional[str]:
    label = re.sub(r"^(?:[一二三四五六七八九十]+|\d+)[、.]\s*", "", label.strip())
    return next((kind for kind, pattern in _KINDS if pattern.match(label)), None)


def _fields(text: str) -> list[tuple[Optional[str], str, str]]:
    """(kind or None, label, value) for each labelled value, in order; lines that are not fields are skipped."""
    lines = [normalize(line) for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        one = _ONE_LINE.match(line)
        if one and _kind(one["label"]) and one["value"].strip():
            out.append((_kind(one["label"]), one["label"].strip(), one["value"].strip()))
        elif line and _kind(line) or (line and _ANY_LABEL.match(line) and out and _next_value(lines, i)):
            value_at = _next_value(lines, i)
            if value_at is not None and not _kind(lines[value_at]):
                out.append((_kind(line), line, lines[value_at]))
                i = value_at
        i += 1
    return out


def _next_value(lines: list[str], i: int) -> Optional[int]:
    """The next non-blank line after a label line."""
    return next((j for j in range(i + 1, min(i + 3, len(lines))) if lines[j]), None)


# A formal invitation may put the entire notice in the subject, without individual fields.
_INVITE = re.compile(
    r"^(?:主旨\s*:\s*)?(?:本[局處會校]\s*)?(?:訂於|定於|謹訂於)(?P<when>[^。\n]{3,70}?)"
    r"\s*(?:假|於|在)\s*(?P<where>[^，,。\n]{1,50}?)\s*(?:召開|舉辦|舉行|辦理)\s*"
    r"[「『“](?P<title>[^」』”\n]{1,80})[」』”]", re.M)
_ZONE_SUFFIX = re.compile(r"\s*\((?:UTC|GMT)\s*[+-]\d{1,2}:\d{2}\).*", re.I)


def _when(values: list[str]) -> str:
    # Outlook's offset is metadata, not an extra appointment at 08:00.
    return " ".join(_ZONE_SUFFIX.sub("", s) for s in values)


def parse_form(text: str, now: dt.datetime) -> Optional[list[CalendarEvent]]:
    """Events from a text laid out as fields, or None if it is not one (a name label and a date or time are needed)."""
    records: list[_Record] = []
    notice = _INVITE.search(normalize(text))
    if notice:
        event = event_parser.parse_event(notice["when"], now)
        if event.date:
            event.title = notice["title"].strip()
            event.location = notice["where"].strip()
            event.description = normalize(text)[notice.end():].strip(" ,。")
            return [event_parser.finalize(event)]
    for kind, label, value in _fields(text):
        if kind == "title" and (not records or records[-1].title):
            records.append(_Record())
        if not records:
            records.append(_Record())
        record = records[-1]
        if kind == "title":
            record.title = value
        elif kind == "when":
            record.when.append(value)
        elif kind == "end":
            record.until.append(value)
        elif kind == "where" and not record.where:
            record.where = value
        else:
            record.other.append(f"{label}: {value}")
    events = []
    for record in records:
        if not record.title or not record.when:
            continue
        event = event_parser.parse_event(_when(record.when), now)
        if event.date is None and event.start_time is None:
            continue
        if record.until:
            finish = event_parser.parse_event(_when(record.until), now)
            if finish.start_time is not None:
                event.end_time = finish.start_time
            if finish.date and finish.date != event.date:
                event.end_date = finish.date
            if finish.ambiguous_fields:
                event.ambiguous_fields.add("end_time")
                event.warnings.extend(finish.warnings)
        event.title = record.title
        if record.where:
            event.location = record.where
        event.description = "\n".join(part for part in (*record.other, event.description) if part)
        event.warnings = [w for w in event.warnings if not w.startswith("No event keyword found")]
        events.append(event_parser.finalize(event))
    return events or None
