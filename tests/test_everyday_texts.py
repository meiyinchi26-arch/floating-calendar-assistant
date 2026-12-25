"""Everyday selections found wrong while checking the tuned parser, each with texts that look alike but are not."""
import datetime as dt
import time
from zoneinfo import ZoneInfo

import pytest

from core.services.capture_parser import parse_capture

NOW = dt.datetime(2026, 12, 25, 14, 0, tzinfo=ZoneInfo("Asia/Taipei"))     # a Friday


def read(text):
    return [(e.title, e.date and f"{e.date:%m-%d}", e.start_time and f"{e.start_time:%H:%M}",
             e.end_time and f"{e.end_time:%H:%M}", e.location) for e in parse_capture(text, NOW, 60, [])]


@pytest.mark.parametrize("text,expected", [
    ("小美 上午 9:12\n明天的會議改成下午四點喔\n阿德 上午 9:15\n收到", [("會議", "12-26", "16:00", None, "")]),
    ("阿德 下午 3:05\n下週一 10:00 產品週會", [("產品週會", "12-28", "10:00", None, "")]),
    ("2026/12/24\n小美 09:12\n12/30 14:00 牙醫回診\n阿德 09:15\n好的", [("牙醫回診", "12-30", "14:00", None, "")]),
])
def test_chat_with_sender_and_time_on_their_own_line(text, expected):
    assert read(text) == expected


@pytest.mark.parametrize("text,times", [
    ("茶敘 10:20\n午宴 12:00", ["10:20", "12:00"]),
    ("1/8\n茶敘 10:20\n午宴 12:00", ["10:20", "12:00"]),
    ("開幕 09:30\n茶敘 10:20\n午宴 12:00", ["09:30", "10:20", "12:00"]),
])
def test_agenda_rows_are_not_chat_senders(text, times):
    assert [start for _, _, start, _, _ in read(text)] == times


@pytest.mark.parametrize("text", [
    "您的包裹已於 12/24 15:30 送達管理室，請盡快領取",
    "訂單已於 12/23 10:15 出貨",
    "營業時間 10:00-21:00，週一公休",
    "營業時間：10:00-21:00（週二、三公休）",
    "股價今天漲了 3.5%，收在 128.5 元",
    "今天油價跌 0.3 元",
    "美元匯率今日升至 32.1",
    "您的外送已於 12:05 送達",
    "昨天 15:00 的會議紀錄請見附件",
])
def test_notices_are_not_events(text):
    assert read(text) == []


@pytest.mark.parametrize("text,title,day", [
    ("包裹已送達門市，請於 12/30 前取貨", "包裹已送達門市", "12-30"),      # "取貨" is in the description
    ("12/28 14:00 包裹寄送流程討論", "包裹寄送流程討論", "12-28"),
    ("12/28 14:00 油價漲跌分析會議", "油價漲跌分析會議", "12-28"),
    ("會員點數將於 12/31 到期", "會員點數", "12-31"),
    ("月底前要把報帳單送出", "報帳單", "12-31"),
    ("12/28 14:00 會議紀錄撰寫教學", "會議紀錄撰寫教學", "12-28"),
    ("12/28 14:00 營業時間調整會議", "營業時間調整會議", "12-28"),
])
def test_events_that_read_like_notices_stay(text, title, day):
    [event] = read(text)
    assert title in event[0] and event[1] == day


@pytest.mark.parametrize("text,title,place", [
    ("12/30 19:00 生日晚餐 @ 山城牛排", "生日晚餐", "山城牛排"),
    ("12/30 19:00 生日晚餐 @山城牛排", "生日晚餐", "山城牛排"),
    ("12/30 15:00 面試 3F 會議室B", "面試", "3F 會議室B"),
    ("12/30 15:00 面試 B會議室", "面試", "B會議室"),
    ("12/30 10:00 在 3 樓開會", "開會", "3 樓"),
    ("跨年晚會 12/31 21:00 - 1/1 00:30 市民廣場", "跨年晚會", "市民廣場"),
    ("1/9 早上 7:00 在北門集合，出發爬山", "集合", "北門"),
])
def test_places_without_a_label(text, title, place):
    [event] = read(text)
    assert (event[0], event[4]) == (title, place)


@pytest.mark.parametrize("text,title", [
    ("12/30 15:00 專案討論 @小安", "小安"),              # a person
    ("12/30 10:00 打掃會議室", "打掃會議室"),
    ("週會 12/30 10:00 訂海風餐廳", "訂海風餐廳"),        # something to do, not the place
])
def test_words_that_are_not_the_place_stay_in_the_title(text, title):
    [event] = read(text)
    assert title in event[0] and not event[4]


def test_whole_days_in_a_list():
    assert read("1/4 0900-1200 消防演練\n1/5 1330 新人訓練\n1/6 全天 盤點") == [
        ("消防演練", "01-04", "09:00", "12:00", ""), ("新人訓練", "01-05", "13:30", None, ""),
        ("盤點", "01-06", None, None, "")]
    assert [e[0] for e in read("1/6 全天 盤點\n1/7 全天 機房清潔")] == ["盤點", "機房清潔"]


def test_a_closing_ceremony_is_an_event_of_its_own():
    assert [e[0] for e in read("1/4 09:00 開幕式\n1/6 10:00 閉幕式")] == ["開幕式", "閉幕式"]
    assert [e[:4] for e in read("1/4\n09:00 展覽開始\n17:00 展覽閉幕")] == [("展覽", "01-04", "09:00", "17:00")]


def test_a_whole_day_heading_is_not_an_event():
    assert [e[2] for e in read("1/6 全天研習\n09:00 報到\n10:00 課程介紹")] == ["09:00", "10:00"]


@pytest.mark.parametrize("text", [
    "台灣高鐵 車次 657 12/31 18:21 台北 → 20:05 左營 座位 5車12A",
    "高鐵 657 車次 12/31 台北 18:21 → 左營 20:05",
])
def test_a_ticket_is_one_journey(text):
    [event] = read(text)
    assert event[1:4] == ("12-31", "18:21", "20:05") and "台北→左營" in event[0]


@pytest.mark.parametrize("text", ["小安、" * 1300, "1234 " * 800, "討論採購、設計、測試、預算，" * 280])
def test_long_lists_are_read_quickly(text):
    start = time.perf_counter()
    parse_capture(text, NOW, 60, [])
    assert time.perf_counter() - start < 2           # took 4 to 6 seconds


def test_an_invitation_names_its_event_in_quotes():
    [event] = read("大家好,誠摯邀請您出席『2026感謝有你・範例聯合尾牙』！\n1.日期時間:2027年1月12日 星期二 18:00 \n"
                   "2.地點:範例台菜料理(中山店) 臺南市東區範例路1號\n3.報名截止：2026年12月15日 17:00")
    assert event[:3] == ("2026感謝有你・範例聯合尾牙", "01-12", "18:00") and event[4].startswith("範例台菜料理(中山店)")
    assert read("歡迎參加「春季聯誼餐會」，1/12 18:00 在君悅酒店") == [("春季聯誼餐會", "01-12", "18:00", None, "君悅酒店")]


def spans(text):
    return [(e.title, f"{e.date:%m-%d}", e.end_date and f"{e.end_date:%m-%d}", e.is_all_day)
            for e in parse_capture(text, NOW, 60, [])]


def test_rows_with_days_of_their_own_are_separate_events():
    assert spans("※ 路口安裝\n- RSU 表定 1/25-2/12\n- OBU 表定 2/19-3/5") == [
        ("路口安裝 RSU", "01-25", "02-12", True), ("路口安裝 OBU", "02-19", "03-05", True)]
    assert spans("1. 測試 1/25~2/12\n2. 驗收 2/19~3/5\n請大家配合") == [
        ("測試", "01-25", "02-12", True), ("驗收", "02-19", "03-05", True)]


@pytest.mark.parametrize("text", [
    "報名期間 1/1-1/10\n活動期間 2/1-2/5\n春季路跑",
    "春季展覽\n展期:1/25-2/12\n地點:高雄展覽館",
])
def test_periods_of_one_event_are_not_separate_events(text):
    assert len(parse_capture(text, NOW, 60, [])) == 1
