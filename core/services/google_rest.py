"""A very small Google Calendar client that needs only Python's standard library (used on Android).

It offers the calls ``CalendarService`` makes, in the shape of google-api-python-client
(``client.events().insert(...).execute()``), so retries, duplicate protection and error messages are the same on
every platform. The desktop app uses Google's own library instead (``calendar_service.build_google_service``).
"""
from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from types import SimpleNamespace
from typing import Any, Optional

BASE_URL = "https://www.googleapis.com/calendar/v3"
TIMEOUT_SECONDS = 20


class HttpError(Exception):
    """An error answer from Google, with the attributes CalendarService reads from googleapiclient's HttpError."""

    def __init__(self, status: int, content: bytes) -> None:
        super().__init__(f"HTTP {status}")
        self.resp = SimpleNamespace(status=status)
        self.content = content


class _Request:
    def __init__(self, token: str, method: str, path: str, params: dict[str, Any], body: Optional[dict] = None) -> None:
        self._token, self._method, self._path, self._params, self._body = token, method, path, params, body
        self.headers: dict[str, str] = {}          # more headers to send, as with Google's own library

    def execute(self) -> dict:
        query = urllib.parse.urlencode({k: str(v).lower() if isinstance(v, bool) else v
                                        for k, v in self._params.items() if v is not None})
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json", **self.headers}
        data = None
        if self._body is not None:
            data = json.dumps(self._body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(BASE_URL + self._path + (f"?{query}" if query else ""), data, headers,
                                         method=self._method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            with exc:
                raise HttpError(exc.code, exc.read()) from None
        except (http.client.HTTPException, ValueError) as exc:      # cut off or garbled answer: worth another try
            raise ConnectionError(f"Unreadable answer ({type(exc).__name__})") from exc


def _quote(value: str) -> str:
    return urllib.parse.quote(value, safe="")


class _Events:
    def __init__(self, token: str) -> None:
        self._token = token

    def insert(self, *, calendarId: str, body: dict, **params: Any) -> _Request:  # noqa: N803 (Google's names)
        return _Request(self._token, "POST", f"/calendars/{_quote(calendarId)}/events", params, body)

    def patch(self, *, calendarId: str, eventId: str, body: dict, **params: Any) -> _Request:  # noqa: N803
        return _Request(self._token, "PATCH", f"/calendars/{_quote(calendarId)}/events/{_quote(eventId)}", params, body)

    def get(self, *, calendarId: str, eventId: str, **params: Any) -> _Request:  # noqa: N803
        return _Request(self._token, "GET", f"/calendars/{_quote(calendarId)}/events/{_quote(eventId)}", params)

    def list(self, *, calendarId: str, **params: Any) -> _Request:  # noqa: N803
        return _Request(self._token, "GET", f"/calendars/{_quote(calendarId)}/events", params)


class _CalendarList:
    def __init__(self, token: str) -> None:
        self._token = token

    def list(self, **params: Any) -> _Request:
        return _Request(self._token, "GET", "/users/me/calendarList", params)


class RestClient:
    def __init__(self, token: str) -> None:
        self._token = token

    def events(self) -> _Events:
        return _Events(self._token)

    def calendarList(self) -> _CalendarList:  # noqa: N802
        return _CalendarList(self._token)
