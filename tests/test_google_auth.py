import json

import pytest

from auth.google_auth import AuthError, GoogleAuth, NotConfiguredError


class MemStore:
    def __init__(self, value=None):
        self.value, self.cleared = value, False

    def load(self):
        return self.value

    def save(self, token_json):
        self.value = token_json

    def clear(self):
        self.value, self.cleared = None, True


def auth(tmp_path, store=None, secret=None):
    path = tmp_path / "credentials.json"
    if secret is not None:
        path.write_text(secret, encoding="utf-8")
    return GoogleAuth(path, store or MemStore())


def test_missing_credentials_file_gives_setup_hint(tmp_path):
    a = auth(tmp_path)
    assert not a.has_client_secret()
    with pytest.raises(NotConfiguredError, match="GOOGLE_SETUP"):
        a.sign_in()


def test_web_client_type_is_rejected(tmp_path):
    with pytest.raises(NotConfiguredError, match="Desktop"):
        auth(tmp_path, secret=json.dumps({"web": {}})).sign_in()


def test_invalid_json_is_rejected(tmp_path):
    with pytest.raises(NotConfiguredError, match="valid JSON"):
        auth(tmp_path, secret="{oops").sign_in()


def test_not_signed_in_without_token(tmp_path):
    a = auth(tmp_path)
    assert a.get_credentials() is None and not a.is_signed_in()


def test_corrupted_token_is_discarded(tmp_path):
    store = MemStore("not json")
    assert auth(tmp_path, store).get_credentials() is None and store.cleared


def test_valid_unexpired_token_is_returned_without_network(tmp_path):
    import datetime as dt
    token = {"token": "ya29.x", "refresh_token": "r", "client_id": "id", "client_secret": "s",
             "token_uri": "https://oauth2.googleapis.com/token",
             "scopes": ["https://www.googleapis.com/auth/calendar.events",
                        "https://www.googleapis.com/auth/calendar.calendarlist.readonly"],
             "expiry": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    creds = auth(tmp_path, MemStore(json.dumps(token))).get_credentials()
    assert creds is not None and creds.valid


def test_expired_token_without_refresh_token_requires_sign_in(tmp_path):
    token = {"token": "old", "client_id": "id", "client_secret": "s",
             "token_uri": "https://oauth2.googleapis.com/token", "expiry": "2020-01-01T00:00:00Z",
             "scopes": ["https://www.googleapis.com/auth/calendar.events"]}
    store = MemStore(json.dumps(token))
    assert auth(tmp_path, store).get_credentials() is None and store.cleared


def test_sign_out_clears_store(tmp_path):
    store = MemStore("not json")
    auth(tmp_path, store).sign_out()
    assert store.value is None
