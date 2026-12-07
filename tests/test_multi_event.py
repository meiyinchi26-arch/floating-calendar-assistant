"""Multi-event / timeline parsing (the scenarios of the specification). Reference time: Wed 2026-11-18.

Expected tuple: (title, start, end, location).
"""
import datetime as dt

import pytest

T = dt.time
D = dt.date

CASES = {
    "core_3_1": ("11/20\n09：00 會議開始\n10：00 去拿便當\n12：00 會議結束\n\n在 62500",
                 D(2026, 11, 20), [("會議", T(9), T(12), "62500"), ("拿便當", T(10), None, "")]),
    "A_start_end": ("11/20\n0900 會議開始\n1200 會議結束", D(2026, 11, 20), [("會議", T(9), T(12), "")]),
    "B_inserted": ("11/20\n0900 會議開始\n1000 去拿便當\n1200 會議結束", D(2026, 11, 20),
                   [("會議", T(9), T(12), ""), ("拿便當", T(10), None, "")]),
    "C_independent": ("11/20\n0900 部門會議\n1030 客戶簡報\n1300 專案討論\n1500 與主管面談", D(2026, 11, 20),
                      [("部門會議", T(9), None, ""), ("客戶簡報", T(10, 30), None, ""),
                       ("專案討論", T(13), None, ""), ("與主管面談", T(15), None, "")]),
    "D_ranges": ("11/20\n0900-1030 部門會議\n1100-1200 客戶簡報\n1330-1500 專案討論", D(2026, 11, 20),
                 [("部門會議", T(9), T(10, 30), ""), ("客戶簡報", T(11), T(12), ""), ("專案討論", T(13, 30), T(15), "")]),
    "E_location_line": ("11/20\n0900 部門會議\n地點：62500", D(2026, 11, 20), [("部門會議", T(9), None, "62500")]),
    "F_per_event_location": ("11/20\n0900 部門會議，在 62500\n1030 客戶簡報，在 302 會議室\n1300 專案討論，在台北辦公室",
                             D(2026, 11, 20),
                             [("部門會議", T(9), None, "62500"), ("客戶簡報", T(10, 30), None, "302 會議室"),
                              ("專案討論", T(13), None, "台北辦公室")]),
    "G_mixed_formats": ("11/20\n09:00 部門會議\n1030 客戶簡報\n下午兩點 專案討論\n15:30 與主管面談", D(2026, 11, 20),
                        [("部門會議", T(9), None, ""), ("客戶簡報", T(10, 30), None, ""),
                         ("專案討論", T(14), None, ""), ("與主管面談", T(15, 30), None, "")]),
    "I_no_end_times": ("11/20\n0900 部門會議\n1000 拿便當\n1300 專案討論", D(2026, 11, 20),
                       [("部門會議", T(9), None, ""), ("拿便當", T(10), None, ""), ("專案討論", T(13), None, "")]),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_timeline_cases(name, now):
    from core.services.timeline_parser import parse_events
    text, date, expected = CASES[name]
    events = parse_events(text, now)
    assert [(e.title, e.start_time, e.end_time, e.location) for e in events] == expected
    assert all(e.date == date for e in events)


def test_H_two_dates(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議\n1030 客戶簡報\n\n11/21\n1000 專案討論\n1400 主管面談", now)
    assert [(e.date, e.start_time) for e in events] == [
        (D(2026, 11, 20), T(9)), (D(2026, 11, 20), T(10, 30)), (D(2026, 11, 21), T(10)), (D(2026, 11, 21), T(14))]


def test_J_unclear_relation_is_not_forced(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 會議\n1000 主管\n1200 結束", now)
    assert all(e.end_time is None for e in events)           # 1200 must not silently close either event
    assert any("1200" in w for e in events for w in e.warnings)


# ---------------------------------------------------------------------------
# More timeline cases, formats and safety rules
# ---------------------------------------------------------------------------
def rows(events):
    return [(e.title, e.start_time, e.end_time, e.location) for e in events]


def test_core_case_flags_the_inferred_location(now):
    from core.services.timeline_parser import parse_events
    meeting, lunch = parse_events(CASES["core_3_1"][0], now)
    assert meeting.location == "62500" and "location" in meeting.ambiguous_fields
    assert lunch.location == "" and "location" not in lunch.ambiguous_fields
    assert lunch.end_time is None and "end_time" in lunch.missing_fields


def test_location_line_after_a_blank_with_several_events_is_not_guessed(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議\n1030 客戶簡報\n\n在 62500", now)
    assert all(e.location == "" for e in events)
    assert all("location" in e.ambiguous_fields for e in events)
    assert all(any("62500" in w for w in e.warnings) for e in events)      # nothing is lost silently


def test_location_directly_under_an_event_goes_to_that_event_only(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議\n1030 客戶簡報\n在 62500", now)
    assert [e.location for e in events] == ["", "62500"]
    assert "location" in events[1].ambiguous_fields          # unlabeled: confirm


def test_labeled_location_under_an_event_is_not_flagged(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議\n地點：62500\n1030 客戶簡報", now)
    assert [e.location for e in events] == ["62500", ""]
    assert "location" not in events[0].ambiguous_fields


def test_same_line_separators_split_only_between_timed_pieces(now):
    from core.services.timeline_parser import parse_events
    assert rows(parse_events("11/20，0900 會議開始，1200 會議結束", now)) == [("會議", T(9), T(12), "")]
    assert rows(parse_events("11/20，0900 會議開始，1000 拿便當，1200 會議結束", now)) == [
        ("會議", T(9), T(12), ""), ("拿便當", T(10), None, "")]
    assert rows(parse_events("0900 部門會議，在 62500", now)) == [("部門會議", T(9), None, "62500")]


def test_unnamed_end_pairs_only_with_a_single_open_start_and_is_flagged(now):
    from core.services.timeline_parser import parse_events
    (meeting,) = parse_events("11/20\n0900 會議開始\n1200 結束", now)
    assert meeting.end_time == T(12) and "end_time" in meeting.ambiguous_fields


def test_unmatched_end_is_kept_as_its_own_flagged_event(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 會議\n1000 主管\n1200 結束", now)
    assert len(events) == 3 and events[2].start_time == T(12)
    assert "start_time" in events[2].ambiguous_fields


def test_two_open_meetings_pair_by_topic_not_by_order(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議開始\n0930 客戶簡報開始\n1000 部門會議結束\n1100 客戶簡報結束", now)
    assert rows(events) == [("部門會議", T(9), T(10), ""), ("客戶簡報", T(9, 30), T(11), "")]


def test_end_before_start_is_not_paired(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n1200 會議開始\n0900 會議結束", now)
    assert len(events) == 2 and events[0].end_time is None


@pytest.mark.parametrize("text", [
    "11/20\r\n0900 部門會議\r\n1030 客戶簡報",                      # Windows line breaks
    "11/20\n  0900 部門會議  \n\n\n  1030 客戶簡報  ",              # extra spaces and blank lines
    "11/20\n０９００ 部門會議\n１０３０ 客戶簡報",                    # full-width digits
    "11/20\n- 0900 部門會議\n- 1030 客戶簡報",                       # bullets
    "11/20\n1. 0900 部門會議\n2. 1030 客戶簡報",                     # numbering
    "11月20日\n09:00 部門會議\n10:30 客戶簡報",                      # other date style, colon times
    "2026/11/20 (五)\n0900 部門會議\n1030 客戶簡報",                 # date with weekday
])
def test_layout_variants_give_the_same_two_events(text, now):
    from core.services.timeline_parser import parse_events
    events = parse_events(text, now)
    assert [(e.date, e.start_time) for e in events] == [(D(2026, 11, 20), T(9)), (D(2026, 11, 20), T(10, 30))]


def test_events_stay_independent_objects(now):
    from core.services.timeline_parser import parse_events
    a, b = parse_events("11/20\n0900 部門會議，在 62500\n1030 客戶簡報，在 302 會議室", now)
    a.warnings.append("x")
    a.attendees.append("a@b.com")
    assert b.warnings == [] or "x" not in b.warnings
    assert b.attendees == []


def test_other_lines_are_kept_in_the_description(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20\n0900 部門會議\n備註：請帶筆電\n1030 客戶簡報", now)
    assert "請帶筆電" in events[0].description


def test_header_theme_is_kept(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20 專案啟動日\n0900 部門會議\n1030 客戶簡報", now)
    assert all("專案啟動日" in e.description for e in events)


def test_missing_date_is_never_invented(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("0900 部門會議\n1030 客戶簡報", now)
    assert all(e.date is None and "date" in e.missing_fields for e in events)


def test_ambiguous_header_date_flags_every_event(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/12\n0900 部門會議\n1030 客戶簡報", now)       # already passed -> next year, flagged
    assert all("date" in e.ambiguous_fields for e in events)


def test_inline_dates_each_apply_to_their_own_event(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20 0900 部門會議\n11/21 1000 專案討論", now)
    assert [(e.date, e.start_time) for e in events] == [(D(2026, 11, 20), T(9)), (D(2026, 11, 21), T(10))]


def test_english_timeline(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("Nov 20\n9:00 AM Team meeting\n10:30 AM Client demo, Room 302\n2:00 PM Review", now)
    assert [(e.title, e.start_time) for e in events] == [
        ("Team meeting", T(9)), ("Client demo", T(10, 30)), ("Review", T(14))]
    assert events[1].location == "Room 302"


def test_single_event_inputs_behave_exactly_like_parse_event(now):
    from core.services.event_parser import parse_event
    from core.services.timeline_parser import parse_events
    for text in ["明天下午兩點到四點在台南高鐵站開會", "11/25 下午三點跟教授開會", "0900 開會", "Meeting tomorrow at 3pm",
                 "地點:台北101\n日期:2026年11月25日\n時間:下午3點30分\n主題:專案會議", "記得週五交報告"]:
        events = parse_events(text, now)
        assert len(events) == 1
        assert events[0].to_dict() == parse_event(text, now).to_dict()


def test_zero_events_for_blank_text(now):
    from core.services.timeline_parser import parse_events
    assert parse_events("", now) == [] and parse_events(" \n\t\n", now) == []


def test_no_activity_is_lost(now):
    """Every timed line in the input must show up as an event (or inside a paired event's source text)."""
    from core.services.timeline_parser import parse_events
    text = "11/20\n0900 會議開始\n1000 去拿便當\n1100 回電給客戶\n1200 會議結束\n1500 與主管面談"
    events = parse_events(text, now)
    sources = "\n".join(e.source_text for e in events)
    for needle in ("0900", "1000", "1100", "1200", "1500"):
        assert needle in sources
    assert len(events) == 4


def test_fuzz_never_crashes_and_stays_independent(now):
    import random
    from core.services.timeline_parser import parse_events
    rng = random.Random(7)
    bits = ["11/20", "0900", "1030", "12:00", "下午兩點", "會議開始", "會議結束", "去拿便當", "在 62500", "地點：302 會議室",
            "，", "。", "\n", "\n\n", " ", "- ", "1.", "結束", "Room 5", "2460", "月底前", "http://a.b/c?x=0900", "a@b.com", "~", "-"]
    for _ in range(400):
        text = "".join(rng.choice(bits) + rng.choice(["", " ", "\n"]) for _ in range(rng.randint(1, 14)))
        events = parse_events(text, now)
        assert isinstance(events, list)
        assert len({id(e) for e in events}) == len(events)
        for e in events:
            assert 0.0 <= e.confidence <= 1.0
            assert e.end_time is None or e.start_time is None or e.end_time > e.start_time


def test_one_line_without_separators_is_split_before_each_digital_time(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("11/20 0900 會議開始 1020 休息 1130 會議結束", now)
    assert rows(events) == [("會議", T(9), T(11, 30), ""), ("休息", T(10, 20), None, "")]
    assert all(e.date == D(2026, 11, 20) for e in events)
    events = parse_events("0900 會議開始 1020 休息 1130 end", now)
    assert len(events) == 2 and events[0].end_time == T(11, 30) and "end_time" in events[0].ambiguous_fields


def test_one_line_split_keeps_ranges_and_locations_together(now):
    from core.services.timeline_parser import parse_events
    assert len(parse_events("明天 10:00 到 11:00 開會", now)) == 1
    assert len(parse_events("預計 0900 到 1030 開會", now)) == 1
    assert len(parse_events("0900 開會 1030", now)) == 1                      # nothing after the second time: not an item
    events = parse_events("會議 9:00-10:30 在 302 會議室 11:00 午餐", now)
    assert rows(events)[0] == ("會議", T(9), T(10, 30), "302 會議室")
    assert events[1].start_time == T(11)


def test_markdown_backticks_are_ignored(now):
    from core.services.timeline_parser import parse_events
    events = parse_events("`11/20`\n`09:00 會議開始`\n`10:00 去拿便當`\n`12:00 會議結束`", now)
    assert rows(events) == [("會議", T(9), T(12), ""), ("拿便當", T(10), None, "")]
