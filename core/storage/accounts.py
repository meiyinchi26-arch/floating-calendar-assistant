"""The addresses of the Google accounts the user signed in with, the selected one, and the last calendar of each.

Only a list: the tokens are kept by the Windows Credential Manager or by Google Play services.
"""
from __future__ import annotations

from core.storage.settings import Settings


class AccountList:
    """``current`` is "" while there is no account, or only the nameless sign-in of a version before 1.3."""

    def __init__(self, settings: Settings) -> None:
        saved = settings.accounts if isinstance(settings.accounts, list) else []
        self.emails: list[str] = list(dict.fromkeys(e for e in saved if isinstance(e, str) and e))
        calendars = settings.calendar_ids if isinstance(settings.calendar_ids, dict) else {}
        self._calendars = {e: c for e, c in calendars.items() if e in self.emails and isinstance(c, str)}
        self._old_calendar = "primary" if self.emails else settings.calendar_id
        self.current = settings.account if settings.account in self.emails else next(iter(self.emails), "")

    def calendar_id(self) -> str:
        return self._calendars.get(self.current, "primary" if self.current else self._old_calendar)

    def select(self, email: str) -> None:
        if email in self.emails:
            self.current = email

    def choose_calendar(self, calendar_id: str) -> None:
        if self.current:
            self._calendars[self.current] = calendar_id
        else:
            self._old_calendar = calendar_id

    def add(self, email: str) -> None:
        """Make it the current account. The first one takes over the calendar from before there were several."""
        same = next((e for e in self.emails if e.lower() == email.lower()), None)
        if same is None:
            if not self.emails:
                self._calendars[email] = self._old_calendar
                self._old_calendar = "primary"
            self.emails.append(email)
        elif same != email:                                    # Android needs the address exactly as the phone has it
            self.emails[self.emails.index(same)] = email
            if same in self._calendars:
                self._calendars[email] = self._calendars.pop(same)
        self.current = email

    def remove(self, email: str) -> None:
        self.emails = [e for e in self.emails if e != email]
        self._calendars.pop(email, None)
        if self.current == email:
            self.current = next(iter(self.emails), "")

    def write_to(self, settings: Settings) -> None:
        settings.accounts, settings.account = list(self.emails), self.current
        settings.calendar_ids = dict(self._calendars)
        settings.calendar_id = self.calendar_id()
