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
from functools import lru_cache
from typing import Optional

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import date_parser, event_parser, form_parser, ical_parser, lexicon, location_parser, reschedule, time_parser
from core.services.text_preprocessor import CHOICE_SEPARATOR, mask_spans, normalize, zh_to_int

_BULLET = re.compile(r"^\s*(?:[-•*·・>►▶■□◆◇→]|[①-⑳]|\(?\d{1,2}[.)、）]\)?)\s+")
_LEADING_JUNK = re.compile(r"^[\s\-•*·・>►▶■□◆◇→、,，:：()（）\[\]【】]*$")
_SPLIT_AT = re.compile(r"(?:[,;；。、|→]|\s+/\s+)\s*")
_START_MARK = re.compile(r"開始|起始|開場|kick-?off|starts?\b|begins?\b", re.I)
_END_MARK = re.compile(r"結束|散會|完畢|收工|閉幕(?!式|典禮|儀式|致詞|演出|晚會)|ends?\b|finish(?:es|ed)?\b|wrap[- ]?up", re.I)
_FILLER_START = re.compile(r"^(?:要去|去|記得|提醒我|請)\s*")
_LABEL_LINE = re.compile(r"^\s*(?:集合地點|會議地點|活動地點|開會地點|地點|地址|場地|location|venue|address)\s*(?:(?:都|皆|均|一律|統一|同樣|也)\s*)?[:：為是在]", re.I)
# "地點都在 62504": the place of every event in the text.
_SHARED_PLACE = re.compile(r"^\s*(?:(?:集合|會議|活動|開會)?地點|地址|場地)\s*(?:都|皆|均|一律|統一|同樣)")
_COMMON_VENUE = re.compile(
    r"^(?:(?:(?:共同|共用|全程)\s*(?:活動|會議)?(?:地點|場地|會場)"
    r"|(?:以上|各|所有|全部|兩|二)(?:場次|場|梯次)\s*(?:地點|場地|會場)?)\s*(?:都|皆|均|統一)?\s*(?:[:為在是]\s*:?)"
    r"|(?:venue|location) for all sessions\s*:)\s*(?P<place>[^;。\n]{2,80})$", re.I)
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
    paired_start: Optional[_Item] = None  # exact owner of this closing line, even across date blocks

    @property
    def absorbed(self) -> bool:
        return self.paired_start is not None


def _starts_with_time_or_date(piece: str, now: dt.datetime) -> bool:
    return _is_item(piece, now) or bool(_leading_date_and_time(piece, now))


# Everything find_time can read has at least one of these. Long lists of names are not worth a closer look.
_MAYBE_TIME = re.compile(r"[\d:〇零一二兩三四五六七八九十半午]|clock|noon|midnight|half|quarter", re.I)


@lru_cache(maxsize=512)
def _probe(line: str, now: dt.datetime):
    """Date and time of a line; both empty if there can be no time. Shared between callers: do not change the results."""
    if not _MAYBE_TIME.search(line):
        return date_parser.DateMatch(), line, time_parser.TimeMatch()
    dm = date_parser.find_date(line, now)
    work = mask_spans(line, dm.spans)
    tm = time_parser.find_time(work, dm.period_hint, allow_noon=True)
    return dm, work, tm


def _is_item(line: str, now: dt.datetime) -> bool:
    """True when the line starts (after an optional date and bullet) with a time of day."""
    _, work, tm = _probe(line, now)
    return _leads_with_time(work, tm) or bool(tm.start and lexicon.CANCELLED_EN_RE.search(line))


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


def _is_whole_day(line: str, now: dt.datetime) -> bool:
    """"8/5 全天 盤點": a day, marked as a whole day, with something on it."""
    mark = lexicon.ALL_DAY_RE.search(line)
    if not mark:
        return False
    dm, work, tm = _probe(line, now) if _MAYBE_TIME.search(line) else (date_parser.find_date(line, now), line, None)
    if not dm.date or (tm and tm.start) or not _LEADING_JUNK.match(line[:min(s for s, _ in dm.spans)]):
        return False
    return len(_LETTER.findall(mask_spans(work, [mark.span()]))) >= 2


def _whole_days(lines: list[tuple[str, str, bool, bool]], now: dt.datetime) -> list[bool]:
    """Rows for a whole day among rows with their own dates. A heading above timed rows ("8/5 全天研習") is not one."""
    own_day = [bool(date_parser.find_date(line, now).date) for _, line, _, _ in lines]
    return [_is_whole_day(line, now) and (i + 1 == len(lines) or own_day[i + 1]) and sum(own_day) >= 2
            for i, (_, line, _, _) in enumerate(lines)]


_ROW_MARK = re.compile(r"^\s*(?:[-•*·・>►▶■□◆◇→]|[①-⑳]|\(?\d{1,2}[.)、）]\)?)\s*")
_NOT_A_ROW = re.compile(
    r"報名|報到|截止|售票|開賣|購票|預售|早鳥|優惠|休館|公休|繳費|收件|[,，。;；?？!！]|(?:時間|日期|時段|期間|期限|展期|檔期)[\s:：]*$")


def _dated_rows(lines: list[tuple[str, str, bool, bool]], now: dt.datetime) -> list[bool]:
    """"- RSU 1/25-2/12" and "- OBU 2/19-3/5": rows of a plan, each with a name and days of its own but no clock.

    At least two rows, one of them over several days. A row for a single day must be marked as a list entry.
    """
    rows, ranges = [], 0
    for raw, line, _, _ in lines:
        dm, work, tm = _probe(line, now)
        name = mask_spans(work, dm.spans).strip(" \t-:：()（）")
        row = bool(dm.date and not tm.start and not dm.alternatives and len(line) <= 60
                   and (dm.end_date or _ROW_MARK.match(raw))
                   and len(_LETTER.findall(name)) >= 2 and not _NOT_A_ROW.search(name))
        rows.append(row)
        ranges += row and bool(dm.end_date)
    return rows if sum(rows) >= 2 and ranges else [False] * len(lines)


def _rows_heading(lines: list[tuple[str, str, bool, bool]], rows: list[bool], now: dt.datetime) -> tuple[int, str]:
    """The short line right above the rows ("※ 路口安裝") says what they are about: (its index, its text) or (-1, "")."""
    index = rows.index(True) - 1 if True in rows else -1
    if index < 0:
        return -1, ""
    text = lines[index][1].strip(" \t※★☆●○■□◆◇#*【】[]〔〕:：")
    dm, _, tm = _probe(lines[index][1], now)
    if (dm.date or dm.ambiguous or tm.start or not 2 <= len(text) <= 20 or not _LETTER.search(text)
            or _NOT_A_ROW.search(text) or re.search(r"[:：]", text) or re.match(r"(?:大家|各位|您|你)好|[Hh](?:i|ello)\b|Dear\b", text)):
        return -1, ""
    return index, text


def _is_remark(line: str, dm: date_parser.DateMatch) -> bool:
    """"經今天再跟老師確認，...": a sentence that mentions a day is not the heading of a new day."""
    before = line[:min((s for s, _ in dm.spans), default=0)]
    return bool(_LETTER.search(before)) and bool(re.search(r"[,，。;；]", line)) and len(line) > 15


def _leading_date_and_time(line: str, now: dt.datetime) -> bool:
    dm, work, tm = _probe(line, now)
    return bool(dm.date and tm.start is not None and tm.spans)


def _has_time(piece: str, now: dt.datetime) -> bool:
    return _probe(piece, now)[2].start is not None


_CLOCK_AHEAD = re.compile(
    r"\s+(?=(?:(?:[01]?\d|2[0-3]):[0-5]\d|(?:[01]\d|2[0-3])[0-5]\d)(?!\d)"
    r"|(?:早上|上午|中午|下午|傍晚|晚上|晚間|凌晨)\s*[\d〇零一二兩三四五六七八九十]{1,3}\s*[點時:])")
_TIME_CONNECTOR_END = re.compile(
    r"(?:到|至|迄|~|〜|-|–|—|to|until|till|and|from|at|隔天|隔日|次日|翌日|[次翌隔]晨|" + time_parser.NEXT_DAY_EN + "|" + CHOICE_SEPARATOR.pattern + r")\s*(?:[ap]\.?m\.?\s*)?$", re.I)
_LETTER = re.compile(r"[A-Za-z\u3400-\u9fff]")


def _is_timed_text(piece: str, now: dt.datetime, time_first: bool = False) -> bool:
    """True when the piece has a time (with ``time_first``: starts with it) plus some text."""
    if not _LETTER.search(piece):
        return False
    _, work, tm = _probe(piece, now)
    if tm.start is None or (time_first and not _leads_with_time(work, tm)):
        return False
    return bool(_LETTER.search(mask_spans(work, tm.spans)))


_DATE_AT_END = re.compile(r"\s(?:\d{4}[/.-])?\d{1,2}(?:[/.-]|月)\d{1,2}日?\s*(?:\([^()]{1,4}\))?\s*$")


def _split_on_clocks(piece: str, now: dt.datetime) -> list[str]:
    """"0900 會議開始 1020 休息 1130 end": cut before a clock that starts a new titled item.

    Digital clocks or Chinese times with an explicit day period are possible cuts. Both halves
    must carry a time plus some text, so "0900 開會 1030" is left alone and flagged by the single-event parser.
    """
    out, start = [], 0
    for m in _CLOCK_AHEAD.finditer(piece):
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


_COLUMN_SEPARATOR = re.compile(r"[|｜│┃\t]")
_COLUMN_NAMES = {
    "calendar": {"曆法", "使用曆法", "曆別", "日期類型", "calendar", "calendar type"},
    "roc_year": {"民國年", "年(民國)", "年(民國年)"},
    "month": {"月", "月份"},
    "day_number": {"日"},
    "date": {"日期", "月日", "國曆日期", "公曆日期", "陽曆日期", "日程日期", "開始日期", "起始日期", "起日", "date", "day", "start date"},
    "end_date": {"結束日期", "終止日期", "截止日期", "迄日", "end date", "finish date"},
    "time": {"時間", "時段", "起訖時間", "起始時間", "開始時間", "開始", "time", "time slot", "start", "start time"},
    "end": {"結束時間", "終止時間", "結束", "迄時", "end", "end time", "finish"},
    "duration": {"時長", "預計時長", "片長", "演出長度", "duration", "running time"},
    "minutes": {"時長(分鐘)", "時長(分)", "長度(分)", "長度(分鐘)", "時間(分鐘)", "duration (min)", "duration (minutes)"},
    "title": {"議題", "主題", "講題", "會議名稱", "演講主題", "課程", "課程名稱", "活動名稱", "議程內容",
              "topic", "title", "presentation title", "talk title"},
    "agenda": {"議程", "內容", "活動", "agenda"},
    "status": {"狀態", "辦理狀態", "異動狀態", "活動狀態", "場次狀態", "會議狀態", "課程狀態",
               "status", "session status", "event status", "meeting status"},
    "session": {"場次", "場次名稱", "session", "session name"},
    "location": {"地點", "位置", "會場", "場地", "場館", "場所", "上課地點", "location", "venue"},
    "building": {"館別", "棟別", "大樓", "大樓名稱", "building", "building name"},
    "floor": {"樓層", "所在樓層", "floor", "floor number"},
    "room": {"教室", "會議室", "教室代碼", "教室編號", "會議室代碼", "會議室編號", "room", "classroom", "room no."},
}


_COLUMN_KIND = {name: kind for kind, names in _COLUMN_NAMES.items() for name in names}
_LUNAR_COLUMN = re.compile(
    rf"(?:{date_parser.LUNAR_MARK} *(?:日期|date)|(?:日期|date) *{date_parser.LUNAR_NOTE})", re.I)
_REVISED_COLUMN = re.compile(
    r"(?:(?P<old>原[訂定]?|舊|(?:異動|變更|調整|改期)前|(?:old|original|previous) +)|"
    r"新|(?:異動|變更|調整|改期)後|(?:new|updated|revised) +)"
    r"(?P<field>日期|時間|時段|場地|地點|date|time|venue|location)", re.I | re.ASCII)


def _agenda_header(cells: list[str]) -> dict[str, int]:
    """Prefer explicitly updated columns, without treating the old ones as notes."""
    header = {kind: i for i, cell in enumerate(cells) if (kind := _COLUMN_KIND.get(cell.lower()))}
    for i, cell in enumerate(cells):
        if _LUNAR_COLUMN.fullmatch(cell):
            header["lunar_date"] = i
            continue
        if not (revised := _REVISED_COLUMN.fullmatch(cell)):
            continue
        kind = _COLUMN_KIND[revised["field"].lower()]
        if revised["old"]:
            header["old_" + kind] = i
        else:
            if kind in header:
                header.setdefault("old_" + kind, header[kind])
            header[kind] = i
    return header


_DITTO = re.compile(r"(?:同上|同前|同上列|同前列|〃|ditto|same as above)", re.I)
_REPEATABLE = {"date", "lunar_date", "calendar", "roc_year", "month", "day_number", "title", "location", "building", "floor", "room"}


def _agenda_finish(time: str, length: str, in_minutes: bool) -> str:
    """The shared day heading may arrive later, so derive only the end clock here."""
    if in_minutes and re.fullmatch(r"\d{1,3}", length):
        length += "分鐘"
    hint = form_parser.duration_field(length)
    duration = time_parser.interval_in(hint, duration=True)
    if not duration or duration[1] != (0, len(hint)) or duration[0] >= dt.timedelta(days=1):
        return ""
    clock = time_parser.find_time("時間: " + time)
    if not clock.start or clock.end or clock.ambiguous:
        return ""
    finish = dt.datetime.combine(dt.date.min, clock.start) + duration[0]
    return ("次日" if finish.day > 1 else "") + finish.strftime("%H:%M")


def _agenda_lines(text: str, now: dt.datetime, row_titles: Optional[dict[str, str]] = None):
    """Turn headed PDF tables into timed lines. None marks a cancelled timed row."""
    columns = {}
    participants: list[tuple[str, int]] = []
    previous: dict[int, str] = {}
    previous_end = None
    bordered = False
    for raw in text.splitlines():
        if not _COLUMN_SEPARATOR.search(raw):
            previous.clear()
            previous_end = None
            yield raw
            continue
        # Strip a single table frame, not the empty leading date cell of a continuation row.
        row = raw.strip(" ")
        frame = row[0] in "|｜│┃" and row[-1] in "|｜│┃"
        cells = [normalize(cell) for cell in _COLUMN_SEPARATOR.split(row)]
        if frame and (bordered or not columns):
            cells = cells[1:-1]
        header = _agenda_header(cells)
        # An agenda or session column may contain a code rather than the talk
        # title. Prefer a specific topic regardless of column order, retaining
        # the other column alongside the speaker in notes.
        for fallback in ("agenda", "session"):
            if fallback in header:
                header.setdefault("title", header.pop(fallback))
        if "time" in header and "title" in header:
            # Keep every occurrence in source order, including repeated optional columns.
            participants = [(kind, i) for i, cell in enumerate(cells)
                            if len(cell) <= 24 and (kind := form_parser.guest_field_kind(cell))]
            columns = header
            previous.clear()
            previous_end = None
            bordered = frame
            continue
        if not columns or max(columns.values()) >= len(cells):
            previous.clear()
            previous_end = None
            yield raw
            continue
        # A ditto refers to the cell immediately above it, including a blank.
        # Never propagate a status or manufacture a time in a separate row.
        for name, index in columns.items():
            if name in _REPEATABLE and _DITTO.fullmatch(cells[index]):
                cells[index] = previous.get(index, "")
        time, title = cells[columns["time"]], cells[columns["title"]]
        day = cells[columns["date"]] if "date" in columns else ""
        if "roc_year" in columns:
            day = form_parser.roc_date_from_cells(
                cells[columns["roc_year"]],
                cells[columns["month"]] if "month" in columns else "",
                cells[columns["day_number"]] if "day_number" in columns else "",
                day,
            )
        if "calendar" in columns and re.fullmatch(date_parser.LUNAR_MARK, cells[columns["calendar"]]):
            day = date_parser.with_lunar_marker(day)
        if "lunar_date" in columns:
            lunar = date_parser.with_lunar_marker(cells[columns["lunar_date"]])
            day = " ".join(filter(None, (lunar, day)))
        last = cells[columns["end_date"]] if "end_date" in columns else ""
        finish = cells[columns["end"]] if "end" in columns else ""
        length_key = "minutes" if "minutes" in columns else "duration"
        if not finish and not last and length_key in columns and cells[columns[length_key]]:
            finish = _agenda_finish(time, cells[columns[length_key]], length_key == "minutes")
        if finish:
            # Keep a space before a date. Gluing it to HH:MM with a hyphen
            # can turn the end date into a partial time range.
            if last and last != day:
                time += " 至 " + last + " " + finish
            elif re.search(r"[/月]|\d{3,4}[.-]\d", finish):
                time += " 至 " + finish
            else:
                time += "-" + finish
        # A short date repeating a known end date from the immediately
        # preceding row inherits its year and month/day order.
        if previous_end and re.fullmatch(r"\d{1,2}/\d{1,2}", day):
            month, number = map(int, day.split("/"))
            if (month, number) == (previous_end.month, previous_end.day):
                day = previous_end.isoformat()
        previous_end = None
        if not title or time_parser.find_time(time + " " + title).start is None:
            previous.clear()
            yield raw
            continue
        previous = {index: cells[index] for name, index in columns.items() if name in _REPEATABLE}
        if "status" in columns and form_parser.cancelled_status(cells[columns["status"]]):
            if day:  # the next row may rely on this date, even if this talk was cancelled
                yield day
            yield None
            continue
        if day and " 至 " in time:
            span = date_parser.find_date(f"{day} {time}", now)
            if not span.ambiguous:
                previous_end = span.end_date
        place = cells[columns["location"]] if "location" in columns else ""
        if not place and ("room" in columns or "building" in columns):
            place = location_parser.room_address(
                cells[columns["building"]] if "building" in columns else "",
                cells[columns["floor"]] if "floor" in columns else "",
                cells[columns["room"]] if "room" in columns else "",
            )
        known = {i for k, i in columns.items() if k not in {"minutes", "duration"}}
        known.update(i for _, i in participants)
        notes = [c for i, c in enumerate(cells) if i not in known and c]
        # Keep only explicit attendees on the timed line. Speaker and contact
        # fields stay in notes, and a cancellation cannot pass guests to the next row.
        if participants:
            fields = [(role, cells[i]) for role, i in participants if i < len(cells)]
            guests = form_parser.guest_addresses(fields)
            if guests:
                title += " " + " ".join(guests)
        line = (f"{day} " if day else "") + f"{time} {title}" + (f", 地點: {place}" if place else "")
        if row_titles is not None:
            row_titles[normalize(line)] = cells[columns["title"]] if not place else ""
        yield line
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
        line = event_parser.expand_local_timestamp(line)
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
        pieces = [sub for piece in pieces for sub in _split_on_clocks(piece.strip(), now)]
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
                or re.fullmatch(r"[\u3400-\u9fff]{2,5}室", line)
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
    if (invitation := ical_parser.read_events(text, now.tzinfo)) is not None:
        return invitation
    text, moves = reschedule.read(text, now)          # "由 12/29 改到 12/30": only the new time is left
    events = []
    if not moves and "年" in text and ("、" in text or "及" in text):
        # Only expand a single shared appointment. Other meetings, a second
        # date field, and a multi-day span must not be multiplied by the list.
        for day, version in date_parser.listed_dates(normalize(text)):
            group = _parse_events(version, now)
            if len(group) != 1 or group[0].date != day or group[0].several_days:
                events.clear()
                break
            events.extend(group)
    if not events:
        events = _parse_events(text, now)
    for move in moves:
        for ev in events:
            if ev.moved_from is None and (len(events) == 1 or (ev.date, ev.start_time) == (move.new_date, move.new_start)):
                ev.moved_from = (move.old_date, move.old_start)
                break
    return events


_DAY_NUMBER = re.compile(
    r"第 *(?P<zh>[一二兩三四五六七八九十]{1,3}|\d{1,2}) *[天日]|(?<![a-z])day *(?P<en>\d{1,2})(?!\d)", re.I)


def _day_header(line: str, now: dt.datetime) -> Optional[tuple[int, str]]:
    """Strip a day number only when the rest is empty or an explicit date."""
    marker = _DAY_NUMBER.search(line)
    if not marker:
        return None
    number = zh_to_int(marker["zh"] or marker["en"])
    if not number:
        return None
    rest = (line[:marker.start()] + " " + line[marker.end():]).strip(" \t:()[]【】-")
    if rest:
        day = date_parser.find_date(rest, now)
        if not day.date or day.end_date or mask_spans(rest, day.spans).strip():
            return None
    return number, rest


def _parse_events(text: str, now: dt.datetime) -> list[CalendarEvent]:
    form = form_parser.parse_form(text, now)          # "場次名稱 / 2027 Chosen Festival / 場次日期 / ..."
    if form is not None:
        return form
    keep_rows_separate = False
    row_titles: dict[str, str] = {}
    if _COLUMN_SEPARATOR.search(text):
        agenda = list(_agenda_lines(text, now, row_titles))
        # A single table row still has explicit title, contact and speaker columns.
        keep_rows_separate = bool(row_titles) or None in agenda
        text = "\n".join(line for line in agenda if line is not None)
    lines = []                                        # (line, without its bullet, blank line before, is an item)
    day_headers = {}
    for raw_line, blank_before, was_split in _segment(text, now):
        line = _BULLET.sub("", raw_line, count=1)
        if header := _day_header(line, now):
            # "Day 1: 11/30" can otherwise be read as the clock "1:11".
            day_headers[len(lines)], line = header
        lines.append((raw_line, line, blank_before, was_split or _is_item(line, now)))
    if lexicon.ALL_DAY_RE.search(text):
        lines = [(raw, line, blank, is_item or whole)
                 for (raw, line, blank, is_item), whole in zip(lines, _whole_days(lines, now))]
    rows = _dated_rows(lines, now)
    heading_at, heading = _rows_heading(lines, rows, now)
    lines = [(raw, line, blank, is_item or row) for (raw, line, blank, is_item), row in zip(lines, rows)]
    named = [_is_named_first(line, now) for _, line, _, _ in lines]
    if sum(named) >= 2:                               # one such line alone is a meeting with its notes
        lines = [(raw, line, blank, is_item or n) for (raw, line, blank, is_item), n in zip(lines, named)]
    # Stay in agenda mode even with zero or one surviving item. Otherwise a
    # bare date from a cancelled row could become an event of its own.
    if not keep_rows_separate and sum(is_item for *_, is_item in lines) < 2:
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
    first_day: Optional[dt.date] = None
    current_date: Optional[dt.date] = None
    current_period = None
    current_flag = ""          # "" (explicit), or a note when the date was inherited / ambiguous
    group = 0
    shared_place = ""
    last_item: Optional[_Item] = None
    last_was_item = False

    for idx, (raw_line, line, blank_before, is_item) in enumerate(lines):
        if idx == heading_at:
            continue
        if is_item:
            ev = event_parser.parse_event(line, now, agenda_item=True, agenda_period=current_period)
            ev.source_text = raw_line
            # A topic column can name a class or venue. It is not a location cell.
            if not ev.title and ev.location and ev.location == row_titles.get(line):
                ev.title, ev.location = ev.location, ""
                event_parser.finalize(ev)
            if ev.date is None and "date" not in ev.ambiguous_fields:
                # An unresolved heading contributes a warning but no substitute calendar day.
                if current_date is not None:
                    ev.date = current_date
                    ev.missing_fields = [f for f in ev.missing_fields if f != "date"]
                if current_flag:
                    ev.ambiguous_fields.add("date")
                    ev.warnings.append(current_flag)
            elif ev.date is not None:
                if (current_date is not None or current_flag) and ev.date != current_date:
                    group += 1
                    first_day = None
                current_date, current_flag, current_period = ev.date, "", None
            if heading and rows[idx] and ev.title and heading not in ev.title:
                ev.title = f"{heading} {ev.title}"          # "RSU" alone would not say what is planned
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

        number = day_headers.get(idx)
        if number and not line:
            if number == 1:
                first_day = current_date if not current_flag and not last_was_item else None
            if first_day and (dt.date.max - first_day).days >= number - 1:
                line = (first_day + dt.timedelta(days=number - 1)).isoformat()
            else:
                line = raw_line  # no anchor, e.g. an unconfirmed lunar heading
        dm = date_parser.find_date(line, now)
        rest = mask_spans(line, dm.spans).strip(" \t-:：,，、()（）[]【】")
        if ((dm.date is not None or (dm.ambiguous and dm.text)) and not _is_remark(line, dm)
                and not time_parser.find_time(mask_spans(line, dm.spans), dm.period_hint).start):
            group += 1
            current_date = dm.date
            if not number or dm.ambiguous:
                first_day = None
            elif number == 1:
                first_day = dm.date
            elif first_day and dm.date and (dm.date - first_day).days != number - 1:
                first_day = None  # explicitly nonconsecutive dates
            current_flag = (f"The date “{dm.text}” was ambiguous: " + " ".join(dm.warnings)) if dm.ambiguous else ""
            heading_period = time_parser.agenda_period(rest)
            current_period = heading_period or dm.period_hint
            if rest and not heading_period:
                themes.setdefault(group, []).append(rest)
            last_was_item = False
            continue
        if period := time_parser.agenda_period(rest):
            current_period = period
            last_was_item = False
            continue
        common = _COMMON_VENUE.fullmatch(line)
        if common:
            shared_place = location_parser.current_place(common["place"])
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
    later_day = ev.date is not None and start_ev.date is not None and ev.date > start_ev.date
    if (ev.start_time is None or start_ev.start_time is None
            or (not later_day and (ev.date != start_ev.date or ev.start_time <= start_ev.start_time))):
        ev.warnings.append(f"“{end.text}” is not after “{target.text}”; they were not paired. Please check.")
        ev.ambiguous_fields.add("start_time")
        return
    if later_day:
        start_ev.end_date = ev.date
        if "date" in ev.ambiguous_fields:
            start_ev.ambiguous_fields.add("end_date")
            start_ev.warnings.extend(ev.warnings)
    start_ev.end_time = ev.start_time
    start_ev.source_text += "\n" + end.text
    start_ev.defaulted_fields.discard("end_time")
    if ambiguous_pair or len(matches) > 1:
        start_ev.ambiguous_fields.add("end_time")
        start_ev.warnings.append(f"“{end.text}” was paired with “{target.text}” "
                                 + ("because it is the only open event." if ambiguous_pair
                                    else "(several matched; the most recent was used).") + " Please check.")
    open_starts.remove(target)
    end.paired_start = target


def _attach_locations(items: list[_Item], locations: list[tuple[int, str, bool, Optional[_Item], bool]]) -> None:
    for group, raw, separated, previous, labeled in locations:
        loc = raw
        if previous is not None and not separated:
            target = previous.paired_start or previous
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
