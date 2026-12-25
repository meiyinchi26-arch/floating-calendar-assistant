"""Text normalization and span-masking utilities shared by all parsers."""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional

SCAN_DIGITS = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})

# One-to-one mapping so spans still index the unmodified notice.
FINANCIAL_DIGITS = str.maketrans("壹貳參叁肆伍陸柒捌玖拾佰", "一二三三四五六七八九十百")

# Simplified -> Traditional variants for characters used in date/time expressions.
_VARIANTS = str.maketrans({"点": "點", "时": "時", "号": "號", "后": "後", "礼": "禮", "钟": "鐘"})
# "周三", "下周", "周會", but not the family name in "周大明".
_WEEK = re.compile(r"周(?=[一二三四五六日天末會報])|(?<=[上下本這每隔前後兩\d])周")
_ZH_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
# Compact typeset ROC dates only inside a complete date, never unrelated IDs or times.
_SPACED_ROC = re.compile(
    r"(?:中 *華 *)?民 *國 *(?:1 *[0-4] *\d|一 *[〇零一二三四] *[〇零一二三四五六七八九]) *"
    r"(?:年 *(?:\d(?: *\d)?|[一二三四五六七八九十 ]{1,4}) *月 *"
    r"(?:\d(?: *\d)?|[〇零一二三四五六七八九十 ]{1,6}) *[日號]|[/.-] *\d(?: *\d)? *[/.-] *\d(?:\d| +\d(?![:點時aApP]))?(?!\d))")
# Some PDF exports insert zero-width breaks within numbers, or print a ratio sign for a colon.
_NUMERIC_SEPARATOR = re.compile(r"(?<=\d)[ \t]*([⁄∕−‐‑])[ \t]*(?=\d)")
_LAYOUT_BREAK = re.compile(
    r"(?<=[0-9:∶/\u3400-\u9fff])[\u200b\u2060\ufeff]+(?=[0-9:∶/\u3400-\u9fff])")
# Treat discretionary hyphens as layout inside standalone words, not
# within email addresses or paths. Keep all visible hyphens and emoji joiners.
_HYPHENATED_WORD = re.compile(
    r"(?<![\w@./+\u00ad-])[a-zA-Z]+(?:\u00ad[a-zA-Z]+)+(?![\w@/+\u00ad-]|\.[a-zA-Z])")
_SPACED_CLOCK = re.compile(
    r"(?<![A-Za-z0-9_])([01][ \t]*\d|2[ \t]*[0-3]|\d)[ \t]*[:∶][ \t]*([0-5][ \t]*\d)(?![\d:])")
_BEFORE_DAY = re.compile(r"(?<![\d:])\d{1,2} *(?:[/.-]|月) *$")
# Restrict OCR corrections to calendar syntax. The same glyphs can occur in a proper name.
_WEEK_TYPO = re.compile(r"(?<=[上下本這])個?(?:星其|禮敗)(?= *[一二三四五六日天])")
_CLOCK_FOLLOWS = r" *[\d零〇一二兩三四五六七八九十]{1,3} *[點時奌:]"
# A numeric weekday needs its own following clock. Resolve it before
# joining spaced clock digits so "下週1 9:30" never becomes "下週19:30".
_WEEKDAY_SYMBOL = re.compile(
    r"(?:下下|再下|[上下本這])個?(?:週|周|星期|禮拜)([ㄧ壹貳參叁肆伍陸柒1-7])"
    r"(?=(?: +| *(?:上午|下午|中午|早上|晚上|凌晨))" + _CLOCK_FOLLOWS + ")")
_WEEKDAY_DIGITS = str.maketrans("ㄧ1234567七", "一一二三四五六日日")
_PERIOD_FIXES = {"晩上": "晚上", "早尚": "早上", "下舞": "下午", "下五": "下午", "上五": "上午"}
_PERIOD_TYPO = re.compile(r"(?:[上下中][干牛]|" + "|".join(_PERIOD_FIXES) + ")(?=" + _CLOCK_FOLLOWS + ")")
_DAY_FIXES = {"名天": "明天", "明添": "明天", "厚天": "後天", "後添": "後天"}
_DAY_TYPO = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(_DAY_FIXES) + r")(?= *(?:早上|上午|下午|中午|晚上|凌晨)?"
    + _CLOCK_FOLLOWS + ")")
# Keep the separator after a group abbreviation and before a labelled identifier.
_CJK_GAP = re.compile(
    r"(?<![A-Za-z]{2}[社組團部隊班])(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])"
    r"(?!(?:案號|編號|單號|工號|序號|代號) *[A-Za-z0-9])")


def _join_clock(match: re.Match) -> str:
    hour, minutes = match.groups()
    # A one-digit day and a one-digit hour also look like a spaced two-digit hour.
    # Preserve the day in "12/1 8:3 5", but join both hours in "09:15-1 1:0 0".
    prefix = ""
    if len(hour) > 2 and _BEFORE_DAY.search(match.string[max(0, match.start() - 18):match.start()]):
        prefix, hour = hour[0] + " ", hour[-1]
    return prefix + "".join(hour.split()) + ":" + "".join(minutes.split())


def normalize(text: str) -> str:
    """NFKC-normalize (full-width digits/colons become ASCII), unify variants, collapse spaces."""
    # Before NFKC so a single fraction glyph such as ½ does not become a slash date.
    text = _NUMERIC_SEPARATOR.sub(lambda m: "/" if m[1] in "⁄∕" else "-", text)
    s = unicodedata.normalize("NFKC", text).translate(_VARIANTS)
    s = _LAYOUT_BREAK.sub("", s)
    if "\u00ad" in s:
        s = _HYPHENATED_WORD.sub(lambda m: m[0].replace("\u00ad", ""), s)
    s = _WEEKDAY_SYMBOL.sub(
        lambda m: m[0][:-1] + m[1].translate(FINANCIAL_DIGITS).translate(_WEEKDAY_DIGITS), s)
    if "∶" in s or (":" in s and re.search(r"[ \t]:|:[ \t]|\d[ \t]+\d", s)):
        s = _SPACED_CLOCK.sub(_join_clock, s)
    s = _WEEK.sub("週", s)
    s = re.sub(r"[ \t\r\f\v\u3000]+", " ", s)
    if "民" in s and "國" in s:
        s = _SPACED_ROC.sub(lambda m: m.group().replace(" ", ""), s)
    s = re.sub(r" *\n+ *", "\n", s)
    s = _WEEK_TYPO.sub(lambda m: m[0].replace("星其", "星期").replace("禮敗", "禮拜"), s)
    s = _PERIOD_TYPO.sub(lambda m: _PERIOD_FIXES.get(m[0], m[0][0] + "午"), s)
    s = _DAY_TYPO.sub(lambda m: _DAY_FIXES[m[0]], s)
    return s.strip()


CHOICE_SEPARATOR = re.compile(r"或(?:是|者)?|還是|\bor\b", re.I)
CHOICE_SUFFIX = re.compile(
    r"[ \t]*(?P<open>\( *)?(?:(?:都|皆|均)(?:可以|可|行)|擇一|[二兩三四五2-5]選一)(?(open) *\))")
CHOICE_LIST = re.compile(r"[,、/]")


def choice_span(text: str, spans: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    """Consume only alternatives of one recognized type, never an unrelated 或 in a title."""
    if len(spans) < 2:
        return None
    end = spans[-1][1]
    suffix = CHOICE_SUFFIX.match(text, end)
    for (_, left), (right, _) in zip(spans, spans[1:]):
        gap = text[left:right].strip(" \t")
        # Punctuation by itself can also separate two real appointments.
        if not (CHOICE_SEPARATOR.fullmatch(gap) or (suffix and CHOICE_LIST.fullmatch(gap))):
            return None
    return spans[0][0], suffix.end() if suffix else end


def mask_spans(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """Replace each (start, end) span with spaces, keeping all other positions unchanged."""
    chars = list(text)
    for start, end in spans:
        for i in range(max(start, 0), min(end, len(chars))):
            chars[i] = " "
    return "".join(chars)


def tidy(text: str) -> str:
    """Collapse whitespace and remove spaces between CJK characters (left by masking)."""
    s = re.sub(r"\s+", " ", text).strip()
    return _CJK_GAP.sub("", s)


def zh_to_int(token: str) -> Optional[int]:
    """Convert '12', '十', '十一', '二十五', '兩' to an int (0-99); None if not a number."""
    s = token.strip()
    if not s:
        return None
    if s.isascii() and s.isdigit():
        return int(s)
    if "十" in s:
        left, _, right = s.partition("十")
        if (left and (len(left) != 1 or left not in _ZH_DIGITS)) or (
                right and (len(right) != 1 or right not in _ZH_DIGITS)):
            return None
        return (_ZH_DIGITS[left] if left else 1) * 10 + (_ZH_DIGITS[right] if right else 0)
    if all(c in _ZH_DIGITS for c in s):
        value = 0
        for c in s:
            value = value * 10 + _ZH_DIGITS[c]
        return value
    return None
