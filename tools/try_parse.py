"""Try the parser without the app (no Qt, no Google). Usage, from the project folder:

    python tools\\try_parse.py tools\\sample_timeline.txt          # parse a text file
    python tools\\try_parse.py                                     # paste text, then Ctrl+Z and Enter (Windows)
    python tools\\try_parse.py --now 2026-11-18T09:30 file.txt      # fixed reference time
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config  # noqa: E402
from core.services.date_parser import get_timezone  # noqa: E402
from core.services.timeline_parser import parse_events  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("--now", help="reference time, e.g. 2026-11-18T09:30 (default: now)")
    args = ap.parse_args()
    tz = get_timezone(config.DEFAULT_TIMEZONE)
    now = dt.datetime.fromisoformat(args.now).replace(tzinfo=tz) if args.now else dt.datetime.now(tz)
    text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    events = parse_events(text, now)
    print(f"{len(events)} event(s)  (reference time {now:%Y-%m-%d %H:%M})\n")
    for i, e in enumerate(events, 1):
        end = e.end_time.strftime("%H:%M") if e.end_time else "not specified"
        print(f"Event {i}: {e.title or '(no title)'}")
        print(f"  date      {e.date or 'not found'}")
        print(f"  start     {e.start_time.strftime('%H:%M') if e.start_time else 'not found'}")
        print(f"  end       {end}")
        print(f"  location  {e.location or 'not specified'}")
        print(f"  confirm   {', '.join(sorted(e.ambiguous_fields)) or '-'}   confidence {e.confidence}")
        for w in e.warnings:
            print(f"  ! {w}")
        print(f"  source    {e.source_text!r}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
