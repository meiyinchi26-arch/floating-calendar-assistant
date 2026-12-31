# Install and build Calendot (Windows 10/11)

Calendot is the new name of Floating Calendar Assistant. The program file, its folder and the data folder are still called
`FloatingCalendarAssistant`, so existing settings, sign-in, shortcuts and **Start with Windows** keep working.

Two ways to run it. Option A needs Python; option B gives you a normal `.exe` folder.

## A. Run from source
```powershell
# in an EMPTY folder, after extracting the zip so that main.py is directly inside it
py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt     # runtime packages + pytest + pyinstaller
python -m pytest -q                      # expect: all passed
python main.py
```
The app lives in the system tray (the round orange Calendot icon, maybe under the ^ arrow).

> Already have a `.venv` made with the old requirements? Delete it and recreate it: the old one contains the
> full `PySide6` package (WebEngine etc.), which the app does not use.

## B. Build the .exe
```powershell
.\build_exe.ps1
```
The script installs PyInstaller, runs the tests, then builds into
`dist\FloatingCalendarAssistant\` (a `credentials.json` already there is kept). Copy that **whole folder** anywhere (for example `C:\Apps`) and run
`FloatingCalendarAssistant.exe`. Do not copy only the .exe; it needs the files beside it.

Manual equivalent:
```powershell
pip install pyinstaller
pyinstaller packaging\FloatingCalendarAssistant.spec --noconfirm --distpath dist --workpath build
```

### Notes
- The build is a *folder*, not a single file, on purpose: it starts faster and antivirus programs
  flag it less often. Windows SmartScreen may still warn on first run of an unsigned program
  ("More info" -> "Run anyway"). Signing needs a paid code-signing certificate.
- Your settings, Google sign-in file and logs are **not** inside the folder. They live in
  `%APPDATA%\FloatingCalendarAssistant\` (`settings.json`, `credentials.json`, `guest_book*.json`, `app.log`),
  so updating means replacing the folder and keeping everything else.
- Google sign-in tokens are kept in Windows Credential Manager, not in a file.
- Set up Google once with `docs\GOOGLE_SETUP.md`; put `credentials.json` in the `%APPDATA%` folder above, or simply next to `FloatingCalendarAssistant.exe` (the `%APPDATA%` copy wins if both exist).

## Uninstall
1. Tray icon -> Settings -> untick **Start with Windows** -> Save.
2. Tray icon -> Sign out of Google: choose each account. Quit.
3. Delete the program folder and `%APPDATA%\FloatingCalendarAssistant\`.
4. Optional: remove the app at https://myaccount.google.com/permissions.

## Troubleshooting
| Symptom | Fix |
|---|---|
| Nothing appears after starting | Check the tray's ^ overflow; read `%APPDATA%\FloatingCalendarAssistant\app.log`. |
| "Hotkey unavailable" | Another program owns the combination; choose another in Settings. |
| Built .exe crashes at start, source works | Run it from PowerShell to see the error, and attach `app.log`. A missing-module error means adding it to `hiddenimports` in the spec. |
| Date parsing seems poor in the .exe only | `dateparser` data files not bundled: rebuild with the provided spec (it collects them). |
