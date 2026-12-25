"""Notices that something was moved: tell the old time from the new one.

    管理會議由12/29 14:00改到12/30 10:00            原時間：12/29 14:00
    原訂12/29 14:00管理會議，改至12/30 10:00         新時間：12/30 10:00
    The review was moved from Dec 29 2pm to Dec 30 10am

``read`` takes the old time out, so the other parsers see only the new one ("管理會議 12/30 10:00").
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, replace
from typing import Optional

from core.services import date_parser, lexicon, time_parser
from core.services.text_preprocessor import mask_spans, normalize


@dataclass(frozen=True)
class Move:
    """The old time as far as it was given, and the new one to recognize the event by."""
    old_date: Optional[dt.date]
    old_start: Optional[dt.time]
    new_date: Optional[dt.date]
    new_start: Optional[dt.time]


_CHANGE = r"(?:改期|延期|順延|延後|提前|異動|變更|更改|更正|修正|調整)"
_TO = re.compile(r"(?:(?:時間|日期)\s*)?(?:%s(?:至|到|為|成|於)|[改移](?:至|到|為|成|在|於)|延[至到])" % _CHANGE)
_CANCELLED = re.compile(r"(?:已經?|臨時)?取消(?:後|了|並|而)*[\s,，、。;]*$")
_NO_NAME = re.compile(r"\W*(?:原(?:訂|定|本)?(?:的)?)?(?:會議|活動|課程|開會|行程)?\W*")
_EN_FROM_TO = re.compile(r"\b(?:(?:has|have|had)\s+been\s+|(?:is|was|were|are)\s+)?(?:rescheduled|moved|postponed|changed|brought\s+forward)"
                         r"\s+from\s+(?P<old>[^\n]+?)\s+to\s+(?=(?P<new>[^\n]+))", re.I)
_OF_A_PLACE = re.compile(r"(?:地點|地址|場地|會議室|教室|連結|網址|主題|名稱)\s*(?:已|將|也)?\s*$")
_OLD_LEAD = re.compile(r"(?:原(?:訂|定|本|先|來|為)?(?:會議|活動|開會)?(?:時間|日期)?(?:於|在|為|是)?\s*:?|關於|有關|對於|[由從自於在])\s*$")
# "(原定1/2遇元旦放假)": the old time in an aside, not followed by the new one.
_ASIDE = re.compile(r"(?:^|(?<=[\s(（,，。;；、]))原(?:訂|定|本)(?:於|在|為|是)?\s*:?\s*(?P<value>[^\n)）,，。;；]+)", re.M)
_JUNK = re.compile(r"[\s:,、。;()（）]*")
_OLD_LINE = re.compile(r"^\W*(?:原(?:訂|定|本|先|來)?(?:的)?(?:會議|活動|開會)?(?:時間|日期|時段)|%s前(?:的)?(?:會議|活動|開會)?(?:時間|日期|時段)?"
                       r"|(?:original|old|previous)\s+(?:date|time))\s*:(?P<value>.+)$" % _CHANGE, re.I)
_NEW_LABEL = re.compile(r"^\W*(?:新(?:的)?(?:會議|活動|開會)?(?:時間|日期|時段)|(?:%s|更新)(?:後|為)(?:的)?(?:會議|活動|開會)?(?:時間|日期|時段)?"
                        r"|(?:new|updated)\s+(?:date|time))\s*:" % _CHANGE, re.I)
# What is left of such words at the end of a name once the dates are gone: "管理會議改期至", "管理會議時間變更為".
_NAME_TAIL = re.compile(r"(?:的)?(?:時間|日期)?(?:已|將)?(?:(?:改期|延期|順延)(?:至|到|為|於)?|%s(?:至|到|為|成|於)|改(?:至|到|為|成))$" % _CHANGE)
_EN_CHANGE_TAIL = re.compile(
    r"\s+(?:(?:has|have|had)\s+been\s+|(?:is|was|are|were)\s+)?(?:rescheduled|postponed|moved)(?:\s+to)?$", re.I)
_NOTICE_TAIL = re.compile(r"(?:的)?(?:時間|日期)?%s$" % _CHANGE)


def clean_name(name: str, notice: bool = False) -> str:
    """"管理會議改期至" -> "管理會議". With ``notice`` (the name of a notice) also "管理會議異動" -> "管理會議"."""
    for tail in (_NAME_TAIL, _EN_CHANGE_TAIL, _NOTICE_TAIL) if notice else (_NAME_TAIL, _EN_CHANGE_TAIL):
        shorter = tail.sub("", name).rstrip()
        # "討論延期" is about a delay; a name must be left.
        if shorter != name and lexicon.has_event_keyword(shorter) and shorter not in ("討論", "報告", "檢查"):
            name = shorter
    return name


@dataclass(frozen=True)
class _When:
    date: Optional[dt.date]
    start: Optional[dt.time]
    end: Optional[dt.time]
    dates: tuple[tuple[int, int], ...]
    times: tuple[tuple[int, int], ...]
    vague: bool = False        # only "next week" or "end of the month"

    @property
    def spans(self) -> list[tuple[int, int]]:
        return sorted(self.dates + self.times)

    def __bool__(self) -> bool:
        return self.date is not None or self.start is not None


def _when(text: str, now: dt.datetime) -> _When:
    dates = date_parser.find_date(text, now)
    times = time_parser.find_time(mask_spans(text, dates.spans), dates.period_hint)
    return _When(dates.date, times.start, times.end, tuple(dates.spans) if dates.date else (),
                 tuple(times.spans) if times.start else (), dates.period_only and times.start is None)


def _past(when: _When, text: str, now: dt.datetime) -> _When:
    """An old day without a year may be over: "12/20" on 12/24 is last week, not next year."""
    if when.date and (when.date - now.date()).days > 300 and not re.search(r"\d{3,4}\s*[年/.\-]", text):
        try:
            return replace(when, date=when.date.replace(year=when.date.year - 1))
        except ValueError:
            pass
    return when


def _clock(when: _When) -> str:
    return f"{when.start:%H:%M}" + (f"-{when.end:%H:%M}" if when.end else "")


def _complete(old: _When, after: str, new: _When) -> str:
    """``after``, the text with the new time, complete. A day or time the notice does not repeat is taken from the old one."""
    if new.date is None and old.date is not None:
        after = f"{old.date.isoformat()} {after}"
    elif new.start is None and old.start is not None and not lexicon.ALL_DAY_RE.search(after):
        cut = max(end for _, end in new.dates)
        after = f"{after[:cut]} {_clock(old)} {after[cut:]}"
    return after.strip()


def _move(old: _When, new: _When) -> Optional[Move]:
    if old.vague:              # "下週的管理會議，時間調整為 12/29": no day to look for
        return None
    return Move(old.date, old.start, new.date or old.date, new.start or old.start)


_SHIFT = re.compile(
    r"[, ]+(?:整場|全程)? *(?P<direction>延後|順延|提前|delayed +by) *"
    r"(?P<amount>[^,。;!?]{1,36}?)[。.!]?$", re.I)


def _shift_notice(line: str, now: dt.datetime) -> Optional[tuple[str, str, Move]]:
    """Apply a trailing adjustment to one complete and unambiguous appointment."""
    change = _SHIFT.search(line)
    if not change:
        return None
    amount = change["amount"].strip()
    value = "時長:" + ("15分鐘" if amount in {"一刻鐘", "1刻鐘"} else amount)
    interval = time_parser.interval_in(value, duration=True)
    if not interval or interval[1] != (0, len(value)):
        return None
    before = line[:change.start()]
    dates = date_parser.find_date(before, now)
    if not dates.date or dates.ambiguous or dates.period_only or dates.end_date or len(dates.spans) != 1:
        return None
    rest = mask_spans(before, dates.spans)
    times = time_parser.find_time(rest, dates.period_hint)
    if not times.start or times.ambiguous or len(times.spans) != 1 or lexicon.ALL_DAY_RE.search(rest):
        return None
    title = mask_spans(rest, times.spans).strip(" ,")
    if not title or _SHIFT.search(title):
        return None
    delta = -interval[0] if change["direction"] == "提前" else interval[0]
    try:
        start = dt.datetime.combine(dates.date, times.start) + delta
        stamp = start.isoformat(" ", timespec="minutes")
        if times.end:
            end = dt.datetime.combine(dates.date, times.end) + delta
            if times.end < times.start or time_parser.explicit_next_day(times.text):
                end += dt.timedelta(days=1)
            stamp += ("至次日" if end.date() > start.date() else "-") + end.strftime("%H:%M")
    except OverflowError:
        return None
    return title, stamp, Move(dates.date, times.start, start.date(), start.time())


def _read_line(line: str, now: dt.datetime) -> Optional[tuple[str, str, Optional[Move]]]:
    """(the text before the change, the new time and what follows it, the move) or None."""
    if shifted := _shift_notice(line, now):
        return shifted
    english = _EN_FROM_TO.search(line)
    if english:
        old, new = _past(_when(english["old"], now), english["old"], now), _when(english["new"], now)
        if old and new:
            return line[:english.start()].strip(), _complete(old, english["new"], new), _move(old, new)
    for m in _TO.finditer(line):
        before, after = line[:m.start()], line[m.end():]
        if _OF_A_PLACE.search(before):                       # "地點改為 ..."
            continue
        new = _when(after, now)
        if not new or not _JUNK.fullmatch(after[:new.spans[0][0]]):     # "改為線上會議，10:00 開始"
            continue
        cancelled = _CANCELLED.search(before)                 # "原12/29會議取消，改於12/30 10:00召開管理會議"
        if cancelled:
            before = before[:cancelled.start()]
        old = _past(_when(before, now), before, now)
        named = lexicon.has_event_keyword(mask_spans(after, new.spans))
        if not old:
            if not cancelled:
                continue
            return "" if named and _NO_NAME.fullmatch(before) else before.strip(), after.strip(), None
        if old.vague and new.date is None:
            continue
        first = old.spans[0][0]
        lead = _OLD_LEAD.search(before[:first])
        last = max(end for _, end in old.spans)
        of = re.match(r"\s*的", before[last:])                # "原定於12/29的管理會議"
        before = mask_spans(before, [*old.spans, (lead.start() if lead else first, first), (last, last + (of.end() if of else 0))])
        if cancelled and named and _NO_NAME.fullmatch(before):
            before = ""
        return before.strip(), _complete(old, after, new), _move(old, new)
    return None


def read(text: str, now: dt.datetime) -> tuple[str, list[Move]]:
    """``text`` without the old times, and what was moved. A text without such a notice comes back as it is."""
    aside = _take_aside(text, now)
    if aside is None:
        return _read(text, now)
    rest, old = aside
    text, moves = _read(rest, now)
    if len(moves) > 1:
        return text, moves
    new = _when(normalize(text), now)
    return text, [Move(old.date, old.start, new.date, new.start)]


def _take_aside(text: str, now: dt.datetime) -> Optional[tuple[str, _When]]:
    """The text without the time in "(原定1/2遇元旦放假)", and that time; None unless another time is given."""
    found = list(_ASIDE.finditer(text))
    if len(found) != 1:
        return None
    m = found[0]
    line_end = text.find("\n", m.end())
    if _TO.search(text[m.start():line_end if line_end >= 0 else len(text)]):
        return None                                      # "原訂12/29的管理會議改至12/30" is read as a whole
    value = m["value"]
    old = _past(_when(value, now), value, now)
    if not old or old.vague or value[:old.spans[0][0]].strip():
        return None
    left = mask_spans(value, old.spans).strip()
    rest = text[:m.start()] + (f"原定{left}" if left else "") + text[m.end():]
    new = _when(normalize(rest), now)
    return (rest, old) if new.date is not None else None


def _paired_fields(lines: list[str], old_at: list[tuple[int, re.Match]], now: dt.datetime):
    """Combine one old and one new date/clock pair without mixing separate notices."""
    current = [(i, m) for i, raw in enumerate(lines) if (m := _NEW_LABEL.match(normalize(raw)))]
    if len(current) != 2:
        return None
    indices = {i for i, _ in old_at + current}
    for line in lines[min(indices) + 1:max(indices)]:
        if re.match(r"^(?:主旨|主題|.{0,4}名稱|subject|title|topic)\s*:", normalize(line), re.I):
            return None

    def pair(fields):
        values = [m.string[m.string.index(":") + 1:].strip() for _, m in fields]
        parts = [_when(value, now) for value in values]
        dates = [s for p, s in zip(parts, values) if p.date and not p.start]
        clocks = [s for p, s in zip(parts, values) if p.start and not p.date]
        if len(dates) == len(clocks) == 1:
            return dates[0] + " " + clocks[0]
        return None

    before, after = pair(old_at), pair(current)
    if not before or not after:
        return None
    move = _move(_past(_when(before, now), before, now), _when(after, now))
    if not move:
        return None
    rest = [("時間: " + after) if i == current[0][0] else line
            for i, line in enumerate(lines) if i not in indices or i == current[0][0]]
    return "\n".join(rest), [move]


_FOLLOWUP_LEAD = re.compile(r"^(?:更正|確定|改為|已經?) *[,:]? *")


def _followup(lines: list[str], now: dt.datetime) -> Optional[tuple[str, list[Move]]]:
    """A second message containing only a correction can amend one dated appointment."""
    original, change = lines
    if _OLD_LINE.match(original):
        return None
    adjustment = _FOLLOWUP_LEAD.sub("", change, count=1)
    if _SHIFT.fullmatch(" " + adjustment):
        if result := _shift_notice(original + " " + adjustment, now):
            topic, stamp, move = result
            return f"{stamp} {topic}", [move]
        return None
    marker = _TO.match(change)
    if not marker:
        return None
    value = change[marker.end():].strip()
    new = _when(value, now)
    if not new or new.vague or not _JUNK.fullmatch(mask_spans(value, new.spans)):
        return None
    old = _past(_when(original, now), original, now)
    if not old.date or not old.start or old.vague or len(old.times) != 1 or len(old.dates) != 1:
        return None
    topic = mask_spans(original, old.spans).strip(" ,。")
    move = _move(old, new)
    if not topic or not move:
        return None
    # Keep a venue at the end of the line so its label doesn't swallow the new clock.
    return f"{_complete(old, value, new)} {topic}", [move]


def _read(text: str, now: dt.datetime) -> tuple[str, list[Move]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found = {i: f for i, raw in enumerate(lines) if (f := _read_line(normalize(raw), now))}
    for i, (before, after, _) in found.items():
        # Several events are told apart by lines that start with a time.
        lines[i] = f"{before} {after}".strip() if len(found) == 1 else f"{after} {before}".strip()
    if found:
        return "\n".join(lines), [move for *_, move in found.values() if move]
    messages = [normalize(line) for line in lines if line.strip()]
    if len(messages) == 2:
        corrected = _followup(messages, now)
        if corrected:
            return corrected
    # The old and the new time on lines of their own.
    old_at = [(i, m) for i, raw in enumerate(lines) if (m := _OLD_LINE.match(normalize(raw)))]
    if len(old_at) == 2:
        return _paired_fields(lines, old_at, now) or (text, [])
    if len(old_at) != 1:
        return text, []
    at, match = old_at[0]
    old = _past(_when(match["value"], now), match["value"], now)
    rest = lines[:at] + lines[at + 1:]
    new = _when("\n".join(normalize(line) for line in rest), now)
    if not old or not new:
        return text, []
    for i, raw in enumerate(rest):
        label = _NEW_LABEL.match(normalize(raw))
        if label:
            value = normalize(raw)[label.end():]
            when = _when(value, now)
            rest[i] = "時間: " + _complete(old, value, when) if when else raw
            if when:
                new = replace(when, date=when.date or old.date, start=when.start or old.start)
            break
    return "\n".join(rest), [Move(old.date, old.start, new.date, new.start)]
