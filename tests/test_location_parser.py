import pytest

from core.services.location_parser import find_location


@pytest.mark.parametrize("text,expected", [
    ("在台南高鐵站開會", "台南高鐵站"),
    ("在公司附近的餐廳聚餐", "公司附近的餐廳"),
    ("在家吃飯", "家"),
    ("於會議室討論", "會議室"),
    ("在台北開會", "台北"),
    ("在台北101集合", "台北101"),
    ("地點:台北車站", "台北車站"),
    ("地址:台南市東區大學路1號", "台南市東區大學路1號"),
    ("地點:台北101  主題:專案會議", "台北101"),
    ("at Taipei Main Station to discuss the plan", "Taipei Main Station"),
    ("meet at Starbucks", "Starbucks"),
    ("near Taipei Main Station", "Taipei Main Station"),
    ("meeting in the conference room", "conference room"),
    ("lunch at Din Tai Fung with Amy", "Din Tai Fung"),
    ("Location: Room 301, Building A", "Room 301, Building A"),
    ("venue: NTU Hall; bring laptop", "NTU Hall"),
    # destinations: 到 / 前往 / 抵達 / 去 / 往 / 至
    ("公務車出發到正生公園地下停車場", "正生公園地下停車場"),
    ("到機場接客人", "機場"),
    ("前往台北車站集合", "台北車站"),
    ("抵達高鐵台南站", "高鐵台南站"),
    ("去公司開會", "公司"),
    ("從台北出發到高雄開會", "高雄"),
    ("在台北車站接人", "台北車站"),
    ("在信義區開會", "信義區"),
    ("到時候在公司集合", "公司"),       # 在 is a stronger signal than 到
])
def test_locations_are_extracted(text, expected):
    assert find_location(text).location == expected


@pytest.mark.parametrize("text", [
    "我在想要不要去", "正在開會", "在 開會", "在開會", "at least 3 people", "in the morning", "in January",
    "meeting with the team", "", "in advance",
    "報到時間", "到時候再說", "回去開會", "我想去想去", "到場", "至少三人", "等到明天", "過去的事", "往來頻繁",
])
def test_unreliable_locations_are_left_empty(text):
    match = find_location(text)
    assert match.location == "" and match.span is None


def test_span_includes_keyword_so_it_can_be_removed_from_title():
    text = "在台南高鐵站開會"
    match = find_location(text)
    assert text[match.span[0]:match.span[1]] == "在台南高鐵站"
    text = "lunch at Din Tai Fung with Amy"
    match = find_location(text)
    assert text[match.span[0]:match.span[1]] == "at Din Tai Fung"


@pytest.mark.parametrize("text,expected", [
    ("會議地點更正為「正生會議室」 (台南市政府旁，正生公園地下停車場裡)", "正生會議室"),
    ("會議日期與時間為 115 年地點為台南市政府交通局; 主持人為王銘德局長", "台南市政府交通局"),
    ("地點改為台南市政府", "台南市政府"),
    ("地點是 B1 停車場", "B1 停車場"),
])
def test_label_variants_for_location(text, expected):
    assert find_location(text).location == expected
