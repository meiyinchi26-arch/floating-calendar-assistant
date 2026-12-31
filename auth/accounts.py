"""The Google accounts the user signed in with. Each has its own token, last calendar and guest suggestions.

Only the addresses are in the settings file; the tokens are in the Windows Credential Manager, one entry per account.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any, Callable

import config
from auth.google_auth import GoogleAuth, KeyringTokenStore, MemoryTokenStore
from core.storage.accounts import AccountList
from core.storage.guest_book import GuestBook
from desktop.settings import Settings

log = logging.getLogger(__name__)


class Accounts(AccountList):
    def __init__(self, settings: Settings, store: Callable[[str], Any] = KeyringTokenStore) -> None:
        super().__init__(settings)
        self._store = store

    # -- what belongs to one account ----------------------------------------------------
    def auth(self, email: str) -> GoogleAuth:
        return GoogleAuth(store=self._store(email))

    def guest_book(self) -> GuestBook:
        return GuestBook(self._guest_path(self.current))

    @staticmethod
    def _guest_path(email: str) -> Path:
        if not email:
            return config.app_data_dir() / "guest_book.json"
        return config.app_data_dir() / f"guest_book_{hashlib.sha256(email.encode()).hexdigest()[:16]}.json"

    def clear_guests(self) -> None:
        """Those of accounts that were signed out too."""
        for path in config.app_data_dir().glob("guest_book*.json"):
            GuestBook(path).clear()

    # -- changes ------------------------------------------------------------------------
    def sign_in(self, identify: Callable[[Any], str], account: str = "") -> str:
        """Ask in the browser, and keep the token under the account it is for: returns its address.

        The user may choose another account than the proposed one, so the answer comes from Google (``identify``).
        """
        waiting = MemoryTokenStore()
        email = identify(GoogleAuth(store=waiting).sign_in(account)).lower()
        self._store(email).save(waiting.load())
        return email

    def name_old_sign_in(self, email: str) -> str:
        """Move the token of a version before 1.3 to the account it turned out to be for."""
        old, email = self._store(""), email.lower()
        token = old.load()
        if token:
            self._store(email).save(token)
            old.clear()
        return email

    def add(self, email: str) -> None:
        """Make it the current account. The first one takes over the calendar and guests from before there were several."""
        if not self.emails:
            old, new = self._guest_path(""), self._guest_path(email)
            try:
                if old.is_file() and not new.exists():
                    old.rename(new)
            except OSError:
                log.warning("Could not take over the guest suggestions")
        super().add(email)
