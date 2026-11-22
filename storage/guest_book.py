"""Local address book of people the user invites; powers the Guests suggestions.

Stored as JSON in %APPDATA%/FloatingCalendarAssistant/guest_book.json (e-mail, optional name, counters).
It never leaves the computer. ``used`` counts invitations sent through this app; ``seen`` is how many
recent calendar events included the person.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import config
from services.contact_parser import is_valid_email

log = logging.getLogger(__name__)
MAX_ENTRIES = 500


@dataclass(frozen=True)
class Suggestion:
    email: str
    name: str = ""

    @property
    def label(self) -> str:
        return f"{self.name}  <{self.email}>" if self.name else self.email


def _score(entry: dict) -> int:
    return entry["used"] * 3 + entry["seen"]


def _day(value: str) -> int:
    try:
        return dt.date.fromisoformat(value).toordinal()
    except (TypeError, ValueError):
        return 0


class GuestBook:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path or (config.app_data_dir() / "guest_book.json")
        self._entries: dict[str, dict] = {}
        self._load()

    def __len__(self) -> int:
        return len(self._entries)

    # -- persistence ------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.warning("Guest suggestions file is unreadable; starting empty")
            return
        if not isinstance(raw, dict):
            return
        for email, entry in raw.items():
            if isinstance(entry, dict) and is_valid_email(email):
                self._entries[email.lower()] = {
                    "name": entry["name"] if isinstance(entry.get("name"), str) else "",
                    "used": entry["used"] if isinstance(entry.get("used"), int) else 0,
                    "seen": entry["seen"] if isinstance(entry.get("seen"), int) else 0,
                    "last": entry["last"] if isinstance(entry.get("last"), str) else "",
                }

    def _save(self) -> None:
        try:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._entries, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            log.warning("Could not save guest suggestions")

    def _trim(self) -> None:
        if len(self._entries) > MAX_ENTRIES:
            keep = sorted(self._entries.items(), key=lambda kv: (_score(kv[1]), _day(kv[1]["last"])), reverse=True)
            self._entries = dict(keep[:MAX_ENTRIES])

    def _entry(self, email: str) -> dict:
        return self._entries.setdefault(email.lower(), {"name": "", "used": 0, "seen": 0, "last": ""})

    # -- updates --------------------------------------------------------------------
    def add_used(self, emails: Iterable[str], today: Optional[dt.date] = None) -> None:
        """Record that these people were invited through the app."""
        today = today or dt.date.today()
        changed = False
        for email in emails:
            if is_valid_email(email):
                entry = self._entry(email)
                entry["used"] += 1
                entry["last"] = today.isoformat()
                changed = True
        if changed:
            self._trim()
            self._save()

    def merge_calendar(self, items: Iterable[tuple[str, str, int]], today: Optional[dt.date] = None) -> None:
        """Merge (email, name, event_count) from recent calendar events. Idempotent: counts are not summed."""
        today = today or dt.date.today()
        changed = False
        for email, name, count in items:
            if not is_valid_email(email):
                continue
            entry = self._entry(email)
            entry["seen"] = max(entry["seen"], int(count))
            if name and not entry["name"]:
                entry["name"] = name.strip()
            entry["last"] = entry["last"] or today.isoformat()
            changed = True
        if changed:
            self._trim()
            self._save()

    def clear(self) -> None:
        self._entries = {}
        try:
            self._path.unlink()
        except OSError:
            pass

    # -- query ------------------------------------------------------------------------
    def suggest(self, query: str, exclude: Iterable[str] = (), limit: int = 8) -> list[Suggestion]:
        """Best matches for what the user has typed. Prefix matches rank above substring matches,
        then frequency, then recency. An empty query returns the most frequent people."""
        q = query.strip().lower()
        skip = {e.lower() for e in exclude}
        ranked = []
        for email, entry in self._entries.items():
            if email in skip:
                continue
            name = entry["name"].lower()
            if not q:
                tier = 0
            elif (email.startswith(q) or email.split("@")[0].startswith(q) or name.startswith(q)
                  or any(w.startswith(q) for w in re.split(r"[\s.,]+", name) if w)):
                tier = 0
            elif q in email.split("@")[0] or q in name or email.split("@")[1].startswith(q):
                tier = 1     # substring of the name / part before "@", or start of the domain
            else:
                continue
            ranked.append(((tier, -_score(entry), -_day(entry["last"]), email), Suggestion(email, entry["name"])))
        ranked.sort(key=lambda r: r[0])
        return [s for _, s in ranked[:limit]]
