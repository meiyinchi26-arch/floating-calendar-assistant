"""Shared dictionaries for the rule-based parsers (Traditional Chinese + English)."""
from __future__ import annotations

import re

# --- event keywords ------------------------------------------------------------
EVENT_KEYWORDS_ZH = (
    "開會", "會議", "會面", "面談", "面試", "約會", "聚餐", "午餐", "晚餐", "早餐", "吃飯", "用餐",
    "聚會", "課程", "上課", "演講", "研討會", "講座", "座談", "說明會", "工作坊", "簡報", "報告",
    "繳交", "截止", "看診", "回診", "門診", "檢查", "考試", "生日", "派對", "旅行", "出差", "拜訪",
    "討論", "訓練", "培訓", "活動", "電話", "通話", "視訊", "交件", "見面", "碰面", "集合", "典禮",
    "出發", "抵達", "發車", "接送", "出車", "報到", "婚禮", "彩排", "驗收", "審查", "評審", "看牙", "航班", "班機", "會談", "例會", "訪談",
)
_EN_KEYWORD_PATTERNS = (
    r"meet(?:ing|ings|s)?", r"calls?", r"lunch(?:es)?", r"dinners?", r"breakfasts?", r"brunch",
    r"interviews?", r"appointments?", r"class(?:es)?", r"lectures?", r"seminars?", r"workshops?",
    r"conferences?", r"presentations?", r"reviews?", r"deadlines?", r"submit", r"submission",
    r"parties", r"party", r"birthdays?", r"trips?", r"flights?", r"visits?", r"training", r"demos?",
    r"stand-?ups?", r"sync", r"discuss(?:ion)?", r"exams?", r"tests?", r"dentist", r"doctor",
    r"check-?ups?", r"webinars?", r"sessions?", r"ceremony", r"wedding", r"rehearsals?",
    r"briefings?", r"kick-?offs?", r"gathering", r"concert", r"hangout", r"reunion",
)
EN_KEYWORD_RE = re.compile(r"\b(?:%s)\b" % "|".join(_EN_KEYWORD_PATTERNS), re.I)


def has_event_keyword(text: str) -> bool:
    """True if the text contains a common event word in either language."""
    return any(k in text for k in EVENT_KEYWORDS_ZH) or bool(EN_KEYWORD_RE.search(text))


# A status at the end of a subject differs from a meeting about a cancellation policy.
CANCELLED_EN_RE = re.compile(
    r"\b(?:(?:has|have|had)\s+been\s+|(?:is|was|were|are)\s+)?"
    r"(?:cancelled|canceled|called\s+off|postponed\s+(?:indefinitely|until\s+further\s+notice))[.! ]*$", re.I)


# --- title cleanup ---------------------------------------------------------------
FILLER_LEADING_ZH = (
    "請記得", "記得", "提醒我", "提醒", "麻煩", "請", "幫我", "我們要", "我要", "我們", "大家",
    "預計", "準備", "需要", "要", "得", "將", "關於", "有關", "表定",
)
FILLER_TRAILING_ZH = ("表定", "的", "在", "於", "和", "跟", "與", "及", "並", "了", "喔", "哦", "吧", "囉", "啦", "唷")
FILLER_LEADING_EN_RE = re.compile(
    r"^(?:please\s+|remind\s+me\s+to\s+|reminder\s*:?\s*|don'?t\s+forget\s+to\s+|let'?s\s+|lets\s+|"
    r"we(?:'ll|\s+will)\s+|i\s+have\s+an?\s+|we\s+have\s+an?\s+|there\s+is\s+an?\s+|there'?s\s+an?\s+|"
    r"schedule\s+an?\s+|i\s+have\s+|we\s+have\s+)", re.I)
CONNECTOR_LEADING_EN_RE = re.compile(r"^(?:on|at|by|from|until|till|to|and|then|also|of)\s+", re.I)
CONNECTOR_TRAILING_EN_RE = re.compile(r"\s+(?:on|at|by|from|until|till|to|and|in|for|of|the|a|an|with)$", re.I)
STOPWORDS_EN = frozenset(
    "the a an and or at on in to for with of by from please thanks thank you hi hello ok okay".split())
STOPWORDS_ZH = frozenset(("謝謝", "你好", "好的", "麻煩了", "了", "喔", "好"))
PURPOSE_SPLIT_EN_RE = re.compile(
    r"\s+to\s+(?=(?:discuss|review|talk|finali[sz]e|plan|prepare|present|brainstorm|catch|sync|"
    r"celebrate|work|decide|confirm|check|finish|sign|handle|cover|go\s+over|kick|learn|update|share|"
    r"demo|explain|resolve|negotiate)\b)", re.I)
LABEL_RE = re.compile(
    r"(?:(?:會議|視訊|線上)?(?:連結|連接|網址|鏈接)|[\u3400-\u9fff]{0,4}?(?:日期|時間|時段|地點|地址|主題|議題|名稱)|事項|備註|說明|"
    r"(?:meeting\s+|video\s+)?(?:link|url)|join|(?:(?:meeting|start|end)\s+)?(?:date|time)|"
    r"when|where|location|venue|subject|topic|agenda|title|what|notes?)\s*[:：]", re.I)
# "…會議時間為" / "…meeting time is" left dangling after the date and time were removed.
TRAILING_PHRASE_RE = re.compile(
    r"(?:的)?(?:時間|日期|地點|地址)(?:為|是|在)?\s*$|"
    r"\s+(?:is\s+)?(?:scheduled\s+(?:for|on|at)|will\s+be\s+held(?:\s+(?:on|at))?|(?:time|date)\s+is)\s*$", re.I)

# --- location --------------------------------------------------------------------
PLACE_SUFFIXES_ZH = (
    "站", "館", "樓", "廳", "室", "院", "校", "路", "街", "巷", "弄", "號", "中心", "公司", "司", "餐廳",
    "咖啡", "學", "局", "所", "部", "園", "場", "店", "家", "廈", "基地", "大廈", "機場", "港", "寺",
    "廟", "教堂", "飯店", "酒店", "旅館", "商場", "百貨", "夜市", "市場", "工廠", "銀行", "郵局", "廠",
    "處", "署", "門口", "大廳", "樓下", "樓上", "會議室", "辦公室", "教室", "區", "市", "縣", "鄉", "鎮",
)
PLACE_NAMES_ZH = (
    "台北", "臺北", "新北", "桃園", "新竹", "台中", "臺中", "台南", "臺南", "高雄", "基隆", "嘉義", "彰化",
    "花蓮", "台東", "臺東", "宜蘭", "屏東", "苗栗", "南投", "雲林", "澎湖", "金門", "馬祖", "台灣", "臺灣",
    "日本", "東京", "大阪", "京都", "香港", "上海", "北京", "新加坡", "美國", "紐約", "舊金山", "台大",
    "臺大", "清大", "交大", "成大", "南科", "沙崙",
)
ZH_LOCATION_STOP_TOKENS = EVENT_KEYWORDS_ZH + (
    "跟", "與", "舉行", "舉辦", "進行", "召開", "參加", "出席", "報到", "拜訪", "練習",
)
# Place words that begin with / contain an event keyword (e.g. 會議室 contains 會議).
ZH_PLACE_COMPOUNDS = ("會議室", "會議廳", "報告廳", "演講廳", "活動中心", "活動室", "討論室", "討論區",
                      "訓練中心", "培訓中心", "檢查室", "看診室", "面試室", "課程中心")
PLACE_NOUNS_EN = frozenset(
    "office cafe café coffee restaurant hotel station room building hall center centre library school "
    "university college hospital clinic airport park mall store shop home campus lab laboratory studio "
    "theater theatre bar pub gym museum market plaza tower square street road avenue floor lobby venue "
    "headquarters hq downtown bank church stadium garden".split())
EN_LOCATION_STOP_WORDS = frozenset(
    "to for with and on by at in about from then so because when after before where who which that if "
    "regarding re via as while during".split())
EN_LOCATION_BLOCKED_FIRST = frozenset(
    "least once first last all time advance person general total case order fact particular".split())
MONTH_WEEKDAY_NAMES_EN = frozenset(
    "january february march april may june july august september october november december "
    "monday tuesday wednesday thursday friday saturday sunday".split())

# --- other ---------------------------------------------------------------------------
ALL_DAY_RE = re.compile(r"一整天|整天|全天|終日|\ball[- ]day(?:\s+long)?\b|\bwhole[- ]day\b", re.I)
RECURRING_RE = re.compile(
    r"每(?:天|日|週|星期|禮拜|月|年)|\bevery\s+(?:day|week|month|year|monday|tuesday|wednesday|thursday|"
    r"friday|saturday|sunday)\b|\b(?:daily|weekly|monthly|yearly)\b", re.I)
