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

from core.services.text_preprocessor import FINANCIAL_DIGITS, SCAN_DIGITS, choice_span, mask_spans, zh_to_int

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
_ZH_WEEK_MODIFIERS = {
    "下下": "zh_next2", "再下": "zh_next2", "下": "zh_next", "這": "this", "本": "this", "上": "last",
}
_WEEKDAY_SPELLINGS = {
    "munday": "mon", "teusday": "tue", "tueday": "tue", "tusday": "tue",
    "wensday": "wed", "wednsday": "wed", "wendsday": "wed",
    "thrusday": "thu", "thurday": "thu", "fridy": "fri", "firday": "fri",
    "saterday": "sat", "satuday": "sat", "sundy": "sun",
}
_DAY_INDEX = {day[:3].lower(): i for i, day in enumerate(WEEKDAYS_EN)}
_EN_WD = "|".join((*WEEKDAYS_EN, "tues", "weds", "thurs", "thur", *_DAY_INDEX))
_MONTHS = ("january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|"
           "september|sept|sep|october|oct|november|nov|december|dec")
# A typeset month (or a common spelling variant) is only trusted when the
# day and a four-digit year are also present. Keep original text offsets.
_PRINTED_MONTHS = {word: word[:3] for word in _MONTHS.split("|")}
_PRINTED_MONTHS.update({
    "janurary": "jan", "febuary": "feb", "feburary": "feb", "augst": "aug",
    "septemeber": "sep", "octber": "oct", "novemeber": "nov", "decemeber": "dec", "decemebr": "dec",
})
_MONTH_LETTERS = "|".join(" *".join(word) for word in _PRINTED_MONTHS)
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
    day_offset: Optional[int] = None  # standalone offset can also refer to the first day of a range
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
    if any(k in t for k in ("週", "周", "星期", "禮拜")) or t.startswith("week"):
        return "week"
    return "day"


# --- Chinese rules ----------------------------------------------------------------
_ZH_REL = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "後天": 2, "後日": 2, "大後天": 3, "昨天": -1,
           "昨日": -1, "前天": -2, "今晚": 0, "今夜": 0, "今早": 0, "明晚": 1, "明早": 1,
           "後晚": 2, "後早": 2, "今兒": 0, "今兒個": 0, "明兒": 1, "明兒個": 1}
_ZH_HINT = {"今晚": "night", "今夜": "night", "明晚": "night", "今早": "morning", "明早": "morning",
            "後晚": "night", "後早": "morning"}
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


_SAME_DAY = r"[ \t]*的?[ \t]*(?:同一[天日]|同日|今天|今日)"


def _same_day(today: dt.date, target: dt.date) -> _Resolved:
    # Ordinary month offsets can clamp to month-end. An explicit "same day"
    # cannot silently substitute a different date, e.g. Jan 31 -> Feb 28.
    if today.day != target.day:
        return _Resolved(None, True, "That month has no matching day. Please confirm the date.")
    return _Resolved(target)


def _r_zh_same_day(m: re.Match, ctx: _Ctx) -> _Resolved:
    shift = _MONTH_SHIFT[m["month"]]
    return _same_day(ctx.today, add_months(ctx.today, shift))


def _r_zh_after(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    n = zh_to_int(m.group("n"))
    if n is None:
        return None
    if m["wd"]:
        weekday = min(_ZH_WD.index(m["wd"]), 6)
        return _Resolved(_week_start(ctx.today) + dt.timedelta(weeks=n, days=weekday))
    unit = _unit_of(m["u"])
    day = _shift(ctx.today, n, unit)
    if m["same_day"]:
        return _same_day(ctx.today, day)
    # An explicit anchor such as 從今天起 stays relative to the capture date.
    relative = not m["anchor"] and unit in {"day", "week"}
    return _Resolved(day, day_offset=(day - ctx.today).days if relative else None)


def _offset_days(m: re.Match) -> dt.timedelta:
    """Offset from an explicitly named day, independent of the capture date."""
    if m["adjacent"]:
        return dt.timedelta(days=1)
    count = zh_to_int(m["count"]) if m["count"] else 0
    if not count:
        return dt.timedelta()
    return dt.timedelta(days=-count if "前" in m["direction"] else count)


def _r_zh_inclusive(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    """Count the reference date as day one only when the text says so."""
    ordinal = zh_to_int(m["ordinal"])
    if not ordinal:
        return None
    return _Resolved(ctx.today + dt.timedelta(days=_ZH_REL[m["anchor"]] + ordinal - 1))


def _r_zh_anchored(m: re.Match, ctx: _Ctx) -> _Resolved:
    day = ctx.today + dt.timedelta(days=_ZH_REL[m["anchor"]])
    return _Resolved(day + _offset_days(m))


def _r_zh_weekday(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    if m.start() > 0 and m.string[m.start() - 1] in "每逢":
        return None  # recurring ("每週三"): not a single date
    mod = _ZH_WEEK_MODIFIERS.get(m["mod"])
    day, reason = _resolve_weekday(min(_ZH_WD.index(m["wd"]), 6), mod, ctx.today)
    day += _offset_days(m)
    return _Resolved(day, bool(reason), f"“{m.group(0)}” {reason}; used {day}." if reason else "",
                     weekday_only=True, rank=1 if mod else 2)


def _r_zh_week_only(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    weeks = 2 if m.group("mod") in ("下下", "再下") else 1
    day = ctx.today + dt.timedelta(days=7 * weeks)
    start = _week_start(ctx.today) + dt.timedelta(days=7 * weeks)
    return _Resolved(day, True, f"“{m.group(0)}” only names a week; used the same weekday ({day}). Please pick the day.",
                     rank=3, period=(start, start + dt.timedelta(days=6)))


def _r_month_weekday(m: re.Match, ctx: _Ctx) -> _Resolved:
    """The nth occurrence of a weekday, independent of the first day of the calendar week."""
    first = add_months(ctx.today.replace(day=1), _MONTH_SHIFT.get(m["m"], 0))
    weekday = min(_ZH_WD.index(m["wd"]), 6)
    last = calendar.monthrange(first.year, first.month)[1]
    day = 1 + (weekday - first.weekday()) % 7
    offset = (zh_to_int(m["n"]) - 1) * 7 if m["n"] else 0
    if m["last"] or m["reverse"]:
        day += (last - day) // 7 * 7 - offset
    else:
        day += offset
    if not 1 <= day <= last:
        return _Resolved(None, ambiguous=True, warning=f"“{m[0]}” has no matching date. Please confirm.")
    return _Resolved(first.replace(day=day), rank=0)


def _r_zh_month_rel(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    base = add_months(ctx.today.replace(day=1), _MONTH_SHIFT.get(m["m"], 0))
    d = zh_to_int(m.group("d"))
    try:
        return _Resolved(base.replace(day=d), rank=0) if d else None
    except ValueError:
        return None


# A lunar date is never a Gregorian date, even if the user wrote it with slashes.
_ROC_ZH = r"一[〇零一二三四][〇零一二三四五六七八九]|一百(?:[零〇][一二三四五六七八九]|[一二三四]?十[一二三四五六七八九]?)?"
_LUNAR_YEAR = (
    r"(?:[去今明後]|(?:(?:(?:中華)?民國|公元|西元)\s*)?"
    r"(?:\d{2,4}|[〇零一二三四五六七八九]{3,4}|%s)|"
    r"[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥])\s*年\s*" % _ROC_ZH)
# Match alternate calendar names and common glyph substitutions only in
# calendar labels and next to an actual date, never rewrite the title itself.
_LUNAR_NAME = r"(?:[農农陰阴舊旧夏][曆历暦歷歴]|(?i:(?<![a-z])lunar(?: +calendar)?(?![a-z])))"
# The single-character abbreviation must occupy a whole annotation.
LUNAR_NOTE = "(?:" + "|".join(
    rf"{re.escape(left)}\s*(?:{_LUNAR_NAME}|[農农])\s*{re.escape(right)}"
    for left, right in ("()", "[]", "【】", "〔〕")
) + ")"
LUNAR_MARK = rf"(?:{LUNAR_NOTE}|{_LUNAR_NAME})"
_LUNAR_DAY = r"(?:初?[一二三四五六七八九十]{1,3}|廿[一二三四五六七八九]?|卅|初?\d{1,2}(?!\d))[日號]?"
_LUNAR_DATE = (
    rf"(?:{_LUNAR_YEAR})?(?:[閏闰]\s*)?"
    r"(?:(?:正|冬|臘|腊|[一二三四五六七八九十]{1,2}|\d{1,2})\s*月|"
    r"(?:\d{3,4}\s*[/.-]\s*)?\d{1,2}\s*[/.-])\s*"
    + _LUNAR_DAY)
# Festival names are also common in project titles. Require an explicit
# calendar marker or a day expression before treating one as a date.
_FESTIVAL = r"(?:中秋節?|端午節?|元宵節?|七夕節?|重陽節?|中元節?|春節|除夕|臘八節?)"
_FESTIVAL_DATE = re.compile(
    rf"(?:(?:{_LUNAR_YEAR}|[今明去後]年) *)?"
    rf"(?:{LUNAR_MARK} *{_FESTIVAL}(?:當天|當日)?|{_FESTIVAL}(?:當天|當日))"
    r"(?=$|[\s,。;:、(]|\d|早上|上午|中午|下午|晚上|凌晨)")
# Keep the entire interval unconverted. A short last day needs a day
# marker, so an adjacent clock such as "至 14:30" stays available.
_LUNAR_END = (
    rf"(?: *起? *(?:至|到|[-–—~〜]) *(?:{LUNAR_MARK} *)?"
    rf"(?:(?:同年 *)?{_LUNAR_DATE}|同(?:年)?月 *{_LUNAR_DAY}|"
    r"(?:初[一二三四五六七八九十\d]{1,2}|廿[一二三四五六七八九]?|卅)[日號]?|"
    r"(?:十[一二三四五六七八九]?|二十[一二三四五六七八九]?|三十)(?=$|[\s,。;]|止)|"
    rf"{_ZH_NUM} *[日號])(?![\d一二三四五六七八九十:點時])(?: *止(?=$|[\s,。;]))?)")
_LUNAR = re.compile(
    rf"(?:{_LUNAR_YEAR})?{LUNAR_MARK}\s*{_LUNAR_DATE}(?:{_LUNAR_END})?"
    rf"|(?<!\d){_LUNAR_DATE}\s*{LUNAR_NOTE}")


def with_lunar_marker(value: str) -> str:
    """Attach a separate calendar label only to otherwise unmarked dates."""
    if re.search(LUNAR_MARK, value):
        return value
    marked = "農曆 " + value
    return marked if _LUNAR.match(marked) or _FESTIVAL_DATE.match(marked) else value


def _r_lunar(m: re.Match, ctx: _Ctx) -> _Resolved:
    return _Resolved(None, ambiguous=True,
                     warning=f"“{m.group()}” is a lunar date. Please enter and confirm its Gregorian date.")


def _r_zh_absolute(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    month = zh_to_int(m["mo"])
    digit_day = re.sub(r"[日號\s]", "", m["d"])
    if digit_day.startswith(("廿", "卅")):
        # Interpret abbreviated civil days only in a complete dated year.
        # Explicit lunar dates have their own rule and are never converted.
        if not (m.groupdict().get("roc") or m.groupdict().get("y")):
            return None
        digit_day = digit_day.replace("廿", "二十").replace("卅", "三十")
    day = zh_to_int(digit_day)
    year = _full_year(m["y"]) if m.groupdict().get("y") else None
    if relative := m.groupdict().get("relative_year"):
        year = ctx.today.year + {"去": -1, "今": 0, "明": 1, "後": 2}[relative]
    if m.groupdict().get("roc"):
        # Chinese ROC years occur both digit by digit and in hundreds, e.g. 一一五 and 一百一十五.
        raw = m["roc"]
        remainder = raw.removeprefix("一百").lstrip("零〇")
        number = zh_to_int(remainder) if remainder else 0
        if number is None:
            return None
        year = 1911 + (100 if "百" in raw else 0) + number
    if month is None or day is None:
        return None
    result, rolled = _month_day_to_date(month, day, year, ctx.today)
    if result is None:
        return _Resolved(None, warning=f"“{m.group(0).strip()}” is not a valid date.")
    if alternate := m.groupdict().get("alternate"):
        if _full_year(alternate) != year:
            return _Resolved(result, True, f"“{m[0]}” gives conflicting years. Please confirm the date.", rank=0)
    return _Resolved(result, rolled, f"“{m.group(0).strip()}” has already passed this year; assumed next year ({result})." if rolled else "", rank=0)


_MONTH_SHIFT = {"下下個月": 2, "下下月": 2, "下個月": 1, "下月": 1, "上個月": -1, "上月": -1}
_POS_DAY = {"初": 1, "中": 15}


def _r_zh_month_pos(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    """月初 / 月中 / 月底(前): a stretch of the month, not a day, so it is always flagged for confirmation."""
    pos = m.group("pos")
    if m.start() > 0 and m.string[m.start() - 1] == "每":
        return None                                    # "每月初" is recurring
    first = ctx.today.replace(day=1)
    if m.group("m"):
        shift = _MONTH_SHIFT.get(m.group("m"), 0)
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
# Keep 日 and 號 in adjacent words such as 日文 or 號碼.
_NUMERIC_DAY = r"(?P<d>\d{1,2})(?![\d/:]|\.\d)(?:[日號](?=$|[^㐀-鿿]|上午|下午|晚上|中午|凌晨))?"
_ROC_YEAR = r"1[0-4]\d"               # 民國 100-149, only as part of a full date ("115/12/29", "115年12月29日")


_WRITTEN_DIGIT = r"[\d零〇一二三四五六七八九十百壹貳參叁肆伍陸柒捌玖拾佰]"
_WRITTEN_DATE = re.compile(
    rf"{_WRITTEN_DIGIT}{{3,5}} *年 *{_WRITTEN_DIGIT}{{1,3}} *月 *{_WRITTEN_DIGIT}{{1,3}} *[日號]")


def _full_year(token: str) -> int:
    return int(token) + 1911 if len(token) == 3 else int(token)


_LIST_YEAR = rf"(?:(?:中華)?民國 *)?(?:{_ROC_YEAR}|(?:19|20)\d{{2}}) *年"
_LIST_MONTH = r"\d{1,2} *月"
_LIST_HEAD = re.compile(rf"(?<![A-Za-z\d])({_LIST_YEAR}) *({_LIST_MONTH}) *(\d{{1,2}})(?: *[日號])?(?= *[、及])")
_LIST_MORE = re.compile(
    rf" *[、及] *(?:({_LIST_YEAR}|同年) *)?({_LIST_MONTH})? *(\d{{1,2}})(?!\d)(?: *[日號])?")


def listed_dates(text: str) -> list[tuple[dt.date, str]]:
    """Expand one definite, year-qualified enumeration, never a range or a choice."""
    if "年" not in text or ("、" not in text and "及" not in text):
        return []
    if re.search(LUNAR_MARK + r"|擇一|選一|[或挑]|另訂|候選|暫[訂定]", text):
        return []
    head = _LIST_HEAD.search(text)
    if not head or re.search(r"[~〜～–—至到] *$", text[:head.start()]):
        return []
    year, month, day = head.groups()
    dates = []
    stop = head.end()
    while True:
        year_number = _full_year(re.search(r"\d+", year)[0])
        try:
            date = dt.date(year_number, int(month[:-1]), int(day))
        except ValueError:
            return []
        if date in dates or len(dates) >= 12:
            return []
        dates.append(date)
        more = _LIST_MORE.match(text, stop)
        if not more:
            break
        new_year, new_month, day = more.groups()
        if new_year and new_year != "同年":
            year = new_year
        month = new_month or month
        stop = more.end()
    if len(dates) < 2 or text[stop - 1] not in "日號" or _LIST_HEAD.search(text, stop):
        return []
    if re.match(r" *(?:[~〜～–—至到]|[、及] *\d)", text[stop:]):
        return []
    return [(d, text[:head.start()] + f"{d.year}年{d.month}月{d.day}日" + text[stop:]) for d in dates]


# A vague 月底 still needs confirmation. Only a definite ordinal names an
# exact calendar day that can anchor a shift into the next month.
_MONTH_ORDINAL = re.compile(
    rf"(?:(?P<calendar>{LUNAR_MARK}) *)?"
    r"(?:(?P<relative>下下個?月|下個?月|這個?月|本月|上個月)|"
    rf"(?:(?:中華)?民國 *)?(?<!\d)(?P<year>{_ROC_YEAR}|(?:19|20)\d{{2}}) *年 *(?P<month>{_ZH_NUM}) *月)"
    rf" *的? *(?:最後 *[一1]|倒數 *第 *(?P<ordinal>{_ZH_NUM})) *[日天]"
    r"(?P<before>的?前[一1][日天])?")


def _r_month_ordinal(m: re.Match, ctx: _Ctx) -> _Resolved:
    if m["calendar"]:
        return _r_lunar(m, ctx)
    if m["relative"]:
        month = add_months(ctx.today.replace(day=1), _MONTH_SHIFT.get(m["relative"], 0))
    else:
        number = zh_to_int(m["month"])
        if not number or number > 12:
            return _Resolved(None, ambiguous=True, warning="Please confirm the month.")
        month = dt.date(_full_year(m["year"]), number, 1)
    last = calendar.monthrange(month.year, month.month)[1]
    ordinal = zh_to_int(m["ordinal"] or "1")
    if not ordinal or ordinal > last:
        return _Resolved(None, ambiguous=True, warning=f"“{m[0]}” has no matching calendar day.")
    day = month.replace(day=last + 1 - ordinal)
    if m["before"]:
        day -= dt.timedelta(days=1)
    return _Resolved(day, rank=0)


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
    word = m["wd"].lower()
    wd = _DAY_INDEX[_WEEKDAY_SPELLINGS.get(word, word[:3])]
    mod = (m.groupdict().get("mod") or "").lower() or None
    mod = _ZH_WEEK_MODIFIERS.get(mod, mod)
    if mod == "upcoming":
        mod = "coming"
    day, reason = _resolve_weekday(wd, "week_next" if m.groupdict().get("nw") else mod, ctx.today)
    # Never combine two guesses (repairing a spelling and choosing a week).
    if reason and word in _WEEKDAY_SPELLINGS:
        return None
    return _Resolved(day, bool(reason), f"“{m.group(0).strip()}” {reason}; used {day}." if reason else "",
                     weekday_only=True, rank=1 if (mod and mod != "coming") or m.groupdict().get("nw") else 2)


def _r_paren_weekday(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    """'(四)' / '(Fri)' right after a date: used only to cross-check the date's weekday."""
    token = m.group("wd")
    if token.isdigit():
        wd = int(token) - 1
    elif token.isascii():
        wd = _DAY_INDEX[token.lower()[:3]]
    else:
        wd = min(_ZH_WD.index(token), 6)
    day, _ = _resolve_weekday(wd, None, ctx.today)
    return _Resolved(day, weekday_only=True, hint_only=True, rank=4)


def _r_en_textual(m: re.Match, ctx: _Ctx) -> Optional[_Resolved]:
    mon, dayv, year = m.group("mon"), int(m.group("day")), m.group("year")
    if not year and mon.lower().startswith("may") and mon[0] != "M":
        return None  # lowercase "may" is almost always the verb
    text = re.sub(r"^(?:on|by)\s+", "", m.group(0), flags=re.I)
    # Not dateparser: it moves today's own date to next year, and it is not available on Android.
    key = _PRINTED_MONTHS[mon.lower().replace(" ", "")]
    result, rolled = _month_day_to_date(_MONTH_INDEX[key], dayv, int(year) if year else None, ctx.today)
    if result is None:
        return _Resolved(None, warning=f"“{text}” is not a valid date.")
    return _Resolved(result, rolled, f"“{text}” has already passed this year; assumed next year ({result})." if rolled else "", rank=0)


def _c(pattern: str, flags: int = 0) -> re.Pattern:
    return re.compile(pattern.replace("@NUM@", _ZH_NUM), flags | re.X)


def _english(pattern: str) -> re.Pattern:
    # A CJK neighbor is a boundary in "Friday下午", a Latin letter in "FridayClub" isn't.
    return re.compile(pattern, re.I | re.ASCII)


_ON = r"(?:(?<![A-Za-z])(?:on|by)\s+)?"
_DAY_SHIFT = (r"(?:的[ \t]*)?(?:(?P<adjacent>隔天|翌日|次日|隔日)|"
              r"(?P<direction>再過|往[前後]推|前)[ \t]*(?P<count>@NUM@)[ \t]*[天日])")
_AFTER_DATE = _c(r"[ \t]*" + _DAY_SHIFT)


_RULES: list[_Rule] = [
    _Rule("lunar", _LUNAR, _r_lunar),
    _Rule("lunar_festival", _FESTIVAL_DATE, _r_lunar),
    _Rule("zh_soon", SOON_RE, _r_zh_soon),
    _Rule("zh_inclusive", _c(
        r"(?:從|自)?(?P<anchor>大後天|後天|後日|明天|明日|今天|今日|昨天|昨日|前天)\s*"
        r"(?:(?:算作?|當作|是|為|視為)\s*第\s*[一1]\s*[日天]|"
        r"起算?\s*\(\s*含\s*(?:(?P=anchor)|當[日天]|首日)\s*\))"
        r"\s*[,、;]?\s*第\s*(?P<ordinal>@NUM@)\s*[天日]"), _r_zh_inclusive),
    _Rule("zh_anchored", _c(
        r"(?:從|自)?(?P<anchor>大後天|後天|後日|明天|明日|今天|今日|昨天|昨日|前天)\s*"
        + _DAY_SHIFT), _r_zh_anchored),
    _Rule("zh_same_day", _c(r"(?P<month>下下個?月|下個?月|上個?月)" + _SAME_DAY), _r_zh_same_day),
    _Rule("zh_relative", _c(r"大後天|今天|今日|明天|明日|後天|後日|昨天|昨日|前天|今晚|今夜|今早|明晚|明早|今兒個?|明兒個?|(?<![之天日週月年])後[早晚](?=\s*@NUM@)"), _r_zh_relative),
    _Rule("zh_after", _c(
        r"(?P<anchor>(?:從|自)?(?:今天|今日|現在|今)(?:起算?|算起)\s*)?(?:(?P<after>(?<!超)再?過)\s*)?"
        r"(?P<n>@NUM@)\s*(?P<u>(?P<calendar_unit>個?月|年)|(?P<week>個?(?:星期|禮拜|[週周]))|天|日)"
        r"(?(after)(?:\s*[之以]?後)?|\s*[之以]?後)"
        rf"(?(calendar_unit)(?P<same_day>{_SAME_DAY})?)"
        r"(?(week)(?:[ \t]*的?[ \t]*(?:[週周]|星期|禮拜)[ \t]*(?P<wd>[%s]))?)" % _ZH_WD), _r_zh_after),
    _Rule("month_ordinal", _MONTH_ORDINAL, _r_month_ordinal),
    _Rule("month_weekday", _c(
        r"(?P<m>下下個?月|下個?月|這個?月|本月|上個月)\s*的?\s*"
        r"(?:(?:(?P<reverse>倒數)\s*)?第\s*(?P<n>[一二三四五1-5])|(?P<last>最後[一1]?))\s*個\s*(?:星期|禮拜|週)\s*(?P<wd>[%s])"
        % _ZH_WD), _r_month_weekday),
    _Rule("zh_weekday", _c(
        r"(?P<mod>再下|下下|下|這|本|上)?\s*個?\s*(?:週|星期|禮拜)\s*(?P<wd>[%s])"
        r"(?:的?(?:(?P<adjacent>隔天|翌日|次日|隔日)|(?P<direction>前|過)(?P<count>@NUM@)[日天]))?"
        % _ZH_WD), _r_zh_weekday),
    _Rule("zh_week_only", _c(r"(?P<mod>再下|下下|下)\s*個?\s*(?:週|星期|禮拜)(?![%s末])" % _ZH_WD), _r_zh_week_only),
    _Rule("zh_month_rel", _c(r"(?P<m>下下個?月|下個月|下月|這個月|本月|這月)\s*(?P<d>@NUM@)\s*[號日]"), _r_zh_month_rel),
    _Rule("zh_month_pos", _c(r"(?:(?P<m>下下個?月|下個月|下月|這個月|本月|這月|上個月)|(?P<mo>@NUM@)月|(?<![個每])月)(?P<pos>初|中|底|末)(?P<before>前|之前|以前|止|截止)?"), _r_zh_month_pos),
    # Dual-era year notes (e.g. 民國115年（西元2026年）) share one month and day.
    _Rule("dual_year", _c(
        r"(?<!\d)(?:(?:(?:中華)?民國|西元|公元)\s*)?(?P<y>%s|(?:19|20)\d{2})\s*(?P<year_unit>年)?\s*"
        r"[(〔【]\s*(?:(?:中華)?民國|西元|公元)?\s*(?P<alternate>%s|(?:19|20)\d{2})\s*年?\s*[)〕】]\s*"
        r"(?(year_unit)年?|年)\s*(?P<mo>@NUM@)\s*月\s*(?P<d>@NUM@)\s*[日號]"
        % (_ROC_YEAR, _ROC_YEAR)), _r_zh_absolute),
    _Rule("zh_relative_year", _c(
        r"(?P<relative_year>去|今|明|後)年\s*(?P<mo>@NUM@)\s*(?:月|[/.-])\s*"
        r"(?P<d>@NUM@)(?![\d/:點時]|\.\d)[日號]?"), _r_zh_absolute),
    _Rule("zh_absolute", _c(r"""(?:(?:(?:(?:中華)?民國\s*|(?<![零〇一二三四五六七八九十百]))(?P<roc>%s)|(?:(?:中華)?民國\s*)?(?P<y>\d{4}|(?<!\d)%s))\s*年\s*)?(?P<mo>@NUM@)\s*月\s*
                              (?P<d>(?:@NUM@|廿[一二三四五六七八九]?|卅一?)\s*[日號]|\d{1,2}(?![\d點時:]))""" % (_ROC_ZH, _ROC_YEAR)), _r_zh_absolute),
    # A printed year can precede a numeric month/day even when the year has a 年 suffix.
    _Rule("year_numeric_md", _c(
        r"(?:(?:中華)?民國\s*)?(?<![A-Za-z\d零〇一二三四五六七八九十百])"
        r"(?:(?P<y>%s|(?:19|20)\d{2})|(?P<roc>%s))\s*年\s*"
        r"(?P<mo>\d{1,2})\s*[/.\-]\s*%s"
        % (_ROC_YEAR, _ROC_ZH, _NUMERIC_DAY)), _r_zh_absolute),
    # Seven digits alone could be an ID. Require an era marker (explicit or from a date field).
    _Rule("compact_roc", _c(r"(?:中華)?民國\s*(?P<y>%s)(?P<m>\d{2})(?P<d>\d{2})(?![\dA-Za-z])(?:\s*日)?"
                            % _ROC_YEAR), _r_numeric_roc),
    _Rule("numeric_roc", _c(r"""(?:(?:中華)?民國\s*)?(?<![A-Za-z\d/.\-])(?<!\d:)(?P<y>%s)
                                 \s*(?P<sep>[/.\-])\s*(?P<m>\d{1,2})\s*(?P=sep)\s*%s"""
                                 % (_ROC_YEAR, _NUMERIC_DAY)), _r_numeric_roc),
    _Rule("numeric_ymd", _c(r"(?<![\d/.\-])(?<!\d:)(?P<y>\d{4})(?:\s?/\s?|[.\-])(?P<m>\d{1,2})(?:\s?/\s?|[.\-])(?P<d>\d{1,2})(?![\d/:])"), _r_numeric_ymd),
    _Rule("numeric_md", _c(r"(?<![\d/.\-])(?<!\d:)(?P<a>\d{1,2})\s?/\s?(?P<b>\d{1,2})(?:\s?/\s?(?P<y>\d{4}|\d{2}))?(?![\d/:])"), _r_numeric_md),
    # Only take a numeric weekday with an explicit prefix: (2) alone can be a session number.
    _Rule("paren_weekday_zh", _c(
        r"(?<=[\d日號])[ \t]?[(\[【〔]\s*(?P<prefix>週|星期|禮拜)?\s*"
        r"(?P<wd>(?(prefix)[1-7%s]|[%s]))\s*[)\]】〕]" % (_ZH_WD, _ZH_WD)), _r_paren_weekday),
    _Rule("paren_weekday_en", _english(
        r"(?<=[\d日號])[ \t]?[(\[【〔]\s*(?P<wd>%s)\.?\s*[)\]】〕]" % _EN_WD), _r_paren_weekday),
    # A team or project can also be called TMR. Require an adjacent clock or period.
    _Rule("chat_tomorrow", _english(
        r"(?<![@./])\b(?:tmrw?|tmrrow|2moro|2morrow|t *o *m *(?:m *)?o *r *(?:r *)?o *w)\b\.?"
        r"(?=[ \t]*(?:(?:at|from)\s+)?(?:\d{1,2}(?::\d{2}|\s*[ap]\.?m\.?)"
        r"|上午|下午|中午|早上|晚上|凌晨|早晨|傍晚))"),
        lambda m, ctx: _Resolved(ctx.today + dt.timedelta(days=1))),
    _Rule("en_today_period", _english(
        r"\bthis\s+(?P<part>morning|afternoon|evening|night)\b"
        r"(?=\s*(?:(?:at|from|around)\s+)?(?:\d{1,2}(?:[:點時]|\s*[ap]\.?m\.?\b|\b)|[一二兩三四五六七八九十]+[點時]|$))"),
        lambda m, ctx: _Resolved(ctx.today, hint=m["part"].lower())),
    _Rule("en_relative", _english(r"\b(?:the\s+day\s+after\s+tomorrow|day\s+after\s+tomorrow|tomorrow|today|tonight|yesterday)\b"), _r_en_relative),
    _Rule("en_in_n", _english(r"\bin\s+(?P<n>\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty)\s+(?P<u>days?|weeks?|months?|years?)\b"), _r_en_in_n),
    _Rule("en_next_period", _english(r"\bnext\s+(?P<u>week|month)\b(?!\s*,?\s*(?:on\s+)?(?:%s)\b)" % _EN_WD), _r_en_next_period),
    _Rule("en_weekday_nextweek", _english(r"\b(?:on\s+)?(?P<nw>next\s+week)\s*,?\s*(?:on\s+)?(?P<wd>%s)\b\.?" % _EN_WD), _r_en_weekday),
    _Rule("en_weekday_after", _english(r"\b(?:on\s+)?(?P<wd>%s)\.?\s+(?P<nw>next\s+week)\b" % _EN_WD), _r_en_weekday),
    _Rule("mixed_weekday", _english(
        r"(?P<mod>再下|下下|下|這|本|上) *個? *(?:週|星期|禮拜) *(?P<wd>%s)\b\.?" % _EN_WD), _r_en_weekday),
    _Rule("weekday_spelling", _english(
        r"\b(?P<mod>this|next|last) +(?P<wd>%s)\b(?= +(?:at +)?(?:\d{1,2}:\d{2}|\d{1,2} *[ap]m\b))"
        % "|".join(_WEEKDAY_SPELLINGS)), _r_en_weekday),
    _Rule("en_weekday", _english(r"\b(?:(?:on|by)\s+)?(?:(?P<mod>next|this|last|coming|upcoming)\s+)?(?P<wd>%s)\b\.?" % _EN_WD), _r_en_weekday),
    # Explicit English month codes. Compact DMY works because the letters separate
    # both numbers. Require matching separators in the other orders and keep IDs intact.
    _Rule("en_code_dmy", _english(
        rf"\b{_ON}(?P<day>\d{{1,2}})(?P<sep>[-/.]?)(?P<mon>{_MONTHS})(?P=sep)(?P<year>\d{{4}})\b"), _r_en_textual),
    _Rule("en_code_ymd", _english(
        rf"\b{_ON}(?P<year>\d{{4}})(?P<sep>[-/.])(?P<mon>{_MONTHS})(?P=sep)(?P<day>\d{{1,2}})\b"), _r_en_textual),
    _Rule("en_code_mdy", _english(
        rf"\b{_ON}(?P<mon>{_MONTHS})(?P<sep>[-/.])(?P<day>\d{{1,2}})(?P=sep)(?P<year>\d{{4}})\b"), _r_en_textual),
    _Rule("en_textual_md", _english(r"\b%s(?P<mon>%s)\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:\s*,?\s*(?P<year>\d{4}))?(?!\d)" % (_ON, _MONTHS)), _r_en_textual),
    _Rule("en_printed_mdy", _english(
        r"\b%s(?P<mon>%s)\.? +(?P<day>\d{1,2})(?: *, *| +)(?P<year>(?:19|20)\d{2})\b"
        % (_ON, _MONTH_LETTERS)), _r_en_textual),
    _Rule("en_printed_dmy", _english(
        r"(?<!\d:)\b%s(?P<day>\d{1,2}) +(?P<mon>%s)\.?(?: *, *| +)(?P<year>(?:19|20)\d{2})\b"
        % (_ON, _MONTH_LETTERS)), _r_en_textual),
    _Rule("en_textual_dm", _english(r"(?<!\d:)\b%s(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>%s)\b\.?(?:\s*,?\s*(?P<year>\d{4}))?" % (_ON, _MONTHS)), _r_en_textual),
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
_RANGE_GAP = re.compile(
    r"^\s*(?P<time>[^~〜～–—\-至到]{0,16}?)\s*(?P<sep>(?:起\s*)?(?:%s|\bto\b|\buntil\b|\bthrough\b))"
    r"\s*(?P<next_year>次年|翌年)?\s*$" % _SEPARATOR, re.I)
# A dash touching the last clock digit blocks the ordinary short-date rule.
_BEFORE_SHORT_DATE = re.compile(r"\s*(?:[01]?\d|2[0-3]):[0-5]\d(?=-\d{1,2}/)")
# Right after the first day: "-12/22", "-2027/1/2", "-22", "至22日" (the rules above do not see a date after "-").
_RANGE_NEXT = re.compile(r"""\s*(?P<sep>%s)\s*(?:(?:(?P<y>\d{4}|%s)\s?/\s?)?(?P<mo>\d{1,2})\s?/\s?(?P<md>\d{1,2})
                             |(?P<d>\d{1,2}|[一二三四五六七八九十]{1,3})(?!\s*[日天]\s*[之以]?後)\s*[日號]?)(?![\d/.:點時月])""" % (_SEPARATOR, _ROC_YEAR), re.X)
_MAX_RANGE_DAYS = 366


def _last_day(first: dt.date, year: Optional[int], month: int, day: int) -> Optional[dt.date]:
    """The last day of a range: in the given year, else in the first day's year or, past December, the next."""
    try:
        last = dt.date(year or first.year, month, day)
        if last < first and year is None and month < first.month:
            last = dt.date(first.year + 1, month, day)       # "12/30-1/2"
    except ValueError:
        return None
    return last if 0 < (last - first).days <= _MAX_RANGE_DAYS else None


_PERIOD_END = _c(
    r"(?:同(?:年\s*(?P<mo>@NUM@)?)?|(?P<next>次|翌))\s*月\s*"
    r"(?:(?P<day>@NUM@)\s*[日號]|(?P<last>末日|最後一天)|同一?[日天])")


def _period_end(first: dt.date, match: re.Match) -> Optional[dt.date]:
    """Resolve a partial end date from the first endpoint, not the day of capture."""
    if match["next"]:
        if (first.year, first.month) == (9999, 12):
            return None
        base = add_months(first.replace(day=1), 1)
    else:
        base = first
    month = zh_to_int(match["mo"]) if match["mo"] else base.month
    if not month or month > 12:
        return None
    if match["last"]:
        last = dt.date(base.year, month, calendar.monthrange(base.year, month)[1])
        return last if last >= first else None
    day = zh_to_int(match["day"]) if match["day"] else first.day
    return _last_day(first, base.year, month, day) if day else None


def _range_spans(text: str, start: int, sep: int, end: int) -> list[tuple[int, int]]:
    """Consume official date-range wording only after validating both endpoints."""
    spans = [(sep, end)]
    if prefix := re.search(r"(?<![\u3400-\u9fff])自 *$", text[:start]):
        spans.append(prefix.span())
    if suffix := re.match(r" *止(?=$|[\s,。;])", text[end:]):
        spans.append((end, end + suffix.end()))
    return spans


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
        if period := _PERIOD_END.search(text, after, after + 44):
            gap = _RANGE_GAP.fullmatch(text[after:period.start()])
            if gap and not gap["next_year"] and (not gap["time"].strip() or find_time(gap["time"]).start):
                if last := _period_end(r1.date, period):
                    second = next((r for r, _, s in resolved if period.start() <= s[0] and s[1] <= period.end()), None)
                    sep = after + gap.start("sep")
                    return r1, second, last, period[0], sep, _range_spans(text, s1[0], sep, period.end())
        clock = _BEFORE_SHORT_DATE.match(text, after)
        m = _RANGE_NEXT.match(text, clock.end() if clock else after)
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
            if r2.day_offset is not None:
                if m["next_year"] or not 0 < r2.day_offset <= (dt.date.max - r1.date).days:
                    continue
                last = r1.date + dt.timedelta(days=r2.day_offset)
            elif r2.weekday_only:                                  # "下週三到週五": the next such weekday
                last = r1.date + dt.timedelta(days=(r2.date.weekday() - r1.date.weekday()) % 7)
            elif r2.rank == 0:
                year = r2.date.year if re.search(r"\d{4}|民國|\d{3}年", l2) else None
                if m["next_year"]:
                    if year is not None:
                        continue
                    year = r1.date.year + 1
                last = _last_day(r1.date, year, r2.date.month, r2.date.day)
            else:
                last = r2.date
            if last and 0 < (last - r1.date).days <= _MAX_RANGE_DAYS:
                sep = s1[1] + m.start("sep")
                return r1, r2, last, l2, sep, _range_spans(text, s1[0], sep, s2[1])
    return None


_SCAN_DATE_CHARS = {**SCAN_DIGITS, **str.maketrans("午用冃曰目囗", "年月月日日日")}
_SCAN_DATE = re.compile(
    r"(?<![A-Za-z0-9_/@])(?:"
    r"[\dOoIl]{3,4}(?P<sep>[/.-])[\dOoIl]{1,2}(?P=sep)[\dOoIl]{1,2}"
    r"|(?:[\dOoIl]{3,4}年)?[\dOoIl]{1,2}月[\dOoIl]{1,2}[日號]"
    r"|\d{3,4}[年午]\d{1,2}[月用冃]\d{1,2}(?:[日號]|[曰目囗](?=$|\s|[,。(]|上午|下午|晚上|中午|凌晨))"
    r"|[\dOoIl]{2}/[\dOoIl]{2})(?![A-Za-z0-9_/@])")


def _scanned_date(m: re.Match) -> str:
    """Only repair complete, valid dates. Keep character offsets for masking."""
    raw = m[0]
    fixed = raw.translate(_SCAN_DATE_CHARS)
    if fixed != raw and re.search(r"[午用冃曰目囗]", raw):
        # With an uncertain unit, require an otherwise intact year, month and day.
        if sum(a != b for a, b in zip(raw, fixed)) != 1:
            return raw
    if raw == fixed or sum(c.isdecimal() for c in raw) < 3:
        return raw
    *years, month, day = re.findall(r"\d+", fixed)
    year = years[0] if years else "2000"  # allow Feb 29 without assuming its year
    if not re.fullmatch(r"(?:19|20)\d{2}|" + _ROC_YEAR, year):
        return raw
    try:
        dt.date(_full_year(year), int(month), int(day))
    except ValueError:
        return raw
    return fixed


def find_date(text: str, now: dt.datetime, *, agenda_item: bool = False) -> DateMatch:
    """Find the event date in (normalized) ``text``; ``now`` is the timezone-aware reference time."""
    if "年" in text and "月" in text:
        # Never translate a financial numeral in the title, phase or venue name.
        text = _WRITTEN_DATE.sub(lambda m: m[0].translate(FINANCIAL_DIGITS), text)
    if re.search(r"[OoIl午用冃曰目囗]", text) and re.search(r"[/年月.-]", text):
        text = _SCAN_DATE.sub(_scanned_date, text)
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
    period_names = set()
    shifted_until = 0
    for start, end, rule, m in chosen:
        if start < shifted_until:
            continue  # 再過三天 has already been applied to the preceding date
        # "月末盤點" may name a task. Decide after seeing dates on either side of the name.
        if (rule.name == "zh_month_pos" and not (m["m"] or m["mo"] or m["before"])
                and re.match(r"[\u3400-\u9fff]{2}", text[end:])):
            period_names.add((start, end))
        res = rule.resolve(m, ctx)
        if res is None:
            continue
        label = m.group(0).strip()
        if res.hint_only:
            hints.append((res, label, (start, end)))
            continue
        if res.date and rule.name in {"numeric_ymd", "numeric_md", "numeric_roc", "zh_absolute", "zh_relative_year", "compact_roc", "dual_year"}:
            # In dual-calendar notices, consume the marker only when a matching
            # Gregorian date follows it. The lunar expression keeps its own warning.
            prefix = re.search(r"(?:[國公陽]曆|[西公]元)[ \t]*$", text[max(0, start - 6):start])
            if prefix:
                start -= len(prefix[0])
        if res.rank == 0 and res.date and (shift := _AFTER_DATE.match(text, end)):
            delta = _offset_days(shift)
            if delta and dt.date.min - res.date <= delta <= dt.date.max - res.date:
                res.date += delta
                end = shifted_until = shift.end()
                label = text[start:end].strip()
        result.spans.append((start, end))
        if res.hint and not result.period_hint:
            result.period_hint = res.hint
        if res.date is None:
            if res.ambiguous:
                result.ambiguous = True
                result.text = label
            if res.warning:
                result.warnings.append(res.warning)
            continue
        resolved.append((res, label, (start, end)))
    if period_names and (agenda_item or any(r.rank <= 2 and not r.period for r, _, _ in resolved)):
        result.spans = [span for span in result.spans if span not in period_names]
        resolved = [row for row in resolved if row[2] not in period_names]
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
