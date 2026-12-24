"""Meeting notices: the name in brackets, a 民國 date, and the time given again with its end (Google Meet text)."""
import datetime as dt

import pytest

from core.services.date_parser import find_date
from core.services.time_parser import find_time
from core.services.timeline_parser import parse_events

NOW = dt.datetime(2026, 12, 24, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
D, T = dt.date, dt.time

NOTICE = ("【管理會議通知】會議日期：115 / 12 / 29 (二) 14:00, 交管系62406\n"
          "12月 29日 (星期二) · 下午2:00 - 4:00\n"
          "時區：台北標準時間\n"
          "Google Meet 會議參加資訊\n"
          "視訊通話連結：https://meet.google.com/abc-defg-hij")


def one(text):
    events = parse_events(text, NOW)
    assert len(events) == 1, [(e.title, e.start_time) for e in events]
    return events[0]


def test_a_meeting_notice():
    event = one(NOTICE)
    assert event.title == "管理會議"
    assert (event.date, event.start_time, event.end_time) == (D(2026, 12, 29), T(14), T(16))
    assert not event.warnings and not event.ambiguous_fields
    assert "https://meet.google.com/abc-defg-hij" in event.description
    assert event.location == "交管系62406"
    assert "Google Meet" in event.description                # nothing is lost
    assert "115" not in event.description


@pytest.mark.parametrize("text, title", [
    ("【管理會議通知】12/29 14:00", "管理會議"),
    ("【管理會議開會通知】12/29 14:00", "管理會議"),
    ("[管理會議通知] 12/29 14:00", "管理會議"),
    ("【管理會議】\n12/29 14:00", "管理會議"),
    ("【管理會議】會議日期：12/29 14:00", "管理會議"),
    ("【會議通知】12/29 14:00", "會議"),
    ("【會議通知】12/29 14:00 專案討論", "專案討論"),            # the text has a better name
    ("12/29 14:00 寄出會議通知", "寄出會議通知"),                # a task, not a notice
])
def test_the_name_in_brackets(text, title):
    assert one(text).title == title


def test_brackets_that_are_part_of_a_longer_name_are_kept():
    assert one("【高雄講座】AI 時代的投資理財\n12/29 19:00").title == "【高雄講座】AI 時代的投資理財"


@pytest.mark.parametrize("text, end, warned", [
    ("14:00 開會, 下午2:00 - 4:00", T(16), False),
    ("14:00 開會, 14:00", None, False),
    ("14:00 開會, 15:00 - 16:00", None, True),                 # another time: not its end
    ("14:00 開會, 14:00-16:00, 14:00-17:00", T(16), True),
    ("14:00-15:00 開會, 14:00-16:00", T(15), True),
])
def test_a_time_given_again_with_its_end(text, end, warned):
    found = find_time(text)
    assert (found.start, found.end, bool(found.warnings)) == (T(14), end, warned)


@pytest.mark.parametrize("text, date, end", [
    ("115/12/29", D(2026, 12, 29), None), ("115 / 12 / 29", D(2026, 12, 29), None),
    ("115.12.29", D(2026, 12, 29), None), ("民國115年12月29日", D(2026, 12, 29), None),
    ("116年1月5日", D(2027, 1, 5), None), ("115/12/29-115/12/31", D(2026, 12, 29), D(2026, 12, 31)),
    ("115.12.29.3", None, None), ("115/13/40", None, None), ("2026/12/29", D(2026, 12, 29), None),
])
def test_roc_years(text, date, end):
    found = find_date(text, NOW)
    assert (found.date, found.end_date) == (date, end)
    if date:
        a, b = min(found.spans)[0], max(e for _, e in found.spans)
        assert (a, b) == (0, len(text))                        # no "115" or "民國" left for the title
