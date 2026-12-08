import random
import string

from core.services.event_parser import parse_event

PIECES = ["11/25", "12/3", "下午", "三點", "半", "到", "~", "-", "at", "PM", "next", "Friday", "週", "下", "在", "於",
          "地點:", "location:", "開會", "meeting", "3", "15:30", "0", "99", "2026年", "月", "日", "、", ",", "。", "\n",
          "tomorrow", "in", "days", "後", "十", "兩", "o'clock", "noon", "midnight", "of", "Nov", "2/30", "99/99",
          "每週", "全天", "(", ")", "😀", "\u3000", "：", "００"]


def test_random_text_never_crashes(now):
    rng = random.Random(1234)
    for _ in range(1500):
        text = "".join(rng.choice(PIECES) if rng.random() < 0.7 else rng.choice(string.printable + "週點") 
                       for _ in range(rng.randint(1, 14)))
        event = parse_event(text, now)
        assert 0.0 <= event.confidence <= 1.0
        if event.start_time and event.end_time:
            assert event.end_time > event.start_time
