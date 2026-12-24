"""Previously published blind failures are now strict per-case regressions."""
import datetime as dt

import pytest

from core.services.capture_parser import parse_capture
from core.services.event_validator import apply_defaults
from core.services.location_parser import find_location
from tests.test_parser_tw import DATA, evaluate


@pytest.mark.parametrize("case_id", [f"TW{i:03}" for i in range(78, 85)])
def test_published_room_case(case_id):
    row, = (case for case in DATA["cases"] if case["id"] == case_id)
    assert not row["ambiguity"] and row["event_count"] == 1
    assert evaluate(row) == {}


@pytest.mark.parametrize("field,expected,remaining", [
    ("地點:0115,時間:13:10", "0115", ",時間:13:10"),
    ("會議地點：南棟， 日期：12/27", "南棟", "， 日期：12/27"),
    ("場地:圖書館, B1,議題:採購", "圖書館, B1", ",議題:採購"),
    ("地址:24 River Road, Taipei, Time: 15:15", "24 River Road, Taipei", ", Time: 15:15"),
    ("Where: Tower B, Room 07,備註：請帶證件", "Tower B, Room 07", ",備註：請帶證件"),
    ("Venue: Studio C, Level 2,When: tomorrow", "Studio C, Level 2", ",When: tomorrow"),
    ("地點:行政大樓, 東棟", "行政大樓, 東棟", ""),
    ("Location: The Clock, Time Square", "The Clock, Time Square", ""),
    ("地點:「南館, 展示廳」,會議時間:15:00", "南館, 展示廳", ",會議時間:15:00"),
    ("Location：南棟，Meeting time：09:15", "南棟", "，Meeting time：09:15"),
    ('場地:「A, Time: Lab」,日期:12/03', "A, Time: Lab", ",日期:12/03"),
    ("地點:市府大樓,      ", "市府大樓", ",      "),
])
def test_delimiter_does_not_consume_the_next_field(field, expected, remaining):
    match = find_location(field)
    assert match.location == expected
    assert match.span is not None and field[match.span[1]:] == remaining


@pytest.mark.parametrize("text,title,room,start,end", [
    ("明天 事務會議，地點：1430，時間：1530", "事務會議", "1430", dt.time(15, 30), dt.time(16, 30)),
    ("12/30 稽核會議，場地： 0830，時段：0930-1100", "稽核會議", "0830", dt.time(9, 30), dt.time(11)),
    ("Tomorrow Safety meeting, Location: 1215, Meeting time:1530", "Safety meeting", "1215",
     dt.time(15, 30), dt.time(16, 30)),
    ("明天 09:30 期末會議，地點： 1430", "期末會議", "1430", dt.time(9, 30), dt.time(10, 30)),
])
def test_room_and_hhmm_fields_stay_separate(now, text, title, room, start, end):
    event, = parse_capture(text, now, 60)
    apply_defaults(event, 60, 10)
    assert (event.title, event.location, event.start_time, event.end_time) == (title, room, start, end)
    assert not event.warnings


@pytest.mark.parametrize("text,title,location", [
    ("12/30 地點：市府大樓，例會 10:00", "例會", "市府大樓"),
    ("12/30 地點：市府大樓, 東棟, 進度會議 10:00", "進度會議", "市府大樓, 東棟"),
    ("明天 排練，地點：市立劇院，請準時到場 10:00", "排練", "市立劇院"),
    ("12/30 季度報告，地點：學生活動中心，三樓演講廳，請勿飲食，時間：10:00", "季度報告", "學生活動中心,三樓演講廳"),
    ("12/30 地點：市府大樓, 會議室 205, 時間：10:00，標案討論", "標案討論", "市府大樓, 會議室 205"),
])
def test_venue_detail_vs_separate_clause(now, text, title, location):
    event, = parse_capture(text, now, 60)
    assert (event.title, event.location, event.start_time) == (title, location, dt.time(10))
