"""Independent second acceptance batch. Never print individual answers while tuning."""
import json
import os
import re
import unicodedata
from pathlib import Path

import pytest

from tests.test_parser_tw import DATA, evaluate

BATCH = json.loads(Path(__file__).with_name("parser_tw_blind_v2.json").read_text(encoding="utf-8"))


def _canonical(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def test_blind_batch_is_independent():
    for key in ("timezone", "now", "duration_minutes"):
        assert BATCH[key] == DATA[key]
    rows = BATCH["cases"]
    assert len(rows) == 100
    assert len({r["id"] for r in rows}) == len(rows)
    prior = {_canonical(r["text"]) for r in DATA["cases"]}
    texts = {_canonical(r["text"]) for r in rows}
    assert len(texts) == len(rows) and not texts.intersection(prior)
    assert all(r["split"] == "blind_v2" and not r["ambiguity"] and r["event_count"] == len(r["events"])
               for r in rows)
    fields = {"date", "start", "end_date", "end", "location", "title", "confirm_location"}
    assert all(set(e) == fields for r in rows for e in r["events"])


def test_blind_v2():
    failures = []
    for row in BATCH["cases"]:
        try:
            diff = evaluate(row)
        except Exception as exc:
            diff = {"exception": type(exc).__name__}
        if diff:
            failures.append((row["id"], row["category"], row["text"], diff))
    correct = len(BATCH["cases"]) - len(failures)
    summary = f"blind_v2: {correct}/100 ({correct}%)"
    print(summary)
    if os.getenv("FCA_FINAL_REVIEW") == "1":
        for failure in failures:
            print(json.dumps(failure, ensure_ascii=False))
    if correct < 90:
        pytest.fail(summary, pytrace=False)
