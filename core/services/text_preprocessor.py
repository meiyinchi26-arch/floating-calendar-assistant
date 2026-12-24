"""Text normalization and span-masking utilities shared by all parsers."""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional

# Simplified -> Traditional variants for characters used in date/time expressions.
_VARIANTS = str.maketrans({"点": "點", "时": "時", "号": "號", "后": "後", "礼": "禮", "钟": "鐘"})
# "周三", "下周", "周會", but not the family name in "周大明".
_WEEK = re.compile(r"周(?=[一二三四五六日天末會報])|(?<=[上下本這每隔前後兩\d])周")
_ZH_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CJK_GAP = re.compile(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])")


def normalize(text: str) -> str:
    """NFKC-normalize (full-width digits/colons become ASCII), unify variants, collapse spaces."""
    s = unicodedata.normalize("NFKC", text).translate(_VARIANTS)
    s = _WEEK.sub("週", s)
    s = re.sub(r"[ \t\r\f\v\u3000]+", " ", s)
    s = re.sub(r" *\n+ *", "\n", s)
    return s.strip()


CHOICE_SEPARATOR = re.compile(r"或(?:是|者)?|還是|\bor\b", re.I)
_CHOICE_SUFFIX = re.compile(r"[ \t]*(?:(?:都|皆|均)(?:可以|可|行)|擇一)")


def choice_span(text: str, spans: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    """Consume only alternatives of one recognized type, never an unrelated 或 in a title."""
    if len(spans) < 2:
        return None
    for (_, end), (start, _) in zip(spans, spans[1:]):
        if not CHOICE_SEPARATOR.fullmatch(text[end:start].strip(" \t")):
            return None
    end = spans[-1][1]
    suffix = _CHOICE_SUFFIX.match(text, end)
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
