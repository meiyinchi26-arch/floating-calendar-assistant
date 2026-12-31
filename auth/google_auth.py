"""Google OAuth 2.0 (desktop / loopback flow) with the refresh token kept in Windows Credential Manager.

Nothing secret is logged or hardcoded: the OAuth *client* file (credentials.json) is supplied by the
user, and the resulting *token* is stored with ``keyring`` (Windows Credential Manager).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional, Protocol

import config

log = logging.getLogger(__name__)
_TOKEN_USER = "google_oauth_token"
_NO_LIBRARIES = "This copy of the program is incomplete: its Google sign-in part could not be loaded. Please install it again."


class AuthError(Exception):
    """Authentication problem; the message is safe to show to the user."""


class NotConfiguredError(AuthError):
    """The OAuth client file (credentials.json) is missing or invalid."""


class TokenStore(Protocol):
    def load(self) -> Optional[str]: ...
    def save(self, token_json: str) -> None: ...
    def clear(self) -> None: ...


class KeyringTokenStore:
    """Stores the token JSON of one account in Windows Credential Manager (via keyring).

    Without an account it is the entry of versions before 1.3, which knew a single, nameless sign-in.
    """

    def __init__(self, account: str = "") -> None:
        self._service = f"{config.APP_ID}:{account}" if account else config.APP_ID

    def load(self) -> Optional[str]:
        try:
            import keyring
            return keyring.get_password(self._service, _TOKEN_USER)
        except Exception as exc:  # noqa: BLE001 - backends raise assorted errors
            log.warning("Credential store unavailable (%s)", type(exc).__name__)
            return None

    def save(self, token_json: str) -> None:
        try:
            import keyring
            keyring.set_password(self._service, _TOKEN_USER, token_json)
        except Exception as exc:  # noqa: BLE001
            raise AuthError(f"Could not save the sign-in securely ({type(exc).__name__}).") from exc

    def clear(self) -> None:
        try:
            import keyring
            keyring.delete_password(self._service, _TOKEN_USER)
        except Exception:  # noqa: BLE001 - nothing stored is fine
            pass


class MemoryTokenStore:
    """Holds a new sign-in until it is known which account it belongs to."""

    def __init__(self) -> None:
        self._value: Optional[str] = None

    def load(self) -> Optional[str]:
        return self._value

    def save(self, token_json: str) -> None:
        self._value = token_json

    def clear(self) -> None:
        self._value = None


class GoogleAuth:
    """Sign-in, silent token refresh and sign-out."""

    def __init__(self, client_secret_path: Optional[Path] = None, store: Optional[TokenStore] = None,
                 scopes: tuple[str, ...] = config.GOOGLE_SCOPES) -> None:
        self._explicit_path = client_secret_path     # tests / callers may pin one file; otherwise search
        self._store = store or KeyringTokenStore()
        self._scopes = list(scopes)

    @property
    def client_secret_path(self) -> Path:
        """The credentials.json in use: %APPDATA% first, then next to the program; the first one is where to put it."""
        if self._explicit_path is not None:
            return self._explicit_path
        candidates = config.client_secret_candidates()
        return next((c for c in candidates if c.is_file()), candidates[0])

    @property
    def _secret_path(self) -> Path:
        return self.client_secret_path

    def has_client_secret(self) -> bool:
        return self._secret_path.is_file()

    def _check_client_secret(self) -> None:
        if not self.has_client_secret():
            raise NotConfiguredError(
                f"Google credentials not found. Put credentials.json in {self._secret_path.parent} "
                "(see docs/GOOGLE_SETUP.md).")
        try:
            data = json.loads(self._secret_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise NotConfiguredError("credentials.json is not valid JSON.") from exc
        if "installed" not in data:
            raise NotConfiguredError(
                "credentials.json is not a Desktop-app OAuth client (it must contain \"installed\"). "
                "Create the client as application type 'Desktop app'.")

    def _load(self) -> Optional[Any]:
        raw = self._store.load()
        if not raw:
            return None
        try:
            from google.oauth2.credentials import Credentials
        except ImportError as exc:         # a broken program, not a broken sign-in: keep the token
            log.error("Google sign-in libraries could not be loaded: %s", exc)
            raise AuthError(_NO_LIBRARIES) from exc
        try:
            return Credentials.from_authorized_user_info(json.loads(raw), self._scopes)
        except Exception:  # noqa: BLE001 - corrupted or scope-mismatched token
            log.warning("Stored Google sign-in is unreadable; it will be discarded")
            self._store.clear()
            return None

    def get_credentials(self) -> Optional[Any]:
        """Return valid credentials (refreshing an expired access token), or None if sign-in is needed."""
        creds = self._load()
        if creds is None:
            return None
        if creds.valid:
            return creds
        if creds.refresh_token:
            try:
                from google.auth.exceptions import RefreshError, TransportError
                from google.auth.transport.requests import Request
                try:
                    creds.refresh(Request())
                except RefreshError:
                    log.info("Refresh token rejected; sign-in required")
                    self._store.clear()
                    return None
                except TransportError as exc:
                    raise AuthError("Could not reach Google to refresh the sign-in. Check your network.") from exc
                self._store.save(creds.to_json())
                return creds
            except ImportError as exc:
                raise AuthError("Google auth libraries are not installed.") from exc
        self._store.clear()
        return None

    def is_signed_in(self) -> bool:
        try:
            return self.get_credentials() is not None
        except AuthError:
            return False

    def sign_in(self, account: str = "") -> Any:
        """Open the browser consent screen and store the token. Blocks until done: run in a worker thread.

        Google proposes ``account`` if given; otherwise it lets the user choose one, even if only one is signed in there.
        """
        self._check_client_secret()
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            log.error("Google sign-in libraries could not be loaded: %s", exc)
            raise AuthError(_NO_LIBRARIES) from exc
        flow = InstalledAppFlow.from_client_secrets_file(str(self._secret_path), self._scopes)
        try:
            creds = flow.run_local_server(
                port=0, open_browser=True, timeout_seconds=config.OAUTH_TIMEOUT_SECONDS,
                **({"login_hint": account} if account else {"prompt": "select_account consent"}),
                authorization_prompt_message="", success_message="Signed in. You can close this tab.")
        except Exception as exc:  # noqa: BLE001
            raise AuthError(f"Google sign-in did not complete ({type(exc).__name__}). Please try again.") from exc
        if creds is None:
            raise AuthError("Google sign-in was cancelled or timed out.")
        granted = set(creds.scopes or [])
        if not set(self._scopes) <= granted:
            raise AuthError("Not all requested permissions were granted. Sign in again and allow calendar access.")
        self._store.save(creds.to_json())
        log.info("Google sign-in completed")
        return creds

    def sign_out(self) -> None:
        try:
            creds = self._load()
        except AuthError:                  # it cannot be revoked at Google, but is still forgotten here
            creds = None
        if creds is not None and getattr(creds, "token", None):
            try:  # best effort: revoke at Google, then forget locally
                import requests
                requests.post("https://oauth2.googleapis.com/revoke", params={"token": creds.token},
                              headers={"content-type": "application/x-www-form-urlencoded"}, timeout=5)
            except Exception:  # noqa: BLE001
                pass
        self._store.clear()
