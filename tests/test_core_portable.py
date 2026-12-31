"""core/ is shared with the Android app: it must work without Qt, Windows modules and the desktop code."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Runs in a fresh interpreter in which everything that does not exist on a phone cannot be imported.
SCRIPT = """
import sys
for name in ("PySide6", "win32clipboard", "win32api", "pywintypes", "winreg", "keyring", "google_auth_oauthlib", "dateparser",
             "config", "desktop", "ui", "auth", "app_controller"):
    sys.modules[name] = None

import datetime as dt, importlib, pathlib, pkgutil
import core
for m in pkgutil.walk_packages(core.__path__, "core."):
    importlib.import_module(m.name)

from core.services.calendar_service import _bundled_discovery_document
from core.services.timeline_parser import parse_events
from core.storage.guest_book import GuestBook
from core.storage.settings import Settings, validate_settings
folder = pathlib.Path(sys.argv[1])
events = parse_events("12/5\\n09:00 會議開始\\n12:00 會議結束\\n\\n在 62500", dt.datetime(2026, 11, 18, 9, 30))
assert [(e.title, str(e.date), e.location) for e in events] == [("會議", "2026-12-05", "62500")], events
assert validate_settings("Asia/Taipei", 60, 10) == {}
Settings(reminder_minutes=5).save(folder / "s.json")
assert Settings.load(folder / "s.json").reminder_minutes == 5
assert len(GuestBook(folder / "g.json")) == 0
assert _bundled_discovery_document()
"""


def test_core_works_without_qt_windows_or_desktop_code(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"}
    env.pop("APPDATA", None)
    run = subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path)], cwd=tmp_path, env=env,
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr


def test_settings_file_of_earlier_versions_still_loads(tmp_path):
    from desktop.settings import Settings
    old = {"hotkey": "Ctrl+Alt+K", "timezone": "Asia/Tokyo", "default_duration_minutes": 45, "reminder_minutes": 0,
           "calendar_id": "work", "default_color_id": "9", "suggest_guests_from_calendar": False}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    settings = Settings.load(path)
    assert {k: getattr(settings, k) for k in old} == old
    settings.save(path)
    assert json.loads(path.read_text(encoding="utf-8")) == {
        **old, "check_conflicts": True, "find_similar": True, "accounts": None, "account": "", "calendar_ids": {}}   # new settings get defaults
