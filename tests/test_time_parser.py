import datetime as dt

import pytest

from core.services.time_parser import default_end_time, find_time, format_time, parse_time

T = dt.time


@pytest.mark.parametrize("text,start,end", [
    # Traditional Chinese
    ("上午十點", T(10), None), ("下午三點", T(15), None), ("晚上八點", T(20), None),
    ("下午3點30分", T(15, 30), None), ("下午三點半", T(15, 30), None), ("15:30", T(15, 30), None),
    ("中午12點", T(12), None), ("中午一點", T(13), None), ("凌晨兩點", T(2), None),
    ("早上9點15分", T(9, 15), None), ("下午三點一刻", T(15, 15), None),
    ("下午兩點到四點", T(14), T(16)), ("上午十點到十二點", T(10), T(12)),
    ("下午3點30分到5點", T(15, 30), T(17)), ("晚上八點至十點", T(20), T(22)),
    ("上午十一點到一點", T(11), T(13)), ("14:00-15:30", T(14), T(15, 30)),
    # English
    ("3 PM", T(15), None), ("10:30 AM", T(10, 30), None), ("3 p.m.", T(15), None), ("2:30pm", T(14, 30), None),
    ("at noon", T(12), None), ("12 PM", T(12), None), ("12 AM", T(0), None), ("8 o'clock in the evening", T(20), None),
    ("From 2 PM to 4 PM", T(14), T(16)), ("3pm-4pm", T(15), T(16)), ("9-11am", T(9), T(11)),
    ("11-1pm", T(11), T(13)), ("2 to 4 PM", T(14), T(16)), ("14:00 until 15:30", T(14), T(15, 30)),
    ("tomorrow morning at 9", T(9), None),
    # approximate wording around the time
    ("抓9:15~9:20左右", T(9, 15), T(9, 20)), ("約下午三點前後", T(15), None), ("大約十點左右", T(10), None),
])
def test_times_convert_to_24_hour(text, start, end):
    match = find_time(text)
    assert (match.start, match.end) == (start, end)


@pytest.mark.parametrize("text,start", [
    ("3點", T(15)), ("九點", T(9)), ("at 3", T(15)), ("3:30", T(15, 30)), ("十二點", T(12)),
])
def test_missing_am_pm_is_guessed_but_flagged(text, start):
    match = find_time(text)
    assert match.start == start and match.ambiguous
    assert any("no clear AM/PM" in w for w in match.warnings)


@pytest.mark.parametrize("text,start", [("9:30", T(9, 30)), ("19:00", T(19)), ("12:30", T(12, 30)), ("00:15", T(0, 15))])
def test_colon_times_read_as_24_hour_clock(text, start):
    match = find_time(text)
    assert match.start == start and not match.ambiguous


def test_range_infers_missing_half_of_day():
    match = find_time("三點到四點")
    assert (match.start, match.end) == (T(15), T(16)) and match.ambiguous
    match = find_time("六點到八點")
    assert (match.start, match.end) == (T(18), T(20))


def test_midnight_is_flagged():
    for text in ("midnight", "晚上12點", "12 AM"):
        match = find_time(text)
        assert match.start == T(0) and match.ambiguous
        assert any("start of the day" in w for w in match.warnings)


def test_period_hint_resolves_bare_hours_without_flag():
    match = find_time("八點", default_period="night")
    assert match.start == T(20) and not match.ambiguous
    assert find_time("at 8", default_period="night").start == T(20)


def test_missing_time_is_never_assumed():
    for text in ("明天開會", "meeting with the team", "中午吃飯", "tomorrow", ""):
        match = find_time(text)
        assert match.start is None and match.end is None and match.spans == []


def test_not_a_time():
    for text in ("10 to 12 people", "第3點", "有一點累", "一點點", "3 Main Street"):
        assert find_time(text).start is None, text


def test_second_time_expression_warns():
    match = find_time("3 PM, then dinner at 7 PM")
    assert match.start == T(15) and any("More than one time" in w for w in match.warnings)


def test_span_covers_prefix_words():
    text = "meet at 3 PM please"
    (start, end), = find_time(text).spans
    assert text[start:end] == "at 3 PM"


def test_helpers():
    assert parse_time("15:00") == T(15) and parse_time("24:00") is None and parse_time("3 PM") is None
    assert format_time(T(9, 5)) == "09:05" and format_time(None) == ""
    assert default_end_time(T(15), 60) == T(16) and default_end_time(T(23, 30), 60) is None


def test_approximate_words_are_part_of_the_time_span():
    text = "抓9:15~9:20左右公務車出發"
    (start, end), = find_time(text).spans
    assert text[start:end] == "抓9:15~9:20左右"


@pytest.mark.parametrize("text,start,end,ambiguous", [
    ("06:00", T(6), None, False), ("at 03:30", T(3, 30), None, False), ("從 05:15 開始", T(5, 15), None, False),
    ("06:00-07:30", T(6), T(7, 30), False), ("01:00 到 03:00", T(1), T(3), False), ("06:00-18:00", T(6), T(18), False),
    # AM/PM or a period word still decides
    ("下午 03:30", T(15, 30), None, False), ("下午 01:00-03:00", T(13), T(15), False),
    ("01:00-03:00 PM", T(13), T(15), False), ("03:30 pm", T(15, 30), None, False), ("09:00-5:00", T(9), T(17), True),
    # no leading zero: still the business-hours guess, flagged
    ("3:30", T(15, 30), None, True), ("6:00", T(18), None, True),
])
def test_leading_zero_means_24_hour_clock(text, start, end, ambiguous):
    found = find_time(text)
    assert (found.start, found.end, found.ambiguous) == (start, end, ambiguous)


def test_leading_zero_follows_tonight():
    assert find_time("08:00", "night").start == T(20)
