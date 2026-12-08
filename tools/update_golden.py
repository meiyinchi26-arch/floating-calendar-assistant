"""Rewrite the expected results in tests/golden/parse_cases.json after an intended change of the parsing rules.

    python tools/update_golden.py        # then review the difference with git diff

The Windows tests and the Android tests both check this file, so the two apps cannot drift apart.
To add a case, append {"now": "...", "text": "..."} to the file and run this.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import api  # noqa: E402

PATH = ROOT / "tests" / "golden" / "parse_cases.json"


def main() -> None:
    cases = json.loads(PATH.read_text(encoding="utf-8"))
    for case in cases:
        case["expected"] = json.loads(api.parse(case["text"], case["now"]))
    PATH.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(cases)} cases written")


if __name__ == "__main__":
    main()
