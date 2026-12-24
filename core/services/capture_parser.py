"""Turn raw timeline candidates into drafts for a Windows selection."""
from __future__ import annotations

import datetime as dt
import difflib
import logging
import re

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import date_parser, event_parser, lexicon, timeline_parser
from core.services.text_preprocessor import CHOICE_SEPARATOR, normalize

log = logging.getLogger(__name__)


# A timestamp printed on a document describes the file, not the appointment.
_METADATA = re.compile(
    r"^(?:發文日期|發文字號|檔號|頁次|頁碼|(?:報表|文件)?(?:產生|列印|更新)時間|"
    r"printed (?:on|at)|generated (?:on|at)|page\b)\s*[:\d ]", re.I)
_NEGATED = re.compile(
    r"^(?:的)?(?:不用|無須|不必|不再|沒有安排)|"
    r"^(?:的)?(?:取消|暫停|停辦|停課|停開)(?:的)?(?:會議|開會|課程|上課|活動|預約|約會|聚餐|例會|講座|面談)?$|"
    r"(?:會議|課程|活動|預約|約會|聚餐|例會|講座|面談)(?:已經?|臨時)?(?:取消|暫停|停辦)(?:了|囉|辦理|一次)*$|"
    r"^(?:no (?:meetings?|appointments?|events?)\b|cancel(?:l)?ed\b)|"
    r"\b(?:meeting|appointment|event)\s+(?:is |was |has been )?cancel(?:l)?ed\b", re.I)
# "取消訂單說明會" is an event, "取消管理會議" is not: with a clock it is kept for the user to decide.
_MAYBE_CANCELLED = re.compile(r"取消|停辦|停課|停開")
# Remarks about a day. Anything else on a day is kept: a wrong draft is closed quickly, a lost one is not noticed.
_CHATTER = re.compile(r"嗎|呢|吧|[?？]|^(?:的|會|是|有點|好(?![幾市])|很|真|太|要不要|不要)|很|好[冷熱累忙棒美香吃笑]|下雨|寒流|天氣|颱風|氣溫"
                      r"|已經|了$|^(?:it|is|was|will|the)\b", re.I)
_TENTATIVE = re.compile(r"^(?:先)?(暫[定訂])(?:於|在)?|[(（]?(?:先)?(暫[定訂])[)）]?$")
_OPEN_INVITATION = re.compile(r"(?:找|挑|選|擇|約)(?:個?時間|一?天|個?日子|個?空檔)|改天|另約|再約")
_DEADLINE_TASK = re.compile(r"截止|期限|繳交|交件|交付|交報告|提交|送件|完成|繳費|繳款|寄出|報名|回覆|到期|結案")
_TASK = re.compile(r"提醒|記得|出門|送件|寄出|繳費|取件|拿|買|接人|搭車|還書|赴約|繳款|搬家|接機|訂位|領取|運動|健身|上班|下班|值班")


def _actionable(event: CalendarEvent, today: dt.date, alone: bool) -> bool:
    title = normalize(event.title)
    if not title:       # "12/30 14:00": the user adds the title
        return alone and event.date is not None and event.start_time is not None and not event.date_period
    if _NEGATED.search(title):
        return False
    # Preserve a real deadline, but never schedule an invitation on an arbitrary
    # representative day selected by the lower-level date parser.
    if _OPEN_INVITATION.search(title) and (event.date_period or event.date is None):
        return False
    if event.date_period:
        if event.start_time:
            # An explicit clock at month-end uses the last calendar day.
            return bool(re.search(r"月(?:底|末)", event.date_period))
        return event.is_all_day and bool(_DEADLINE_TASK.search(title))
    if event.start_time is not None or event.is_all_day:
        return True
    if "start_time" in event.ambiguous_fields and lexicon.has_event_keyword(title):
        return True
    # Without a clock: a named day with something on it, unless it reads like a remark about that day.
    if event.date is None or re.search(r"(?:會議紀錄|會議記錄|議事錄).*(?:已|寄出|送達)", title):
        return False
    if _MAYBE_CANCELLED.search(title):
        return False
    if lexicon.has_event_keyword(title) or _TASK.search(title):
        return True
    return event.date >= today and bool(re.search(r"[^\W\d_]{2}", title)) and not _CHATTER.search(title)


def _check_cancelled(event: CalendarEvent) -> None:
    if _MAYBE_CANCELLED.search(event.title):
        event.ambiguous_fields.add("title")
        event.warnings.append("The text mentions a cancellation. Please check that this event takes place.")
        event_parser.finalize(event)


def _check_soon(event: CalendarEvent, text: str, now: dt.datetime) -> None:
    """"等等 10:00" is today. If that is over, the message may be from another day."""
    if (event.date == now.date() and event.start_time and event.start_time <= now.time()
            and date_parser.SOON_RE.search(normalize(text))):
        event.ambiguous_fields.add("date")
        event.warnings.append("The text says it is soon, but this time has already passed today. Please check the date.")
        event_parser.finalize(event)


def _same_event(a: CalendarEvent, b: CalendarEvent) -> bool:
    """The same event said twice: one name only has words the other lacks ("A組討論" and "B組討論" are two)."""
    if (a.start_time is None or (a.date, a.start_time) != (b.date, b.start_time)
            or (a.end_time and b.end_time and a.end_time != b.end_time)
            or (a.location and b.location and a.location != b.location)):
        return False
    names = [re.sub(r"[\W_的]+", "", normalize(e.title).lower()) for e in (a, b)]
    if min(map(len, names)) < 4:
        return names[0] == names[1] != ""
    match = difflib.SequenceMatcher(None, *names, autojunk=False)
    return match.ratio() >= 0.75 and all(op != "replace" for op, *_ in match.get_opcodes())


def _merge_repeated(drafts: list[CalendarEvent]) -> list[CalendarEvent]:
    out: list[CalendarEvent] = []
    for event in drafts:
        i = next((i for i, other in enumerate(out) if _same_event(other, event)), None)
        if i is None:
            out.append(event)
            continue
        keep, other = sorted((out[i], event), key=lambda e: len(e.title))
        keep.end_time, keep.end_date = (keep.end_time, keep.end_date) if keep.end_time else (other.end_time, other.end_date)
        keep.location = keep.location or other.location
        keep.moved_from = keep.moved_from or other.moved_from
        keep.attendees = list(dict.fromkeys(keep.attendees + other.attendees))
        keep.description = "\n".join(dict.fromkeys(filter(None, (out[i].description, event.description))))
        keep.ambiguous_fields |= other.ambiguous_fields
        keep.warnings = list(dict.fromkeys(out[i].warnings + event.warnings))
        keep.warnings.append(f"The text mentions this event twice (also as “{other.title}”); it is listed once.")
        event_parser.finalize(keep)
        out[i] = keep
    return out


def _is_metadata(line: str) -> bool:
    line = normalize(line)
    # "更新時間：12/30 14:00 管理會議" gives a new time; the bare label is a timestamp.
    return bool(_METADATA.match(line)) and not (line.startswith("更新時間") and lexicon.has_event_keyword(line))


def _tentative_date(event: CalendarEvent) -> None:
    """A tentative date belongs to this draft only, even under a shared agenda heading."""
    marker = _TENTATIVE.search(event.title)
    if not event.date or not marker:
        return
    title = (event.title[:marker.start()] + event.title[marker.end():]).strip().removeprefix("的").strip()
    if not title:
        return
    event.title = title
    status = marker[1] or marker[2]
    separator = "，" if event.description.startswith("可能") else "\n"
    event.description = separator.join(filter(None, (status, event.description)))
    event.ambiguous_fields.add("date")
    event.warnings.append("This date is tentative. Please confirm it.")
    event_parser.finalize(event)


def _location_choices(event: CalendarEvent) -> None:
    """Wait until the timeline has assigned any separate location line to its meeting."""
    places = CHOICE_SEPARATOR.split(event.location)
    if len(places) < 2 or not all(place.strip() for place in places):
        return
    note = "候選地點：" + event.location
    event.description = "\n".join(filter(None, (event.description, note)))
    event.location = ""
    event.ambiguous_fields.add("location")
    event.warnings.append("Choose one of the proposed locations.")
    event_parser.finalize(event)


def _rollover(event: CalendarEvent, minutes: int) -> None:
    """A late meeting may finish tomorrow, including when its date came from a heading."""
    if (not event.date or not event.start_time or event.is_all_day or event.end_date
            or event.date == dt.date.max):
        return
    if event.end_time is None and 0 < minutes <= 1440:
        finish = dt.datetime.combine(event.date, event.start_time) + dt.timedelta(minutes=minutes)
        if finish.date() != event.date:
            event.end_date = finish.date()
            event.end_time = finish.time()
            event.defaulted_fields.add("end_time")


def parse_capture(text: str, now: dt.datetime, duration_minutes: int = 60,
                  warnings: list[str] | None = None, skipped: list[str] | None = None) -> list[CalendarEvent]:
    """Read a selection before the controller applies its settings and validates the drafts.

    An unattached boundary is a selection warning even when there are no events to carry it.
    Raw timeline users can still inspect the original unmatched candidates.
    ``skipped`` receives the titles that were not taken for events.
    """
    notices = []
    lines = []
    for line in text[:config.MAX_SELECTION_CHARS].splitlines():
        if _is_metadata(line):
            continue
        if timeline_parser.is_end_marker(line):
            notices.append("An end marker without a time was skipped.")
        else:
            lines.append(line)

    drafts, left_out = [], []
    found = timeline_parser.parse_events("\n".join(lines), now)
    for event in found:
        # A matched boundary has already been absorbed by its start.
        if timeline_parser.is_end_marker(event.title):
            at = event.start_time.strftime(" at %H:%M") if event.start_time else ""
            notices.append(f"End marker{at} has no matching start. No event was added for it.")
        elif not _actionable(event, now.date(), len(found) == 1):
            if event.title:
                left_out.append(event.title)
        else:
            _check_cancelled(event)
            _tentative_date(event)
            _location_choices(event)
            _check_soon(event, text, now)
            drafts.append(event)
    drafts = _merge_repeated(drafts)
    for event in drafts:
        _rollover(event, duration_minutes)

    if skipped is not None:
        skipped.extend(left_out)
    if left_out and drafts:
        drafts[0].warnings.append("Not taken for an event: " + "; ".join(f"“{title}”" for title in left_out[:3])
                                  + (f" and {len(left_out) - 3} more" if len(left_out) > 3 else ""))
    if notices:
        if warnings is not None:
            warnings.extend(notices)
        if drafts:
            drafts[0].warnings.extend(notices)
        else:
            log.warning("Selection contains unmatched end markers only.")
    return drafts
