"""End-to-end tests of the offline parser. Reference time: Wed 2026-11-18 09:30 Asia/Taipei."""
import datetime as dt

import pytest

from core.services import date_parser
from core.services.event_parser import parse_event

D, T = dt.date, dt.time

# (text, title, date, start, end, location)
ZH_CASES = [
    ("11/25 下午三點跟教授開會", "跟教授開會", D(2026, 11, 25), T(15), None, ""),
    ("明天下午兩點到四點在台南高鐵站開會", "開會", D(2026, 11, 19), T(14), T(16), "台南高鐵站"),
    ("後天晚上七點在公司附近的餐廳聚餐", "聚餐", D(2026, 11, 20), T(19), None, "公司附近的餐廳"),
    ("下週三上午十點面試", "面試", D(2026, 11, 25), T(10), None, ""),
    ("2026年12月3日 下午3點30分 專案會議", "專案會議", D(2026, 12, 3), T(15, 30), None, ""),
    ("三天後中午12點吃飯", "吃飯", D(2026, 11, 21), T(12), None, ""),
    ("地點:台北101\n日期:2026年11月25日\n時間:下午3點30分\n主題:專案會議", "專案會議", D(2026, 11, 25), T(15, 30), None, "台北101"),
    ("今晚八點看電影", "看電影", D(2026, 11, 18), T(20), None, ""),
    ("下下週五早上九點到十一點部門會議", "部門會議", D(2026, 12, 4), T(9), T(11), ""),
    ("11月30日 上午10:30 在會議室討論預算", "討論預算", D(2026, 11, 30), T(10, 30), None, "會議室"),
    ("記得週五交報告", "交報告", D(2026, 11, 20), None, None, ""),
    ("兩週後晚上八點聚會", "聚會", D(2026, 12, 2), T(20), None, ""),
    ("明天 15:30 在高鐵台南站集合", "集合", D(2026, 11, 19), T(15, 30), None, "高鐵台南站"),
    ("１１／２５　下午３：３０　開會", "開會", D(2026, 11, 25), T(15, 30), None, ""),  # full-width input
    ("抓9:15~9:20左右公務車出發到正生公園地下停車場", "公務車出發", None, T(9, 15), T(9, 20), "正生公園地下停車場"),
    ("明天約10點左右到機場接客人", "接客人", D(2026, 11, 19), T(10), None, "機場"),
    ("後天下午三點前往台北車站集合", "集合", D(2026, 11, 20), T(15), None, "台北車站"),
]
EN_CASES = [
    ("Tomorrow at 2 PM, meeting with the project team", "Meeting with the project team", D(2026, 11, 19), T(14), None, ""),
    ("Let's meet with WSP on November 20 at 3 PM near Taipei Main Station to discuss the ITS department planning.",
     "Meet with WSP", D(2026, 11, 20), T(15), None, "Taipei Main Station"),
    ("Lunch with Amy on 2026/12/05 from 12 to 1 PM at Din Tai Fung", "Lunch with Amy", D(2026, 12, 5), T(12), T(13), "Din Tai Fung"),
    ("Dentist appointment next Friday 10:30 AM at Taipei Veterans General Hospital", "Dentist appointment",
     D(2026, 11, 27), T(10, 30), None, "Taipei Veterans General Hospital"),
    ("Team standup in three days at 9:15 AM", "Team standup", D(2026, 11, 21), T(9, 15), None, ""),
    ("Interview on Nov 24 from 2 PM to 4 PM", "Interview", D(2026, 11, 24), T(14), T(16), ""),
    ("Project review today 15:30 in the conference room", "Project review", D(2026, 11, 18), T(15, 30), None, "conference room"),
    ("Call with Dr. Lin on Monday 10 AM", "Call with Dr. Lin", D(2026, 11, 23), T(10), None, ""),
    ("Birthday party next week at 7 PM", "Birthday party", D(2026, 11, 25), T(19), None, ""),
    ("Workshop on December 9, 2026 9:30 AM, venue: NTU Hall", "Workshop", D(2026, 12, 9), T(9, 30), None, "NTU Hall"),
    ("Dinner tonight at 8, Location: Mia's Kitchen", "Dinner", D(2026, 11, 18), T(20), None, "Mia's Kitchen"),
    ("Review the budget 2026-11-27 14:00-15:30", "Review the budget", D(2026, 11, 27), T(14), T(15, 30), ""),
]
ALL_CASES = ZH_CASES + EN_CASES


def _check(text, title, date, start, end, location, now):
    e = parse_event(text, now)
    assert (e.title, e.date, e.start_time, e.end_time, e.location) == (title, date, start, end, location), e.warnings


@pytest.mark.parametrize("case", ZH_CASES, ids=[c[0][:18] for c in ZH_CASES])
def test_traditional_chinese_examples(case, now):
    _check(*case, now)


@pytest.mark.parametrize("case", EN_CASES, ids=[c[0][:18] for c in EN_CASES])
def test_english_examples(case, now):
    _check(*case, now)


def test_at_least_twenty_examples():
    assert len(ZH_CASES) >= 10 and len(EN_CASES) >= 10 and len(ALL_CASES) >= 20


@pytest.mark.parametrize("case", ALL_CASES, ids=[c[0][:18] for c in ALL_CASES])
def test_results_are_identical_without_dateparser(case, now, monkeypatch):
    """The custom fallback rules must give the same answers when dateparser is missing."""
    monkeypatch.setattr(date_parser, "_dp_parse", lambda *a, **k: None)
    _check(*case, now)


def test_unified_structure(now):
    data = parse_event("Let's meet with WSP on November 20 at 3 PM near Taipei Main Station "
                       "to discuss the ITS department planning.", now).to_dict()
    assert {"title", "date", "start_time", "end_time", "location", "description", "is_all_day",
            "confidence", "missing_fields", "warnings"} <= set(data)
    assert data["date"] == "2026-11-20" and data["start_time"] == "15:00" and data["end_time"] is None
    assert data["missing_fields"] == ["end_time"] and data["is_all_day"] is False
    assert data["description"] == "Discuss the ITS department planning"


# --- completeness and confidence ---------------------------------------------------
def test_explicit_date_and_time_is_high_confidence(now):
    e = parse_event("明天下午兩點到四點在台南高鐵站開會", now)
    assert e.confidence >= 0.9 and e.missing_fields == [] and not e.ambiguous_fields


def test_relative_date_resolved_is_high_confidence(now):
    assert parse_event("Tomorrow at 2 PM, meeting with the project team", now).confidence >= 0.8


def test_missing_date(now):
    e = parse_event("下午三點開會", now)
    assert e.date is None and "date" in e.missing_fields and e.confidence <= 0.5


def test_missing_time_is_not_assumed(now):
    e = parse_event("明天開會", now)
    assert e.date == D(2026, 11, 19) and e.start_time is None and e.end_time is None
    assert {"start_time", "end_time"} <= set(e.missing_fields) and e.confidence <= 0.5


def test_missing_everything_has_no_title_or_event(now):
    e = parse_event("hello", now)
    assert e.title == "" and e.date is None and e.start_time is None
    assert {"title", "date", "start_time"} <= set(e.missing_fields) and e.confidence <= 0.5


def test_ambiguous_date_is_flagged_with_low_confidence(now):
    e = parse_event("12/3 下午三點開會", now)
    assert e.date == D(2026, 12, 3) and "date" in e.ambiguous_fields
    assert e.confidence <= 0.5 and any("month/day or day/month" in w for w in e.warnings)


def test_next_week_only_is_ambiguous(now):
    e = parse_event("next week meeting at 3 PM", now)
    assert "date" in e.ambiguous_fields and e.confidence <= 0.5


def test_ambiguous_time_is_flagged(now):
    e = parse_event("明天開會 3點", now)
    assert e.start_time == T(15) and "start_time" in e.ambiguous_fields and e.confidence <= 0.5


def test_midnight_is_flagged(now):
    e = parse_event("明天晚上12點 跨年活動", now)
    assert e.start_time == T(0) and "start_time" in e.ambiguous_fields


def test_all_day_event(now):
    e = parse_event("全天研討會 2026/12/3", now)
    assert e.is_all_day and e.date == D(2026, 12, 3) and e.start_time is None and e.title == "研討會"
    assert "start_time" not in e.missing_fields


def test_recurring_event_warns(now):
    e = parse_event("每週三下午三點開會", now)
    assert any("recurring" in w for w in e.warnings) and e.date is None


def test_title_guess_is_reported(now):
    e = parse_event("今晚八點看電影", now)
    assert e.title == "看電影" and any("guessed" in w for w in e.warnings)


def test_no_title_when_nothing_reliable_remains(now):
    e = parse_event("明天下午三點", now)
    assert e.title == "" and "title" in e.missing_fields


def test_multiple_dates_warn(now):
    e = parse_event("11/25 開會, 之後 11/27 聚餐", now)
    assert e.date == D(2026, 11, 25) and any("More than one date" in w for w in e.warnings)


def test_long_selection_is_truncated_not_crashing(now):
    assert parse_event("開會 " * 5000, now) is not None


def test_empty_and_whitespace_input(now):
    for text in ("", "   ", "\n\n"):
        e = parse_event(text, now)
        assert e.title == "" and e.date is None


def test_input_is_never_modified_or_stored(now):
    text = "Tomorrow at 2 PM, meeting with the project team"
    parse_event(text, now)
    assert text == "Tomorrow at 2 PM, meeting with the project team"


# --- regressions from real screenshots + guests/links -----------------------------------
REAL_NOW = dt.datetime(2026, 11, 20, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))  # a Friday


@pytest.mark.parametrize("when", ["fixed", "real"])
def test_screenshot_case_1_explicit_date_beats_next_week(when, now):
    e = parse_event("下週車路會議時間為11/26（四）14:00-16:00，地點：62500", now if when == "fixed" else REAL_NOW)
    assert (e.title, e.date, e.start_time, e.end_time, e.location) == (
        "車路會議", D(2026, 11, 26), T(14), T(16), "62500")
    assert not e.ambiguous_fields and e.warnings == [] and e.confidence >= 0.9


@pytest.mark.parametrize("when", ["fixed", "real"])
def test_screenshot_case_2_spaced_date_and_meeting_link(when, now):
    text = "11 / 20 (五) : 上午 10:00 - 11:00 線上討論會議，連結: https://meet.google.com/ixa-xshe-otc"
    e = parse_event(text, now if when == "fixed" else REAL_NOW)
    assert (e.title, e.date, e.start_time, e.end_time) == ("線上討論會議", D(2026, 11, 20), T(10), T(11))
    assert e.description == "https://meet.google.com/ixa-xshe-otc" and e.location == ""
    assert e.missing_fields == ["location"] and e.confidence >= 0.9


def test_digits_inside_urls_are_not_read_as_dates(now):
    e = parse_event("https://example.com/2026/12/05/post 明天 3pm 專案會議", now)
    assert e.date == D(2026, 11, 19) and e.start_time == T(15) and e.title == "專案會議"
    assert e.description == "https://example.com/2026/12/05/post"


def test_join_link_label_is_not_description_noise(now):
    e = parse_event("Team sync Nov 27 10:00 AM, join: https://zoom.us/j/123456789?pwd=abc.", now)
    assert e.title == "Team sync" and e.description == "https://zoom.us/j/123456789?pwd=abc"


def test_emails_become_guests_that_must_be_reviewed(now):
    e = parse_event("明天下午三點跟 amy@example.com, bob.lee@corp.com.tw 開會", now)
    assert e.attendees == ["amy@example.com", "bob.lee@corp.com.tw"] and e.title == "開會"
    assert "attendees" in e.ambiguous_fields and e.description == ""
    assert any("added them as guests" in w for w in e.warnings)
    assert e.date == D(2026, 11, 19) and e.start_time == T(15)


def test_no_emails_means_no_guests(now):
    e = parse_event("明天下午三點開會 @Starbucks", now)
    assert e.attendees == [] and "attendees" not in e.ambiguous_fields


def test_guests_in_structure(now):
    data = parse_event("Meet bob@corp.com tomorrow 3 PM", now).to_dict()
    assert data["attendees"] == ["bob@corp.com"] and data["send_invitations"] is True
