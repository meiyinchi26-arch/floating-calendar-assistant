# Phase 4 test plan (on Windows)

| # | Do this | Expect |
|---|---|---|
| 1 | Run `python main.py`; tray icon -> **Settings...** | Dialog shows your current values |
| 2 | Click the hotkey box, press Ctrl+Alt+K, Save | "Settings saved"; Ctrl+Alt+K now opens the window, the old hotkey no longer does |
| 3 | Set a hotkey already used by another program (e.g. one from your launcher), Save | Warning "Hotkey not changed"; the previous hotkey still works |
| 4 | Time zone `Mars/Base` -> Save | Dialog stays open with a message |
| 5 | Duration 45, reminder 5; capture text with a start time but no end | Preview shows a 45-minute default (dashed amber); after creating, the event has a 5-minute popup reminder |
| 6 | Tick **Start with Windows**, Save, sign out of Windows and in again | App is in the tray, no popup balloon |
| 7 | Untick it, Save; check Task Manager -> Startup apps | Entry gone |
| 8 | Restart the app | All settings are kept (`%APPDATA%\FloatingCalendarAssistant\settings.json`) |
| 9 | Start a second copy | It exits silently; still one tray icon |
| 10 | `.\build_exe.ps1`, run `dist\FloatingCalendarAssistant\FloatingCalendarAssistant.exe` | Tray icon, no console window |
| 11 | In the .exe: capture "11/26 下午3點 在正生會議室 開會", Confirm | Same results as from source (date parsing works => dateparser data bundled) |
| 12 | In the .exe: Sign in to Google, create an event with a guest, type 2 letters in Guests | Sign-in works; suggestions work (googleapiclient + keyring bundled) |
| 13 | Move the folder, run the .exe once (with Start with Windows on) | The Run entry is repointed to the new path |
