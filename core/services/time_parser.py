"""Time recognition (Traditional Chinese + English) with 24-hour conversion.

Rules
  * 12/24-hour conversion handles noon (12 PM / 中午12點 = 12:00) and midnight (12 AM = 00:00).
  * A time with no AM/PM or period word ("3點", "at 3") gets a business-hours guess (1-6 -> PM,
    7-11 -> AM) and is flagged ambiguous. "HH:MM" is read as a 24-hour clock except 1:00-6:59 without
    a leading zero, which is also flagged ("3:30" -> 15:30, but "03:30" is 03:30). A missing time is never invented.
  * HHMM without a colon ("0900", "1330", "0900-1030") is a 24-hour clock, but only when the context says
    "time": the number starts a line, follows a time word (時間/開始/at/from...), is followed by an event
    word, or forms a range. Codes ("會議室 0900", "專案編號 1030", "1030 會議室") are never times, and
    invalid values ("2460") produce a warning instead of a time.
  * In ranges the missing AM/PM of one side is taken from the other ("下午兩點到四點", "9-11am").
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, replace
from typing import Optional

from core.services.location_parser import EN_ROOM, ROOM_NAME, room_lists
from core.services.text_preprocessor import FINANCIAL_DIGITS, SCAN_DIGITS, zh_to_int

_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*$")


# ---------------------------------------------------------------------------
# Strict helpers (also used by the UI)
# ---------------------------------------------------------------------------
def parse_time(value: object) -> Optional[dt.time]:
    """Parse 24-hour HH:MM; returns None if invalid."""
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value)
    if not match:
        return None
    try:
        return dt.time(int(match[1]), int(match[2]))
    except ValueError:
        return None


def format_time(value: Optional[dt.time]) -> str:
    return value.strftime("%H:%M") if value else ""


def default_end_time(start: dt.time, minutes: int) -> Optional[dt.time]:
    """Start + duration, or None if that would be invalid or pass midnight."""
    if minutes <= 0:
        return None
    base = dt.datetime.combine(dt.date(2000, 1, 1), start)
    end = base + dt.timedelta(minutes=minutes)
    return end.time() if end.date() == base.date() else None


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------
_ZH_NUM = r"(?:\d{1,2}|[零〇一二兩三四五六七八九十]{1,3})"
_ZH_PERIOD = r"(?:凌晨|清晨|早上|早晨|上午|中午|下午|午後|傍晚|晚上|晚間|夜晚|夜裡|半夜|午夜)"
_PERIOD_CLASS = {"凌晨": "dawn", "清晨": "morning", "早上": "morning",
                 "次晨": "morning", "翌晨": "morning", "隔晨": "morning", "早晨": "morning", "上午": "morning",
                 "中午": "noon", "下午": "afternoon", "午後": "afternoon", "傍晚": "evening", "晚上": "night",
                 "晚間": "night", "夜晚": "night", "夜裡": "night", "半夜": "midnight", "午夜": "midnight",
                 "morning": "morning", "afternoon": "afternoon", "evening": "evening", "night": "night"}
# Restrict homophones to the end of a clock token. A title can start with 伴手禮 or 份量.
_MINUTE_VARIANTS = FINANCIAL_DIGITS | str.maketrans({"廿": "二十", "卅": "三十", "卌": "四十"})
_ZH_UNIT = r"""(?:[點時奌]\s*(?:
    (?P<half%(s)s>半|(?<!\s)伴(?=$|[\s,。!到至]))|(?P<q%(s)s>[一二三123])\s*刻|
    (?P<m%(s)s>[廿卅卌][一二三四五六七八九]?(?=\s*分)|[壹貳參叁肆伍陸柒捌玖拾][壹貳參叁肆伍陸柒捌玖拾十零]{0,2}(?=\s*分)|@NUM@)
    \s*(?:分|(?<!\s)份(?=$|[\s,。!到至]))?|整)?|:(?P<mm%(s)s>\d{2}))"""
_ZH_UNIT_RANGE_T1 = _ZH_UNIT.replace("|整", "") + "?"  # first half of a range may omit 點 ("2-4點")
_AMPM = r"[ap]\.?m\.?"


def _c(pattern: str, flags: int = 0) -> re.Pattern:
    return re.compile(pattern.replace("@NUM@", _ZH_NUM).replace("@PERIOD@", _ZH_PERIOD), flags | re.X)


_ZH_SINGLE = _c(r"""
    (?:(?:從|自|於|在|大約|大概|約|抓|預計|預估)\s*)?(?:(?P<p>@PERIOD@)\s*)?(?<![第有\d])(?P<h>@NUM@)\s*""" + _ZH_UNIT % {"s": ""} + r"""(?:\s*(?:左右|前後|上下))?(?![點\d])""")
_ZH_RANGE = _c(r"""
    (?:(?:從|自|於|在|大約|大概|約|抓|預計|預估)\s*)?(?:(?P<p1>@PERIOD@)\s*)?(?<![第有\d])(?P<h1>@NUM@)\s*""" + _ZH_UNIT_RANGE_T1 % {"s": "1"} + r"""
    \s*(?:到|至|~|〜|-|–|—)\s*(?:(?:隔天|翌日|隔日|次日)\s*)?
    (?:(?P<p2>@PERIOD@|[次翌隔]晨)\s*)?(?P<h2>@NUM@)\s*""" + _ZH_UNIT % {"s": "2"} + r"""(?:\s*(?:左右|前後|上下))?(?![點\d])""")
_EN_PRE = r"(?:(?<![\w])(?:from|at|around|by|between)\s+|@\s*)?"
_EN_PERIOD = r"(?:(?P<p>morning|afternoon|evening|night)\s+)?"
# Prefix notation in bilingual schedules, e.g. "PM 03:00 至 PM 04:30".
_PREFIX_CLOCK = r"(?<![A-Za-z0-9])(?P<ap%s>" + _AMPM + r")\s*(?P<h%s>0?[1-9]|1[0-2]):(?P<m%s>[0-5]\d)(?!\d)"
_PREFIX_SINGLE = _c(_PREFIX_CLOCK % ("", "", ""), re.I)
_PREFIX_RANGE = _c(
    _PREFIX_CLOCK % ("1", "1", "1") + r"\s*(?:to|until|到|至|-|–|—|~|〜)\s*"
    r"(?:(?P<ap2>" + _AMPM + r")\s*)?(?P<h2>0?[1-9]|1[0-2]):(?P<m2>[0-5]\d)(?!\d)", re.I)
_EN_SINGLE = _c(_EN_PRE + _EN_PERIOD + r"""(?<![\d:])
    (?:(?P<h>0?[1-9]|1[0-2])(?::(?P<m>\d{2}))?\s*(?P<ap>""" + _AMPM + r""")(?![a-z])
      |(?P<h24>\d{1,2}):(?P<m24>\d{2})(?![\d:]|\s*""" + _AMPM + r""")
      |(?P<hb>\d{1,2})\s*o'?clock\b
      |(?<![A-Za-z0-9_])(?P<noon>noon|midnight)(?![A-Za-z0-9_]))
    (?:\s+in\s+the\s+(?P<p2>morning|afternoon|evening))?""", re.I)
_EN_AT_BARE = _c(_EN_PERIOD + r"""(?<![\w])at\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?
    (?=\s*(?:[,.;!?)]|$)|\s+(?:and|to|for|with|on|in|then|we|i|let)\b)""", re.I)
_EN_ENDPOINT = (r"(?:(?<![A-Za-z0-9_])(?P<word{key}>noon|midnight)(?![A-Za-z0-9_])|"
                r"(?P<h{key}>\d{1,2})(?::(?P<m{key}>\d{2}))?\s*(?P<ap{key}>" + _AMPM + r")?)")
NEXT_DAY_EN = r"(?:the\s+)?(?:next|following)\s+day(?![a-z])"
_NEXT_PREFIX = rf"(?:(?P<tomorrow_before>{NEXT_DAY_EN})\s+)?"
_NEXT_SUFFIX = rf"(?:\s*(?P<tomorrow_after>\(\s*{NEXT_DAY_EN}\s*\)|{NEXT_DAY_EN}(?!\s+[a-z])))?"
_EN_RANGE = _c(
    r"(?:(?<![\w])(?:from|between|at)\s+)?" + _EN_PERIOD + r"(?<![\d:])"
    + _EN_ENDPOINT.replace("{key}", "1")
    + r"\s*(?:to|until|till|through|and|到|至|-|–|—|~|〜)\s*"
    + _NEXT_PREFIX
    + _EN_ENDPOINT.replace("{key}", "2") + r"(?![a-z\d:])"
    + _NEXT_SUFFIX, re.I)


@dataclass(frozen=True)
class _T:
    h: int
    m: int = 0
    period: Optional[str] = None   # dawn/morning/noon/afternoon/evening/night/midnight
    ap: Optional[str] = None       # "am" / "pm"
    colon: bool = False
    zero: bool = False             # written with a leading zero ("06:00"): a 24-hour clock unless AM/PM is given
    special: Optional[str] = None  # "midnight" for the English word
    exact: bool = False            # HHMM: an explicit 24-hour clock, never guessed


@dataclass
class TimeMatch:
    start: Optional[dt.time] = None
    end: Optional[dt.time] = None
    spans: list[tuple[int, int]] = field(default_factory=list)
    ambiguous: bool = False
    warnings: list[str] = field(default_factory=list)
    text: str = ""


# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------
_AGENDA_PERIOD = re.compile(
    rf"(?P<period>{_ZH_PERIOD}|morning|afternoon|evening|night|{_AMPM})(?: *場| *議程| +session)?", re.I)


def agenda_period(heading: str) -> Optional[str]:
    """Return a hint only when the entire heading identifies a time of day."""
    match = _AGENDA_PERIOD.fullmatch(heading)
    if not match:
        return None
    word = match["period"].lower().replace(".", "")
    return {"am": "morning", "pm": "afternoon"}.get(word, _PERIOD_CLASS.get(word))


def _hour_with_period(h: int, period: str) -> Optional[int]:
    if h >= 13:
        return h if h <= 23 else None
    if h == 0:
        return 0
    table = {
        "dawn": 0 if h == 12 else h,
        "morning": h,
        "noon": h if h in (11, 12) else (h + 12 if h < 11 else None),
        "afternoon": 12 if h == 12 else h + 12,
        "evening": 0 if h == 12 else h + 12,
        "night": 0 if h == 12 else (h if h <= 4 else h + 12),
        "midnight": 0 if h == 12 else h,
    }
    return table[period]


def _resolve_one(t: _T, default_period: Optional[str]) -> Optional[tuple[int, bool, bool]]:
    """Return (hour24, ambiguous, midnight) or None if the hour is invalid."""
    if t.special == "midnight":
        return 0, True, True
    if t.exact:
        return t.h, False, t.h == 0 and t.m == 0
    h = t.h
    if t.ap:
        if not 1 <= h <= 12:
            return None
        hour = h % 12 + (12 if t.ap == "pm" else 0)
        return hour, False, hour == 0 and t.m == 0
    period = t.period or default_period
    if period:
        hour = _hour_with_period(h, period)
        return (None if hour is None else (hour, False, hour == 0 and h == 12 and t.m == 0))
    if h > 23:
        return None
    if h >= 13 or h == 0:
        return h, False, False
    if t.colon:
        return (h, False, False) if (t.zero or h == 12 or 7 <= h <= 11) else (h + 12, True, False)
    if h == 12:
        return 12, True, False
    return (h + 12 if h <= 6 else h), True, False


def _clock(hour: int, minute: int) -> Optional[dt.time]:
    return dt.time(hour, minute) if 0 <= hour <= 23 and 0 <= minute <= 59 else None


def explicit_next_day(label: str) -> bool:
    """The day marker belongs to the end of a clock range."""
    if "day" in label.lower() and (span := _EN_RANGE.fullmatch(label) or _HHMM_RANGE.fullmatch(label)):
        if span["tomorrow_before"] or span["tomorrow_after"]:
            return True
    return bool(re.search(
        r"(?:至|到|迄|~|〜|-|–|—|to|until|till|through|and)\s*"
        r"(?:隔天|翌日|隔日|次日|[次翌隔]晨|24:?00$|(?:24|二十四) *(?:時|點)(?:整| *0{1,2}分?)?$|midnight$)",
        label, re.I))


def overnight(start_hour: int, end_hour: int) -> bool:
    """Treat only evening to early morning as an implicit change of day."""
    return 18 <= start_hour <= 23 and 0 <= end_hour <= 8


def _resolve_pair(t1: _T, t2: _T, default_period: Optional[str], label: str):
    """Resolve a range; returns (start, end|None, ambiguous, warnings) or None."""
    warnings: list[str] = []
    if explicit_next_day(label):
        # The second clock belongs to a different day. Never inherit "evening"
        # from the start or limit the finish to an early morning hour.
        first = _resolve_one(t1, default_period)
        # 24:00 denotes the end of the day only on the right side of an interval.
        if (t2.h, t2.m) == (24, 0) and not (t2.ap or t2.period):
            t2 = _T(0, 0, colon=True, zero=True)
        last = _resolve_one(t2, None)
        if first is None or last is None:
            return None
        start, end = _clock(first[0], t1.m), _clock(last[0], t2.m)
        return (start, end, first[1] or last[1], warnings, first[2]) if start and end else None
    marked1, marked2 = bool(t1.ap or t1.period), bool(t2.ap or t2.period)
    inherited_start = False
    if not marked1 and marked2 and not default_period:
        t1, inherited_start = replace(t1, ap=t2.ap, period=t2.period), True
    elif marked1 and not marked2 and not default_period:
        t2 = replace(t2, ap=t1.ap, period=t1.period)
    r1 = _resolve_one(t1, default_period)
    if r1 is None:
        return None
    h1, amb, mid = r1
    both_bare = not (marked1 or marked2) and not default_period and not (t1.colon and t2.colon) \
        and t1.h < 13 and t2.h < 13 and t1.h != 0
    if both_bare:   # end follows the start's half of the day
        h2 = 12 if t2.h == 12 else t2.h % 12 + (12 if h1 >= 12 else 0)
        amb = True
    else:
        r2 = _resolve_one(t2, default_period)
        if r2 is None:
            return None
        h2, amb2, mid2 = r2
        amb, mid = amb or amb2, mid or mid2
    start_minutes, end_minutes = h1 * 60 + t1.m, h2 * 60 + t2.m
    if end_minutes <= start_minutes:
        end_explicit = bool(t2.ap or t2.period) and not (marked1 and not marked2)
        if overnight(h1, h2) and (marked2 or t2.zero or t2.h == 0):
            start = _clock(h1, t1.m)
            return (start, _clock(h2, t2.m), amb, warnings, False) if start else None
        if inherited_start and h1 >= 12 and (h1 - 12) * 60 + t1.m < end_minutes:
            h1 -= 12
        elif not end_explicit and h2 + 12 < 24 and (h2 + 12) * 60 + t2.m > start_minutes:
            h2 += 12
        else:
            warnings.append(f"The end time in “{label}” is not after the start time and was ignored.")
            h2 = None
    start = _clock(h1, t1.m)
    end = _clock(h2, t2.m) if h2 is not None else None
    return (start, end, amb, warnings, mid) if start else None


# ---------------------------------------------------------------------------
# HHMM and explicitly marked HMM: only a time when the context says so
# ---------------------------------------------------------------------------
_NUM_L = r"(?<![\d/#$A-Za-z\-])(?<!\d[.,])"
_HHMM_L = _NUM_L + r"(?:(?P<period>" + _ZH_PERIOD + r")[ \t]*)?"
_HHMM_R = r"(?!\d|[.,:/-]\d|[A-Za-z])"
# Compact 12-hour notation is marked explicitly. A leading AM/PM requires a
# space so product codes like PM0120 remain intact.
_COMPACT_12 = r"(?P<h>0[1-9]|1[0-2])(?P<m>[0-5]\d)"
_COMPACT_AP = r"(?P<ap>" + _AMPM + r")"
_COMPACT_MARKED = (
    re.compile(_NUM_L + _COMPACT_AP + r"[ \t]+" + _COMPACT_12 + _HHMM_R, re.I),
    re.compile(_NUM_L + _COMPACT_12 + r"[ \t]*" + _COMPACT_AP + _HHMM_R, re.I),
)
# A suffix is meaningful on a four-digit clock, but 時間 and 時程 can start the title.
_HHMM_UNIT = r"(?P<unit_%s>(?<=\d{4})[ \t]*(?:時整|時(?![間數段程區差薪報代光])|hrs(?![A-Za-z])))?"
_HHMM_SINGLE = re.compile(_HHMM_L + r"(?P<a>\d{3,4})" + _HHMM_UNIT % "a" + _HHMM_R, re.I)
_HHMM_RANGE = re.compile(
    r"(?:(?<!\w)(?:自|從)[ \t]*)?" + _HHMM_L + r"(?P<a>\d{1,2}:?\d{2})" + _HHMM_UNIT % "a"
    + r"\s*(?:(?P<paired>起 *[,，])|(?:(?P<begin>起|開始) *)?(?:-|~|〜|–|—|至|到|(?P<until>迄)|to|until))\s*"
    + r"(?P<tomorrow_zh>次日|隔天|隔日|翌日)?[ \t]*" + _NEXT_PREFIX
    + r"(?P<b>\d{1,2}:?\d{2})" + _HHMM_UNIT % "b" + _NEXT_SUFFIX
    + r"(?(paired) *止(?=$|[\s,。;、!])|(?: *(?:止|結束)(?=$|[\s,。;、!]))?)" + _HHMM_R, re.I)
_DURATION_PREFIX = re.compile(r"(?:工時|總計|累計|時數|耗時|總長|持續|時長|duration|total|lasting|for)\s*[:：]?\s*$", re.I)
_LOCATION_FIELD = re.compile(r"(?:地點|場地|地址|(?<![A-Za-z])(?:location|venue|where|address|place))\s*[:：]\s*$", re.I)
_TIME_FIELD = re.compile(r"(?:時間|時段|(?<![A-Za-z])(?:time|when))\s*[:：]\s*$", re.I)
_NEG_BEFORE = re.compile(
    rf"(?:{ROOM_NAME}|房|室|樓|棟|號|編號|代號|代碼|碼|案號|專案|單號|序號|工號|員編|分機|電話"
    rf"|(?<![A-Za-z])(?:{EN_ROOM}|no|id|code|project|ticket|ext|tel|phone|zip|fy)\.?|[#$＄￥¥]|NT\$?)\s*[:：#]?\s*$", re.I)
_NEG_AFTER = re.compile(
    rf"^\s?(?:{ROOM_NAME}|室|樓|棟|號|年(?!度|終|會|初|中|末|假|節)|月(?!會|報|考|[初中末底][\u3400-\u9fff])|日(?!程|期)|元|塊|人(?!員|事|力|資)|位(?!置)|個|次|筆|件|張"
    r"|公里|公尺|公斤|公分|分鐘|小時|天(?!氣)|km\b|kg\b|cm\b|mm\b|m\b|%|hrs?\b|hours?\b|minutes?\b|mins?\b|days?\b"
    r"|people\b|persons?\b|yuan\b|ntd\b|usd\b|px\b)", re.I)
_STRONG_BEFORE = re.compile(
    r"(?:時間|時段|開始|開會|起|從|自|約|大約|抓|預計|預估|準時|定於|訂於|提前|延至|改至|改為|改成|至|到"
    r"|(?<![A-Za-z])(?:at|from|by|until|till|before|after|around|starting|start|begins?)|@)\s*[:：為是]?\s*$", re.I)
_AT_BEFORE = re.compile(r"[在於]\s*$")
_POS_AFTER = re.compile(
    r"^\s?(?:開始|結束|開會|會議|出發|集合|報到|上班|下班|到達|抵達|起|前|後|截止|準時|見面|碰面|簡報|面談|午餐|晚餐|用餐|午休"
    r"|訓練|上課|下課|會面|討論|說明會|活動|meeting\b|start|begin|departure|lunch|dinner|call\b|interview|class\b)", re.I)


def _hhmm_valid(token: str) -> bool:
    return int(token[:2]) <= 23 and int(token[2:]) <= 59


def _looks_like_year(token: str) -> bool:
    """"2026 展昭高雄寵物用品展", "2027 Chosen Festival": a year in a name, not 20:26. Clock times written as HHMM
    are almost always on the five minutes ("2030 聚餐"), so only 20xx that is not is taken as a year."""
    return token.startswith("20") and int(token[2:]) % 5 != 0


def follows_code_label(prefix: str) -> bool:
    """Keep the room/code context even when deciding where to split a line."""
    return bool(_NEG_BEFORE.search(prefix) or _LOCATION_FIELD.search(prefix))


def _hhmm_context(text: str, start: int, end: int) -> str:
    """Classify a compact clock candidate: 'neg' (a code/quantity), 'at' (after 在/於), 'pos', or 'unsure'."""
    line_begin = text.rfind("\n", 0, start) + 1
    before = text[max(line_begin, start - 16):start]
    line_end = text.find("\n", end)
    after_line = text[end:(line_end if line_end != -1 else len(text))]
    # An attached case suffix identifies a project number. "0900 案件審查" still starts at nine.
    if follows_code_label(before) or _NEG_AFTER.match(after_line) or re.match(r"案(?!件)", after_line):
        return "neg"
    # Accept a colon directly before HHMM only for an explicit time label.
    if _TIME_FIELD.search(before):
        return "strong"
    if before.endswith((":", "：")):
        return "neg"
    if _STRONG_BEFORE.search(before):
        return "strong"
    if _AT_BEFORE.search(before):
        return "at"
    # A separate time field between a dated clause and an explicit venue.
    if re.search(r"[,;，]\s*$", before) and re.match(r"\s*[,;，]\s*(?:地點|地址|場地|location)\s*:", after_line, re.I):
        return "pos"
    if _POS_AFTER.match(after_line):
        return "pos"
    if not text[line_begin:start].strip() and after_line.strip():
        return "pos"                                  # a line that starts "1030 客戶簡報"
    return "unsure"


class _H:
    """Minimal match-like object for an HHMM candidate."""

    def __init__(self, text: str, start: int, end: int, a: str, b: Optional[str], verdict: str) -> None:
        self.string, self._s, self._e, self.a, self.b, self.verdict = text, start, end, a, b, verdict

    def group(self, _n: int = 0) -> str:
        return self.string[self._s:self._e]

    def start(self) -> int:
        return self._s


CLOCK_BRACKETS = {"(": ")", "[": "]", "【": "】", "〔": "〕"}
_BOXED_CLOCKS = re.compile(
    r"(?P<left>[(\[【〔]) *(?P<a>\d{2}:?\d{2}) *(?P<close>[)\]】〕])? *"
    r"(?:[-~〜–—→]|至|到|to) *(?(close)(?P<open>[(\[【〔]) *)"
    r"(?P<b>\d{2}:?\d{2}) *(?P<right>[)\]】〕])", re.I)


def _boxed_clocks(text: str, boxes: list[tuple[int, int]]):
    """One frame around a range, or a frame around each endpoint."""
    for m in _BOXED_CLOCKS.finditer(text):
        if (CLOCK_BRACKETS[m["left"]] != (m["close"] or m["right"])
                or (m["open"] and CLOCK_BRACKETS[m["open"]] != m["right"])):
            continue
        if ":" in m["a"] and ":" in m["b"]:
            continue
        a, b = m["a"].replace(":", ""), m["b"].replace(":", "")
        if not _hhmm_valid(a) or (b != "2400" and not _hhmm_valid(b)):
            continue
        # Also shield rejected room/ID pairs from the unframed HHMM scan.
        boxes.append(m.span())
        context = _hhmm_context(text, m.start(), m.end())
        if context == "neg" or (1900 <= int(a) <= 2100 and 1900 <= int(b) <= 2100 and ":" not in m[0]):
            continue
        verdict = "at" if context == "at" else "pos"
        yield m.start(), m.end(), "hhmm_range", _H(text, m.start(), m.end(), a, b, verdict)


def _scan_hhmm(text: str):
    """Return (candidates, warnings): candidates are (start, end, kind, _H) accepted as times."""
    boxes: list[tuple[int, int]] = []
    found, warnings = list(_boxed_clocks(text, boxes)), []
    # Either end may use HH:MM. Leave conventional colon-only ranges to the AM/PM parser.
    tokens = [(m, m["a"].replace(":", ""), m["b"].replace(":", "")) for m in _HHMM_RANGE.finditer(text)
              if (":" not in m["a"] or ":" not in m["b"]) and not any(a <= m.start() < b for a, b in boxes)]
    ranges = boxes + [m.span() for m, _, _ in tokens]
    ranges.extend(group.span() for group in room_lists(text))
    for pattern in _COMPACT_MARKED:
        for m in pattern.finditer(text):
            if (not any(left < m.end() and m.start() < right for left, right in ranges)
                    and _hhmm_context(text, m.start(), m.end()) != "neg"):
                found.append((m.start(), m.end(), "en_single", m))
                ranges.append(m.span())
    tokens += [(m, m.group("a"), None) for m in _HHMM_SINGLE.finditer(text)
               if not any(a <= m.start() < b for a, b in ranges)]
    for m, a, b in sorted(tokens, key=lambda t: t[0].start()):
        has_unit = bool(m["unit_a"] or (b and m["unit_b"]))
        if has_unit and _DURATION_PREFIX.search(text[max(0, m.start() - 18):m.start()]):
            continue
        ctx = _hhmm_context(text, m.start(), m.end())
        # A missing leading zero is common in morning schedules. A lone three-digit
        # number must have a period or an explicit time field, never just a nearby title.
        tomorrow = b and (m["tomorrow_zh"] or m["tomorrow_before"] or m["tomorrow_after"])
        if len(a) == 3 or (b and len(b) == 3):
            if not (m["period"] or b or _TIME_FIELD.search(text[max(0, m.start() - 16):m.start()])):
                continue
            a = a.zfill(4)
            b = b.zfill(4) if b else None
            # A full evening clock followed by a shortened morning clock
            # can cross midnight in a time slot. Keep descending codes out.
            overnight = (b and len(m["a"]) >= 4 and len(m["b"]) == 3
                         and ctx in {"strong", "pos"} and a >= "1800"
                         and (ctx == "strong" or not _looks_like_year(a)))
            if b and not (tomorrow or m["period"] or overnight) and a >= b:
                continue
        valid = _hhmm_valid(a) and (b is None or b == "2400" or _hhmm_valid(b))
        if not valid and (len(m["a"]) == 3 or (b and len(m["b"]) == 3)):
            continue
        label = m.group(0).strip()
        # Explicit 起/迄 endpoints identify an interval even if the second
        # clock is earlier, but a room/identifier context still takes priority.
        stated_range = b and (tomorrow or m["paired"] or m["begin"] or m["until"] or ":" in label)
        if ctx != "neg" and (has_unit or m["period"] or stated_range):
            ctx = "strong"
        if ctx == "neg" or (b is None and ctx != "strong" and _looks_like_year(a)):
            continue                                    # a code, a quantity, or a year ("2026 展覽")
        if ctx == "strong":
            ctx = "pos"
        if ctx == "at":
            if not valid:
                continue                                # "在 2460" is a place, not a bad time
            verdict = "at"
        elif ctx == "pos":
            if not valid:
                warnings.append(f"“{label}” is not a valid time (HHMM must be 0000-2359, minutes 00-59).")
                continue
            verdict = "pos"
        elif (b and valid and a < b and not (1900 <= int(a) <= 2100 and 1900 <= int(b) <= 2100)):
            verdict = "pos"                             # "0930-1000": an ascending range of clock times, not years
        else:
            if valid:
                hint = f"{a[:2]}:{a[2:]}"
                warnings.append(f"“{label}” could be a time or just a number/code; it was not used as a time. "
                                f"Type it as {hint} if it is a time.")
            continue
        if m["period"]:
            period = _PERIOD_CLASS[m["period"]]
            hour = int(a[:2])
            if (_hour_with_period(hour, period) != hour
                    or (hour >= 13 and period in {"morning", "dawn", "midnight"})):
                verdict = "conflict"
        found.append((m.start(), m.end(), "hhmm_range" if b else "hhmm", _H(text, m.start(), m.end(), a, b, verdict)))
    return found, warnings


# ---------------------------------------------------------------------------
# Candidate extraction
# ---------------------------------------------------------------------------
def _zh_t(m: re.Match, s: str) -> Optional[_T]:
    h = zh_to_int(m.group("h" + s))
    if h is None:
        return None
    minute = 0
    g = m.groupdict()
    if g.get("half" + s):
        minute = 30
    elif g.get("q" + s):
        minute = {"一": 15, "1": 15, "二": 30, "2": 30, "三": 45, "3": 45}[g["q" + s]]
    elif g.get("m" + s):
        parsed = zh_to_int(g["m" + s].translate(_MINUTE_VARIANTS))
        if parsed is None:
            return None
        minute = parsed
    elif g.get("mm" + s):
        minute = int(g["mm" + s])
    period = _PERIOD_CLASS.get(g.get("p" + s) or "") if s in ("", "1", "2") else None
    return _T(h, minute, period, None, colon=bool(g.get("mm" + s)), zero=_zero(m.group("h" + s)))


def _zero(hour: str) -> bool:
    return len(hour) == 2 and hour[0] == "0"


def _ap(value: Optional[str]) -> Optional[str]:
    return ("am" if value[0].lower() == "a" else "pm") if value else None


def _period_en(m: re.Match) -> Optional[str]:
    g = m.groupdict()
    word = (g.get("p") or g.get("p2") or "").lower()
    return _PERIOD_CLASS.get(word)


_MIXED_LINK = re.compile(r"[ \t]*(?:to|until|至|到|-|~|〜|–|—)[ \t]*(?:(?:隔天|翌日|次日|隔日) *)?", re.I)


def _mixed_pair(first: re.Match, chinese_first: bool):
    """Try the opposite clock syntax only immediately after a range connector."""
    link = _MIXED_LINK.match(first.string, first.end())
    if not link:
        return
    if chinese_first:
        second = _EN_SINGLE.match(first.string, link.end()) or _PREFIX_SINGLE.match(first.string, link.end())
        if not second:
            return
        left, right = _zh_t(first, ""), _en_single(second)
        if right.special == "midnight":
            right = _T(0, colon=True, zero=True)
    else:
        second = _ZH_SINGLE.match(first.string, link.end())
        if not second or (second["mm"] and not second["p"]):
            return
        left, right = _en_single(first), _zh_t(second, "")
    if left and right:
        yield first.start(), second.end(), "mixed_range", (left, right)


def _candidates(text: str):
    """Yield (start, end, kind, match) for every plausible time expression except HHMM (see _scan_hhmm)."""
    for m in _ZH_RANGE.finditer(text):
        yield m.start(), m.end(), "zh_range", m
    for m in _ZH_SINGLE.finditer(text):
        yield m.start(), m.end(), "zh_single", m
        if m["p"] or not m["mm"]:
            yield from _mixed_pair(m, True)
    for m in _PREFIX_RANGE.finditer(text):
        yield m.start(), m.end(), "en_range", m
    for m in _PREFIX_SINGLE.finditer(text):
        yield m.start(), m.end(), "en_single", m
        yield from _mixed_pair(m, False)
    for m in _EN_RANGE.finditer(text):
        yield m.start(), m.end(), "en_range", m
    for m in _EN_SINGLE.finditer(text):
        yield m.start(), m.end(), "en_single", m
        yield from _mixed_pair(m, False)
    for m in _EN_AT_BARE.finditer(text):
        yield m.start(), m.end(), "en_bare", m


def _named_clock(word: str) -> _T:
    return _T(12, special="midnight") if word.lower() == "midnight" else _T(12, period="noon")


def _en_single(m: re.Match) -> _T:
    g = m.groupdict()
    if g.get("noon"):
        return _named_clock(g["noon"])
    if g.get("h"):
        return _T(int(g["h"]), int(g["m"] or 0), _period_en(m), _ap(g["ap"]), colon=bool(g["m"]))
    if g.get("h24"):
        return _T(int(g["h24"]), int(g["m24"]), _period_en(m), None, colon=True, zero=_zero(g["h24"]))
    return _T(int(g["hb"]), 0, _period_en(m), None)


def _en_endpoint(m: re.Match, key: str) -> _T:
    values = m.groupdict()
    if word := values.get("word" + key):
        # Midnight at the end of a range means the start of the next day.
        if key == "2" and word.lower() == "midnight":
            return _T(0, colon=True, zero=True)
        return _named_clock(word)
    hour, minute = values["h" + key], values["m" + key]
    return _T(int(hour), int(minute or 0), _period_en(m), _ap(values["ap" + key]),
              colon=bool(minute), zero=_zero(hour))


def _handle(kind: str, m: re.Match, default_period: Optional[str]):
    """Return (start, end, ambiguous, warnings, midnight) or None if the candidate is rejected."""
    label = m.group(0).strip()
    if kind in ("hhmm", "hhmm_range"):
        t1 = _T(int(m.a[:2]), int(m.a[2:]), exact=True)
        amb = m.verdict in {"at", "conflict"}
        warns = []
        if m.verdict == "at":
            warns.append(f"“{label}” follows 在/於 and could be a room number; read as the time {m.a[:2]}:{m.a[2:]}. Please check.")
        elif m.verdict == "conflict":
            warns.append(f"“{label}” conflicts with its time of day. Please check the 24-hour clock.")
        if kind == "hhmm":
            return _clock(t1.h, t1.m), None, amb, warns, t1.h == 0 and t1.m == 0
        if m.b == "2400":
            return _clock(t1.h, t1.m), dt.time(0), amb, warns, False
        t2 = _T(int(m.b[:2]), int(m.b[2:]), exact=True)
        if (t2.h, t2.m) <= (t1.h, t1.m) and not (explicit_next_day(label) or overnight(t1.h, t2.h)):
            return _clock(t1.h, t1.m), None, True, warns + [
                f"The end time in “{label}” is not after the start time and was ignored. Please check."], False
        return _clock(t1.h, t1.m), _clock(t2.h, t2.m), amb, warns, False
    if kind == "zh_range":
        t1, t2 = _zh_t(m, "1"), _zh_t(m, "2")
        return _resolve_pair(t1, t2, default_period, label) if t1 and t2 else None
    if kind == "zh_single":
        t = _zh_t(m, "")
        r = _resolve_one(t, default_period) if t else None
        return (_clock(r[0], t.m), None, r[1], [], r[2]) if r and _clock(r[0], t.m) else None
    if kind == "en_range":
        g = m.groupdict()
        if not (g.get("word1") or g.get("word2") or g["ap1"] or g["ap2"] or (g["m1"] and g["m2"])):
            return None  # e.g. "10 to 12 people"
        return _resolve_pair(_en_endpoint(m, "1"), _en_endpoint(m, "2"), default_period, label)
    g = m.groupdict()
    if kind == "en_single":
        t = _en_single(m)
    else:  # en_bare: "at 3"
        t = _T(int(g["h"]), int(g["m"] or 0), _period_en(m), None, colon=bool(g["m"]), zero=_zero(g["h"]))
    r = _resolve_one(t, default_period)
    return (_clock(r[0], t.m), None, r[1], [], r[2]) if r and _clock(r[0], t.m) else None


# An offset changes the start; an explicit duration changes only the finish.
_INTERVAL = (
    r"(?P<n>\d{1,3}|半|[一二兩三四五六七八九]百[零一二三四五六七八九十]{0,3}|[一二兩三四五六七八九十]{1,3})"
    r" *(?:個 *)?(?P<half>半 *)?(?P<unit>小時|鐘頭|分鐘|min(?:ute)?s?\b|h(?:our|r)s?\b)")
# Match the compound form first, so a short prefix such as "for 1 hour"
# cannot silently discard the remaining minutes. Single-letter units require both parts.
_HOUR_MINUTES = (
    r"(?P<hours>\d{1,3}|[一二兩三四五六七八九十]{1,3}) *(?:個 *)?(?:小時|鐘頭|h(?:ours?|rs?)?)"
    r" *(?:又|零|and)? *(?P<minutes>\d{1,2}|[零一二兩三四五六七八九十]{1,3}) *"
    r"(?:分鐘?|m(?:in(?:ute)?s?)?(?![a-z]))")
_DECIMAL_HOURS = (
    r"(?P<decimal>\d{1,3}\.\d{1,2}) *(?:(?:個 *)?(?:小時|鐘頭)|h(?:ours?|rs?)?(?![a-z\d]))")
_LENGTH = "(?:" + "|".join((_DECIMAL_HOURS, _HOUR_MINUTES, _INTERVAL)) + ")"
_OFFSET_SUFFIX = r"(?: *之?後| +(?:from +now|later)(?![a-z0-9_]))"
_OFFSET = re.compile(
    r"(?<![\dA-Za-z.])(?P<lead>再過 *|(?<![超經度通])過 *|in +)?" + _LENGTH
    + rf"(?(lead){_OFFSET_SUFFIX}?|{_OFFSET_SUFFIX})", re.I)
_DURATION_LEAD = r"(?:預計|歷時|持續|時長|為期|為時|\bfor\b)"
_DURATION = re.compile(_DURATION_LEAD + r" *:? *" + _LENGTH + rf"(?!{_OFFSET_SUFFIX})", re.I)
_DAY_DURATION = re.compile(
    rf"(?:{_DURATION_LEAD}|共) *:? *(?P<days>\d{{1,2}}|[一二兩三四五六七八九十]{{1,3}}) *(?:天|days?\b)"
    rf"(?:(?P<half_day>半)| *(?:又|零|and)? *{_LENGTH})?(?![氣候])", re.I)


def interval_in(text: str, *, duration: bool) -> Optional[tuple[dt.timedelta, tuple[int, int]]]:
    """Return a stated interval and its original span. A bare quantity alone is not a schedule."""
    match = (_DURATION if duration else _OFFSET).search(text)
    if duration and (longer := _DAY_DURATION.search(text)) and (not match or longer.start() < match.start()):
        days = zh_to_int(longer["days"])
        if not days or re.match(r" *之?後", text[longer.end():]):
            return None
        delta = dt.timedelta(days=days, hours=12 if longer["half_day"] else 0)
        if longer["decimal"] or longer["hours"] or longer["n"]:
            extra = _interval_delta(longer)
            if extra is None:
                return None
            delta += extra
        return delta, longer.span()
    if not match:
        return None
    delta = _interval_delta(match)
    return (delta, match.span()) if delta else None


def _interval_delta(match: re.Match) -> Optional[dt.timedelta]:
    if match["decimal"]:
        # Do not round fractions of a minute or reparse the decimal tail as hours.
        whole, fraction = match["decimal"].split(".")
        minutes, remainder = divmod(int(whole + fraction) * 60, 10 ** len(fraction))
        return dt.timedelta(minutes=minutes) if minutes and not remainder else None
    if match["hours"]:
        hours, minutes = zh_to_int(match["hours"]), zh_to_int(match["minutes"])
        if hours is None or minutes is None or minutes >= 60 or hours + minutes == 0:
            return None
        return dt.timedelta(hours=hours, minutes=minutes)
    count = match["n"]
    if "百" in count:
        left, right = count.split("百")
        units = zh_to_int(right.lstrip("零") or "零")
        if units is None:
            return None
        number = zh_to_int(left) * 100 + units
    else:
        number = 0 if count == "半" else zh_to_int(count)
    if number is None:
        return None
    hours = match["unit"].lower().startswith(("小時", "鐘頭", "hour", "hr"))
    half = count == "半" or match["half"]
    if half and not hours:
        return None
    minutes = number * (60 if hours else 1) + (30 if half else 0)
    if not minutes:
        return None
    return dt.timedelta(minutes=minutes)


_SHAPE_DIGITS = str.maketrans("SBZ", "582")
CLOCK_SCAN_DIGITS = {**SCAN_DIGITS, **_SHAPE_DIGITS}
CLOCK_GLYPH = r"[\d" + "".join(map(chr, CLOCK_SCAN_DIGITS)) + "]"
_SCAN_CLOCK = re.compile(rf"(?<![A-Za-z0-9_/@]){CLOCK_GLYPH}{{2}}:{CLOCK_GLYPH}{{2}}(?![A-Za-z0-9_/@])")


_H_CLOCK = re.compile(
    r"(?<![\w./@])([01]?\d|2[0-3]) *h *([0-5]\d)(?![\w/@]| *分| *m(?:in(?:ute)?s?)?\b)", re.I | re.ASCII)


def _h_clocks(text: str, ends: dict[int, int]) -> str:
    """Map 09 h 35 to an ordinary clock, but preserve all offsets into the source."""
    def convert(match: re.Match) -> str:
        before = text[max(0, match.start() - 20):match.start()]
        after = text[match.end():match.end() + 16]
        if follows_code_label(before) or _DURATION_PREFIX.search(before) or _NEG_AFTER.match(after):
            return match[0]
        clock = match[1] + ":" + match[2]
        if len(clock) != len(match[0]):
            ends[match.start() + len(clock)] = match.end()
        return clock.ljust(len(match[0]))

    return _H_CLOCK.sub(convert, text)


_SPOKEN_HOURS = {word: n for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_SPOKEN_CLOCK = re.compile(
    rf"(?<![a-z0-9_@./])(?:(?P<period>{_ZH_PERIOD}) *)?"
    r"(?P<part>half +past|(?:a +)?quarter +(?:past|to)) +"
    rf"(?P<hour>midnight|noon|{'|'.join(_SPOKEN_HOURS)}|1[0-2]|0?[1-9])"
    rf"(?: *(?P<ap>{_AMPM}))?(?![a-z0-9_])", re.I | re.ASCII)


def _spoken_clocks(text: str, ends: dict[int, int], default_period: Optional[str]) -> str:
    """Convert explicit half/quarter expressions with the same source spans as numeric clocks."""
    def convert(m: re.Match) -> str:
        word = m["hour"].lower()
        if word in ("noon", "midnight"):
            hour = 12 if word == "noon" else 0
        else:
            number = int(word) if word.isdigit() else _SPOKEN_HOURS[word]
            token = _T(number, period=_PERIOD_CLASS.get(m["period"]), ap=_ap(m["ap"]))
            resolved = _resolve_one(token, default_period)
            if not resolved or resolved[1]:
                return m[0]  # require a period or meridiem
            hour = resolved[0]
        part = m["part"].lower()
        offset = -15 if part.endswith("to") else 30 if part.startswith("half") else 15
        h, minute = divmod((hour * 60 + offset) % 1440, 60)
        clock = f"{h:02}:{minute:02}"
        ends[m.start() + len(clock)] = m.end()
        return clock.ljust(len(m[0]))

    return _SPOKEN_CLOCK.sub(convert, text)


def _scanned_clock(match: re.Match) -> str:
    """Fix OCR substitutions only in a valid numeric clock. Keep offsets into the original text."""
    raw = match.group()
    if any(ord(c) in _SHAPE_DIGITS for c in raw) and sum(c.isdecimal() for c in raw) != 3:
        return raw
    fixed = raw.translate(CLOCK_SCAN_DIGITS)
    if raw != fixed and any(c.isdecimal() for c in raw) and _hhmm_valid(fixed.replace(":", "")):
        return fixed
    return raw


def find_time(text: str, default_period: Optional[str] = None, *, allow_noon: bool = False) -> TimeMatch:
    """Find the event time in (normalized, date-masked) ``text``.

    ``default_period`` ("night"/"morning") comes from words like 今晚 / tonight and disambiguates bare hours.
    """
    if ":" in text:
        text = _SCAN_CLOCK.sub(_scanned_clock, text)
    original, clock_ends = text, {}
    if "h" in text or "H" in text:
        text = _h_clocks(text, clock_ends)
    lower = text.lower()
    if "quarter" in lower or "half" in lower:
        text = _spoken_clocks(text, clock_ends, default_period)
    hhmm, hhmm_warnings = _scan_hhmm(text)
    cands = sorted([*_candidates(text), *hhmm], key=lambda c: (c[0], -(c[1] - c[0])))
    chosen, last_end = [], -1
    for cand in cands:
        if cand[0] >= last_end:
            chosen.append(cand)
            last_end = cand[1]
    found = []
    for start, end, kind, m in chosen:
        label = text[start:end].strip()
        res = _resolve_pair(*m, default_period, label) if kind == "mixed_range" else _handle(kind, m, default_period)
        if res is not None:
            end = clock_ends.get(end, end)
            found.append(((start, end), original[start:end].strip(), res, kind))
    result = TimeMatch()
    result.warnings.extend(hhmm_warnings)
    if not found:
        if allow_noon:
            noon = re.search(r"中午(?!\s*(?:休息|午休|用餐|吃飯)?\s*(?:之前|之後|前|後|以前|以後|左右|[0-9零一二三四五六七八九十兩]))", text)
            if noon:
                result.start, result.text = dt.time(12), noon.group()
                result.spans.append(noon.span())
        return result
    for span, _, _, _ in found:
        result.spans.append(span)
    span, label, (start, end, amb, warns, midnight), first_kind = found[0]
    result.start, result.end, result.ambiguous, result.text = start, end, amb, label
    result.warnings.extend(warns)
    if midnight:
        result.ambiguous = True
        result.warnings.append(f"“{label}” is read as 00:00, the start of the day; use the next day's date for end-of-day midnight.")
    elif amb and not first_kind.startswith("hhmm"):
        result.warnings.append(f"“{label}” has no clear AM/PM; assumed {format_time(start)}. Please check.")
    # The same start given again with its end ("14:00" ... "下午2:00 - 4:00") completes the first one.
    same_start = [res for _, _, res, _ in found if res[0] == start]
    if end is None:
        result.end = next((res[1] for res in same_start if res[1]), None)
    if len(same_start) < len(found) or any(res[1] not in (None, result.end) for res in same_start):
        result.warnings.append(f"More than one time found; using “{label}”.")
    return result
