"""Turn raw timeline candidates into drafts for a Windows selection."""
from __future__ import annotations

import datetime as dt
import difflib
import logging
import re

from core import config
from core.models.calendar_event import CalendarEvent
from core.services import contact_parser, date_parser, event_parser, form_parser, lexicon, time_parser, timeline_parser
from core.services.text_preprocessor import CHOICE_LIST, CHOICE_SEPARATOR, CHOICE_SUFFIX, mask_spans, normalize, zh_to_int

log = logging.getLogger(__name__)


# A bare clock is also how an agenda starts. Only peel off a sender if some
# message in this group has a clear chat marker, reply or separate date.
_POST_TIME = r"(?:(?:上|下)午 *)?(?:[01]?\d|2[0-3]):[0-5]\d"
# Some exports put a team name after a nickname. Keep the nickname separate
# for date/keyword checks and require a colon after slash-separated team names.
_SENDER = (r"[\U0001f300-\U0001faff\u2600-\u27bf\ufe0f]{0,4} *(?P<sender>[\w.-]{1,24})"
           r"(?: *\([\w .-]{1,20}\)| *[/|] *[\w.-]{1,20}(?= *:))?")
_STAMP = rf"(?:\[{_POST_TIME}\]|\({_POST_TIME}\)|【{_POST_TIME}】)"
_CHAT_POST = re.compile(
    rf"^(?:(?P<bracket>{_STAMP}) *|{_POST_TIME} +)" + _SENDER + r"(?:(?P<colon> *:) *| +)(?P<body>.+)$")
_SENDER_FIRST = re.compile(
    "^" + _SENDER + rf"(?: *{_STAMP}| +{_POST_TIME}) *: *(?P<body>.+)$")
# System updates in text exports have a timestamp and a name but no speaker colon.
# Match a whole update: an invitation about the same feature is still an event.
_CHAT_SYSTEM = re.compile(
    rf"(?:{_STAMP} *|{_POST_TIME} +)" + _SENDER +
    r"(?: *(?:已收回(?:了)?(?:一則)?訊息|已(?:變更|更改)(?:了)?群組(?:圖片|照片|名稱)|"
    r"已將 *[\w.-]{1,24} *(?:加入|移出)群組|(?:加入|離開|退出)(?:了群組|群組(?=。)|(?<=已加入|已離開|已退出)群組))|"
    r" +(?:unsent a message|(?:joined|left) the group))[。.!]?", re.I)
_CHAT_REPLY = re.compile(
    r"(?:(?:我|已)?(?:收到(?:了)?|了解|知道了)|好的?|沒問題|謝謝|早安|午安|晚安|嗨|哈囉|ok|thanks|"
    r"\[?(?:貼圖|照片|圖片|影片|已收回訊息)\]?)"
    r"[呀喔哦囉啊啦~ .,!?。]*(?:謝謝[!。]*)?", re.I)


_READ_RECEIPT = re.compile(
    rf"(?:已讀|read(?: at)?)(?: *\d{{1,4}})?(?: *{_POST_TIME})?", re.I)
_READ_COUNT = r"已讀(?: *\d{1,4})?"
_READ_BADGE = rf"(?:{_READ_COUNT}|\[ *{_READ_COUNT} *\]|【 *{_READ_COUNT} *】)"
_RECEIPT_TAIL = re.compile(rf" (?:{_READ_BADGE} +{_POST_TIME}|{_POST_TIME} +{_READ_BADGE})$")
_MESSAGE_STAMP = re.compile(
    r"(?:(?:(?:訊息|留言|消息)?(?:已讀|上線|留言|傳送|送達|發送|編輯)時間|"
    r"(?:上次|最後)(?:上線|編輯|已讀)(?:時間)?|last (?:seen|online|edited)|(?:sent|read) at) *: *"
    r"|(?:最後編輯|最後上線|已讀)於 *|(?P<receipt>(?:訊息|消息)已於 *))"
    r"(?P<stamp>.{1,40}?)(?(receipt) *(?:送達|已讀|發送|傳送)) *[。!.]?", re.I)
_TRANSFER_LOG = r"(?:文件|檔案)?(?:(?:最後|上次)(?:上傳|下載|轉檔)|(?:上傳|下載|轉檔)(?:已經?)?(?:成功|完成|失敗))"
_RECORD_STAMP = re.compile(
    r"(?:(?:(?:文章|本文|原文|網頁|新聞)?(?:刊登|發[布佈]|上稿|瀏覽)(?:日期|時間)|"
    r"(?:上次|最後)(?:瀏覽|盤點|查詢|通話|來電|撥出)(?:時間|日期)?|"
    r"(?:來電|撥出|通話結束)(?:時間|日期)|未接(?:來電|電話)(?:時間)?|"
    r"(?:(?:資料|庫存|報表)?查詢(?:完成)?|庫存更新|盤點完成)(?:時間|日期)|"
    r"(?:報表|文件|檔案)?(?:最後|上次)?(?:掃描|列印|匯出)(?:完成)?(?:日期|時間)|"
    rf"{_TRANSFER_LOG}(?:日期|時間)|"
    r"last (?:viewed|inventory check|stock check|query|call|printed|scanned|exported|uploaded|downloaded)) *: *|"
    rf"{_TRANSFER_LOG}於 *|(?:published|missed call|uploaded|downloaded|converted) (?:on|at) *:? *)"
    r"(?P<stamp>.{1,48})", re.I)
_MISSED_CALL = re.compile(r"(?P<stamp>.{1,48}?) *(?:未接電話|未接來電|missed call)[。.!]?", re.I)
_CHAT_PLACE = re.compile(r"^(?:地點|地址|場地|會議地點) *: *(?P<value>.+)$")


def _message_timestamp(line: str, now: dt.datetime) -> bool:
    """Require the entire status value to be a timestamp, never a post with a topic."""
    match = (_MESSAGE_STAMP.fullmatch(line) or _RECORD_STAMP.fullmatch(line)
             or _MISSED_CALL.fullmatch(line))
    if not match:
        return False
    stamp = match["stamp"]
    dates = date_parser.find_date(stamp, now)
    clock = mask_spans(stamp, dates.spans).strip()
    if match.re is _RECORD_STAMP and dates.spans:
        if not clock:
            return True
        clock = re.sub(r"^at +", "", clock, flags=re.I)
    return bool(re.fullmatch(_POST_TIME, clock))


_PLACE_UPDATE = re.compile(
    r"^(?P<proposal>可不可以|可以|能否|要不要)? *(?:(?:會議|活動|開會)?(?:地點|會場|場地|地址) *"
    r"(?:已|再)?(?:更改|改|更正|調整|變更)(?:到|至|為|在|成|回)|"
    r"(?:更正|修正|更新)(?:地點|會場|場地|地址) *:|(?P<bare>改在)) *"
    r"(?P<place>[^,。;?!]{2,60}?)(?P<question>嗎|好嗎)?[。!?]*$")


# In a chat export a leading mention addresses the reader. Keep embedded
# names, addresses and venue shorthand (e.g. "review @Studio") intact.
_CHAT_MENTIONS = re.compile(r"^(?:@[\w.-]{1,24}[ ,、:!]+)+")
_CHAT_HELLO = re.compile(r"^(?:(?:各位|大家)(?:早|好|早安|午安|晚安)|早安|午安|晚安|嗨|哈囉)[,!:。 ]+")


_CALENDAR_REQUEST = (
    r"(?:(?:麻煩|請) *(?:幫我)?|幫我) *"
    r"(?:記一下|排一下|記得|加個行程|(?:加|排|放)(?:到|進|入)(?:行事曆|日曆))")
_REQUEST_PREFIX = re.compile(rf"^{_CALENDAR_REQUEST}[ ,:。!]+")
_REQUEST_SUFFIX = re.compile(rf"[,。] *{_CALENDAR_REQUEST}[。!]*$")


def _post_content(body: str, now: dt.datetime) -> str:
    message = _CHAT_HELLO.sub("", _CHAT_MENTIONS.sub("", body))
    # A separated request to record the appointment is outside its title.
    message = _REQUEST_SUFFIX.sub("", _REQUEST_PREFIX.sub("", message))
    if message != body and (date_parser.find_date(message, now).spans
                            or time_parser.find_time(message).start or _CHAT_REPLY.fullmatch(message)):
        return message
    return body


_CHAT_DAY = re.compile(
    r"[-—─【\[]* *(?P<year>(?:19|20)\d{2})(?P<sep>[./-])(?P<month>\d{1,2})(?P=sep)(?P<day>\d{1,2})"
    r"(?: *\(?(?:星期|週|周|禮拜)?[一二三四五六日天]\)?)? *[-—─】\]]*")


def _export_day(line: str, today: dt.date) -> bool:
    """A sent-date divider cannot be in the future, unlike an agenda heading."""
    match = _CHAT_DAY.fullmatch(line)
    if not match:
        return False
    try:
        return dt.date(int(match["year"]), int(match["month"]), int(match["day"])) <= today
    except ValueError:
        return False


def _receipt_body(text: str, now: dt.datetime) -> str:
    """Remove the read counter and stamp, retaining labels in forwarded forms."""
    name, colon, body = text.partition(":")
    name, body = name.strip(), body.strip()
    if (colon and re.fullmatch(_SENDER, name) and not name[0].isdigit()
            and not form_parser.is_form_label(name) and not lexicon.has_event_keyword(name)
            and not date_parser.find_date(name, now).spans and date_parser.find_date(body, now).spans):
        return _post_content(body, now)
    return text


# "小美 上午 9:12" above the message, as copied from a chat window.
_CHAT_HEADER = re.compile("^" + _SENDER + rf" +{_POST_TIME}$")


def _chat_headers(lines: list[str], now: dt.datetime) -> set[int]:
    """The lines that only name a sender and a time. Empty unless the text can be nothing else than a chat.

    "茶敘 10:20" looks the same in an agenda, but there a date comes first or no message with a day follows.
    """
    rows = [(i, clean) for i, line in enumerate(lines) if (clean := normalize(line))]
    if len(rows) > 1 and _export_day(rows[0][1], now.date()):
        rows = rows[1:]
    headers = set()
    for i, clean in rows:
        match = _CHAT_HEADER.match(clean)
        if (match and not match["sender"][0].isdigit() and not lexicon.has_event_keyword(match["sender"])
                and not form_parser.is_form_label(match["sender"]) and not date_parser.find_date(match["sender"], now).spans):
            headers.add(i)
    if not headers or rows[0][0] not in headers:
        return set()
    has_day = False
    for (i, _), (j, body) in zip(rows, rows[1:]):
        if i in headers:
            if j in headers:
                return set()
            has_day = has_day or bool(date_parser.find_date(body, now).spans)
    return headers if has_day else set()


def _chat_lines(lines: list[str], now: dt.datetime, followups: set[str],
                changes: dict[str, tuple[str, bool]]):
    candidates = {}
    headers = _chat_headers(lines, now)
    has_post = bool(headers)
    for i, line in enumerate(lines):
        clean = normalize(line)
        if headers:
            if i in headers or _CHAT_REPLY.fullmatch(clean):
                candidates[i] = ""
                continue
            if i - 1 in headers and (body := _post_content(clean, now)) != clean:
                candidates[i] = body
                continue
        if update := _CHAT_SYSTEM.fullmatch(clean):
            actor = update["sender"]
            if not (re.search(r"請|記得|提醒|務必|幫忙|待辦|需要|準備", actor)
                    or date_parser.find_date(actor, now).spans):
                candidates[i] = ""
                continue
        match = _CHAT_POST.match(clean) or _SENDER_FIRST.match(clean)
        if not match:
            continue
        sender, body = match["sender"], match["body"]
        if (sender[0].isdigit() or lexicon.has_event_keyword(sender)
                or date_parser.find_date(sender, now).spans):
            continue
        body = _post_content(body, now)
        if _CHAT_REPLY.fullmatch(body):
            candidates[i] = ""
            has_post = True
        elif (match.re is _SENDER_FIRST or match["bracket"] or match["colon"]
              or date_parser.find_date(body, now).spans or body.endswith(("嗎", "嗎?"))):
            candidates[i] = body
            has_post = True
        # A clock, a short topic and its venue also form a valid agenda row.
        # Only strip that clock as a chat stamp when another message confirms a chat.
        elif re.match(r"^(?:\d{1,2}:\d{2}|在|於|上午|下午|晚上|(?:地點|地址|會議室) *:)", body):
            candidates[i] = body
    after_receipt = False
    for i, line in enumerate(lines):
        if candidates.get(i) == "":
            continue
        body = candidates.get(i, line) if has_post else line
        clean = normalize(body)
        # Only an unprefixed heading immediately above a sender can be
        # export metadata. A date posted by the sender is appointment data.
        if has_post and i not in candidates and i + 1 in candidates and _export_day(clean, now.date()):
            continue
        if _READ_RECEIPT.fullmatch(clean):
            after_receipt = not re.search(r"\d:\d", clean)
            continue
        if tail := _RECEIPT_TAIL.search(clean):
            body = clean = _receipt_body(clean[:tail.start()].rstrip(), now)
        if after_receipt and re.fullmatch(_POST_TIME, clean):
            after_receipt = False
            continue
        after_receipt = False
        if has_post and i in candidates:
            place = _CHAT_PLACE.fullmatch(clean)
            if place:
                followups.add(place["value"])
            elif change := _PLACE_UPDATE.fullmatch(clean):
                venue = change["place"].strip()
                # A bare 改在 can also introduce a new time or date.
                if not change["bare"] or re.search(r"(?:室|廳|樓|館|堂|店|中心)$", venue):
                    question = bool(change["proposal"] or change["question"] or clean.endswith("?"))
                    changes[body] = venue, question
        yield body


_MAIL_FIELD = re.compile(
    r"^(?:from|to|cc|bcc|sent(?: on| at)?|date sent|reply-to|"
    r"(?:寄件|收件|發件|發信|寄信|轉寄)[者人]|副本|密件副本|"
    r"(?:寄件|傳送|寄送|寄出|發件|發信|寄信|轉寄)(?:日期?|時間)) *:", re.I)
_MAIL_DATE = re.compile(r"^(?:date|日期|收件(?:日期?|時間)) *:.*\d{1,2}:\d{2}", re.I)
# Gateways can add their banner between two reply prefixes. Only known mail
# banners are metadata. Keep other bracketed labels, including team names.
_EXTERNAL = r"(?:external(?: e-?mail)?|外部(?:郵件|信件|來信))"
_INVITE_NOTICE = (r"(?:(?:updated )?(?:meeting )?invitation|meeting update|"
                  r"(?:更新的?|已更新的?)?(?:會議|活動)?邀請|(?:會議|時間|地點)(?:更新|異動|變更))")
_MAIL_BANNER = rf"(?:{_EXTERNAL}|{_INVITE_NOTICE})"
_REPLY_PREFIX = re.compile(
    r"^((?:主旨|subject) *: *)(?:"
    r"(?:re|fwd?|轉寄|轉發|答覆|回覆)(?:\[\d+\]|\(\d+\))? *: *"
    rf"|{_INVITE_NOTICE} *: *|\[ *{_MAIL_BANNER} *\] *|【 *{_MAIL_BANNER} *】 *)+(?=\S)", re.I)
_SIGNOFF = re.compile(
    r"(?:--|(?:(?:best|kind|warm) )?regards[,.!]?|sincerely[,.!]?|敬祝\s*(?:順心|安好|平安|商祺)?)", re.I)
_ORIGINAL_MAIL = re.compile(
    r"^(?:-{2,} *(?:(?:original|forwarded) message|原始郵件|原始訊息|轉寄的?郵件) *-{2,}"
    r"|on .+ wrote:|(?:在 *)?\d{4}年.+寫道:)$", re.I)
_QUOTED_SUBJECT = re.compile(r"^>+ *(?:主旨|subject) *:", re.I)
_DATE_FIELD = re.compile(r"^(?:(?:會議|活動)?日期|date) *:", re.I)
_TIME_FIELD = re.compile(r"^(?:(?:會議|活動)?時間|time|when) *:", re.I)


_RSVP = re.compile(
    r"(?:(?:(?:出席|參加)?(?:回覆|回函|回復)(?:期限|截止(?:時間|日期|日)?) *:|"
    r"rsvp (?:by\b *:?|deadline *:))|(?P<request>請(?:在|於))) *"
    r"(?P<stamp>.{1,48}?)(?(request) *前 *(?:回覆|回函)(?:是否(?:出席|參加))?) *[。.!]?", re.I)
_SUBJECT = re.compile(r"^(?:主旨|subject) *:", re.I)


def _bare_date_time(stamp: str, now: dt.datetime, *, date_only: bool = False) -> bool:
    dates = date_parser.find_date(stamp, now)
    clock = mask_spans(stamp, dates.spans).strip()
    return bool(dates.date and ((date_only and not clock) or re.fullmatch(_POST_TIME, clock)))


_PLAYER_TIME = r"\d{1,3}(?::[0-5]\d){1,2}(?:[.,]\d{1,3})?"
_PLAYER_PROGRESS = re.compile(
    r"(?:(?:上次|目前)?播放(?:位置|進度)|已播放|(?:音檔|影片|影音|音訊|視訊)長度|"
    r"playback (?:position|progress)|(?:audio|video) duration|elapsed time) *: *"
    rf"{_PLAYER_TIME}(?: */ *{_PLAYER_TIME})?", re.I)
_PLAYER_REMAINING = re.compile(rf"(?:剩餘時間|time remaining) *: *{_PLAYER_TIME}", re.I)


_MEDIA_TIME = r"(?:\d{2,}:[0-5]\d|\d{2}):[0-5]\d[.,]\d{3}"
_SUBTITLE_CUE = re.compile(
    rf"{_MEDIA_TIME}\s+-->\s+{_MEDIA_TIME}(?:\s+(?:line|position|size|align|vertical|region):\S+)*", re.I)


def _without_subtitle_cues(text: str) -> list[str]:
    """Strip SRT/WebVTT timing metadata but keep the spoken content."""
    lines = text.splitlines()
    if "-->" not in text:
        return lines
    skip = set()
    for i, line in enumerate(lines):
        if "-->" in line and _SUBTITLE_CUE.fullmatch(line.strip()):
            skip.add(i)
            if i and (i == 1 or not lines[i - 2].strip()) and lines[i - 1].strip().isdecimal():
                skip.add(i - 1)
    if skip and lines[0].lstrip("\ufeff").strip() == "WEBVTT":
        skip.add(0)
    return [line for i, line in enumerate(lines) if i not in skip]


def _message_lines(text: str, now: dt.datetime, mail_notes: list[str] | None = None) -> list[str]:
    """Discard mail delivery fields. Keep a forwarded invitation if there is no newer schedule."""
    lines = []
    deadlines = {}
    header = False
    has_schedule = False
    dated_field = quoted_form = False
    check_history = re.search(
        r"@|回覆|回函|回復|rsvp|^\s*(?:>|--|on .+ wrote:|[^\n]{1,160}寫道[:：])", text, re.I | re.M)
    previous = ""
    for line in _without_subtitle_cues(text):
        clean = normalize(line)
        if has_schedule and re.fullmatch(r"_{5,}", previous) and _MAIL_FIELD.match(clean):
            lines.pop()
            break
        # A remaining time alone may belong to a task. Require an adjacent media counter.
        if _PLAYER_PROGRESS.fullmatch(clean) or (
                _PLAYER_PROGRESS.fullmatch(previous) and _PLAYER_REMAINING.fullmatch(clean)):
            previous = clean
            continue
        previous = clean
        # A quoted invitation may be the only available schedule. Strip its mail
        # prefix as a block, never from ordinary agenda bullets.
        if _QUOTED_SUBJECT.match(clean):
            if has_schedule:
                break
            quoted_form = True
        if quoted_form and clean.startswith(">"):
            line = clean = clean.lstrip("> ")
        if _message_timestamp(clean, now):
            continue
        if _MAIL_FIELD.match(clean):
            header = True
            continue
        if header and _MAIL_DATE.match(clean):
            continue
        # The first content line (including a subject) ends the delivery header.
        # A subsequent 日期/Date with a clock now belongs to the appointment.
        header = False
        # A signature can contain contact addresses and office hours. Keep invitees in the body.
        if has_schedule and _SIGNOFF.fullmatch(clean) and "@" in text:
            break
        # '>' is also an agenda bullet. A date heading followed by timed bullets must survive.
        if has_schedule and (_ORIGINAL_MAIL.match(clean)
                             or (clean.startswith(">") and date_parser.find_date(clean, now).spans)):
            break
        if _REPLY_PREFIX.match(clean):
            line = _REPLY_PREFIX.sub(r"\1", clean, count=1)
        if contact_parser.is_support_line(clean):
            if mail_notes is not None:
                mail_notes.append(line)
            continue
        if (reply := _RSVP.fullmatch(clean)) and _bare_date_time(reply["stamp"], now, date_only=True):
            # A deadline by itself can be a task. Defer removal until a separate
            # meeting schedule has been identified in this message.
            deadlines[len(lines)] = line
            lines.append(line)
            continue
        if check_history and not has_schedule and not clean.startswith(">"):
            dates = date_parser.find_date(clean, now)
            if dates.date or (dated_field and _TIME_FIELD.match(clean)):
                body = mask_spans(clean, dates.spans)
                has_schedule = bool(time_parser.find_time(body, dates.period_hint).start)
            if clean:
                dated_field = bool(dates.date and _DATE_FIELD.match(clean))
        lines.append(line)
    if deadlines and has_schedule:
        if mail_notes is not None:
            mail_notes.extend(deadlines.values())
        lines = [line for i, line in enumerate(lines) if i not in deadlines]
    if len(lines) > 1 and re.search(r"主旨|subject", text, re.I):
        # A bare date and time can follow the subject and optional access details.
        after_subject = False
        for i, line in enumerate(lines):
            clean = normalize(line)
            if after_subject:
                if form_parser.is_meeting_code_line(clean):
                    continue
                if _bare_date_time(clean, now):
                    lines[i] = "When: " + clean
            after_subject = bool(_SUBJECT.match(clean))
    return lines


# A timestamp printed on a document describes the file, not the appointment.
_METADATA = re.compile(
    r"^(?:發文日期|發文字號|檔號|頁次|頁碼|(?:報表|文件)?(?:產生|列印|更新)時間|"
    r"printed (?:on|at)|generated (?:on|at)|page\b)\s*[:\d ]", re.I)
_NEGATED = re.compile(
    r"^(?:的)?(?:不用|無須|不必|不再|沒有安排)|"
    r"^(?:的)?(?:取消|暫停|停辦|停課|停開)(?:的)?(?:會議|開會|課程|上課|活動|預約|約會|聚餐|例會|講座|面談)?$|"
    r"(?:會議|課程|活動|預約|約會|聚餐|例會|講座|面談|面試|審查|驗收|簡報|討論|典禮|訓練|工作坊)"
    r"(?:已經?|臨時|確定|因故|宣布|正式)?(?:取消|暫停|停辦|暫緩辦理)(?:了|囉|辦理|一次)*$|"
    r"^(?:no (?:meetings?|appointments?|events?)\b|cancel(?:l)?ed\b)|"
    r"\b(?:meeting|appointment|event)\s+(?:is |was |has been )?cancel(?:l)?ed\b", re.I)
# Logs and document properties name a timestamp. Drop only the labelled line, not its meeting below.
_RECORD_TIME = re.compile(
    r"^(?:(?:檔案|文件|資料|訂單)?(?:上次|最後)?(?:成立|建立|修改|編輯|修訂|儲存|登入|同步|更新|"
    r"匯出|匯入|下載|列印|發[布佈]|交易|付款|扣款|刷卡)(?:時間|日期)|最後更新|"
    r"(?:(?:檔案|文件)?(?:上次|最後)(?:存取|開啟|讀取)|(?:備份|同步|匯出)完成|"
    r"(?:郵件|信件)(?:接收|收取|送達|寄送)|(?:報名|註冊)(?:完成|確認|成功)|"
    r"(?:款項)?入帳|(?:繳費|繳款|收款)(?:成功|完成|確認)?)(?:時間|日期)|"
    r"(?:payment (?:received|confirmed)|registration (?:completed|confirmed))(?: at| on)?|"
    r"(?:last )?(?:created|modified|updated|published|login|saved|exported|accessed|opened)(?: at| on)?)\s*:", re.I)
# A complete opening-hours line is directory information, even next to an actual reservation.
_HOURS = r"(?:[01]?\d|2[0-3]):[0-5]\d\s*(?:[-~〜–—]|至|到|to)\s*(?:(?:[01]?\d|2[0-3]):[0-5]\d|24:00)"
_WEEKDAYS = r"(?:週|星期|禮拜)[一二三四五六日天]\s*(?:[-~]|至|到)\s*(?:週|星期|禮拜)?[一二三四五六日天]"
_BUSINESS_HOURS = re.compile(
    r"(?:(?:.{1,30}(?:館|廳|店|咖啡|中心)\s*)?(?:營業|客服(?:專線)?(?:服務)?|服務)(?:時間|時段)|"
    r"(?:opening|business|store|office|service)\s+hours)\s*:?\s*(?:" + _WEEKDAYS + r"\s*)?" + _HOURS +
    r"|" + _WEEKDAYS + r"\s*" + _HOURS + r"\s*營業", re.I)
_CLOSED_DAY = re.compile(
    r"[\s,，、;；。(（]*(?:每?(?:週|星期|禮拜)[一二三四五六日天、及和與週]+|國定假日|例假日)\s*(?:公休|店休|休館|休息|不營業)[)）。]*$")
# "您的包裹已於 12/24 15:30 送達管理室" reports what has happened. A day to collect it by is still a task.
_DELIVERED = re.compile(
    r"(?:包裹|貨件|貨品|商品|訂單|快遞|宅配|外送|餐點|掛號|郵件|信件).{0,24}已(?:經|於)?.{0,12}"
    r"(?:送達|送抵|配達|寄達|抵達|到貨|到店|出貨|寄出|簽收|配送完成)")
_MINUTES_SENT = re.compile(r"(?:會議[紀記]錄|議事錄)(?:請見|請參[閱考]|詳見|如)附[件檔]")
_COLLECT_BY = re.compile(r"前.{0,6}(?:領|取|簽收)|期限|截止|到期")
_PRICE_MOVE = re.compile(r"[漲跌](?:了|至|到|破|幅)?(?:約|達)? *\d|[升貶](?:值|至|破) *\d*")
_RECEIPT = re.compile(
    r"(?:(?:您|你)?已(?:經)?(?:完成|成功)?(?:報名|註冊|繳費|繳款|轉帳|付款|扣款|收款|收到款項)(?:\s*[\d,]+ *元)?|"
    r"(?:報名|註冊|繳費|繳款|轉帳|付款|交易|刷卡|扣款)(?:已)?(?:成功|完成|失敗)|"
    r"(?:訂單|包裹|商品|貨件)?已(?:經)?(?:完成)?(?:成立訂單|取消訂單|出貨|簽收|取貨|退貨|退款)|"
    r"訂單已(?:經)?(?:成立|取消|完成))")
_SYSTEM_RESULT = re.compile(
    r"(?:(?:系統|帳號|使用者)?已(?:經)?(?:自動)?(?:登入|登出)|"
    r"[\w -]{0,24}(?:備份|還原|同步|匯入|匯出|上傳|下載|登入|登出)(?:已經?)?(?:成功|失敗|完成))")
_WEATHER = re.compile(
    r"(?:(?:目前|預測|預估)?(?:氣溫|體感溫度|濕度|降雨[機概]率)(?:約|為|是|:)? *-?\d+(?:\.\d+)? *(?:度|%|°C)|"
    r"(?:有|會|會不會|可能|正在)?下(?:雨|雪)(?:嗎|了)?|天氣(?:如何|怎麼樣|好嗎))", re.I)
# "取消訂單說明會" is an event, "取消管理會議" is not: with a clock it is kept for the user to decide.
_MAYBE_CANCELLED = re.compile(r"取消|停辦|停課|停開")
# An unpunctuated participle can modify the object of a discussion rather
# than the meeting itself. Require an object and a discussion noun, not just
# "Cancelled workshop" or the explicit "Cancelled: …" status prefix.
_CANCEL_OBJECT_TOPIC = re.compile(
    r"cancel(?:l)?ed +(?:orders?|projects?|contracts?|subscriptions?|bookings?|reservations?|"
    r"requests?|payments?|invoices?|transactions?|policies|applications?|memberships?|purchases?) +"
    r"(?:review|discussion|workshop|analysis|retrospective|briefing|debrief|seminar|"
    r"(?:檢討|討論|分析|說明|審查|研討)會?|工作坊)", re.I)
_PENDING_SCHEDULE = re.compile(r"^(?:新|確切|新的)?(?:時間|日期|時程)(?:尚未確定|待定|未定|另行通知|另訂)(?:$|[。，,; ])")
_CANCEL_TOPIC = re.compile(r"^(?:討論|檢討|研議|說明).*(?:取消|停辦).+(?:流程|程序|政策|方案|規定|辦法)$")
# Remarks about a day. Anything else on a day is kept: a wrong draft is closed quickly, a lost one is not noticed.
_CHATTER = re.compile(r"嗎|呢|吧|[?？]|^(?:的|會(?![員議場計考])|是|有點|好(?![幾市])|很|真|太|要不要|不要)|很|好[冷熱累忙棒美香吃笑]|下雨|寒流|天氣|颱風|氣溫"
                      r"|已經|了$|^(?:it|is|was|will|the)\b", re.I)
_TENTATIVE = re.compile(r"^(?:先)?(暫[定訂])(?:於|在)?|[(（]?(?:先)?(暫[定訂])[)）]?$")
_OPEN_INVITATION = re.compile(r"(?:找|挑|選|擇|約)(?:個?時間|一?天|個?日子|個?空檔)|改天|另約|再約")
_DEADLINE_TASK = re.compile(r"截止|期限|繳交|交件|交付|交報告|提交|送件|送出|完成|繳費|繳款|寄出|報名|回覆|到期|結案")
_TASK = re.compile(r"提醒|記得|出門|送件|寄出|繳費|取件|拿|買|接人|搭車|還書|赴約|繳款|搬家|接機|訂位|領取|運動|健身|上班|下班|值班")


_STILL_ON = re.compile(
    r"(?:(?:並|確定)?(?:未|沒有|不)(?:取消|停辦|停開|停課)|"
    r"(?:仍|依然)?(?:照常|照原[訂定]時間|如期)(?:舉行|舉辦|辦理|進行)|"
    r"\b(?:(?:is|was|has been) +not +(?:cancel(?:l)?ed|called off)|"
    r"(?:will +)?(?:proceed|go ahead) +as +scheduled))[.!。 ]*$", re.I)
_RESTORED = re.compile(r"(?:現|目前|已|現已)?恢復(?:舉辦|舉行|辦理|上課|進行)[。.! ]*$")
_PRIOR_CANCEL = re.compile(r"(?:原本?|先前|之前)(?:已經?)?(?:取消|停辦|停課|停開)$")
_NOW_CANCELLED = re.compile(r"(?:現|目前|現在)(?:已經?|確定|決定)(?:取消|停辦|停開|停課)(?:了)?[。.! ]*$")


def _separate_status(event: CalendarEvent) -> None:
    """Keep a clear status in the notes. Do not remove a cancellation topic or question."""
    if _NOW_CANCELLED.fullmatch(event.description):
        return
    notice = _STILL_ON.search(event.title)
    if not notice and _RESTORED.fullmatch(event.description):
        notice = _PRIOR_CANCEL.search(event.title)
    if notice and (topic := event.title[:notice.start()].rstrip(" ,，")):
        event.description = "\n".join(filter(None, (event.description, notice[0])))
        event.title = topic
        event_parser.finalize(event)


def _actionable(event: CalendarEvent, today: dt.date, alone: bool) -> bool:
    title = normalize(event.title)
    if not title:       # "12/30 14:00": the user adds the title
        return alone and event.date is not None and event.start_time is not None and not event.date_period
    if _RECEIPT.fullmatch(title) or _SYSTEM_RESULT.fullmatch(title) or _WEATHER.fullmatch(title):
        return False
    if _DELIVERED.search(title) and not _COLLECT_BY.search(title + " " + event.description):
        return False
    if _NEGATED.search(title) and not (event.start_time and _CANCEL_OBJECT_TOPIC.fullmatch(title)):
        return False
    if (_NOW_CANCELLED.fullmatch(event.description) or lexicon.CANCELLED_EN_RE.search(title)
            or _PENDING_SCHEDULE.match(event.description)):
        return False
    # Preserve a real deadline, but never schedule an invitation on an arbitrary
    # representative day selected by the lower-level date parser.
    if _OPEN_INVITATION.search(title) and (event.date_period or event.date is None):
        return False
    if event.date_period:
        if event.start_time:
            # An explicit clock at month-end uses the last calendar day.
            return bool(re.search(r"月(?:底|末)", event.date_period))
        return event.is_all_day and bool(_DEADLINE_TASK.search(title))
    if _MINUTES_SENT.search(title):
        return False
    if event.start_time is not None or event.is_all_day:
        return True
    if event.date is None and "date" in event.ambiguous_fields and not _MAYBE_CANCELLED.search(title):
        # An unresolved date (e.g. lunar calendar) can still name a real activity.
        return (lexicon.has_event_keyword(title) or bool(_TASK.search(title))
                or bool(re.search(r"(?:市集|展覽|祭典|茶敘|博覽會|讀書會|茶會|鼓會|詩會|廟會|聚會|歌會|舞會|晚會|同樂會|音樂節|(?<![發延拓擴進施伸開])展)$", title)))
    if "start_time" in event.ambiguous_fields and lexicon.has_event_keyword(title):
        return True
    # Without a clock: a named day with something on it, unless it reads like a remark about that day.
    if event.date is None or re.search(r"(?:會議紀錄|會議記錄|議事錄).*(?:已|寄出|送達)", title):
        return False
    if _MAYBE_CANCELLED.search(title) or _PRICE_MOVE.search(title):
        return False
    if lexicon.has_event_keyword(title) or _TASK.search(title):
        return True
    return event.date >= today and bool(re.search(r"[^\W\d_]{2}", title)) and not _CHATTER.search(title)


_CANCEL_NOTICE = re.compile(
    r"(?:(?:已經?|臨時|確定|因故|宣布|正式)?(?:取消|停辦|停開|停課|暫停辦理)(?:了|囉)?"
    r"|(?:延期|改期|順延) *[,，]? *(?:日期|時間)?(?:另訂|未定|另行通知))"
    r"(?: *[,，]? *(?:敬請見諒|請見諒))?[。.!！]*$")
_CANCEL_ALL = re.compile(r"以上(?:所有|各項|各場)?(?:活動|場次|會議|課程)?(?:全數|全部|都|均|一律)")


_SLOT_NUMBER = r"(?:[1-9]\d?|[一二兩三四五六七八九十]{1,3})"
_SLOT_LIST = re.compile(
    rf"第 *{_SLOT_NUMBER}(?: *場? *(?:、|和|及|與|,) *第? *{_SLOT_NUMBER}){{0,19}} *場")


def _cancelled_slots(lines: list[str], events: list[CalendarEvent]) -> set[int]:
    """A final ordinal notice applies to the original rows, even when titles repeat."""
    if len(events) < 2 or len(lines) <= len(events):
        return set()
    notice = next((normalize(line) for line in reversed(lines) if line.strip()), "")
    if match := _CANCEL_NOTICE.search(notice):
        target = notice[:match.start()].rstrip(" ,").removesuffix("均").strip()
    else:
        return set()
    if re.fullmatch(r"最後 *[一1] *場", target):
        positions = {len(events)}
    elif _SLOT_LIST.fullmatch(target):
        positions = {zh_to_int(n) for n in re.findall(_SLOT_NUMBER, target)}
    else:
        return set()
    if not all(n and 1 <= n <= len(events) for n in positions):
        return set()
    # Require one dated agenda with one source row per item. Forms or an
    # intervening day change could make a relative position misleading.
    if not events[0].date or any(e.date != events[0].date or not e.start_time for e in events):
        return set()
    rows = [normalize(row) for row in lines if row.strip()]
    if rows[-len(events)-1:-1] != [normalize(e.source_text) for e in events]:
        return set()
    return positions


def _cancelled_titles(lines: list[str], events: list[CalendarEvent]) -> set[str]:
    """Only apply standalone notices to an unambiguous name or the entire preceding list."""
    if not events or len(lines) < 2 or not any(_CANCEL_NOTICE.search(s.strip()) for s in lines):
        return set()
    titles = [normalize(e.title) for e in events]
    cancelled = set()
    previous = []
    for i, raw in enumerate(lines):
        line = normalize(raw)
        match = _CANCEL_NOTICE.search(line)
        if match and previous:
            subject = line[:match.start()].strip(" ,")
            if not subject or _CANCEL_ALL.fullmatch(subject):
                # A bare cancellation after several meetings has no clear target.
                if not any(s.strip() for s in lines[i + 1:]) and (subject or len(events) == 1):
                    return set(titles)
            else:
                names = re.split(r"\s*(?:和|及|、|與)\s*", subject.removesuffix("均")) if subject not in titles else [subject]
                if all(name and titles.count(name) == 1 and any(name in s for s in previous) for name in names):
                    cancelled.update(names)
        if line:
            previous.append(line)
    return cancelled


def _check_cancelled(event: CalendarEvent) -> None:
    if (_CANCEL_OBJECT_TOPIC.fullmatch(event.title)
            or (_MAYBE_CANCELLED.search(event.title) and not _CANCEL_TOPIC.fullmatch(event.title))):
        event.ambiguous_fields.add("title")
        event.warnings.append("The text mentions a cancellation. Please check that this event takes place.")
        event_parser.finalize(event)


def _check_soon(event: CalendarEvent, text: str, now: dt.datetime) -> None:
    """"等等 10:00" is today. If that is over, the message may be from another day."""
    if (event.date == now.date() and event.start_time and event.start_time <= now.time()
            and date_parser.SOON_RE.search(normalize(text))):
        event.ambiguous_fields.add("date")
        event.warnings.append("The text says it is soon, but this time has already passed today. Please check the date.")
        event_parser.finalize(event)


def _same_event(a: CalendarEvent, b: CalendarEvent) -> bool:
    """The same event said twice: one name only has words the other lacks ("A組討論" and "B組討論" are two)."""
    if (a.start_time is None or (a.date, a.start_time) != (b.date, b.start_time)
            or (a.end_time and b.end_time and a.end_time != b.end_time)
            or (a.location and b.location and a.location != b.location)):
        return False
    names = [re.sub(r"[\W_的]+", "", normalize(e.title).lower()) for e in (a, b)]
    if min(map(len, names)) < 4:
        return names[0] == names[1] != ""
    match = difflib.SequenceMatcher(None, *names, autojunk=False)
    return match.ratio() >= 0.75 and all(op != "replace" for op, *_ in match.get_opcodes())


def _merge_repeated(drafts: list[CalendarEvent]) -> list[CalendarEvent]:
    out: list[CalendarEvent] = []
    for event in drafts:
        i = next((i for i, other in enumerate(out) if _same_event(other, event)), None)
        if i is None:
            out.append(event)
            continue
        keep, other = sorted((out[i], event), key=lambda e: len(e.title))
        keep.end_time, keep.end_date = (keep.end_time, keep.end_date) if keep.end_time else (other.end_time, other.end_date)
        keep.location = keep.location or other.location
        keep.moved_from = keep.moved_from or other.moved_from
        keep.attendees = list(dict.fromkeys(keep.attendees + other.attendees))
        keep.description = "\n".join(dict.fromkeys(filter(None, (out[i].description, event.description))))
        keep.ambiguous_fields |= other.ambiguous_fields
        keep.warnings = list(dict.fromkeys(out[i].warnings + event.warnings))
        keep.warnings.append(f"The text mentions this event twice (also as “{other.title}”); it is listed once.")
        event_parser.finalize(keep)
        out[i] = keep
    return out


def _is_metadata(line: str) -> bool:
    line = normalize(line)
    if _BUSINESS_HOURS.fullmatch(_CLOSED_DAY.sub("", line)):
        return True
    if _RECORD_TIME.match(line) and not lexicon.has_event_keyword(line):
        return True
    # "更新時間：12/30 14:00 管理會議" gives a new time; the bare label is a timestamp.
    return bool(_METADATA.match(line)) and not (line.startswith("更新時間") and lexicon.has_event_keyword(line))


def _tentative_date(event: CalendarEvent) -> None:
    """A tentative date belongs to this draft only, even under a shared agenda heading."""
    marker = _TENTATIVE.search(event.title)
    if not event.date or not marker:
        return
    title = (event.title[:marker.start()] + event.title[marker.end():]).strip().removeprefix("的").strip()
    if not title:
        return
    event.title = title
    status = marker[1] or marker[2]
    separator = "，" if event.description.startswith("可能") else "\n"
    event.description = separator.join(filter(None, (status, event.description)))
    event.ambiguous_fields.add("date")
    event.warnings.append("This date is tentative. Please confirm it.")
    event_parser.finalize(event)


def _location_choices(event: CalendarEvent) -> None:
    """Wait until the timeline has assigned any separate location line to its meeting."""
    backup = re.search(r"\( *((?:備用|雨備|備案)(?:場地|地點|會場)? *: *[^()]+)\)$", event.location)
    if backup and backup.start() > 0:
        event.location = event.location[:backup.start()].rstrip()
        event.description = "\n".join(filter(None, (event.description, backup[1])))
    places = CHOICE_SEPARATOR.split(event.location)
    if len(places) == 1 and (suffix := CHOICE_SUFFIX.search(event.location)):
        places = CHOICE_LIST.split(event.location[:suffix.start()])
    if len(places) < 2 or not all(place.strip() for place in places):
        return
    note = "候選地點：" + event.location
    event.description = "\n".join(filter(None, (event.description, note)))
    event.location = ""
    event.ambiguous_fields.add("location")
    event.warnings.append("Choose one of the proposed locations.")
    event_parser.finalize(event)


def _rollover(event: CalendarEvent, minutes: int) -> None:
    """A late meeting may finish tomorrow, including when its date came from a heading."""
    if (not event.date or not event.start_time or event.is_all_day or event.end_date
            or event.date == dt.date.max):
        return
    if event.end_time is None and 0 < minutes <= 1440:
        finish = dt.datetime.combine(event.date, event.start_time) + dt.timedelta(minutes=minutes)
        if finish.date() != event.date:
            event.end_date = finish.date()
            event.end_time = finish.time()
            event.defaulted_fields.add("end_time")


_TICKET = re.compile(r"高鐵|[台臺]鐵|車次|班次|航班|班機|客運|火車|車票|機票|\b(?:train|flight)\b", re.I)
_STOP = r"[\u3400-\u9fff]{2,10}"
_CLOCK = r"(?:[01]?\d|2[0-3]):[0-5]\d"
_ARROW = r" *(?:→|➔|➝|⇒|[-=]>|>|[-~–—]|至|到) *"
_TIME_STOP = re.compile(rf"(?<![\d:])(?P<t1>{_CLOCK}) *(?P<a>{_STOP}?){_ARROW}(?P<t2>{_CLOCK}) *(?P<b>{_STOP})")
_STOP_TIME = re.compile(rf"(?P<a>{_STOP}) *(?P<t1>{_CLOCK}){_ARROW}(?P<b>{_STOP}) *(?P<t2>{_CLOCK})(?![\d:])")


def _one_journey(line: str) -> str:
    """"18:21 台北 → 20:05 左營" on a ticket is one journey with its end, not two events."""
    if not _TICKET.search(line):
        return line
    clean = normalize(line)
    for pattern in (_TIME_STOP, _STOP_TIME):
        changed, count = pattern.subn(r"\g<t1>-\g<t2> \g<a>→\g<b>", clean)
        if count == 1:
            return changed
    return line


def parse_capture(text: str, now: dt.datetime, duration_minutes: int = 60,
                  warnings: list[str] | None = None, skipped: list[str] | None = None) -> list[CalendarEvent]:
    """Read a selection before the controller applies its settings and validates the drafts.

    An unattached boundary is a selection warning even when there are no events to carry it.
    Raw timeline users can still inspect the original unmatched candidates.
    ``skipped`` receives the titles that were not taken for events.
    """
    notices = []
    lines = []
    mail_notes: list[str] = []
    messages = _message_lines(text[:config.MAX_SELECTION_CHARS], now, mail_notes)
    followups: set[str] = set()
    changes: dict[str, tuple[str, bool]] = {}
    for line in _chat_lines(messages, now, followups, changes):
        if _is_metadata(line):
            continue
        if timeline_parser.is_end_marker(line):
            notices.append("An end marker without a time was skipped.")
        else:
            lines.append(_one_journey(line))

    drafts, left_out = [], []
    # Separate venue-only replies before resolving an independent time change.
    # Only commit an update if one appointment remains and was mentioned first.
    if changes and next((line for line in lines if line.strip()), "") in changes:
        changes.clear()
    base = [line for line in lines if line not in changes] if changes else lines
    found = timeline_parser.parse_events("\n".join(base), now)
    if changes:
        if len(found) != 1 or not (found[0].date or found[0].start_time):
            found = timeline_parser.parse_events("\n".join(lines), now)
        else:
            event = found[0]
            for line in lines:
                if line not in changes:
                    continue
                venue, proposed = changes[line]
                if not proposed:
                    event.location = venue
                event.description = "\n".join(filter(None, (event.description, line)))
            followups.add(event.location)
    if mail_notes and len(found) == 1:
        found[0].description = "\n".join(filter(None, (found[0].description, *mail_notes)))
    cancelled = _cancelled_titles(lines, found)
    skipped_slots = _cancelled_slots(lines, found)
    for index, event in enumerate(found, 1):
        if index in skipped_slots or (cancelled and normalize(event.title) in cancelled):
            left_out.append(event.title)
            continue
        _separate_status(event)
        # A matched boundary has already been absorbed by its start.
        if timeline_parser.is_end_marker(event.title):
            at = event.start_time.strftime(" at %H:%M") if event.start_time else ""
            notices.append(f"End marker{at} has no matching start. No event was added for it.")
        elif not _actionable(event, now.date(), len(found) == 1):
            if event.title:
                left_out.append(event.title)
        else:
            # A venue sent as its own chat message may still belong to a different
            # conversation. A normal labelled location in a meeting form is explicit.
            if (len(found) == 1 and event.location in followups
                    and "location" not in event.ambiguous_fields):
                event.ambiguous_fields.add("location")
                event.warnings.append("The location was sent separately. Please check it.")
                event_parser.finalize(event)
            _check_cancelled(event)
            _tentative_date(event)
            _location_choices(event)
            _check_soon(event, text, now)
            drafts.append(event)
    drafts = _merge_repeated(drafts)
    for event in drafts:
        _rollover(event, duration_minutes)

    if skipped is not None:
        skipped.extend(left_out)
    if left_out and drafts:
        drafts[0].warnings.append("Not taken for an event: " + "; ".join(f"“{title}”" for title in left_out[:3])
                                  + (f" and {len(left_out) - 3} more" if len(left_out) > 3 else ""))
    if notices:
        if warnings is not None:
            warnings.extend(notices)
        if drafts:
            drafts[0].warnings.extend(notices)
        else:
            log.warning("Selection contains unmatched end markers only.")
    return drafts
