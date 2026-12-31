"""The application controller: wires hotkey -> capture -> local parsing -> preview -> Google Calendar.

It lives in a function so that Qt and the Windows-only modules are imported lazily (and so tests can build it
with stand-ins for the Windows parts).
"""
from __future__ import annotations

import logging
import sys
import threading
import uuid

import config

log = logging.getLogger("floating_calendar")


def build_controller_class():
    from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from auth.accounts import Accounts
    from auth.google_auth import AuthError

    from desktop.clipboard import (
        CaptureResult, CaptureStatus, SelectionCapturer, Win32ClipboardBackend, Win32KeySender,
    )
    from desktop.hotkey import HotkeyError, HotkeyManager
    from desktop.window_manager import WindowManager
    from core.models.calendar_event import CalendarEvent
    from core.models.event_colors import normalize as normalize_color
    from core.services import capture_parser, conflicts, event_parser, similar
    from core.services.calendar_service import (
        CalendarAuthError, CalendarError, CalendarService, build_google_service,
    )
    from core.services.date_parser import DateParserError, now_in_timezone
    from core.services.event_validator import apply_defaults, validate
    from desktop.autostart import AUTOSTART_FLAG, Autostart
    from desktop.settings import Settings
    from ui.floating_widget import AppState, FloatingWidget
    from ui.settings_dialog import SettingsDialog
    from ui.styles import STYLESHEET, make_app_icon

    class Controller(QObject):
        """Wires hotkey -> capture -> local parse -> editable preview (slow work runs in threads)."""

        _capture_done = Signal(object)
        _parse_done = Signal(int, object, str)
        _google_ready = Signal(int, bool, object, str)   # account switch number, signed_in, calendars|None, error
        _signin_done = Signal(str, str)               # error ('' = success), the account
        _old_signin_named = Signal(int, str)          # the account of a sign-in from before there were several
        _create_progress = Signal(object)             # one BatchResult as soon as it is known
        _create_finished = Signal(object)             # list of BatchResult when the run is over
        _guests_harvested = Signal(object, object)    # guest book, [(email, name, count)] from recent events
        _conflicts_found = Signal(int, object)        # check id, conflicts.Report (None = could not check)

        _similar_found = Signal(int, object)          # search id, {key: [similar.Match]} (None = could not search)

        def __init__(self, app: QApplication, settings: Settings) -> None:
            super().__init__()
            self._settings = settings
            self._busy = False
            self._request_id = 0
            self._nonce = uuid.uuid4().hex     # one per capture: retries reuse it, so no duplicates
            self._signed_in = False
            self._calendars: list = []
            self._google_busy = False
            self._signing_in = False
            self._account_no = 0               # changes with the account, to drop late answers for the previous one
            self._creating = False
            self._create_after_signin = False
            self._harvested: set[str] = set()  # accounts whose recent events were read for guests: once per run
            self._creating_events: dict[int, object] = {}
            self._moved_from: dict[int, object] = {}   # event key -> old day and time named in the text
            self._create_total = 0
            self._create_done_count = 0
            self._settings_dialog = None
            self._conflict_id = 0
            self._conflicts_checked = None     # what the last check was for: [(key, span)]
            self._similar_id = 0
            self._similar_checked = None       # what the last search was for
            self._conflict_timer = QTimer(self)
            self._conflict_timer.setSingleShot(True)
            self._conflict_timer.setInterval(700)   # wait until the typing stops
            self._conflict_timer.timeout.connect(self._check_conflicts)
            self._conflict_timer.timeout.connect(self._find_similar)
            self.autostart = Autostart()
            icon = make_app_icon()
            app.setWindowIcon(icon)            # the settings window and message boxes
            self.accounts = Accounts(settings)
            self._bind_account()

            self.widget = FloatingWidget(icon)
            self.widget.set_default_duration(settings.default_duration_minutes)
            self.widget.set_guest_provider(lambda *a, **k: self.guest_book.suggest(*a, **k))
            self.widget.dismissed.connect(self._on_dismissed)
            self.widget.edited.connect(self._revalidate)
            self.widget.confirm_requested.connect(self._on_confirm)
            self.widget.connect_requested.connect(self._on_connect)
            self.widget.calendar_changed.connect(self._on_calendar_changed)
            self.widget.account_changed.connect(self._on_account_changed)
            self.widget.add_account_requested.connect(self._on_add_account)
            self.widget.set_accounts(self.accounts.emails, self.accounts.current)
            self.widget.open_link_requested.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))

            self.windows = WindowManager()
            self.capturer = SelectionCapturer(Win32ClipboardBackend(), Win32KeySender())
            self._capture_done.connect(self._on_capture_done, Qt.QueuedConnection)
            self._parse_done.connect(self._on_parse_done, Qt.QueuedConnection)
            self._google_ready.connect(self._on_google_ready, Qt.QueuedConnection)
            self._signin_done.connect(self._on_signin_done, Qt.QueuedConnection)
            self._old_signin_named.connect(self._on_old_signin_named, Qt.QueuedConnection)
            self._create_progress.connect(self._on_create_progress, Qt.QueuedConnection)
            self._create_finished.connect(self._on_create_finished, Qt.QueuedConnection)
            self._guests_harvested.connect(self._on_guests_harvested, Qt.QueuedConnection)
            self._conflicts_found.connect(self._on_conflicts_found, Qt.QueuedConnection)

            self._similar_found.connect(self._on_similar_found, Qt.QueuedConnection)

            self.hotkeys = HotkeyManager(self)
            self.hotkeys.triggered.connect(self._on_hotkey)

            self.tray = QSystemTrayIcon(icon, self)
            self.tray.setToolTip(f"{config.APP_NAME} ({settings.hotkey})")
            menu = QMenu()
            menu.addAction("Settings…", self._on_settings)
            menu.addSeparator()
            menu.addAction("Add Google account…", self._on_add_account)
            self._sign_out_menu = menu.addMenu("Sign out of Google")
            self._fill_sign_out_menu()
            menu.addAction("Clear guest suggestions", self._on_clear_guests)
            menu.addSeparator()
            menu.addAction("Quit", app.quit)
            self.tray.setContextMenu(menu)
            self.tray.show()
            self._menu = menu

        # -- lifecycle ------------------------------------------------------
        def start(self) -> None:
            try:
                self.hotkeys.register(self._settings.hotkey)
                if AUTOSTART_FLAG not in sys.argv:      # stay quiet when launched at login
                    self.tray.showMessage(config.APP_NAME, f"Select text and press {self._settings.hotkey}.")
            except HotkeyError as exc:
                log.error("Hotkey registration failed: %s", exc)
                self.tray.showMessage(config.APP_NAME, f"Hotkey unavailable: {exc}",
                                      QSystemTrayIcon.Warning, 8000)
            threading.Thread(target=event_parser.warm_up, daemon=True).start()
            self._refresh_autostart_path()

        def _refresh_autostart_path(self) -> None:
            """If the app folder moved, the Run entry points at a dead path: repoint it."""
            try:
                if self.autostart.is_enabled() and not self.autostart.is_current():
                    self.autostart.set_enabled(True)
            except OSError:
                log.exception("Could not refresh the start-with-Windows entry")

        # -- settings -------------------------------------------------------
        @Slot()
        def _on_settings(self) -> None:
            if self._settings_dialog is not None:      # already open: bring it forward
                self._settings_dialog.raise_()
                self._settings_dialog.activateWindow()
                return
            try:
                enabled = self.autostart.is_enabled()
            except OSError:
                enabled = False
            dialog = SettingsDialog(self._settings, enabled)
            dialog.setStyleSheet(STYLESHEET)
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            self._settings_dialog = dialog
            dialog.finished.connect(lambda _code, d=dialog: self._on_settings_closed(d))
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        def _on_settings_closed(self, dialog) -> None:
            self._settings_dialog = None
            result = dialog.result_value()
            if result is not None:
                self.apply_settings(result.settings, result.start_with_windows)

        def apply_settings(self, new: Settings, start_with_windows: bool) -> None:
            problems: list[str] = []
            old = self._settings
            if new.hotkey != old.hotkey:
                try:
                    self.hotkeys.register(new.hotkey)
                except HotkeyError as exc:
                    problems.append(f"Hotkey not changed: {exc}")
                    new.hotkey = old.hotkey
                    try:
                        self.hotkeys.register(old.hotkey)      # put the previous one back
                    except HotkeyError:
                        log.exception("Could not restore the previous hotkey")
            self._settings = new
            self.accounts.write_to(new)       # the dialog may have been open while the account changed
            self.widget.set_default_duration(new.default_duration_minutes)
            self._conflicts_checked = None
            self._similar_id += 1
            self._similar_checked = None
            if not new.find_similar:
                self.widget.set_similar({})
            if not new.check_conflicts:
                self.widget.set_conflicts({}, [])
            self.tray.setToolTip(f"{config.APP_NAME} ({new.hotkey})")
            try:
                new.save()
            except OSError as exc:
                log.exception("Could not save settings")
                problems.append(f"Settings could not be saved ({exc}); they apply until you quit.")
            try:
                if self.autostart.is_enabled() != start_with_windows or start_with_windows:
                    self.autostart.set_enabled(start_with_windows)
            except OSError as exc:
                log.exception("Could not change start-with-Windows")
                problems.append(f"Start with Windows not changed: {exc}")
            self._notify("; ".join(problems) if problems else "Settings saved.", warn=bool(problems))

        def shutdown(self) -> None:
            self.hotkeys.unregister()
            self.tray.hide()

        # -- capture --------------------------------------------------------
        @Slot()
        def _on_hotkey(self) -> None:
            if self._busy:
                return
            self._busy = True
            # Record the active window and capture BEFORE our window is shown.
            self.windows.remember_foreground(exclude=int(self.widget.winId()))
            threading.Thread(target=self._capture_worker, daemon=True).start()

        def _capture_worker(self) -> None:
            try:
                result = self.capturer.capture()
            except Exception:  # noqa: BLE001
                log.exception("Unexpected capture failure")
                result = CaptureResult(CaptureStatus.ERROR, message="Unexpected error while capturing text.")
            self._capture_done.emit(result)

        @Slot(object)
        def _on_capture_done(self, result: CaptureResult) -> None:
            self._busy = False
            self._request_id += 1
            self._nonce = uuid.uuid4().hex
            self._conflict_id += 1               # drop the answer of a check for the previous text
            self._conflicts_checked = None
            self._similar_id += 1
            self._similar_checked = None
            if result.ok:
                self.widget.begin_parsing(result.text)
                self.widget.set_google_status(*self._google_label())
                self.windows.show_near_cursor(self.widget)
                self._start_parse(self._request_id, result.text)
                self._refresh_google()
            else:
                self.widget.show_error(result.message)
                self.windows.show_near_cursor(self.widget)

        # -- local parsing --------------------------------------------------
        def _start_parse(self, request_id: int, text: str) -> None:
            threading.Thread(target=self._parse_worker, args=(request_id, text), daemon=True).start()

        def _parse_worker(self, request_id: int, text: str) -> None:
            events, error, notices, skipped = [], "", [], []
            try:
                now = now_in_timezone(self._settings.timezone)
                events = capture_parser.parse_capture(text, now, self._settings.default_duration_minutes, notices, skipped)
                if not events:                  # say why the form is empty
                    events = [CalendarEvent(warnings=notices + [no_event_note(skipped)])]
            except DateParserError as exc:
                error = str(exc)
            except Exception:  # noqa: BLE001
                log.exception("Unexpected parse failure")
                error = "Unexpected error while parsing. See app.log."
            self._parse_done.emit(request_id, events, error)

        @Slot(int, object, str)
        def _on_parse_done(self, request_id: int, events, error: str) -> None:
            if request_id != self._request_id or not self.widget.isVisible():
                return  # stale result (window closed or a newer capture started)
            events = list(events or [])[:config.MAX_EVENTS_PER_CAPTURE]
            if not events:
                events = [CalendarEvent()]  # empty form so the user can fill it in manually
            for event in events:
                apply_defaults(event, self._settings.default_duration_minutes, self._settings.reminder_minutes,
                               normalize_color(self._settings.default_color_id))
            self._moved_from = {key: event.moved_from for key, event in enumerate(events)}
            self.widget.show_events(events)
            self._revalidate()
            if len(events) > 1:
                log.info("Parsed %d events", len(events))
            if error:
                self.widget.show_parse_error(error)
            self.windows.keep_on_screen(self.widget)

        @Slot()
        def _revalidate(self):
            """Validate every event still to be created; returns [(key, event, ValidationResult)]."""
            try:
                today = now_in_timezone(self._settings.timezone).date()
            except DateParserError:
                import datetime as dt
                today = dt.date.today()
            checked, results = [], {}
            for key, event, format_errors, acknowledged in self.widget.read_events():
                result = validate(event, today, format_errors, acknowledged)
                results[key] = result
                checked.append((key, event, result))
            self.widget.show_validations(results)
            self._conflict_timer.start()
            return checked

        # -- events already at the same time -----------------------------------------------------------
        def _check_conflicts(self) -> None:
            """Look for events at the same time in all calendars (background thread), unless nothing changed."""
            if not (self._settings.check_conflicts and self._signed_in and self.widget.isVisible()) or self._creating:
                return
            from zoneinfo import ZoneInfo
            try:
                tz = ZoneInfo(self._settings.timezone)
            except Exception:  # noqa: BLE001 - a bad time zone is reported elsewhere
                return
            items = [(key, event) for key, event, _, _ in self.widget.read_events()]
            minutes = self._settings.default_duration_minutes
            wanted = [(key, conflicts.span(event, tz, minutes)) for key, event in items]
            if wanted == self._conflicts_checked:
                return
            self._conflicts_checked = wanted
            self._conflict_id += 1
            threading.Thread(target=self._conflict_worker, args=(self._conflict_id, self.conflict_service, items,
                                                                 self._settings.timezone, minutes), daemon=True).start()

        def _conflict_worker(self, check_id: int, service, items, timezone: str, minutes: int) -> None:
            try:
                report = conflicts.check(service(), items, timezone, minutes)
            except Exception as exc:  # noqa: BLE001 - the check is a help; never stop the user because of it
                log.info("Conflict check failed (%s)", type(exc).__name__)
                report = None
            self._conflicts_found.emit(check_id, report)

        @Slot(int, object)
        def _on_conflicts_found(self, check_id: int, report) -> None:
            if check_id != self._conflict_id or not self.widget.isVisible() or not self._settings.check_conflicts:
                return
            if report is None:
                self._conflicts_checked = None       # try again after the next change
                self.widget.set_conflicts({}, ["your calendars (no connection to Google)"])
                return
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(self._settings.timezone)
            self.widget.set_conflicts({key: [describe_clash(c, tz) for c in found]
                                       for key, found in report.clashes.items()}, report.unchecked,
                                      {key: [c.event_id for c in found] for key, found in report.clashes.items()})

        # -- events with a similar name: maybe this is a new time for one of them ------------------------
        def _find_similar(self) -> None:
            if not (self._settings.find_similar and self._signed_in and self.widget.isVisible()) or self._creating:
                return
            items = [(key, event) for key, event, _, _ in self.widget.read_events()]
            for key, event in items:
                event.moved_from = self._moved_from.get(key)     # the form does not show it
            wanted = [(key, event.title, event.date, event.start_time, event.end_time, event.last_date, event.is_all_day)
                      for key, event in items]
            if wanted == self._similar_checked:
                return
            self._similar_checked = wanted
            self._similar_id += 1
            threading.Thread(target=self._similar_worker, args=(self._similar_id, self.conflict_service, items,
                                                                self._settings.timezone), daemon=True).start()

        def _similar_worker(self, search_id: int, service, items, timezone: str) -> None:
            try:
                found = similar.find(service(), items, timezone)
            except Exception as exc:  # noqa: BLE001 - a help only; never stop the user because of it
                log.info("Search for similar events failed (%s)", type(exc).__name__)
                found = None
            self._similar_found.emit(search_id, found)

        @Slot(int, object)
        def _on_similar_found(self, search_id: int, found) -> None:
            if search_id != self._similar_id or not self.widget.isVisible() or self._creating:
                return
            if found is None:
                self._similar_checked = None         # try again after the next change
                return
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(self._settings.timezone)
            self.widget.set_similar({key: [(m, describe_clash(m.event, tz)) for m in matches]
                                     for key, matches in found.items()})
            self.windows.keep_on_screen(self.widget)

        # -- Google Calendar ------------------------------------------------------
        def _bind_account(self) -> None:
            """Give the current account its own sign-in, calendar client and guest book.

            New objects each time: work that is still running keeps those of the account it was started for.
            """
            google = self.accounts.auth(self.accounts.current)

            def client():
                creds = google.get_credentials()
                if creds is None:
                    raise CalendarAuthError("Please sign in to Google first.")
                return build_google_service(creds)

            self._account_no += 1
            self.google = google
            self.calendar = CalendarService(client)
            # The conflict check and the search for similar events get clients of their own: the one of self.calendar may be busy in another thread.
            self.conflict_service = lambda: CalendarService(client)
            self.guest_book = self.accounts.guest_book()

        def _use_account(self) -> None:
            """The current account changed: nothing that was read from the previous one may stay."""
            self._bind_account()
            self._google_busy = self._signed_in = False
            self._calendars = []
            self._conflict_id += 1
            self._conflicts_checked = None
            self._similar_id += 1
            self._similar_checked = None
            self._save_accounts()
            self._fill_sign_out_menu()
            self.widget.set_accounts(self.accounts.emails, self.accounts.current)
            self.widget.set_calendars([], "primary")
            self.widget.forget_calendar_matches()
            self._show_google_status()

        def _save_accounts(self) -> None:
            self.accounts.write_to(self._settings)
            try:
                self._settings.save()
            except OSError:
                log.warning("Could not save the account or calendar choice")

        def _fill_sign_out_menu(self) -> None:
            self._sign_out_menu.clear()
            for email in self.accounts.emails:
                self._sign_out_menu.addAction(email.replace("&", "&&"), lambda e=email: self._on_sign_out(e))
            self._sign_out_menu.setEnabled(bool(self.accounts.emails))

        def _account_busy(self) -> bool:
            """The account cannot change while events are sent or a sign-in is open in the browser."""
            if self._creating or self._signing_in:
                self._notify("Please wait until the events are sent." if self._creating
                             else "Please finish the sign-in in your browser first.")
                return True
            return False

        @Slot(str)
        def _on_account_changed(self, email: str) -> None:
            if email == self.accounts.current or self._account_busy():
                return
            self.accounts.select(email)
            self._use_account()
            self._refresh_google()
            if self.widget.isVisible():
                self._revalidate()

        def _google_label(self) -> tuple[str, str]:
            if self._google_busy:
                return "busy", "Google Calendar: working…"
            if self._signed_in:
                # In full: the account box may cut off the domain, which tells a work account from a private one.
                return "ok", "Google Calendar: connected" + (f" as {self.accounts.current}" if self.accounts.current else "")
            if not self.google.has_client_secret():
                return "off", "Google Calendar: credentials.json missing (see docs/GOOGLE_SETUP.md)"
            if self.accounts.current:
                return "off", f"Please sign in again: {self.accounts.current}"
            return "off", "Google Calendar: not connected"

        def _show_google_status(self) -> None:
            self.widget.set_google_status(*self._google_label())

        def _refresh_google(self) -> None:
            """Check sign-in silently and load the calendar list (background thread)."""
            if self._google_busy or (self._signed_in and self._calendars):
                return
            self._google_busy = True
            self._show_google_status()
            threading.Thread(target=self._google_worker, daemon=True,
                             args=(self._account_no, self.accounts.current, self.google, self.calendar)).start()

        def _google_worker(self, number: int, account: str, google, calendar) -> None:
            try:
                if not google.is_signed_in():
                    self._google_ready.emit(number, False, None, "")
                    return
                calendar.reset()
                if not account:
                    self._old_signin_named.emit(number, self.accounts.name_old_sign_in(calendar.account_email()))
                    return
                self._google_ready.emit(number, True, calendar.list_calendars(), "")
            except CalendarAuthError:
                self._google_ready.emit(number, False, None, "")
            except (CalendarError, AuthError) as exc:
                self._google_ready.emit(number, True, None, str(exc))
            except Exception:  # noqa: BLE001
                log.exception("Unexpected Google error")
                self._google_ready.emit(number, False, None, "Unexpected Google error. See app.log.")

        @Slot(int, str)
        def _on_old_signin_named(self, number: int, email: str) -> None:
            """The sign-in of an earlier version goes on as the first account."""
            current = number == self._account_no
            selected = self.accounts.current
            self.accounts.add(email)
            if not current:                      # another account was added in the meantime: stay with that one
                self.accounts.select(selected)
                if not selected:                 # the sign-in in the browser is still open
                    self._bind_account()
                self._save_accounts()
                self._fill_sign_out_menu()
                self.widget.set_accounts(self.accounts.emails, self.accounts.current)
                return
            self._use_account()
            self._refresh_google()

        @Slot(int, bool, object, str)
        def _on_google_ready(self, number: int, signed_in: bool, calendars, error: str) -> None:
            if number != self._account_no:
                return                           # about the account that was selected before
            self._google_busy = False
            self._signed_in = signed_in
            if calendars is not None:
                self._calendars = calendars
                self.widget.set_calendars(calendars, self.accounts.calendar_id())
            self._show_google_status()
            if error and self.widget.isVisible():
                self.widget.set_status_detail(AppState.ERROR, error)
            if signed_in and self.widget.isVisible():
                self._conflict_timer.start()
            if (signed_in and calendars and self.accounts.current not in self._harvested
                    and self._settings.suggest_guests_from_calendar):
                self._harvested.add(self.accounts.current)
                threading.Thread(target=self._harvest_worker, args=(self.calendar, self.guest_book), daemon=True).start()

        def _harvest_worker(self, calendar, book) -> None:
            """Read guests of recent events once (read-only) to improve suggestions."""
            try:
                self._guests_harvested.emit(book, calendar.recent_attendees("primary"))
            except Exception as exc:  # noqa: BLE001 - suggestions are optional; never bother the user
                log.info("Guest suggestions from calendar unavailable (%s)", type(exc).__name__)

        @Slot(object, object)
        def _on_guests_harvested(self, book, people) -> None:
            book.merge_calendar(people)

        @Slot()
        def _on_clear_guests(self) -> None:
            self.accounts.clear_guests()
            self.guest_book = self.accounts.guest_book()
            self._notify("Guest suggestions cleared.")

        @Slot(str)
        def _on_calendar_changed(self, calendar_id: str) -> None:
            self.accounts.choose_calendar(calendar_id)
            self._save_accounts()

        @Slot()
        def _on_connect(self) -> None:
            """Sign in with the current account again, or with the first one."""
            self._sign_in(self.accounts.current)

        @Slot()
        def _on_add_account(self) -> None:
            self._sign_in("")

        def _sign_in(self, account: str) -> None:
            if self._account_busy():
                return
            if not self.google.has_client_secret():
                self._notify(f"Put credentials.json in {self.google.client_secret_path.parent} "
                             "(see docs/GOOGLE_SETUP.md), then try again.", warn=True)
                if self.widget.isVisible():
                    self.widget.set_status_detail(AppState.ERROR, "Google credentials.json is missing; see docs/GOOGLE_SETUP.md")
                return
            self._account_no += 1                # a check that is still running would end the "working" state
            self._google_busy = self._signing_in = True
            self._show_google_status()
            if self.widget.isVisible():
                self.widget.set_status_detail(AppState.READY, "complete the sign-in in your browser…")
            threading.Thread(target=self._signin_worker, args=(account,), daemon=True).start()

        def _signin_worker(self, account: str) -> None:
            def identify(creds) -> str:
                return CalendarService(lambda: build_google_service(creds)).account_email()
            try:
                self._signin_done.emit("", self.accounts.sign_in(identify, account))
            except (AuthError, CalendarError) as exc:
                self._signin_done.emit(str(exc), account)
            except Exception:  # noqa: BLE001
                log.exception("Unexpected sign-in failure")
                self._signin_done.emit("Unexpected sign-in error. See app.log.", account)

        @Slot(str, str)
        def _on_signin_done(self, error: str, email: str) -> None:
            self._google_busy = self._signing_in = False
            pending, self._create_after_signin = self._create_after_signin, False
            if error:                            # the current account is as it was
                self._show_google_status()
                self._notify(error, warn=True)
                if self.widget.isVisible():
                    self.widget.show_create_error(error)
                self._refresh_google()
                return
            # Events confirmed for one account are not sent with another one that was chosen in the browser.
            pending = pending and self.accounts.current in ("", email)
            self.accounts.add(email)
            self._use_account()
            self._signed_in = True
            self._show_google_status()
            self._notify(f"Signed in to Google as {email}.")
            self._refresh_google()
            if pending and self.widget.isVisible():
                self._start_create(self._revalidate())     # they may have been edited during the sign-in
            elif self.widget.isVisible():
                self._revalidate()

        def _on_sign_out(self, email: str) -> None:
            if self._account_busy():
                return
            was_current = email == self.accounts.current
            threading.Thread(target=self.accounts.auth(email).sign_out, daemon=True).start()
            self.accounts.remove(email)
            self._harvested.discard(email)
            if was_current:
                self._use_account()
                if self.accounts.current:
                    self._refresh_google()
                if self.widget.isVisible():
                    self._revalidate()
            else:
                self._save_accounts()
                self._fill_sign_out_menu()
                self.widget.set_accounts(self.accounts.emails, self.accounts.current)
            self._notify(f"Signed out of {email}.")

        def _notify(self, message: str, warn: bool = False) -> None:
            self.tray.showMessage(config.APP_NAME, message,
                                  QSystemTrayIcon.Warning if warn else QSystemTrayIcon.Information, 6000)

        # -- confirm / create ------------------------------------------------------
        @Slot()
        def _on_confirm(self) -> None:
            checked = self._revalidate()
            if not checked or not all(r.is_valid for _, _, r in checked) or self._creating or self._google_busy:
                return
            log.info("Confirmed by user: %d event(s)", len(checked))
            if not self._signed_in:
                self._create_after_signin = True       # sign in first, then create automatically
                self._on_connect()
                if not self._google_busy:               # sign-in could not even start
                    self._create_after_signin = False
                return
            self._start_create(checked)

        def _start_create(self, checked) -> None:
            """Create the events of ``checked``, a result of ``_revalidate()``, if all of them are valid."""
            if not checked or not all(r.is_valid for _, _, r in checked):
                return
            items = [(key, event) for key, event, _ in checked]
            updates = self.widget.updates()
            if not self._confirm_sender(items, updates):
                return
            self._creating = True
            self._creating_events = dict(items)
            self._create_total, self._create_done_count = len(items), 0
            self.widget.show_creating()
            # Right after a sign-in the list is not loaded yet: use the calendar chosen last with this account.
            calendar_id = self.widget.calendar_id() if self._calendars else self.accounts.calendar_id()
            threading.Thread(target=self._create_worker, args=(self.calendar, items, calendar_id, self._nonce, updates),
                             daemon=True).start()

        def _confirm_sender(self, items, updates) -> bool:
            """With several accounts, ask before guests get an invitation: they see which address it comes from."""
            guests = list(dict.fromkeys(guest for key, event in items if key not in updates and event.send_invitations
                                        for guest in event.attendees))
            if len(self.accounts.emails) < 2 or not guests:
                return True
            capture = self._request_id
            shown = "\n".join(guests[:8]) + (f"\nand {len(guests) - 8} more" if len(guests) > 8 else "")
            agreed = self._ask(f"Send the invitation{'s' if len(guests) > 1 else ''} as {self.accounts.current}?", shown)
            # Another text may have been captured while the question was open.
            return agreed and capture == self._request_id

        def _ask(self, question: str, detail: str) -> bool:
            box = QMessageBox(QMessageBox.Question, config.APP_NAME, question, QMessageBox.Cancel, self.widget)
            box.setTextFormat(Qt.PlainText)
            box.setInformativeText(detail)
            send = box.addButton("Send", QMessageBox.AcceptRole)
            box.setDefaultButton(QMessageBox.Cancel)
            box.exec()
            return box.clickedButton() is send

        def _create_worker(self, calendar, items, calendar_id: str, nonce: str, updates) -> None:
            try:
                results = calendar.create_events(
                    items, calendar_id, nonce=nonce, timezone=self._settings.timezone,
                    default_duration_minutes=self._settings.default_duration_minutes,
                    on_result=self._create_progress.emit, updates=updates)
            except (AuthError, DateParserError) as exc:     # raised before any event could be sent
                from core.services.calendar_service import BatchResult
                results = [BatchResult(key, error=str(exc), needs_signin=isinstance(exc, AuthError), attempted=False)
                           for key, _ in items]
            except Exception:  # noqa: BLE001
                log.exception("Unexpected failure while creating events")
                from core.services.calendar_service import BatchResult
                results = [BatchResult(key, error="Unexpected error while creating the event. See app.log.",
                                       attempted=False) for key, _ in items]
            self._create_finished.emit(results)

        @Slot(object)
        def _on_create_progress(self, result) -> None:
            self._create_done_count += 1
            if self.widget.isVisible():
                self.widget.show_create_progress(self._create_done_count, self._create_total)

        @Slot(object)
        def _on_create_finished(self, results) -> None:
            self._creating = False
            rows, created_n, existed_n, moved_n = [], 0, 0, 0
            needs_signin = any(r.needs_signin for r in results)
            for r in results:
                if r.created is not None:
                    status = "updated" if r.created.updated else "exists" if r.created.already_existed else "created"
                    created_n += status == "created"
                    existed_n += status == "exists"
                    moved_n += status == "updated"
                    rows.append((r.key, status, "", r.created.html_link))
                    if status == "created":
                        event = self._creating_events.get(r.key)
                        if event is not None:
                            self.guest_book.add_used(event.attendees)    # remember who you invite
                else:
                    rows.append((r.key, "failed" if r.attempted else "skipped", r.error, ""))
            failed = [r for r in results if r.created is None]
            who = f" ({self.accounts.current})" if len(self.accounts.emails) > 1 else ""
            log.info("Calendar run finished: %d created, %d moved, %d already existed, %d not created",
                     created_n, moved_n, existed_n, len(failed))
            if needs_signin:
                self._signed_in = False
                self._show_google_status()
            if self.widget.isVisible():
                if failed and len(results) == 1:
                    self.widget.show_create_error(failed[0].error)       # same wording as a single event
                else:
                    self.widget.show_create_results(rows)
            if failed:
                self._similar_checked = None         # an event to move may have changed: read it again
                self._conflict_timer.start()
                if not self.widget.isVisible():
                    self._notify(failed[0].error or "Some events could not be created.", warn=True)
            elif moved_n:
                self._notify("Event moved in Google Calendar." + who if len(results) == 1
                             else f"{created_n + existed_n} events added, {moved_n} moved in Google Calendar." + who)
            else:
                total = created_n + existed_n
                self._notify("Event already existed; no duplicate created." if (total == 1 and existed_n)
                             else "Event added to Google Calendar." + who if total == 1
                             else f"{total} events added to Google Calendar." + who)

        @Slot()
        def _on_dismissed(self) -> None:
            self._request_id += 1  # drop any in-flight parse result
            self._conflict_id += 1
            self._conflicts_checked = None
            self._similar_id += 1
            self._similar_checked = None
            self.windows.restore_previous_focus()

    return Controller


def no_event_note(skipped: list[str]) -> str:
    note = "No event was recognized in this text, for example because it has no definite day or was cancelled."
    if skipped:
        note += f" Not taken for an event: “{skipped[0]}”."
    return note + " You can still fill in the form."


def describe_clash(clash, tz) -> str:
    """One line of the conflict notice, e.g. '“Weekly meeting” (Work, 11/20 14:00–15:00)'."""
    title = f"“{clash.title}”" if clash.title else "(no title)"
    where = "in this text" if clash.same_text else clash.calendar
    when = clash.when(tz) + (", all day" if clash.all_day else "")
    return f"{title} ({where}, {when})"
