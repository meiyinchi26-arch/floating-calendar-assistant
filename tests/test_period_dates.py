"""月底前 / 月初 / 下個月中 and weekday mismatches."""
import datetime as dt

import pytest

from core.services.event_parser import parse_event

D = dt.date

# (text, date)  reference: Wed 2026-11-18
PERIODS = [
    ("這個月底前完成專案", D(2026, 11, 30)),
    ("月底前交報告", D(2026, 11, 30)),
    ("下個月初開會", D(2026, 12, 1)),
    ("下個月中 簡報", D(2026, 12, 15)),
    ("12月底前提交", D(2026, 12, 31)),
    ("下個月底前", D(2026, 12, 31)),
    ("月初", D(2026, 12, 1)),                    # this month's start has passed -> next one
]


@pytest.mark.parametrize("text,date", PERIODS)
def test_period_dates_are_all_day_and_flagged(text, date, now):
    event = parse_event(text, now)
    assert event.date == date
    assert event.is_all_day and "date" in event.ambiguous_fields
    assert event.start_time is None


def test_period_with_a_time_stays_timed(now):
    event = parse_event("月底前 下午三點 驗收", now)
    assert event.date == D(2026, 11, 30) and not event.is_all_day
    assert event.start_time == dt.time(15)


def test_recurring_month_start_is_not_a_date(now):
    assert parse_event("每月初開會", now).date is None


def test_weekday_mismatch_needs_confirmation(now):
    event = parse_event("11/25(四) 下午三點 開會", now)       # 11/25 is a Wednesday
    assert event.date == D(2026, 11, 25)
    assert "date" in event.ambiguous_fields
    assert any("does not match" in w for w in event.warnings)


def test_matching_weekday_is_not_flagged(now):
    assert "date" not in parse_event("11/25(三) 下午三點 開會", now).ambiguous_fields


@pytest.mark.parametrize("text,date", [
    ("下下週五下午兩點", D(2026, 12, 4)),
    ("本週五 開會", D(2026, 11, 20)),
    ("2026年12月3日 開會", D(2026, 12, 3)),
    ("December 5th at 10 AM", D(2026, 12, 5)),
    ("Next Wednesday at 3 PM", D(2026, 11, 25)),
    ("12/30 開會", D(2026, 12, 30)),
    ("1/5 開會", D(2027, 1, 5)),                 # across the new year
])
def test_other_date_expressions(text, date, now):
    assert parse_event(text, now).date == date
