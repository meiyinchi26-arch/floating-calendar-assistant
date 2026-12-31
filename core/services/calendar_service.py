"""Google Calendar API: list calendars, create events (Events.insert) without duplicates and move existing ones.

Duplicate protection: every creation attempt uses a client-chosen event id derived from the event
content plus a per-capture nonce. Retrying after a timeout re-sends the *same* id, so if the first
request actually succeeded Google answers 409 and we return the existing event instead of creating
a second one. Editing the event changes the id (it is a different event).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from core import config
from core.models.calendar_event import CalendarEvent
from core.services.date_parser import get_timezone

log = logging.getLogger(__name__)


_NON_PERSON_DOMAINS = ("group.calendar.google.com", "resource.calendar.google.com", "group.v.calendar.google.com")
_MAX_PAGES = 20          # of events, per calendar: never read on forever


class CalendarError(Exception):
    """Calendar request failed; the message is safe to show to the user."""


class CalendarAuthError(CalendarError):
    """Credentials were rejected: the user must sign in again."""


@dataclass(frozen=True)
class CalendarInfo:
    id: str
    name: str
    primary: bool = False


@dataclass(frozen=True)
class BatchResult:
    """Outcome of one event in a batch: ``created`` is set on success, otherwise ``error`` says why."""
    key: int
    created: Optional["CreatedEvent"] = None
    error: str = ""
    needs_signin: bool = False
    attempted: bool = True


@dataclass(frozen=True)
class CreatedEvent:
    event_id: str
    html_link: str
    already_existed: bool = False
    updated: bool = False          # an event that was there got a new time


@dataclass(frozen=True)
class Update:
    """Give this event the time and place of a draft instead of creating a new one."""
    calendar_id: str
    event_id: str
    etag: str                      # of the event as the user saw it
    notify: bool = False           # let Google e-mail the guests
    minutes: Optional[int] = None  # its length, used when the draft has no end time


def make_event_id(event: CalendarEvent, calendar_id: str, nonce: str) -> str:
    """Deterministic Google event id (lowercase hex, 5-1024 chars is valid) for this content + nonce."""
    content = {k: v for k, v in event.to_dict().items() if k != "source_text"}   # where it was read from is not content
    canonical = json.dumps([calendar_id, nonce, content], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:40]


def build_event_body(event: CalendarEvent, timezone: str = config.DEFAULT_TIMEZONE,
                     default_duration_minutes: int = config.DEFAULT_DURATION_MINUTES) -> dict[str, Any]:
    """Convert a validated CalendarEvent into an Events.insert request body."""
    if event.date is None or not event.title.strip():
        raise CalendarError("The event needs a title and a date.")
    body: dict[str, Any] = {"summary": event.title.strip()}
    if event.location.strip():
        body["location"] = event.location.strip()
    if event.description.strip():
        body["description"] = event.description.strip()

    if event.is_all_day:
        body["start"] = {"date": event.date.isoformat()}
        body["end"] = {"date": (event.last_date + dt.timedelta(days=1)).isoformat()}  # end date is exclusive
    else:
        if event.start_time is None:
            raise CalendarError("The event needs a start time (or mark it as all-day).")
        start = dt.datetime.combine(event.date, event.start_time)
        end = dt.datetime.combine(event.last_date, event.end_time) if event.end_time else \
            start + dt.timedelta(minutes=default_duration_minutes)
        if end <= start:
            raise CalendarError("The end time must be after the start time.")
        body["start"] = {"dateTime": start.isoformat(timespec="seconds"), "timeZone": timezone}
        body["end"] = {"dateTime": end.isoformat(timespec="seconds"), "timeZone": timezone}

    body["reminders"] = {"useDefault": False,
                         "overrides": [{"method": "popup", "minutes": int(max(0, min(event.reminder_minutes, 40320)))}]}
    if event.color_id:
        body["colorId"] = event.color_id
    if event.attendees:
        body["attendees"] = [{"email": a} for a in event.attendees]
    return body


def _status_of(exc: Exception) -> Optional[int]:
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _reason_of(exc: Exception) -> str:
    try:
        return json.loads(exc.content.decode("utf-8"))["error"]["errors"][0]["reason"]  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return ""


def _is_transient(exc: Exception) -> bool:
    status = _status_of(exc)
    if status is not None:
        return status in (500, 502, 503, 504) or (status == 403 and _reason_of(exc) in
                                                   ("rateLimitExceeded", "userRateLimitExceeded"))
    return isinstance(exc, (socket.timeout, TimeoutError, ConnectionError, OSError))


class CalendarService:
    """Thin wrapper over the Calendar v3 API. ``service`` is injectable for tests."""

    def __init__(self, service_factory: Callable[[], Any], sleep: Callable[[float], None] = time.sleep,
                 max_attempts: int = 3) -> None:
        self._factory = service_factory
        self._service: Any = None
        self._sleep = sleep
        self._max_attempts = max_attempts

    def _api(self) -> Any:
        if self._service is None:
            self._service = self._factory()
        return self._service

    def reset(self) -> None:
        """Drop the cached client (e.g. after signing in or out)."""
        self._service = None

    # -- error translation ------------------------------------------------------------
    def _translate(self, exc: Exception) -> CalendarError:
        status = _status_of(exc)
        reason = _reason_of(exc)
        if status == 401:
            return CalendarAuthError("Google rejected the sign-in. Please sign in again.")
        if status == 403 and reason in ("insufficientPermissions", "accessNotConfigured"):
            if reason == "accessNotConfigured":
                return CalendarError("The Google Calendar API is not enabled for your Google Cloud project "
                                     "(see docs/GOOGLE_SETUP.md, step 2).")
            return CalendarAuthError("The app lacks calendar permission. Sign out and sign in again, allowing access.")
        if status == 403 and reason in ("rateLimitExceeded", "userRateLimitExceeded"):
            return CalendarError("Google rate limit reached. Please try again in a minute.")
        if status == 403:
            return CalendarError("Google refused the request (no permission for this calendar).")
        if status == 404:
            return CalendarError("The selected calendar was not found. Pick another calendar.")
        if status == 400:
            return CalendarError("Google rejected the event data. Check the date, time and guests.")
        if status is not None:
            return CalendarError(f"Google Calendar returned an error ({status}).")
        return CalendarError("Could not reach Google Calendar. Check your network connection.")

    def _call(self, request_factory: Callable[[], Any]) -> Any:
        """Execute with retries on transient failures. Safe for inserts because the event id is fixed."""
        last: Optional[Exception] = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                return request_factory().execute()
            except Exception as exc:  # noqa: BLE001
                last = exc
                if not _is_transient(exc) or attempt == self._max_attempts:
                    raise
                log.info("Transient Google error (%s); retry %d", type(exc).__name__, attempt)
                self._sleep(2 ** (attempt - 1))
        raise last  # pragma: no cover

    # -- public API ---------------------------------------------------------------------
    def list_calendars(self, min_access_role: str = "writer") -> list[CalendarInfo]:
        """Calendars the user can add events to (or, with "reader", can see), primary first."""
        try:
            items: list[dict] = []
            token: Optional[str] = None
            while True:
                resp = self._call(lambda: self._api().calendarList().list(
                    minAccessRole=min_access_role, pageToken=token, showHidden=False))
                items.extend(resp.get("items", []))
                token = resp.get("nextPageToken")
                if not token:
                    break
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._translate(exc) from exc
        calendars = [CalendarInfo(i["id"], i.get("summaryOverride") or i.get("summary") or i["id"],
                                  bool(i.get("primary")))
                     for i in items]
        calendars.sort(key=lambda c: (not c.primary, c.name.lower()))
        return calendars

    def account_email(self) -> str:
        """The address of the signed-in account: it is the id of its primary calendar, so no other permission is needed."""
        try:
            return self._call(lambda: self._api().calendarList().get(calendarId="primary"))["id"]
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._translate(exc) from exc

    def events_between(self, calendar_id: str, start: dt.datetime, end: dt.datetime, fields: str,
                       max_events: int = 500) -> list[dict]:
        """Events of one calendar that overlap [start, end), recurring ones as single occurrences. Read-only."""
        items: list[dict] = []
        token: Optional[str] = None
        try:
            for _ in range(_MAX_PAGES):                # a page may be empty although more follow
                resp = self._call(lambda: self._api().events().list(
                    calendarId=calendar_id, singleEvents=True, orderBy="startTime", pageToken=token,
                    timeMin=start.isoformat(), timeMax=end.isoformat(),
                    maxResults=min(250, max_events - len(items)), fields=fields))
                items.extend(resp.get("items", []))
                token = resp.get("nextPageToken")
                if not token or len(items) >= max_events:
                    break
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._translate(exc) from exc
        return items

    def recent_attendees(self, calendar_id: str = "primary", days: int = 180, max_events: int = 500,
                         now: Optional[dt.datetime] = None) -> list[tuple[str, str, int]]:
        """Guests of recent events as (email, display name, number of events), most frequent first.

        Read-only and covered by the calendar.events scope. Yourself, rooms/resources and group
        calendars are skipped.
        """
        now = now or dt.datetime.now(dt.timezone.utc)
        counts: dict[str, int] = {}
        names: dict[str, str] = {}
        events = self.events_between(
            calendar_id, now - dt.timedelta(days=days), now + dt.timedelta(days=30),
            "nextPageToken,items(attendees(email,displayName,self,resource))", max_events)
        for item in events:
            for who in {a.get("email", "").lower(): a for a in item.get("attendees", [])}.values():
                email = who.get("email", "").lower()
                if not email or who.get("self") or who.get("resource") or email.endswith(_NON_PERSON_DOMAINS):
                    continue
                counts[email] = counts.get(email, 0) + 1
                if who.get("displayName") and email not in names:
                    names[email] = who["displayName"]
        return sorted(((e, names.get(e, ""), n) for e, n in counts.items()), key=lambda r: (-r[2], r[0]))

    def create_event(self, event: CalendarEvent, calendar_id: str = "primary", *, nonce: str,
                     timezone: str = config.DEFAULT_TIMEZONE,
                     default_duration_minutes: int = config.DEFAULT_DURATION_MINUTES) -> CreatedEvent:
        """Insert the event. Re-calling with the same content and nonce never creates a second event."""
        get_timezone(timezone)  # fail early on an invalid zone name
        body = build_event_body(event, timezone, default_duration_minutes)
        event_id = make_event_id(event, calendar_id, nonce)
        body["id"] = event_id
        send_updates = "all" if (event.attendees and event.send_invitations) else "none"
        try:
            created = self._call(lambda: self._api().events().insert(
                calendarId=calendar_id, body=body, sendUpdates=send_updates))
            return CreatedEvent(created.get("id", event_id), created.get("htmlLink", ""))
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            if _status_of(exc) == 409:   # same id already exists: an earlier attempt succeeded
                return self._existing(calendar_id, event_id)
            raise self._translate(exc) from exc

    def update_event(self, event: CalendarEvent, update: Update, *, timezone: str = config.DEFAULT_TIMEZONE,
                     default_duration_minutes: int = config.DEFAULT_DURATION_MINUTES) -> CreatedEvent:
        """Move an existing event to the time of ``event``, and to its place if it has one. Nothing else is changed.

        Only if the event is still as the user saw it (its etag). Trying again after a lost answer is safe.
        """
        tz = get_timezone(timezone)
        wanted = build_event_body(event, timezone, update.minutes or default_duration_minutes)
        # Between all-day and timed the other kind of value has to be cleared.
        cleared = {"date": None, "dateTime": None, "timeZone": None}
        body = {"start": {**cleared, **wanted["start"]}, "end": {**cleared, **wanted["end"]}}
        if "location" in wanted:
            body["location"] = wanted["location"]

        def request() -> Any:
            req = self._api().events().patch(calendarId=update.calendar_id, eventId=update.event_id, body=body,
                                             sendUpdates="all" if update.notify else "none")
            req.headers["If-Match"] = update.etag
            return req

        try:
            if not update.etag:
                raise CalendarError("The event to change could not be identified. Please try again.")
            got = self._call(request)
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            status = _status_of(exc)
            if status == 412:            # changed since: by someone else, or by an earlier attempt whose answer was lost
                got = self._if_moved(update, wanted, tz)
                if got is None:
                    raise CalendarError("The event was changed in Google Calendar in the meantime, so it was left as it is. "
                                        "Please check it and try again.") from exc
            elif status in (404, 410):
                raise CalendarError("The event to change is no longer in Google Calendar. "
                                    "Choose “Create a new event” instead.") from exc
            else:
                raise self._translate(exc) from exc
        return CreatedEvent(got.get("id", update.event_id), got.get("htmlLink", ""), updated=True)

    def _if_moved(self, update: Update, wanted: dict, tz: dt.tzinfo) -> Optional[dict]:
        """The event if it already has the wanted time and place."""
        def moment(value: dict) -> Any:
            if value.get("dateTime"):
                at = dt.datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
                return at if at.tzinfo else at.replace(tzinfo=tz)
            return value.get("date")

        try:
            got = self._call(lambda: self._api().events().get(calendarId=update.calendar_id, eventId=update.event_id))
        except Exception as exc:  # noqa: BLE001
            raise self._translate(exc) from exc
        same = got.get("status") != "cancelled" and all(moment(got.get(k) or {}) == moment(wanted[k]) for k in ("start", "end")) \
            and wanted.get("location", got.get("location")) == got.get("location")
        return got if same else None

    def create_events(self, items: list[tuple[int, CalendarEvent]], calendar_id: str = "primary", *, nonce: str,
                      timezone: str = config.DEFAULT_TIMEZONE,
                      default_duration_minutes: int = config.DEFAULT_DURATION_MINUTES,
                      on_result: Optional[Callable[["BatchResult"], None]] = None,
                      updates: Optional[dict[int, Update]] = None) -> list[BatchResult]:
        """Create several events one by one, or change an existing one for the keys in ``updates``. One failure never stops or undoes the others.

        ``items`` are (key, event); the key is stable across retries and is part of the idempotency id, so
        pressing Confirm again after a partial failure cannot duplicate events that did get created
        (even identical-looking events stay distinct). A rejected sign-in stops the run: the remaining
        events are reported as not attempted so they can be retried after signing in again.
        """
        results: list[BatchResult] = []

        def record(result: BatchResult) -> None:
            results.append(result)
            if on_result is not None:
                on_result(result)

        stop_message = ""
        for key, event in items:
            if stop_message:
                record(BatchResult(key, error=stop_message, needs_signin=True, attempted=False))
                continue
            try:
                if updates and key in updates:
                    created = self.update_event(event, updates[key], timezone=timezone,
                                                default_duration_minutes=default_duration_minutes)
                else:
                    created = self.create_event(event, calendar_id, nonce=f"{nonce}:{key}", timezone=timezone,
                                                default_duration_minutes=default_duration_minutes)
                record(BatchResult(key, created=created))
            except CalendarAuthError as exc:
                stop_message = str(exc)
                record(BatchResult(key, error=stop_message, needs_signin=True))
            except CalendarError as exc:
                record(BatchResult(key, error=str(exc)))
            except Exception as exc:  # noqa: BLE001 - the others must still be attempted
                log.exception("Unexpected failure while creating event %s", key)
                record(BatchResult(key, error=str(exc) or "Unexpected error while creating the event."))
        return results

    def _existing(self, calendar_id: str, event_id: str) -> CreatedEvent:
        try:
            got = self._call(lambda: self._api().events().get(calendarId=calendar_id, eventId=event_id))
            return CreatedEvent(got.get("id", event_id), got.get("htmlLink", ""), already_existed=True)
        except Exception:  # noqa: BLE001 - it exists (409) even if we cannot fetch the link
            return CreatedEvent(event_id, "", already_existed=True)


def _bundled_discovery_document() -> str | None:
    """Calendar v3 description shipped with the app (core/services/data/calendar.v3.json).

    google-api-python-client otherwise carries description files for ~600 Google APIs (114 MB);
    the app only needs this one.  Returns None if the file is missing (then the library's own copy is used).
    """
    from pathlib import Path
    path = Path(__file__).resolve().parent / "data" / "calendar.v3.json"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def build_google_service(credentials: Any) -> Any:
    """Create the real Calendar v3 client (imported lazily so tests and imports stay light)."""
    from googleapiclient.discovery import build, build_from_document
    document = _bundled_discovery_document()
    if document is not None:
        return build_from_document(document, credentials=credentials)
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)
