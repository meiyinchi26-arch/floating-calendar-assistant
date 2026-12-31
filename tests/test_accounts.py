"""Several Google accounts: what is kept for each, and that nothing of one is used with another."""
import json

import pytest

import config
from auth import accounts as accounts_module
from auth.accounts import Accounts
from auth.google_auth import AuthError, KeyringTokenStore
from core.storage.guest_book import GuestBook
from desktop.settings import Settings

A, B = "me@example.com", "work@example.org"


class Vault:
    """Stands in for the Windows Credential Manager: one entry per account."""

    def __init__(self, **entries):
        self.entries = entries

    def __call__(self, account):
        vault = self

        class Store:
            def load(self): return vault.entries.get(account)
            def save(self, token): vault.entries[account] = token
            def clear(self): vault.entries.pop(account, None)
        return Store()


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "app_data_dir", lambda: tmp_path)
    return tmp_path


def signs_in(monkeypatch, asked=None, token="new"):
    def sign_in(self, account=""):
        if asked is not None:
            asked.append(account)
        self._store.save(token)
        return "creds"
    monkeypatch.setattr(accounts_module.GoogleAuth, "sign_in", sign_in)


def test_each_account_keeps_its_token_calendar_and_guests(data, monkeypatch):
    vault, settings = Vault(), Settings()
    accounts = Accounts(settings, vault)
    for email, token, calendar in ((A, "ta", "family"), (B, "tb", "team")):
        signs_in(monkeypatch, token=token)
        accounts.add(accounts.sign_in(lambda creds, e=email: e.upper()))       # addresses are compared in lower case
        accounts.choose_calendar(calendar)
        accounts.guest_book().add_used([f"friend-of-{email}"])
    assert vault.entries == {A: "ta", B: "tb"} and accounts.current == B
    accounts.select(A)
    accounts.write_to(settings)
    settings.save(data / "settings.json")

    again = Accounts(Settings.load(data / "settings.json"), vault)
    assert again.emails == [A, B] and again.current == A and again.calendar_id() == "family"
    assert [s.email for s in again.guest_book().suggest("friend")] == [f"friend-of-{A}"]
    again.select(B)
    assert again.calendar_id() == "team"
    assert [s.email for s in again.guest_book().suggest("friend")] == [f"friend-of-{B}"]
    assert "ta" not in json.loads((data / "settings.json").read_text(encoding="utf-8")).values()   # tokens stay out of it


def test_the_sign_in_of_an_earlier_version_becomes_the_first_account(data):
    GuestBook(data / "guest_book.json").add_used(["amy@example.com"])
    vault, settings = Vault(**{"": "old token"}), Settings(calendar_id="family")
    accounts = Accounts(settings, vault)
    assert accounts.current == "" and accounts.calendar_id() == "family"
    accounts.add(accounts.name_old_sign_in(A))
    assert vault.entries == {A: "old token"} and accounts.calendar_id() == "family"
    assert [s.email for s in accounts.guest_book().suggest("amy")] == ["amy@example.com"]
    accounts.add(B)
    assert accounts.calendar_id() == "primary" and accounts.guest_book().suggest("amy") == []


def test_the_token_goes_to_the_account_chosen_in_the_browser_not_the_proposed_one(data, monkeypatch):
    vault, asked = Vault(**{A: "ta"}), []
    signs_in(monkeypatch, asked)
    assert Accounts(Settings(accounts=[A], account=A), vault).sign_in(lambda creds: B, A) == B
    assert asked == [A] and vault.entries == {A: "ta", B: "new"}


def test_nothing_is_saved_when_the_account_cannot_be_told(data, monkeypatch):
    vault = Vault(**{A: "ta"})
    signs_in(monkeypatch)

    def identify(creds):
        raise AuthError("offline")
    with pytest.raises(AuthError):
        Accounts(Settings(accounts=[A]), vault).sign_in(identify)
    assert vault.entries == {A: "ta"}


def test_removing_an_account_selects_another_one(data):
    accounts = Accounts(Settings(accounts=[A, B], account=B, calendar_ids={B: "team"}), Vault())
    accounts.remove(B)
    assert accounts.current == A and accounts.calendar_id() == "primary"
    accounts.remove(A)
    assert accounts.current == "" and accounts.emails == []
    accounts.add(B)
    assert accounts.calendar_id() == "primary"                # not the one from before it was signed out


def test_guest_suggestions_of_all_accounts_are_cleared(data):
    accounts = Accounts(Settings(accounts=[A, B], account=A), Vault())
    for email in (A, B):
        accounts.select(email)
        accounts.guest_book().add_used(["amy@example.com"])
    accounts.remove(B)
    accounts.clear_guests()
    assert list(data.glob("guest_book*")) == []


@pytest.mark.parametrize("bad", [None, "x", 3, [1, None, ""], {"a": 1}])
def test_damaged_settings_start_without_accounts(data, bad):
    accounts = Accounts(Settings(accounts=bad, account="?", calendar_ids=bad), Vault())
    assert accounts.emails == [] and accounts.current == ""


def test_windows_entries_are_separate_and_the_old_one_is_still_found(monkeypatch):
    import sys
    import types
    saved = {}
    fake = types.SimpleNamespace(get_password=lambda s, u: saved.get((s, u)),
                                 set_password=lambda s, u, p: saved.__setitem__((s, u), p),
                                 delete_password=lambda s, u: saved.pop((s, u)))
    monkeypatch.setitem(sys.modules, "keyring", fake)
    KeyringTokenStore().save("old")
    KeyringTokenStore(A).save("a")
    assert saved[(config.APP_ID, "google_oauth_token")] == "old"
    assert KeyringTokenStore(A).load() == "a" and KeyringTokenStore(B).load() is None
    KeyringTokenStore(A).clear()
    assert KeyringTokenStore().load() == "old"
