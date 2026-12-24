"""Calendar event data model shared by the parser, validator, UI and calendar service."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, fields
from typing import Optional


@dataclass
class CalendarEvent:
    """An event being prepared for creation.

    ``defaulted_fields``: values generated from user settings (e.g. "end_time", "reminder"),
    not extracted from the text.  ``ambiguous_fields``: values the parser had to interpret
    (e.g. "date", "start_time", "attendees") that the user must confirm.
    """

    title: str = ""
    date: Optional[dt.date] = None
    end_date: Optional[dt.date] = None                  # last day of an event over several days; None = same day
    start_time: Optional[dt.time] = None
    end_time: Optional[dt.time] = None
    location: str = ""
    description: str = ""
    attendees: list[str] = field(default_factory=list)  # guest e-mail addresses to invite
    send_invitations: bool = True                        # e-mail the invitation to guests
    is_all_day: bool = False
    reminder_minutes: int = 10
    source_text: str = ""                                # the original line(s) this event was read from
    color_id: str = ""                                   # Google colorId "1".."11"; "" = calendar default
    confidence: float = 0.0
    missing_fields: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    defaulted_fields: set[str] = field(default_factory=set)
    ambiguous_fields: set[str] = field(default_factory=set)
    # When the text says the event was moved: the old day and start as far as given. Not part of to_dict().
    moved_from: Optional[tuple[Optional[dt.date], Optional[dt.time]]] = None
    # Parser context only. A week or part of a month was mapped to a representative date.
    date_period: str = field(default="", repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict) -> "CalendarEvent":
        """The reverse of ``to_dict`` (missing keys get their defaults). Raises ValueError for a malformed date or time."""
        names = {f.name for f in fields(cls)} - {"moved_from", "date_period"}
        values = {k: v for k, v in data.items() if k in names and v is not None}
        for key, convert in (("date", dt.date.fromisoformat), ("end_date", dt.date.fromisoformat), ("start_time", dt.time.fromisoformat),
                             ("end_time", dt.time.fromisoformat), ("defaulted_fields", set), ("ambiguous_fields", set)):
            if key in values:
                values[key] = convert(values[key])
        return cls(**values)

    @property
    def last_date(self) -> Optional[dt.date]:
        """The day the event ends: ``end_date``, or ``date`` for an event within one day."""
        return self.end_date or self.date

    @property
    def several_days(self) -> bool:
        return self.date is not None and self.end_date is not None and self.end_date != self.date

    def to_dict(self) -> dict:
        """JSON-friendly representation (the unified parser output structure)."""
        return {
            "title": self.title,
            "date": self.date.isoformat() if self.date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "start_time": self.start_time.strftime("%H:%M") if self.start_time else None,
            "end_time": self.end_time.strftime("%H:%M") if self.end_time else None,
            "location": self.location or None,
            "description": self.description,
            "attendees": list(self.attendees),
            "send_invitations": self.send_invitations,
            "is_all_day": self.is_all_day,
            "confidence": self.confidence,
            "missing_fields": list(self.missing_fields),
            "warnings": list(self.warnings),
            "reminder_minutes": self.reminder_minutes,
            "color_id": self.color_id,
            "source_text": self.source_text,
            "defaulted_fields": sorted(self.defaulted_fields),
            "ambiguous_fields": sorted(self.ambiguous_fields),
        }
