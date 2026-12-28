"""Calendot - entry point (capture, local parsing, Google Calendar creation)."""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

import config

log = logging.getLogger("floating_calendar")
ERROR_ALREADY_EXISTS = 183


def acquire_single_instance_lock():
    """Return a mutex handle, or None if another instance is already running."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    handle = kernel32.CreateMutexW(None, False, f"Local\\{config.APP_ID}")
    if not handle:
        raise OSError("CreateMutexW failed")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return None
    return handle


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(config.app_data_dir() / "app.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def run() -> int:
    from PySide6.QtWidgets import QApplication

    from app_controller import build_controller_class
    from desktop.settings import Settings

    Controller = build_controller_class()

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(config.APP_ID)
    except OSError:
        pass

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(config.APP_NAME)

    controller = Controller(app, Settings.load())
    app.aboutToQuit.connect(controller.shutdown)
    controller.start()
    return app.exec()


def check_build() -> int:
    """"--check-build": can the packaged program load what it only needs later? build_exe.ps1 stops if not."""
    import importlib
    failed = 0
    for name in ("google.oauth2.credentials", "google.auth.transport.requests", "google_auth_oauthlib.flow",
                 "googleapiclient.discovery", "keyring.backends.Windows", "win32clipboard", "dateparser"):
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - report every one of them
            log.exception("Build check: %s could not be loaded", name)
            failed += 1
    return 1 if failed else 0


def main() -> int:
    if sys.platform != "win32":
        print(f"{config.APP_NAME} runs on Windows only.")
        return 1
    setup_logging()
    if "--check-build" in sys.argv[1:]:
        return check_build()
    lock = acquire_single_instance_lock()
    if lock is None:
        log.info("Another instance is already running; exiting.")
        return 0
    return run()


if __name__ == "__main__":
    sys.exit(main())
