"""Code shared by the Windows app and the Android app: parsing, validation, Google Calendar, storage.

Nothing in this package may import Qt, Windows modules or the desktop app (tests/test_core_portable.py checks it).
File locations are always passed in by the app, because every platform keeps its data somewhere else.
"""
