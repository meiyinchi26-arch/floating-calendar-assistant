import datetime as dt

import pytest

from core.services.date_parser import (
    add_months, find_date, format_date, now_in_timezone, parse_iso_date,
)

D = dt.date


@pytest.mark.parametrize("text,expected", [
    # Traditional Chinese
    ("今天", D(2026, 11, 18)), ("明天", D(2026, 11, 19)), ("後天", D(2026, 11, 20)),
    ("大後天", D(2026, 11, 21)), ("昨天", D(2026, 11, 17)),
    ("下週三", D(2026, 11, 25)), ("下週五", D(2026, 11, 27)), ("下下週五", D(2026, 12, 4)),
    ("這週五", D(2026, 11, 20)), ("週五", D(2026, 11, 20)), ("星期六", D(2026, 11, 21)),
    ("禮拜天", D(2026, 11, 22)), ("三天後", D(2026, 11, 21)), ("3天後", D(2026, 11, 21)),
    ("兩週後", D(2026, 12, 2)), ("一個月後", D(2026, 12, 18)),
    ("11月25日", D(2026, 11, 25)), ("2026年11月25日", D(2026, 11, 25)), ("十一月二十五日", D(2026, 11, 25)),
    ("11月25號", D(2026, 11, 25)), ("下個月5號", D(2026, 12, 5)), ("11/25", D(2026, 11, 25)),
    ("2026/11/25", D(2026, 11, 25)), ("2026-11-25", D(2026, 11, 25)),
    # English
    ("Today", D(2026, 11, 18)), ("Tomorrow", D(2026, 11, 19)), ("day after tomorrow", D(2026, 11, 20)),
    ("Next Wednesday", D(2026, 11, 25)), ("this Friday", D(2026, 11, 20)), ("on Friday", D(2026, 11, 20)),
    ("last Friday", D(2026, 11, 13)), ("Friday next week", D(2026, 11, 27)),
    ("In three days", D(2026, 11, 21)), ("in 2 weeks", D(2026, 12, 2)), ("in a week", D(2026, 11, 25)),
    ("November 25", D(2026, 11, 25)), ("Nov 25th", D(2026, 11, 25)), ("25 November 2026", D(2026, 11, 25)),
    ("Nov. 25, 2026", D(2026, 11, 25)), ("2026/11/25", D(2026, 11, 25)), ("on November 20", D(2026, 11, 20)),
])
def test_dates_resolve_from_fixed_reference(text, expected, now):
    match = find_date(text, now)
    assert match.date == expected, match.warnings


def test_date_inside_sentence_reports_span(now):
    text = "請在 11/25 之前回覆"
    match = find_date(text, now)
    assert match.date == D(2026, 11, 25)
    (start, end), = match.spans
    assert text[start:end] == "11/25"


def test_no_date_found(now):
    match = find_date("meeting with the project team", now)
    assert match.date is None and match.spans == []


@pytest.mark.parametrize("text,expected,why", [
    ("12/3", D(2026, 12, 3), "month/day or day/month"),
    ("下週", D(2026, 11, 25), "only names a week"),
    ("next week", D(2026, 11, 25), "only names a week"),
    ("next month", D(2026, 12, 18), "only names a month"),
    ("星期三", D(2026, 11, 25), "today's weekday"),
    ("Wednesday", D(2026, 11, 25), "today's weekday"),
    ("next Friday", D(2026, 11, 27), "this week or next week"),
    ("11/12", D(2027, 11, 12), "passed"),
    ("Nov 5", D(2027, 11, 5), "passed"),
])
def test_ambiguous_dates_are_flagged(text, expected, why, now):
    match = find_date(text, now)
    assert match.date == expected and match.ambiguous
    assert any(why in w for w in match.warnings), match.warnings


@pytest.mark.parametrize("text", ["11/25", "25/11", "2026/12/3", "下週三", "Next Wednesday", "明天"])
def test_unambiguous_dates_are_not_flagged(text, now):
    assert not find_date(text, now).ambiguous


def test_day_first_numeric_when_first_number_exceeds_12(now):
    assert find_date("25/11", now).date == D(2026, 11, 25)


def test_invalid_date_is_reported_not_guessed(now):
    match = find_date("2/30", now)
    assert match.date is None and any("not a valid date" in w for w in match.warnings)


def test_recurring_weekday_is_not_a_single_date(now):
    assert find_date("每週三", now).date is None
    assert find_date("every Wednesday", now).date is None


def test_period_hint_from_tonight_words(now):
    assert find_date("今晚", now).period_hint == "night"
    assert find_date("明早", now).date == D(2026, 11, 19)
    assert find_date("tonight", now).period_hint == "night"


def test_multiple_dates_warn_and_weekday_mismatch_warns(now):
    assert any("More than one date" in w for w in find_date("11/25 and 11/27", now).warnings)
    match = find_date("11/25 週五", now)
    assert match.date == D(2026, 11, 25) and any("does not match" in w for w in match.warnings)
    assert not find_date("Wednesday, November 25", now).warnings


def test_helpers():
    assert parse_iso_date("2026-1-5") == D(2026, 1, 5) and parse_iso_date("2026-02-30") is None
    assert format_date(D(2026, 1, 5)) == "2026-01-05" and format_date(None) == ""
    assert add_months(D(2026, 1, 31), 1) == D(2026, 2, 28)
    utc = dt.datetime(2026, 11, 18, 20, 0, tzinfo=dt.timezone.utc)
    assert now_in_timezone("Asia/Taipei", utc).date() == D(2026, 11, 19)


# --- regressions from real screenshots ---------------------------------------------
REAL_NOW = dt.datetime(2026, 11, 20, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))  # Friday


@pytest.mark.parametrize("when", ["fixed", "real"])
@pytest.mark.parametrize("text,expected", [
    ("下週車路會議時間為11/26(四)14:00-16:00", D(2026, 11, 26)),     # explicit date beats "下週"
    ("11 / 20 (五) : 上午 10:00 - 11:00", D(2026, 11, 20)),           # spaces around the slash
    ("2026 / 11 / 25", D(2026, 11, 25)),
    ("11月26日(四)", D(2026, 11, 26)), ("2026/11/26 (Thu)", D(2026, 11, 26)),
    ("下週 11/26", D(2026, 11, 26)), ("next week, Nov 26", D(2026, 11, 26)),
])
def test_explicit_date_beats_week_only_and_parenthesised_weekday(text, expected, when, now):
    match = find_date(text, now if when == "fixed" else REAL_NOW)
    assert match.date == expected and not match.ambiguous and match.warnings == []


def test_parenthesised_weekday_is_consumed_and_cross_checked(now):
    text = "11/26(四) 開會"
    match = find_date(text, now)
    assert [text[s:e] for s, e in match.spans] == ["11/26", "(四)"]
    assert any("does not match" in w for w in find_date("11/26 (五)", now).warnings)


def test_list_numbering_is_not_a_weekday(now):
    assert find_date("(一) 議程", now).date is None and find_date("(三) 3 人", now).date is None


def test_week_only_that_contradicts_the_date_warns(now):
    match = find_date("下週 11/20", now)
    assert match.date == D(2026, 11, 20) and any("下週" in w and "does not match" in w for w in match.warnings)


def test_rank_explicit_date_over_relative_over_weekday(now):
    assert find_date("Friday, 明天, 11/30", now).date == D(2026, 11, 30)
    assert find_date("Friday 明天", now).date == D(2026, 11, 19)


@pytest.mark.parametrize("text,today,expected", [
    ("Dec 31", D(2026, 12, 31), D(2026, 12, 31)),          # today's own date is today, not next year
    ("Feb 29", D(2026, 11, 18), D(2028, 2, 29)),           # next leap year
    ("2/29", D(2028, 2, 29), D(2028, 2, 29)),
    ("2月29日", D(2028, 3, 1), D(2032, 2, 29)),
])
def test_month_and_day_without_a_year(text, today, expected):
    assert find_date(text, dt.datetime.combine(today, dt.time(9, 30))).date == expected


def test_in_zero_days_is_today(monkeypatch, now):
    from core.services import date_parser
    monkeypatch.setattr(date_parser, "_dp_parse", lambda *a, **k: None)
    assert find_date("Meeting in 0 days at 9am", now).date == now.date()


def test_dates_are_the_same_without_dateparser(monkeypatch):
    """Android has no dateparser; both apps must read a text the same way."""
    from core.services import date_parser
    texts = ["今天", "明天", "昨天", "today", "tonight", "tomorrow", "yesterday", "day after tomorrow", "next week", "next month",
             "in 0 days", "in 2 days", "in 3 weeks", "in a week", "in two months", "in 1 month", "Dec 5", "5 Dec 2027", "Feb 29", "Jan 31"]
    days = [dt.datetime(2026, 11, 18, 9, 30), dt.datetime(2026, 12, 31, 23, 50), dt.datetime(2027, 1, 31, 0, 5),
            dt.datetime(2028, 2, 29, 12, 0)]
    with_library = [find_date(t, d) for t in texts for d in days]
    monkeypatch.setattr(date_parser, "_dp_parse", lambda *a, **k: None)
    assert [find_date(t, d) for t in texts for d in days] == with_library
