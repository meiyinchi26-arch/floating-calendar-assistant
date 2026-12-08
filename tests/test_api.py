import json
from pathlib import Path

import pytest

from core import api

CASES = json.loads((Path(__file__).parent / "golden" / "parse_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=range(len(CASES)))
def test_golden_cases(case):
    """The Android tests check the same file. After an intended change run tools/update_golden.py."""
    assert json.loads(api.parse(case["text"], case["now"])) == case["expected"]


def test_blank_text_gives_no_events():
    assert api.parse("  \n ") == "[]"


def test_default_reference_time_is_now():
    from core.services.date_parser import now_in_timezone
    before = now_in_timezone("Asia/Taipei").date().isoformat()
    found = json.loads(api.parse("今天下午三點開會"))[0]["date"]
    assert found in (before, now_in_timezone("Asia/Taipei").date().isoformat())


def test_number_of_events_is_limited():
    text = "2026-12-05\n" + "\n".join(f"{8 + i // 4:02d}:{i % 4 * 15:02d} Event {i}" for i in range(40))
    assert len(json.loads(api.parse(text, "2026-11-18T09:30"))) == 30
