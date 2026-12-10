"""Orchestrates the rule-based parsers into one CalendarEvent. Fully local: no network, no AI service.

Pipeline: normalize -> dates -> times -> all-day -> location -> title/description -> confidence.
Each recognized expression is blanked out of the text before the next stage, so the title is
what remains after dates, times and locations are removed.
"""
from __future__ import annotations

import datetime as dt
import logging

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import contact_parser, date_parser, event_title_parser, lexicon, location_parser, time_parser
from core.services.text_preprocessor import mask_spans, normalize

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


def finalize(event: CalendarEvent, title_reliable: bool = True) -> CalendarEvent:
    """Recompute missing fields and confidence after a later stage (e.g. the timeline) changed the event."""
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


def parse_event(text: str, now: dt.datetime) -> CalendarEvent:
    """Extract an event from selected text. ``now`` must be timezone-aware (Asia/Taipei by default)."""
    work = normalize(text[: config.MAX_SELECTION_CHARS])
    warnings: list[str] = []

    # Links and e-mail addresses are lifted out first so digits/dots inside them are never read as dates/times.
    urls = contact_parser.find_urls(work)
    work = mask_spans(work, [span for _, span in urls])
    emails = contact_parser.find_emails(work)
    work = mask_spans(work, [span for _, span in emails])
    guests = list(dict.fromkeys(e for e, _ in emails))

    dates = date_parser.find_date(work, now)
    work = mask_spans(work, dates.spans)
    warnings.extend(dates.warnings)

    all_day = lexicon.ALL_DAY_RE.search(work)
    if all_day:
        work = mask_spans(work, [all_day.span()])
    period_all_day = False

    times = time_parser.find_time(work, dates.period_hint)
    several_days_all_day = False
    if dates.end_date and not all_day:
        times, several_days_all_day = _times_over_days(work, dates, times, warnings)
    work = mask_spans(work, times.spans)
    warnings.extend(times.warnings)
    if dates.all_day_hint and not all_day and not (times.start or times.end):
        period_all_day = True          # "月底前完成專案": no time of day, so an all-day event (flagged for confirmation)
    if all_day and (times.start or times.end):
        warnings.append("Marked all-day; the time found in the text was ignored.")

    location = location_parser.find_location(work)
    if location.span:
        work = mask_spans(work, [location.span])

    recurring = lexicon.RECURRING_RE.search(text)
    if recurring:
        warnings.append(f"“{recurring.group(0)}” looks recurring; recurring events are not supported, "
                        "so only a single event will be created.")

    title = event_title_parser.extract_title(work)
    if title.title and not title.reliable:
        warnings.append("No event keyword found; the title was guessed from the remaining text.")

    description = "\n".join(part for part in (title.description, *dict.fromkeys(u for u, _ in urls)) if part)
    if guests:
        warnings.append(f"Found {len(guests)} e-mail address(es) in the text and added them as guests. "
                        "Remove any you do not want to invite.")
    event = CalendarEvent(
        title=title.title,
        date=dates.date,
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
