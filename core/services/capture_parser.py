"""Turn raw timeline candidates into drafts for a Windows selection."""
from __future__ import annotations

import datetime as dt
import logging
import re

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import event_parser, lexicon, timeline_parser
from core.services.text_preprocessor import CHOICE_SEPARATOR, normalize

log = logging.getLogger(__name__)


# A timestamp printed on a document describes the file, not the appointment.
_METADATA = re.compile(
    r"^(?:發文日期|發文字號|檔號|頁次|頁碼|(?:報表|文件)?(?:產生|列印|更新)時間|"
    r"printed (?:on|at)|generated (?:on|at)|page\b)\s*[:\d ]", re.I)
_NEGATED = re.compile(
    r"^(?:的)?(?:不用|無須|不必|不再|取消|暫停|停辦|停課|停開|沒有安排)|"
    r"(?:會議|課程|活動|預約|約會|聚餐|例會|講座|面談)(?:已經?|臨時)?(?:取消|暫停|停辦)|"
    r"^(?:no (?:meetings?|appointments?|events?)\b|cancel(?:l)?ed\b)|"
    r"\b(?:meeting|appointment|event)\s+(?:is |was |has been )?cancel(?:l)?ed\b", re.I)
_TENTATIVE = re.compile(r"^(?:先)?(暫[定訂])(?:於|在)?|[(（]?(?:先)?(暫[定訂])[)）]?$")
_OPEN_INVITATION = re.compile(r"(?:找|挑|選|擇|約)(?:個?時間|一?天|個?日子|個?空檔)|改天|另約|再約")
_DEADLINE_TASK = re.compile(r"截止|期限|繳交|交件|交付|交報告|提交|送件|完成|繳費|繳款|寄出|報名|回覆|到期|結案")
_TASK = re.compile(r"提醒|記得|出門|送件|寄出|繳費|取件|拿|買|接人|搭車|還書|赴約|繳款|搬家|接機|訂位|領取|運動|健身|上班|下班|值班")


def _actionable(event: CalendarEvent) -> bool:
    title = normalize(event.title)
    if not title or _NEGATED.search(title):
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
    # Without a clock, require an event or task cue. A calendar date alone is weak
    # evidence: chat, minutes, reference numbers and weather often contain dates.
    if event.date is None or re.search(r"(?:會議紀錄|會議記錄|議事錄).*(?:已|寄出|送達)", title):
        return False
    return lexicon.has_event_keyword(title) or bool(_TASK.search(title))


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
                  warnings: list[str] | None = None) -> list[CalendarEvent]:
    """Read a selection before the controller applies its settings and validates the drafts.

    An unattached boundary is a selection warning even when there are no events to carry it.
    Raw timeline users can still inspect the original unmatched candidates.
    """
    notices = []
    lines = []
    for line in text[:config.MAX_SELECTION_CHARS].splitlines():
        if _METADATA.match(normalize(line)):
            continue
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
        elif _actionable(event):
            _tentative_date(event)
            _location_choices(event)
            _rollover(event, duration_minutes)
            drafts.append(event)

    if notices:
        if warnings is not None:
            warnings.extend(notices)
        if drafts:
            drafts[0].warnings.extend(notices)
        else:
            log.warning("Selection contains unmatched end markers only.")
    return drafts
