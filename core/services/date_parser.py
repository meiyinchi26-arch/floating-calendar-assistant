"""Date recognition: locates date expressions in text and resolves them against a reference date.

Resolution strategy
  * ``dateparser`` is tried first for English phrases (today/tomorrow, "in 3 days", "next month",
    "November 25", ...) and for the Chinese words 今天/明天/昨天.
  * Custom regex rules cover what dateparser cannot do reliably: Chinese relative dates (後天,
    三天後, 下週三, 11月25日), weekdays in both languages and numeric dates (ambiguity rules).
  * If dateparser is missing or returns nothing, equivalent custom arithmetic is used.
Anything that could be read more than one way is flagged as ambiguous for user confirmation.
"""
from __future__ import annotations

import calendar
import datetime as dt
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.services.text_preprocessor import choice_span, mask_spans, zh_to_int

log = logging.getLogger(__name__)

_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")
WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class DateParserError(Exception):
    """Timezone or date configuration problem."""


# ---------------------------------------------------------------------------
# Timezone / strict helpers (also used by the UI)
# ---------------------------------------------------------------------------
def get_timezone(name: str) -> dt.tzinfo:
    """Resolve an IANA timezone; Asia/Taipei falls back to fixed UTC+8 (no DST)."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        if name == "Asia/Taipei":
            return dt.timezone(dt.timedelta(hours=8), "Asia/Taipei")
        raise DateParserError(f"Unknown timezone {name!r} (try: pip install tzdata)") from exc


def now_in_timezone(name: str, now: Optional[dt.datetime] = None) -> dt.datetime:
    """Current time in the given timezone (``now`` is injectable for tests)."""
    tz = get_timezone(name)
    return now.astimezone(tz) if now else dt.datetime.now(tz)


def parse_iso_date(value: object) -> Optional[dt.date]:
    """Parse YYYY-MM-DD (also accepts YYYY-M-D); returns None if invalid."""
    if not isinstance(value, str):
        return None
    match = _DATE_RE.match(value)
    if not match:
        return None
    try:
        return dt.date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def format_date(value: Optional[dt.date]) -> str:
    return value.isoformat() if value else ""


# ---------------------------------------------------------------------------
# dateparser access (optional dependency)
# ---------------------------------------------------------------------------
def _dp_parse(text: str, lang: str, base: dt.datetime) -> Optional[dt.date]:
    """Resolve ``text`` with dateparser, or None if unavailable / not understood / implausible."""
    try:
        import dateparser
        parsed = dateparser.parse(text, languages=[lang], settings={
            "RELATIVE_BASE": base, "PREFER_DATES_FROM": "future", "TIMEZONE": "Asia/Taipei",
            "RETURN_AS_TIMEZONE_AWARE": False, "DATE_ORDER": "MDY"})
    except Exception as exc:  # noqa: BLE001 - dateparser may be missing or break on new Pythons
        log.debug("dateparser unavailable or failed (%s)", type(exc).__name__)
        return None
    if parsed is None:
        return None
    result = parsed.date()
    return result if abs((result - base.date()).days) <= 800 else None


def warm_up() -> None:
    """Pre-load dateparser's language data so the first real parse is fast."""
    _dp_parse("tomorrow", "en", dt.datetime(2026, 1, 1))
    _dp_parse("明天", "zh", dt.datetime(2026, 1, 1))


# ---------------------------------------------------------------------------
# Arithmetic helpers
# ---------------------------------------------------------------------------
def add_months(day: dt.date, months: int) -> dt.date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    return dt.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def _month_day_to_date(month: int, day: int, year: Optional[int], today: dt.date) -> tuple[Optional[dt.date], bool]:
    """Build a date; without a year use the nearest upcoming occurrence. Returns (date, rolled_to_a_later_year)."""
    try:
        if year is None and (month, day) == (2, 29):      # only exists in leap years: take the next one
            later = next(y for y in range(today.year, today.year + 9)
                         if calendar.isleap(y) and dt.date(y, 2, 29) >= today)
            return dt.date(later, 2, 29), later > today.year
        if year is not None:
            return dt.date(year, month, day), False
        candidate = dt.date(today.year, month, day)
        if candidate < today:
            return dt.date(today.year + 1, month, day), True
        return candidate, False
    except ValueError:
        return None, False


def _resolve_weekday(wd: int, mod: Optional[str], today: dt.date) -> tuple[dt.date, str]:
    """Return (date, ambiguity_reason). Weeks run Monday-Sunday.

    mod: None (upcoming), 'next' (English), 'zh_next', 'zh_next2', 'this', 'last', 'week_next'.
    """
    this_week = _week_start(today) + dt.timedelta(days=wd)
    if mod == "next":
        # English "next X" is ambiguous when X still falls later in the current week.
        reason = "can mean this week or next week" if this_week > today else ""
        return this_week + dt.timedelta(days=7), reason
    if mod in ("zh_next", "week_next"):
        return this_week + dt.timedelta(days=7), ""
    if mod == "zh_next2":
        return this_week + dt.timedelta(days=14), ""
    if mod == "this":
        return this_week, ""
    if mod == "last":
        return this_week - dt.timedelta(days=7), ""
    if mod == "coming":
        return (this_week if this_week >= today else this_week + dt.timedelta(days=7)), ""
    if this_week > today:
        return this_week, ""
    if this_week == today:
        return today + dt.timedelta(days=7), "is today's weekday (today or next week?)"
    return this_week + dt.timedelta(days=7), ""


# ---------------------------------------------------------------------------
# Rule machinery
# ---------------------------------------------------------------------------
_ZH_NUM = r"(?:\d{1,2}|[零〇一二兩三四五六七八九十]{1,3})"
_ZH_WD = "一二三四五六日天"
_EN_WD = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = ("january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|"
           "september|sept|sep|october|oct|november|nov|december|dec")
_MONTH_INDEX = {n: i for i, n in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_EN_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
               "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
               "twenty": 20, "thirty": 30}


@dataclass
class _Ctx:
    today: dt.date
    base: dt.datetime  # naive wall-clock "now" in the user's timezone


@dataclass
class _Resolved:
    date: Optional[dt.date]
    ambiguous: bool = False
    warning: str = ""
    hint: Optional[str] = None       # "night" / "morning" from 今晚, tonight, ...
    weekday_only: bool = False
    rank: int = 1                    # 0 absolute date, 1 explicit relative, 2 bare weekday, 3 week/month only
    hint_only: bool = False          # e.g. "(四)" after a date: only used to cross-check, never a date itself
    period: Optional[tuple[dt.date, dt.date]] = None  # range covered by "下週" / "next month"
    soon: bool = False               # "等等 10:00": today, unless the text gives a date
    all_day_hint: bool = False       # 月底前 / 月初 / 下個月中: a period, so an all-day event unless a time is given


@dataclass
class _Rule:
    name: str
    pattern: re.Pattern
    resolve: Callable[[re.Match, _Ctx], Optional[_Resolved]]


def _num(token: str) -> Optional[int]:
    t = token.strip().lower()
    return _EN_NUMBERS[t] if t in _EN_NUMBERS else zh_to_int(t)


def _shift(today: dt.date, n: int, unit: str) -> dt.date:
    if unit == "day":
        return today + dt.timedelta(days=n)
    if unit == "week":
        return today + dt.timedelta(days=7 * n)
    if unit == "month":
        return add_months(today, n)
    return add_months(today, 12 * n)


def _unit_of(text: str) -> str:
    t = text.lower()
    if "月" in t or t.startswith("month"):
        return "month"
    if "年" in t or t.startswith("year"):
        return "year"
    if any(k in t for k in ("週", "星期", "禮拜")) or t.startswith("week"):
        return "week"
    return "day"


# --- Chinese rules ----------------------------------------------------------------
_ZH_REL = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "後天": 2, "後日": 2, "大後天": 3, "昨天": -1,
           "昨日": -1, "前天": -2, "今晚": 0, "今夜": 0, "今早": 0, "明晚": 1, "明早": 1}
_ZH_HINT = {"今晚": "night", "今夜": "night", "明晚": "night", "今早": "morning", "明早": "morning"}
_ZH_DP_OK = {"今天", "明天", "昨天"}


def _r_zh_relative(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    word = m.group(0)
    day = _dp_parse(word, "zh", ctx.base) if word in _ZH_DP_OK else None
    if day is None:
        day = ctx.today + dt.timedelta(days=_ZH_REL[word])
    return _Resolved(day, hint=_ZH_HINT.get(word))


# "等等" also ends a list ("預算、人力等等") and "晚點" is said of trains, so not after just any word.
_SOON = (r"(?:(?:(?<![\u3400-\u9fffA-Za-z0-9])|(?<=[我你您妳們家那]))(?:等等|晚一?點)|等一下|等下|等會兒?|待會兒?|稍後)"
         r"(?=\s*(?:的|要|就|在|於|約|大概|大約)*\s*(?:(?:今天|上午|早上|中午|下午|傍晚|晚上)\s*)?"
         r"(?:\d{1,2}\s*(?::\d{2}|[點時]|[ap]\.?m)|[零〇一二兩三四五六七八九十]{1,3}\s*[點時]|(?:[01]\d|2[0-3])[0-5]\d(?!\d)"
         r"|開會|開始|集合|出發|討論|面談|見面))")
SOON_RE = re.compile(_SOON, re.I)


def _r_zh_soon(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    return _Resolved(ctx.today, soon=True)


def _r_zh_after(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    n = zh_to_int(m.group("n"))
    return _Resolved(_shift(ctx.today, n, _unit_of(m.group("u")))) if n is not None else None


def _r_zh_weekday(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    if m.start() > 0 and m.string[m.start() - 1] in "每逢":
        return None  # recurring ("每週三"): not a single date
    mod = {"下下": "zh_next2", "下": "zh_next", "這": "this", "本": "this", "上": "last"}.get(m.group("mod") or "")
    day, reason = _resolve_weekday(_ZH_WD.index(m.group("wd")) % 7 if m.group("wd") != "天" else 6, mod, ctx.today)
    return _Resolved(day, bool(reason), f"“{m.group(0)}” {reason}; used {day}." if reason else "",
                     weekday_only=True, rank=1 if mod else 2)


def _r_zh_week_only(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    weeks = 2 if m.group("mod") == "下下" else 1
    day = ctx.today + dt.timedelta(days=7 * weeks)
    start = _week_start(ctx.today) + dt.timedelta(days=7 * weeks)
    return _Resolved(day, True, f"“{m.group(0)}” only names a week; used the same weekday ({day}). Please pick the day.",
                     rank=3, period=(start, start + dt.timedelta(days=6)))


def _r_zh_month_rel(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    base = add_months(ctx.today.replace(day=1), 1 if m.group("m").startswith("下") else 0)
    d = zh_to_int(m.group("d"))
    try:
        return _Resolved(base.replace(day=d), rank=0) if d else None
    except ValueError:
        return None


def _r_zh_absolute(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    month, day = zh_to_int(m.group("mo")), zh_to_int(re.sub(r"[日號\s]", "", m.group("d")))
    year = _full_year(m.group("y")) if m.group("y") else None
    if month is None or day is None:
        return None
    result, rolled = _month_day_to_date(month, day, year, ctx.today)
    if result is None:
        return _Resolved(None, warning=f"“{m.group(0).strip()}” is not a valid date.")
    return _Resolved(result, rolled, f"“{m.group(0).strip()}” has already passed this year; assumed next year ({result})." if rolled else "", rank=0)


_POS_DAY = {"初": 1, "中": 15}


def _r_zh_month_pos(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    """月初 / 月中 / 月底(前): a stretch of the month, not a day, so it is always flagged for confirmation."""
    pos = m.group("pos")
    if m.start() > 0 and m.string[m.start() - 1] == "每":
        return None                                    # "每月初" is recurring
    first = ctx.today.replace(day=1)
    if m.group("m"):
        shift = {"下下個月": 2, "下個月": 1, "下月": 1, "上個月": -1}.get(m.group("m"), 0)
        month_first = add_months(first, shift)
    elif m.group("mo"):
        month = zh_to_int(m.group("mo"))
        if month is None or not 1 <= month <= 12:
            return None
        month_first = dt.date(ctx.today.year, month, 1)
    else:
        month_first = first

    def pick(base: dt.date) -> dt.date:
        if pos in ("底", "末"):
            return base.replace(day=calendar.monthrange(base.year, base.month)[1])
        return base.replace(day=_POS_DAY[pos])

    day, note = pick(month_first), ""
    if day < ctx.today and not (m.group("m") and m.group("m") != "這個月"):
        day = pick(add_months(month_first, 1 if not m.group("mo") else 12))
        note = f" It has already passed, so the next one ({day}) was used."
    deadline = bool(m.group("before"))
    label = m.group(0).strip()
    what = "a deadline" if deadline else "a period of the month"
    return _Resolved(day, True, f"“{label}” is {what}, not an exact day; used {day} as an all-day event. Please confirm.{note}",
                     rank=3, all_day_hint=True)


# --- numeric rules -----------------------------------------------------------------
_ROC_YEAR = r"1[0-4]\d"               # 民國 100-149, only as part of a full date ("115/12/29", "115年12月29日")


def _full_year(token: str) -> int:
    return int(token) + 1911 if len(token) == 3 else int(token)


def _r_numeric_roc(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    try:
        return _Resolved(dt.date(_full_year(m.group("y")), int(m.group("m")), int(m.group("d"))), rank=0)
    except ValueError:
        return None                    # just numbers


def _r_numeric_ymd(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    try:
        return _Resolved(dt.date(int(m.group("y")), int(m.group("m")), int(m.group("d"))), rank=0)
    except ValueError:
        return _Resolved(None, warning=f"“{m.group(0)}” is not a valid date.")


def _r_numeric_md(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    a, b = int(m.group("a")), int(m.group("b"))
    y = m.group("y")
    year = (int(y) + 2000 if len(y) == 2 else int(y)) if y else None
    ambiguous = False
    if a > 12 and b <= 12:
        month, day = b, a                      # clearly day/month
    elif a <= 12 and b > 12:
        month, day = a, b                      # clearly month/day
    else:
        month, day = a, b                      # Taiwan/US convention: month/day
        ambiguous = a <= 12 and b <= 12 and a != b
    result, rolled = _month_day_to_date(month, day, year, ctx.today)
    if result is None:
        return _Resolved(None, warning=f"“{m.group(0)}” is not a valid date.")
    notes = []
    if ambiguous:
        notes.append(f"“{m.group(0)}” could be month/day or day/month; read as month/day ({result}).")
    if rolled:
        ambiguous = True
        notes.append(f"“{m.group(0)}” has already passed this year; assumed next year ({result}).")
    return _Resolved(result, ambiguous, " ".join(notes), rank=0)


# --- English rules ------------------------------------------------------------------
_EN_REL = {"today": 0, "tonight": 0, "tomorrow": 1, "yesterday": -1, "day after tomorrow": 2}


def _r_en_relative(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    word = re.sub(r"^the\s+", "", re.sub(r"\s+", " ", m.group(0).lower()))
    day = _dp_parse(word, "en", ctx.base)
    if day is None:
        day = ctx.today + dt.timedelta(days=_EN_REL[word])
    return _Resolved(day, hint="night" if word == "tonight" else None)


def _r_en_in_n(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    day = _dp_parse(m.group(0), "en", ctx.base)
    if day is None:
        n = _num(m.group("n"))
        day = _shift(ctx.today, n, _unit_of(m.group("u"))) if n is not None else None
    return _Resolved(day) if day else None


def _r_en_next_period(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    unit = m.group("u").lower()
    day = _dp_parse(m.group(0), "en", ctx.base) or _shift(ctx.today, 1, unit)
    if unit == "week":
        start = _week_start(ctx.today) + dt.timedelta(days=7)
        period = (start, start + dt.timedelta(days=6))
    else:
        first = add_months(ctx.today.replace(day=1), 1)
        period = (first, add_months(first, 1) - dt.timedelta(days=1))
    return _Resolved(day, True, f"“{m.group(0)}” only names a {unit}; used {day}. Please pick the exact day.",
                     rank=3, period=period)


def _r_en_weekday(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    if re.search(r"\bevery\s*$", m.string[:m.start()], re.I):
        return None  # recurring
    wd = [w[:3] for w in _EN_WD.split("|")].index(m.group("wd").lower()[:3])
    mod = (m.groupdict().get("mod") or "").lower() or None
    if mod in ("upcoming",):
        mod = "coming"
    day, reason = _resolve_weekday(wd, "week_next" if m.groupdict().get("nw") else mod, ctx.today)
    return _Resolved(day, bool(reason), f"“{m.group(0).strip()}” {reason}; used {day}." if reason else "",
                     weekday_only=True, rank=1 if (mod and mod != "coming") or m.groupdict().get("nw") else 2)


def _r_paren_weekday(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    """'(四)' / '(Fri)' right after a date: used only to cross-check the date's weekday."""
    token = m.group("wd")
    wd = ("monday tuesday wednesday thursday friday saturday sunday".split().index(
        next(n for n in "monday tuesday wednesday thursday friday saturday sunday".split() if n.startswith(token.lower())))
        if token.isascii() else (_ZH_WD.index(token) % 7 if token != "天" else 6))
    day, _ = _resolve_weekday(wd, None, ctx.today)
    return _Resolved(day, weekday_only=True, hint_only=True, rank=4)


def _r_en_textual(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    mon, dayv, year = m.group("mon"), int(m.group("day")), m.group("year")
    if mon.lower().startswith("may") and mon[0] != "M":
        return None  # lowercase "may" is almost always the verb
    text = re.sub(r"^(?:on|by)\s+", "", m.group(0), flags=re.I)
    # Not dateparser: it moves today's own date to next year, and it is not available on Android.
    result, rolled = _month_day_to_date(_MONTH_INDEX[mon.lower()[:3]], dayv, int(year) if year else None, ctx.today)
    if result is None:
        return _Resolved(None, warning=f"“{text}” is not a valid date.")
    return _Resolved(result, rolled, f"“{text}” has already passed this year; assumed next year ({result})." if rolled else "", rank=0)


def _c(pattern: str, flags: int = 0) -> re.Pattern:
    return re.compile(pattern.replace("@NUM@", _ZH_NUM), flags | re.X)


_ON = r"(?:(?<![A-Za-z])(?:on|by)\s+)?"
_RULES: list[_Rule] = [
    _Rule("zh_soon", SOON_RE, _r_zh_soon),
    _Rule("zh_relative", _c(r"大後天|今天|今日|明天|明日|後天|後日|昨天|昨日|前天|今晚|今夜|今早|明晚|明早"), _r_zh_relative),
    _Rule("zh_after", _c(r"(?P<n>@NUM@)\s*(?P<u>個?月|個?(?:星期|禮拜|週)|天|日|年)\s*之?後"), _r_zh_after),
    _Rule("zh_weekday", _c(r"(?P<mod>下下|下|這|本|上)?\s*個?\s*(?:週|星期|禮拜)\s*(?P<wd>[%s])" % _ZH_WD), _r_zh_weekday),
    _Rule("zh_week_only", _c(r"(?P<mod>下下|下)\s*個?\s*(?:週|星期|禮拜)(?![%s末])" % _ZH_WD), _r_zh_week_only),
    _Rule("zh_month_rel", _c(r"(?P<m>下個月|下月|這個月|本月|這月)\s*(?P<d>@NUM@)\s*[號日]"), _r_zh_month_rel),
    _Rule("zh_month_pos", _c(r"(?:(?P<m>下下個月|下個月|下月|這個月|本月|這月|上個月)|(?P<mo>@NUM@)月|(?<![個每])月)(?P<pos>初|中|底|末)(?P<before>前|之前|以前|止|截止)?"), _r_zh_month_pos),
    _Rule("zh_absolute", _c(r"""(?:(?:民國\s*)?(?P<y>\d{4}|(?<!\d)%s)\s*年\s*)?(?P<mo>@NUM@)\s*月\s*
                              (?P<d>(?:\d{1,2}|[零〇一二兩三四五六七八九十]{1,3})\s*[日號]|\d{1,2}(?![\d點時:]))""" % _ROC_YEAR), _r_zh_absolute),
    _Rule("numeric_roc", _c(r"(?:民國\s*)?(?<![\d/.\-])(?<!\d:)(?P<y>%s)(?:\s?/\s?|\.)(?P<m>\d{1,2})(?:\s?/\s?|\.)(?P<d>\d{1,2})(?![\d/:]|\.\d)" % _ROC_YEAR), _r_numeric_roc),
    _Rule("numeric_ymd", _c(r"(?<![\d/.\-])(?<!\d:)(?P<y>\d{4})(?:\s?/\s?|[.\-])(?P<m>\d{1,2})(?:\s?/\s?|[.\-])(?P<d>\d{1,2})(?![\d/:])"), _r_numeric_ymd),
    _Rule("numeric_md", _c(r"(?<![\d/.\-])(?<!\d:)(?P<a>\d{1,2})\s?/\s?(?P<b>\d{1,2})(?:\s?/\s?(?P<y>\d{4}|\d{2}))?(?![\d/:])"), _r_numeric_md),
    _Rule("paren_weekday_zh", _c(r"(?<=[\d日號]) ?[(\[]\s*(?:週|星期|禮拜)?\s*(?P<wd>[%s])\s*[)\]]" % _ZH_WD), _r_paren_weekday),
    _Rule("paren_weekday_en", re.compile(r"(?<=\d) ?[(\[]\s*(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s*[)\]]", re.I), _r_paren_weekday),
    _Rule("en_relative", re.compile(r"\b(?:the\s+day\s+after\s+tomorrow|day\s+after\s+tomorrow|tomorrow|today|tonight|yesterday)\b", re.I), _r_en_relative),
    _Rule("en_in_n", re.compile(r"\bin\s+(?P<n>\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty)\s+(?P<u>days?|weeks?|months?|years?)\b", re.I), _r_en_in_n),
    _Rule("en_next_period", re.compile(r"\bnext\s+(?P<u>week|month)\b(?!\s*,?\s*(?:on\s+)?(?:%s)\b)" % _EN_WD, re.I), _r_en_next_period),
    _Rule("en_weekday_nextweek", re.compile(r"\b(?:on\s+)?(?P<nw>next\s+week)\s*,?\s*(?:on\s+)?(?P<wd>%s)\b" % _EN_WD, re.I), _r_en_weekday),
    _Rule("en_weekday_after", re.compile(r"\b(?:on\s+)?(?P<wd>%s)\s+(?P<nw>next\s+week)\b" % _EN_WD, re.I), _r_en_weekday),
    _Rule("en_weekday", re.compile(r"\b(?:(?:on|by)\s+)?(?:(?P<mod>next|this|last|coming|upcoming)\s+)?(?P<wd>%s)\b" % _EN_WD, re.I), _r_en_weekday),
    _Rule("en_textual_md", re.compile(r"\b%s(?P<mon>%s)\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:\s*,?\s*(?P<year>\d{4}))?(?!\d)" % (_ON, _MONTHS), re.I), _r_en_textual),
    _Rule("en_textual_dm", re.compile(r"\b%s(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>%s)\b\.?(?:\s*,?\s*(?P<year>\d{4}))?" % (_ON, _MONTHS), re.I), _r_en_textual),
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
@dataclass
class DateMatch:
    date: Optional[dt.date] = None
    spans: list[tuple[int, int]] = field(default_factory=list)  # every recognized date expression
    ambiguous: bool = False
    warnings: list[str] = field(default_factory=list)
    period_hint: Optional[str] = None
    text: str = ""
    all_day_hint: bool = False
    end_date: Optional[dt.date] = None   # "12/20-12/22", "12月20日至22日": the last day
    end_text: str = ""
    alternatives: tuple[dt.date, ...] = ()
    period_only: bool = False
    separator_at: int = -1               # where "-" / "到" between the two days is; times before it belong to the first


# A time may stand between the first day and the separator: "12/20 09:00 到 12/22 17:00".
_SEPARATOR = r"(?:~|〜|～|–|—|-|至|到)"
_RANGE_GAP = re.compile(r"^\s*(?P<time>[^~〜～–—\-至到]{0,16}?)\s*(?P<sep>%s|\bto\b|\buntil\b|\bthrough\b)\s*$" % _SEPARATOR, re.I)
# Right after the first day: "-12/22", "-2027/1/2", "-22", "至22日" (the rules above do not see a date after "-").
_RANGE_NEXT = re.compile(r"""\s*(?P<sep>%s)\s*(?:(?:(?P<y>\d{4}|%s)\s?/\s?)?(?P<mo>\d{1,2})\s?/\s?(?P<md>\d{1,2})
                             |(?P<d>\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日號]?)(?![\d/.:點時月])""" % (_SEPARATOR, _ROC_YEAR), re.X)
_MAX_RANGE_DAYS = 366


def _last_day(first: dt.date, year: Optional[int], month: int, day: int) -> Optional[dt.date]:
    """The last day of a range: in the given year, else in the first day's year or, past December, the next."""
    try:
        last = dt.date(year or first.year, month, day)
        if last < first and year is None and month < first.month:
            last = dt.date(first.year + 1, month, day)       # "12/30-1/2"
    except ValueError:
        return None
    return last if first < last <= first + dt.timedelta(days=_MAX_RANGE_DAYS) else None


def _date_range(text: str, resolved: list, hints: list) -> Optional[tuple]:
    """Find "first day - last day". Returns (first, second or None, last day, its label, separator index, spans).

    The first day must be a date or a relative day (not "next week"); the last one may also be a weekday ("下週三到週五").
    """
    from core.services.time_parser import find_time
    for i, (r1, _l1, s1) in enumerate(resolved):
        if r1.rank > 2 or r1.date is None:
            continue
        after = s1[1]
        for _, _, (a, b) in sorted(hints, key=lambda h: h[2]):      # "12/19(六)-12/21": skip the weekday
            if a >= after and text[after:a].strip() == "":
                after = b
                break
        m = _RANGE_NEXT.match(text, after)
        if m:
            if m["mo"]:
                last = _last_day(r1.date, _full_year(m["y"]) if m["y"] else None, int(m["mo"]), int(m["md"]))
            else:
                day = zh_to_int(m["d"])
                last = _last_day(r1.date, r1.date.year, r1.date.month, day) if day else None
            if last:
                second = next((r for r, _, s in resolved if m.start() <= s[0] and s[1] <= m.end()), None)
                return r1, second, last, m.group(0).strip(" ~〜～–—-至到"), m.start("sep"), [(m.start("sep"), m.end())]
        if i + 1 < len(resolved):
            r2, l2, s2 = resolved[i + 1]
            gap = mask_spans(text[s1[1]:s2[0]], [(a - s1[1], b - s1[1]) for _, _, (a, b) in hints if s1[1] <= a and b <= s2[0]])
            m = _RANGE_GAP.match(gap)
            if r2.date is None or r2.rank > 2 or not m or (m["time"].strip() and not find_time(m["time"]).start):
                continue
            if r2.weekday_only:                                    # "下週三到週五": the next such weekday
                last = r1.date + dt.timedelta(days=(r2.date.weekday() - r1.date.weekday()) % 7)
            elif r2.rank == 0:
                last = _last_day(r1.date, r2.date.year if re.search(r"\d{4}", l2) else None, r2.date.month, r2.date.day)
            else:
                last = r2.date
            if last and r1.date < last <= r1.date + dt.timedelta(days=_MAX_RANGE_DAYS):
                sep = s1[1] + m.start("sep")
                return r1, r2, last, l2, sep, [s2, (sep, s1[1] + m.end("sep"))]
    return None


def find_date(text: str, now: dt.datetime) -> DateMatch:
    """Find the event date in (normalized) ``text``; ``now`` is the timezone-aware reference time."""
    ctx = _Ctx(now.date(), now.replace(tzinfo=None))
    cands = [(m.start(), m.end(), rule, m) for rule in _RULES for m in rule.pattern.finditer(text)]
    cands.sort(key=lambda c: (c[0], -(c[1] - c[0])))
    chosen, last_end = [], -1
    for cand in cands:                       # greedy leftmost-longest, no overlaps
        if cand[0] >= last_end:
            chosen.append(cand)
            last_end = cand[1]

    result = DateMatch()
    resolved: list[tuple[_Resolved, str, tuple[int, int]]] = []
    hints: list[tuple[_Resolved, str, tuple[int, int]]] = []
    for start, end, rule, m in chosen:
        res = rule.resolve(m, ctx)
        if res is None:
            continue
        label = m.group(0).strip()
        if res.hint_only:
            hints.append((res, label, (start, end)))
            continue
        result.spans.append((start, end))
        if res.hint and not result.period_hint:
            result.period_hint = res.hint
        if res.date is None:
            if res.warning:
                result.warnings.append(res.warning)
            continue
        resolved.append((res, label, (start, end)))
    if not resolved:
        return result
    resolved = [r for r in resolved if not r[0].soon] or resolved[:1]

    options = choice_span(text, [span for _, _, span in resolved])
    if options:
        result.alternatives = tuple(res.date for res, _, _ in resolved)
        result.text = text[options[0]:resolved[-1][2][1]].strip()
        result.spans.append(options)
        result.ambiguous = True
        result.warnings.append("Choose one of the proposed dates.")
        return result

    span_range = _date_range(text, resolved, hints)
    # An explicit date beats a relative one, which beats a bare weekday or "next week" alone.
    primary = min(resolved, key=lambda r: (r[0].rank, r[2][0]))
    if span_range:
        first, second, result.end_date, result.end_text, result.separator_at, extra = span_range
        primary = next(r for r in resolved if r[0] is first)
        resolved = [r for r in resolved if r[0] is not second]
        # The last day's own weekday ("(一)") belongs to it, not to the first day. Its other doubts (month/day
        # order, a year that has passed) were settled by the first day.
        result.spans.extend(extra + [h[2] for h in hints if h[2][0] >= result.separator_at])
        hints = [h for h in hints if h[2][0] < result.separator_at]
    p_res, p_label, _ = primary
    result.date, result.text = p_res.date, p_label
    result.ambiguous = result.ambiguous or p_res.ambiguous
    result.all_day_hint = p_res.all_day_hint
    result.period_only = p_res.period is not None or p_res.all_day_hint
    if p_res.warning:
        result.warnings.append(p_res.warning)
    for res, label, span in resolved + hints:
        if res is p_res:
            continue
        if res.hint_only:
            result.spans.append(span)   # "(四)" is consumed only when it follows a real date
        if res.weekday_only:
            if res.date.weekday() != p_res.date.weekday():
                result.warnings.append(f"“{label}” does not match {p_res.date} ({WEEKDAYS_EN[p_res.date.weekday()]}).")
                result.ambiguous = True
        elif res.period is not None:
            if not res.period[0] <= p_res.date <= res.period[1]:
                result.warnings.append(f"“{label}” does not match {p_res.date}.")
                result.ambiguous = True
        elif res.date != p_res.date:
            result.warnings.append(f"More than one date found; using “{p_label}”.")
            result.ambiguous = True
    return result
