"""Shared fixtures: a fixed reference time keeps every date test reproducible."""
import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TAIPEI = dt.timezone(dt.timedelta(hours=8), "Asia/Taipei")
# Wednesday 2026-11-18 09:30 Asia/Taipei: Thu 19, Fri 20, Sat 21, Sun 22, Mon 23, Tue 24, Wed 25.
NOW = dt.datetime(2026, 11, 18, 9, 30, tzinfo=TAIPEI)


@pytest.fixture
def now() -> dt.datetime:
    return NOW
