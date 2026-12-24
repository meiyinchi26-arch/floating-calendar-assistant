"""Messages as colleagues write them: remarks around the facts, and several events in one sentence."""
import datetime as dt

import pytest

from core.services.capture_parser import parse_capture

D, T = dt.date, dt.time


def test_a_moved_meeting_with_remarks(now):
    event, = parse_capture("關於下週的管理會議，時間調整為 12/29 (二) 下午2點開實體會議哦、地點在 62406，我會再發 mail 開會通知\n"
                           "　原定1/2週五遇元旦放假)", now)
    assert (event.title, event.location) == ("管理會議", "62406")
    assert (event.date, event.start_time, event.moved_from) == (D(2026, 12, 29), T(14), (D(2027, 1, 2), None))
    assert not event.ambiguous_fields and not event.warnings


def test_next_week_alone_is_not_the_old_day(now):
    event, = parse_capture("下週的管理會議，時間調整為 12/29 14:00", now)
    assert (event.title, event.moved_from) == ("管理會議", None)


@pytest.mark.parametrize("text", ["管理會議 12/29 14:00 (原定1/2)", "管理會議時間調整為12/29 14:00，原定1/2 10:00"])
def test_the_old_time_in_an_aside(now, text):
    event, = parse_capture(text, now)
    assert (event.title, event.date, event.start_time) == ("管理會議", D(2026, 12, 29), T(14))
    assert event.moved_from[0] == D(2027, 1, 2)


def test_only_the_original_time_is_the_time(now):
    event, = parse_capture("管理會議原定12/29 14:00", now)
    assert (event.date, event.start_time, event.moved_from) == (D(2026, 12, 29), T(14), None)


@pytest.mark.parametrize("tail", ["，我會再發通知", "，屆時見", "、大家記得帶筆電", "，如有問題請來電", "，謝謝"])
def test_a_place_ends_where_a_new_sentence_begins(now, tail):
    event, = parse_capture(f"12/29 14:00 管理會議，地點在 62406{tail}", now)
    assert event.location == "62406"


def test_commas_inside_an_address_stay(now):
    event, = parse_capture("12/29 14:00 管理會議，地點：台北市重慶南路一段122號，3樓會議室", now)
    assert event.location == "台北市重慶南路一段122號,3樓會議室"


def test_names_followed_by_times_in_brackets(now):
    first, second = parse_capture("星河月會 (10:00-11:00) 討論報價，不需要留到 管理會議(11:00-12:00)，那就沒 便當了qq", now)
    assert (first.title, first.start_time, first.end_time) == ("星河月會", T(10), T(11))
    assert (second.title, second.start_time, second.end_time) == ("管理會議", T(11), T(12))
    assert "討論報價" in first.description and first.date is second.date is None


@pytest.mark.parametrize("text,titles", [
    ("12/30 週會(10:00-11:00)、系務會議（14:00-15:00）", ["週會", "系務會議"]),
    ("12/30 報到(09:00) 開幕典禮(09:30) 午餐(12:00)", ["報到", "開幕典禮", "午餐"]),
    ("12/30 Budget review (10:00-11:00), team lunch (12:00-13:00)", ["Budget review", "Team lunch"]),
])
def test_the_day_counts_for_all_of_them(now, text, titles):
    events = parse_capture(text, now)
    assert [e.title for e in events] == titles and {e.date for e in events} == {D(2026, 12, 30)}


@pytest.mark.parametrize("text", ["12/30 管理會議 (10:00-11:00) (線上)", "12/30 管理會議(10:00) 或下午(14:00)"])
def test_one_name_is_one_event(now, text):
    assert len(parse_capture(text, now)) == 1
