"""Rule-based event title (and description) extraction from the text left after date/time/location."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from core.services import lexicon
from core.services.reschedule import clean_name
from core.services.text_preprocessor import tidy

TITLE_MAX = 50
_CLAUSE_SPLIT = re.compile(r"[,，。;；!！?？\n]+")
_EDGE_PUNCT = " \t-–—:：、·•*[]{}「」『』\"'“”‘’()"
_HAS_CJK = re.compile(r"[\u3400-\u9fff]")


@dataclass
class TitleResult:
    title: str = ""
    description: str = ""
    reliable: bool = False  # True when an event keyword was found


def _strip_zh_edges(s: str) -> str:
    changed = True
    while changed and s:
        changed = False
        for word in lexicon.FILLER_LEADING_ZH:
            if s.startswith(word) and len(s) > len(word):
                s, changed = s[len(word):], True
        for word in lexicon.FILLER_TRAILING_ZH:
            if s.endswith(word) and len(s) > len(word):
                s, changed = s[:-len(word)], True
    return s


def clean_clause(clause: str) -> str:
    """Remove labels, fillers, connectors and edge punctuation from one clause."""
    s = tidy(lexicon.LABEL_RE.sub(" ", clause))
    s = re.sub(r"^(?:大家好|各位好|各位早安|同事們好|嗨|哈囉|早安|午安)[~、: ]+", "", s)
    s = re.sub(r"\(\s*\)|\[\s*\]|【\s*】|〔\s*〕", "", s)
    s = re.sub(r"^\s*這[個場](?!月|禮拜|星期|[週周])\s*(?=\S{2})", "", s)
    s = re.sub(r"(?<=[\u3400-\u9fff])\s*(?:link|連結)\s*$", "", s, flags=re.I)      # where a link was meant to be
    previous = None
    while s and s != previous:
        previous = s
        # Preserve a balanced qualifier at the end of a name, but keep stripping
        # outer punctuation around an entire clause.
        trimmed = s.strip(_EDGE_PUNCT.replace(")", ""))
        if trimmed.endswith(")") and trimmed.count("(") == trimmed.count(")"):
            s = trimmed
        else:
            s = s.strip(_EDGE_PUNCT)
        s = lexicon.FILLER_LEADING_EN_RE.sub("", s)
        s = lexicon.CONNECTOR_LEADING_EN_RE.sub("", s)
        s = lexicon.TRAILING_PHRASE_RE.sub("", s)
        s = lexicon.CONNECTOR_TRAILING_EN_RE.sub("", s)
        s = _strip_zh_edges(s)
    return tidy(s).rstrip(".")


def _capitalize(s: str) -> str:
    if re.match(r"^[a-z]+\d", s):  # identifiers keep their original case
        return s
    return s[:1].upper() + s[1:] if s[:1].isalpha() and s[:1].islower() else s


def _truncate(s: str) -> str:
    if len(s) <= TITLE_MAX:
        return s
    cut = s[:TITLE_MAX - 1]
    if not _HAS_CJK.search(cut) and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…"


def headline_title(line: str) -> str:
    """A name line kept as written ("LOOK! KEELUNG｜基隆不打羊！17 公尺聖誕樹光影展"): only edges trimmed, long ones cut."""
    return _truncate(clean_name(tidy(line).strip(" \t-–—:：、·•*"), notice=True))


def _reliable_guess(s: str) -> bool:
    """A keyword-less title is accepted only if it is short and not just filler."""
    if not 2 <= len(s) <= 40 or not re.search(r"\w", s):
        return False
    if s in lexicon.STOPWORDS_ZH:
        return False
    words = re.findall(r"[A-Za-z']+", s)
    if words and not _HAS_CJK.search(s) and all(w.lower() in lexicon.STOPWORDS_EN for w in words):
        return False
    return True


def _meaningful(s: str) -> bool:
    """False for leftovers such as a lone connector (跟) or filler words."""
    if len(s) < 2 or not re.search(r"\w", s) or s in lexicon.STOPWORDS_ZH:
        return False
    words = re.findall(r"[A-Za-z']+", s)
    return not (words and not _HAS_CJK.search(s) and all(w.lower() in lexicon.STOPWORDS_EN for w in words))


# "【管理會議通知】會議日期:…": the name of a notice stands in brackets at the start of a line.
_BRACKETED = re.compile(r"^[ \t]*[【〔〖\[](?P<name>[^【】〔〕〖〗\[\]\n]+)[】〕〗\]](?P<rest>[^\n]*)", re.M)
_NOTICE_WORD = re.compile(r"(?:通知[單書]?|公告|通告|邀請函?|提醒)$")


# "誠摯邀請您出席『2026 感謝有你聯合尾牙』！": the invitation says what the event is called.
_INVITED_TO = re.compile(
    r"(?:邀請?|歡迎|敬請|誠摯|期待|請)[^\n『「《〈【“\"。!?！？]{0,20}(?:出席|參加|參與|蒞臨|共襄盛舉)[^\n『「《〈【“\"。!?！？]{0,12}"
    r"(?:『(?P<a>[^』\n]{2,80})』|「(?P<b>[^」\n]{2,80})」|《(?P<c>[^》\n]{2,80})》|〈(?P<d>[^〉\n]{2,80})〉"
    r"|【(?P<e>[^】\n]{2,80})】|“(?P<f>[^”\n]{2,80})”|\"(?P<g>[^\"\n]{2,80})\")")


def invited_title(text: str) -> str:
    """The quoted name in an invitation, as written; "" when there is none or it could be one of several."""
    names = {next(filter(None, m.groups())).strip() for m in _INVITED_TO.finditer(text)}
    return _truncate(names.pop()) if len(names) == 1 else ""


def _is_only_a_keyword(s: str) -> bool:
    return s in lexicon.EVENT_KEYWORDS_ZH or bool(lexicon.EN_KEYWORD_RE.fullmatch(s))


def extract_bracket_title(remaining: str) -> Optional[TitleResult]:
    """The event named in brackets, without the brackets and "通知"; everything else goes to the description.

    None when the brackets do not name the event: a tag ("【重要】明天開會") or part of a longer name
    ("【高雄講座】AI 時代的投資理財"). A bare "【會議通知】" is the title only if the text has no better one.
    """
    m = _BRACKETED.search(remaining)
    if not m:
        return None
    written = clean_clause(m["name"])
    name = clean_name(clean_clause(_NOTICE_WORD.sub("", written)), notice=True)
    if name.endswith("開會") and lexicon.has_event_keyword(name[:-2]):       # "管理會議開會通知"
        name = clean_clause(name[:-2])
    if not lexicon.has_event_keyword(name):
        return None
    after = m["rest"].lstrip(_EDGE_PUNCT + ",，")
    if name == written and after and not lexicon.LABEL_RE.match(after):
        return None
    rest = extract_title(remaining[:m.start()] + " " * (m.end("name") + 1 - m.start()) + remaining[m.end("name") + 1:])
    if _is_only_a_keyword(name) and rest.title:
        return rest if rest.reliable else None
    return TitleResult(_truncate(_capitalize(name)), "; ".join(p for p in (rest.title, rest.description) if p)[:500], True)


def extract_title(remaining: str) -> TitleResult:
    """Choose a title (and description) from the text left after removing dates/times/locations."""
    clauses = [c for c in (clean_clause(c) for c in _CLAUSE_SPLIT.split(remaining)) if c]
    if not clauses:
        return TitleResult()
    index = next((i for i, c in enumerate(clauses) if lexicon.has_event_keyword(c)), 0)
    title_clause = clauses[index]
    extras = [c for i, c in enumerate(clauses) if i != index and _meaningful(c)]

    split = lexicon.PURPOSE_SPLIT_EN_RE.search(title_clause)
    if split and split.start() > 0:  # "meet with WSP to discuss X" -> title / description
        extras.insert(0, title_clause[split.end():])
        title_clause = title_clause[:split.start()]
    title_clause = clean_name(clean_clause(title_clause))
    title_clause = re.sub(r"^召開(?=.{1,30}(?:會議|例會|座談會|說明會))", "", title_clause)

    reliable = lexicon.has_event_keyword(title_clause)
    if not reliable and not _reliable_guess(title_clause):
        return TitleResult("", "; ".join(_capitalize(e) for e in extras if e) or _capitalize(title_clause))
    title = _truncate(_capitalize(title_clause))
    if title.endswith("…"):
        extras.insert(0, title_clause)
    description = "; ".join(_capitalize(clean_clause(e)) for e in extras if clean_clause(e))[:500]
    return TitleResult(title, description, reliable)
