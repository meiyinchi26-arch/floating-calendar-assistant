"""Timeline / multi-event parsing: one pasted message -> zero, one or several events.

Pipeline (each stage works on lines, never on one big regex):
  1. segment   - split into lines; split a line at , ; 。 only when BOTH sides contain a time and the next
                 piece starts with a time or date ("11/20，0900 會議開始，1200 會議結束").
  2. classify  - item line (starts with a time), date header, standalone location line, or other text.
  3. parse     - every item line goes through the single-event parser (dates, times, location, title).
  4. boundaries- 開始/結束 (start/end) markers pair up only when their topics match ("會議開始" + "會議結束").
                 Anything else (a lunch run in the middle, an unnamed "1200 結束") stays its own event or is flagged.
  5. locations - inline locations stay with their line; a standalone location line goes to the line right
                 before it, or - after a blank line - to the single event that has a start and an end, flagged.
Nothing is silently dropped: unclear relations become warnings / ambiguous fields for the user to confirm.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import date_parser, event_parser, form_parser, location_parser, reschedule, time_parser
from core.services.text_preprocessor import CHOICE_SEPARATOR, mask_spans, normalize

_BULLET = re.compile(r"^\s*(?:[-•*·・>►▶■□◆◇→]|[①-⑳]|\(?\d{1,2}[.)、）]\)?)\s+")
_LEADING_JUNK = re.compile(r"^[\s\-•*·・>►▶■□◆◇→、,，:：()（）\[\]【】]*$")
_SPLIT_AT = re.compile(r"[,;；。]\s*")
_START_MARK = re.compile(r"開始|起始|開場|kick-?off|starts?\b|begins?\b", re.I)
_END_MARK = re.compile(r"結束|散會|完畢|收工|閉幕|ends?\b|finish(?:es|ed)?\b|wrap[- ]?up", re.I)
_FILLER_START = re.compile(r"^(?:要去|去|記得|提醒我|請)\s*")
_LABEL_LINE = re.compile(r"^\s*(?:集合地點|會議地點|活動地點|開會地點|地點|地址|場地|location|venue|address)\s*(?:(?:都|皆|均|一律|統一|同樣|也)\s*)?[:：為是在]", re.I)
# "地點都在 62504": the place of every event in the text.
_SHARED_PLACE = re.compile(r"^\s*(?:(?:集合|會議|活動|開會)?地點|地址|場地)\s*(?:都|皆|均|一律|統一|同樣)")
_NOT_A_NAME = re.compile(r"[,，。;；:：?？!！]|(?:時間|日期|時段|期限|截止|回覆)\s*$")
_ONLY_A_MARK = re.compile(r"\W*(?:開始|起始|開場|結束|散會|完畢|start|end)\W*", re.I)


@dataclass
class _Item:
    event: CalendarEvent
    role: str                          # "start" | "end" | "point"
    topic: str
    line: int
    text: str
    group: int                         # date block id
    absorbed: bool = False             # an end marker that was merged into a start


def _starts_with_time_or_date(piece: str, now: dt.datetime) -> bool:
    return _is_item(piece, now) or bool(_leading_date_and_time(piece, now))


def _probe(line: str, now: dt.datetime):
    dm = date_parser.find_date(line, now)
    work = mask_spans(line, dm.spans)
    tm = time_parser.find_time(work, dm.period_hint, allow_noon=True)
    return dm, work, tm


def _is_item(line: str, now: dt.datetime) -> bool:
    """True when the line starts (after an optional date and bullet) with a time of day."""
    _, work, tm = _probe(line, now)
    return _leads_with_time(work, tm)


def _leads_with_time(work: str, tm: time_parser.TimeMatch) -> bool:
    if tm.start is None or not tm.spans:
        return False
    return bool(_LEADING_JUNK.match(work[:min(s for s, _ in tm.spans)]))


def _is_named_first(line: str, now: dt.datetime) -> bool:
    """"管理會議 11:00-12:00": a name with its time at the end of the line."""
    _, work, tm = _probe(line, now)
    if tm.start is None or not tm.spans or _leads_with_time(work, tm):
        return False
    name = work[:min(s for s, _ in tm.spans)].strip()
    return (not _LETTER.search(work[max(e for _, e in tm.spans):]) and 2 <= len(name) <= 30
            and len(_LETTER.findall(name)) >= 2 and not _NOT_A_NAME.search(name) and not _ONLY_A_MARK.fullmatch(name))


def _is_remark(line: str, dm: date_parser.DateMatch) -> bool:
    """"經今天再跟老師確認，...": a sentence that mentions a day is not the heading of a new day."""
    before = line[:min((s for s, _ in dm.spans), default=0)]
    return bool(_LETTER.search(before)) and bool(re.search(r"[,，。;；]", line)) and len(line) > 15


def _leading_date_and_time(line: str, now: dt.datetime) -> bool:
    dm, work, tm = _probe(line, now)
    return bool(dm.date and tm.start is not None and tm.spans)


def _has_time(piece: str, now: dt.datetime) -> bool:
    return _probe(piece, now)[2].start is not None


_DIGITAL_TIME_AHEAD = re.compile(r"\s+(?=(?:(?:[01]?\d|2[0-3]):[0-5]\d|(?:[01]\d|2[0-3])[0-5]\d)(?!\d))")
_TIME_CONNECTOR_END = re.compile(
    r"(?:到|至|~|〜|-|–|—|to|until|till|and|from|at|隔天|隔日|次日|翌日|" + CHOICE_SEPARATOR.pattern + r")\s*$", re.I)
_LETTER = re.compile(r"[A-Za-z\u3400-\u9fff]")


def _is_timed_text(piece: str, now: dt.datetime, time_first: bool = False) -> bool:
    """True when the piece has a time (with ``time_first``: starts with it) plus some text."""
    _, work, tm = _probe(piece, now)
    if tm.start is None or (time_first and not _leads_with_time(work, tm)):
        return False
    return bool(_LETTER.search(mask_spans(work, tm.spans)))


_DATE_AT_END = re.compile(r"\s(?:\d{4}[/.-])?\d{1,2}(?:[/.-]|月)\d{1,2}日?\s*(?:\([^()]{1,4}\))?\s*$")


def _split_on_digital_times(piece: str, now: dt.datetime) -> list[str]:
    """"0900 會議開始 1020 休息 1130 end": cut before a colon/HHMM time that starts a new titled item.

    Only digital times are used as cut points (an "10:00 到 11:00" range is never cut), and both halves
    must carry a time plus some text, so "0900 開會 1030" is left alone and flagged by the single-event parser.
    """
    out, start = [], 0
    for m in _DIGITAL_TIME_AHEAD.finditer(piece):
        head, tail = piece[start:m.start()], piece[m.end():]
        if _TIME_CONNECTOR_END.search(head) or (tail[:4].isdigit() and time_parser.follows_code_label(head)):
            continue
        if _is_timed_text(head, now) and _is_timed_text(tail, now, time_first=True):
            # "12/30 09:00 會議 12/31 14:00 簡報": the second day belongs to what follows it.
            day = _DATE_AT_END.search(head)
            if day and _is_timed_text(head[:day.start()], now) and date_parser.find_date(head[:day.start()], now).date:
                out.append(head[:day.start()])
                start += day.start()
            else:
                out.append(head)
                start = m.end()
    out.append(piece[start:])
    return out


_TIME_IN_BRACKETS = re.compile(r"[(（]([^()（）]{3,30})[)）]")
_BEFORE_A_NAME = re.compile(r".*(?:[,，。;；、!！?？)）]|留到|等到)\s*", re.S)


def _split_on_bracketed_times(line: str, now: dt.datetime) -> list[tuple[str, bool]]:
    """"月會 (10:00-11:00) 討論報價，管理會議(11:00-12:00)": [(piece, is an event)], the text between them apart.

    Empty unless at least two names are followed by a time in brackets.
    """
    found = []
    for m in _TIME_IN_BRACKETS.finditer(line):
        inside = m[1].strip()
        tm = time_parser.find_time(inside)
        if tm.start is None or mask_spans(inside, tm.spans).strip():
            continue
        since = found[-1][1] if found else 0
        cut = _BEFORE_A_NAME.match(line, since, m.start())
        start = cut.end() if cut else since
        name = line[start:m.start()]
        bare = mask_spans(name, date_parser.find_date(name, now).spans)
        # "週一 (10:00)、週二 (14:00)" and "(10:00) 或下午 (14:00)" are not names of events.
        if len(_LETTER.findall(bare)) < 2 or CHOICE_SEPARATOR.match(name.strip()):
            continue
        found.append((start, m.end()))
    if len(found) < 2:
        return []
    out, at = [], 0
    for start, end in [*found, (len(line), len(line))]:
        between = line[at:start].strip(" ,，。;；、")
        if _LETTER.search(between):
            out.append((between, False))
        if end > start:
            out.append((line[start:end].strip(), True))
        at = end
    return out


_RANGE = re.compile(r"(?<![\d:])\d{1,2}:\d{2}\s*[-~–—至到]\s*\d{1,2}:\d{2}(?![\d:])")
_NOT_A_TOPIC = re.compile(r"^(?:上午|早上|中午|下午|晚上|第.{1,3}[場梯節]|場次|時段|或|和|及|與|至|到)")
_SHARED_PLACE_AT = re.compile(r"\s+(?=(?:(?:集合|會議|活動|開會)?地點|地址|場地)\s*(?:都|皆|均|一律|統一|同樣))")


def _split_on_named_ranges(line: str, now: dt.datetime) -> list[tuple[str, bool]]:
    """"月會 10:00-11:00 參與人員：... 管理會議 11:00-12:00": an agenda whose line breaks were lost, as phones do.

    [(piece, is an event)], the text between them apart. Empty unless every range follows a name and there are two.
    """
    ranges = list(_RANGE.finditer(line))
    if len(ranges) < 2:
        return []
    out, at = [], 0
    for m in ranges:
        before = line[at:m.start()].rstrip()
        dates = date_parser.find_date(before, now).spans if at == 0 else []
        lead = max((e for _, e in dates), default=0)
        whole = before[lead:].strip()
        # The first name starts the text; a later one is the last word before its time.
        name = whole if at == 0 and not _NOT_A_NAME.search(whole) else before.rsplit(" ", 1)[-1]
        if (not 2 <= len(name) <= 30 or len(_LETTER.findall(name)) < 2 or _NOT_A_NAME.search(name)
                or _NOT_A_TOPIC.match(name) or _ONLY_A_MARK.fullmatch(name)):
            return []
        between = before[:len(before) - len(name)].strip()
        if _LETTER.search(between) or dates:
            out.append((between, False))
        out.append((f"{name} {m[0]}", True))
        at = m.end()
    out += [(piece.strip(), False) for piece in _SHARED_PLACE_AT.split(line[at:]) if _LETTER.search(piece)]
    return out


_COLUMN_SEPARATOR = re.compile(r"[|｜]|\t+")
_COLUMN_NAMES = {
    "time": {"時間", "時段", "起訖時間", "time", "time slot"},
    "title": {"議程", "議題", "活動", "主題", "內容", "場次", "agenda", "topic", "session", "title"},
    "location": {"地點", "會場", "教室", "場地", "location", "room", "venue"},
}


def _agenda_lines(text: str):
    """Turn explicitly headed PDF tables into ordinary timed lines, respecting column order."""
    columns = {}
    for raw in text.splitlines():
        if not _COLUMN_SEPARATOR.search(raw):
            yield raw
            continue
        cells = [normalize(cell) for cell in _COLUMN_SEPARATOR.split(raw.strip().strip("|｜"))]
        header = {kind: i for i, cell in enumerate(cells)
                  for kind, names in _COLUMN_NAMES.items() if cell.lower() in names}
        if "time" in header and "title" in header:
            columns = header
            continue
        if not columns or max(columns.values()) >= len(cells):
            yield raw
            continue
        time, title = cells[columns["time"]], cells[columns["title"]]
        if not title or time_parser.find_time(time + " " + title).start is None:
            yield raw
            continue
        place = cells[columns["location"]] if "location" in columns else ""
        known = set(columns.values())
        notes = [c for i, c in enumerate(cells) if i not in known and c]
        yield f"{time} {title}" + (f", 地點: {place}" if place else "")
        if notes:
            yield "備註: " + " / ".join(notes)


def _segment(text: str, now: dt.datetime) -> list[tuple[str, bool, bool]]:
    """Return [(line, blank_line_before, was_split)], splitting a line at delimiters only between two timed pieces.

    A piece that came from a split is an item even if its time is not the first thing in it ("會議 9:00-10:30 在 302").
    """
    out: list[tuple[str, bool, bool]] = []
    blank = False
    for raw in text.splitlines():
        line = normalize(raw.replace("`", ""))   # markdown backticks copied from a chat or document are not text
        # per line: normalize() would merge blank lines, which carry meaning here
        if not line:
            blank = True
            continue
        if date_parser.find_date(line, now).end_date:     # "12/20 09:00 到 12/22 17:00" is one event
            out.append((line, blank, False))
            blank = False
            continue
        named = _split_on_bracketed_times(line, now) or _split_on_named_ranges(line, now)
        if named:
            out.extend((piece, blank and i == 0, is_event) for i, (piece, is_event) in enumerate(named))
            blank = False
            continue
        pieces, start = [], 0
        for m in _SPLIT_AT.finditer(line):
            head, tail = line[start:m.start()], line[m.end():]
            if head.strip() and tail.strip() and _has_time(head, now) and _starts_with_time_or_date(tail, now) \
                    and _has_time(tail, now):
                pieces.append(head)
                start = m.end()
        pieces.append(line[start:])
        pieces = [sub for piece in pieces for sub in _split_on_digital_times(piece.strip(), now)]
        for i, piece in enumerate(pieces):
            out.append((piece.strip(), blank and i == 0, len(pieces) > 1))
        blank = False
    return out


def is_end_marker(text: str) -> bool:
    """An end marker without a topic. A named activity such as 結束報告 is not a marker."""
    return bool(_END_MARK.fullmatch(_BULLET.sub("", normalize(text), count=1).strip(" ,。.!:;")))


def _topic_of(title: str) -> str:
    t = _END_MARK.sub("", _START_MARK.sub("", title))
    t = _FILLER_START.sub("", t)
    return re.sub(r"^[\s,，、:：\-]+|[\s,，、:：\-]+$", "", t)


def _same_topic(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 2 and short in long_


def _is_location_line(line: str) -> Optional[location_parser.LocationMatch]:
    loc = location_parser.find_location(line)
    if not loc.location or loc.span is None:
        # A complete venue name, address or building code can stand alone in an agenda.
        if (location_parser.place_line(line) >= 2 or re.fullmatch(r"\d{4,6}", line)
                or re.fullmatch(r"[\w\u3400-\u9fff -]{1,22}(?:會議室|教室|辦公室|醫院|演講廳|報告廳|活動中心)", line)):
            return location_parser.LocationMatch(line, (0, len(line)))
        return None
    covered = loc.span[1] - loc.span[0]
    if _LABEL_LINE.match(line) or covered >= 0.6 * len(line.strip()):
        return loc
    return None


def parse_events(text: str, now: dt.datetime) -> list[CalendarEvent]:
    """Extract every event from ``text``. Blank text gives []; text with fewer than two timed lines is one event."""
    text = text[: config.MAX_SELECTION_CHARS]
    if not normalize(text):
        return []
    text, moves = reschedule.read(text, now)          # "由 12/29 改到 12/30": only the new time is left
    events = _parse_events(text, now)
    for move in moves:
        for ev in events:
            if ev.moved_from is None and (len(events) == 1 or (ev.date, ev.start_time) == (move.new_date, move.new_start)):
                ev.moved_from = (move.old_date, move.old_start)
                break
    return events


def _parse_events(text: str, now: dt.datetime) -> list[CalendarEvent]:
    form = form_parser.parse_form(text, now)          # "場次名稱 / 2027 Chosen Festival / 場次日期 / ..."
    if form:
        return form
    if _COLUMN_SEPARATOR.search(text):
        text = "\n".join(_agenda_lines(text))
    lines = []                                        # (line, without its bullet, blank line before, is an item)
    for raw_line, blank_before, was_split in _segment(text, now):
        line = _BULLET.sub("", raw_line, count=1)
        lines.append((raw_line, line, blank_before, was_split or _is_item(line, now)))
    named = [_is_named_first(line, now) for _, line, _, _ in lines]
    if sum(named) >= 2:                               # one such line alone is a meeting with its notes
        lines = [(raw, line, blank, is_item or n) for (raw, line, blank, is_item), n in zip(lines, named)]
    if sum(is_item for *_, is_item in lines) < 2:
        event = event_parser.parse_event(text, now)
        # A single meeting bypasses _attach_locations. Use the same confirmation
        # policy for an adjacent venue, but leave explicit form fields alone.
        if event.start_time and len(lines) > 1:
            for _, line, _, _ in lines[1:]:
                if _LABEL_LINE.match(line):
                    continue
                loc = _is_location_line(line)
                if not loc or not loc.span or loc.span != (0, len(line)):
                    continue
                if event.location and event.location != loc.location:
                    continue
                if not event.location:
                    # Parse again without the venue so it cannot become part of the title.
                    rest = "\n".join(raw for raw, clean, _, _ in lines if clean != line)
                    event = event_parser.parse_event(rest, now)
                    event.source_text = text
                    event.location = loc.location
                    event_parser.finalize(event)
                event.ambiguous_fields.add("location")
                event.warnings.append("The location was on a separate line. Please check it.")
                break
        return [event]

    items: list[_Item] = []
    locations: list[tuple[int, str, bool, Optional[_Item], bool]] = []   # (group, raw, separated, previous item, labeled)
    notes: list[tuple[int, str]] = []                                   # leftover text lines (line index, text)
    themes: dict[int, list[str]] = {}
    current_date: Optional[dt.date] = None
    current_flag = ""          # "" (explicit), or a note when the date was inherited / ambiguous
    group = 0
    shared_place = ""
    last_item: Optional[_Item] = None
    last_was_item = False

    for idx, (raw_line, line, blank_before, is_item) in enumerate(lines):
        if is_item:
            ev = event_parser.parse_event(line, now, agenda_item=True)
            ev.source_text = raw_line
            if ev.date is None and current_date is not None and "date" not in ev.ambiguous_fields:
                ev.date = current_date
                ev.missing_fields = [f for f in ev.missing_fields if f != "date"]
                if current_flag:
                    ev.ambiguous_fields.add("date")
                    ev.warnings.append(current_flag)
            elif ev.date is not None:
                if current_date is not None and ev.date != current_date:
                    group += 1
                current_date, current_flag = ev.date, ""
            title = ev.title or line
            role = "end" if _END_MARK.search(title) else "start" if _START_MARK.search(title) else "point"
            topic = _topic_of(title)
            ev.title = topic if role != "point" and topic else (_FILLER_START.sub("", ev.title) or ev.title)
            if role == "point":
                topic = ev.title
            item = _Item(ev, role, topic, idx, raw_line, group)
            items.append(item)
            last_item, last_was_item = item, True
            continue

        dm = date_parser.find_date(line, now)
        rest = mask_spans(line, dm.spans).strip(" \t-:：,，、()（）[]【】")
        if dm.date is not None and not _is_remark(line, dm) and not time_parser.find_time(mask_spans(line, dm.spans), dm.period_hint).start:
            group += 1
            current_date = dm.date
            current_flag = (f"The date “{dm.text}” was ambiguous: " + " ".join(dm.warnings)) if dm.ambiguous else ""
            if rest:
                themes.setdefault(group, []).append(rest)
            last_was_item = False
            continue
        loc = _is_location_line(line)
        if loc and _SHARED_PLACE.match(line):
            shared_place = loc.location
            last_was_item = False
            continue
        if loc:
            locations.append((group, loc.location, blank_before or not last_was_item,
                              last_item if last_was_item else None, bool(_LABEL_LINE.match(line))))
            last_was_item = False
            continue
        notes.append((idx, raw_line))
        last_was_item = False

    events = _pair_boundaries(items)
    _attach_locations(items, locations)
    for ev in events:
        ev.location = ev.location or shared_place
    _attach_notes(items, events, notes, themes)
    for ev in events:
        event_parser.finalize(ev)
    return events


def _pair_boundaries(items: list[_Item]) -> list[CalendarEvent]:
    open_starts: list[_Item] = []
    for item in items:
        if item.role == "start":
            open_starts.append(item)
        elif item.role == "end":
            _close(item, open_starts)
    events = [i.event for i in items if not i.absorbed]
    return events


def _close(end: _Item, open_starts: list[_Item]) -> None:
    ev = end.event
    matches = [s for s in open_starts if _same_topic(s.topic, end.topic)]
    ambiguous_pair = False
    if not matches and not end.topic and len(open_starts) == 1:
        matches, ambiguous_pair = list(open_starts), True       # an unnamed "結束" with exactly one open start
    if not matches:
        ev.warnings.append(f"“{end.text}” looks like an end time, but no matching start was found; "
                           "it was kept as its own event. Please check.")
        ev.ambiguous_fields.add("start_time")
        return
    target = matches[-1]                                          # innermost open start with that topic
    start_ev = target.event
    if ev.start_time is None or start_ev.start_time is None or ev.start_time <= start_ev.start_time \
            or ev.date != start_ev.date:
        ev.warnings.append(f"“{end.text}” is not after “{target.text}”; they were not paired. Please check.")
        ev.ambiguous_fields.add("start_time")
        return
    start_ev.end_time = ev.start_time
    start_ev.source_text += "\n" + end.text
    start_ev.defaulted_fields.discard("end_time")
    if ambiguous_pair or len(matches) > 1:
        start_ev.ambiguous_fields.add("end_time")
        start_ev.warnings.append(f"“{end.text}” was paired with “{target.text}” "
                                 + ("because it is the only open event." if ambiguous_pair
                                    else "(several matched; the most recent was used).") + " Please check.")
    open_starts.remove(target)
    end.absorbed = True


def _attach_locations(items: list[_Item], locations: list[tuple[int, str, bool, Optional[_Item], bool]]) -> None:
    for group, raw, separated, previous, labeled in locations:
        loc = raw
        if previous is not None and not separated:
            target = previous
            if previous.absorbed:                                  # the line after "會議結束" belongs to the meeting
                target = next((i for i in items if i.event.end_time == previous.event.start_time
                               and i.event.date == previous.event.date and i.group == previous.group
                               and not i.absorbed and i.role == "start"), previous)
            if not target.event.location:
                target.event.location = loc
                target.event.source_text += "\n" + raw
                if not labeled:                      # "在 62500" under a line might also mean the whole group
                    target.event.ambiguous_fields.add("location")
                    target.event.warnings.append(f"The location “{loc}” is on its own line; it was given to the line above. Please check.")
                continue
        group_items = [i for i in items if i.group == group and not i.absorbed]
        spans = [i for i in group_items if i.event.start_time and i.event.end_time]
        if len(spans) == 1 and not spans[0].event.location:
            ev = spans[0].event
            ev.location = loc
            ev.ambiguous_fields.add("location")
            ev.warnings.append(f"The location “{loc}” is on its own line; it was given to “{ev.title}” "
                               "(the event with a start and end). Please check.")
            continue
        if len(group_items) == 1 and not group_items[0].event.location:
            group_items[0].event.location = loc
            if not labeled:
                group_items[0].event.ambiguous_fields.add("location")
                group_items[0].event.warnings.append("The location was on a separate line. Please check it.")
            continue
        for i in group_items:
            i.event.ambiguous_fields.add("location")
            i.event.warnings.append(f"The location “{loc}” was not assigned to any event; set it on the right one.")


def _attach_notes(items: list[_Item], events: list[CalendarEvent], notes: list[tuple[int, str]],
                  themes: dict[int, list[str]]) -> None:
    """Other text is kept in the description of the nearest event so nothing is lost."""
    if not events:
        return
    for idx, text in notes:
        before = [i for i in items if i.line < idx and not i.absorbed]
        target = (before[-1] if before else next(i for i in items if not i.absorbed)).event
        target.description = (target.description + "\n" + text).strip()
    for group, texts in themes.items():
        for i in items:
            if i.group == group and not i.absorbed:
                i.event.description = ("\n".join(texts) + ("\n" + i.event.description if i.event.description else "")).strip()
