"""Plain-text entry points for apps that are not written in Python (the Android app): text in, JSON out.

A *draft* is an event as the user is editing it: ``CalendarEvent.to_dict()``, plus ``guests_text`` (the guests field as
typed, replaces ``attendees``), ``acknowledged`` ("I've checked the highlighted values") and, if the text says the event was
moved, ``moved_from``: its old ``[date, time]``, either of them possibly null.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from core import config
from core.models.calendar_event import CalendarEvent
from core.models.event_colors import normalize as normalize_color
from core.services import conflicts as conflict_check
from core.services import event_parser
from core.services import similar as similar_events
from core.services.calendar_service import BatchResult, CalendarAuthError, CalendarError, CalendarService, Update
from core.services.capture_parser import parse_capture
from core.services.contact_parser import parse_guest_list
from core.services.date_parser import now_in_timezone
from core.services.event_validator import ValidationResult, apply_defaults, validate
from core.services.google_rest import RestClient
from core.services.timeline_parser import parse_events
from core.storage.accounts import AccountList
from core.storage.settings import Settings, validate_settings

_settings_lock = threading.Lock()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _check_dict(check: ValidationResult) -> dict:
    return {"is_valid": check.is_valid, "errors": check.errors, "warnings": check.warnings,
            "missing": check.missing_essential, "invalid_fields": sorted(check.invalid_fields)}


def _read_draft(draft: dict) -> tuple[CalendarEvent, list[str]]:
    event, bad = CalendarEvent.from_dict(draft), []
    if "guests_text" in draft:
        event.attendees, bad_guests = parse_guest_list(draft["guests_text"])
        bad = ["attendees"] if bad_guests else []
    if event.is_all_day:
        event.start_time = event.end_time = None
    if draft.get("moved_from"):
        day, clock = draft["moved_from"]
        event.moved_from = (dt.date.fromisoformat(day) if day else None, dt.time.fromisoformat(clock) if clock else None)
    return event, bad


def _moved_dict(event: CalendarEvent) -> dict:
    if not event.moved_from:
        return {}
    day, clock = event.moved_from
    return {"moved_from": [day.isoformat() if day else None, clock.strftime("%H:%M") if clock else None]}


def _read_text(text: str, now: dt.datetime, duration_minutes: int) -> list[CalendarEvent]:
    """The events as on Windows. If there are none, what was read is still offered, to be completed and confirmed."""
    events = parse_capture(text, now, duration_minutes)
    if not events:
        events = parse_events(text, now)
        for event in events:
            event.ambiguous_fields.add("title")
            event.warnings.append("No event was recognized in this text. Please check everything before creating it.")
            event_parser.finalize(event)
    return events


def parse(text: str, now_iso: Optional[str] = None, timezone: str = config.DEFAULT_TIMEZONE,
          duration_minutes: int = config.DEFAULT_DURATION_MINUTES,
          reminder_minutes: int = config.DEFAULT_REMINDER_MINUTES, color_id: str = "") -> str:
    """Return a JSON list of events: ``CalendarEvent.to_dict()`` plus ``validation``. Blank text gives ``[]``.

    ``now_iso`` fixes the reference time (tests); normally it is the current time in ``timezone``.
    """
    now = dt.datetime.fromisoformat(now_iso) if now_iso else now_in_timezone(timezone)
    result = []
    for event in _read_text(text, now, duration_minutes)[:config.MAX_EVENTS_PER_CAPTURE]:
        apply_defaults(event, duration_minutes, reminder_minutes, color_id)
        result.append({**event.to_dict(), **_moved_dict(event), "validation": _check_dict(validate(event, now.date()))})
    return _dumps(result)


def check(draft_json: str, timezone: str = config.DEFAULT_TIMEZONE) -> str:
    """Validate an edited draft; returns the same ``validation`` object as ``parse``."""
    draft = json.loads(draft_json)
    event, bad = _read_draft(draft)
    return _dumps(_check_dict(validate(event, now_in_timezone(timezone).date(), bad, bool(draft.get("acknowledged")))))


def list_calendars(token: str) -> str:
    """Return ``{"calendars": [{id, name, primary}], "error": "", "needs_signin": false}``."""
    try:
        found = CalendarService(lambda: RestClient(token)).list_calendars()
    except CalendarError as exc:
        return _dumps({"calendars": [], "error": str(exc), "needs_signin": isinstance(exc, CalendarAuthError)})
    return _dumps({"calendars": [{"id": c.id, "name": c.name, "primary": c.primary} for c in found],
                   "error": "", "needs_signin": False})


def conflicts(token: str, drafts_json: str, timezone: str = config.DEFAULT_TIMEZONE,
              duration_minutes: int = config.DEFAULT_DURATION_MINUTES) -> str:
    """What overlaps the drafts (a JSON list of ``{"key": int, "draft": {...}}``), in all the user's calendars.

    Returns ``{"conflicts": {"<key>": [{title, calendar, same_text, all_day, when, start, end, event_id}]}, "unchecked": [names],
    "error": "", "needs_signin": false}``. A draft without a date or time is left out. Nothing is changed in Google.
    """
    items = [(entry["key"], _read_draft(entry["draft"])[0]) for entry in json.loads(drafts_json)]
    tz = ZoneInfo(timezone)
    try:
        report = conflict_check.check(CalendarService(lambda: RestClient(token)), items, timezone, duration_minutes)
    except CalendarError as exc:
        return _dumps({"conflicts": {}, "unchecked": [], "error": str(exc),
                       "needs_signin": isinstance(exc, CalendarAuthError)})
    return _dumps({"conflicts": {str(k): [{**c.to_dict(tz), "event_id": c.event_id} for c in v] for k, v in report.clashes.items()},
                   "unchecked": report.unchecked, "error": "", "needs_signin": False})


def similar(token: str, drafts_json: str, timezone: str = config.DEFAULT_TIMEZONE) -> str:
    """Events in the user's calendars that the drafts (as for ``conflicts``) may be a new time for.

    Returns ``{"similar": {"<key>": [{event_id, calendar_id, etag, title, calendar, all_day, when, guests, recurring,
    editable, minutes}]}, "error": "", "needs_signin": false}``. Nothing is changed in Google.
    """
    items = [(entry["key"], _read_draft(entry["draft"])[0]) for entry in json.loads(drafts_json)]
    tz = ZoneInfo(timezone)
    try:
        found = similar_events.find(CalendarService(lambda: RestClient(token)), items, timezone)
    except CalendarError as exc:
        return _dumps({"similar": {}, "error": str(exc), "needs_signin": isinstance(exc, CalendarAuthError)})
    return _dumps({"similar": {str(key): [
        {**m.event.to_dict(tz), "event_id": m.event_id, "calendar_id": m.calendar_id, "etag": m.etag, "guests": m.guests,
         "recurring": m.recurring, "editable": m.editable, "minutes": m.minutes} for m in matches]
        for key, matches in found.items()}, "error": "", "needs_signin": False})


def _result_dict(r: BatchResult) -> dict:
    return {"key": r.key,
            "status": ("moved" if r.created.updated else "exists" if r.created.already_existed else "created") if r.created
            else ("failed" if r.attempted else "skipped"),
            "link": r.created.html_link if r.created else "",
            "error": r.error, "needs_signin": r.needs_signin}


def create_events(token: str, drafts_json: str, calendar_id: str, nonce: str,
                  timezone: str = config.DEFAULT_TIMEZONE,
                  duration_minutes: int = config.DEFAULT_DURATION_MINUTES,
                  on_result: Optional[Callable[[str], Any]] = None) -> str:
    """Create the confirmed drafts, a JSON list of ``{"key": int, "draft": {...}}``.

    With ``"update": {calendar_id, event_id, etag, notify, minutes}`` that event (from ``similar``) gets the time and place
    of the draft instead, and the status is moved. Returns one ``{key, status, link, error, needs_signin}`` each; ``status`` is created, exists (an earlier attempt had
    worked), failed or skipped (not tried). Use the same ``nonce`` and keys when trying again: nothing is created twice.
    ``on_result`` gets each of them as JSON as soon as it is known. Nothing at all is sent if a draft is not valid.
    """
    items, updates = [], {}
    today = now_in_timezone(timezone).date()
    for entry in json.loads(drafts_json):
        event, bad = _read_draft(entry["draft"])
        if not validate(event, today, bad, bool(entry["draft"].get("acknowledged"))).is_valid:
            raise ValueError(f"Draft {entry['key']} is not ready to be created")
        items.append((entry["key"], event))
        if entry.get("update"):
            updates[entry["key"]] = Update(**entry["update"])
    results = CalendarService(lambda: RestClient(token)).create_events(
        items, calendar_id, nonce=nonce, timezone=timezone, default_duration_minutes=duration_minutes, updates=updates,
        on_result=(lambda r: on_result(_dumps(_result_dict(r)))) if on_result else None)
    return _dumps([_result_dict(r) for r in results])


def load_settings(settings_path: str) -> str:
    """The fields of ``Settings``, plus ``timezones``: the ones to offer, and ``accounts_known``: false if the user may
    have signed in with a version that did not write down the account."""
    settings = Settings.load(Path(settings_path))
    known = settings.accounts is not None
    AccountList(settings).write_to(settings)
    zones = list(config.COMMON_TIMEZONES)
    if settings.timezone not in zones:
        zones.insert(0, settings.timezone)
    return _dumps({**asdict(settings), "timezones": zones, "accounts_known": known})


def save_settings(settings_path: str, changes_json: str) -> None:
    """Change only the given fields. Raises ValueError, and saves nothing, if a value is not allowed."""
    with _settings_lock:                  # two screens of the app can save at the same time
        settings = Settings.load(Path(settings_path))
        known = asdict(settings)
        for name, value in json.loads(changes_json).items():
            if name not in known:
                raise ValueError(f"Unknown setting {name!r}")
            setattr(settings, name, value)
        errors = validate_settings(settings.timezone, settings.default_duration_minutes, settings.reminder_minutes)
        if errors:
            raise ValueError(" ".join(errors.values()))
        settings.default_color_id = normalize_color(settings.default_color_id)
        settings.save(Path(settings_path))


def _change_accounts(settings_path: str, change: Callable[[AccountList], None]) -> str:
    with _settings_lock:
        settings = Settings.load(Path(settings_path))
        accounts = AccountList(settings)
        change(accounts)
        accounts.write_to(settings)
        settings.save(Path(settings_path))
    return load_settings(settings_path)


def add_account(settings_path: str, email: str) -> str:
    """Remember the account and select it. Like the next three, returns the same as ``load_settings``."""
    return _change_accounts(settings_path, lambda accounts: accounts.add(email))


def select_account(settings_path: str, email: str) -> str:
    return _change_accounts(settings_path, lambda accounts: accounts.select(email))


def remove_account(settings_path: str, email: str) -> str:
    return _change_accounts(settings_path, lambda accounts: accounts.remove(email))


def choose_calendar(settings_path: str, email: str, calendar_id: str) -> str:
    """The calendar to use for this account, which becomes the one used last."""
    def change(accounts: AccountList) -> None:
        if email in accounts.emails:                           # else: signed out on another screen of the app
            accounts.select(email)
            accounts.choose_calendar(calendar_id)
    return _change_accounts(settings_path, change)
