"""Applies default settings to parsed events and validates their completeness."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Sequence

from core.models.calendar_event import CalendarEvent
from core.services.time_parser import default_end_time

LOW_CONFIDENCE = 0.6
_LABELS = {"date": "date", "end_date": "end date", "start_time": "start time", "end_time": "end time", "title": "title",
           "attendees": "guests"}


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_essential: list[str] = field(default_factory=list)   # blocks confirmation
    missing_optional: list[str] = field(default_factory=list)
    needs_confirmation: list[str] = field(default_factory=list)  # ambiguous values not yet acknowledged
    invalid_fields: set[str] = field(default_factory=set)         # UI highlight keys

    @property
    def is_valid(self) -> bool:
        return not self.errors and not self.missing_essential and not self.needs_confirmation


def apply_defaults(event: CalendarEvent, default_duration_minutes: int, default_reminder_minutes: int,
                   default_color_id: str = "") -> CalendarEvent:
    """Fill settings-based defaults and record which fields were generated, not extracted."""
    event.reminder_minutes = default_reminder_minutes
    event.color_id = default_color_id
    event.defaulted_fields.add("reminder")
    if not event.is_all_day and event.start_time and event.end_time is None and not event.several_days:
        end = default_end_time(event.start_time, default_duration_minutes)
        if end is not None:
            event.end_time = end
            event.defaulted_fields.add("end_time")
    return event


def validate(event: CalendarEvent, today: dt.date, format_errors: Sequence[str] = (),
             acknowledged: bool = False) -> ValidationResult:
    """Check required fields, ranges and sanity.

    ``format_errors``: keys of UI inputs that could not be parsed.
    ``acknowledged``: the user ticked "I've checked the highlighted values" for ambiguous fields.
    """
    result = ValidationResult()

    for key in format_errors:
        result.errors.append(f"Invalid {_LABELS.get(key, key.replace('_', ' '))} format")
        result.invalid_fields.add(key)

    def need(key: str) -> None:
        if key not in result.invalid_fields:
            result.missing_essential.append(_LABELS[key])
            result.invalid_fields.add(key)

    if not event.title.strip():
        need("title")
    if event.date is None:
        need("date")
    elif event.date < today:
        result.warnings.append("The date is in the past")

    several = event.several_days
    if event.date is not None and event.end_date is not None and event.end_date < event.date:
        result.errors.append("The end date must not be before the start date")
        result.invalid_fields.add("end_date")
        several = False

    if not event.is_all_day:
        if event.start_time is None:
            need("start_time")
        if event.end_time is None:
            if several:
                need("end_time")             # the default length would end on the first day
            elif event.start_time is not None and "end_time" not in result.invalid_fields:
                result.missing_optional.append("end time")
                result.warnings.append("No end time set")
        elif event.start_time is not None and event.date is not None and \
                dt.datetime.combine(event.last_date, event.end_time) <= dt.datetime.combine(event.date, event.start_time):
            result.errors.append("End time must be after start time")
            result.invalid_fields.add("end_time")

    if event.reminder_minutes < 0:
        result.errors.append("Reminder cannot be negative")
        result.invalid_fields.add("reminder")
    if event.confidence and event.confidence < LOW_CONFIDENCE:
        result.warnings.append("Low parsing confidence, please double-check")
    if not event.location.strip():
        result.missing_optional.append("location")
    if event.ambiguous_fields and not acknowledged:
        result.needs_confirmation = [_LABELS.get(k, k) for k in sorted(event.ambiguous_fields)]
    return result
