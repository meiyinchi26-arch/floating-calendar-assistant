"""Orchestrates the rule-based parsers into one CalendarEvent. Fully local: no network, no AI service.

Pipeline: normalize -> dates -> times -> all-day -> location -> title/description -> confidence.
Each recognized expression is blanked out of the text before the next stage, so the title is
what remains after dates, times and locations are removed.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Optional

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import contact_parser, date_parser, event_title_parser, lexicon, location_parser, time_parser
from core.services.text_preprocessor import choice_span, mask_spans, normalize

log = logging.getLogger(__name__)


def warm_up() -> None:
    """Pre-load optional libraries in the background so the first hotkey press is fast."""
    date_parser.warm_up()


def _confidence(event: CalendarEvent, date_amb: bool, time_amb: bool, title_reliable: bool,
                end_explicit: bool) -> float:
    """Rule-based score: explicit date+time -> high; ambiguity or missing essentials cap it at 0.5."""
    score = 0.0
    if event.date:
        score += 0.15 if date_amb else 0.40
    if event.is_all_day:
        score += 0.30
    elif event.start_time:
        score += 0.15 if time_amb else 0.30
    if event.title:
        score += 0.15 if title_reliable else 0.05
    score += 0.05 if end_explicit else 0.0
    score += 0.05 if event.location else 0.0
    if date_amb or time_amb or event.date is None or (not event.is_all_day and event.start_time is None):
        score = min(score, 0.5)
    return round(min(score, 1.0), 2)


def missing_of(event: CalendarEvent) -> list[str]:
    """Fields the parser could not find (never invented)."""
    missing: list[str] = []
    if not event.title:
        missing.append("title")
    if event.date is None:
        missing.append("date")
    if not event.is_all_day:
        if event.start_time is None:
            missing.append("start_time")
        if event.end_time is None:
            missing.append("end_time")
    if not event.location:
        missing.append("location")
    return missing


def _resolve_overnight(event: CalendarEvent, clock_text: str = "") -> None:
    if (event.date and event.date < dt.date.max and not event.end_date
            and event.start_time and event.end_time
            and (time_parser.explicit_next_day(clock_text or event.source_text)
                 or time_parser.overnight(event.start_time.hour, event.end_time.hour))):
        event.end_date = event.date + dt.timedelta(days=1)


def finalize(event: CalendarEvent, title_reliable: bool = True) -> CalendarEvent:
    """Recompute missing fields and confidence after a later stage (e.g. the timeline) changed the event."""
    _resolve_overnight(event)
    event.missing_fields = missing_of(event)
    event.confidence = _confidence(event, "date" in event.ambiguous_fields,
                                   "start_time" in event.ambiguous_fields and not event.is_all_day,
                                   title_reliable, bool(event.end_time))
    return event


def _times_over_days(work: str, dates: date_parser.DateMatch, times: time_parser.TimeMatch,
                     warnings: list[str]) -> tuple[time_parser.TimeMatch, bool]:
    """An event over several days: "12/20 09:00 到 12/22 17:00" starts and ends at those times.

    Times only after the last day ("12/20-12/22 09:00-17:00") may mean every day, which is a recurring event: then it
    is one all-day event, flagged for confirmation. Returns (times, made all-day).
    """
    if not (times.start or times.end):
        return times, False
    cut = dates.separator_at
    first = time_parser.find_time(work[:cut], dates.period_hint)
    last = time_parser.find_time(" " * cut + work[cut:], dates.period_hint)
    if first.start:                      # the end time, if any, is on the last day
        both = time_parser.TimeMatch(start=first.start, end=last.start, spans=first.spans + last.spans,
                                     ambiguous=first.ambiguous or last.ambiguous,
                                     warnings=first.warnings + last.warnings, text=first.text)
        return both, False
    warnings.append(f"“{times.text}” may mean every day of “{dates.text}” to “{dates.end_text}”; "
                    "recurring events are not supported, so one all-day event over these days is created. "
                    "Set a start and end time if you want them.")
    return time_parser.TimeMatch(spans=times.spans), True


_NAME_LIKE = re.compile(r"[A-Za-z㐀-鿿]")


def _headline(text: str, normalized: str, work: str) -> Optional[tuple[tuple[int, int], str, str]]:
    """The first line of a text that goes on below it, when nothing in it was read as a date, time or place:
    event pages start with the name ("2026 展昭高雄寵物用品展-獨霸場", "LOOK! KEELUNG｜基隆不打羊！…").

    Returns (its span, the line normalized, the line as written), or None.
    """
    if "\n" not in normalized:
        return None
    end = normalized.index("\n")
    line = normalized[:end].strip()
    if work[:end] != normalized[:end] or not 2 <= len(line) <= 80 or not _NAME_LIKE.search(line) \
            or lexicon.LABEL_RE.match(line):
        return None
    written = next((raw.strip() for raw in text.splitlines() if normalize(raw)), line)
    return (0, end), line, (written if normalize(written) == line else line)


_LOCAL_TIMESTAMP = re.compile(
    r"(?<!\S)(?P<y>(?:19|20)\d{2})(?P<sep>-?)(?P<mo>\d{2})(?P=sep)(?P<d>\d{2})"
    r"T(?P<h>[01]\d|2[0-3])(?P<colon>:?)(?P<m>[0-5]\d)(?:(?P=colon)00)?(?=$|[\s,;。])")


def expand_local_timestamp(text: str, *, time_field: bool = False) -> str:
    """Separate local dates and times; do not reinterpret UTC, offsets or IDs."""
    if time_field and re.fullmatch(r"\d{12}", text):
        # Without T, only accept a complete time field, never a number in prose.
        candidate = text[:8] + "T" + text[8:]
        expanded = expand_local_timestamp(candidate)
        return text if expanded == candidate else expanded
    if "T" not in text:
        return text

    def expand(m: re.Match) -> str:
        try:
            day = dt.date(int(m["y"]), int(m["mo"]), int(m["d"]))
        except ValueError:
            return m[0]
        return f"{day.isoformat()} {m['h']}:{m['m']}"

    return _LOCAL_TIMESTAMP.sub(expand, text)


def parse_event(text: str, now: dt.datetime, *, agenda_item: bool = False,
                agenda_period: Optional[str] = None) -> CalendarEvent:
    """Extract an event from selected text. ``now`` must be timezone-aware (Asia/Taipei by default)."""
    work = expand_local_timestamp(normalize(text[: config.MAX_SELECTION_CHARS]))
    normalized = work
    warnings: list[str] = []

    # Links and e-mail addresses are lifted out first so digits/dots inside them are never read as dates/times.
    urls = contact_parser.find_urls(work)
    work = mask_spans(work, [span for _, span in urls])
    emails = contact_parser.find_emails(work)
    work = mask_spans(work, [span for _, span in emails])
    guests = list(dict.fromkeys(e for e, _ in emails))

    dates = date_parser.find_date(work, now, agenda_item=agenda_item)
    work = mask_spans(work, dates.spans)
    warnings.extend(dates.warnings)
    choices = []
    if dates.alternatives:
        days = "、".join(day.isoformat() for day in dates.alternatives)
        choices.append(f"候選日期：{dates.text}（{days}）")

    all_day = lexicon.ALL_DAY_RE.search(work)
    if all_day:
        work = mask_spans(work, [all_day.span()])
    period_all_day = False

    # A new explicit date starts a new group, even on a timed row.
    period = dates.period_hint if dates.spans else agenda_period
    times = time_parser.find_time(work, period,
                                  allow_noon=not all_day and (agenda_item or dates.date is not None))
    several_days_all_day = False
    daily_hours = ""
    if dates.end_date and not all_day:
        found_times = times
        times, several_days_all_day = _times_over_days(work, dates, times, warnings)
        if several_days_all_day:
            daily_hours = found_times.text          # kept in the description: "10:00AM ~ 6:00PM"
    options = choice_span(work, times.spans)
    if options and not all_day:
        choices.append("候選時間：" + work[options[0]:times.spans[-1][1]].strip())
        times = time_parser.TimeMatch(spans=[options], ambiguous=True,
                                      warnings=["Choose a proposed time and check AM/PM."])
    if not all_day and not dates.spans and not times.spans:
        offset = time_parser.interval_in(work, duration=False)
        base = now.replace(tzinfo=None, second=0, microsecond=0)
        if offset and dt.datetime.max - base >= offset[0]:
            delta, span = offset
            start = base + delta
            dates.date, times.start = start.date(), start.time()
            times.spans.append(span)
    if not all_day and dates.date and times.start and not (times.end or dates.end_date or times.ambiguous):
        duration = time_parser.interval_in(work, duration=True)
        base = dt.datetime.combine(dates.date, times.start)
        if duration and dt.datetime.max - base >= duration[0]:
            delta, span = duration
            finish = base + delta
            times.end = finish.time()
            if finish.date() != dates.date:
                dates.end_date = finish.date()
            times.spans.append(span)
    work = mask_spans(work, times.spans)
    warnings.extend(times.warnings)
    if dates.all_day_hint and not options and not all_day and not (times.start or times.end):
        period_all_day = True          # "月底前完成專案": no time of day, so an all-day event (flagged for confirmation)
    if all_day and (times.start or times.end):
        warnings.append("Marked all-day; the time found in the text was ignored.")

    location = location_parser.find_location(work)
    headline = _headline(text[: config.MAX_SELECTION_CHARS], normalized, mask_spans(work, [location.span]) if location.span else work)
    if not location.location:           # a line that is only a place: "高雄展覽館", "基隆市仁愛區新店里忠一路3-2號"
        location = location_parser.find_place_line(work, skip=headline[0] if headline else None)
    if location.span:
        work = mask_spans(work, [location.span])
        if location.note:
            choices.append(location.note)

    recurring = lexicon.RECURRING_RE.search(text)
    if recurring:
        warnings.append(f"“{recurring.group(0)}” looks recurring; recurring events are not supported, "
                        "so only a single event will be created.")

    bracketed = event_title_parser.extract_bracket_title(work)
    title = bracketed or event_title_parser.extract_title(work)
    if headline and not bracketed and (not title.reliable or title.title in headline[1]):
        rest = event_title_parser.extract_title(mask_spans(work, [headline[0]]))
        title = event_title_parser.TitleResult(event_title_parser.headline_title(headline[2]),
                                               "; ".join(p for p in (rest.title, rest.description) if p), True)
    if not agenda_item and (invited := event_title_parser.invited_title(text)):
        notes = [p for p in (title.title, *title.description.split("; ")) if p and normalize(invited) not in p]
        title = event_title_parser.TitleResult(invited, "; ".join(notes), True)
    if title.title.endswith(")") and "（" in text:
        written = title.title.replace("(", "（").replace(")", "）")
        if written in text and title.title not in text:
            title.title = written
    if daily_hours:
        title.description = "\n".join(p for p in (daily_hours, title.description) if p)
    if title.title and not title.reliable:
        warnings.append("No event keyword found; the title was guessed from the remaining text.")

    description = "\n".join(part for part in (*choices, title.description, *dict.fromkeys(u for u, _ in urls)) if part)
    if guests:
        warnings.append(f"Found {len(guests)} e-mail address(es) in the text and added them as guests. "
                        "Remove any you do not want to invite.")
    event = CalendarEvent(
        title=title.title,
        date=dates.date,
        date_period=dates.text if dates.period_only else "",
        start_time=None if all_day else times.start,
        end_time=None if all_day else times.end,
        location=location.location,
        description=description,
        attendees=guests,
        is_all_day=bool(all_day) or period_all_day or several_days_all_day or bool(dates.end_date and not (times.start or times.end)),
        warnings=warnings,
        end_date=dates.end_date,
    )
    if event.is_all_day:
        event.start_time = event.end_time = None
    if guests:
        event.ambiguous_fields.add("attendees")   # never invite people the user has not reviewed
    if dates.ambiguous or several_days_all_day:
        event.ambiguous_fields.add("date")
    if times.ambiguous and not all_day and not period_all_day:
        event.ambiguous_fields.add("start_time")
    _resolve_overnight(event, times.text)
    event.confidence = _confidence(event, dates.ambiguous, times.ambiguous and not all_day and not period_all_day,
                                   title.reliable, bool(event.end_time))

    if not event.title:
        event.missing_fields.append("title")
    if event.date is None:
        event.missing_fields.append("date")
    if not event.is_all_day:
        if event.start_time is None:
            event.missing_fields.append("start_time")
        if event.end_time is None:
            event.missing_fields.append("end_time")
    if not event.location:
        event.missing_fields.append("location")
    log.info("Parsed event (confidence %.2f, missing: %s)", event.confidence, ",".join(event.missing_fields))
    return event
