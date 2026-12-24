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


SOON = ("等等 10:00 這個討論 115案+115青山案的工作會議，你會有空一起參加嗎 我應該一起標記的 my bad\n"
        "10:00 115案、115青山案 內部工作會議 link ，sorry 我發現上面沒發")


def test_soon_is_today_and_the_same_meeting_is_listed_once(now):
    event, = parse_capture(SOON, now)                                # now: 09:30
    assert (event.title, event.date, event.start_time) == ("115案、115青山案內部工作會議", now.date(), T(10))
    assert "你會有空一起參加嗎" in event.description and "date" not in event.ambiguous_fields
    assert "twice" in event.warnings[-1]


def test_soon_but_already_over_must_be_checked(now):
    event, = parse_capture(SOON, now.replace(hour=22))
    assert event.date == now.date() and "date" in event.ambiguous_fields


@pytest.mark.parametrize("text,title", [
    ("等等10:00開會", "開會"), ("待會三點開會", "開會"), ("等一下 15:00 討論報價", "討論報價"), ("稍後 3pm 簡報", "簡報"),
    ("晚點 15:00 開會", "開會"), ("我們等等 15:00 開會", "開會"), ("等下兩點面談", "面談"), ("稍後 1500 會議", "會議"),
])
def test_words_for_soon(now, text, title):
    event, = parse_capture(text, now)
    assert (event.title, event.date) == (title, now.date()) and event.start_time


@pytest.mark.parametrize("text,date", [
    ("討論預算、人力等等 10:00 開會", None), ("等等，明天 10:00 開會", D(2026, 11, 19)),
    ("明天 10:00 開會，等等跟你說", D(2026, 11, 19)), ("12/30 稍後 15:00 開會", D(2026, 12, 30)), ("10:00 開會", None),
])
def test_when_it_does_not_mean_today(now, text, date):
    event, = parse_capture(text, now)
    assert event.date == date


@pytest.mark.parametrize("text", ["12/30\n10:00 A組討論會議\n10:00 B組討論會議", "12/30\n10:00 第一組專題討論\n10:00 第二組專題討論",
                                  "12/30\n10:00 管理會議\n14:00 管理會議"])
def test_events_that_only_look_alike_stay_apart(now, text):
    assert len(parse_capture(text, now)) == 2


AGENDA = ("星河月會 10:00-11:00\n　參與人員：周大明、林小華、陳小美、王小明\n"
          "管理會議 11:00-12:00\n　參與人員：周大明、李大同、張小玉、林小華、陳小美\n"
          "　經今天再請張小玉跟老師確認，老師是說 按新組織架構、請主管參加，因此須請林小華參加呢\n\n地點都在 62504")


@pytest.mark.parametrize("heading,day", [("", None), ("12/30\n", D(2026, 12, 30))])
def test_names_with_the_time_at_the_end_of_the_line(now, heading, day):
    first, second = parse_capture(heading + AGENDA, now)
    assert (first.title, first.start_time, first.end_time) == ("星河月會", T(10), T(11))
    assert (second.title, second.start_time, second.end_time) == ("管理會議", T(11), T(12))
    assert first.location == second.location == "62504" and first.date == second.date == day
    assert "周大明、林小華、陳小美、王小明" in first.description and "周大明、李大同" in second.description
    assert "經今天再請張小玉" in second.description
    assert not first.ambiguous_fields and not second.ambiguous_fields


def test_each_line_with_its_own_day(now):
    events = parse_capture("管理會議 12/30 10:00\n系務會議 12/31 14:00", now)
    assert [(e.title, e.date, e.start_time) for e in events] == [
        ("管理會議", D(2026, 12, 30), T(10)), ("系務會議", D(2026, 12, 31), T(14))]


def test_start_and_end_lines_are_still_one_event(now):
    event, = parse_capture("會議開始 10:00\n會議結束 12:00", now)
    assert (event.title, event.start_time, event.end_time) == ("會議", T(10), T(12))


@pytest.mark.parametrize("line", ["地點都在 62504", "地點皆為 62504", "地點：62504", "地點均為62504"])
def test_the_place_without_the_words_around_it(now, line):
    event, = parse_capture(f"12/30 10:00 管理會議\n{line}", now)
    assert event.location == "62504"


def test_a_place_that_starts_with_the_same_character(now):
    event, = parse_capture("12/30 10:00 管理會議\n地點都會大樓", now)
    assert event.location == "都會大樓"


def test_a_family_name_is_not_a_week(now):
    from core.services.text_preprocessor import normalize
    assert normalize("周大明、下周三、周五、兩周後、周會") == "周大明、下週三、週五、兩週後、週會"


@pytest.mark.parametrize("heading,day", [("", None), ("12/30\n", D(2026, 12, 30))])
def test_the_agenda_without_its_line_breaks(now, heading, day):
    first, second = parse_capture(" ".join((heading + AGENDA).split()), now)
    assert (first.title, first.start_time, first.end_time) == ("星河月會", T(10), T(11))
    assert (second.title, second.start_time, second.end_time) == ("管理會議", T(11), T(12))
    assert first.location == second.location == "62504" and first.date == second.date == day
    assert "王小明" in first.description and "請主管參加" in second.description


@pytest.mark.parametrize("text", ["12/30 研討會 上午 10:00-12:00 下午 14:00-16:00", "12/30 報名時間 09:00-10:00 講座 10:00-12:00"])
def test_ranges_that_do_not_follow_names(now, text):
    from core.services.timeline_parser import _split_on_named_ranges
    assert _split_on_named_ranges(text, now) == []


def test_an_agenda_in_one_line_with_the_times_first(now):
    events = parse_capture("12/30 09:00-10:00 部門會議 10:00-11:00 客戶簡報 13:00-14:00 專案討論", now)
    assert [(e.title, e.start_time) for e in events] == [("部門會議", T(9)), ("客戶簡報", T(10)), ("專案討論", T(13))]


def test_days_and_times_in_one_line(now):
    events = parse_capture("12/30 09:00 部門會議 12/30 10:30 客戶簡報 12/31(四) 14:00 專案討論", now)
    assert [(e.title, e.date.day, e.start_time) for e in events] == [
        ("部門會議", 30, T(9)), ("客戶簡報", 30, T(10, 30)), ("專案討論", 31, T(14))]
    assert not any("date" in e.ambiguous_fields for e in events)
