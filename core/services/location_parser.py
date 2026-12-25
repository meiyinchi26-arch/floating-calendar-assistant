"""Keyword-based location extraction (no geocoding, no network).

Chinese: 地點/地址/場地 (labels), 在, 於, and destinations 到/至/前往/抵達/往/去.  English: location:/venue:/address: labels, at, in, near, @.
A phrase is accepted only if it looks like a place (place suffix, known city, digits/Latin name,
or a place noun); otherwise the location is left empty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from core.services import lexicon

# Commas can belong to addresses. Cut before a new field or a masked trailing value.
_LABEL_STOP = re.compile(
    r"[,，]\s*$|\s{2,}|(?:[,，]\s*|\s+)(?=" + lexicon.LABEL_RE.pattern + ")", re.I)
_ZH_LABELED = re.compile(
    r"(?:集合地點|會議地點|活動地點|開會地點|地點|地址|場地)\s*"
    r"(?:(?:更正|修正|更改|改|變更|調整|異動)(?:為|成|到)|(?:(?:都|皆|均|一律|統一|同樣|也)(?=\s*(?:為|是|在|[:：\d]))\s*)?(?:為|是|在)?)?\s*[:：]?\s*(?P<loc>[^\n。；;]+)")
_QUOTES = "「」『』\"“”'‘’"
_EN_LABELED = re.compile(r"(?<![\w])(?:location|venue|address|place|where)\s*[:：]\s*(?P<loc>[^\n。；;]+)", re.I)
_ZH_PREP = re.compile(r"(?<![現正存所不實自仍尚好還就])[在於]")
_ZH_CHUNK = re.compile(r"[^\s,，。;；、:!！?？()（）]+")
_EN_PREP = re.compile(r"(?:(?<![\w])(?:at|in|near)\s+|@\s*)(?P<rest>[^\n,.;:!?()]+)", re.I)


@dataclass
class LocationMatch:
    location: str = ""
    span: Optional[tuple[int, int]] = None
    note: str = ""


_ZH_BAD_START = "想要不是有能可該應得很太還就才都也把被讓叫請"


def _zh_place_phrase(cand: str) -> Optional[str]:
    """Reduce a chunk that follows 在/到/... to the place part, or None if it is not place-like."""
    if not cand or cand[0] in _ZH_BAD_START:
        return None
    if cand == "家":
        return cand
    name_ends = lexicon.PLACE_SUFFIXES_ZH + lexicon.PLACE_NAMES_ZH
    if re.match(r"\d+\.\d", cand):                 # "收在 128.5 元": a price or a measure
        return None
    if len(cand) >= 2 and (cand.endswith(name_ends) or re.search(r"[A-Za-z0-9]", cand)):
        return cand if len(cand) <= 24 else None
    for i in range(len(cand) - 1, 1, -1):          # longest prefix that ends like a place ("台北車站接人")
        if cand[:i].endswith(name_ends):
            return cand[:i]
    return None


# "地點在 62406，我會再發 mail": what follows the comma is not part of the place.
_NEW_SENTENCE = re.compile(r"敬?請|麻煩|我|你|您|大家|各位|屆時|到時|會後|會前|會再|將|再|如|若|並|且|但|因|所以|記得|務必|歡迎|感謝|謝謝|不|沒|有(?:問題|事|任何)|辛苦")


_VENUE_DETAIL = re.compile(
    r"(?:[\w. -]{1,24}(?:教室|會議室|室|樓|棟|館|廳)|[東西南北中ABCD]區|"
    r"(?:room|rm\.?)\s*[A-Z]?\d[\w.-]*|B?\d{1,2}F)", re.I)
_VENUE_PAREN = re.compile(r"\s*[(（\[](?P<body>[^()（）\[\]]{1,60})[)）\]]")
_ROOM_CHANGE = re.compile(r"(?:變更|調整|更正|更?改)(?:成|為|到|至)")
_ROOM_ARROW = re.compile(r"(?<=[室廳館樓堂])\s*(?:→|->)\s*(?=.+[室廳館樓堂]$)")


def _includes_address_part(text: str, part: str) -> bool:
    # A short code (floor 1 or B2) may just be a substring of room 1105 or B2101.
    if part.isascii() and part.isalnum():
        return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(part) + r"(?![A-Za-z0-9])", text, re.I))
    return part in text


def room_address(building: str, floor: str, room: str) -> str:
    """Assemble room details in a labelled form or a row of an agenda."""
    if not room:
        return building
    if floor and (_includes_address_part(building, floor) or _includes_address_part(room, floor)):
        floor = ""
    if building and _includes_address_part(room, building):
        if not floor or not room.startswith(building):
            return room  # the field already supplies a complete address
        room = room[len(building):].lstrip()
    return " ".join(filter(None, (building, floor, room)))


def current_place(value: str) -> str:
    """Resolve replacements inside a location field, retaining the full source span."""
    parts = _ROOM_CHANGE.split(value)
    if len(parts) == 1:
        # An arrow can also indicate directions. Restrict it to indoor venue labels.
        parts = _ROOM_ARROW.split(value)
    return parts[-1].strip() or value


def _labeled(pattern: re.Pattern, text: str, max_len: int) -> Optional[LocationMatch]:
    m = pattern.search(text)
    if not m:
        return None
    raw = m.group("loc")
    note = ""
    note_at = note_end = 0
    closing = {"「": "」", "『": "』", "“": "”", '"': '"'}.get(raw[:1])
    if closing and closing in raw[1:]:          # quoted name: stop at the closing quote
        raw = raw[:raw.index(closing, 1) + 1]
    else:
        for bracket in _VENUE_PAREN.finditer(raw):
            detail = bracket["body"].strip()
            if bracket.start() == 0:
                break
            if _NEW_SENTENCE.match(detail):
                note = detail
                note_at, note_end = bracket.span()
            elif _VENUE_DETAIL.fullmatch(detail):
                continue
            raw = raw[:bracket.start()]
            break
        cut = _LABEL_STOP.search(raw)
        if cut:
            raw = raw[:cut.start()]
        # A separate request or event title can follow a comma without a label.
        # Check the suffix so that place names such as 三樓演講廳 stay intact.
        for part in re.finditer(r"[,，、]([^,，、]*)", raw):
            clause = part[1].strip()
            if _NEW_SENTENCE.match(clause) or clause.endswith(lexicon.EVENT_KEYWORDS_ZH):
                raw = raw[:part.start()]
                break
    loc = current_place(raw).strip(_QUOTES).rstrip(".。 ").strip(_QUOTES)
    if not 2 <= len(loc) <= max_len:
        return None
    if note and len(raw) == note_at:
        return LocationMatch(loc, (m.start(), m.start("loc") + note_end), note)
    return LocationMatch(loc, (m.start(), m.start("loc") + len(raw)))


_ZH_DEST = re.compile(r"前往|抵達|(?<![報等直感遲提看來輪])到|至|(?<![來交過以前])往|(?<![回過上出下進拿帶送寄死失])去")


_MEETING_WORDS = ("集合", "見面", "碰面", "會面")


def _zh_after(text: str, pattern: re.Pattern) -> Optional[LocationMatch]:
    for m in pattern.finditer(text):
        pos = m.end()
        while text[pos:pos + 1] in (" ", "\t"):      # "在 62500": spaces between the keyword and the place
            pos += 1
        chunk = _ZH_CHUNK.match(text, pos)
        if not chunk:
            continue
        cand = chunk.group(0)
        protected = cand
        for compound in lexicon.ZH_PLACE_COMPOUNDS:   # same length, so cut positions stay valid
            protected = protected.replace(compound, "\x01" * len(compound))
        positions = [protected.find(tok) for tok in lexicon.ZH_LOCATION_STOP_TOKENS if tok in protected]
        if positions:
            cut = min(positions)
            if cut == 0:
                continue
            met = pattern is _ZH_PREP and protected[cut:].startswith(_MEETING_WORDS)
            cand = cand[:cut]
            if met and re.fullmatch(r"[\u3400-\u9fff]{2,10}", cand) and cand[0] not in _ZH_BAD_START:
                return LocationMatch(cand, (m.start(), chunk.start() + cut))      # "在北門集合"
        cand = cand.rstrip("的之")
        if any(marker in cand for marker in "在於"):
            continue
        place = _zh_place_phrase(cand)
        if place:
            return LocationMatch(place, (m.start(), chunk.start() + len(place)))
    return None


def _zh_preposition(text: str) -> Optional[LocationMatch]:
    """在/於 (at) are stronger signals than destination words (到/前往/去/...), so they are tried first."""
    return _zh_after(text, _ZH_PREP) or _zh_after(text, _ZH_DEST)


def _en_place_like(tokens: list[str]) -> bool:
    lowered = [t.lower().strip(".'’") for t in tokens]
    if lowered[0] in lexicon.EN_LOCATION_BLOCKED_FIRST:
        return False
    capitalized = [t for t in tokens if t[0].isupper() and t.lower() not in lexicon.MONTH_WEEKDAY_NAMES_EN
                   and t not in ("I", "AM", "PM")]
    return bool(capitalized or any(any(ch.isdigit() for ch in t) for t in tokens)
                or any(t in lexicon.PLACE_NOUNS_EN for t in lowered))


def _en_preposition(text: str) -> Optional[LocationMatch]:
    for m in _EN_PREP.finditer(text):
        rest, base = m.group("rest"), m.start("rest")
        tokens = [(t.group(0), t.start(), t.end()) for t in re.finditer(r"\S+", rest)]
        if not tokens or tokens[0][0].lower() in lexicon.EN_LOCATION_STOP_WORDS:
            continue
        kept = []
        for tok in tokens:
            if kept and tok[0].lower() in lexicon.EN_LOCATION_STOP_WORDS:
                break
            kept.append(tok)
        words = [t[0] for t in kept]
        if not _en_place_like(words):
            continue
        end = base + kept[-1][2]
        shown = words[1:] if len(words) > 1 and words[0].lower() in ("the", "a", "an") else words
        return LocationMatch(" ".join(shown), (m.start(), end))
    return None


# Short room/office codes: "302 會議室", "會議室 62500", "Room 62500", "Conference Room 302".
# A building/floor and optional subroom belong to the code. Only match next to a room noun.
_CODE = (r"(?:\d{1,3}[A-Za-z]\d{1,4}|"
         r"(?:[A-Za-z]{1,3}(?:\d?-)?|\d{1,2}[Ff]-)?\d{2,6}[A-Za-z]?(?:-\d{1,2})?)")
_SPECIAL_CLASSROOM = r"(?:電腦|語言|視聽|多媒體|實作|專業|專科|資訊|數位|階梯|遠距|共同)教室"
ROOM_NAME = rf"(?:{_SPECIAL_CLASSROOM}|會議室|教室|研討室|辦公室|研究室|實驗室|演講廳|報告廳)"
EN_ROOM = (
    r"(?:(?:(?:Conference|Meeting|Board|Seminar|Lecture|Training|Study|Class)[ \t]+)?(?:Room|Rm\.?)"
    r"|Classroom|Lecture[ \t]+Hall|(?:Computer[ \t]+)?Lab(?:oratory)?|Suite)(?:[ \t]+No\.?)?")
_ROOM_SUFFIX = rf"(?:{ROOM_NAME}|室|廳|樓)"
_BOXED_NUMBER = rf"{_CODE}(?:-(?:[A-Za-z]|{_CODE}))?"
_BOXED_CODE = "(?:" + "|".join(
    re.escape(left) + " *" + _BOXED_NUMBER + " *" + re.escape(right)
    for left, right in (("[", "]"), ("【", "】"), ("〔", "〕"))
) + ")"
_BOXED_ROOM = rf"(?:{ROOM_NAME} *{_BOXED_CODE}|{_BOXED_CODE} *{ROOM_NAME})"
_ROOM_SIGN = re.compile(_BOXED_ROOM)
_ORDINAL_ROOM = rf"第 *(?:\d{{1,6}}|[〇零一二三四五六七八九十百]{{1,5}}) *{ROOM_NAME}"
_JOIN_ROOMS = r" *(?:、|及|與|和|或是?) *"
# Require a room noun at one edge of the entire list. Keep the conjunction
# so the selection layer can distinguish a shared venue from alternatives.
_ROOM_LIST = re.compile(
    rf"(?<![A-Za-z\d:/.\-])(?:{ROOM_NAME} *{_CODE}(?:{_JOIN_ROOMS}(?:{ROOM_NAME} *)?{_CODE}){{1,9}}"
    rf"|(?:{_CODE}(?: *{ROOM_NAME})?{_JOIN_ROOMS}){{1,9}}{_CODE} *{ROOM_NAME})(?![A-Za-z\d:點時\-])")


def room_lists(text: str):
    """Share recognized lists with the clock parser before it interprets compact numbers."""
    if "室" not in text and "廳" not in text:
        return
    if re.search(r"[、及與和或]", text):
        yield from _ROOM_LIST.finditer(text)
    if re.search(r"[\[【〔]", text):
        yield from _ROOM_SIGN.finditer(text)


_CODE_THEN_ROOM = re.compile(rf"{_ORDINAL_ROOM}|(?<![A-Za-z\d:/.\-]){_CODE}\s*{_ROOM_SUFFIX}")
_ROOM_THEN_CODE = re.compile(
    rf"(?<![A-Za-z])(?P<pre>{ROOM_NAME}|{EN_ROOM})\s*[:：#]?\s*(?P<code>" + _CODE
    + r")(?![A-Za-z\d:/點時-])", re.I)


# Read the building and floor together before a bare room match can take just "11樓".
_FLOOR = r"(?:[0-9一二三四五六七八九十]{1,3}[樓層]|[Bb]?\d{1,2}[Ff])"
_WING = r"(?<![A-Za-z0-9])(?:[A-Za-z]|[東西南北中])[ \t]*[棟座區]"
_BUILDING_ROOM = re.compile(
    rf"(?:(?P<unit>[\u3400-\u9fff]{{1,14}}(?:館|大樓|大廈|學院|中心|棟|樓(?=[ \t]*(?:地下|[Bb]\d|{_CODE} *{ROOM_NAME}))))"
    rf"(?:[ \t]*{_WING})?(?:[ \t]*(?:地下)?{_FLOOR})?|"
    rf"(?:地下|{_WING}[ \t]*(?:地下)?){_FLOOR})[ \t]*"
    rf"(?:{_ORDINAL_ROOM}|{_BOXED_ROOM}|{_CODE}[ \t]*(?:{ROOM_NAME}|室)|"
    rf"{ROOM_NAME}[ \t]*" + _CODE + r"(?![A-Za-z\d:/點時-]))")


def _room_code(text: str) -> Optional[LocationMatch]:
    """Numeric room codes are places, not times: the time parser already declined them (e.g. 0900 before 會議室)."""
    group = next(room_lists(text), None)
    if group:
        preceded = re.search(r"(?:位於|在|於) *$", text[:group.start()])
        return LocationMatch(group[0], (preceded.start() if preceded else group.start(), group.end()))
    m = _ROOM_THEN_CODE.search(text)
    if m:
        preceded = re.search(r"(?:位於|在|於)\s*$", text[:m.start()])
        start = preceded.start() if preceded else m.start()
        if re.fullmatch(_SPECIAL_CLASSROOM, m["pre"]):
            return LocationMatch(m[0], (start, m.end()))
        return LocationMatch(f"{re.sub(r'\s+', ' ', m.group('pre'))} {m.group('code')}", (start, m.end()))
    m = _CODE_THEN_ROOM.search(text)
    if m:
        preceded = re.search(r"(?:在|於|位於)\s*$", text[:m.start()])
        start = preceded.start() if preceded else m.start()
        return LocationMatch(m.group(0).strip(), (start, m.end()))
    return None


# A department or building with its room number and no "在" or "地點": "交管系62406", "管理學院 62406 教室".
_UNIT_ROOM = re.compile(
    r"(?P<unit>[\u3400-\u9fff]{1,10}(?P<kind>系館|系|所|院|館|樓|棟))\s?(?P<code>[A-Za-z]{0,2}\d{3,5})(?![\dA-Za-z:/.\-]|\s?(?:"
    r"人|名|位|元|塊|年|學年|月|日|號|點|時|分|個|次|件|份|張|間|週|天|小時|公尺|%))(?:\s?(?:會議室|研討室|教室|辦公室|研究室|實驗室|室))?")
_BEFORE_UNIT = re.compile("|".join(sorted(
    (*map(re.escape, lexicon.ZH_LOCATION_STOP_TOKENS), "位於", "前往", "在", "於", "到", "至", "往", "去"), key=len, reverse=True)))
_CLOCK_LIKE = re.compile(r"(?:[01]\d|2[0-3])[0-5]\d")


def _unit_room(text: str) -> Optional[LocationMatch]:
    for m in _BUILDING_ROOM.finditer(text):
        if not m["unit"]:
            prefix = re.search(r"(?:位於|在|於) *$", text[:m.start()])
            return LocationMatch(m[0], (prefix.start() if prefix else m.start(), m.end()))
        result = _room_with_unit(m, 1)
        if result:
            return result
    for m in _UNIT_ROOM.finditer(text):
        # "醫院 0900" is more likely a time; only a department is followed by a four-digit room often enough.
        if _CLOCK_LIKE.fullmatch(m["code"]) and not m["kind"].startswith("系"):
            continue
        result = _room_with_unit(m, len(m["kind"]))
        if result:
            return result
    return None


def _room_with_unit(m: re.Match, suffix_size: int) -> Optional[LocationMatch]:
    words = list(_BEFORE_UNIT.finditer(m["unit"]))
    cut = words[-1].end() if words else 0
    if len(m["unit"]) - cut <= suffix_size:
        return None
    keyword = words and words[-1].group() not in lexicon.ZH_LOCATION_STOP_TOKENS
    return LocationMatch(m.group()[cut:], (m.start() + (words[-1].start() if keyword else cut), m.end()))


# A line that is only a place, as event pages list them: an address, a venue, or just a city.
_ADDRESS_LINE = re.compile(
    r"^(?:\d{3,6}\s*)?(?:[\u4e00-\u9fff]{1,3}[市縣])?[\u4e00-\u9fff]{1,4}[區鄉鎮市](?:[\u4e00-\u9fff]{1,4}[里村])?"
    r"(?:\d+鄰)?[\u4e00-\u9fff\d]{1,8}?(?:路|街|大道)(?:[一二三四五六七八九十\d]+段)?(?:\d+巷)?(?:\d+弄)?"
    r"\d+(?:-\d+)?號(?:\s*\d+樓(?:之\d+)?)?(?:\s*[(（][^)）]{1,20}[)）])?$")
_VENUE_ENDS = ("展覽館", "會展中心", "展演中心", "中心", "館", "廣場", "公園", "體育場", "巨蛋", "會館", "劇院", "劇場",
               "音樂廳", "大學", "學院", "飯店", "酒店", "旅館", "車站", "夜市", "商場", "百貨", "園區", "會場", "會議室",
               "教室", "餐廳", "大樓", "大廈", "機場", "寺", "廟", "教堂", "廳")
_NOT_A_PLACE_LINE = re.compile(r"[,，。;；:：!！?？]")


def place_line(line: str) -> int:
    """How much a whole line looks like a place: 3 an address, 2 a venue, 1 a city or region, 0 not a place."""
    line = line.strip()
    if not 2 <= len(line) <= 40:
        return 0
    if _ADDRESS_LINE.match(line):
        return 3
    if len(line) > 25 or _NOT_A_PLACE_LINE.search(line) or lexicon.has_event_keyword(line):
        return 0
    if line.endswith(_VENUE_ENDS) or re.fullmatch(r"[\u3400-\u9fff]{2,5}(?<![課學])堂", line):
        return 2
    if line.rstrip("市縣") in lexicon.PLACE_NAMES_ZH:
        return 1
    return 0


def find_place_line(text: str, skip: Optional[tuple[int, int]] = None) -> LocationMatch:
    """The line of ``text`` that best looks like a place (an address before a venue before a city), or nothing.

    For pages that list the place on a line of its own ("高雄展覽館", "基隆市仁愛區忠一路3-2號"). ``skip`` is a span
    that is not a place even if it looks like one (the event's name, "展昭高雄寵物用品展-獨霸場").
    """
    best, best_grade, offset = LocationMatch(), 0, 0
    for line in text.split("\n"):
        start = offset + len(line) - len(line.lstrip())
        end = offset + len(line.rstrip())
        offset += len(line) + 1
        if skip and start < skip[1] and skip[0] < end:
            continue
        if re.search(r"\S {3,}\S", line):       # words on both sides of a date or time are not one name
            continue
        grade = place_line(line)
        if grade > best_grade:
            best, best_grade = LocationMatch(line.strip(), (start, end)), grade
    return best


# "3F 會議室B", "A 會議室", "在 3 樓": no number of its own, so only next to a floor, a letter or 在.
_NAMED_ROOM = re.compile(
    rf"(?:(?:位於|在|於) *)?(?P<place>(?:{_FLOOR} *)?(?:{ROOM_NAME} ?[A-Z](?![A-Za-z\d])|(?<![A-Za-z\d])[A-Z] ?{ROOM_NAME})"
    rf"|{_FLOOR} *[\u3400-\u9fff]{{0,3}}{ROOM_NAME})"
    r"|(?:位於|在|於) *(?P<floor>(?:地下 *)?(?:\d{1,2}|[一二三四五六七八九十]{1,3}) *樓)")
# "晚餐 @ 山城牛排". Without a space it may be a person: "@小安".
_AT_PLACE = re.compile(r"(?<=\S)\s+@(?:\s+(?P<a>[\u3400-\u9fff][^\s,，。;；@]{1,20})|(?P<b>[\u3400-\u9fff][^\s,，。;；@]{3,20}))[ \t]*$", re.M)
# "跨年晚會 [date and time] 市民廣場": a venue at the end of the line, after what was read as the time.
_VENUE_AT_END = re.compile(r"(?<=\S)[ \t]{3,}(?P<place>[^\s,，。;；:：]{4,25})[ \t]*$", re.M)
_TO_DO_THERE = re.compile(r"[訂預借租找去到看逛打掃整清佈布參還拜約搬修辦前往]")


def _bare_place(text: str) -> Optional[LocationMatch]:
    m = _NAMED_ROOM.search(text)
    if m:
        return LocationMatch(m["place"] or m["floor"], m.span())
    m = _AT_PLACE.search(text)
    if m:
        return LocationMatch(m["a"] or m["b"], m.span())
    for m in _VENUE_AT_END.finditer(text):
        if place_line(m["place"]) >= 2 and not _TO_DO_THERE.match(m["place"]):
            return LocationMatch(m["place"], m.span("place"))
    return None


def find_location(text: str) -> LocationMatch:
    """Return the location phrase and the span (keyword included) to remove from the title text."""
    return (_labeled(_ZH_LABELED, text, 60)
            or _labeled(_EN_LABELED, text, 100)
            or _unit_room(text)
            or _room_code(text)
            or _zh_preposition(text)
            or _en_preposition(text)
            or _bare_place(text)
            or LocationMatch())
