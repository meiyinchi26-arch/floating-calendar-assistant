<img src="docs/assets/calendot.png" width="88" alt="Calendot">

# Calendot

Formerly Floating Calendar Assistant. The program files, the download names and this repository keep the old name.

Select text in any Windows app, press **Ctrl+Shift+Space**, check the event the app found, and add it to Google Calendar.
Parsing runs fully offline on your computer (Traditional Chinese and English); no AI service is used.

- Homepage and privacy policy: see `docs/index.md` and `docs/privacy.md`
- Setup: `docs/INSTALL.md`, `docs/GOOGLE_SETUP.md`; usage: `docs/USAGE.md`
- Release both apps together: `docs/RELEASE.md`
- Build the .exe: `build_exe.ps1`; run the tests: `python -m pytest -q`

## Code layout

- `core/`: shared by every platform (parsing, validation, Google Calendar, settings and guest storage). No Qt, no Windows
  modules; file locations are passed in by the app. Change parsing rules here.
- `desktop/`, `ui/`, `auth/`, `app_controller.py`, `config.py`, `main.py`: the Windows app.
- `android/`: the Android app (see `android/README.md`).

You need your own (or a shared) Google OAuth client file, `credentials.json`; it is not part of this repository.
