import datetime as dt
import json

from core.services.contact_parser import insert_guest, token_at
from core.storage.guest_book import MAX_ENTRIES, GuestBook

D = dt.date


def book(tmp_path):
    return GuestBook(tmp_path / "gb.json")


def test_used_people_rank_by_frequency_then_persist(tmp_path):
    b = book(tmp_path)
    b.add_used(["amy@example.com"], D(2026, 11, 1))
    b.add_used(["bob@example.com", "amy@example.com"], D(2026, 11, 2))
    assert [s.email for s in b.suggest("")] == ["amy@example.com", "bob@example.com"]
    assert [s.email for s in GuestBook(tmp_path / "gb.json").suggest("")] == ["amy@example.com", "bob@example.com"]


def test_prefix_beats_substring_and_matches_names(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([("lamy@x.com", "", 50), ("amy@x.com", "Amy Lin", 1), ("zed@x.com", "Tom Amy-son", 9),
                      ("wang@x.com", "王小明", 2)])
    # prefix matches first (more frequent before less frequent), substring-only match last
    assert [s.email for s in b.suggest("am")] == ["zed@x.com", "amy@x.com", "lamy@x.com"]
    assert [s.email for s in b.suggest("lin")] == ["amy@x.com"]  # last-name word prefix
    assert [s.email for s in b.suggest("小明")] == ["wang@x.com"]  # Chinese substring
    assert b.suggest("AMY") == b.suggest("amy")                 # case-insensitive


def test_exclude_and_limit(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([(f"p{i}@x.com", "", i) for i in range(20)])
    assert len(b.suggest("p")) == 8 and len(b.suggest("p", limit=3)) == 3
    assert "p19@x.com" not in [s.email for s in b.suggest("p", exclude=["P19@X.com"])]


def test_calendar_merge_is_idempotent_and_keeps_first_name(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([("amy@x.com", "Amy Lin", 4)])
    b.merge_calendar([("amy@x.com", "Other", 4)])
    data = json.loads((tmp_path / "gb.json").read_text(encoding="utf-8"))
    assert data["amy@x.com"]["seen"] == 4 and data["amy@x.com"]["name"] == "Amy Lin"


def test_invited_through_app_outranks_merely_seen(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([("seen@x.com", "", 2)])
    b.add_used(["used@x.com"])
    assert b.suggest("")[0].email == "used@x.com"


def test_invalid_emails_ignored_and_label(tmp_path):
    b = book(tmp_path)
    b.add_used(["not-an-email", "a@b"])
    b.merge_calendar([("bad", "X", 1), ("ok@x.com", "Ok Person", 1)])
    assert len(b) == 1 and b.suggest("")[0].label == "Ok Person  <ok@x.com>"


def test_corrupt_file_starts_empty_and_clear_deletes(tmp_path):
    (tmp_path / "gb.json").write_text("{oops", encoding="utf-8")
    b = book(tmp_path)
    assert len(b) == 0
    b.add_used(["a@b.co"])
    b.clear()
    assert len(b) == 0 and not (tmp_path / "gb.json").exists()


def test_cap_keeps_most_valuable(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([(f"p{i}@x.com", "", i + 1) for i in range(MAX_ENTRIES + 20)])
    assert len(b) == MAX_ENTRIES and b.suggest("p0@x.com") == []


def test_token_at():
    text = "amy@x.com, bo, carl@y.com"
    assert token_at(text, 13) == (11, 13, "bo")
    assert token_at(text, 12) == (11, 13, "bo")               # cursor inside the word
    assert token_at("", 0) == (0, 0, "") and token_at("amy@x.com, ", 11) == (11, 11, "")
    assert token_at("a、b", 3)[2] == "b"


def test_insert_guest_replaces_current_entry_only():
    assert insert_guest("am", 2, "amy@x.com") == ("amy@x.com, ", 11)
    text = "amy@x.com, bo, carl@y.com"
    new, cur = insert_guest(text, 13, "bob@z.com")
    assert new == "amy@x.com, bob@z.com, carl@y.com" and new[:cur] == "amy@x.com, bob@z.com, "
    assert insert_guest("amy@x.com, ", 11, "b@z.com")[0] == "amy@x.com, b@z.com, "


def test_domain_text_in_the_middle_does_not_match(tmp_path):
    b = book(tmp_path)
    b.merge_calendar([("bob@example.com", "Bob Chen", 3), ("amy@corp.com", "Amy", 1)])
    assert [s.email for s in b.suggest("am")] == ["amy@corp.com"]     # "am" inside "example" is ignored
    assert [s.email for s in b.suggest("corp")] == ["amy@corp.com"]    # but a domain *start* matches
    assert [s.email for s in b.suggest("exam")] == ["bob@example.com"]
