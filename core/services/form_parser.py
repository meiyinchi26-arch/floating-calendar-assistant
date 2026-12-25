"""Texts laid out as fields: a label, then its value on the same line or the next one.

    場次名稱                       活動名稱：年終尾牙
    2027 Chosen Festival          活動時間：2026/12/20 18:00
                                  活動地點：君悅酒店
    場次日期
    2027-01-16 10:00 ~2027-01-17 22:00

The value under a name label is the title as written: it is not searched for dates or times ("2027" is part of the
name), and the label itself never becomes the title. Several records ("場次名稱" again) give several events.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, replace
from typing import Optional

from core.models.calendar_event import CalendarEvent
from core.services import contact_parser, date_parser, event_parser, event_title_parser, location_parser, time_parser
from core.services.text_preprocessor import mask_spans, normalize, tidy, zh_to_int

_ZH_PREFIX = r"[\u3400-\u9fff]{0,4}?"
_PAIRED_LABEL = re.compile(
    r"^(?:(?:開會|活動|會議|演出|課程)?(?:起[訖迄止]時[間刻]|時[間刻] *\( *起[訖迄止] *\))|"
    r"start(?: time)? *(?:/|and|&) *end(?: time)?)$", re.I)
_SESSION = re.compile(
    r"^(?:(?:場次|梯次)\s*[一二三四五六七八九十\d]{1,3}|第\s*[一二三四五六七八九十\d]{1,3}\s*(?:場|梯次)"
    r"|(?:早|午|晚|上午|下午|夜)場|session\s*\d{1,3})(?!\d)", re.I)
_SESSION_FIELDS = {"where", "room", "building", "floor", "new_place", "guests", "absent", "status", "duration", "end"}
_ARRIVAL = re.compile(r"^(?:(?:集合|到場)(?:時間|時段)|(?:arrival|assembly) time)$", re.I)
_ASSEMBLY_POINT = re.compile(
    r"^(?:(?:集合|到場)(?:地點|處|位置|場地|地址)|(?:assembly|meeting) point|arrival location)$", re.I)
_KINDS = (
    ("title", re.compile(r"^(?:%s(?:名稱|主題|標題|題目|名字|事由)|主旨|event|(?:event|session|meeting|course|show)?\s*(?:name|title|subject|topic))$" % _ZH_PREFIX, re.I)),
    ("work", re.compile(
        r"^(?:劇名|片名|展名|曲目|講題|(?:film|performance|exhibition|concert|talk) title)$", re.I)),
    ("credit", re.compile(
        r"^(?:(?:主辦|協辦|演出|表演|策展|放映)(?:單位|團隊|團體|者)?|"
        r"organizer|presented by|performer|artist)$", re.I)),
    ("status", re.compile(
        r"^(?:(?:會議|活動|課程|場次|演出|預約)?狀態|(?:(?:event|meeting|session) )?status)$", re.I)),
    ("response", re.compile(r"^(?:(?:我的|本人)(?:回覆|回應|答覆)|my (?:response|reply|rsvp))$", re.I)),
    ("absent", re.compile(
        r"^(?:(?:請假|缺席|不出席|未出席|拒絕邀請)(?:人員|名單|者)?|"
        r"declined(?: (?:by|attendees?|participants?|invitees?))?|absent)$", re.I)),
    ("guests", re.compile(
        r"^(?:(?:必要|選擇性|非必要)?(?:出席|列席|與會|參與|參加|受邀|應邀)(?:人員|成員|名單|者|人)|"
        r"出席|列席|代理出席(?:人員|名單|者)?|來賓|邀請對象|接受邀請(?:人員|名單|者)|"
        r"accepted (?:by|attendees?|participants?|invitees?)|"
        r"(?:required|optional)(?: (?:attendees?|guests?|participants?|invitees?))?|"
        r"attendees?|guests?|participants?|invitees?)$", re.I)),
    ("when", _ARRIVAL),
    ("where", _ASSEMBLY_POINT),
    ("closure", re.compile(
        r"^(?:(?:休館|休展|休市|公休|暫停開放)(?:日|日期|時間|時段|期間)?|"
        r"closed(?: on)?|closed dates?|closure dates?)$", re.I)),
    ("ancillary", re.compile(
        r"^(?:(?:開放加入|撥入|(?:視訊|音訊|連線|設備|音效)測試)(?:時段|時間)|"
        r"(?:會前準備|(?:場地|會場)?[布佈]置|彩排)(?:時段|時間|地點|處|位置|場地|地址)|"
        r"簽到(?:時間|時段)|(?:set[- ]?up|rehearsal) (?:time|location)|check[- ]?in time|"
        r"(?:join|dial[- ]?in) from|(?:audio|video|equipment) test time|"
        r"(?:開放|開始|線上|現場|最晚|最後|優先|會員|一般|早鳥)?"
        r"(?:報名|售票|開賣|購票|索票|取票|換票|預售|劃位|入場|進場|報到|驗票|開門|(?:早鳥|預售|優惠|一般)票|"
        r"早鳥(?:優惠)?|(?:候補|抽票|抽籤)(?:登記|通知|報名|結果公[布佈]))"
        r"(?:截止|開始|開放|開賣)?(?:日期?|時間|期間|時段)?|doors?(?: open)?|"
        r"(?:報名|報到|售票|取票|購票|索票|換票|入場|驗票|簽到)(?:地點|處|位置|場地|地址)|"
        r"(?:check[- ]?in|registration|ticket (?:sales|pickup)) (?:location|desk|point)|"
        r"early[- ]bird(?: tickets?)?(?: deadline)?|tickets? on sale|last (?:entry|admission))$", re.I)),
    ("duration", re.compile(
        r"^(?:(?:活動|演出|節目|預計|總)?時長|(?:演出|節目)長度|全長|片長|duration|running time)$", re.I)),
    ("end", re.compile(
        r"^(?:(?:會議|活動|展覽|展出|演出|預計)?(?:(?:結束|截止|終止|迄止)(?:日期?|時間)|迄日)"
        r"|(?:散場|演出結束)(?:時間)?|show ends?|end(?: date| time)?)$", re.I)),
    ("calendar", re.compile(r"^(?:(?:使用)?曆法|曆別|日期類型|calendar(?: type)?)$", re.I)),
    ("when", _PAIRED_LABEL),
    ("when", re.compile(
        r"^(?:%s(?:日期|時間|期間|時段|起始?日|開始日)|展期|開演|演出開始|show(?: starts?)?"
        r"|start(?: date| time)?|date|time|dates|date\s*(?:&|and|/)\s*time|when)$" % _ZH_PREFIX, re.I)),
    ("old_place", re.compile(
        r"^(?:(?:原(?:定|訂|先|本)?|舊|變更前|調整前)(?:會議|開會|活動)?(?:地點|場地|會場|地址|教室|會議室)"
        r"|(?:old|previous|original) (?:venue|location|address))$", re.I)),
    ("new_place", re.compile(
        r"^(?:(?:新|變更後|調整後|更改後)(?:會議|開會|活動)?(?:地點|場地|會場|地址|教室|會議室)"
        r"|(?:new|updated|revised) (?:venue|location|address))$", re.I)),
    ("building", re.compile(r"^(?:館別|棟別|(?:大樓|樓館|館舍)(?:名稱)?|building(?: name)?)$", re.I)),
    ("floor", re.compile(r"^(?:(?:所在)?樓層|floor(?: number)?)$", re.I)),
    ("room", re.compile(
        r"^(?:(?:上課|授課|活動|使用)?(?:教室|會議室|研討室)(?:編號|號碼|代碼)?|"
        r"(?:meeting |class)?room(?: (?:no\.?|number|code))?)$", re.I)),
    ("meeting_id", re.compile(
        r"^(?:(?:視訊|線上)?會議\s*(?:編號|代碼|號碼|ID|存取碼|密碼)|撥入(?:代碼|碼|密碼)|"
        r"(?:meeting|conference) (?:ID|number|code|passcode)|(?:dial[- ]in )?(?:PIN|passcode))$", re.I)),
    ("where", re.compile(r"^(?:%s(?:地點|地址|場地|會場|場館|位置)|venue|location|where|address|place)$" % _ZH_PREFIX, re.I)),
)
_ONE_LINE = re.compile(r"^(?P<label>[^:|│┃▏]{1,24}?)\s*[:|│┃▏]\s*(?P<value>.*)$")
_DECLINED_REPLY = re.compile(r"(?:已經?)?(?:拒絕|婉拒|不出席)(?:邀請)?|declined|not attending", re.I)
_TENTATIVE_REPLY = re.compile(r"暫[定訂](?:出席)?|tentative(?:ly accepted)?", re.I)
_CANCEL_STATUS = re.compile(
    r"(?:已(?:經)?|確定|因故)?(?:(?:取消|停辦|停開|停課|中止|暫停辦理)(?: *\( *另行通知 *\))?"
    r"|延期\s*[,、]?\s*(?:(?:日期|時間)?另訂|另行通知))"
    r"|cancelled|canceled|called off|postponed indefinitely", re.I)


def cancelled_status(value: str) -> bool:
    """Only a complete cancellation status can suppress a record or an agenda row."""
    return bool(_CANCEL_STATUS.fullmatch(value.rstrip("。.!")))


# Outlook keeps the original appointment fields in cancellation mail. Require
# a complete status tag or a colon, so "取消流程會議" remains a possible title.
_CANCEL_TAG = r"(?:(?:已(?:經)?|確定|因故)?(?:取消|停辦|停課)(?:通知)?|cancel(?:l)?ed)"
_SLOT_STATUS = rf"(?:本場(?:次)? *)?{_CANCEL_TAG}"
_CANCEL_BADGE = rf"(?:\[ *{_SLOT_STATUS} *\]|【 *{_SLOT_STATUS} *】|\( *{_SLOT_STATUS} *\))"
_CANCEL_TITLE = re.compile(rf"^(?:{_CANCEL_TAG} *:|{_CANCEL_BADGE})|{_CANCEL_BADGE} *[.!。]*$", re.I)
# Only a whole status at a session boundary cancels it. In particular,
# "未取消", "取消候補登記" and "sold out" say nothing about cancellation.
_CANCEL_SLOT = re.compile(
    rf"^{_SLOT_STATUS}(?: *[-:–—] *| +)(?=\d|上午|下午|晚上|明天|下週)"
    rf"|(?:^|(?<=[\d點時分]) *(?:(?:is|was|has been) +)?){_SLOT_STATUS}[。.!]*$", re.I)
_ANY_LABEL = re.compile(r"^[\u3400-\u9fff]{2,8}$|^[A-Za-z][A-Za-z ]{1,24}$")


@dataclass
class _Record:
    title: str = ""
    cancelled: bool = False
    response: str = ""
    lunar: bool = False
    has_closure: bool = False
    pending: set[str] = field(default_factory=set)
    when: list[str] = field(default_factory=list)
    sessions: list[tuple[str, str]] = field(default_factory=list)
    overrides: dict[str, _Record] = field(default_factory=dict)
    until: list[str] = field(default_factory=list)
    duration: str = ""
    where: str = ""
    arrival: str = ""
    assembly_point: str = ""
    building: str = ""
    floor: str = ""
    room: str = ""
    guest_fields: list[tuple[str, str]] = field(default_factory=list)
    other: list[str] = field(default_factory=list)   # other "label: value" lines, kept as the description


# Only repair complete field suffixes, never the text entered into a field.
_LABEL_VARIANTS = {
    "時閒": "時間", "時問": "時間", "時闇": "時間", "曰期": "日期",
    "地奌": "地點", "地黠": "地點", "埸地": "場地", "會埸": "會場", "埸館": "場館",
    "請仮": "請假", "席着": "席者", "與着": "與者", "加着": "加者", "邀着": "邀者", "會着": "會者",
    "名稻": "名稱", "名穪": "名稱", "人貝": "人員", "主㫖": "主旨",
}


def _english_label_variants() -> dict[str, str]:
    """One scan error or adjacent transposition, only for unambiguous scheduling fields."""
    lookalikes = {"m": ("rn",), "o": ("0",), "i": ("l", "1"), "l": ("i", "1"), "j": ("i",)}
    candidates: dict[str, set[str]] = {}
    labels = {"title", "subject", "time", "location", "room", "venue", "duration"}
    for word in labels:
        for i, c in enumerate(word):
            for substitute in lookalikes.get(c, ()):
                key = word[:i] + substitute + word[i + 1:]
                candidates.setdefault(key, set()).add(word)
            if i:
                key = word[:i - 1] + c + word[i - 1] + word[i + 1:]
                candidates.setdefault(key, set()).add(word)
    return {k: next(iter(v)) for k, v in candidates.items() if len(v) == 1 and k not in labels}


_EN_LABEL_VARIANTS = _english_label_variants()


_REQUIREMENT = r" *(?:必填|非必填|選填|required|optional) *"
_FIELD_NOTE = re.compile(
    rf" *(?:\({_REQUIREMENT}\)|〔{_REQUIREMENT}〕|\[{_REQUIREMENT}\]|【{_REQUIREMENT}】)$", re.I)


def _clean_label(label: str) -> str:
    # Justified CJK labels in a PDF often have a space between every character.
    if " " in label:
        label = tidy(label)
    # Asterisks and input hints belong to the form, not its values.
    label = _FIELD_NOTE.sub("", label.strip(" *")).strip(" *")
    # Poster icons decorate the label only, never the artist or the title.
    label = re.sub(r"^[\U0001f300-\U0001faff\u2600-\u27bf\ufe0f■□▪● ]+", "", label)
    label = re.sub(r"^(?:[一二三四五六七八九十]+|\d+)[、.]\s*", "", label.strip())
    label = re.sub(rf"(?:(?<=日期)|(?<=date)) *(?:\( *民國年? *\)|{date_parser.LUNAR_NOTE})$", "", label, flags=re.I)
    label = re.sub(rf"^{date_parser.LUNAR_MARK} *(?=date$)", "", label, flags=re.I)
    if label.isascii():
        # PDF letter spacing can also erase the boundary between Start and Time.
        if re.search(r"\b[A-Za-z](?: +[A-Za-z]){2}\b", label):
            joined = re.sub(r"\b[A-Za-z](?: +[A-Za-z]){2,}\b", lambda m: m[0].replace(" ", ""), label)
            if " " not in joined:
                joined = re.sub(
                    r"^(start|end|running|meeting|event|room|floor|building)(?=time$|date$|status$|room$|code$|number$|name$)",
                    r"\1 ", joined, flags=re.I)
            if any(pattern.fullmatch(joined) for _, pattern in _KINDS):
                return joined
        prefix, space, last = label.rpartition(" ")
        return prefix + space + _EN_LABEL_VARIANTS.get(last.lower(), last)
    if corrected := _LABEL_VARIANTS.get(label[-2:]):
        label = label[:-2] + corrected
    return label


def _kind(label: str) -> Optional[str]:
    label = _clean_label(label)
    if session := _SESSION.match(label):
        suffix = label[session.end():].strip()
        if suffix.lower() in {"", "時間", "時段", "time"}:
            return "session"
        for kind, pattern in _KINDS:
            if kind in _SESSION_FIELDS and pattern.fullmatch(suffix):
                return kind
    return next((kind for kind, pattern in _KINDS if pattern.match(label)), None)


def guest_field_kind(label: str) -> Optional[str]:
    """Forms and agenda headers share the same participant roles and spelling repairs."""
    kind = _kind(label)
    return kind if kind in {"guests", "absent"} else None


def is_meeting_code_line(line: str) -> bool:
    match = _ONE_LINE.fullmatch(line)
    return bool(match and _kind(match["label"]) == "meeting_id")


def is_form_label(label: str) -> bool:
    """A known form or contact field can't be a speaker in a forwarded invitation."""
    return bool(_kind(label) or _CONTACT_LABEL.fullmatch(label))


def _session_key(label: str) -> str:
    match = _SESSION.match(_clean_label(label))
    return match[0].lower().replace(" ", "") if match else ""


_DECLINED = re.compile(r"\( *(?:已請假|請假|缺席|不出席|拒絕出席|declined|absent) *\)", re.I)
_GUEST_BULLET = re.compile(r"^(?:[-•*▪]|\d{1,3}[.)、])\s*")
_NON_GUEST = re.compile(
    r"主辦|承辦|協辦|合辦|聯[絡繫]|洽詢|詢問|窗口|副本|代理人|主持|主席|講者|講師|報名|"
    r"信箱|郵件|客服|支援|請洽|通知|助理|秘書|記錄|紀錄|寄件|收件|抄送|"
    r"\b(?:cc|bcc|from|to|organizer|contact|info|support|help|reply)\b", re.I)
# @ here represents a whole address, not the literal at-sign from the input.
_NAMED_GUEST = re.compile(
    r"(?:[\w. '’-]{1,40} *(?:< *@ *>|\( *@ *\)|\[ *@ *\])|"
    r"[\u3400-\u9fff]{2,4}(?: *: *| +)@|@ *\( *[\w. '’-]{1,40} *\))")


def _guest_continuation(line: str) -> bool:
    """Accept lists of addresses and named attendees, stopping at other fields or prose."""
    line = _GUEST_BULLET.sub("", line)
    if not line or contact_parser.find_urls(line):
        return False
    field = _ONE_LINE.match(line)
    if field and (is_form_label(field["label"].strip())):
        return False
    emails = contact_parser.find_emails(line)
    if not emails:
        return False
    parts, pos = [], 0
    for _, (start, end) in emails:
        parts.extend((line[pos:start], "@"))
        pos = end
    parts.append(line[pos:])
    names = _DECLINED.sub("", "".join(parts)).strip(" ,;、")
    if _NON_GUEST.search(names):
        return False
    if not names.strip("<>@ ,;、"):
        return True
    return all(item == "@" or _NAMED_GUEST.fullmatch(item) for item in re.split(r" *[,;、] *", names))


_BRACKETS = {"【": "】", "[": "]", "〔": "〕", "〈": "〉", "〖": "〗"}


_FIELD_ARROW = re.compile(r"^(?P<name>[^:|│┃▏=→⇒]{1,24}?)(?:=>|->|→|⇒|=) *")


_WEEKLY_CLOSURE = re.compile(
    r"(每(?:週|周|星期|禮拜) *[一二三四五六日天](?:[、及與][一二三四五六日天])*) *(休館|休展|休市|公休|暫停開放)[。.]?")
_NO_CLOSURE = re.compile(r"無|沒有|無休|全年無休|展期(?:中|內)?無休|none|n/?a|[-—]+", re.I)


_DURATION_UNITS = re.compile(
    r"^(?P<label>[^:()]{1,24}?) *\( *(?:時 *: *分(?: *: *秒)?|hh? *: *mm(?: *: *ss)?) *\)(?= *[:|│┃▏])", re.I)
_DURATION_CLOCK = re.compile(r"(\d{1,2}):([0-5]\d)(?::00)?(?: *\([^()]*\))?")


def duration_field(value: str) -> str:
    """Interpret H:MM as elapsed time only in a duration field, never as another show."""
    if clock := _DURATION_CLOCK.fullmatch(value):
        value = f"{int(clock[1])}小時{int(clock[2])}分鐘"
    return "時長: " + value


def _field_line(line: str) -> str:
    """Accept nonstandard separators only after a known field, leaving values untouched."""
    line = normalize(line)
    if closure := _WEEKLY_CLOSURE.fullmatch(line):
        return closure[2] + ":" + closure[1]
    # The colon inside (hh:mm) is not the field separator.
    if (unit := _DURATION_UNITS.match(line)) and _kind(unit["label"]) == "duration":
        line = unit["label"] + line[unit.end():]
    close = _BRACKETS.get(line[:1])
    if close:
        label, sep, value = line[1:].partition(close)
        if sep and _kind(label.strip()):
            return label.strip() + ":" + value.lstrip(" :|│┃▏")
    if arrow := _FIELD_ARROW.match(line):
        label = arrow["name"].strip()
        if _kind(label):
            return label + ":" + line[arrow.end():]
    return line


_WRAPPED_CLOCK = re.compile(
    r"(?:上午|下午|晚上|早上|中午)? *\d{1,2}:\d{2}(?: *[ap]\.?m\.?)?"
    r"(?: *(?:[-~–—]|至|到|to) *\d{1,2}:\d{2}(?: *[ap]\.?m\.?)?)?", re.I)
_WRAPPED_ROOM = re.compile(
    r"(?:[\w -]{1,30}(?:樓|會議室|教室|室|廳)|(?:room|rm\.?|floor) +[\w.-]{1,15}|B?\d{1,2}F)", re.I)


def _continuation(kind: str, label: str, line: str) -> bool:
    if kind in {"when", "end"}:
        return bool(_WRAPPED_CLOCK.fullmatch(line))
    if not line or _ONE_LINE.match(line) or _kind(line):
        return False
    if kind in {"where", "room"}:
        return bool(_WRAPPED_ROOM.fullmatch(line))
    if kind == "title" and label.lower() in {"subject", "主旨"}:
        return bool(re.fullmatch(r"[\w -]{1,60}", line))
    return False


_INLINE_FIELD = re.compile(
    r"(?: *[,;|│┃▏] *| +/ +| +)(?=(?P<label>[\u3400-\u9fff]{2,12}|[A-Za-z]+(?: [A-Za-z]+){0,2}) *:)")
_CONTACT_LABEL = re.compile(
    r"(?:(?:聯絡|承辦|主辦|協辦)(?:人員|人|單位|窗口|信箱)?|副本|窗口|聯絡方式|備註|"
    r"(?:會議|設備|場地)?資源(?:信箱)?|會議室信箱|(?:meeting )?resources?|(?:room|resource) mailbox|"
    rf"{contact_parser.SUPPORT_LABEL}|cc|bcc|contact|organizer|notes?)", re.I)


def _inline_fields(line: str):
    """Split only between labelled fields. Colons in a clock or a URL are not boundaries."""
    if line.count(":") < 2 or not (first := _ONE_LINE.match(line)) or not _kind(first["label"]):
        yield line
        return
    start = 0
    for match in _INLINE_FIELD.finditer(line, first.start("value")):
        label = match["label"]
        if _kind(label) or _CONTACT_LABEL.fullmatch(label):
            yield line[start:match.start()].rstrip()
            start = match.end()
    yield line[start:]


_Field = tuple[Optional[str], str, str]


# Some application forms put the calendar in the year field only.
_ROC_PART = re.compile(
    r"(?P<prefix>開會|會議|活動)?(?:(?:民國年|年 *\(民國年?\)) *: *|年 *: *民國 *)(?P<year>1[0-4]\d) *年?")
_MONTH_DAY_PART = re.compile(r"月日 *: *(\d{1,2}) *(?:[./-]|月) *(\d{1,2}) *[日號]?")
_MONTH_PART = re.compile(r"月份? *: *(\d{1,2}) *月?")
_DAY_PART = re.compile(r"日 *: *(\d{1,2}) *[日號]?")


def _split_roc_date(lines: list[str], i: int) -> Optional[tuple[str, int]]:
    """Join only adjacent parts with a matching prefix; use normal calendar validation."""
    year = _ROC_PART.fullmatch(lines[i])
    if not year or i + 1 >= len(lines):
        return None
    prefix = year["prefix"] or ""
    if not lines[i + 1].startswith(prefix):
        return None
    following = lines[i + 1][len(prefix):]
    if pair := _MONTH_DAY_PART.fullmatch(following):
        month, day = pair.groups()
        size = 2
    elif i + 2 < len(lines) and lines[i + 2].startswith(prefix):
        mm = _MONTH_PART.fullmatch(following)
        dd = _DAY_PART.fullmatch(lines[i + 2][len(prefix):])
        if not mm or not dd:
            return None
        month, day, size = mm[1], dd[1], 3
    else:
        return None
    return f"民國{year['year']}年{month}月{day}日", size


def roc_date_from_cells(year: str, month: str, day: str, date: str) -> str:
    """Use the same part grammar for a horizontal row and a vertical form."""
    parts = ["民國年:" + year]
    if date:
        parts.append("月日:" + date)
    else:
        parts.extend(("月:" + month, "日:" + day))
    result = _split_roc_date(parts, 0)
    return result[0] if result else date


def _fields(text: str) -> list[_Field]:
    """(kind or None, label, value) for each labelled value, in order; lines that are not fields are skipped."""
    lines, indented = [], []
    for raw in text.splitlines():
        for index, part in enumerate(_inline_fields(_field_line(raw))):
            lines.append(part)
            indented.append(index == 0 and raw[:1].isspace())
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if "民國" in line and (combined := _split_roc_date(lines, i)):
            out.append(("when", "日期", combined[0]))
            i += combined[1]
            continue
        one = _ONE_LINE.match(line)
        label = one["label"].strip() if one else line
        kind = _kind(label)
        if kind and " " in label:
            label = tidy(label)  # Keep calendar annotations readable downstream.
        if kind in {"guests", "absent"}:
            # Blank labels must not consume the organizer/contact field that follows them.
            values = [one["value"].strip()] if one and one["value"].strip() else []
            while i + 1 < len(lines) and _guest_continuation(lines[i + 1]):
                i += 1
                values.append(lines[i])
            if values:
                out.append((kind, label, "\n".join(values)))
        elif one and kind and one["value"].strip():
            value = one["value"].strip()
            while (i + 1 < len(lines) and indented[i + 1]
                   and _continuation(kind, label, lines[i + 1])):
                i += 1
                # Join only the wrap boundary. Do not collapse spaces in the original value.
                gap = "" if re.fullmatch(r"[\u3400-\u9fff]{2}", value[-1] + lines[i][0]) else " "
                value += gap + lines[i]
            out.append((kind, label, value))
        elif line and (kind or (_ANY_LABEL.match(line) and out)):
            value_at = _next_value(lines, i)
            if value_at is not None and not _kind(lines[value_at].rstrip(":").split(":", 1)[0]):
                out.append((kind, label, lines[value_at]))
                i = value_at
        i += 1
    return out


def _next_value(lines: list[str], i: int) -> Optional[int]:
    """The next non-blank line after a label line."""
    return next((j for j in range(i + 1, min(i + 3, len(lines))) if lines[j]), None)


# A formal invitation may put the entire notice in the subject, without individual fields.
_INVITE = re.compile(
    r"^(?:主旨\s*:\s*)?(?:本(?:[局處會校所院部署]|中心|單位)\s*)?(?:謹?[訂定]|將)於"
    r"(?P<when>[^。\n]{3,70}?)\s*,?\s*[假於在]\s*(?P<where>[^,。\n]{1,50}?)"
    r"\s*,?\s*(?:召開|舉辦|舉行|辦理)\s*(?:[「『“](?P<title>[^」』”\n]{1,80})[」』”]"
    r"|(?P<plain>[^,。;「『“\n]{1,78}(?:會議|會|講座|課程|活動|工作坊))(?=[,。;\n]|$))", re.M)
# A local offset can precede, follow or interrupt the actual date and time.
_TAIPEI_ZONE = re.compile(
    r"(?<![A-Za-z])(?:\(\s*)?(?:UTC|GMT)\s*\+\s*0?8:00(?!\d)(?:\s*\))?(?:\s*(?:Taipei\b|台北|臺北))?", re.I)
_ZONE_SUFFIX = re.compile(r"\s*\((?:UTC|GMT)\s*[+-]\d{1,2}:\d{2}\).*", re.I)


_FIELD_CLOCK = r"(?:(?:[01]\d|2[0-3])(?::[0-5]\d(?::00)?| *\. *[0-5]\d|[0-5]\d(?:00)?)時?|\d[0-5]\d)"
_FIELD_TIMES = re.compile(rf"{_FIELD_CLOCK}(?: *(?:[-~〜–—]|至|到|to) *{_FIELD_CLOCK})?", re.I)
_CLOCK_PART = re.compile(_FIELD_CLOCK)
_CLOCK_PAIR = re.compile(rf"({_FIELD_CLOCK}) +({_FIELD_CLOCK})")
# In a start/end column only, a compact pair may have no separator.
# Exclude plausible YYYYMMDD dates, even if both halves are legal clocks.
_FOUR_DIGITS = r"(?:[01]\d|2[0-3])[0-5]\d"
_PACKED_PAIR = re.compile(
    r"(?<!\S)(?!(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))"
    rf"({_FOUR_DIGITS})({_FOUR_DIGITS})$")
_SCAN_HHMM = re.compile(rf"(?<![A-Za-z\d]){time_parser.CLOCK_GLYPH}{{4}}(?![A-Za-z\d])")


def _minute_clocks(value: str, now: dt.datetime, *, paired: bool = False) -> str:
    """Use the field context before merging its clock with separate date fields."""
    if paired:
        if value and time_parser.CLOCK_BRACKETS.get(value[0]) == value[-1]:
            inside = value[1:-1].strip()
            if _CLOCK_PAIR.fullmatch(inside) or _PACKED_PAIR.fullmatch(inside):
                value = inside
        # Accept missing separators only for explicit start/end columns.
        pair = _CLOCK_PAIR.search(value) or _PACKED_PAIR.search(value)
        if pair and pair.end() == len(value):
            prefix = value[:pair.start()].strip()
            if not prefix or not mask_spans(prefix, date_parser.find_date(prefix, now).spans).strip():
                value = (prefix + " " + pair[1] + "-" + pair[2]).strip()
    # Decimal-style clocks are allowed only in the verified clock part of a time field.
    if not ("." in value or _SCAN_HHMM.search(value)
            or re.search(r"\d{2}:?\d{2}:?00|(?<!\d)\d[0-5]\d(?!\d)", value)):
        return value
    # Permit one misread letter per four-digit clock. Validate the complete
    # range before accepting any repairs. Never replace characters in the date.
    clocks = _SCAN_HHMM.sub(
        lambda m: m[0].translate(time_parser.CLOCK_SCAN_DIGITS) if sum(c.isdecimal() for c in m[0]) == 3 else m[0], value)
    start = 0
    if not _FIELD_TIMES.fullmatch(clocks):
        dates = date_parser.find_date(value, now)
        if not dates.spans or dates.spans[0][0] != 0:
            return value
        start = max(b for _, b in dates.spans)
        if not _FIELD_TIMES.fullmatch(clocks[start:].strip()):
            return value

    def minutes(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m[0]).zfill(4)
        return digits[:2] + ":" + digits[2:4]

    return value[:start] + _CLOCK_PART.sub(minutes, clocks[start:])


def _when(values: list[str], lunar: bool = False) -> str:
    if lunar:
        values = [date_parser.with_lunar_marker(s) for s in values]
    # Outlook's offset is metadata, not an extra appointment at 08:00.
    local = (_ZONE_SUFFIX.sub("", _TAIPEI_ZONE.sub(" ", s)).strip() for s in values)
    return " ".join(event_parser.expand_local_timestamp(s, time_field=True) for s in local)


_END_OFFSET = re.compile(
    rf"^(?:次日|翌日|隔[日天]|(?P<morning>[次翌隔]晨)|{time_parser.NEXT_DAY_EN}|"
    r"(?P<days>\d{1,3}|[一二兩三四五六七八九十]{1,3}) *[日天] *[之以]?後) *", re.I)


def _relative_end(start: str, end: str, now: dt.datetime) -> str:
    """A relative day in the end field is measured from this record's start."""
    match = _END_OFFSET.match(end)
    if not match:
        return end
    days = zh_to_int(match["days"]) if match["days"] else 1
    first = date_parser.find_date(start, now)
    if (not days or days > 366 or not first.date or first.end_date or first.ambiguous
            or (dt.date.max - first.date).days < days):
        return end
    last = first.date + dt.timedelta(days=days)
    period = "上午" if match["morning"] else ""
    return last.isoformat() + " " + period + end[match.end():]


_PENDING_VALUE = re.compile(
    r"(?:暫[訂定]|待[訂定]|待(?:通知|確認|公布)|(?:尚)?未(?:定|確定|確認)|另(?:行)?(?:通知|公布)|"
    r"tb[acd]|to be (?:announced|confirmed|determined)|tentative)", re.I)
_STATUS_SUFFIX = re.compile(r"\s*(?:\(([^()]+)\)|\[([^\[\]]+)\])$")
_PROPOSED_VALUE = re.compile(r"^(?:暫[訂定](?:於|在|為|[: ]+)?|tentative(?:ly)?[: ]+)\s*", re.I)


def _proposal(value: str) -> Optional[str]:
    """None for a firm field, an empty string for TBD, or a tentative value."""
    body = value.rstrip(" 。.!")
    if _PENDING_VALUE.fullmatch(body):
        return ""
    note = _STATUS_SUFFIX.search(body)
    if note and _PENDING_VALUE.fullmatch((note[1] or note[2]).strip()):
        return body[:note.start()]
    if prefix := _PROPOSED_VALUE.match(body):
        return body[prefix.end():]
    return None


def _set_venue(event: CalendarEvent, value: str) -> None:
    """Keep a proposed place, but never put a placeholder in the venue field."""
    proposal = _proposal(value)
    if proposal is None:
        event.location = value
        return
    event.location = proposal
    event.ambiguous_fields.add("location")
    event.warnings.append(f"Please confirm the venue: {value}")


def guest_addresses(fields: list[tuple[str, str]], existing=()) -> list[str]:
    """Apply exclusions across all guest fields in one record or table row."""
    invited = list(existing)
    absent = set()
    for kind, value in fields:
        plain = mask_spans(value, [span for _, span in contact_parser.find_urls(value)])
        for address, (_, end) in contact_parser.find_emails(plain):
            suffix = plain[end:end + 40].lstrip(" >)]")
            if kind == "absent" or _DECLINED.match(suffix):
                absent.add(address.lower())
            else:
                invited.append(address)
    guests = [address for address in invited if address.lower() not in absent]
    return contact_parser.parse_guest_list(" ".join(guests))[0]


def add_guests(event: CalendarEvent, fields: list[tuple[str, str]]) -> None:
    if fields:
        event.attendees = guest_addresses(fields, event.attendees)
        if event.attendees:
            event.ambiguous_fields.add("attendees")
            event.warnings.append("Check the guest list before sending invitations.")


def _schedules(records: list[_Record], now: dt.datetime):
    """An explicitly numbered show or session can share its date and metadata with siblings."""
    for record in records:
        if not record.sessions:
            # An invitation can give just a rendezvous, or separate times for
            # assembly and the event. Only use the pair for the former.
            times = record.when
            if record.arrival and not time_parser.find_time(_when(times), allow_noon=True).start:
                times = [*times, record.arrival]
            elif record.arrival:
                record = replace(record, assembly_point="")
            yield record, times
            continue
        for key, slot in record.sessions:
            current = record
            if extra := record.overrides.get(key):
                current = replace(
                    record, where=extra.where if extra.room else (extra.where or record.where),
                    building=extra.building or record.building,
                    floor=extra.floor or record.floor,
                    room=extra.room if extra.where or extra.room else record.room,
                    cancelled=record.cancelled or extra.cancelled,
                    duration=extra.duration or record.duration,
                    until=extra.until or ([] if extra.duration or "end_time" in extra.pending else record.until),
                    pending=(record.pending - ({"end_time"} if extra.until or extra.duration else set())) | extra.pending,
                    guest_fields=record.guest_fields + extra.guest_fields,
                    other=record.other + extra.other,
                )
            if _CANCEL_TITLE.search(slot) or _CANCEL_SLOT.search(slot):
                current = replace(current, cancelled=True)
            # A date within the session takes precedence over any general date.
            if record.when and not date_parser.find_date(slot, now).spans:
                yield current, [*record.when, slot]
            else:
                yield current, [slot]


_FORM_DIVIDER = re.compile(r"\r?\n[ \t]*(?:[-─━＝=＊*_—]{3,})?[ \t]*\r?\n")


def parse_form(text: str, now: dt.datetime) -> Optional[list[CalendarEvent]]:
    """Separate pasted notices when every block has a title and schedule of its own."""
    blocks = [part for part in _FORM_DIVIDER.split(text) if part.strip()]
    if len(blocks) > 1:
        events = []
        for block in blocks:
            fields = _fields(block)
            kinds = {kind for kind, _, _ in fields}
            if not {"title", "when"} <= kinds:
                break  # a blank line within a notice or before an attendee list
            group = _parse_form(block, now, fields)
            if group is None:
                break
            events.extend(group)  # [] is a complete but cancelled notice
        else:
            return events
    return _parse_form(text, now)


def _title_first(fields: list[_Field]) -> list[_Field]:
    """Recognize a repeated export layout before assigning fields to consecutive records."""
    if not fields or fields[0][0] == "title":
        return fields
    count = sum(kind == "title" for kind, _, _ in fields)
    if count < 2 or len(fields) % count:
        return fields
    width = len(fields) // count
    columns = [(kind, label.casefold()) for kind, label, _ in fields]
    if not any(kind == "when" for kind, _ in columns[:width]) or columns[:width] * count != columns:
        return fields  # incomplete or inconsistent rows
    result = []
    for start in range(0, len(fields), width):
        row = fields[start:start + width]
        result.extend(sorted(row, key=lambda field: field[0] != "title"))
    return result


def _parse_form(text: str, now: dt.datetime,
                fields: Optional[list[_Field]] = None) -> Optional[list[CalendarEvent]]:
    """Read a form, including consecutive records that start with a title field."""
    records: list[_Record] = []
    normalized = normalize(text)
    notice = _INVITE.search(normalized)
    if notice:
        event = event_parser.parse_event(notice["when"], now)
        if event.date:
            event.title = (notice["title"] or notice["plain"]).strip()
            _set_venue(event, notice["where"].strip())
            event.description = normalized[notice.end():].strip(" ,。\n")
            guest_fields = []
            for kind, label, value in _fields(event.description):
                if kind in _SESSION_FIELDS and _session_key(label):
                    continue
                if kind in {"title", "when"}:
                    break
                if kind == "status" and cancelled_status(value):
                    return []
                if kind in {"guests", "absent"}:
                    guest_fields.append((kind, value))
            add_guests(event, guest_fields)
            return [event_parser.finalize(event)]
    if fields is None:
        fields = _fields(text)
    kinds = {kind for kind, _, _ in fields}
    # A single work can name a screening or performance. A programme list
    # must never create additional showings or replace the actual event title.
    if "title" not in kinds and "when" in kinds and "work" in kinds:
        if sum(k == "work" for k, _, _ in fields) == 1:
            fields = [("title" if k == "work" else k, label, v) for k, label, v in fields]
            kinds.add("title")
    invited = event_title_parser.invited_title(text) if "when" in kinds and "title" not in kinds else ""
    if invited:
        records.append(_Record(title=invited))
    elif kinds & {"ancillary", "credit"} and "when" in kinds and "title" not in kinds:
        # Skip leading credits when looking for an unlabelled heading.
        heading = ""
        for line in normalized.splitlines():
            if not line:
                continue
            field = _ONE_LINE.match(line)
            if not field or _kind(field["label"]) != "credit":
                heading = line
                break
        if heading and not _ONE_LINE.match(heading) and not _kind(heading):
            candidate = event_parser.parse_event(heading, now)
            # A performance name may itself end in a venue word, e.g. 劇場.
            separate_venue = any(k == "where" and value != heading for k, _, value in fields)
            title_like = (candidate.title and not candidate.location) or (separate_venue and candidate.location)
            if title_like and not (candidate.date or candidate.start_time):
                records.append(_Record(title=heading))
    for kind, label, value in _title_first(fields):
        if kind == "title" and (not records or records[-1].title):
            records.append(_Record())
        if not records:
            records.append(_Record())
        record = records[-1]
        if kind in _SESSION_FIELDS and (key := _session_key(label)):
            # Session-specific fields may precede a session or follow all of the times.
            record = record.overrides.setdefault(key, _Record())
        if (kind in {"when", "end"} and _SCAN_HHMM.fullmatch(value)
                and 0 < sum(c.isdecimal() for c in value) < 3
                and _clean_label(label).lower().endswith(("時間", "時刻", "time", "when"))):
            # Two or more substitutions would guess a time. Keep it for review.
            record.pending.add("end_time" if kind == "end" else "start_time")
            record.other.append(f"{label}: {value}")
            continue
        if kind in {"when", "end"} and (proposal := _proposal(value)) is not None:
            day_field = _clean_label(label).lower().endswith(("日期", "起日", "開始日", "起始日", "date", "dates"))
            key = "date" if day_field else "start_time"
            record.pending.add("end_time" if kind == "end" else key)
            record.other.append(f"{label}: {value}")
            if not proposal:
                continue
            value = proposal
        if kind in {"when", "end"} and ("日期" in label or "date" in label.lower()):
            # Retain the calendar when the form puts it in the label only.
            lunar = re.search(date_parser.LUNAR_MARK, label)
            if solar := re.search(r"國曆|公曆|陽曆", label):
                value = solar[0] + " " + value
            elif lunar and not re.search(date_parser.LUNAR_MARK, value):
                value = lunar[0] + " " + value
            elif not lunar and re.match(r"^1[0-4]\d{5}(?=\s|日|$)", value):
                value = "民國" + value
        elif kind in {"when", "end"}:
            value = _minute_clocks(value, now, paired=bool(_PAIRED_LABEL.fullmatch(_clean_label(label))))
        if kind == "title":
            record.title = value
        elif kind == "calendar":
            record.lunar |= bool(re.fullmatch(date_parser.LUNAR_MARK, value))
            record.other.append(f"{label}: {value}")
        elif kind == "closure":
            record.has_closure |= not bool(_NO_CLOSURE.fullmatch(value.rstrip("。.")))
            record.other.append(f"{label}: {value}")
        elif kind == "response":
            record.response = value.rstrip("。.!").strip()
            record.other.append(f"{label}: {value}")
        elif kind == "status":
            record.cancelled = cancelled_status(value)
        elif kind == "session":
            record.sessions.append((_session_key(label), value))
        elif kind == "when" and _ARRIVAL.fullmatch(_clean_label(label)):
            record.arrival = value
            record.other.append(f"{label}: {value}")
        elif kind == "where" and _ASSEMBLY_POINT.fullmatch(_clean_label(label)):
            record.assembly_point = location_parser.current_place(value)
            record.other.append(f"{label}: {value}")
        elif kind == "when":
            record.when.append(value)
        elif kind == "end":
            record.until.append(value)
        elif kind == "duration":
            record.duration = duration_field(value)
            record.other.append(f"{label}: {value}")
        elif kind == "building" and not record.building:
            record.building = value
        elif kind == "floor" and not record.floor:
            record.floor = value
        elif kind == "room" and not record.room:
            record.room = location_parser.current_place(value)
        elif kind == "new_place" or (kind == "where" and not record.where):
            record.where = location_parser.current_place(value)
        else:
            record.other.append(f"{label}: {value}")
            if kind in {"guests", "absent"}:
                record.guest_fields.append((kind, value))
    events = []
    skipped_cancelled = False
    for record, times in _schedules(records, now):
        if not record.title or not times:
            continue
        if record.cancelled or _CANCEL_TITLE.search(record.title) or _DECLINED_REPLY.fullmatch(record.response):
            skipped_cancelled = True
            continue
        start = _when(times, record.lunar)
        end = _relative_end(start, _when(record.until, record.lunar), now)
        if record.duration and not end:
            # Only pass the stated length to the clock parser. Parenthetical
            # intermission details stay in the description and are never added twice.
            length = time_parser.interval_in(record.duration, duration=True)
            if length and length[1][0] == 0:
                start += " " + record.duration[:length[1][1]]
        # Interpret labelled days together so an omitted end year follows the start,
        # and a range containing dates alone is all-day just as it is in free text.
        span = event_parser.parse_event(f"{start} 至 {end}", now) if end else None
        use_span = span is not None and span.several_days
        event = span if use_span else event_parser.parse_event(start, now)
        # A recognized but unresolved date (e.g. lunar) is enough to keep a
        # named record. Falling back to raw text can lose the calendar label.
        if event.date is None and event.start_time is None and "date" not in event.ambiguous_fields:
            continue
        if end and not use_span:
            finish = event_parser.parse_event(end, now)
            if finish.start_time is not None:
                event.end_time = finish.start_time
            if finish.date and finish.date != event.date:
                event.end_date = finish.date
            if finish.ambiguous_fields:
                event.ambiguous_fields.add("end_time")
                event.warnings.extend(finish.warnings)
        for key in sorted(record.pending):
            event.ambiguous_fields.add(key)
            event.warnings.append(f"Please confirm the {key.replace('_', ' ')} of this meeting.")
        if record.has_closure and event.several_days:
            event.ambiguous_fields.add("date")
            event.warnings.append("Check the closure dates in the description before choosing a day.")
        if _TENTATIVE_REPLY.fullmatch(record.response):
            event.ambiguous_fields.add("date")
            event.warnings.append("Your response is tentative. Please confirm attendance on this date.")
        add_guests(event, record.guest_fields)
        event.title = record.title
        # A fully labelled venue wins over a room code, irrespective of field order.
        if record.where:
            _set_venue(event, record.where)
        elif record.room:
            _set_venue(event, record.room)
            if event.location:
                event.location = location_parser.room_address(record.building, record.floor, event.location)
        elif record.building:
            _set_venue(event, record.building)
        elif record.assembly_point:
            _set_venue(event, record.assembly_point)
        if record.where and record.room and record.room not in event.location:
            event.description = ("Room: " + record.room + "\n" + event.description).strip()
        event.description = "\n".join(part for part in (*record.other, event.description) if part)
        event.warnings = [w for w in event.warnings if not w.startswith("No event keyword found")]
        events.append(event_parser.finalize(event))
    # [] means that all recognized events were cancelled. Do not let fallback
    # parsing turn the same superseded times into new drafts.
    return events if events or skipped_cancelled else None
