"""URL and e-mail recognition (meeting links, guests). Pure regex, fully local."""
from __future__ import annotations

import re

SUPPORT_LABEL = (r"(?:(?:技術|視訊(?:會議)?|線上會議|會議技術)支援(?:信箱|窗口|聯絡人)?|"
                 r"(?:tech(?:nical)?|meeting) support(?: e-?mail)?|help ?desk)")
_SUPPORT_LINE = re.compile(rf"{SUPPORT_LABEL} *: *(?P<addresses>.+)", re.I)
_URL_RE = re.compile(r"(?:https?://|www\.)[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", re.I)
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-@])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_EMAIL_STRICT = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
_URL_TRAILING = ".,;:!?)]}'\""
_GUEST_SPLIT = re.compile(r"[,;、\s]+")


def is_support_line(line: str) -> bool:
    """Keep a dedicated technical support mailbox out of the invitee list."""
    if "@" not in line or not (match := _SUPPORT_LINE.fullmatch(line)):
        return False
    addresses, invalid = parse_guest_list(match["addresses"])
    return bool(addresses and not invalid)


def find_urls(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Return (url, span) pairs; trailing punctuation is not part of the URL."""
    found = []
    for m in _URL_RE.finditer(text):
        url = m.group(0).rstrip(_URL_TRAILING)
        if len(url) > 8:
            found.append((url, (m.start(), m.start() + len(url))))
    return found


def find_emails(text: str) -> list[tuple[str, tuple[int, int]]]:
    return [(m.group(0), m.span()) for m in _EMAIL_RE.finditer(text)]


def is_valid_email(value: str) -> bool:
    return bool(_EMAIL_STRICT.match(value)) and len(value) <= 254


def parse_guest_list(text: str) -> tuple[list[str], list[str]]:
    """Split user input into (valid unique e-mails, invalid entries). Separators: , ; 、 or spaces."""
    valid: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for token in _GUEST_SPLIT.split(text.strip()):
        if not token:
            continue
        if not is_valid_email(token):
            invalid.append(token)
        elif token.lower() not in seen:
            seen.add(token.lower())
            valid.append(token)
    return valid, invalid


_TOKEN_SEPARATORS = ",;、 \t\n"


def token_at(text: str, cursor: int) -> tuple[int, int, str]:
    """Return (start, end, token): the guest entry being typed around ``cursor``."""
    cursor = max(0, min(cursor, len(text)))
    start = max((text.rfind(c, 0, cursor) for c in _TOKEN_SEPARATORS), default=-1) + 1
    end = next((i for i in range(cursor, len(text)) if text[i] in _TOKEN_SEPARATORS), len(text))
    return start, end, text[start:end]


def insert_guest(text: str, cursor: int, email: str) -> tuple[str, int]:
    """Replace the entry at ``cursor`` with ``email`` + ', '. Returns (new_text, new_cursor)."""
    start, end, _ = token_at(text, cursor)
    before = text[:start]
    after = text[end:].lstrip(" ,;、\t\n")
    new_text = f"{before}{email}, {after}"
    return new_text, len(before) + len(email) + 2
