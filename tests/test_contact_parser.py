from core.services.contact_parser import find_emails, find_urls, is_valid_email, parse_guest_list


def test_find_urls_strips_trailing_punctuation_and_cjk():
    text = "連結: https://meet.google.com/ixa-xshe-otc, 請準時。 or www.example.com/a?b=1."
    assert [u for u, _ in find_urls(text)] == ["https://meet.google.com/ixa-xshe-otc", "www.example.com/a?b=1"]


def test_url_span_matches_text():
    text = "see https://zoom.us/j/123456789?pwd=abc."
    (url, (s, e)), = find_urls(text)
    assert text[s:e] == url == "https://zoom.us/j/123456789?pwd=abc"


def test_find_emails():
    text = "請 amy@example.com, bob.lee+x@corp.com.tw. 參加 @Starbucks"
    assert [e for e, _ in find_emails(text)] == ["amy@example.com", "bob.lee+x@corp.com.tw"]


def test_is_valid_email():
    assert is_valid_email("a@b.co") and is_valid_email("first.last+tag@sub.example.org")
    for bad in ("a@b", "@b.com", "a b@c.com", "a@b..com", "a@@b.com", "", "a@b.c"):
        assert not is_valid_email(bad), bad


def test_parse_guest_list_splits_dedupes_and_reports_invalid():
    valid, invalid = parse_guest_list("amy@example.com; Bob@Corp.com、amy@example.com  carol@x.org, oops, d@e")
    assert valid == ["amy@example.com", "Bob@Corp.com", "carol@x.org"] and invalid == ["oops", "d@e"]
    assert parse_guest_list("") == ([], []) and parse_guest_list("  ,; ") == ([], [])
