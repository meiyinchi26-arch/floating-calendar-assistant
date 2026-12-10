"""Texts copied from event pages: the name on the first line, then the dates, the hours and the place on lines of their own."""
import datetime as dt

import pytest

from core.services.timeline_parser import parse_events

NOW = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
D, T = dt.date, dt.time

PET_SHOW = "2026 展昭高雄寵物用品展-獨霸場\n\n2026/12/11(五) - 2026/12/14(一)\n10:00AM ~ 6:00PM\n高雄展覽館\n "
LIGHTS = ("LOOK! KEELUNG｜基隆不打羊！17 公尺聖誕樹光影展\n\n收藏\n2026/11/24 (二) ~ 2027/2/28 (日)\n"
          "海洋廣場、富狗橋至銀蛇橋沿線田寮河兩岸\n基隆市仁愛區新店里忠一路3-2號\n基隆")


def one(text):
    events = parse_events(text, NOW)
    assert len(events) == 1, [(e.title, e.start_time) for e in events]
    return events[0]


def test_a_year_in_the_name_is_not_a_time_and_the_venue_line_is_the_place():
    event = one(PET_SHOW)
    assert event.title == "2026 展昭高雄寵物用品展-獨霸場"
    assert (event.date, event.end_date, event.is_all_day) == (D(2026, 12, 11), D(2026, 12, 14), True)
    assert event.location == "高雄展覽館"
    assert event.description == "10:00AM ~ 6:00PM"        # the daily hours are kept
    assert "date" in event.ambiguous_fields                 # "every day 10-18" is checked by the user


def test_the_whole_first_line_is_the_name_and_an_address_is_the_place():
    event = one(LIGHTS)
    assert event.title == "LOOK! KEELUNG｜基隆不打羊！17 公尺聖誕樹光影展"     # as written, not cut at "!"
    assert (event.date, event.end_date, event.is_all_day) == (D(2026, 11, 24), D(2027, 2, 28), True)
    assert event.location == "基隆市仁愛區新店里忠一路3-2號"                    # the address, for the map
    assert "海洋廣場" in event.description and "基隆" in event.description    # nothing is lost
    assert not event.warnings


@pytest.mark.parametrize("text, start", [
    ("2030 聚餐", T(20, 30)),           # on the five minutes: a time
    ("時間 2026", T(20, 26)),           # after a time word: a time
    ("0900 開會", T(9)),
])
def test_four_digit_times_still_read(text, start):
    assert one(text).start_time == start


def test_a_year_like_number_is_not_a_time():
    assert one("2027 Chosen Festival").start_time is None


def test_a_first_line_is_not_the_name_when_a_later_line_says_what_happens():
    event = one("提醒一下大家\n明天下午三點開會")
    assert event.title == "開會" and event.start_time == T(15)


def test_a_first_line_with_the_date_is_read_as_before():
    event = one("明天下午三點開會\n高雄展覽館")
    assert (event.title, event.location) == ("開會", "高雄展覽館")


@pytest.mark.parametrize("line, place", [
    ("台北市信義區市府路45號", True), ("新北市板橋區中山路一段161號3樓", True), ("台北車站", True), ("基隆", True),
    ("收藏", False), ("17 公尺聖誕樹光影展", False), ("明天開會", False), ("海洋廣場、富狗橋至銀蛇橋沿線田寮河兩岸", False),
])
def test_lines_that_are_places(line, place):
    from core.services.location_parser import place_line
    assert bool(place_line(line)) == place
